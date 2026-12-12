import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "monthly_pnl_fixture_proof.py"


def proof():
    run = subprocess.run(
        [sys.executable, str(SCRIPT), "--json"],
        cwd=ROOT,
        text=True,
        capture_output=True,
    )
    return run, json.loads(run.stdout) if run.stdout else {}


class MonthlyPnlFixtureProofTests(unittest.TestCase):
    def test_generated_fixture_matrix_passes_offline(self):
        run, data = proof()
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(data["network"], "none")
        self.assertTrue(data["ok"])
        self.assertTrue(all(row["status"] == "pass" for row in data["acceptance_table"]))

    def test_cutoff_overlap_and_late_reversal_are_separate(self):
        run, data = proof()
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(data["scenarios"]["cutoff_overlap"]["included_at_cutoff"], 1)
        self.assertEqual(data["scenarios"]["cutoff_overlap"]["excluded_after_cutoff"], 1)
        reversal = data["scenarios"]["late_reversal"]
        self.assertEqual(reversal["signed_month_rows"], 1)
        self.assertEqual(reversal["recheck_flags"], 1)
        self.assertFalse(reversal["rewrote_signed_month"])

    def test_identity_dedup_and_fee_modes(self):
        run, data = proof()
        self.assertEqual(run.returncode, 0, run.stderr)
        names = data["scenarios"]["identical_names_distinct_assets"]
        self.assertEqual(names["rows_kept"], 2)
        dedup = data["scenarios"]["duplicate_exports"]
        self.assertEqual(dedup["input_rows"], 3)
        self.assertEqual(dedup["canonical_rows"], 1)
        self.assertEqual(dedup["conflicts"], 1)
        fees = data["scenarios"]["net_gross_fees"]
        self.assertEqual(fees["gross_cents"], 1000)
        self.assertEqual(fees["fee_cents"], 125)
        self.assertEqual(fees["net_cents"], 875)

    def test_first_day_checklist_is_unsigned_and_drains_queue(self):
        run, data = proof()
        self.assertEqual(run.returncode, 0, run.stderr)
        checklist = data["day1_checklist"]
        self.assertTrue(any("unsigned" in item for item in checklist))
        self.assertTrue(any("reversal recheck" in item for item in checklist))
        self.assertEqual(data["queue_drain"]["pending_after_drain"], 0)
        self.assertEqual(data["queue_drain"]["duplicates_suppressed"], 1)
        self.assertEqual(data["queue_drain"].get("completed_jobs"), 1)

    def test_failed_follow_up_remains_pending(self):
        from tools import monthly_pnl_fixture_proof as module

        rows = module.scenario_rows()["queue"]
        attempts = []
        def fail_once(row):
            attempts.append(row.transaction_id)
            return False

        state = module.drain_follow_ups(rows, fail_once)
        self.assertEqual(attempts, ["tx-dup"])
        self.assertEqual(state["pending_after_drain"], 1)
        self.assertEqual(state["completed_jobs"], 0)
        self.assertEqual(state["duplicates_suppressed"], 1)

    def test_preceding_month_is_out_of_scope(self):
        from tools import monthly_pnl_fixture_proof as module
        prior = module.Row("main", "tx", "asset", "Item", "2026-09-30T23:59:59Z", 1, 0)
        self.assertFalse(module.in_signed_month(prior))

    def test_same_account_identical_unicode_names_remain_distinct_assets(self):
        spec = importlib.util.spec_from_file_location("monthly_pnl_fixture_proof", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        rows = [
            module.Row("main", "tx-ü-1", "asset-1", "同名 Item ★", "2026-10-10T00:00:00Z", 0, 0),
            module.Row("main", "tx-ü-2", "asset-2", "同名 Item ★", "2026-10-10T00:00:00Z", 2**40, 1),
        ]
        distinct, duplicates, conflicts = module.dedupe(rows)
        self.assertEqual(len(distinct), 2)
        self.assertEqual(duplicates, 0)
        self.assertEqual(conflicts, 0)
        self.assertEqual(rows[1].net_cents, 2**40 - 1)

    def test_exact_duplicate_export_batch_is_ignored_but_order_conflict_surfaces(self):
        spec = importlib.util.spec_from_file_location("monthly_pnl_fixture_proof", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        first = module.Row("main", "tx-same", "asset-same", "Item", "2026-10-10T00:00:00Z", -100, 0, export_batch="first")
        same = module.Row("main", "tx-same", "asset-same", "Item", "2026-10-10T00:00:00Z", -100, 0, export_batch="second")
        conflict = module.Row("main", "tx-same", "asset-same", "Item", "2026-10-10T00:00:00Z", -101, 0, export_batch="third")
        distinct, duplicates, conflicts = module.dedupe([first, same, conflict])
        self.assertEqual(len(distinct), 1)
        self.assertEqual(duplicates, 1)
        self.assertEqual(conflicts, 1)


if __name__ == "__main__":
    unittest.main()
