"""Historical order-risk replay. Run from the project root."""
import json, sqlite3, os, zipfile, urllib.request, logging
from pathlib import Path
import pandas as pd
import numpy as np
from sklearn.ensemble import RandomForestClassifier, IsolationForest
from sklearn.metrics import roc_auc_score, average_precision_score, brier_score_loss
import shap
import joblib

RAW, OUT = Path('raw'), Path('output')
SOURCES = {'olist.zip':'https://www.kaggle.com/api/v1/datasets/download/olistbr/brazilian-ecommerce',
'weather.json':'https://archive-api.open-meteo.com/v1/archive?latitude=-23.55&longitude=-46.63&start_date=2017-01-01&end_date=2018-08-31&daily=precipitation_sum'}

def fetch():
    RAW.mkdir(exist_ok=True)
    for name,url in SOURCES.items():
        path=RAW/name
        if not path.exists() or os.getenv('REFRESH')=='1':
            tmp=path.with_suffix('.part')
            urllib.request.urlretrieve(url,tmp)
            if name.endswith('zip'):
                with zipfile.ZipFile(tmp) as z:
                    if z.testzip(): raise ValueError('Corrupt archive')
            else: json.loads(tmp.read_bytes())['daily']['time']
            tmp.replace(path)

def extract():
    with zipfile.ZipFile(RAW/'olist.zip') as z:
        def read(name):
            return pd.read_csv(z.open('olist_'+name+'_dataset.csv'))
        orders, items, customers, sellers=map(read,['orders','order_items','customers','sellers'])
    if items.duplicated(['order_id','order_item_id']).any() or orders.order_id.duplicated().any():
        raise ValueError('Duplicate order or item key')
    agg=items.groupby('order_id').agg(seller_id=('seller_id','first'), sellers=('seller_id','nunique'),
        units=('price','size'), value=('price','sum'), freight=('freight_value','sum'))
    d=orders.join(agg,on='order_id').merge(customers[['customer_id','customer_state']],validate='m:1').merge(sellers,validate='m:1')
    d['day']=pd.to_datetime(d.order_purchase_timestamp).dt.normalize()
    d['arrived']=pd.to_datetime(d.order_delivered_customer_date).dt.normalize()
    d['promise']=(pd.to_datetime(d.order_estimated_delivery_date)-d.day).dt.days
    d=d[(d.sellers==1)&(d.order_status=='delivered')&d.arrived.notna()&d.day.between('2017-01-01','2018-08-31')].copy()
    if d[['value','freight','promise','customer_state','seller_state']].isna().any().any() or (d.value<=0).any() or (d.arrived<d.day).any():
        raise ValueError('Invalid input')
    d['late']=((d.arrived-d.day).dt.days>d.promise).astype(int)
    d['interstate']=(d.customer_state!=d.seller_state).astype(int)
    d['weekday']=d.day.dt.weekday
    d['route']=d.seller_state+' → '+d.customer_state
    w=pd.DataFrame(json.loads((RAW/'weather.json').read_bytes())['daily'])
    rain=w.set_index(pd.to_datetime(w.time)).precipitation_sum
    d['sp_rain_mm']=d.day.map(rain).where((d.seller_city=='sao paulo')&(d.seller_state=='SP'))
    logging.info('%d source orders, %d eligible, %d weather matches',len(orders),len(d),d.sp_rain_mm.count())
    return d.sort_values(['day','order_id'])

def score(d):
    cutoff=pd.Timestamp('2018-06-01')
    d=d.copy()
    d['dispatch']=pd.to_datetime(d.order_delivered_carrier_date).dt.normalize()
    d=d[(d.dispatch>=d.day)&(d.dispatch<=d.arrived)&(d.dispatch<'2018-09-01')].copy()
    d['handling']=(d.dispatch-d.day).dt.days
    d['remaining']=d.promise-d.handling
    d['weekday']=d.dispatch.dt.weekday
    d=d[d.remaining>0].copy()
    train=d[d.arrived<cutoff]
    test=d[d.dispatch>=cutoff].copy()
    X=pd.get_dummies(d[['remaining','handling','promise','units','value','freight','weekday','interstate','seller_state','customer_state']],dtype=int)
    a,b=X.loc[train.index],X.loc[test.index]
    model=RandomForestClassifier(n_estimators=100,min_samples_leaf=45,random_state=19,n_jobs=-1).fit(a,train.late)
    test['risk']=model.predict_proba(b)[:,1]
    iso=IsolationForest(contamination=.02,random_state=19).fit(a)
    test['unusual']=(iso.predict(b)==-1).astype(int)
    test['exposure']=test.risk*test.value
    test=test.sort_values(['risk','order_id'],ascending=[False,True])
    test['review']=(np.arange(len(test))<np.ceil(len(test)*.1)).astype(int)
    y=test.late
    metrics=dict(train=len(train),test=len(test),base=y.mean(),train_rate=train.late.mean(),
        precision=test.loc[test.review==1,'late'].mean(),recall=test.loc[test.review==1,'late'].sum()/y.sum(),
        auc=roc_auc_score(y,test.risk),ap=average_precision_score(y,test.risk),
        brier=brier_score_loss(y,test.risk),constant_brier=brier_score_loss(y,np.repeat(train.late.mean(),len(y))))
    print(metrics,flush=True)
    joblib.dump((model,iso),OUT/'models.joblib',compress=3)
    importance=pd.Series(model.feature_importances_,index=X.columns).sort_values(ascending=False)
    importance.to_csv(OUT/'importance.csv',header=['impurity_importance'],index_label='feature')
    sample=test.head(50)
    values=shap.TreeExplainer(model).shap_values(b.loc[sample.index])[:,:,1]
    drivers=pd.DataFrame(values,index=sample.order_id,columns=X.columns)
    drivers.to_csv(OUT/'shap_top50.csv')
    return test,metrics

def main():
    OUT.mkdir(exist_ok=True)
    logging.basicConfig(level=logging.INFO,handlers=[logging.StreamHandler(),logging.FileHandler(OUT/'run.log')],format='%(asctime)s %(message)s')
    fetch()
    d=extract()
    t,m=score(d)
    t['day']=t.day.dt.strftime('%Y-%m-%d')
    t['dispatch']=t.dispatch.dt.strftime('%Y-%m-%d')
    t['month']=t.dispatch.str[:7]
    t=t[['order_id','day','dispatch','remaining','handling','month','seller_id','route','units','value','freight','promise','risk','exposure','review','unusual','late','sp_rain_mm']]
    with sqlite3.connect(OUT/'risk.db') as db:
        t.to_sql('orders',db,index=False,if_exists='replace')
        db.executescript(Path('analysis.sql').read_text(encoding='utf8'))
        for name in ['orders','routes','weather','calibration','suppliers']:
            pd.read_sql('SELECT * FROM '+name,db).to_csv(OUT/(name+'.csv'),index=False)
        rows=pd.read_sql('SELECT * FROM routes',db).to_json(orient='records',double_precision=6)
    (OUT/'metrics.json').write_text(json.dumps(m,indent=2))
    html=Path('template.html').read_text(encoding='utf8').replace('@ROWS@',rows).replace('@METRICS@',json.dumps(m))
    (OUT/'dashboard.html').write_text(html,encoding='utf8')
    logging.info('Dashboard ready')
if __name__=='__main__': main()
