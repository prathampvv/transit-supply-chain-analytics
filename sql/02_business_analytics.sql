-- Transit | Run the whole file in supply_chain_db. Source tables are read only.
-- Views are live. Rates use 0-1 for Power BI percentage formatting.
BEGIN;
CREATE OR REPLACE VIEW supply_chain.v_orders AS
SELECT f.order_id, f.customer_id, f.seller_id, d.full_date AS purchase_date,
       date_trunc('month',d.full_date)::date AS purchase_month,
       r.route, r.seller_state, r.customer_state, r.is_interstate,
       f.total_order_value, f.total_freight, f.total_items,
       f.actual_delivery_days, f.estimated_delivery_days, f.delay_days,
       f.is_late, f.is_late::int AS late_flag, f.delayed_order_value,
       CASE WHEN f.delay_days <= 0 THEN 'On time or early'
            WHEN f.delay_days <= 3 THEN '1-3 days late'
            WHEN f.delay_days <= 7 THEN '4-7 days late'
            ELSE '8+ days late' END AS delivery_band
FROM supply_chain.fact_orders f
JOIN supply_chain.dim_date d USING(date_key)
JOIN supply_chain.dim_route r USING(route_id);

-- Calendar spine keeps missing months visible. Empty months have undefined rates.
CREATE OR REPLACE VIEW supply_chain.v_monthly AS
WITH calendar AS (
 SELECT DISTINCT date_trunc('month',full_date)::date AS purchase_month
 FROM supply_chain.dim_date
), totals AS (
 SELECT purchase_month, count(*) AS orders, sum(late_flag) AS late_orders,
        sum(total_order_value) AS merchandise_brl, sum(delayed_order_value) AS delayed_brl
 FROM supply_chain.v_orders GROUP BY 1
), series AS (
 SELECT purchase_month, coalesce(orders,0) AS orders, coalesce(late_orders,0) AS late_orders,
        coalesce(merchandise_brl,0) AS merchandise_brl, coalesce(delayed_brl,0) AS delayed_brl,
        late_orders::numeric/nullif(orders,0) AS late_rate
 FROM calendar LEFT JOIN totals USING(purchase_month)
)
SELECT *, 100*(late_rate-lag(late_rate) OVER (ORDER BY purchase_month)) AS change_pp,
       CASE WHEN count(*) OVER w=3 THEN
       sum(late_orders) OVER w / nullif(sum(orders) OVER w,0) END AS rolling_3m_rate
FROM series WINDOW w AS (ORDER BY purchase_month ROWS BETWEEN 2 PRECEDING AND CURRENT ROW);

-- Rank only sellers with at least 50 orders. A high rate is a review signal.
CREATE OR REPLACE VIEW supply_chain.v_seller_risk AS
WITH sellers AS (
 SELECT seller_id,count(*) AS orders,sum(late_flag) AS late_orders,
        avg(late_flag) AS late_rate,sum(delayed_order_value) AS delayed_brl
 FROM supply_chain.v_orders GROUP BY seller_id HAVING count(*)>=50
)
SELECT *,dense_rank() OVER(ORDER BY late_rate DESC) AS risk_rank FROM sellers;

-- All sellers with late deliveries, including the seller who crosses 80%.
CREATE OR REPLACE VIEW supply_chain.v_pareto AS
WITH counts AS (
 SELECT seller_id,count(*) AS late_orders FROM supply_chain.v_orders
 WHERE is_late GROUP BY seller_id
), running AS (
 SELECT *,row_number() OVER w AS position,
        sum(late_orders) OVER w AS cumulative_late, sum(late_orders) OVER() AS total_late
 FROM counts WINDOW w AS (ORDER BY late_orders DESC,seller_id ROWS UNBOUNDED PRECEDING)
)
SELECT *, cumulative_late/total_late AS cumulative_share,
       cumulative_late-late_orders < 0.8*total_late AS in_first_80
FROM running;

CREATE OR REPLACE VIEW supply_chain.v_routes AS
SELECT seller_state, customer_state, route, count(*) AS orders, sum(late_flag) AS late_orders,
       avg(late_flag) AS late_rate, avg(delay_days) FILTER(WHERE is_late) AS mean_days_late,
       sum(total_order_value) AS merchandise_brl, sum(delayed_order_value) AS delayed_brl
FROM supply_chain.v_orders GROUP BY 1,2,3;

-- Promised calendar date is the service target. No contractual penalty assumed.
CREATE OR REPLACE VIEW supply_chain.v_sla AS
SELECT delivery_band,count(*) AS orders,sum(total_order_value) AS merchandise_brl,
       count(*)/sum(count(*)) OVER() AS order_share
FROM supply_chain.v_orders GROUP BY 1;
COMMIT;

-- Run individual queries below after installation. pgAdmin may show only the last result.
-- A. Which busy month had the highest late rate?
SELECT purchase_month,orders,late_orders,round(100*late_rate,2) AS late_pct,
       round(change_pp,2) AS change_pp,round(100*rolling_3m_rate,2) AS rolling_pct
FROM supply_chain.v_monthly WHERE orders>=1000 ORDER BY late_rate DESC LIMIT 5;
-- B. Which sellers merit investigation?
SELECT * FROM supply_chain.v_seller_risk ORDER BY risk_rank,orders DESC,seller_id LIMIT 10;
-- C. How concentrated are delays?
SELECT count(*) FILTER(WHERE in_first_80) AS sellers_to_80,
       sum(late_orders) FILTER(WHERE in_first_80) AS covered_delays,
       count(*) AS sellers_with_delays,
       (SELECT count(DISTINCT seller_id) FROM supply_chain.v_orders) AS active_sellers
FROM supply_chain.v_pareto;
-- D. Which routes carried the most late merchandise by value?
SELECT route,orders,late_orders,round(100*late_rate,2) AS late_pct,delayed_brl
FROM supply_chain.v_routes ORDER BY delayed_brl DESC LIMIT 5;
-- E. How severe were delays?
SELECT * FROM supply_chain.v_sla ORDER BY orders DESC;
-- F. Reconcile with Step 41.
SELECT count(*) AS orders,count(DISTINCT order_id) AS unique_orders,
       sum(late_flag) AS late_orders,sum(total_order_value) AS merchandise_brl,
       sum(delayed_order_value) AS delayed_brl FROM supply_chain.v_orders;
