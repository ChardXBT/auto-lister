# Listing Orchestration Contracts Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use subagent-driven-development (recommended) or executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add tested provider-neutral contracts for safe listing intent reconciliation and pricing.

**Architecture:** A standard-library module owns immutable data models, pure validation, and atomic JSON intent persistence. Provider adapters supply only lookup and execution callbacks, so live writes remain behind evidence and budget gates.

**Tech Stack:** Python 3, dataclasses, enums, hashlib, json, pathlib, tempfile, unittest/pytest.

**Spec:** `docs/superpowers/specs/2026-12-02-listing-orchestration-contracts-design.md`

## Global Constraints

- Use integer minor currency units.
- Reconcile before retry after timeout or 5xx.
- Stop on provider block, rate limit, CAPTCHA, session expiry, stale or ambiguous evidence.
- Keep dry-run and live modes mutually exclusive.
- Use standard library only.

## Review Focus

- Duplicate intent requests produce one operation identity.
- Uncertain provider responses never trigger a blind retry.
- Retry-After and quota state survive process restart.
- Missing or stale evidence blocks live mutation.
- Thin or stale comparable sets cannot produce an accepted price.

---

### Task 1: Provider-neutral data models and gates

**Files:**
- Create: `src/auto_lister/listing_contracts.py`
- Test: `tests/test_listing_contracts.py`

**Interfaces:**
- `CanonicalItem`, `ListingEvidence`, `ListingIntent`, `ProviderBudget`, `PriceComparable`, `PriceAssessment`, and `ProviderSnapshot` data classes.
- `make_request_fingerprint`, `assess_price`, `sanitize_snapshot`, and `EvidenceGate.validate`.

- [ ] Write failing tests for canonical serialization, fingerprint stability, evidence failures, price thresholds, and snapshot redaction.
- [ ] Run `pytest tests/test_listing_contracts.py -q` and confirm the expected import failures.
- [ ] Implement the minimal models and pure functions.
- [ ] Run the focused test file and confirm it passes.
- [ ] Commit the model and gate increment.

### Task 2: Durable intent reconciliation and provider budget

**Files:**
- Modify: `src/auto_lister/listing_contracts.py`
- Test: `tests/test_listing_contracts.py`

**Interfaces:**
- `IntentStore.upsert`, `IntentStore.get`, and `reconcile_before_retry`.
- `ProviderBudget.apply_response`, `ProviderBudget.can_request`, and `ProviderBudget.to_dict`.

- [ ] Write failing tests for duplicate upsert, timeout reconciliation, 5xx reconciliation, and persisted cooldown.
- [ ] Run the focused test file and confirm the new failures.
- [ ] Implement atomic intent persistence and fail-closed reconciliation.
- [ ] Run the focused test file and confirm it passes.
- [ ] Commit the persistence increment.

### Task 3: Documentation, full verification, and sanitized log

**Files:**
- Create: `docs/competitor-audit/IMPLEMENTATION_LOG.md`

- [ ] Record decisions, assumptions, commands, tests, failures, recoveries, blockers, and final identifiers without secrets.
- [ ] Run the repository test suite and any available lint/type checks.
- [ ] Run a privacy surface audit over changed files and Git tracking.
- [ ] Commit the log and final changes.
- [ ] Push `implement/competitor-audit-2026-12` and record the final commit and push result.
