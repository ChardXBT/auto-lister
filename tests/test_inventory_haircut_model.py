import json
import unittest

from inventory_haircut_model import build_inventory_haircut_model, write_month_end_audit


def assumptions():
    return {
        "stale_per_day_bps": 200,
        "stale_cap_bps": 1500,
        "hold_per_day_bps": 50,
        "hold_cap_bps": 800,
        "time_per_day_bps": 20,
        "time_cap_bps": 800,
        "liquidity_bps": {"high": 100, "medium": 300, "low": 800},
        "risk_bps": {"low": 100, "medium": 400, "high": 1000},
    }


def fix(rows):
    return {"schema": "inventory-haircut-fixture/v1", "assumptions": assumptions(), "rows": rows}


def row(**kw):
    d = {
        "item_id": "ordinary",
        "category": "ordinary",
        "acquisition_price": 100,
        "external_price": 110,
        "fee_bps": 1000,
        "stale_days": 0,
        "trade_hold_days": 0,
        "liquidity": "high",
        "risk": "low",
        "time_to_exit_days": 2,
    }
    d.update(kw)
    return d


class T(unittest.TestCase):
    def test_cash_exit_at_cost_uses_reported_cents(self):
        prices = row(external_price=1.13, acquisition_price=1.00)
        decision = build_inventory_haircut_model(fix([prices]), "2026-11-30")["rows"][0]
        self.assertEqual(decision["expected_cash_exit"], 1.00)
        self.assertEqual(decision["decision"], "paper-review")

    def test_dimensions_and_categories(self):
        rows = [
            row(),
            row(item_id="rare", category="rare-pattern", liquidity="medium", time_to_exit_days=7),
            row(item_id="craft", category="applied-craft", external_price=130),
            row(
                item_id="low", category="low-volume", liquidity="low", risk="high", time_to_exit_days=30
            ),
        ]
        out = build_inventory_haircut_model(fix(rows), as_of="2026-11-30")
        self.assertEqual(len(out["rows"]), 4)
        self.assertEqual(
            {x["category"] for x in out["rows"]},
            {"ordinary", "rare-pattern", "applied-craft", "low-volume"},
        )
        a = out["rows"][0]
        self.assertEqual(a["acquisition_price"], 100)
        self.assertNotEqual(a["internal_book_value"], a["expected_cash_exit"])
        self.assertIn("fee", a["haircuts"])

    def test_stale_hold_liquidity_risk_time_increase_haircut(self):
        plain = build_inventory_haircut_model(fix([row()]), as_of="2026-11-30")["rows"][0]
        risky = build_inventory_haircut_model(
            fix(
                [
                    row(
                        stale_days=7,
                        trade_hold_days=8,
                        liquidity="low",
                        risk="high",
                        time_to_exit_days=30,
                    )
                ]
            ),
            as_of="2026-11-30",
        )["rows"][0]
        self.assertLess(risky["expected_cash_exit"], plain["expected_cash_exit"])
        self.assertGreater(risky["total_haircut_percent"], plain["total_haircut_percent"])

    def test_missing_or_invalid_never_prices(self):
        out = build_inventory_haircut_model(fix([row(external_price=None)]), as_of="2026-11-30")
        self.assertIsNone(out["rows"][0]["expected_cash_exit"])
        self.assertEqual(out["rows"][0]["decision"], "unresolved")
        with self.assertRaises(ValueError):
            build_inventory_haircut_model(fix([row(fee_bps=-1)]), as_of="2026-11-30")

    def test_duplicate_and_unknown_values_rejected(self):
        with self.assertRaises(ValueError):
            build_inventory_haircut_model(fix([row(), row()]), as_of="2026-11-30")
        with self.assertRaises(ValueError):
            build_inventory_haircut_model(fix([row(liquidity="unknownish")]), as_of="2026-11-30")

    def test_fixture_and_month_end_audit(
        self,
    ):
        with open("tests/fixtures/inventory_haircut_v1.json", encoding="utf8") as handle:
            f = json.load(handle)
        out = build_inventory_haircut_model(f, as_of="2026-11-30")
        audit = write_month_end_audit(out)
        self.assertEqual(audit["schema"], "inventory-haircut-month-end-audit/v1")
        self.assertEqual(audit["row_count"], 4)
        self.assertIn("total_expected_cash_exit", audit)

    def test_negative_prices_bad_as_of_and_missing_assumptions_rejected(self):
        fixture = {"schema": "inventory-haircut-fixture/v1", "rows": [row()]}
        with self.assertRaisesRegex(ValueError, "assumptions"):
            build_inventory_haircut_model(fixture, as_of="2026-11-30")
        fixture = {
            "schema": "inventory-haircut-fixture/v1",
            "assumptions": assumptions(),
            "rows": [row(external_price=-1)],
        }
        with self.assertRaisesRegex(ValueError, "external_price"):
            build_inventory_haircut_model(fixture, as_of="2026-11-30")
        fixture["rows"] = [row()]
        with self.assertRaisesRegex(ValueError, "as_of"):
            build_inventory_haircut_model(fixture, as_of="not-a-date")

    def test_unresolved_book_value_is_not_invented(self):
        out = build_inventory_haircut_model(
            {
                "schema": "inventory-haircut-fixture/v1",
                "assumptions": assumptions(),
                "rows": [row(external_price=None)],
            },
            as_of="2026-11-30",
        )
        self.assertIsNone(out["rows"][0]["internal_book_value"])

    def test_cli_exports_audit_and_refuses_to_overwrite(self):
        import tempfile
        from pathlib import Path
        from inventory_haircut_model import main

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "audit.json"
            args = ["tests/fixtures/inventory_haircut_v1.json", "2026-11-30", "--audit", str(output)]
            self.assertEqual(main(args), 0)
            report = json.loads(output.read_bytes())
            self.assertEqual(report["row_count"], 4)
            self.assertIs(report["paper_only"], True)
            with self.assertRaises(FileExistsError):
                main(args)

    def test_entrypoint(self):
        import contextlib
        import io
        import sys

        from inventory_haircut_model import main

        out = io.StringIO()
        argv = sys.argv
        try:
            sys.argv = ["x", "tests/fixtures/inventory_haircut_v1.json", "2026-11-30"]
            with contextlib.redirect_stdout(out):
                self.assertEqual(main(), 0)
        finally:
            sys.argv = argv
        self.assertIn("inventory-haircut-e2e rows=4 ok", out.getvalue())

    def test_zero_and_huge_money_edges_do_not_emit_nonfinite_results(self):
        zero = build_inventory_haircut_model(
            fix([row(external_price=0, acquisition_price=0)]), as_of="2026-11-30"
        )["rows"][0]
        self.assertEqual(zero["expected_cash_exit"], 0)
        self.assertEqual(zero["internal_book_value"], 0)
        with self.assertRaisesRegex(ValueError, "finite"):
            build_inventory_haircut_model(
                fix([row(external_price=1e308, fee_bps=10000)]), as_of="2026-11-30"
            )


if __name__ == "__main__":
    unittest.main()
