# Monthly P&L export assembly memory and latency benchmark

Date: 2026-12-10
Base commit: `7d086becbda50064d3ab431475618c8cc2e64ecb`
Scope: fixture-only validation and pure in-memory assembly by `tools/monthly_pnl_export_package.py`; no disk writes, lock serialization, reconciliation policy changes, import-rule changes, signing, live exports, accounts, network access or prices.

## Method

`tools/benchmark_monthly_pnl_export.py` generates deterministic synthetic ledgers of 6, 100, 1,000 and 5,000 rows from the committed fictional fixture. Input rows are deliberately reversed, so validation must sort them by parsed UTC timestamp and `row_id`. Each measured assembly includes validation, row copying for corrected/amended output, CSV/JSON serialization, checksums and manifest construction. Disk output is excluded.

For each size the first assembly is reported as cold and five repeated assemblies are reported as warm. Latency is measured without allocation tracing or benchmark input copies. Memory is the median `tracemalloc` peak of Python allocations from three separate untimed assemblies, not process RSS. Exact output parity is tested by hashing every generated file path and byte content. The same benchmark was run three times in separate processes on the same machine.

Hardware/software: Python 3.10.12 on Linux 6.8.0-1060-aws x86_64, 8 vCPUs (`Intel(R) Xeon(R) Processor`), 33,655,406,592 bytes RAM.

Command:

```bash
python3 tools/benchmark_monthly_pnl_export.py --json
```

## Results

Times are milliseconds. Memory is bytes. Hash prefixes identify the complete deterministic package byte sets; full hashes are emitted by the command.

| run | rows | input bytes | output bytes | cold ms | warm median ms | warm min/max ms | memory median peak | output hash prefix |
|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 1 | 6 | 2,885 | 8,042 | 1.123 | 0.728 | 0.530/6.702 | 153,693 | `1cea70c5223e` |
| 1 | 100 | 39,703 | 44,274 | 3.724 | 4.347 | 3.556/22.584 | 434,425 | `064ebd56c895` |
| 1 | 1,000 | 392,926 | 394,614 | 34.533 | 39.344 | 32.228/90.241 | 3,243,658 | `e5929baecee8` |
| 1 | 5,000 | 1,962,480 | 1,955,459 | 264.611 | 297.727 | 230.414/541.063 | 16,666,098 | `360f80660b7d` |
| 2 | 6 | 2,885 | 8,042 | 1.040 | 0.522 | 0.484/0.526 | 153,800 | `1cea70c5223e` |
| 2 | 100 | 39,703 | 44,274 | 9.021 | 4.295 | 3.823/4.850 | 435,528 | `064ebd56c895` |
| 2 | 1,000 | 392,926 | 394,614 | 53.263 | 50.775 | 39.480/62.020 | 3,248,778 | `e5929baecee8` |
| 2 | 5,000 | 1,962,480 | 1,955,459 | 342.060 | 297.582 | 187.213/338.884 | 16,665,581 | `360f80660b7d` |
| 3 | 6 | 2,885 | 8,042 | 1.101 | 0.509 | 0.496/0.540 | 154,096 | `1cea70c5223e` |
| 3 | 100 | 39,703 | 44,274 | 3.700 | 4.109 | 3.536/4.707 | 435,779 | `064ebd56c895` |
| 3 | 1,000 | 392,926 | 394,614 | 64.876 | 36.685 | 31.829/58.971 | 3,247,211 | `e5929baecee8` |
| 3 | 5,000 | 1,962,480 | 1,955,459 | 188.914 | 227.529 | 163.581/264.568 | 16,665,639 | `360f80660b7d` |

In every measurement, repeated output parity, stable timestamp ordering and integer-cent units were true. Across all three independent benchmark processes the four full output hashes were identical; the hash set count was 1.

## Interpretation

The finite benchmark is consistent with the implementation's row copying and sorting model: validation constructs one validated row object per input row and correction assembly copies one row object per input row. Input bytes, output bytes and peak Python allocations grow approximately linearly with generated row count. Timing remains sub-second in these local measurements at 5,000 rows, with run-to-run variation expected on this shared virtualized machine.

No optimization is proposed. No numeric speedup was requested beyond measurement, so a requested speedup cannot be supported or rejected from this evidence. These results do not establish a whole-system guarantee: they exclude disk writes, lock serialization, encrypted production code, real CSV ingestion, signing, the unmerged reconciliation verifier in draft PR #58, Windows behavior, power loss, memory pressure and live operational input distributions.

## Regression coverage

`tests/test_benchmark_monthly_pnl_export.py` verifies multiple sizes, repeated output parity across processes, stable ordering, integer-cent units, positive cold/warm measurements, unchanged benchmark inputs and rejection of sizes below the six-row base fixture.
