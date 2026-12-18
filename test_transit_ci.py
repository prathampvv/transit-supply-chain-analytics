"""Offline integration test. Never writes to the project's data or output."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd


class TransitCI(unittest.TestCase):
    def test_risk_to_action_plan(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            phase5 = root / "output/phase5"
            data = root / "data/processed"
            for folder in (phase5, data, root / "src"):
                folder.mkdir(parents=True)
            rows = []
            for i in range(80):
                month = "07" if i < 40 else "08"
                rows.append(dict(order_id=f"T{i}", dispatch=f"2018-{month}-01",
                                 due=f"2018-{month}-10", risk_score=(i % 40 + 1)/41,
                                 model="Logistic", late_flag=int(i % 5 == 4),
                                 total_order_value=100+i, unusual=int(i % 17 == 0),
                                 route="SP to RJ", review=0, weighted_brl=0))
            predictions = pd.DataFrame(rows)
            predictions.to_csv(phase5 / "predictions.csv", index=False)
            predictions[["order_id"]].assign(seller_id="S1").to_csv(
                data / "cleaned_orders.csv", index=False)
            pd.DataFrame([dict(order_id="T79", baseline=.2, cost=.1, days=.3,
                               units=-.2)]).to_csv(phase5 / "explanations.csv", index=False)
            for script, args in [("risk_lab.py", []), ("ai_brief.py", ["--offline"])]:
                path = shutil.copy(Path(__file__).resolve().parent / "src" / script, root / "src")
                subprocess.run([sys.executable, path, *args], cwd=root, check=True,
                               timeout=90, env=dict(os.environ, MPLBACKEND="Agg"))
            aug = pd.read_csv(root / "output/phase6/august_orders.csv")
            self.assertEqual(set(aug.order_id),set(predictions.order_id.iloc[40:]))
            self.assertEqual(len(aug),40)
            self.assertTrue(aug.adjusted.between(0,1).all())
            self.assertEqual((aug.priority == "High").sum(),4)
            sim = pd.read_csv(root / "output/phase6/scenarios.csv")
            self.assertEqual(len(sim),9)
            self.assertTrue((sim.reviewed <= sim.capacity_pct * .4).all())
            sellers = pd.read_csv(root / "output/phase7/seller_watchlist.csv")
            self.assertEqual(sellers.late.sum(),8)
            plan = pd.read_csv(root / "output/phase7/action_plan.csv")
            self.assertEqual(len(plan),3)
            self.assertTrue(plan[["owner","action","measure","source"]].notna().all().all())
            self.assertTrue(plan.source.str.contains("offline",case=False).all())
