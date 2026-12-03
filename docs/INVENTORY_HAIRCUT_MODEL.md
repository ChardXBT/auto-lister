# Inventory haircut and buyer-risk model

Fixture-only paper model. Acquisition price, internal book value and expected cash exit remain separate. Expected cash exit subtracts explicit fee, stale-price, trade-hold, liquidity, fraud/mismatch-risk and time-to-exit haircuts. Missing external or acquisition evidence is unresolved and never priced as zero. Categories covered: ordinary, rare-pattern, applied-craft and low-volume.

Month-end audit export schema: `inventory-haircut-month-end-audit/v1` with row counts, unresolved count, totals and category counts. Falsifiable experiment: feed the fixture through any future implementation; it fails if categories collapse, unresolved rows price, or expected cash exit equals acquisition/book value without itemized haircuts.
