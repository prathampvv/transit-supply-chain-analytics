"""Generate an August 2018 briefing from Transit exports. No database writes."""
import argparse,json,re
from pathlib import Path
from urllib.request import Request,urlopen
from http.client import HTTPException
import pandas as pd

ROOT=Path(__file__).resolve().parents[1]
INPUT=ROOT/'output'/'phase6'
OUT=ROOT/'output'/'phase7'
DEFAULT={
    'summary':'Start with the high-priority queue. Confirm carrier status before escalating, since many flagged orders arrived on time.',
    'seller_check':'Compare the listed sellers with peers on the same routes. Check dispatch timestamps and carrier scans before attributing delays.',
    'operations':'Review shipments with little time remaining and record the reason for each escalation.',
    'pilot':'Compare intervention and standard handling on randomly assigned eligible orders. Track late rates and actual costs.'}

def generate(facts,model):
    # Keep quantitative evidence in Python's tables. Give the writer qualitative facts.
    groups=facts['priority']
    ranked=sorted(groups,key=lambda k:groups[k]['late_rate'],reverse=True)
    top=groups['High']
    context=('Priority groups in descending order of observed late rate: '+', '.join(ranked)+'. '
             'The high priority average score is '+('above' if top['mean_score']>top['late_rate'] else 'at or below')+
             ' its observed late rate. Sellers are ranked by late count, which depends on order volume. '
             'Intervention benefits are hypothetical.')
    tasks={'summary':'Compare observed late rates across priority groups.',
           'seller_check':'Suggest a fair check of sellers on similar routes.',
           'operations':'Suggest an action for the carrier desk.',
           'pilot':'Suggest a controlled experiment to test intervention value.'}
    pending=dict(tasks)
    accepted={}
    feedback=''
    for attempt in range(1,4):
        schema={'type':'object','properties':{k:{'type':'string'} for k in pending},
                'required':list(pending),'additionalProperties':False}
        prompt=('Write an English logistics briefing. Return one complete plain sentence per requested field. '
                'Use words only, with ordinary punctuation. Avoid digits, percentages, money amounts, '
                'seller codes, links, markdown, causal claims and promises of savings. '
                'Use between fifteen and thirty words per field. '+context+' Tasks: '+json.dumps(pending)+feedback)
        payload=dict(model=model,prompt=prompt,format=schema,stream=False,
                     options={'temperature':0.15*attempt,'num_predict':600})
        request=Request('http://127.0.0.1:11434/api/generate',data=json.dumps(payload).encode(),
                        headers={'Content-Type':'application/json'})
        errors=[]
        try:
            with urlopen(request,timeout=240) as response:
                data=json.load(response)
            draft=json.loads(data['response'])
            if not isinstance(draft,dict):
                raise ValueError('Expected a JSON object')
        except (ValueError,TypeError,KeyError) as exc:
            errors.append('Invalid JSON response ('+type(exc).__name__+')')
            draft={}
        for key in list(pending):
            value=draft.get(key)
            if not isinstance(value,str):
                errors.append(key+' missing or non-text')
                continue
            value=' '.join(value.split())
            if not 12<=len(value)<=450:
                errors.append(key+' length outside 12 to 450 characters')
            elif re.search(r'\d|[%$]',value):
                errors.append(key+' contains digits or financial symbols')
            elif re.search(r'[<>\[\]]|https?://|www\.',value,re.I):
                errors.append(key+' contains markup or a link')
            else:
                accepted[key]=value
                del pending[key]
        if not pending:
            return accepted
        print(f'Attempt {attempt}/3 rejected: '+', '.join(errors))
        feedback=' Rewrite the requested fields. Previous issues: '+', '.join(errors)
    raise ValueError('Still invalid after retries: '+', '.join(pending))

