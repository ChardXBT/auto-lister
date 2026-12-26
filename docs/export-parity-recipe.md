# Export parity recipe

## Purpose

Distinguish a change in package contents from ordinary timing noise when running `tools/benchmark_monthly_pnl_export.py` across scaled synthetic fixtures. Documentation only — no runtime changes, no live services, no secrets.

## Sources

| File | Role |
|---|---|
| `tools/benchmark_monthly_pnl_export.py` | Benchmark harness: generates scaled fixtures, assembles packages, digests output, reports parity flags |
| `tests/test_benchmark_monthly_pnl_export.py` | Regression tests for schema, parity, ordering, integer units, hash repeatability, input immutability, size rejection |
| `tools/monthly_pnl_export_package.py` | Assembly module: `validate_fixture`, `validate_corrections`, `build_package` (source partially supplied) |
| `fixtures/monthly_pnl_export/synthetic_month.json` | Base fixture (six rows) |
| `fixtures/monthly_pnl_export/manual_corrections.json` | Base corrections |

Verified at `cbb5ce2603ab8755efd280aca3f64f1eb7f51f3d`.

No existing file at `docs/export-parity-recipe.md`; the closest related docs are `docs/audits/2026-12-10-monthly-pnl-export-assembly-benchmark.md` (observed values) and `docs/MONTHLY_PNL_EXPORT_PACKAGE.md` (package determinism). Neither is a recipe for parity tracing.

## Traced sizes

| Label | `row_count` | Why chosen | Branch coverage |
|---|---|---|---|
| Six-row base | 6 | Minimum valid size; matches `DEFAULT_SIZES[0]` and `test_benchmark_reports_parity_order_and_integer_units_at_multiple_sizes` | No generated rows; base fixture only |
| One size below | 1 | Matches `test_benchmark_rejects_sizes_below_the_base_fixture` | Rejected before generation |
| Larger, both branches | 100 | Matches `DEFAULT_SIZES[1]` and the test; generation loop `range(6, 100)` includes index 11 (reversal) and index 97 (special-row day 28) | Reversal branch at indices 11, 22, 33, 44, 55, 66, 77, 88, 99; special-row branch at index 97 |

## `scaled_fixture(base, row_count)` — `tools/benchmark_monthly_pnl_export.py`

Deep-copies the base fixture and appends generated rows until `row_count` is reached.

### Guard

`if row_count < len(base["rows"])` → raises `ValueError("benchmark sizes must include the six base fixture rows")`. No assembly or digest occurs.

### Generated-row fields (loop index 6 … `row_count - 1`)

| Field | Formula | Source symbol |
|---|---|---|
| `row_id` | `f"generated-row-{index:06d}"` | `scaled_fixture` |
| `occurred_at` | `f"2026-02-{day:02d}T{h:02d}:{m:02d}:{s:02d}Z"` (see day branch) | `scaled_fixture` |
| `account_alias` | `aliases[index % len(aliases)]` where `aliases = sorted(fixture["account_aliases"])` | `scaled_fixture` |
| `item_name` | `f"Generated Benchmark Item {index:06d}"` | `scaled_fixture` |
| `kind` | `"reversal"` if `index % 11 == 0` else `"sale"` | `scaled_fixture` |
| `gross_cents` | `sign * (1000 + index % 50000)`; `sign = -1` for reversal, `1` for sale | `scaled_fixture` |
| `fee_cents` | `0` if reversal else `index % 500` | `scaled_fixture` |
| `carry_cost_cents` | `0` if reversal else `index % 97` | `scaled_fixture` |
| `evidence_refs` | `[f"evidence/synthetic-month.md#{row_id}"]` | `scaled_fixture` |

### Day branch

| Branch | Condition | Effect |
|---|---|---|
| Special-row | `index % 97 == 0` | `day = 28` |
| Default | otherwise | `day = 1 + (seconds // 86400)` where `seconds = (index * 37) % 2419200` |

### Post-generation steps

1. `rows.reverse()` — all rows (base + generated) reversed, scrambling input order to test sort stability.
2. Evidence document rebuilt: `fixture["evidence_documents"]["evidence/synthetic-month.md"]` = base evidence `.rstrip()` joined with one heading per generated row (in ascending index order, **not** reversed), plus trailing `"\n"`.

### Trace: six-row base (row_count = 6)

