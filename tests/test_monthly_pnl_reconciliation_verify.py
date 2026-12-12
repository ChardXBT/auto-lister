import concurrent.futures
import csv
import importlib.util
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "monthly_pnl_reconciliation_verify.py"
FIXTURE_DIR = ROOT / "fixtures" / "monthly_pnl_reconcile"


def run_verify(out_dir, *extra):
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--out", str(out_dir), *extra],
        cwd=ROOT,
        text=True,
        capture_output=True,
        timeout=20,
    )


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def file_hashes(path):
    return {
        item.relative_to(path).as_posix(): hashlib.sha256(item.read_bytes()).hexdigest()
        for item in sorted(path.rglob("*"))
        if item.is_file()
    }


def copy_fixture(tmp_path):
    target = tmp_path / "fixture"
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(FIXTURE_DIR, target)
    return target


def run_with_fixture(tmp_path, out_name="package", mutator=None):
    fixture = copy_fixture(tmp_path)
    if mutator:
        mutator(fixture)
    return run_verify(tmp_path / out_name, "--fixture", str(fixture), "--json")


class MonthlyPnlReconciliationVerifyTests(unittest.TestCase):
    def test_normal_entry_point_writes_deterministic_signoff_package(self):
        with tempfile.TemporaryDirectory() as one_tmp, tempfile.TemporaryDirectory() as two_tmp:
            one = Path(one_tmp) / "package"
            two = Path(two_tmp) / "package"
            run_one = run_verify(one, "--json")
            run_two = run_verify(two, "--json")
            self.assertEqual(run_one.returncode, 0, run_one.stderr)
            self.assertEqual(run_two.returncode, 0, run_two.stderr)
            self.assertEqual(file_hashes(one), file_hashes(two))
            data = load_json(one / "reconciliation.json")
            self.assertEqual(data["network"], "none")
            self.assertFalse(data["production_accounting_changed"])
            self.assertTrue(data["verifier_acceptance"]["duplicates_detected"])
            self.assertTrue(data["verifier_acceptance"]["missing_costs_detected"])
            self.assertTrue(data["verifier_acceptance"]["late_reversals_detected"])
            self.assertTrue(data["verifier_acceptance"]["late_settlements_detected"])
            self.assertFalse(data["signoff"]["ready"])
            self.assertEqual(data["queue_drain"]["pending_after_drain"], 0)
            self.assertEqual(data["queue_drain"]["duplicate_jobs_suppressed"], 1)
            self.assertEqual(data["queue_drain"]["timeout_retries"], 1)
            self.assertIn("owner_signoff", load_json(one / "queue_drain.json")["schema"])
            checksums = load_json(one / "checksums.json")["files"]
            actual = {
                key: value
                for key, value in file_hashes(one).items()
                if key != "checksums.json"
            }
            self.assertEqual(checksums, actual)

    def test_partial_and_unexpected_exports_fail_on_every_attempt_without_publication(self):
        for scenario in ("missing_one", "missing_many", "unexpected", "substituted", "missing_manifest", "duplicate_manifest"):
            with self.subTest(scenario=scenario), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                fixture = copy_fixture(root)
                out = root / "package"
                self.assertEqual(run_verify(out, "--fixture", str(fixture)).returncode, 0)
                before = file_hashes(out)
                path = fixture / "main.csv"
                lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
                manifest = fixture / "expected_rows.json"
                if scenario == "missing_one":
                    lines.pop()
                elif scenario == "missing_many":
                    lines = lines[:-3]
                elif scenario == "unexpected":
                    lines.append(lines[-1].replace("asset-main-b", "asset-new"))
                elif scenario == "substituted":
                    lines[-1] = lines[-1].replace("asset-main-b", "asset-new")
                elif scenario == "missing_manifest":
                    manifest.unlink(missing_ok=True)
                else:
                    data = load_json(manifest)
                    data["identities"].append(data["identities"][0])
                    manifest.write_text(json.dumps(data), encoding="utf-8")
                path.write_bytes("".join(lines).encode())
                for _ in range(2):
                    run = run_verify(out, "--fixture", str(fixture))
                    self.assertEqual(run.returncode, 2, run.stderr)
                    self.assertIn("expected_rows", run.stderr)
                    self.assertEqual(file_hashes(out), before)

    def test_manifest_checks_identities_independently_of_exact_duplicate_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture = copy_fixture(root)
            path = fixture / "main.csv"
            lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
            # Remove the two extra copies of the duplicate row, including the conflicting variant.
            clean = lines[:6] + lines[8:]
            path.write_bytes("".join(clean).encode())
            out = root / "package"
            run = run_verify(out, "--fixture", str(fixture), "--json")
            self.assertEqual(run.returncode, 0, run.stderr)
            report = json.loads(run.stdout)
            self.assertEqual(report.get("expected_rows"), {"matched": 11, "conflicts": 0})
            path.write_bytes("".join([clean[0], *reversed(clean[1:]), clean[-1]]).encode())
            run = run_verify(out, "--fixture", str(fixture), "--json")
            self.assertEqual(run.returncode, 0, run.stderr)
            data = json.loads(run.stdout)
            self.assertEqual(data["expected_rows"], report["expected_rows"])
            self.assertEqual(data["totals_cents"], report["totals_cents"])
            self.assertEqual(data["deduplication"]["exact_duplicates_suppressed"], 1)
            path.write_bytes("".join(lines).encode())
            run = run_verify(out, "--fixture", str(fixture), "--json")
            data = json.loads(run.stdout)
            self.assertEqual(data["expected_rows"], {"matched": 11, "conflicts": 1})
            self.assertFalse(data["signoff"]["ready"])

    def test_reversal_requires_original_account_and_asset(self):
        for other in ("tx-rukia-cutoff", "tx-main-name-a"):
            with self.subTest(other=other), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                fixture = copy_fixture(root)
                path = fixture / "main.csv"
                text = path.read_text(encoding="utf-8").replace("0,,tx-main-cutoff,a", f"0,,{other},a")
                path.write_text(text, encoding="utf-8")
                run = run_verify(root / "out", "--fixture", str(fixture))
                self.assertEqual(run.returncode, 2)
                self.assertIn("reversal", run.stderr)
                self.assertFalse((root / "out").exists())

    def test_unowned_sibling_directories_are_preserved(self):
        for suffix in ("backup", "staging"):
            with self.subTest(suffix=suffix), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                out = root / "package"
                out.mkdir()
                sibling = root / f".package.{suffix}"
                sibling.mkdir()
                sentinel = sibling / "keep.txt"
                sentinel.write_bytes(b"unrelated")
                run = run_verify(out)
                self.assertTrue(sentinel.exists())
                self.assertEqual(sentinel.read_bytes(), b"unrelated")
                if suffix == "backup":
                    self.assertEqual(run.returncode, 2)
                    self.assertEqual(list(out.iterdir()), [])

    def test_cutoff_overlap_includes_both_accounts_exactly_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "package"
            self.assertEqual(run_verify(out, "--json").returncode, 0)
            data = load_json(out / "reconciliation.json")
            cutoff = data["cutoff_overlap"]
            self.assertEqual(cutoff["included_at_cutoff"], 2)
            self.assertEqual(cutoff["excluded_after_cutoff"], 1)
            self.assertEqual(cutoff["accounts"], ["main", "rukia"])

    def test_duplicates_missing_costs_late_reversals_and_late_settlements_are_explicit(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "package"
            self.assertEqual(run_verify(out, "--json").returncode, 0)
            data = load_json(out / "reconciliation.json")
            dedup = data["deduplication"]
            self.assertEqual(dedup["exact_duplicates_suppressed"], 1)
            self.assertEqual(dedup["conflicting_duplicates"], 1)
            missing = data["missing_costs"]
            self.assertEqual(missing["count"], 2)
            self.assertTrue(all(row["cost_cents"] is None for row in missing["rows"]))
            reversal = data["late_reversals"]
            self.assertEqual(reversal["count"], 1)
            self.assertTrue(reversal["signed_month_immutable"])
            self.assertEqual(reversal["carry_forward_rows"][0]["account"], "main")
            settlement = data["late_settlements"]
            self.assertEqual(settlement["count"], 1)
            self.assertTrue(settlement["signed_month_immutable"])
            self.assertEqual(settlement["carry_forward_rows"][0]["transaction_id"], "tx-main-settlement")
            self.assertFalse(any(row["transaction_id"] == "tx-main-settlement" for row in data["missing_costs"]["rows"]))

    def test_reordered_csv_rows_do_not_change_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)

            def reorder(fixture):
                path = fixture / "main.csv"
                with path.open(newline="", encoding="utf-8") as handle:
                    rows = list(csv.DictReader(handle))
                with path.open("w", newline="", encoding="utf-8") as handle:
                    writer = csv.DictWriter(handle, fieldnames=rows[0].keys())
                    writer.writeheader()
                    writer.writerows(list(reversed(rows)))

            first = run_with_fixture(tmp_path, "first")
            second_fixture = copy_fixture(tmp_path)
            second = run_verify(tmp_path / "second", "--fixture", str(second_fixture), "--json")
            reordered = run_with_fixture(tmp_path, "reordered", reorder)
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertEqual(reordered.returncode, 0, reordered.stderr)
            self.assertEqual(file_hashes(tmp_path / "first"), file_hashes(tmp_path / "reordered"))

    def test_malformed_rows_are_rejected_before_output(self):
        bad_cases = [
            ("gross_cents", "12.5", "integer cents"),
            ("occurred_at", "2026-10-31T23:59:59+00:00", "UTC"),
            ("cost_cents", "unknown", "integer cents"),
        ]
        for field, value, message in bad_cases:
            with self.subTest(field=field), tempfile.TemporaryDirectory() as tmp:
                tmp_path = Path(tmp)

                def bad(fixture):
                    path = fixture / "main.csv"
                    with path.open(newline="", encoding="utf-8") as handle:
                        rows = list(csv.DictReader(handle))
                    rows[0][field] = value
                    with path.open("w", newline="", encoding="utf-8") as handle:
                        writer = csv.DictWriter(handle, fieldnames=rows[0].keys())
                        writer.writeheader()
                        writer.writerows(rows)

                run = run_with_fixture(tmp_path, mutator=bad)
                self.assertEqual(run.returncode, 2)
                self.assertIn(message, run.stderr)
                self.assertFalse((tmp_path / "package").exists())

    def test_noncanonical_month_shape_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)

            def bad_month(fixture):
                path = fixture / "close_signoff.json"
                data = load_json(path)
                data["month"] = "2026-1"
                path.write_text(json.dumps(data), encoding="utf-8")

            run = run_with_fixture(tmp_path, mutator=bad_month)
            self.assertEqual(run.returncode, 2)
            self.assertIn("YYYY-MM", run.stderr)
            self.assertFalse((tmp_path / "package").exists())

    def test_duplicate_report_csv_escapes_unicode_commas_and_newlines(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            special_id = "tx-duplicate-ü,with\nnewline"

            def special_duplicate_id(fixture):
                manifest = fixture / "expected_rows.json"
                data = load_json(manifest)
                for key in data["identities"]:
                    if key[1] == "tx-main-dup":
                        key[1] = special_id
                manifest.write_text(json.dumps(data), encoding="utf-8")
                path = fixture / "main.csv"
                with path.open(newline="", encoding="utf-8") as handle:
                    rows = list(csv.DictReader(handle))
                for row in rows:
                    if row["transaction_id"] == "tx-main-dup":
                        row["transaction_id"] = special_id
                with path.open("w", newline="", encoding="utf-8") as handle:
                    writer = csv.DictWriter(handle, fieldnames=rows[0].keys())
                    writer.writeheader()
                    writer.writerows(rows)

            run = run_with_fixture(tmp_path, mutator=special_duplicate_id)
            self.assertEqual(run.returncode, 0, run.stderr)
            with (tmp_path / "package" / "discrepancies.csv").open(newline="", encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))
            conflict = next(row for row in rows if row["type"] == "conflicting_duplicate")
            self.assertEqual(conflict["transaction_id"], special_id)

    def test_reordered_queue_seed_does_not_change_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)

            def reorder_queue(fixture):
                path = fixture / "queue_seed.json"
                data = load_json(path)
                data["jobs"] = list(reversed(data["jobs"]))
                path.write_text(json.dumps(data), encoding="utf-8")

            first = run_with_fixture(tmp_path, "first")
            reordered = run_with_fixture(tmp_path, "reordered", reorder_queue)
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertEqual(reordered.returncode, 0, reordered.stderr)
            self.assertEqual(file_hashes(tmp_path / "first"), file_hashes(tmp_path / "reordered"))

    def test_stale_signoff_and_duplicate_headers_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)

            def stale(fixture):
                path = fixture / "close_signoff.json"
                data = load_json(path)
                data["cutoff"] = "2026-09-30T23:59:59Z"
                path.write_text(json.dumps(data), encoding="utf-8")

            run = run_with_fixture(tmp_path, mutator=stale)
            self.assertEqual(run.returncode, 2)
            self.assertIn("stale signoff", run.stderr)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)

            def duplicate_header(fixture):
                path = fixture / "main.csv"
                text = path.read_text(encoding="utf-8")
                path.write_text(text.replace("asset_id", "asset_id,asset_id", 1), encoding="utf-8")

            run = run_with_fixture(tmp_path, mutator=duplicate_header)
            self.assertEqual(run.returncode, 2)
            self.assertIn("duplicate CSV header", run.stderr)

    def test_crash_during_write_leaves_prior_package_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "package"
            self.assertEqual(run_verify(out, "--json").returncode, 0)
            before = file_hashes(out)
            spec = importlib.util.spec_from_file_location("monthly_pnl_reconciliation_verify", SCRIPT)
            module = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = module
            spec.loader.exec_module(module)
            original_write_bytes = Path.write_bytes

            def crashing_write_bytes(path, data):
                if path.parent.name.endswith(".staging") and path.name == "reconciliation.json":
                    raise OSError("simulated crash during write")
                return original_write_bytes(path, data)

            files = {"reconciliation.json": b"{}\n"}
            with mock.patch.object(Path, "write_bytes", crashing_write_bytes):
                with self.assertRaises(OSError):
                    module.write_package(out, files)
            self.assertEqual(file_hashes(out), before)
            self.assertFalse((Path(tmp) / ".package.staging").exists())

    def test_crash_after_successful_swap_recovers_on_next_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "package"
            backup = Path(tmp) / ".package.backup"
            self.assertEqual(run_verify(out, "--json").returncode, 0)
            before = file_hashes(out)
            spec = importlib.util.spec_from_file_location("monthly_pnl_reconciliation_verify", SCRIPT)
            module = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = module
            spec.loader.exec_module(module)
            files, _ = module.verify(FIXTURE_DIR)
            files["signoff.md"] += b"recovered synthetic output\n"
            checksums = json.loads(files["checksums.json"].decode())
            checksums["files"]["signoff.md"] = hashlib.sha256(files["signoff.md"]).hexdigest()
            files["checksums.json"] = (json.dumps(checksums, indent=2, sort_keys=True) + "\n").encode()
            original_remove = module.remove_file_or_tree

            def crashing_remove(path):
                if path == backup:
                    raise OSError("simulated crash after successful swap")
                return original_remove(path)

            with mock.patch.object(module, "remove_file_or_tree", crashing_remove):
                with self.assertRaises(OSError):
                    module.write_package(out, files)
            self.assertTrue(backup.exists())
            self.assertNotEqual(file_hashes(out), before)

            module.write_package(out, files)
            self.assertFalse(backup.exists())
            written = load_json(out / "checksums.json")["files"]
            actual = {key: value for key, value in file_hashes(out).items() if key != "checksums.json"}
            self.assertEqual(written, actual)
            self.assertIn(b"recovered synthetic output", (out / "signoff.md").read_bytes())

    def test_concurrent_runs_are_deterministic_and_do_not_mix_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
                results = list(pool.map(lambda index: run_verify(root / f"out-{index}", "--json"), range(3)))
            self.assertEqual([run.returncode for run in results], [0, 0, 0])
            hashes = [file_hashes(root / f"out-{index}") for index in range(3)]
            self.assertEqual(hashes[0], hashes[1])
            self.assertEqual(hashes[1], hashes[2])

    def test_concurrent_runs_to_the_same_output_leave_a_valid_package(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "package"
            with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
                results = list(pool.map(lambda _index: run_verify(out, "--json"), range(3)))
            self.assertEqual([run.returncode for run in results], [0, 0, 0], [run.stderr for run in results])
            checksums = load_json(out / "checksums.json")["files"]
            actual = {key: value for key, value in file_hashes(out).items() if key != "checksums.json"}
            self.assertEqual(checksums, actual)


if __name__ == "__main__":
    unittest.main()
