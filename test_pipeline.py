import unittest,sqlite3,json
import pandas as pd
from pathlib import Path
class Pipeline(unittest.TestCase):
    def test_outputs(self):
        o=pd.read_csv('output/orders.csv')
        m=json.loads(Path('output/metrics.json').read_text())
        self.assertEqual(len(o),m['test'])
        self.assertTrue(o.order_id.is_unique and o.risk.between(0,1).all())
        self.assertTrue((o.remaining>0).all() and (o.dispatch>='2018-06-01').all())
        self.assertAlmostEqual(o[o.review==1].late.mean(),m['precision'])
        self.assertAlmostEqual(o.value.dot(o.risk),o.exposure.sum(),places=5)
        with sqlite3.connect('output/risk.db') as db:
            self.assertEqual(db.execute('select sum(n) from routes').fetchone()[0],len(o))
        self.assertEqual(len(pd.read_csv('output/shap_top50.csv')),50)
        self.assertNotIn('@ROWS@',Path('output/dashboard.html').read_text(encoding='utf8'))
if __name__=='__main__': unittest.main()
