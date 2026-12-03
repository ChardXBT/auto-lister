# Inventory haircut and buyer-risk model

Fixture-only paper model. All haircut rates/caps are explicit synthetic fixture assumptions, not owner pricing decisions or recommendations. Acquisition price, internal book value and expected cash exit remain separate. Expected cash exit subtracts explicit fee, stale-price, trade-hold, liquidity, fraud/mismatch-risk and time-to-exit haircuts. Missing external or acquisition evidence is unresolved and never priced as zero; no internal book value is invented for unresolved rows. Negative prices, invalid dates and missing assumptions are rejected. Categories covered: ordinary, rare-pattern, applied-craft and low-volume.

Month-end audit export schema: `inventory-haircut-month-end-audit/v1` with row counts, unresolved count, totals and category counts. Falsifiable experiment: feed the fixture through any future implementation; it fails if categories collapse, unresolved rows price, or expected cash exit equals acquisition/book value without itemized haircuts.

Isolated smoke: `python3 inventory_haircut_model.py tests/fixtures/inventory_haircut_v1.json 2026-11-30` exits with `inventory-haircut-e2e rows=4 ok`.
