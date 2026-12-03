import json, unittest
from inventory_haircut_model import build_inventory_haircut_model, write_month_end_audit

def row(**kw):
 d={"item_id":"ordinary","category":"ordinary","acquisition_price":100,"external_price":110,"fee_bps":1000,"stale_days":0,"trade_hold_days":0,"liquidity":"high","risk":"low","time_to_exit_days":2};d.update(kw);return d
class T(unittest.TestCase):
 def test_dimensions_and_categories(self):
  rows=[row(),row(item_id='rare',category='rare-pattern',liquidity='medium',time_to_exit_days=7),row(item_id='craft',category='applied-craft',external_price=130),row(item_id='low',category='low-volume',liquidity='low',risk='high',time_to_exit_days=30)]
  out=build_inventory_haircut_model({'schema':'inventory-haircut-fixture/v1','rows':rows},as_of='2026-11-30')
  self.assertEqual(len(out['rows']),4);self.assertEqual({x['category'] for x in out['rows']},{'ordinary','rare-pattern','applied-craft','low-volume'})
  a=out['rows'][0];self.assertEqual(a['acquisition_price'],100);self.assertNotEqual(a['internal_book_value'],a['expected_cash_exit']);self.assertIn('fee',a['haircuts'])
 def test_stale_hold_liquidity_risk_time_increase_haircut(self):
  plain=build_inventory_haircut_model({'schema':'inventory-haircut-fixture/v1','rows':[row()]},as_of='2026-11-30')['rows'][0]
  risky=build_inventory_haircut_model({'schema':'inventory-haircut-fixture/v1','rows':[row(stale_days=7,trade_hold_days=8,liquidity='low',risk='high',time_to_exit_days=30)]},as_of='2026-11-30')['rows'][0]
  self.assertLess(risky['expected_cash_exit'],plain['expected_cash_exit']);self.assertGreater(risky['total_haircut_percent'],plain['total_haircut_percent'])
 def test_missing_or_invalid_never_prices(self):
  out=build_inventory_haircut_model({'schema':'inventory-haircut-fixture/v1','rows':[row(external_price=None)]},as_of='2026-11-30')
  self.assertIsNone(out['rows'][0]['expected_cash_exit']);self.assertEqual(out['rows'][0]['decision'],'unresolved')
  with self.assertRaises(ValueError): build_inventory_haircut_model({'schema':'inventory-haircut-fixture/v1','rows':[row(fee_bps=-1)]},as_of='2026-11-30')
 def test_duplicate_and_unknown_values_rejected(self):
  with self.assertRaises(ValueError): build_inventory_haircut_model({'schema':'inventory-haircut-fixture/v1','rows':[row(),row()]},as_of='2026-11-30')
  with self.assertRaises(ValueError): build_inventory_haircut_model({'schema':'inventory-haircut-fixture/v1','rows':[row(liquidity='unknownish')]},as_of='2026-11-30')
 def test_fixture_and_month_end_audit(self,):
  f=json.load(open('tests/fixtures/inventory_haircut_v1.json'));out=build_inventory_haircut_model(f,as_of='2026-11-30')
  audit=write_month_end_audit(out);self.assertEqual(audit['schema'],'inventory-haircut-month-end-audit/v1');self.assertEqual(audit['row_count'],4);self.assertIn('total_expected_cash_exit',audit)
if __name__=='__main__':unittest.main()