| Step | Outcome |
|---|---|
| Guard | `6 < 6` is False — no error |
| Generation loop | `range(6, 6)` empty — no generated rows |
| `rows.reverse()` | Six base rows reversed |
| Evidence | Base evidence `rstrip()` + `"\n"` (no generated headings) |
| **Source-derived expectation** | Fixture is deep-copied base with reversed rows; evidence trailing whitespace normalised |

### Trace: one size below (row_count = 1)

| Step | Outcome |
|---|---|
| Guard | `1 < 6` is True — `ValueError("benchmark sizes must include the six base fixture rows")` |
| Generation | None |
| Assembly / digest | Not reached |
| CLI | Exits non-zero; stderr contains `"six base fixture rows"` |
| Test | `test_benchmark_rejects_sizes_below_the_base_fixture` asserts `returncode != 0` and substring in `stderr` |

### Trace: larger, both branches (row_count = 100)

| Step | Outcome |
|---|---|
| Guard | `100 < 6` is False — no error |
| Generation loop | `range(6, 100)` → 94 rows at indices 6–99 |
| Reversal branch | Indices 11, 22, 33, 44, 55, 66, 77, 88, 99 → `kind = "reversal"`, negative `gross_cents`, zero `fee_cents` / `carry_cost_cents` |
| Special-row branch | Index 97 → `day = 28`; all other generated indices use `day = 1 + (seconds // 86400)` |
| `rows.reverse()` | All 100 rows reversed |
| Evidence | Base line + 94 generated headings, joined in ascending index order |
| **Source-derived expectation** | Index 97 is the only generated row on Feb 28; index 99 is a reversal. The fixture is fully deterministic for `row_count = 100` |

## `assemble(module, fixture_input, corrections_input)` — `tools/benchmark_monthly_pnl_export.py`

Calls three assembly-module functions in order:

1. `module.validate_fixture(fixture_input)` → validated fixture.
2. `module.validate_corrections(corrections_input, fixture)` → validated corrections.
3. `module.build_package(fixture, corrections, Path("generated-fixture.json"), Path("generated-corrections.json"))` → `(files: dict[str, bytes], summary: dict)`.

`timed_assembly()` wraps this with `time.perf_counter()`; timing does not feed back into `files` or `summary`.

`measure_memory_peak()` runs a **separate** untimed `assemble` under `tracemalloc`.

### Input immutability

`test_pure_assembly_leaves_benchmark_inputs_unchanged` deep-copies a 100-row fixture and corrections, calls `assemble`, and asserts both equal their pre-call deep copies. Repeated assemblies therefore start from identical inputs.

### Unverified assumptions

- Full `build_package` source not supplied. Output file set inferred from `GENERATED_TOP_LEVEL` constant in `tools/monthly_pnl_export_package.py`: `README.txt`, `manifest.json`, `rows.csv`, `original_vs_amended.csv`, `reviewer_corrections.csv`, `reversible_replacements.json`, `totals.json`, `checksums.json`, plus `evidence/`.
- Exact validation rules in `validate_fixture` / `validate_corrections` not fully visible.

## `package_digest(files)` — `tools/benchmark_monthly_pnl_export.py`

```
digest = SHA-256()
for path, content in sorted(files.items()):
    digest.update(path.encode("utf-8"))
    digest.update(b"\0")
    digest.update(SHA-256(content).digest())
return digest.hexdigest()
```

### What the digest covers

| Covered | Excluded |
|---|---|
| Every output file path (sorted lexicographically) | `cold_ms`, `warm_min_ms`, `warm_median_ms`, `warm_max_ms` |
| Every output file's full byte content (via inner SHA-256) | `memory_median_peak_python_bytes` |
| Null-byte separator between path and content hash | `python`, `platform` strings |
| All package files in one combined digest | `input_json_bytes`, `output_bytes` counters |

### Digest across the three traced sizes

| Size | `scaled_fixture` output | Digest input | Deterministic? |
|---|---|---|---|
| 6 | 6 reversed base rows, normalised base evidence | All package files for 6 rows | Yes — source-derived |
| 1 | ValueError — rejected | None | N/A |
| 100 | 100 reversed rows (6 base + 94 generated), expanded evidence | All package files for 100 rows | Yes — source-derived |

`test_benchmark_output_hashes_are_repeatable_across_processes` runs `--sizes 100` in two separate processes and asserts identical `output_sha256`, confirming cross-process determinism.

## Deterministic fields

