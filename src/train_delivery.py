"""Historical handoff replay. Run from the Transit root after Phase 4."""
from pathlib import Path
import joblib
import numpy as np
import pandas as pd
import shap
from sklearn.ensemble import RandomForestClassifier, IsolationForest
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score, brier_score_loss
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier
from database import get_engine

OUT = Path(__file__).resolve().parents[1]/'output'/'phase5'
SQL = """
SELECT o.order_id, o.route, o.purchase_date, f.carrier_delivery_date::date AS dispatch,
       f.estimated_delivery_date::date AS due, o.late_flag, o.total_order_value,
       o.total_freight, o.total_items, o.seller_state, o.customer_state,
       o.is_interstate::int AS interstate, o.is_holiday::int AS purchase_holiday,
       o.estimated_delivery_days AS promised_days,
       f.carrier_delivery_date::date-o.purchase_date AS handling,
       f.estimated_delivery_date::date-f.carrier_delivery_date::date AS remaining
FROM supply_chain.v_external_orders o JOIN supply_chain.fact_orders f USING(order_id)
WHERE o.purchase_date >= DATE '2017-01-01'
AND f.carrier_delivery_date::date >= o.purchase_date
AND f.carrier_delivery_date::date <= f.customer_delivery_date::date
AND f.carrier_delivery_date::date < f.estimated_delivery_date::date
AND f.carrier_delivery_date::date < DATE '2018-09-01'
ORDER BY o.order_id
"""
FEATURES = ['total_order_value','total_freight','total_items','seller_state','customer_state',
            'interstate','purchase_holiday','promised_days','handling','remaining','weekday']

def candidates():
    return {'Logistic':make_pipeline(StandardScaler(),LogisticRegression(max_iter=1500)),
            'Forest':RandomForestClassifier(n_estimators=120,min_samples_leaf=30,n_jobs=3,random_state=42),
            'XGBoost':XGBClassifier(n_estimators=140,max_depth=4,learning_rate=.06,
                                   eval_metric='logloss',n_jobs=3,random_state=42)}

def evaluate(y,score):
    k=int(np.ceil(len(y)*.1))
    top=np.argsort(-score,kind='stable')[:k]
    hit=int(y[top].sum())
    return dict(orders=len(y),late=int(y.sum()),reviewed=k,caught=hit,
                precision=hit/k,recall=hit/y.sum(),base=y.mean(),lift=hit/k/y.mean(),
                roc_auc=roc_auc_score(y,score),average_precision=average_precision_score(y,score),
                mean_score=score.mean(),brier=brier_score_loss(y,score)),top

def explain(name,model,x):
    if name=='Logistic':
        scale,lr=model.steps[0][1],model.steps[1][1]
        z=scale.transform(x)
        # Independent-feature linear SHAP with zero reference in standardized space.
        values=z*lr.coef_[0]
        base=lr.intercept_[0]
    else:
        explainer=shap.TreeExplainer(model)
        values=explainer.shap_values(x)
        if name=='Forest':
            values=values[:,:,1]
            base=explainer.expected_value[1]
        else:
            base=explainer.expected_value
    total=values.sum(axis=1)+base
    p=total if name=='Forest' else 1/(1+np.exp(-total))
    np.testing.assert_allclose(p,model.predict_proba(x)[:,1],atol=1e-4)
    result=pd.DataFrame(values,index=x.index,columns=x.columns)
    result.insert(0,'baseline',float(np.asarray(base).item()))
    return result

def main():
    OUT.mkdir(exist_ok=True,parents=True)
    engine=get_engine()
    with engine.connect() as conn:
        df=pd.read_sql_query(SQL,conn,parse_dates=['purchase_date','dispatch','due']).set_index('order_id')
    engine.dispose()
    df['weekday']=df.dispatch.dt.weekday
    if not df.index.is_unique or df[FEATURES+['late_flag']].isna().any().any():
        raise ValueError('Check duplicate orders and Phase 4 calendar coverage')
    metrics=[]
    for phase,start,end in [('validation','2018-03-01','2018-06-01'),('test','2018-06-01','2018-09-01')]:
        # Include only matured promises at each training boundary.
        train=df[df.due<start]
        sample=df[(df.dispatch>=start)&(df.dispatch<end)].copy()
        if phase=='validation':
            sample=sample[sample.due<end].copy()
        def encode(frame):
            return pd.get_dummies(frame[FEATURES],dtype=float)
        a=encode(train)
        b=encode(sample).reindex(columns=a.columns,fill_value=0)
        y=sample.late_flag.to_numpy()
        print(phase,'train',len(train),'evaluate',len(sample),flush=True)
        models=candidates()
        for name,model in models.items():
            model.fit(a,train.late_flag)
            score=model.predict_proba(b)[:,1]
            stats,top=evaluate(y,score)
            metrics.append(dict(phase=phase,model=name,**stats))
            if phase=='test' and name==winner:
                chosen,selected,indices=model,score,top
        if phase=='validation':
            winner=max(metrics,key=lambda m:(m['caught'],m['average_precision']))['model']
            print('Validation winner:',winner,flush=True)
    results=pd.DataFrame(metrics)
    results['selected']=results.model.eq(winner)
    print(results.round(4).to_string(index=False))
    results.to_csv(OUT/'metrics.csv',index=False)
    iso=IsolationForest(contamination=.02,random_state=42,n_jobs=3).fit(a)
    sample['unusual']=(iso.predict(b)==-1).astype(int)
    sample['model']=winner
    sample['risk_score']=selected
    sample['review']=0
    sample.loc[b.index[indices],'review']=1
    sample['weighted_brl']=sample.total_order_value*selected
    sample.sort_values('risk_score',ascending=False,kind='stable').to_csv(OUT/'predictions.csv')
    explain(winner,chosen,b.iloc[indices[:50]]).to_csv(OUT/'explanations.csv')
    joblib.dump(dict(model=chosen,columns=list(a.columns),isolation=iso,features=FEATURES),
                OUT/'models.joblib',compress=3)
    print('Saved',OUT)

if __name__=='__main__':
    main()
