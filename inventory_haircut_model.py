from __future__ import annotations

import argparse
import json
import math
import re
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from typing import Any

S = "inventory-haircut-fixture/v1"
A = "inventory-haircut-month-end-audit/v1"
CAT = {"ordinary", "rare-pattern", "applied-craft", "low-volume"}
LIQUIDITIES = {"high", "medium", "low"}
RISKS = {"low", "medium", "high"}


def num(v, n, null=False):
    if v is None and null:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
        raise ValueError(n)
    return float(v)


def money_cents(value):
    # Keep decisions and the two-decimal report on the same rounding boundary.
    with localcontext() as ctx:
        ctx.prec = 330
        return int((Decimal(str(value)) * 100).to_integral_value(rounding=ROUND_HALF_EVEN))


def validate(r):
    if r.get("category") not in CAT:
        raise ValueError("category")
    if r.get("liquidity") not in LIQUIDITIES:
        raise ValueError("liquidity")
    if r.get("risk") not in RISKS:
        raise ValueError("risk")
    out = {k: r.get(k) for k in ["item_id", "category", "liquidity", "risk"]}
    if not isinstance(out["item_id"], str) or not out["item_id"]:
        raise ValueError("item_id")
    for k in ["acquisition_price", "external_price"]:
        out[k] = num(r.get(k), k, True)
        if out[k] is not None and out[k] < 0:
            raise ValueError(k)
    for k in ["stale_days", "trade_hold_days", "time_to_exit_days"]:
        out[k] = num(r.get(k), k)
        if out[k] < 0:
            raise ValueError(k)
    out["fee_bps"] = num(r.get("fee_bps"), "fee_bps")
    if not 0 <= out["fee_bps"] <= 10000:
        raise ValueError("fee_bps")
    return out


def _bps(v, n):
    v = num(v, n)
    if not 0 <= v <= 10000:
        raise ValueError(n)
    return v


def assumptions(fixture):
    a = fixture.get("assumptions")
    if not isinstance(a, dict):
        raise ValueError("assumptions")
    out = {
        k: _bps(a.get(k), k)
        for k in [
            "stale_per_day_bps",
            "stale_cap_bps",
            "hold_per_day_bps",
            "hold_cap_bps",
            "time_per_day_bps",
            "time_cap_bps",
        ]
    }
    for key, allowed in [("liquidity_bps", LIQUIDITIES), ("risk_bps", RISKS)]:
        m = a.get(key)
        if not isinstance(m, dict) or set(m) != allowed:
            raise ValueError(key)
        out[key] = {k: _bps(m.get(k), key + "." + k) for k in allowed}
    return out


def _date(v):
    if not isinstance(v, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
        raise ValueError("as_of")
    import datetime

    try:
        datetime.date.fromisoformat(v)
    except ValueError as e:
        raise ValueError("as_of") from e
    return v


def build_inventory_haircut_model(fixture: dict[str, Any], as_of: str) -> dict[str, Any]:
    if (
        not isinstance(fixture, dict)
        or fixture.get("schema") != S
        or not isinstance(fixture.get("rows"), list)
    ):
        raise ValueError("schema")
    a = assumptions(fixture)
    as_of = _date(as_of)
    seen = set()
    rows = []
    for raw in fixture["rows"]:
        r = validate(dict(raw))
        if r["item_id"] in seen:
            raise ValueError("duplicate item_id")
        seen.add(r["item_id"])
        if r["external_price"] is None or r["acquisition_price"] is None:
            rows.append(
                {
                    **r,
                    "internal_book_value": None,
                    "haircuts": {},
                    "total_haircut_percent": None,
                    "expected_cash_exit": None,
                    "decision": "unresolved",
                }
            )
            continue
        fee = r["external_price"] * r["fee_bps"] / 10000
        stale = (
            r["external_price"]
            * min(a["stale_per_day_bps"] * r["stale_days"], a["stale_cap_bps"])
            / 10000
        )
        hold = (
            r["external_price"]
            * min(a["hold_per_day_bps"] * r["trade_hold_days"], a["hold_cap_bps"])
            / 10000
        )
        liq = r["external_price"] * a["liquidity_bps"][r["liquidity"]] / 10000
        risk = r["external_price"] * a["risk_bps"][r["risk"]] / 10000
        time = (
            r["external_price"]
            * min(a["time_per_day_bps"] * r["time_to_exit_days"], a["time_cap_bps"])
            / 10000
        )
        if not all(math.isfinite(x) for x in (fee, stale, hold, liq, risk, time)):
            raise ValueError("finite haircut amounts")
        cuts = {
            "fee": round(fee, 2),
            "stale_price": round(stale, 2),
            "trade_hold": round(hold, 2),
            "liquidity": round(liq, 2),
            "fraud_or_mismatch_risk": round(risk, 2),
            "time_to_exit": round(time, 2),
        }
        external_cents = money_cents(r["external_price"])
        exit_cents = max(0, external_cents - sum(money_cents(value) for value in cuts.values()))
        exitv = exit_cents / 100
        book = (
            max(
                0,
                external_cents
                - sum(
                    money_cents(cuts[key])
                    for key in ("liquidity", "fraud_or_mismatch_risk", "stale_price")
                ),
            )
            / 100
        )
        rows.append(
            {
                **r,
                "internal_book_value": round(book, 2),
                "haircuts": cuts,
                "total_haircut_percent": round((1 - exit_cents / external_cents) * 100, 2)
                if external_cents
                else None,
                "expected_cash_exit": round(exitv, 2),
                "decision": "paper-review"
                if exit_cents >= money_cents(r["acquisition_price"])
                else "paper-avoid",
            }
        )
    return {
        "schema": "inventory-haircut-report/v1",
        "as_of": as_of,
        "paper_only": True,
        "rows": rows,
        "category_comparison": {c: sum(1 for x in rows if x["category"] == c) for c in sorted(CAT)},
    }


def write_month_end_audit(report):
    rows = report["rows"]
    priced = [x for x in rows if x["expected_cash_exit"] is not None]
    return {
        "schema": A,
        "as_of": report["as_of"],
        "paper_only": True,
        "row_count": len(rows),
        "unresolved_count": len(rows) - len(priced),
        "total_acquisition_price": sum(money_cents(x["acquisition_price"] or 0) for x in rows) / 100,
        "total_internal_book_value": sum(money_cents(x["internal_book_value"] or 0) for x in rows) / 100,
        "total_expected_cash_exit": sum(money_cents(x["expected_cash_exit"] or 0) for x in priced) / 100,
        "categories": report["category_comparison"],
    }


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("fixture")
    p.add_argument("as_of")
    p.add_argument("--audit", help="write a new synthetic month-end JSON audit")
    a = p.parse_args(argv)
    with open(a.fixture, encoding="utf8") as h:
        f = json.load(h)
    r = build_inventory_haircut_model(f, a.as_of)
    audit = write_month_end_audit(r)
    if a.audit:
        body = json.dumps(audit, indent=2, sort_keys=True, allow_nan=False)
        with open(a.audit, "x", encoding="utf-8", newline="\n") as stream:
            stream.write(body + "\n")
    print(f"inventory-haircut-e2e rows={len(r['rows'])} ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
