from __future__ import annotations
import math
from typing import Any
S='inventory-haircut-fixture/v1'; A='inventory-haircut-month-end-audit/v1'
CAT={'ordinary','rare-pattern','applied-craft','low-volume'}; LIQ={'high':0.01,'medium':0.03,'low':0.08}; RISK={'low':0.01,'medium':0.04,'high':0.10}
def num(v,n,null=False):
 if v is None and null:return None
 if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(float(v)):raise ValueError(n)
 return float(v)
def validate(r):
 if r.get('category') not in CAT:raise ValueError('category')
 if r.get('liquidity') not in LIQ:raise ValueError('liquidity')
 if r.get('risk') not in RISK:raise ValueError('risk')
 out={k:r.get(k) for k in ['item_id','category','liquidity','risk']}
 if not isinstance(out['item_id'],str) or not out['item_id']:raise ValueError('item_id')
 for k in ['acquisition_price','external_price']:out[k]=num(r.get(k),k,True)
 for k in ['stale_days','trade_hold_days','time_to_exit_days']:
  out[k]=num(r.get(k),k)
  if out[k]<0:raise ValueError(k)
 out['fee_bps']=num(r.get('fee_bps'),'fee_bps')
 if not 0<=out['fee_bps']<=10000:raise ValueError('fee_bps')
 return out
def build_inventory_haircut_model(fixture:dict[str,Any],as_of:str)->dict[str,Any]:
 if not isinstance(fixture,dict) or fixture.get('schema')!=S or not isinstance(fixture.get('rows'),list):raise ValueError('schema')
 seen=set(); rows=[]
 for raw in fixture['rows']:
  r=validate(dict(raw))
  if r['item_id'] in seen:raise ValueError('duplicate item_id')
  seen.add(r['item_id'])
  if r['external_price'] is None or r['acquisition_price'] is None:
   rows.append({**r,'internal_book_value':r['acquisition_price'],'haircuts':{},'total_haircut_percent':None,'expected_cash_exit':None,'decision':'unresolved'});continue
  fee=r['external_price']*r['fee_bps']/10000
  stale=r['external_price']*min(.02*r['stale_days'],.15)
  hold=r['external_price']*min(.005*r['trade_hold_days'],.08)
  liq=r['external_price']*LIQ[r['liquidity']]
  risk=r['external_price']*RISK[r['risk']]
  time=r['external_price']*min(.002*r['time_to_exit_days'],.08)
  cuts={'fee':round(fee,2),'stale_price':round(stale,2),'trade_hold':round(hold,2),'liquidity':round(liq,2),'fraud_or_mismatch_risk':round(risk,2),'time_to_exit':round(time,2)}
  exitv=max(0,r['external_price']-sum(cuts.values()));book=max(0,r['external_price']-(liq+risk+stale))
  rows.append({**r,'internal_book_value':round(book,2),'haircuts':cuts,'total_haircut_percent':round((1-exitv/r['external_price'])*100,2) if r['external_price'] else None,'expected_cash_exit':round(exitv,2),'decision':'paper-review' if exitv>=r['acquisition_price'] else 'paper-avoid'})
 return {'schema':'inventory-haircut-report/v1','as_of':as_of,'paper_only':True,'rows':rows,'category_comparison':{c:sum(1 for x in rows if x['category']==c) for c in sorted(CAT)}}
def write_month_end_audit(report):
 rows=report['rows'];priced=[x for x in rows if x['expected_cash_exit'] is not None]
 return {'schema':A,'as_of':report['as_of'],'paper_only':True,'row_count':len(rows),'unresolved_count':len(rows)-len(priced),'total_acquisition_price':round(sum(x['acquisition_price'] or 0 for x in rows),2),'total_internal_book_value':round(sum(x['internal_book_value'] or 0 for x in rows),2),'total_expected_cash_exit':round(sum(x['expected_cash_exit'] or 0 for x in priced),2),'categories':report['category_comparison']}
