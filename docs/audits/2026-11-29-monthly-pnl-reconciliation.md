# Monthly P&L reconciliation dry-run verifier audit

Date: 2026-11-29
Scope: issue #48, offline synthetic fixtures only.

## Finding

Current `main` already contains the merged synthetic reviewer export package from PR #42. That package proves reviewer corrections, evidence references, original-versus-amended totals, reversible replacements, atomic output and deterministic packaging. It deliberately does not cover the older PR #39 acceptance areas: Main/Rukia cutoff overlap, duplicate export identity, missing cost basis, late reversal carry-forward, reminder/reversal queue drain, or an owner-signoff artifact. Draft PR #39 is conflicting and carries encrypted production-state churn, so this branch does not reuse its branch or live-state files.

## Implementation evidence

This branch adds a plaintext synthetic-only verifier and fixtures. The normal entry point is:

```bash
python3 tools/monthly_pnl_reconciliation_verify.py --out /tmp/pnl-reconcile --json
```

It proves:

- Main and Rukia rows at the exact UTC cutoff are included once; the post-cutoff row is excluded.
- Exact duplicate exports collapse; conflicting duplicate payloads surface as discrepancies without order-dependent output.
- Blank cost basis is explicit owner-review evidence and never treated as zero cost.
- A post-cutoff reversal of a signed sale carries forward without rewriting the signed month.
- Post-cutoff settlement evidence is explicit carry-forward evidence and is not counted as new signed-month P&L revenue.
- Reminder and reversal-recheck queue drain is idempotent; timeout retry and duplicate suppression are counted.
- Signoff artifacts are deterministic, checksummed and remain unsigned for Eric.
- Malformed, duplicate, reordered, stale, non-UTC, non-integer, timeout/retry, concurrent and crash-during-write cases are covered by tests.

Rate-limit and live marketplace/provider partial failures do not apply because the harness performs no network or live account operation. Production accounting is not changed.

## Validation

Exact commands and full applicable counts are recorded in the pull request. The only plaintext unittest module already present on `main` is `tests.test_monthly_pnl_export_package` because the rest of the repository is git-crypt encrypted in this checkout; the full applicable plaintext suite is that module plus the new verifier module.

## Owner handoff

Eric exports the real Main/Rukia CSVs, resolves missing costs and conflicting duplicates, confirms late-reversal and late-settlement treatment, and signs off manually.