| Field | Determinism basis | Source symbol |
|---|---|---|
| `schema` | Fixed `"monthly-pnl-export-assembly-benchmark/v1"` | `main()` result dict |
| `network` | Fixed `"none"` | `main()` result dict |
| `production_accounting_changed` | Fixed `False` | `main()` result dict |
| `real_exports_or_accounts_used` | Fixed `False` | `main()` result dict |
| `measurement_scope` | Fixed string | `main()` result dict |
| `memory_scope` | Fixed string | `main()` result dict |
| `rows` | Equals `--sizes` argument | `benchmark_size()` |
| `input_json_bytes` | `json.dumps(fixture, sort_keys=True)` byte length | `benchmark_size()` |
| `output_bytes` | Sum of deterministic file byte lengths | `benchmark_size()` |
| `package_file_count` | Deterministic file count | `benchmark_size()` |
| `warm_repeats` | Constant `WARM_REPEATS = 5` | module constant |
| `memory_repeats` | Hardcoded list of 3 | `benchmark_size()` |
| `output_sha256` | `package_digest(files)` — pure function of paths + bytes | `benchmark_size()` |
| `repeated_output_parity` | `True` when all 5 warm repeats match cold digest **and** totals | `benchmark_size()` |
| `stable_timestamp_order` | `True` when `rows.csv` sorted by `(occurred_at, row_id)` and IDs unique | `benchmark_size()` |
| `integer_cent_units` | `True` when all `*_cents` totals fields are `int` (not `bool`) | `benchmark_size()` |
| `validated_row_object_count_model` | Equals `row_count` | `benchmark_size()` |
| `corrected_row_copy_count_model` | Equals `row_count` | `benchmark_size()` |
| `sort_key` | Fixed `"parsed UTC timestamp, then row_id"` | `benchmark_size()` |

Tests asserting these: `test_benchmark_reports_parity_order_and_integer_units_at_multiple_sizes` checks `repeated_output_parity`, `stable_timestamp_order`, `integer_cent_units`, `warm_repeats == 5`, `memory_repeats == 3`, and both count models equal `rows`.

## Metrics that vary

| Field | Why it varies | Source symbol |
|---|---|---|
| `cold_ms` | `time.perf_counter()` around first `assemble` | `timed_assembly()` |
| `warm_min_ms` / `warm_median_ms` / `warm_max_ms` | `time.perf_counter()` across 5 warm repeats | `benchmark_size()` |
| `memory_median_peak_python_bytes` | `tracemalloc` peak, median of 3 untimed assemblies | `measure_memory_peak()` |
| `python` | `sys.version.split()[0]` | `main()` |
| `platform` | `platform.platform()` | `main()` |

**Critical property:** none of these feed into `output_sha256` or `repeated_output_parity`. Timing noise cannot change the digest.

## How a mutation is detected

| Mutation class | Detection mechanism | Source symbol / test |
|---|---|---|
| Output file content change | `package_digest` hashes every file's bytes → `output_sha256` differs | `package_digest`, `benchmark_size()` |
| Output file path change (rename / add / remove) | `package_digest` hashes paths → digest differs | `package_digest` |
| Totals change without file change | `parity = parity and repeat_summary["totals"] == summary["totals"]` | `benchmark_size()` |
| Row ordering violation | `ordering_keys == sorted(ordering_keys)` check | `benchmark_size()` (`stable_timestamp_order`) |
| Duplicate row IDs | `len(set(observed_ids)) == row_count` check | `benchmark_size()` (`stable_timestamp_order`) |
| Non-integer cents | `isinstance(totals[field], int) and not isinstance(totals[field], bool)` for all `*_cents` fields | `benchmark_size()` (`integer_cent_units`) |
| Input mutation during assembly | Deep-copy comparison before/after `assemble` | `test_pure_assembly_leaves_benchmark_inputs_unchanged` |
| Cross-process content drift | Two `--sizes 100` runs; assert identical `output_sha256` | `test_benchmark_output_hashes_are_repeatable_across_processes` |

**Content change vs timing noise:** `output_sha256` is a pure function of file paths and byte content. It never incorporates `cold_ms`, `warm_*_ms`, or `memory_*`. A changed digest unambiguously indicates a content or path change; unchanged digest with varying timings is ordinary noise.

## Ordering

