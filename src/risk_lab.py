"""Phase 6: retrospective August replay using only Phase 5 exports."""
import argparse
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss

ROOT = Path(__file__).resolve().parents[1]/'output'
OUT = ROOT/'phase6'

def run(cost,loss,success):
    if not (np.isfinite([cost,loss,success]).all() and cost>=0 and 0<=loss<=1 and 0<=success<=1):
        raise ValueError('Use a nonnegative review cost and fractions between zero and one.')
    OUT.mkdir(parents=True,exist_ok=True)
    df=pd.read_csv(ROOT/'phase5'/'predictions.csv',parse_dates=['dispatch','due'])
    if not (df.order_id.is_unique and df.risk_score.between(0,1).all() and df.model.nunique()==1
            and df.late_flag.isin([0,1]).all() and (df.due>df.dispatch).all()):
        raise ValueError('Check Phase 5 predictions')
    cutoff=pd.Timestamp('2018-08-01')
    fit=df[(df.dispatch<cutoff)&(df.due<cutoff)]
    aug=df[df.dispatch.between(cutoff,'2018-08-31')].copy()
    def logits(frame):
        p=frame.risk_score.clip(1e-7,1-1e-7)
        return np.log(p/(1-p)).to_numpy().reshape(-1,1)
    cal=LogisticRegression(C=1e4).fit(logits(fit),fit.late_flag)
    aug['adjusted']=cal.predict_proba(logits(aug))[:,1]
    aug['prior_rate']=fit.late_flag.mean()
    print('Calibration orders',len(fit),'August orders',len(aug),'late',aug.late_flag.sum())
    metrics=pd.DataFrame([dict(method=k,mean_score=aug[k].mean(),actual=aug.late_flag.mean(),
        brier=brier_score_loss(aug.late_flag,aug[k])) for k in ['risk_score','adjusted','prior_rate']])
    print(metrics.round(5).to_string(index=False))
    metrics.to_csv(OUT/'calibration.csv',index=False)
    aug=aug.sort_values(['adjusted','order_id'],ascending=[False,True]).reset_index(drop=True)
    aug['priority']=np.select([aug.index<np.ceil(.10*len(aug)),aug.index<np.ceil(.30*len(aug))],
                             ['High','Medium'],default='Low')
    aug['late_brl']=aug.total_order_value*aug.late_flag
    aug['scenario_net']=aug.adjusted*aug.total_order_value*loss*success-cost
    aug.drop(columns=['review','weighted_brl']).to_csv(OUT/'august_orders.csv',index=False)
    def summary(key):
        t=aug.groupby(key,sort=False).agg(orders=('order_id','size'),late=('late_flag','sum'),
            observed=('late_flag','mean'),raw=('risk_score','mean'),adjusted=('adjusted','mean'),
            late_brl=('late_brl','sum'),unusual_count=('unusual','sum'))
        t.to_csv(OUT/(key+'.csv'))
        return t
    print(summary('priority').round(4))
    summary('unusual')
    exp=pd.read_csv(ROOT/'phase5'/'explanations.csv').set_index('order_id').drop(columns='baseline')
    drivers=exp.apply(lambda row: row.abs().nlargest(3).index.tolist(),axis=1)
    records=[(idx,n,col,exp.loc[idx,col]) for idx,cols in drivers.items() for n,col in enumerate(cols,1)]
    pd.DataFrame(records,columns=['order_id','rank','feature','signed_effect']).to_csv(OUT/'drivers.csv',index=False)
    results=[]
    for pct in [5,10,20]:
        cap=int(np.ceil(len(aug)*pct/100))
        for policy in ['Risk','Value','Positive net only']:
            q=aug if policy=='Risk' else aug.sort_values(['scenario_net','order_id'],ascending=[False,True])
            if policy=='Positive net only':
                q=q[q.scenario_net>0]
            q=q.head(cap)
            results.append(dict(policy=policy,capacity_pct=pct,cost_brl=cost,loss_fraction=loss,
                success_fraction=success,reviewed=len(q),caught=q.late_flag.sum(),
                late_merchandise_brl=q.late_brl.sum(),review_cost=len(q)*cost,
                estimated_net=q.scenario_net.sum(),replay_net=q.late_brl.sum()*loss*success-len(q)*cost))
    report=pd.DataFrame(results)
    print(report[report.capacity_pct==10].round(2).to_string(index=False))
    report.to_csv(OUT/'scenarios.csv',index=False)
    bins=aug.groupby(pd.qcut(aug.index+1,10,labels=False))[['late_flag','risk_score','adjusted']].mean()*100
    ax=bins.set_axis(range(1,11)).plot(marker='o',color=['#122f41','#ce6143','#018675'],figsize=(9,4))
    ax.set(xlabel='Priority decile (1 = highest risk)',ylabel='Late deliveries (%)',xticks=range(1,11),
           title='August 2018 | Observed and predicted lateness')
    ax.legend(['Observed','Original','Recalibrated'])
    plt.tight_layout()
    plt.savefig(OUT/'deciles.png',dpi=160)
    plt.close()

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--cost',type=float,default=2)
    parser.add_argument('--loss',type=float,default=.20)
    parser.add_argument('--success',type=float,default=.40)
    args=parser.parse_args()
    run(args.cost,args.loss,args.success)