def build(offline=False,model='llama3.2:3b'):
    orders=pd.read_csv(INPUT/'august_orders.csv')
    lookup=pd.read_csv(ROOT/'data'/'processed'/'cleaned_orders.csv',usecols=['order_id','seller_id'])
    d=orders.merge(lookup,how='left',on='order_id',validate='one_to_one')
    if d.empty or d.seller_id.isna().any() or not d.dispatch.str.startswith('2018-08').all():
        raise ValueError('Check August coverage and the matching cleaned orders file')
    sellers=d.groupby('seller_id').agg(orders=('order_id','size'),late=('late_flag','sum'),
              late_rate=('late_flag','mean'),late_brl=('late_brl','sum')).reset_index()
    sellers=sellers[sellers.orders>=20].sort_values(['late','late_brl','seller_id'],ascending=[False,False,True]).copy()
    sellers['alias']=[f'S{i:02d}' for i in range(1,len(sellers)+1)]
    top=sellers.head(5)
    priority=d.groupby('priority').agg(orders=('order_id','size'),late=('late_flag','sum'),
              late_rate=('late_flag','mean'),mean_score=('adjusted','mean')).reindex(['High','Medium','Low'])
    s=pd.read_csv(INPUT/'scenarios.csv')
    s=s[s.capacity_pct==10].copy()
    assumptions=s.iloc[0]
    facts={'priority':json.loads(priority.to_json(orient='index',double_precision=4)),
           'seller_groups':json.loads(top.drop(columns='seller_id').to_json(orient='records',double_precision=4)),
           'scenario_note':'Intervention benefits are simulated. Review cost and effectiveness need testing.'}
    mode='Offline template'
    draft=DEFAULT
    if not offline:
        try:
            draft=generate(facts,model)
            mode='Ollama draft | '+model
        except (OSError,HTTPException,ValueError,KeyError,TypeError) as err:
            print('Ollama unavailable or response rejected:',err)
    OUT.mkdir(parents=True,exist_ok=True)
    sellers.to_csv(OUT/'seller_watchlist.csv',index=False)
    actions=pd.DataFrame([dict(owner=owner,action=draft[key],measure=metric,source=mode)
        for owner,key,metric in [('Seller operations','seller_check','Late rate by comparable route'),
        ('Carrier desk','operations','On-time delivery rate'),('Analytics','pilot','Net cost per avoided delay')]])
    actions.to_csv(OUT/'action_plan.csv',index=False,encoding='utf-8-sig')
    lines=['# Transit | August 2018 delivery review','',mode+' · Historical replay · Review before sharing','',
        '## Executive summary','',draft['summary'],'',
        f'{len(d):,} eligible shipments included {d.late_flag.sum():,} late arrivals ({d.late_flag.mean():.2%}). '
        f'Merchandise on late orders totaled R$ {d.late_brl.sum():,.2f}. Actual losses are unknown.','',
        '| Priority | Orders | Late | Observed | Mean adjusted score |','|---|---:|---:|---:|---:|']
    for k,r in priority.iterrows():
        lines.append(f'| {k} | {r.orders:,.0f} | {r.late:,.0f} | {r.late_rate:.2%} | {r.mean_score:.2%} |')
    lines+=['','## Seller checks','',draft['seller_check'],'',
        'Ranked by late count among sellers with at least 20 eligible shipments. Volume influences rank. See seller_watchlist.csv for identifiers.','',
        '| Alias | Orders | Late | Late rate |','|---|---:|---:|---:|']
    for r in top.itertuples():
        lines.append(f'| {r.alias} | {r.orders} | {r.late} | {r.late_rate:.2%} |')
    lines+=['','## Intervention scenarios','',
        f'At most 10% reviewed. Assumed review cost R$ {assumptions.cost_brl:.2f}, '
        f'loss fraction {assumptions.loss_fraction:.0%} and prevention rate {assumptions.success_fraction:.0%}. '
        'Replay uses actual late labels and hypothetical benefits.','',
        '| Policy | Reviewed | Late identified | Simulated net BRL |','|---|---:|---:|---:|']
    for r in s.itertuples():
        lines.append(f'| {r.policy} | {r.reviewed} | {r.caught} | {r.replay_net:,.2f} |')
    lines+=['','## Action plan','']+[f'- **{r.owner}** — {r.action} Track {r.measure.lower()}.' for r in actions.itertuples()]
    (OUT/'executive_brief.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
    print(mode)
    print('Saved',OUT)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--offline',action='store_true')
    p.add_argument('--model',default='llama3.2:3b')
    args=p.parse_args()
    build(args.offline,args.model)