- **Source-derived:** `sort_key` field is the fixed string `"parsed UTC timestamp, then row_id"`.
- **Source-derived:** `stable_timestamp_order` reads `rows.csv` via `csv.DictReader`, extracts `(occurred_at, row_id)` tuples, and asserts `ordering_keys == sorted(ordering_keys)` **and** `len(set(observed_ids)) == row_count`.
- **Source-derived:** `scaled_fixture` calls `rows.reverse()` before returning, so input is deliberately unsorted. The assembly module must sort by parsed UTC timestamp then `row_id` for `stable_timestamp_order` to be `True`.
- Tests: `test_benchmark_reports_parity_order_and_integer_units_at_multiple_sizes` asserts `stable_timestamp_order` is `True` for sizes 6 and 100.

## Integer units

- **Source-derived:** `integer_cent_units` iterates `totals` keys ending in `_cents`, checking `isinstance(totals[field], int) and not isinstance(totals[field], bool)`. This rejects floats and the Python `bool`-as-`int` trap.
- **Source-derived** (from `tools/monthly_pnl_export_package.py`): `CENT_FIELDS = ("gross_cents", "fee_cents", "carry_cost_cents")`; `FIELD_SIGNS = {"gross_cents": 1, "fee_cents": -1, "carry_cost_cents": -1}`; `require_int` rejects bools and non-integers; `abs(value) > 2**63 - 1` is rejected.
- Test: same test asserts `integer_cent_units` is `True` for sizes 6 and 100.

## Parity flag composition

`repeated_output_parity` is `True` only when **both** conditions hold across all 5 warm repeats:

1. `package_digest(repeat_files) == expected_digest` (cold-run digest).
2. `repeat_summary["totals"] == summary["totals"]` (cold-run totals).

If either fails for any repeat, the flag is `False` and `main()` returns exit code 1.

## Reproducibility commands

```bash
# Default sizes (6, 100, 1000, 5000)
python3 tools/benchmark_monthly_pnl_export.py --json

# Specific sizes
python3 tools/benchmark_monthly_pnl_export.py --sizes 6 100 --json

# Regression tests
python3 -m unittest tests.test_benchmark_monthly_pnl_export
```

## Existing related documentation

| Path | Content | Why not a duplicate |
|---|---|---|
| `docs/audits/2026-12-10-monthly-pnl-export-assembly-benchmark.md` | Observed timing, memory, hash-prefix table at sizes 6–5000 across 3 processes | Contains observed values, not a code-trace recipe; no timings or hashes reproduced here |
| `docs/MONTHLY_PNL_EXPORT_PACKAGE.md` | Package determinism guarantees (fixed `generated_at`, no wall clock, sorted JSON keys, no floats, no absolute paths) | Covers the package tool, not the benchmark parity recipe |

## Limitations and unverified assumptions

1. **`build_package` source partially supplied.** Output file set, exact validation rules, and `build_package` internals inferred from visible constants (`GENERATED_TOP_LEVEL`, `CENT_FIELDS`, `FIELD_SIGNS`, `require_int`, `parse_utc`) and `docs/MONTHLY_PNL_EXPORT_PACKAGE.md`. Marked source-derived where the symbol is visible in supplied text.
2. **Base fixture contents not reproduced.** The six base rows live in `fixtures/monthly_pnl_export/synthetic_month.json`, not fully supplied. The count of six is source-derived from `test_benchmark_rejects_sizes_below_the_base_fixture` and `scaled_fixture`'s guard.
3. **No observed values reproduced.** Per task constraints, no timings, amounts, or observed hashes are included.
4. **`corrected_row_copy_count_model` is a model, not a measurement.** Set to `row_count` unconditionally; whether `build_package` copies every row for corrections is unverified (source not fully supplied). The field name includes `"model"` in the code.
5. **Evidence document ordering.** Evidence lines are appended in ascending index order and are **not** reversed with `rows.reverse()`. Whether `build_package` re-sorts evidence is unverified.
6. **`validate_fixture` boundary checks.** The full month-range and UTC validation logic is not fully visible in the supplied source. The benchmark relies on it accepting the generated February 2026 timestamps.

## Unresolved optional questions

- Does `build_package` include `checksums.json`'s own hash inside `checksums.json`, or only checksums for other files? Affects whether a self-referential cycle exists in the digest input.
- Does `validate_fixture` enforce February-day validity (e.g., rejecting day 30)? Index 97 sets `day = 28`, but default-branch days derived from `seconds // 86400` could in principle exceed 28 for large indices.
- Are `account_aliases` from the base fixture exactly two entries? `aliases = sorted(fixture["account_aliases"])` is used for round-robin assignment, but the alias list itself is in the fixture file.
