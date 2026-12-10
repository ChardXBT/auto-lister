#!/usr/bin/env python3
"""Synthetic-only memory and latency benchmark for monthly export package assembly."""

import argparse
import copy
import csv
import hashlib
import importlib.util
import json
import platform
import statistics
import sys
import time
import tracemalloc
from io import StringIO
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ASSEMBLY_SCRIPT = ROOT / "tools" / "monthly_pnl_export_package.py"
FIXTURE_PATH = ROOT / "fixtures" / "monthly_pnl_export" / "synthetic_month.json"
CORRECTIONS_PATH = ROOT / "fixtures" / "monthly_pnl_export" / "manual_corrections.json"
DEFAULT_SIZES = [6, 100, 1000, 5000]
WARM_REPEATS = 5


def load_assembly_module():
    spec = importlib.util.spec_from_file_location("monthly_pnl_export_package", ASSEMBLY_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def scaled_fixture(base: dict, row_count: int) -> dict:
    if row_count < len(base["rows"]):
        raise ValueError("benchmark sizes must include the six base fixture rows")
    fixture = copy.deepcopy(base)
    rows = fixture["rows"]
    aliases = sorted(fixture["account_aliases"])
    evidence_lines = [fixture["evidence_documents"]["evidence/synthetic-month.md"].rstrip()]
    for index in range(len(rows), row_count):
        row_id = f"generated-row-{index:06d}"
        seconds = (index * 37) % (28 * 24 * 60 * 60)
        if index % 97 == 0:
            day = 28
        else:
            day = 1 + (seconds // 86400)
        occurred_at = f"2026-02-{day:02d}T{seconds // 3600 % 24:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d}Z"
        kind = "reversal" if index % 11 == 0 else "sale"
        sign = -1 if kind == "reversal" else 1
        rows.append(
            {
                "row_id": row_id,
                "occurred_at": occurred_at,
                "account_alias": aliases[index % len(aliases)],
                "item_name": f"Generated Benchmark Item {index:06d}",
                "kind": kind,
                "gross_cents": sign * (1000 + index % 50000),
                "fee_cents": 0 if kind == "reversal" else index % 500,
                "carry_cost_cents": 0 if kind == "reversal" else index % 97,
                "evidence_refs": [f"evidence/synthetic-month.md#{row_id}"],
            }
        )
        evidence_lines.append(f"\n## {row_id}\nGenerated synthetic benchmark evidence; no real transaction.")
    rows.reverse()
    fixture["evidence_documents"]["evidence/synthetic-month.md"] = "\n".join(evidence_lines) + "\n"
    return fixture


def assemble(module, fixture_input: dict, corrections_input: dict):
    fixture = module.validate_fixture(copy.deepcopy(fixture_input))
    corrections = module.validate_corrections(copy.deepcopy(corrections_input), fixture)
    return module.build_package(fixture, corrections, Path("generated-fixture.json"), Path("generated-corrections.json"))


def package_digest(files: dict[str, bytes]) -> str:
    digest = hashlib.sha256()
    for path, content in sorted(files.items()):
        digest.update(path.encode("utf-8"))
        digest.update(b"\0")
        digest.update(hashlib.sha256(content).digest())
    return digest.hexdigest()


def timed_assembly(module, fixture_input: dict, corrections_input: dict):
    started = time.perf_counter()
    files, summary = assemble(module, fixture_input, corrections_input)
    elapsed_ms = (time.perf_counter() - started) * 1000
    return files, summary, elapsed_ms


def measure_memory_peak(module, fixture_input: dict, corrections_input: dict) -> int:
    tracemalloc.start()
    assemble(module, fixture_input, corrections_input)
    _current, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return peak_bytes


def benchmark_size(module, base_fixture: dict, base_corrections: dict, row_count: int) -> dict:
    fixture = scaled_fixture(base_fixture, row_count)
    input_json_bytes = len(json.dumps(fixture, ensure_ascii=False, sort_keys=True).encode("utf-8"))

    files, summary, cold_ms = timed_assembly(module, fixture, base_corrections)
    expected_digest = package_digest(files)
    warm_times = []
    parity = True
    for _ in range(WARM_REPEATS):
        repeat_files, repeat_summary, elapsed_ms = timed_assembly(module, fixture, base_corrections)
        warm_times.append(elapsed_ms)
        parity = parity and package_digest(repeat_files) == expected_digest
        parity = parity and repeat_summary["totals"] == summary["totals"]
    memory_peaks = [measure_memory_peak(module, fixture, base_corrections) for _ in range(3)]

    row_records = list(csv.DictReader(StringIO(files["rows.csv"].decode("utf-8"))))
    observed_ids = [row["row_id"] for row in row_records]
    ordering_keys = [(row["occurred_at"], row["row_id"]) for row in row_records]
    stable_order = ordering_keys == sorted(ordering_keys) and len(set(observed_ids)) == row_count
    totals = summary["totals"]
    monetary_fields = [field for field in totals if field.endswith("_cents")]
    integer_units = all(isinstance(totals[field], int) and not isinstance(totals[field], bool) for field in monetary_fields)

    return {
        "rows": row_count,
        "input_json_bytes": input_json_bytes,
        "output_bytes": sum(len(content) for content in files.values()),
        "package_file_count": len(files),
        "cold_ms": round(cold_ms, 3),
        "warm_repeats": WARM_REPEATS,
        "warm_min_ms": round(min(warm_times), 3),
        "warm_median_ms": round(statistics.median(warm_times), 3),
        "warm_max_ms": round(max(warm_times), 3),
        "memory_repeats": len(memory_peaks),
        "memory_median_peak_python_bytes": int(statistics.median(memory_peaks)),
        "output_sha256": expected_digest,
        "repeated_output_parity": parity,
        "stable_timestamp_order": stable_order,
        "integer_cent_units": integer_units,
        "validated_row_object_count_model": row_count,
        "corrected_row_copy_count_model": row_count,
        "sort_key": "parsed UTC timestamp, then row_id",
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", type=int, nargs="+", default=DEFAULT_SIZES)
    parser.add_argument("--json", action="store_true", help="print machine-readable results")
    args = parser.parse_args(argv)
    module = load_assembly_module()
    base_fixture = load_json(FIXTURE_PATH)
    base_corrections = load_json(CORRECTIONS_PATH)
    result = {
        "schema": "monthly-pnl-export-assembly-benchmark/v1",
        "network": "none",
        "production_accounting_changed": False,
        "real_exports_or_accounts_used": False,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "measurement_scope": "validation plus pure in-memory package assembly; no disk writes or lock serialization",
        "memory_scope": "median tracemalloc peak Python allocations from separate untimed assemblies, not process RSS",
        "sizes": [benchmark_size(module, base_fixture, base_corrections, size) for size in args.sizes],
    }
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        for size in result["sizes"]:
            print(
                f"{size['rows']} rows: cold {size['cold_ms']} ms, "
                f"warm median {size['warm_median_ms']} ms, "
                f"peak {size['memory_median_peak_python_bytes']} bytes, parity {size['repeated_output_parity']}"
            )
    valid = all(
        size["repeated_output_parity"] and size["stable_timestamp_order"] and size["integer_cent_units"]
        for size in result["sizes"]
    )
    return 0 if valid else 1


if __name__ == "__main__":
    raise SystemExit(main())
