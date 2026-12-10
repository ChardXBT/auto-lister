# Monthly P&L export assembly memory and latency benchmark

Date: 2026-12-10
Base commit: `7d086becbda50064d3ab431475618c8cc2e64ecb`
Scope: fixture-only validation and pure in-memory assembly by `tools/monthly_pnl_export_package.py`; no disk writes, lock serialization, reconciliation policy changes, import-rule changes, signing, live exports, accounts, network access or prices.

## Method

`tools/benchmark_monthly_pnl_export.py` generates deterministic synthetic ledgers of 6, 100, 1,000 and 5,000 rows from the committed fictional fixture. Input rows are deliberately reversed, so validation must sort them by parsed UTC timestamp and `row_id`. Each measured assembly includes validation, row copying for corrected/amended output, CSV/JSON serialization, checksums and manifest construction. Disk output is excluded.

For each size the first assembly is reported as cold and five repeated assemblies are reported as warm. Memory is the `tracemalloc` peak of Python allocations during one assembly, not process RSS. Exact output parity is tested by hashing every generated file path and byte content. The same benchmark was run three times in separate processes on the same machine.

Hardware/software: Python 3.10.12 on Linux 6.8.0-1060-aws x86_64, 8 vCPUs (`Intel(R) Xeon(R) Processor`), 33,655,406,592 bytes RAM.

Command:

```bash
python3 tools/benchmark_monthly_pnl_export.py --json
```

## Results

Times are milliseconds. Memory is bytes. Hash prefixes identify the complete deterministic package byte sets; full hashes are emitted by the command.

| run | rows | input bytes | output bytes | cold ms | warm median ms | warm min/max ms | cold peak | warm median peak | output hash prefix |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 1 | 6 | 2,885 | 8,042 | 2.180 | 1.332 | 1.227/3.606 | 177,560 | 154,212 | `1cea70c5223e` |
| 1 | 100 | 39,703 | 44,274 | 8.688 | 8.069 | 7.830/8.232 | 456,650 | 440,096 | `064ebd56c895` |
| 1 | 1,000 | 392,926 | 394,614 | 79.649 | 95.809 | 78.701/100.482 | 3,361,384 | 3,259,634 | `e5929baecee8` |
| 1 | 5,000 | 1,962,480 | 1,955,459 | 396.776 | 408.690 | 379.613/412.360 | 16,675,593 | 16,675,850 | `360f80660b7d` |
| 2 | 6 | 2,885 | 8,042 | 1.883 | 1.140 | 1.110/1.280 | 177,560 | 154,212 | `1cea70c5223e` |
| 2 | 100 | 39,703 | 44,274 | 8.475 | 8.988 | 8.682/14.191 | 455,781 | 440,465 | `064ebd56c895` |
| 2 | 1,000 | 392,926 | 394,614 | 85.854 | 85.022 | 76.466/87.924 | 3,364,215 | 3,260,503 | `e5929baecee8` |
| 2 | 5,000 | 1,962,480 | 1,955,459 | 477.370 | 403.142 | 365.737/453.977 | 16,675,595 | 16,673,584 | `360f80660b7d` |
| 3 | 6 | 2,885 | 8,042 | 1.829 | 1.157 | 1.123/1.234 | 177,560 | 154,212 | `1cea70c5223e` |
| 3 | 100 | 39,703 | 44,274 | 7.407 | 8.242 | 7.482/9.033 | 456,237 | 440,166 | `064ebd56c895` |
| 3 | 1,000 | 392,926 | 394,614 | 74.161 | 70.332 | 67.371/75.098 | 3,361,264 | 3,260,154 | `e5929baecee8` |
| 3 | 5,000 | 1,962,480 | 1,955,459 | 399.680 | 391.239 | 384.583/407.646 | 16,674,032 | 16,675,504 | `360f80660b7d` |

In every measurement, repeated output parity, stable timestamp ordering and integer-cent units were true. Across all three independent benchmark processes the four full output hashes were identical; the hash set count was 1.

## Interpretation

The finite benchmark is consistent with the implementation's row copying and sorting model: validation constructs one validated row object per input row and correction assembly copies one row object per input row. Input bytes, output bytes and peak Python allocations grow approximately linearly with generated row count. Timing remains sub-second in these local measurements at 5,000 rows, with run-to-run variation expected on this shared virtualized machine.

No optimization is proposed. No numeric speedup was requested beyond measurement, so a requested speedup cannot be supported or rejected from this evidence. These results do not establish a whole-system guarantee: they exclude disk writes, lock serialization, encrypted production code, real CSV ingestion, signing, the unmerged reconciliation verifier in draft PR #58, Windows behavior, power loss, memory pressure and live operational input distributions.

## Regression coverage

`tests/test_benchmark_monthly_pnl_export.py` verifies multiple sizes, repeated output parity across processes, stable ordering, integer-cent units, positive cold/warm measurements and rejection of sizes below the six-row base fixture.
