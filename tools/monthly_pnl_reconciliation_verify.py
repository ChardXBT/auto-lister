#!/usr/bin/env python3
"""Offline monthly P&L reconciliation dry-run verifier.

Uses only synthetic Main/Rukia-shaped CSV fixtures. It never reads real exports,
encrypted files, secrets, network resources or production accounting state.
"""
from __future__ import annotations

import argparse
import calendar
import csv
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCHEMA = "monthly-pnl-reconciliation-verify/v1"
REQUIRED_COLUMNS = [
    "account",
    "transaction_id",
    "asset_id",
    "item_name",
    "occurred_at",
    "kind",
    "gross_cents",
    "fee_cents",
    "cost_cents",
    "reversal_of",
    "export_batch",
]
ACCOUNTS = ("main", "rukia")
CENT_FIELDS = ("gross_cents", "fee_cents", "cost_cents")
GENERATED_FILES = (
    "reconciliation.json",
    "discrepancies.csv",
    "queue_drain.json",
    "signoff.md",
    "checksums.json",
)


class InputFailure(Exception):
    pass


def fail(message: str) -> InputFailure:
    return InputFailure(message)


def parse_utc(value: str, name: str) -> datetime:
    if not isinstance(value, str) or not value.endswith("Z"):
        raise fail(f"{name} must be a UTC timestamp ending in Z")
    try:
        parsed = datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError as exc:
        raise fail(f"{name} is not a valid UTC timestamp") from exc
    if parsed.tzinfo != timezone.utc:
        raise fail(f"{name} must be UTC")
    return parsed


def parse_cents(value: str, name: str, allow_blank: bool = False) -> int | None:
    if value == "" and allow_blank:
        return None
    if not value or not value.lstrip("-").isdigit():
        raise fail(f"{name} must be integer cents")
    result = int(value)
    if result < -(2**63) or result > 2**63 - 1:
        raise fail(f"{name} exceeds signed 64-bit integer cents range")
    return result


