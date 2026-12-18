"""Run with the project venv. Uses existing PostgreSQL warehouse and cleaned orders."""
import argparse, csv, os, subprocess, sys
from pathlib import Path

root = Path(__file__).resolve().parent
files = {
    'data/processed/cleaned_orders.csv':'order_id seller_id order_purchase_timestamp seller_state customer_state is_late total_order_value delayed_order_value',
    'output/phase5/metrics.csv':'phase model recall precision roc_auc caught',
    'output/phase6/august_orders.csv':'priority route late_flag total_order_value risk_score adjusted unusual order_id',
    'output/phase7/seller_watchlist.csv':'alias orders late late_rate late_brl',
    'output/phase7/action_plan.csv':'owner action measure source'
}

def check(name):
    with (root/name).open(encoding='utf-8-sig',newline='') as f:
        rows=csv.reader(f)
        header=next(rows,[])
        missing=set(files[name].split())-set(header)
        if missing:
            raise ValueError(f'{name} missing columns {sorted(missing)}')
        count=0
        for row in rows:
            if not row: continue
            if len(row)!=len(header):
                raise ValueError(f'{name} malformed record near line {rows.line_num}')
            if 'phase' in header and row[header.index('phase')]!='test': continue
            count+=1
        if not count: raise ValueError(f'{name} has no usable rows')
        print(f'{name}: {count:,} rows'+(' (test only)' if 'phase' in header else ''),flush=True)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check',action='store_true',help='Validate existing CSVs only')
    parser.add_argument('--offline',action='store_true',help='Use the template without Ollama')
    parser.add_argument('--no-open',action='store_true',help='Skip launching Power BI')
    args=parser.parse_args()
    cleaned,*results=files
    check(cleaned)
    project=root/'TransitCSV/TransitCSV.pbip'
    scripts=[root/'src'/s for s in ('train_delivery.py','risk_lab.py','ai_brief.py')]
    if not args.check:
        for p in scripts+([] if args.no_open else [project]):
            if not p.is_file(): raise FileNotFoundError(p)
        for i,script in enumerate(scripts):
            print(f'[{i+1}/3] {script.name}',flush=True)
            outputs=[root/results[i]] if i<2 else [root/n for n in results[2:]]
            if not i: outputs.extend(root/'output/phase5'/n for n in ('predictions.csv','explanations.csv'))
            if i==1: outputs.append(root/'output/phase6/scenarios.csv')
            before={p:p.stat().st_mtime_ns if p.exists() else None for p in outputs}
            subprocess.run([sys.executable,str(script)]+(['--offline'] if i==2 and args.offline else []),cwd=root,check=True)
            for p in outputs:
                if not p.stat().st_size or p.stat().st_mtime_ns==before[p]:
                    raise ValueError(f'Output was not updated: {p}')
    for name in results: check(name)
    with (root/results[-1]).open(encoding='utf-8-sig',newline='') as f:
        print('Plan source:',', '.join(sorted({r['source'] for r in csv.DictReader(f)})))
    if not args.check and not args.no_open:
        os.startfile(str(project))
        print('In Power BI select Home > Refresh, then save.')

if __name__=='__main__':
    try: main()
    except (OSError,ValueError,csv.Error,subprocess.CalledProcessError) as exc:
        sys.exit(f'Stopped: {exc}. Resolve the error before refreshing Power BI.')
