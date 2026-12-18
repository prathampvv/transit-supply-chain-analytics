"""Run python src/warehouse.py from Transit after Step 37."""
from pathlib import Path
import logging
import pandas as pd
from database import get_engine

ROOT = Path(__file__).resolve().parents[1]
CSV = ROOT / 'data' / 'processed' / 'cleaned_orders.csv'
RENAME = dict(order_purchase_timestamp='purchase_timestamp',
              order_approved_at='approved_timestamp',
              order_delivered_carrier_date='carrier_delivery_date',
              order_delivered_customer_date='customer_delivery_date',
              order_estimated_delivery_date='estimated_delivery_date')
EXTRA = 'customer_unique_id customer_zip_code_prefix customer_city customer_state seller_zip_code_prefix seller_city seller_state'.split()
FIELDS = ('order_id customer_id seller_id purchase_timestamp approved_timestamp '
          'carrier_delivery_date customer_delivery_date estimated_delivery_date '
          'total_order_value total_freight total_items actual_delivery_days '
          'estimated_delivery_days delay_days is_late delayed_order_value freight_percentage').split()

def read_orders():
    df = pd.read_csv(CSV, dtype=str, keep_default_na=False).rename(columns=RENAME)
    df = df[FIELDS + EXTRA].copy()
    required = df.drop(columns=['approved_timestamp','carrier_delivery_date'])
    if df.empty or required.eq('').any().any() or not df.order_id.is_unique:
        raise ValueError('Check empty file, missing fields or duplicate order IDs')
    for col in ['seller_zip_code_prefix','customer_zip_code_prefix']:
        df[col] = df[col].str.replace(r'\.0$', '', regex=True).str.zfill(5)
    return df

def upsert(cur, table, columns, key, query):
    # Only internal schema constants are used as SQL identifiers.
    cols = columns.split()
    changes = [c for c in cols if c not in key.split(',')]
    assignments = ', '.join(f'{c}=excluded.{c}' for c in changes)
    differs = ' OR '.join(f't.{c} IS DISTINCT FROM excluded.{c}' for c in changes)
    cur.execute(f"""INSERT INTO supply_chain.{table} AS t ({','.join(cols)})
                    {query} ON CONFLICT ({key}) DO UPDATE SET {assignments}
                    WHERE {differs}""")
    logging.info('%s inserted or updated %d', table, cur.rowcount)

def load(cur, df):
    cur.execute("""CREATE TEMP TABLE stage ON COMMIT DROP AS
                   SELECT * FROM supply_chain.fact_orders WITH NO DATA""")
    for col in EXTRA:
        cur.execute(f'ALTER TABLE stage ADD COLUMN {col} text')
    with cur.copy(f"COPY stage ({','.join(FIELDS + EXTRA)}) FROM STDIN WITH (FORMAT CSV)") as stream:
        for start in range(0,len(df),10000):
            stream.write(df.iloc[start:start+10000].to_csv(index=False,header=False,lineterminator='\n'))
    cur.execute("""SELECT count(*) FROM stage WHERE
        is_late <> (delay_days > 0) OR delay_days <> actual_delivery_days-estimated_delivery_days
        OR total_order_value <= 0 OR total_items <= 0
        OR delayed_order_value <> CASE WHEN is_late THEN total_order_value ELSE 0 END""")
    if cur.fetchone()[0]:
        raise ValueError('Invalid delivery labels, quantities or values')
    for kind in ['customer','seller']:
        columns = [kind+'_id'] + [c for c in EXTRA if c.startswith(kind+'_')]
        upsert(cur,'dim_'+kind,' '.join(columns),columns[0],
               'SELECT DISTINCT '+','.join(columns)+' FROM stage')
    upsert(cur,'dim_route','seller_state customer_state route is_interstate','seller_state,customer_state',
           """SELECT DISTINCT seller_state,customer_state,seller_state || ' → ' || customer_state,
              seller_state<>customer_state FROM stage""")
    upsert(cur,'dim_date','date_key full_date day month month_name quarter year weekday is_weekend','date_key',
           """SELECT to_char(d,'YYYYMMDD')::int,d::date,extract(day from d),extract(month from d),
              to_char(d,'FMMonth'),extract(quarter from d),extract(year from d),to_char(d,'FMDay'),
              extract(isodow from d)>=6 FROM generate_series(
              (SELECT min(purchase_timestamp)::date FROM stage)::timestamp,
              (SELECT max(purchase_timestamp)::date FROM stage)::timestamp,interval '1 day') as dates(d)""")
    cur.execute("""UPDATE stage s SET date_key=to_char(s.purchase_timestamp,'YYYYMMDD')::int,
                   route_id=r.route_id FROM supply_chain.dim_route r
                   WHERE s.seller_state=r.seller_state AND s.customer_state=r.customer_state""")
    cols = FIELDS + ['date_key','route_id']
    upsert(cur,'fact_orders',' '.join(cols),'order_id','SELECT '+','.join(cols)+' FROM stage')
    cur.execute("""SELECT count(*),sum(f.total_order_value),count(*) FILTER (WHERE f.is_late),
                   sum(s.total_order_value),count(*) FILTER (WHERE s.is_late)
                   FROM stage s JOIN supply_chain.fact_orders f USING(order_id)""")
    n,amount,late,expected,labels = cur.fetchone()
    if n != len(df) or amount != expected or late != labels:
        raise ValueError('Order reconciliation failed')
    return n,amount,late

def main():
    (ROOT/'logs').mkdir(exist_ok=True)
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(message)s',
        handlers=[logging.StreamHandler(),logging.FileHandler(ROOT/'logs'/'warehouse.log',encoding='utf8')])
    engine = get_engine()
    try:
        df = read_orders()
        with engine.begin() as conn:
            with conn.connection.driver_connection.cursor() as cur:
                result = load(cur,df)
        logging.info('Committed and verified %d orders | BRL %s | %d late',*result)
    except Exception as exc:
        logging.error('Load failed (%s). Check CSV and database settings.',type(exc).__name__)
        raise
    finally:
        engine.dispose()

if __name__ == '__main__':
    main()
