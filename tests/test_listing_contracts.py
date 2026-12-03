import importlib.util
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest


def _module_path() -> Path:
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "src" / "auto_lister" / "listing_contracts.py"
        if candidate.is_file():
            return candidate
    raise RuntimeError("listing_contracts.py not found")


_MODULE_SPEC = importlib.util.spec_from_file_location(
    "listing_contracts",
    _module_path(),
)
_MODULE = importlib.util.module_from_spec(_MODULE_SPEC)
assert _MODULE_SPEC.loader is not None
sys.modules["listing_contracts"] = _MODULE
_MODULE_SPEC.loader.exec_module(_MODULE)

CanonicalItem = _MODULE.CanonicalItem
EvidenceGate = _MODULE.EvidenceGate
IntentStore = _MODULE.IntentStore
ListingEvidence = _MODULE.ListingEvidence
ListingIntent = _MODULE.ListingIntent
PriceComparable = _MODULE.PriceComparable
ProviderBudget = _MODULE.ProviderBudget
ProviderSnapshot = _MODULE.ProviderSnapshot
assess_price = _MODULE.assess_price
make_request_fingerprint = _MODULE.make_request_fingerprint
reconcile_before_retry = _MODULE.reconcile_before_retry
sanitize_snapshot = _MODULE.sanitize_snapshot


NOW = datetime(2026, 12, 2, 18, 0, tzinfo=timezone.utc)


def test_canonical_item_serializes_stable_cross_game_fields():
    item = CanonicalItem(
        app_id=730,
        market_hash_name="AK-47 | Redline (Field-Tested)",
        asset_id="123",
        variant="skin",
        style="field-tested",
        attributes={"paint_index": 44, "stickers": ["foo"]},
        float_value=0.21,
        tradable=True,
        giftable=False,
        source_timestamp=NOW,
    )
    encoded = item.to_dict()
    assert encoded["app_id"] == 730
    assert encoded["asset_id"] == "123"
    assert encoded["source_timestamp"] == "2026-12-02T18:00:00+00:00"


def test_request_fingerprint_is_order_independent():
    first = make_request_fingerprint("csfloat", "list", {"asset_id": "123", "price": 100})
    second = make_request_fingerprint("csfloat", "list", {"price": 100, "asset_id": "123"})
    assert first == second


def test_evidence_gate_rejects_stale_identity_and_protected_signals():
    evidence = ListingEvidence(
        item_identity="item-v1",
        account_identity="account-v1",
        fee_cents=10,
        expected_direction="list",
        observed_at=NOW - timedelta(minutes=10),
        price_observed_at=NOW,
        signals=("captcha",),
    )
    result = EvidenceGate(max_age=timedelta(minutes=5)).validate(evidence, mode="live", now=NOW)
    assert not result.allowed
    assert "stale_item_identity" in result.reasons
    assert "captcha" in result.reasons


def test_dry_run_does_not_require_live_mutation_evidence():
    result = EvidenceGate().validate(None, mode="dry-run", now=NOW)
    assert result.allowed


def test_price_assessment_requires_liquidity_and_fresh_comparables():
    comps = [
        PriceComparable(price_cents=1000, observed_at=NOW - timedelta(minutes=5), liquidity=1.0)
        for _ in range(5)
    ]
    assessment = assess_price(comps, fee_bps=500, now=NOW, min_comparables=5, max_age=timedelta(hours=1))
    assert assessment.accepted
    assert assessment.net_price_cents == 950
    thin = assess_price(comps[:2], fee_bps=500, now=NOW, min_comparables=5, max_age=timedelta(hours=1))
    assert not thin.accepted
    assert "insufficient_comparables" in thin.reasons


def test_snapshot_redacts_credentials_and_truncates_payload():
    snapshot = sanitize_snapshot({"Authorization": "secret", "nested": {"api_key": "secret", "ok": "value"}}, max_bytes=200)
    assert snapshot["Authorization"] == "[REDACTED]"
    assert snapshot["nested"]["api_key"] == "[REDACTED]"
    assert snapshot["nested"]["ok"] == "value"
    truncated = sanitize_snapshot({"body": "x" * 500}, max_bytes=100)
    assert truncated["truncated"] is True


def test_provider_snapshot_keeps_route_selectors_and_sanitizes_payload():
    snapshot = ProviderSnapshot("csfloat", "/api/v1/listings", NOW, ("asset_id", "price"), {"token": "secret"})
    encoded = snapshot.to_dict()
    assert encoded["route"] == "/api/v1/listings"
    assert encoded["selectors"] == ["asset_id", "price"]
    assert encoded["payload"]["token"] == "[REDACTED]"


def test_intent_store_deduplicates_and_reconciles_before_retry(tmp_path):
    store = IntentStore(tmp_path / "intents.json")
    intent = ListingIntent.create("csfloat", "account-1", {"asset_id": "123", "price": 100}, NOW)
    assert store.upsert(intent).operation_id == intent.operation_id
    assert store.upsert(intent).operation_id == intent.operation_id
    assert len(store.all()) == 1
    timed_out = intent.with_response("timeout")
    store.upsert(timed_out)
    assert store.get(intent.operation_id).reconciliation_deadline == NOW + timedelta(minutes=10)
    observed = reconcile_before_retry(timed_out, provider_lookup=lambda value: {"provider_id": "p1"})
    assert observed.status == "confirmed"
    assert observed.provider_id == "p1"


def test_uncertain_intent_without_reconciliation_is_blocked():
    intent = ListingIntent.create("csfloat", "account-1", {"asset_id": "123"}, NOW).with_response("timeout")
    with pytest.raises(RuntimeError, match="reconcile"):
        reconcile_before_retry(intent, provider_lookup=lambda value: None)


def test_reconciliation_deadline_blocks_late_lookup():
    intent = ListingIntent.create("csfloat", "account-1", {"asset_id": "123"}, NOW).with_response("5xx")
    with pytest.raises(RuntimeError, match="deadline"):
        reconcile_before_retry(intent, provider_lookup=lambda value: {"provider_id": "p1"}, now=NOW + timedelta(minutes=11))


def test_provider_budget_persists_retry_after_and_blocks_requests():
    budget = ProviderBudget(provider="skinport", account="account-1")
    budget.apply_response(429, {"Retry-After": "120", "Cache-Control": "max-age=300"}, NOW)
    assert not budget.can_request(NOW + timedelta(seconds=30))
    encoded = budget.to_dict()
    restored = ProviderBudget.from_dict(encoded)
    assert not restored.can_request(NOW + timedelta(seconds=30))
    assert restored.can_request(NOW + timedelta(seconds=121))
    assert restored.cache_expires_at == NOW + timedelta(seconds=300)
