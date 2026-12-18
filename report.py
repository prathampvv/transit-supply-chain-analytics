"""Create a local briefing. Ollama and SMTP require explicit opt-in."""
import json, os, smtplib, ssl, urllib.request
from email.message import EmailMessage
from pathlib import Path
import pandas as pd

out=Path('output')
orders=pd.read_csv(out/'orders.csv')
routes=orders.groupby('route').agg(orders=('late','size'),late=('late','sum'),weighted_brl=('exposure','sum')).nlargest(5,'weighted_brl')
review=orders[orders.review==1]
body=f"""# Delivery review | June–August 2018

Reviewing {len(review):,} of {len(orders):,} orders would have identified {review.late.sum()} of {orders.late.sum()} late arrivals.
The mean score was {orders.risk.mean():.2%} against {orders.late.mean():.2%} observed late.
Prioritize carrier status checks on these routes. Weighted BRL is a ranking indicator, not a loss estimate.

```
{routes.round(2).to_string()}
```

Check remaining days and handling time before escalating. Compare the cost of expedited service with the order margin.
"""
if os.getenv('OLLAMA')=='1':
    payload=dict(model='llama3.2:3b',stream=False,prompt='Suggest two operational checks based only on these aggregates. No financial forecasts.\n'+body)
    req=urllib.request.Request('http://127.0.0.1:11434/api/generate',json.dumps(payload).encode(),{'Content-Type':'application/json'})
    with urllib.request.urlopen(req,timeout=180) as response:
        body+='\n## AI draft for review\n'+json.load(response)['response']
(out/'brief.md').write_text(body,encoding='utf8')
if os.getenv('SEND_REPORT')=='1':
    msg=EmailMessage()
    msg['Subject']='Historical delivery risk replay'
    msg['From']=os.environ['SMTP_USER']
    msg['To']=os.environ['REPORT_TO']
    msg.set_content(body)
    with smtplib.SMTP_SSL(os.environ['SMTP_HOST'],465,context=ssl.create_default_context()) as mail:
        mail.login(msg['From'],os.environ['SMTP_PASSWORD'])
        mail.send_message(msg)
