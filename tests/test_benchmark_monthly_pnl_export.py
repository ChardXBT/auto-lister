import copy
import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "tools" / "benchmark_monthly_pnl_export.py"


def run_benchmark(*sizes: int) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--sizes", *[str(size) for size in sizes], "--json"],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


class MonthlyPnlExportBenchmarkTest(unittest.TestCase):
    def test_benchmark_reports_parity_order_and_integer_units_at_multiple_sizes(self):
        run = run_benchmark(6, 100)
        self.assertEqual(run.returncode, 0, run.stderr)
        report = json.loads(run.stdout)
        self.assertEqual(report["schema"], "monthly-pnl-export-assembly-benchmark/v1")
        self.assertEqual(report["network"], "none")
        self.assertFalse(report["production_accounting_changed"])
        self.assertFalse(report["real_exports_or_accounts_used"])
        self.assertEqual([size["rows"] for size in report["sizes"]], [6, 100])
        for size in report["sizes"]:
            self.assertTrue(size["repeated_output_parity"])
            self.assertTrue(size["stable_timestamp_order"])
            self.assertTrue(size["integer_cent_units"])
            self.assertEqual(size["warm_repeats"], 5)
            self.assertGreater(size["cold_ms"], 0)
            self.assertGreater(size["warm_median_ms"], 0)
            self.assertEqual(size["memory_repeats"], 3)
            self.assertGreater(size["memory_median_peak_python_bytes"], 0)
            self.assertEqual(size["validated_row_object_count_model"], size["rows"])
            self.assertEqual(size["corrected_row_copy_count_model"], size["rows"])

    def test_benchmark_output_hashes_are_repeatable_across_processes(self):
        first = run_benchmark(100)
        second = run_benchmark(100)
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(second.returncode, 0, second.stderr)
        first_report = json.loads(first.stdout)
        second_report = json.loads(second.stdout)
        self.assertEqual(
            [size["output_sha256"] for size in first_report["sizes"]],
            [size["output_sha256"] for size in second_report["sizes"]],
        )
        self.assertNotEqual(first_report["sizes"][0]["output_sha256"], "")

    def test_pure_assembly_leaves_benchmark_inputs_unchanged(self):
        benchmark_spec = importlib.util.spec_from_file_location("benchmark_monthly_pnl_export", SCRIPT)
        benchmark = importlib.util.module_from_spec(benchmark_spec)
        benchmark_spec.loader.exec_module(benchmark)
        assembly_spec = importlib.util.spec_from_file_location(
            "monthly_pnl_export_package", ROOT / "tools" / "monthly_pnl_export_package.py"
        )
        assembly_module = importlib.util.module_from_spec(assembly_spec)
        assembly_spec.loader.exec_module(assembly_module)

        fixture = benchmark.scaled_fixture(benchmark.load_json(benchmark.FIXTURE_PATH), 100)
        corrections = benchmark.load_json(benchmark.CORRECTIONS_PATH)
        fixture_before = copy.deepcopy(fixture)
        corrections_before = copy.deepcopy(corrections)
        benchmark.assemble(assembly_module, fixture, corrections)
        self.assertEqual(fixture, fixture_before)
        self.assertEqual(corrections, corrections_before)

    def test_benchmark_rejects_sizes_below_the_base_fixture(self):
        run = run_benchmark(1)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("six base fixture rows", run.stderr)


if __name__ == "__main__":
    unittest.main()
