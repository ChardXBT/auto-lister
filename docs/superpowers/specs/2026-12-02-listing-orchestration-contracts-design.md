# Listing Orchestration Contracts

## Intent

Add a provider-neutral, plaintext contract layer for safe listing orchestration. The layer makes external writes idempotent, evidence-gated, budget-aware, and recoverable after uncertain responses. It also gives discovery code a canonical item shape, confidence-scored pricing, and sanitized provider contract snapshots.

## Goals

- Persist an operation id, request fingerprint, provider response class, and reconciliation deadline for each listing intent.
- Reconcile after timeout or 5xx before any retry.
- Persist provider quota, Retry-After cooldown, cache TTL, and circuit state per provider and account.
- Require current item identity, account identity, fee evidence, expected direction, and fresh pricing before live mutation.
- Keep dry-run and live modes mutually exclusive.
- Normalize cross-game item identity and calculate a confidence score from fees, liquidity, age, and comparable count.
- Sanitize provider response snapshots before persistence.

## Non-goals

- Provider-specific HTTP clients or browser automation.
- CAPTCHA bypass, proxy or identity rotation, token scraping, or quota evasion.
- Unlocking or editing the repository's encrypted account and bot modules.

## Constraints

- Use only the Python standard library.
- Store money in integer minor units.
- Treat rate limits, CAPTCHA, session expiry, stale data, ambiguous responses, and provider blocks as stop conditions.
- External writes require a caller-supplied reconcile callback and explicit live mode.

## Approaches

1. Modify encrypted provider modules in place. This matches the existing runtime but cannot be reviewed or verified from the public checkout because the git-crypt key is unavailable.
2. Add a small provider-neutral plaintext contract module with unit tests. This is the selected approach because it is reviewable, safe to import from future adapters, and keeps provider writes behind explicit interfaces.
3. Add a new dependency or service. This adds deployment and secret-surface cost without evidence that the repository needs it.

## Design

`src/auto_lister/listing_contracts.py` contains immutable data models and pure gates. `IntentStore` persists intents with atomic replace. `reconcile_before_retry` requires a provider lookup after an uncertain result. `ProviderBudget` tracks quota and cooldown. `EvidenceGate` validates live-write evidence. `assess_price` rejects stale or thin comparable sets and returns a fee-adjusted confidence score. `sanitize_snapshot` strips credential-like fields and truncates nested payloads.

## Verification

Tests cover idempotent fingerprints, timeout reconciliation, cooldown persistence, evidence failures, dry-run/live separation, canonical item serialization, fee and liquidity thresholds, and snapshot redaction.
