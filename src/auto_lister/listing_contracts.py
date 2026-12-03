"""Provider-neutral contracts for safe listing orchestration.

This module has no provider or browser dependencies. Adapters can use the
models to keep intent, evidence, budgets, and pricing decisions consistent.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

UNCERTAIN_RESPONSES = frozenset({"timeout", "5xx", "ambiguous"})
BLOCKING_SIGNALS = frozenset({"captcha", "session_expired", "provider_block", "rate_limited"})
REDACTED = "[REDACTED]"
REDACT_KEYS = frozenset({"authorization", "api_key", "apikey", "cookie", "csrf", "password", "secret", "session", "token"})


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _json_value(value: Any) -> Any:
    if isinstance(value, datetime):
        return _utc(value).isoformat()
    if isinstance(value, Mapping):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    return value


def make_request_fingerprint(provider: str, operation: str, request: Mapping[str, Any]) -> str:
    payload = {"provider": provider, "operation": operation, "request": _json_value(request)}
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
    return hashlib.sha256(encoded).hexdigest()


@dataclass(frozen=True)
class CanonicalItem:
    app_id: int
    market_hash_name: str
    asset_id: str
    variant: str = ""
    style: str = ""
    attributes: Mapping[str, Any] = field(default_factory=dict)
    float_value: float | None = None
    paint_index: int | None = None
    paint_seed: int | None = None
    tradable: bool = False
    giftable: bool = False
    source_timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def __post_init__(self) -> None:
        if self.app_id <= 0 or not self.market_hash_name or not self.asset_id:
            raise ValueError("canonical item identity is incomplete")

    def to_dict(self) -> dict[str, Any]:
        data = _json_value(asdict(self))
        data["attributes"] = _json_value(dict(self.attributes))
        return data


@dataclass(frozen=True)
class ListingEvidence:
    item_identity: str
    account_identity: str
    fee_cents: int | None
    expected_direction: str
    observed_at: datetime
    price_observed_at: datetime
    signals: tuple[str, ...] = ()


@dataclass(frozen=True)
class GateResult:
    allowed: bool
    reasons: tuple[str, ...] = ()


class EvidenceGate:
    def __init__(self, max_age: timedelta = timedelta(minutes=5)) -> None:
        self.max_age = max_age

    def validate(self, evidence: ListingEvidence | None, mode: str, now: datetime) -> GateResult:
        if mode == "dry-run":
            return GateResult(True)
        if mode != "live":
            return GateResult(False, ("invalid_mode",))
        if evidence is None:
            return GateResult(False, ("missing_evidence",))
        current = _utc(now)
        reasons: list[str] = []
        if not evidence.item_identity:
            reasons.append("missing_item_identity")
        if not evidence.account_identity:
            reasons.append("missing_account_identity")
        if evidence.fee_cents is None or evidence.fee_cents < 0:
            reasons.append("missing_fee_evidence")
        if evidence.expected_direction not in {"list", "sell"}:
            reasons.append("unexpected_direction")
        if current - _utc(evidence.observed_at) > self.max_age:
            reasons.append("stale_item_identity")
        if current - _utc(evidence.price_observed_at) > self.max_age:
            reasons.append("stale_price")
        reasons.extend(sorted(BLOCKING_SIGNALS.intersection({signal.lower() for signal in evidence.signals})))
        return GateResult(not reasons, tuple(dict.fromkeys(reasons)))


@dataclass(frozen=True)
class ListingIntent:
    operation_id: str
    request_fingerprint: str
    provider: str
    account: str
    request: Mapping[str, Any]
    created_at: datetime
    status: str = "pending"
    response_class: str | None = None
    reconciliation_deadline: datetime | None = None
    provider_id: str | None = None

    @classmethod
    def create(cls, provider: str, account: str, request: Mapping[str, Any], now: datetime) -> ListingIntent:
        fingerprint = make_request_fingerprint(provider, "listing", request)
        operation_id = f"{provider}:{account}:{fingerprint[:24]}"
        return cls(operation_id, fingerprint, provider, account, dict(request), _utc(now))

    def with_response(self, response_class: str, provider_id: str | None = None) -> ListingIntent:
        status = "uncertain" if response_class in UNCERTAIN_RESPONSES else response_class
        deadline = self.reconciliation_deadline
        if response_class in UNCERTAIN_RESPONSES and deadline is None:
            deadline = self.created_at + timedelta(minutes=10)
        return replace(self, response_class=response_class, status=status, provider_id=provider_id, reconciliation_deadline=deadline)

    def to_dict(self) -> dict[str, Any]:
        return _json_value(asdict(self))

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ListingIntent:
        values = dict(data)
        for key in ("created_at", "reconciliation_deadline"):
            if values.get(key):
                values[key] = datetime.fromisoformat(values[key])
        return cls(**values)


class IntentStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def all(self) -> list[ListingIntent]:
        if not self.path.exists():
            return []
        data = json.loads(self.path.read_text(encoding="utf-8"))
        return [ListingIntent.from_dict(item) for item in data]

    def get(self, operation_id: str) -> ListingIntent | None:
        return next((item for item in self.all() if item.operation_id == operation_id), None)

    def upsert(self, intent: ListingIntent) -> ListingIntent:
        entries = {item.operation_id: item for item in self.all()}
        existing = entries.get(intent.operation_id)
        if existing is None or intent.status != "pending":
            entries[intent.operation_id] = intent
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(prefix=f"{self.path.name}.", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump([item.to_dict() for item in entries.values()], handle, sort_keys=True, indent=2)
                handle.write("\n")
            os.replace(temp_name, self.path)
        finally:
            if os.path.exists(temp_name):
                os.unlink(temp_name)
        return entries[intent.operation_id]


def reconcile_before_retry(
    intent: ListingIntent,
    provider_lookup: Callable[[ListingIntent], Mapping[str, Any] | None],
    now: datetime | None = None,
) -> ListingIntent:
    if intent.response_class not in UNCERTAIN_RESPONSES and intent.status != "pending":
        return intent
    if intent.reconciliation_deadline is not None and now is not None and _utc(now) > _utc(intent.reconciliation_deadline):
        raise RuntimeError("reconciliation deadline expired")
    observed = provider_lookup(intent)
    if observed:
        return replace(intent, status="confirmed", provider_id=str(observed.get("provider_id", "")) or None)
    raise RuntimeError("reconcile uncertain listing intent before retry")


@dataclass
class ProviderBudget:
    provider: str
    account: str
    remaining_quota: int | None = None
    retry_after_until: datetime | None = None
    cache_expires_at: datetime | None = None
    circuit_state: str = "closed"

    def can_request(self, now: datetime, cost: int = 1) -> bool:
        if self.circuit_state != "closed":
            return False
        if self.remaining_quota is not None and self.remaining_quota < cost:
            return False
        return self.retry_after_until is None or _utc(now) >= _utc(self.retry_after_until)

    def apply_response(self, status: int, headers: Mapping[str, str], now: datetime) -> None:
        remaining = headers.get("X-RateLimit-Remaining") or headers.get("X-Rate-Limit-Remaining")
        if remaining is not None and remaining.isdigit():
            self.remaining_quota = int(remaining)
        if status == 429:
            try:
                seconds = max(0, int(float(headers.get("Retry-After", "60"))))
            except ValueError:
                seconds = 60
            self.retry_after_until = _utc(now) + timedelta(seconds=seconds)
        elif status in {401, 403}:
            self.circuit_state = "open"
        cache_control = headers.get("Cache-Control", "")
        for directive in cache_control.split(","):
            name, _, raw_seconds = directive.strip().partition("=")
            if name.lower() == "max-age" and raw_seconds.isdigit():
                self.cache_expires_at = _utc(now) + timedelta(seconds=int(raw_seconds))
                break

    def to_dict(self) -> dict[str, Any]:
        return _json_value(asdict(self))

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ProviderBudget:
        values = dict(data)
        for key in ("retry_after_until", "cache_expires_at"):
            if values.get(key):
                values[key] = datetime.fromisoformat(values[key])
        return cls(**values)


@dataclass(frozen=True)
class PriceComparable:
    price_cents: int
    observed_at: datetime
    liquidity: float


@dataclass(frozen=True)
class PriceAssessment:
    accepted: bool
    gross_price_cents: int | None
    net_price_cents: int | None
    confidence: float
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class ProviderSnapshot:
    provider: str
    route: str
    observed_at: datetime
    selectors: tuple[str, ...]
    payload: Any

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "route": self.route,
            "observed_at": _utc(self.observed_at).isoformat(),
            "selectors": list(self.selectors),
            "payload": sanitize_snapshot(self.payload),
        }


def assess_price(
    comparables: list[PriceComparable],
    fee_bps: int,
    now: datetime,
    min_comparables: int = 5,
    max_age: timedelta = timedelta(hours=1),
) -> PriceAssessment:
    current = _utc(now)
    fresh = [item for item in comparables if current - _utc(item.observed_at) <= max_age and item.price_cents > 0 and item.liquidity > 0]
    reasons: list[str] = []
    if len(fresh) < min_comparables:
        reasons.append("insufficient_comparables")
    if not fresh:
        reasons.append("no_fresh_comparables")
        return PriceAssessment(False, None, None, 0.0, tuple(dict.fromkeys(reasons)))
    prices = sorted(item.price_cents for item in fresh)
    gross = prices[len(prices) // 2]
    net = round(gross * (10000 - max(0, fee_bps)) / 10000)
    count_score = min(1.0, len(fresh) / max(1, min_comparables))
    liquidity_score = min(1.0, sum(item.liquidity for item in fresh) / len(fresh))
    age_score = min(1.0, sum(max(0.0, 1 - (current - _utc(item.observed_at)) / max_age) for item in fresh) / len(fresh))
    confidence = round(count_score * 0.4 + liquidity_score * 0.35 + age_score * 0.25, 4)
    return PriceAssessment(not reasons, gross, net, confidence, tuple(reasons))


def sanitize_snapshot(payload: Any, max_bytes: int = 32_000) -> Any:
    def clean(value: Any, key: str = "") -> Any:
        normalized = key.lower().replace("-", "_")
        if normalized in REDACT_KEYS or any(token in normalized for token in ("token", "secret", "password", "cookie", "authorization", "api_key", "csrf")):
            return REDACTED
        if isinstance(value, Mapping):
            return {str(k): clean(v, str(k)) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [clean(item) for item in value]
        if isinstance(value, (str, int, float, bool)) or value is None:
            return value
        return str(value)

    result = clean(payload)
    encoded = json.dumps(result, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
    if len(encoded) <= max_bytes:
        return result
    digest = hashlib.sha256(encoded).hexdigest()
    return {"truncated": True, "sha256": digest, "byte_length": len(encoded)}
