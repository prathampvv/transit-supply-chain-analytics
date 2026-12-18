"""Phase 4. Load calendar data and export descriptive comparisons."""
from pathlib import Path
from datetime import date, timedelta
import json, math, argparse
from urllib.request import urlopen
import pandas as pd
from database import get_engine

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT/'data'/'external'
WEATHER = ('https://archive-api.open-meteo.com/v1/archive?latitude=-23.55&longitude=-46.63'
           '&start_date=2016-09-01&end_date=2018-09-30&daily=precipitation_sum&timezone=America%2FSao_Paulo')
HOLIDAYS = 'https://date.nager.at/api/v3/PublicHolidays/{}/BR'

def calendar(refresh):
    sources = {'sp': WEATHER, **{str(y): HOLIDAYS.format(y) for y in range(2016,2019)}}
    CACHE.mkdir(exist_ok=True,parents=True)
    data = {}
    for key,url in sources.items():
        path = CACHE/(key+'.json')
        if refresh or not path.exists():
            print('Downloading',key)
            with urlopen(url,timeout=45) as response:
                data[key] = json.load(response)
        else:
            data[key] = json.loads(path.read_text(encoding='utf8'))
    names = {}
    for year in ('2016','2017','2018'):
        if not data[year]: raise ValueError('Missing calendar '+year)
        for item in data[year]:
            if item['countryCode']!='BR' or not item['date'].startswith(year):
                raise ValueError('Unexpected holiday record')
            if item['global'] and 'Public' in item['types']:
                names.setdefault(item['date'],set()).add(item['localName'])
    w = data['sp']
    if w['timezone']!='America/Sao_Paulo' or w['daily_units']['precipitation_sum']!='mm':
        raise ValueError('Unexpected weather units or time zone')
    start,end = date(2016,9,1),date(2018,9,30)
    days = [(start+timedelta(days=i)).isoformat() for i in range((end-start).days+1)]
    if w['daily']['time']!=days: raise ValueError('Incomplete weather calendar')
    rows = []
    for day,mm in zip(days,w['daily']['precipitation_sum'],strict=True):
        if mm is None or not math.isfinite(mm) or mm<0: raise ValueError(day)
        rows.append((day,mm,' / '.join(sorted(names.get(day,[]))) or None))
    for key,obj in data.items():
        (CACHE/(key+'.json')).write_text(json.dumps(obj),encoding='utf8')
    return rows

def main(refresh):
    rows=calendar(refresh)
    engine=get_engine()
    with engine.begin() as conn:
        with conn.connection.driver_connection.cursor() as cur:
            cur.execute("""CREATE TABLE IF NOT EXISTS supply_chain.external_calendar(
                day date PRIMARY KEY, sp_precip_mm numeric NOT NULL CHECK(sp_precip_mm>=0),
                holiday_name text)""")
            cur.executemany("""INSERT INTO supply_chain.external_calendar VALUES (%s,%s,%s)
                ON CONFLICT(day) DO UPDATE SET sp_precip_mm=excluded.sp_precip_mm,
                holiday_name=excluded.holiday_name""",rows)
            cur.execute((ROOT/'sql'/'03_external.sql').read_text(encoding='utf8').split('-- CHECKS')[0])
            cur.execute("""SELECT (SELECT count(*) FROM supply_chain.fact_orders),count(*),
                count(distinct order_id),count(calendar_day),count(sp_precip_mm)
                FROM supply_chain.v_external_orders""")
            n,total,unique,covered,weather=cur.fetchone()
            if not (n==total==unique==covered and weather>0):
                raise ValueError(f'Check coverage: {n=} {total=} {unique=} {covered=} {weather=}')
            print('Orders:',total,'Unique:',unique,'Calendar matches:',covered,'Weather matches:',weather)
        report=pd.read_sql_query('SELECT * FROM supply_chain.v_external_summary ORDER BY comparison,segment',conn)
    target=ROOT/'data'/'processed'/'external_summary.csv'
    target.parent.mkdir(parents=True,exist_ok=True)
    report.to_csv(target,index=False)
    print(report.to_string(index=False))
    print('Saved',target)

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--refresh',action='store_true',help='Request new API responses')
    main(parser.parse_args().refresh)