def json_object_without_duplicates(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise fail(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def read_json(path: Path) -> dict:
    try:
        with path.open(encoding="utf-8") as handle:
            value = json.load(handle, object_pairs_hook=json_object_without_duplicates)
    except InputFailure:
        raise
    except (OSError, json.JSONDecodeError) as exc:
        raise fail(f"{path.name} is malformed") from exc
    if not isinstance(value, dict):
        raise fail(f"{path.name} must contain a JSON object")
    return value


def read_csv_rows(path: Path, account: str) -> list[dict]:
    try:
        handle = path.open(newline="", encoding="utf-8")
    except OSError as exc:
        raise fail(f"missing CSV fixture {path.name}") from exc
    with handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise fail(f"{path.name} has no CSV header")
        if len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise fail(f"{path.name} has a duplicate CSV header")
        if reader.fieldnames != REQUIRED_COLUMNS:
            raise fail(f"{path.name} CSV header does not match the synthetic schema")
        rows = []
        for line, raw in enumerate(reader, start=2):
            if None in raw or any(value is None for value in raw.values()):
                raise fail(f"{path.name}:{line} has a malformed column count")
            row = dict(raw)
            for column in REQUIRED_COLUMNS:
                if row[column] == "" and column not in {"cost_cents", "reversal_of"}:
                    raise fail(f"{path.name}:{line} missing {column}")
            if row["account"] != account:
                raise fail(f"{path.name}:{line} account does not match the export account")
            if row["kind"] not in {"sale", "reversal", "adjustment", "settlement"}:
                raise fail(f"{path.name}:{line} has unknown kind")
            parse_utc(row["occurred_at"], f"{path.name}:{line} occurred_at")
            for field in CENT_FIELDS:
                parse_cents(row[field], f"{path.name}:{line} {field}", allow_blank=field == "cost_cents")
            if row["kind"] == "reversal" and not row["reversal_of"]:
                raise fail(f"{path.name}:{line} reversal missing reversal_of")
            rows.append(row)
    if not rows:
        raise fail(f"{path.name} has no rows")
    return rows


def canonical(row: dict) -> dict:
    return {key: row[key] for key in REQUIRED_COLUMNS if key != "export_batch"}


def row_key(row: dict) -> tuple[str, str, str]:
    return row["account"], row["transaction_id"], row["asset_id"]


def verify_expected_rows(fixture: Path, month: str, rows: list[dict]) -> int:
    """Compare the full export, including post-cutoff evidence, to a separate manifest."""
    manifest = read_json(fixture / "expected_rows.json")
    if (set(manifest) != {"schema", "month", "identities"}
            or manifest["schema"] != "monthly-pnl-expected-rows/v1"
            or manifest["month"] != month
            or not isinstance(manifest["identities"], list)
            or not manifest["identities"]):
        raise fail("expected_rows.json has invalid schema or month")
    expected = set()
    for entry in manifest["identities"]:
        if (not isinstance(entry, list) or len(entry) != 3
                or not all(isinstance(value, str) and value.strip() for value in entry)
                or entry[0] not in ACCOUNTS):
            raise fail("expected_rows.json contains an invalid identity")
        key = tuple(entry)
        if key in expected:
            raise fail("expected_rows.json contains a duplicate identity")
        expected.add(key)
    observed = {row_key(row) for row in rows}
    if observed != expected:
        raise fail(f"expected_rows.json mismatch: missing={len(expected - observed)}, "
                   f"unexpected={len(observed - expected)}")
    return len(expected)


def digest(row: dict) -> str:
    return hashlib.sha256(json.dumps(canonical(row), sort_keys=True).encode()).hexdigest()


def dedupe(rows: list[dict]) -> tuple[list[dict], int, list[dict]]:
    grouped: dict[tuple[str, str, str], list[dict]] = {}
    for row in rows:
        grouped.setdefault(row_key(row), []).append(row)

    canonical_rows = []
    exact = 0
    conflicts = []
    for key, group in grouped.items():
        payloads: dict[str, dict] = {}
        for row in group:
            payloads.setdefault(digest(row), row)
        exact += len(group) - len(payloads)
        ordered_payloads = [payloads[digest_value] for digest_value in sorted(payloads)]
        canonical_rows.append(ordered_payloads[0])
        if len(payloads) > 1:
            row = ordered_payloads[0]
            conflicts.append(
                {
                    "type": "conflicting_duplicate",
                    "account": row["account"],
                    "transaction_id": row["transaction_id"],
                    "asset_id": row["asset_id"],
                    "detail": "same transaction identity has different CSV payload",
                }
            )
    return canonical_rows, exact, conflicts


def month_cutoff(month: str) -> datetime:
    parts = month.split("-") if isinstance(month, str) else []
    if len(parts) != 2 or len(parts[0]) != 4 or len(parts[1]) != 2 or not all(part.isdigit() for part in parts):
        raise fail("signoff month is not YYYY-MM")
    try:
        year, number = (int(part) for part in parts)
        last = calendar.monthrange(year, number)[1]
        end = datetime(year, number, last, 23, 59, 59, tzinfo=timezone.utc)
    except (ValueError, TypeError) as exc:
        raise fail("signoff month is not YYYY-MM") from exc
    return end


def validate_signoff(fixture: Path) -> dict:
    data = read_json(fixture / "close_signoff.json")
    if data.get("schema") != "owner-close-signoff/v1":
        raise fail("close_signoff.json has wrong schema")
    required = {"month", "cutoff", "signed_at", "signoff_status"}
    if set(data) != {"schema", *required}:
        raise fail("close_signoff.json fields do not match schema")
    expected = month_cutoff(data["month"])
    cutoff = parse_utc(data["cutoff"], "signoff cutoff")
    signed_at = parse_utc(data["signed_at"], "signoff signed_at")
    if cutoff != expected:
        raise fail("stale signoff cutoff does not match the closed month")
    if signed_at <= cutoff:
        raise fail("stale signoff timestamp is not after the cutoff")
    if data["signoff_status"] not in {"unsigned", "signed"}:
        raise fail("signoff status is unknown")
    return data | {"cutoff_datetime": cutoff, "month_start": cutoff.replace(day=1, hour=0, minute=0, second=0)}


def validate_queue(fixture: Path) -> list[dict]:
    data = read_json(fixture / "queue_seed.json")
    if data.get("schema") != "owner-signoff-queue/v1" or set(data) != {"schema", "jobs"}:
        raise fail("queue_seed.json has wrong schema")
    jobs = data["jobs"]
    if not isinstance(jobs, list) or not jobs:
        raise fail("queue_seed.json jobs must be a non-empty list")
    seen_ids = set()
    for index, job in enumerate(jobs):
        if not isinstance(job, dict) or set(job) != {"job_id", "kind", "idempotency_key", "state", "attempts"}:
            raise fail(f"queue job {index} is malformed")
        if not isinstance(job["job_id"], str) or not job["job_id"]:
            raise fail("queue job_id must be a non-empty string")
        if not isinstance(job["idempotency_key"], str) or not job["idempotency_key"]:
            raise fail("queue idempotency_key must be a non-empty string")
        if job["job_id"] in seen_ids:
            raise fail("duplicate queue job_id")
        seen_ids.add(job["job_id"])
        if job["kind"] not in {"signoff_reminder", "reversal_recheck"}:
            raise fail("queue job kind is unknown")
        if job["state"] not in {"pending", "timeout", "failed"}:
            raise fail("queue job state is unknown")
        if not isinstance(job["attempts"], int) or isinstance(job["attempts"], bool) or job["attempts"] < 0:
            raise fail("queue job attempts must be a non-negative integer")
    return jobs


def drain_queue(jobs: list[dict]) -> dict:
    grouped = {}
    suppressed = 0
    state_priority = {"pending": 0, "timeout": 1, "failed": 2}

    def conservative_rank(job: dict) -> tuple[int, int]:
        return state_priority[job["state"]], job["attempts"]

    for job in jobs:
        key = job["idempotency_key"]
        existing = grouped.get(key)
        if existing is None:
            grouped[key] = dict(job)
            continue
        suppressed += 1
        if conservative_rank(job) > conservative_rank(existing) or (
            conservative_rank(job) == conservative_rank(existing) and job["job_id"] < existing["job_id"]
        ):
            grouped[key] = dict(job)
    completed = 0
    timeout_retries = 0
    pending = []
    for key in sorted(grouped):
        job = grouped[key]
        if job["state"] == "failed":
            pending.append({"job_id": job["job_id"], "idempotency_key": key, "reason": "failed"})
            continue
        if job["state"] == "timeout":
            timeout_retries += 1
            job["attempts"] += 1
        completed += 1
    return {
        "schema": "owner_signoff_queue_drain/v1",
        "input_jobs": len(jobs),
        "completed_jobs": completed,
        "duplicate_jobs_suppressed": suppressed,
        "timeout_retries": timeout_retries,
        "pending_after_drain": len(pending),
        "pending": pending,
    }


def iso_key(row: dict):
    return (parse_utc(row["occurred_at"], "occurred_at"), row["account"], row["transaction_id"], row["asset_id"])


def verify(fixture: Path) -> tuple[dict[str, bytes], dict]:
    signoff = validate_signoff(fixture)
    queue_jobs = validate_queue(fixture)
    rows = []
    for account in ACCOUNTS:
        rows.extend(read_csv_rows(fixture / f"{account}.csv", account))
    canonical_rows, exact_duplicates, conflicts = dedupe(rows)
    matched = verify_expected_rows(fixture, signoff["month"], canonical_rows)
    ordered = sorted(canonical_rows, key=iso_key)
    cutoff = signoff["cutoff_datetime"]
    month_start = signoff["month_start"]
    month_rows = [row for row in ordered if month_start <= parse_utc(row["occurred_at"], "occurred_at") <= cutoff]
    at_cutoff = [row for row in ordered if parse_utc(row["occurred_at"], "occurred_at") == cutoff]
    after_cutoff = [row for row in ordered if parse_utc(row["occurred_at"], "occurred_at") == cutoff + timedelta(seconds=1)]

    sales_in_month = {row_key(row) for row in month_rows if row["kind"] == "sale"}
    late_reversals = [
        row
        for row in ordered
        if row["kind"] == "reversal"
        and parse_utc(row["occurred_at"], "occurred_at") > cutoff
    ]
    for reversal in late_reversals:
        key = (reversal["account"], reversal["reversal_of"], reversal["asset_id"])
        if key not in sales_in_month:
            raise fail("late reversal has no matching sale for this account and asset")
    late_settlements = [
        row
        for row in ordered
        if row["kind"] == "settlement"
        and parse_utc(row["occurred_at"], "occurred_at") > cutoff
    ]
    missing_cost_rows = [row for row in month_rows if row["kind"] != "settlement" and row["cost_cents"] == ""]
    missing_costs = [
        {
            "account": row["account"],
            "transaction_id": row["transaction_id"],
            "asset_id": row["asset_id"],
            "item_name": row["item_name"],
            "cost_cents": None,
        }
        for row in missing_cost_rows
    ]

    economic_rows = [row for row in month_rows if row["kind"] != "settlement"]
    gross = sum(int(row["gross_cents"]) for row in economic_rows)
    fees = sum(int(row["fee_cents"]) for row in economic_rows)
    known_cost = sum(int(row["cost_cents"] or "0") for row in economic_rows)
    net_before_cost = gross - fees
    net_after_known_cost = net_before_cost - known_cost
    queue = drain_queue(queue_jobs)
    discrepancies = [
        *conflicts,
        *[
            {
                "type": "missing_cost",
                "account": row["account"],
                "transaction_id": row["transaction_id"],
                "asset_id": row["asset_id"],
                "detail": "cost basis is blank; never treated as zero cost",
            }
            for row in missing_cost_rows
        ],
        *[
            {
                "type": "late_reversal",
                "account": row["account"],
                "transaction_id": row["transaction_id"],
                "asset_id": row["asset_id"],
                "detail": f"post-cutoff reversal of {row['reversal_of']} carried forward for recheck",
            }
            for row in late_reversals
        ],
        *[
            {
                "type": "late_settlement",
                "account": row["account"],
                "transaction_id": row["transaction_id"],
                "asset_id": row["asset_id"],
                "detail": "post-cutoff settlement evidence carried forward without changing signed-month P&L",
            }
            for row in late_settlements
        ],
    ]
    ready = not discrepancies and queue["pending_after_drain"] == 0
    result = {
        "schema": SCHEMA,
        "ok": True,
        "network": "none",
        "production_accounting_changed": False,
        "real_exports_or_accounts_used": False,
        "month": signoff["month"],
        "cutoff": signoff["cutoff"],
        "cutoff_overlap": {
            "included_at_cutoff": len(at_cutoff),
            "excluded_after_cutoff": len(after_cutoff),
            "accounts": sorted({row["account"] for row in at_cutoff}),
        },
        "expected_rows": {"matched": matched, "conflicts": len(conflicts)},
        "deduplication": {
            "input_rows": len(rows),
            "canonical_rows": len(canonical_rows),
            "exact_duplicates_suppressed": exact_duplicates,
            "conflicting_duplicates": len(conflicts),
        },
        "missing_costs": {"count": len(missing_costs), "rows": missing_costs},
        "late_reversals": {
            "count": len(late_reversals),
            "signed_month_immutable": all(row not in month_rows for row in late_reversals),
            "carry_forward_rows": [
                {
                    "account": row["account"],
                    "transaction_id": row["transaction_id"],
                    "reversal_of": row["reversal_of"],
                    "occurred_at": row["occurred_at"],
                }
                for row in late_reversals
            ],
        },
        "late_settlements": {
            "count": len(late_settlements),
            "signed_month_immutable": all(row not in month_rows for row in late_settlements),
            "carry_forward_rows": [
                {
                    "account": row["account"],
                    "transaction_id": row["transaction_id"],
                    "asset_id": row["asset_id"],
                    "occurred_at": row["occurred_at"],
                }
                for row in late_settlements
            ],
        },
        "totals_cents": {
            "gross": gross,
            "fees": fees,
            "known_cost": known_cost,
            "net_before_cost": net_before_cost,
            "net_after_known_cost": net_after_known_cost,
            "missing_cost_count": len(missing_costs),
        },
        "queue_drain": queue,
        "verifier_acceptance": {
            "duplicates_detected": exact_duplicates == 1 and len(conflicts) == 1,
            "missing_costs_detected": len(missing_costs) == 2,
            "late_reversals_detected": len(late_reversals) == 1,
            "late_settlements_detected": len(late_settlements) == 1,
            "distinct_assets_keep_identical_names": len({row["asset_id"] for row in month_rows if row["item_name"] == "Shared Name"}) == 3,
        },
        "signoff": {
            "ready": ready,
            "status": "ready_for_owner_review" if ready else "owner_review_required",
            "owner_actions": [
                "export the real Main and Rukia CSVs after the closed-month cutoff",
                "resolve missing cost rows before signing",
                "review conflicting duplicate rows before signing",
                "confirm late reversal and late settlement carry-forward treatment",
                "sign the generated owner_signoff artifact only after manual review",
            ],
        },
    }

    discrepancy_output = io.StringIO()
    discrepancy_writer = csv.DictWriter(
        discrepancy_output,
        fieldnames=["type", "account", "transaction_id", "asset_id", "detail"],
        lineterminator="\n",
        extrasaction="raise",
    )
    discrepancy_writer.writeheader()
    for row in sorted(discrepancies, key=lambda item: (item["type"], item["account"], item["transaction_id"])):
        discrepancy_writer.writerow(row)
    signoff_text = f"""# Synthetic monthly P&L owner sign-off artifact

artifact_schema: owner_signoff/v1
month: {signoff['month']}
cutoff: {signoff['cutoff']}
network: none
production_accounting_changed: false
real_exports_or_accounts_used: false
ready: {str(ready).lower()}

## Deterministic dry-run totals

- gross cents: {gross}
- fee cents: {fees}
- known cost cents: {known_cost}
- net before cost cents: {net_before_cost}
- net after known cost cents: {net_after_known_cost}
- missing cost rows: {len(missing_costs)}
- exact duplicates suppressed: {exact_duplicates}
- conflicting duplicates: {len(conflicts)}
- late reversals carried forward: {len(late_reversals)}
- late settlements carried forward: {len(late_settlements)}
- queue pending after drain: {queue['pending_after_drain']}

## Owner sign-off

unsigned — Eric must export the real CSVs, resolve every discrepancy, and manually sign.
"""
    files = {
        "reconciliation.json": (json.dumps(result, indent=2, sort_keys=True) + "\n").encode(),
        "discrepancies.csv": discrepancy_output.getvalue().encode(),
        "queue_drain.json": (json.dumps(queue, indent=2, sort_keys=True) + "\n").encode(),
        "signoff.md": signoff_text.encode(),
    }
    checksums = {
        "schema": SCHEMA,
        "algorithm": "sha256",
        "files": {name: hashlib.sha256(content).hexdigest() for name, content in sorted(files.items())},
    }
    files["checksums.json"] = (json.dumps(checksums, indent=2, sort_keys=True) + "\n").encode()
    return files, result


def remove_file_or_tree(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def lock_file_handle(handle) -> None:
    if os.name == "nt":
        import msvcrt

        handle.seek(0, os.SEEK_END)
        if handle.tell() == 0:
            handle.write(b"\0")
            handle.flush()
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
    else:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)


def unlock_file_handle(handle) -> None:
    if os.name == "nt":
        import msvcrt

        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


@contextmanager
def output_write_lock(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path.parent / f".{path.name}.lock"
    with lock_path.open("a+b") as handle:
        lock_file_handle(handle)
        try:
            yield
        finally:
            unlock_file_handle(handle)


def validate_output_path(path: Path) -> None:
    if path.is_symlink():
        raise fail("output path must not be a symbolic link")
    if not path.exists():
        return
    if not path.is_dir():
        raise fail("output path exists and is not a directory")
    entries = {entry.name for entry in path.iterdir()}
    if not entries:
        return
    if entries != set(GENERATED_FILES):
        raise fail("output directory is not empty and is not a prior synthetic verifier package")
    try:
        checksum_data = json.loads((path / "checksums.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise fail("prior output checksum manifest cannot be read") from exc
    recorded = checksum_data.get("files") if isinstance(checksum_data, dict) else None
    if not isinstance(recorded, dict):
        raise fail("prior output checksum manifest is malformed")
    actual = {
        name: hashlib.sha256((path / name).read_bytes()).hexdigest()
        for name in sorted(entries - {"checksums.json"})
    }
    if recorded != actual:
        raise fail("prior output checksum mismatch; refusing to overwrite edited reviewer files")


def write_package(path: Path, files: dict[str, bytes]) -> None:
    parent = path.parent
    backup = parent / f".{path.name}.backup"
    with output_write_lock(path):
        validate_output_path(path)
        if backup.exists() or backup.is_symlink():
            validate_output_path(backup)
            if not any(backup.iterdir()):
                raise fail("refusing to replace an unrecognized empty backup")
            if path.exists():
                if not any(path.iterdir()):
                    raise fail("empty output and existing backup require manual review")
                remove_file_or_tree(backup)
            else:
                os.replace(backup, path)
        staging = Path(tempfile.mkdtemp(prefix=f".{path.name}.", suffix=".staging", dir=parent))
        try:
            for name, content in sorted(files.items()):
                (staging / name).write_bytes(content)
        except BaseException:
            remove_file_or_tree(staging)
            raise
        if not path.exists():
            os.replace(staging, path)
            return
        os.replace(path, backup)
        try:
            os.replace(staging, path)
        except BaseException:
            if not path.exists() and backup.exists():
                os.replace(backup, path)
            raise
        remove_file_or_tree(backup)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("--fixture", default=str(Path(__file__).resolve().parents[1] / "fixtures" / "monthly_pnl_reconcile"))
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        fixture = Path(args.fixture)
        if not fixture.is_dir():
            raise fail("fixture directory is missing")
        files, result = verify(fixture)
        write_package(Path(args.out), files)
    except InputFailure as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except (OSError, shutil.Error) as exc:
        print(f"error: output write failed: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        print(f"monthly P&L reconciliation dry-run written to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
