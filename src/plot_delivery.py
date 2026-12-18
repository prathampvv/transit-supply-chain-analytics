from pathlib import Path
import pandas as pd
import matplotlib.pyplot as plt
from matplotlib.ticker import PercentFormatter

out=Path(__file__).resolve().parents[1]/'output'/'phase5'
m=pd.read_csv(out/'metrics.csv')
fig,axes=plt.subplots(1,2,figsize=(11,5),sharex=True)
for ax,(phase,title) in zip(axes,[('validation','March–May 2018 • validation'),('test','June–August 2018 • test')]):
    d=m[m.phase==phase].copy()
    bars=ax.barh(d.model,d.recall,color=['#00796b' if x else '#8da7c0' for x in d.selected])
    ax.bar_label(bars,labels=[f'{v:.1%}' for v in d.recall],padding=5)
    ax.axvline(.1,color='#ae6336',linestyle='--')
    ax.set_xlim(0,max(.6,m.recall.max()+.1))
    ax.xaxis.set_major_formatter(PercentFormatter(1,0))
    ax.set_title(title,pad=17)
    ax.spines[['right','top','left']].set_visible(False)
    ax.invert_yaxis()
fig.suptitle('Share of late deliveries caught by reviewing the highest-scored 10%',fontsize=15,weight='bold')
fig.text(.08,.04,'Teal = model selected during validation     |     Dashed line = expected recall from random review')
fig.tight_layout(rect=(0,.09,1,.92))
fig.savefig(out/'model_comparison.png',dpi=160)
