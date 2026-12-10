# Monthly P&L reversal and missing-cost resync idempotency

Date: 2026-12-10
Issue: #62
Base: `main` at `7d086becbda50064d3ab431475618c8cc2e64ecb`

## Scope

This audit uses only synthetic fixture rows and generated local output. It does not read live CSV exports, production queues, account data, secrets, prices, marketplace state or network resources. It does not modify production accounting behavior.

Related open work was checked before recording a baseline:

- PR #58 (`7779b95d3079353e924018920a4c7829c90c9fa5`) is the closest overlapping task. It adds a synthetic two-account reconciliation dry-run verifier. I did not modify that branch.
- PR #39 covers an earlier fixture proof for cutoff overlap, late reversals, duplicate exports and reminder queue shape. It is owner-blocked on an unlocked real checker comparison.
- PR #67 covers export publication restart state, not reconciliation keys or missing-cost semantics.
- PR #68 covers report assembly latency/memory, not reconciliation correctness.

Because PR #58 already covers much of the CSV-shaped boundary, this report is limited to cross-checking that evidence and the uncovered repeated-resync/approved-correction invariant present on `main`.

## Independent verification of overlapping PR #58 evidence

The PR #58 plaintext verifier files and fixtures were copied read-only into `/tmp/al-pr58-verify` at head `7779b95d3079353e924018920a4c7829c90c9fa5`; no branch was modified.

Commands:

```text
cd /tmp/al-pr58-verify
python3 -m unittest tests/test_monthly_pnl_reconciliation_verify.py -v
Ran 13 tests in 0.773s
OK

python3 tools/monthly_pnl_reconciliation_verify.py --out /tmp/al-pr58-normal --json
exit 0
```

Relevant verified behavior in that draft verifier:

- exact reconciliation identity is `(account, transaction_id, asset_id)`;
- `export_batch` is excluded from the payload digest;
- exact duplicate rows collapse instead of double-counting;
- conflicting duplicate payloads produce `conflicting_duplicate` evidence;
- blank cost basis produces `missing_cost` evidence and is never treated as zero cost;
- post-cutoff reversals and settlements carry forward without rewriting signed-month rows;
- malformed rows, missing files, empty files, duplicate headers and stale signoff shape fail closed;
- repeated, reordered and concurrent runs produce deterministic local artifacts.

That is draft-PR evidence, not behavior available on `main` until PR #58 merges.

## Current-main verification

Baseline before the added regression test:

```text
python3 -m unittest tests.test_monthly_pnl_export_package -v
Ran 24 tests in 1.625s
OK

PYTHONPATH=. python3 -X utf8 tests/test_monthly_pnl_export_package.py
Ran 24 tests in 1.673s
OK

python3 -m unittest discover -s tests -p "test_*.py"
Ran 88 tests in 1.571s
FAILED (errors=64)
```

The 64 discovery errors are the pre-existing git-crypt ciphertext/null-byte import failures in the locked public checkout. The 24 plaintext export-package tests completed without failures.

After adding the focused resync regression:

```text
python3 -m unittest tests.test_monthly_pnl_export_package -v
Ran 25 tests in 2.124s
OK

PYTHONPATH=. python3 -X utf8 tests/test_monthly_pnl_export_package.py
Ran 25 tests in 1.847s
OK

python3 -m unittest discover -s tests -p "test_*.py"
Ran 89 tests in 2.200s
FAILED (errors=64)

python3 tools/monthly_pnl_export_package.py --out /tmp/al62-normal --json
exit 0

python3 -m py_compile tools/monthly_pnl_export_package.py tests/test_monthly_pnl_export_package.py
exit 0

git diff --check
exit 0
```

The discovery error count and class are unchanged; the completed plaintext count increased from 24 to 25.

## Covered boundary

### Exact keys

The current-main synthetic export package uses globally unique `row_id` values for immutable source rows and `(row_id, field)` for a correction target. The PR #58 draft CSV verifier uses the marketplace-shaped key `(account, transaction_id, asset_id)` and compares canonical payload digests with `export_batch` excluded. These are different fixture layers; no claim is made that the encrypted production importer uses either key.

### Reversals and missing costs

The current-main fixture contains a negative generated reversal row, zero amounts, signed adjustments and huge integer-cent values. PR #58 adds CSV-shaped reversal evidence: a post-cutoff reversal of an in-month sale is carried forward while signed-month rows remain immutable. PR #58 also proves blank costs are explicit owner-review evidence rather than zero-cost profit.

### Amended costs and repeated resyncs

The current-main export package keeps original rows immutable and represents an amended carry cost as reverse-and-replace adjustments. The new regression `test_reordered_resync_preserves_single_approved_correction_once` proves that:

- reversing input row order does not change the output package hashes;
- rerunning the same resync in the same output directory does not change any file hash;
- the approved correction appears exactly once after the rerun;
- `correction_count` remains 1;
- the correction has exactly two reversible adjustment rows;
- `original_total + correction_delta == amended_total` remains true.

Existing tests also prove duplicate source `row_id` values and duplicate correction targets fail closed, unrelated or edited output is refused without overwrite, interrupted writes preserve the prior package, and concurrent same-output writers are serialized.

### Account aliases

Current-main fixture rows must use declared lowercase ASCII account aliases; undeclared aliases fail validation, and non-ASCII aliases are rejected as non-portable. PR #58 uses two generated account labels only.

### Partial exports

The verified fail-closed boundary is limited to missing, empty or malformed input files/rows. Neither the current-main package nor the PR #58 finite fixture can prove detection of rows simply omitted from an otherwise valid export, because there is no independent expected-row manifest in scope. That remains an uncertainty, not a hidden pass.

### Unapproved values

Neither tool publishes to a bot queue, marketplace, workbook or live destination. They write local synthetic artifacts only. PR #58 leaves `signoff.ready` false when conflicts, missing costs or carry-forward evidence exist. The current-main corrections input has no separate approval-state field; treating the input file itself as reviewer-approved is a fixture assumption, not a production approval proof.

## Result

No production-code defect was found in the plaintext current-main boundary, so no production behavior changed. The only code change is a focused regression test for the previously implicit repeated-resync correction invariant.

## Unverified boundaries

- encrypted production importer, real monthly checker and live bot queues;
- real CSFloat or marketplace CSV exports;
- whether production uses the same reconciliation keys as the synthetic models;
- rows missing from an otherwise valid partial export without an independent manifest;
- owner approval workflow beyond the synthetic signoff/correction fixtures;
- Windows file-lock behavior;
- power-loss durability and every filesystem's rename semantics;
- any whole-system financial correctness guarantee.
