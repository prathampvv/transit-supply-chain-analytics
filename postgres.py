"""Optional PostgreSQL snapshot sync. Requires psycopg[binary]."""
import os
import psycopg
with psycopg.connect(os.environ['DATABASE_URL']) as conn, conn.cursor() as cur:
    cur.execute("""
    CREATE SCHEMA IF NOT EXISTS transit;
    SET search_path TO transit;
    CREATE TABLE IF NOT EXISTS dim_route(route text PRIMARY KEY, origin text, destination text);
    CREATE TABLE IF NOT EXISTS dim_seller(seller_id text PRIMARY KEY);
    CREATE TABLE IF NOT EXISTS dim_day(dispatch date PRIMARY KEY, month text);
    CREATE TEMP TABLE stage(order_id text PRIMARY KEY, day date, dispatch date, remaining int,
    handling int, month text, seller_id text, route text, units int, value numeric, freight numeric,
    promise int, risk double precision, exposure double precision, review int, unusual int, late int, sp_rain_mm double precision);
    """)
    with cur.copy('COPY stage FROM STDIN WITH (FORMAT CSV, HEADER TRUE)') as cp:
        cp.write(open('output/orders.csv','rb').read())
    cur.execute("""
    INSERT INTO dim_route SELECT DISTINCT route,left(route,2),right(route,2) FROM stage ON CONFLICT DO NOTHING;
    INSERT INTO dim_seller SELECT DISTINCT seller_id FROM stage ON CONFLICT DO NOTHING;
    INSERT INTO dim_day SELECT DISTINCT dispatch,month FROM stage ON CONFLICT DO NOTHING;
    CREATE TABLE IF NOT EXISTS fact_order(order_id text PRIMARY KEY,dispatch date REFERENCES dim_day,
    seller_id text REFERENCES dim_seller,route text REFERENCES dim_route,units int,value numeric,
    risk double precision, exposure double precision, review int, late int, unusual int);
    DELETE FROM fact_order f WHERE NOT EXISTS (SELECT FROM stage s WHERE s.order_id=f.order_id);
    INSERT INTO fact_order SELECT order_id,dispatch,seller_id,route,units,value,risk,exposure,review,late,unusual FROM stage
    ON CONFLICT(order_id) DO UPDATE SET dispatch=excluded.dispatch,seller_id=excluded.seller_id,
    route=excluded.route,units=excluded.units,value=excluded.value,risk=excluded.risk,exposure=excluded.exposure,
    review=excluded.review,late=excluded.late,unusual=excluded.unusual;
    """)
