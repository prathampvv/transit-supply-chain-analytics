CREATE UNIQUE INDEX order_key ON orders(order_id);
DROP VIEW IF EXISTS routes;
CREATE VIEW routes AS
SELECT month,route,count(*) n,sum(value) sales,sum(exposure) exposure,
sum(late) late,sum(review) flagged,sum(review*late) hits,sum(unusual) unusual,
sum(value*late) late_value,avg(risk) risk,sum(units) units
FROM orders GROUP BY month,route;
DROP VIEW IF EXISTS suppliers;
CREATE VIEW suppliers AS
WITH summary AS (
 SELECT seller_id,count(*) n,sum(value) sales,sum(exposure) exposure,
 sum(units)/92.0 daily_units,sum(value)/sum(units) unit_price,avg(late) late_rate
 FROM orders GROUP BY seller_id)
SELECT *, dense_rank() over(order by exposure desc) priority FROM summary;
DROP VIEW IF EXISTS weather;
CREATE VIEW weather AS SELECT CASE WHEN sp_rain_mm>=10 THEN '10+ mm' ELSE 'Under 10 mm' END rainfall,
count(*) n,avg(late) late_rate FROM orders WHERE sp_rain_mm IS NOT NULL GROUP BY 1;
DROP VIEW IF EXISTS calibration;
CREATE VIEW calibration AS SELECT cast(risk*20 as integer)*5 lower_pct,
count(*) n,avg(risk) predicted,avg(late) observed FROM orders GROUP BY 1 ORDER BY 1;
