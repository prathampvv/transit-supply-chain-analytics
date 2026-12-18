-- Executed by external_data.py after loading the calendar.
CREATE OR REPLACE VIEW supply_chain.v_external_orders AS
SELECT o.*, s.seller_city, c.day AS calendar_day, c.holiday_name,
       CASE WHEN c.day IS NOT NULL THEN c.holiday_name IS NOT NULL END AS is_holiday,
       CASE WHEN o.seller_state='SP' AND lower(trim(s.seller_city)) IN ('sao paulo','são paulo')
            THEN c.sp_precip_mm END AS sp_precip_mm
FROM supply_chain.v_orders o
LEFT JOIN supply_chain.dim_seller s USING(seller_id)
LEFT JOIN supply_chain.external_calendar c ON c.day=o.purchase_date;

CREATE OR REPLACE VIEW supply_chain.v_external_summary AS
WITH groups AS (
 SELECT 'SP city precipitation' AS comparison,
        CASE WHEN sp_precip_mm>=10 THEN '10+ mm' ELSE 'Under 10 mm' END AS segment,
        late_flag, delayed_order_value FROM supply_chain.v_external_orders WHERE sp_precip_mm IS NOT NULL
 UNION ALL
 SELECT 'Brazil calendar',CASE WHEN is_holiday THEN 'Holiday' ELSE 'Other day' END,
        late_flag,delayed_order_value FROM supply_chain.v_external_orders WHERE is_holiday IS NOT NULL
)
SELECT comparison,segment,count(*) AS orders,sum(late_flag) AS late_orders,
       round(100*avg(late_flag),2) AS late_pct,sum(delayed_order_value) AS delayed_brl
FROM groups GROUP BY 1,2;
-- CHECKS
SELECT * FROM supply_chain.v_external_summary ORDER BY comparison,segment;
SELECT purchase_month, count(*) AS orders, round(100*avg(late_flag),2) AS late_pct
FROM supply_chain.v_external_orders WHERE purchase_month IN ('2018-02-01','2018-03-01')
GROUP BY 1 ORDER BY 1;
