"""Run directly for local CSV checks, add --db for PostgreSQL.
Unittest discovery runs independent regression checks without private data.
"""
import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
LOCAL = __name__ == "__main__"
DB = LOCAL and "--db" in sys.argv


def validate(frame, required, key=None, probabilities=(), amounts=()):
    missing = set(required.split()) - set(frame.columns)
    if missing or frame.empty:
        raise ValueError(f"Empty dataset or missing columns {sorted(missing)}")
    for col in required.split():
        if frame[col].isna().any() or frame[col].astype(str).str.strip().eq("").any():
            raise ValueError(f"Missing value in {col}")
    if key and frame[key].duplicated().any():
        raise ValueError(f"Duplicate {key}")
    for col in (*probabilities, *amounts):
        x = pd.to_numeric(frame[col], errors="raise")
        if not np.isfinite(x).all() or (x < 0).any() or (col in probabilities and (x > 1).any()):
            raise ValueError(f"Invalid range for {col}")


class Regression(unittest.TestCase):
    def test_valid_boundaries(self):
        validate(pd.DataFrame({"id":[1,2],"risk":[0,1]}),"id risk","id",("risk",))

    def test_corrupt_data_rejected(self):
        for col, value in [("id",1),("id"," "),("risk",1.1),("risk",np.nan),
                           ("risk",-0.1),("amount",-1),("amount",np.inf)]:
            with self.subTest(column=col,value=value), self.assertRaises(ValueError):
                d = {"id":[1,2],"risk":[0,1],"amount":[3,4]}
                d[col][1] = value
                validate(pd.DataFrame(d),"id risk amount","id",("risk",),("amount",))

    def test_missing_column(self):
        with self.assertRaises(ValueError):
            validate(pd.DataFrame({"id":[1]}),"id risk")


@unittest.skipUnless(LOCAL,"Local export checks: run python test_transit_quality.py")
class Exports(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.orders = pd.read_csv(ROOT/"data/processed/cleaned_orders.csv")
        cls.pred = pd.read_csv(ROOT/"output/phase5/predictions.csv")
        cls.aug = pd.read_csv(ROOT/"output/phase6/august_orders.csv")

    def test_orders(self):
        d = self.orders
        validate(d,"order_id seller_id seller_state customer_state order_purchase_timestamp order_delivered_customer_date order_estimated_delivery_date is_late total_order_value delayed_order_value total_freight",
                 "order_id", amounts=("total_order_value","delayed_order_value","total_freight"))
        self.assertTrue(d.is_late.isin([0,1]).all())
        np.testing.assert_allclose(d.delayed_order_value,d.total_order_value*d.is_late,atol=.005)

    def test_delivery_dates(self):
        d = self.orders
        purchase = pd.to_datetime(d.order_purchase_timestamp,errors="raise")
        for col in ("order_delivered_customer_date","order_estimated_delivery_date"):
            dates = pd.to_datetime(d[col],errors="raise")
            self.assertTrue(dates.ge(purchase).all(),col)

    def test_predictions(self):
        p = self.pred
        validate(p,"order_id model dispatch purchase_date due risk_score late_flag review",
                 "order_id",("risk_score",))
        self.assertTrue(p.order_id.isin(self.orders.order_id).all())
        self.assertTrue(p[["late_flag","review"]].isin([0,1]).all().all())
        sent = pd.to_datetime(p.dispatch)
        self.assertTrue((sent.ge(pd.to_datetime(p.purchase_date)) & sent.lt(pd.to_datetime(p.due))).all())

    def test_model_results(self):
        m = pd.read_csv(ROOT/"output/phase5/metrics.csv")
        validate(m,"phase model selected orders reviewed late caught precision recall roc_auc",
                 probabilities=("precision","recall","roc_auc"))
        self.assertFalse(m.duplicated(["phase","model"]).any())
        for phase in ("validation","test"):
            rows = m[m.phase == phase]
            self.assertEqual(set(rows.model),{"Logistic","Forest","XGBoost"})
            selected = rows[rows.selected == True]
            self.assertEqual(len(selected),1)
            self.assertEqual(set(self.pred.model),set(selected.model))
        t = selected.iloc[0]
        p = self.pred
        hits = (p.review * p.late_flag).sum()
        self.assertEqual((t.orders,t.reviewed,t.late,t.caught),
                         (len(p),p.review.sum(),p.late_flag.sum(),hits))
        self.assertAlmostEqual(t.precision,hits/t.reviewed,places=5)
        self.assertAlmostEqual(t.recall,hits/t.late,places=5)

    def test_august(self):
        a = self.aug
        validate(a,"order_id route dispatch priority late_flag total_order_value risk_score adjusted unusual",
                 "order_id",("risk_score","adjusted"),("total_order_value",))
        self.assertTrue(a.priority.isin(["High","Medium","Low"]).all())
        self.assertTrue(a[["late_flag","unusual"]].isin([0,1]).all().all())
        p = self.pred[self.pred.dispatch.str.startswith("2018-08")].set_index("order_id")
        self.assertEqual(set(a.order_id),set(p.index))
        for col in ("risk_score","late_flag","total_order_value"):
            np.testing.assert_allclose(a[col],p.loc[a.order_id,col])

    def test_sellers(self):
        s = pd.read_csv(ROOT/"output/phase7/seller_watchlist.csv")
        validate(s,"seller_id alias orders late late_rate late_brl","seller_id",("late_rate",),("late_brl",))
        self.assertTrue(s.alias.is_unique and (s.orders>0).all())
        np.testing.assert_allclose(s.late_rate,s.late/s.orders,atol=.00005)
        counts = self.aug.merge(self.orders[["order_id","seller_id"]],on="order_id").groupby("seller_id").late_flag.agg(["size","sum"])
        np.testing.assert_array_equal(s[["orders","late"]].values,counts.loc[s.seller_id].values)

    def test_action_plan(self):
        d = pd.read_csv(ROOT/"output/phase7/action_plan.csv")
        validate(d,"owner action measure source","action")
        self.assertEqual(len(d),3)
        self.assertEqual(d.source.nunique(),1)

    @unittest.skipUnless(DB,"Add --db for read-only PostgreSQL checks")
    def test_warehouse(self):
        from src.database import get_engine
        engine = get_engine()
        try:
            with engine.connect() as conn:
                conn.exec_driver_sql("SET TRANSACTION READ ONLY")
                conn.exec_driver_sql("SET LOCAL statement_timeout = '30s'")
                for table in ("fact_orders","v_external_orders"):
                    ids = conn.exec_driver_sql("SELECT order_id FROM supply_chain."+table).scalars().all()
                    self.assertEqual(len(ids),len(set(ids)),table)
                    self.assertEqual(set(map(str,ids)),set(self.orders.order_id),table)
        finally:
            engine.dispose()


if LOCAL:
    if DB:
        sys.argv.remove("--db")
    unittest.main(verbosity=2)
