# Competitor audit implementation log

## Scope

Branch `implement/competitor-audit-2026-12` adds a provider-neutral listing contract layer. The change covers idempotent listing intents, reconciliation before retry, provider quota and cooldown state, live evidence gates, canonical item fields, confidence pricing, and sanitized provider snapshots.

## Decisions and assumptions

- The public checkout contains git-crypt ciphertext for the existing Python package and test configuration. The repository key was not available in this task, so the encrypted runtime modules were left untouched.
- The implementation is a standard-library module at `src/auto_lister/listing_contracts.py`. Future adapters can call it without adding provider or browser dependencies.
- Dry-run validation returns an allowed result without live evidence. Live mode requires current item and account identity, fee evidence, expected direction, fresh price evidence, and no provider-block signals.
- Uncertain outcomes include timeout, 5xx, and ambiguous responses. A lookup callback must reconcile them before a retry can be considered.
- Provider blocks and authentication failures open the budget circuit. Retry-After and remaining quota are persisted as provider/account state.
- Pricing uses integer cents, a minimum comparable count, freshness, positive liquidity, fee adjustment, and a bounded confidence score.
- Snapshot sanitization redacts credential-like keys and returns a digest summary when the serialized result exceeds the configured byte limit.

## Commands and outcomes

- `git clone https://github.com/ChardXBT/auto-lister.git` did not complete and left an empty `.git` directory. Recovery used the public `main.zip` archive, then initialized a local Git history from that exact tree.
- Research documents were read from the local audit reports and the `research/competitor-audit-2026-12` branch copies of `UPGRADE_BACKLOG.md` and `DEEP_DIVE_skinshift-public.md`.
- Initial `pytest -q tests/test_listing_contracts.py` failed during collection because the encrypted `tests/conftest.py` contains ciphertext and cannot be parsed without the git-crypt key.
- A temporary isolated runner loaded the new plaintext test file without the encrypted conftest. The expected TDD red state was observed because `listing_contracts.py` did not exist.
- After implementation, `pytest -q work/contract-tests/test_listing_contracts.py` passed with `9 passed`.
- `pytest -q work/contract-tests/test_listing_contracts.py` passed with `11 passed` after the final changes.
- `ruff check src/auto_lister/listing_contracts.py tests/test_listing_contracts.py` passed with `All checks passed!`.
- `py -m py_compile src/auto_lister/listing_contracts.py tests/test_listing_contracts.py` completed with exit code 0.
- `mypy src/auto_lister/listing_contracts.py --no-incremental` was blocked because mypy followed the encrypted `src/auto_lister/__init__.py` and could not decode it as UTF-8.
- `git diff --check` completed with exit code 0.
- The repository-wide `pytest -q` command remains blocked at collection by the encrypted conftest. No attempt was made to unlock or inspect credentials.
- The branch was recreated from fetched `origin/main` at the current default-branch commit. The earlier archive snapshot remains only on a local backup branch.

## Verification and privacy

- The new module and test use only the Python standard library plus pytest for the test runner.
- No provider writes, browser sessions, credentials, CAPTCHA actions, proxy rotation, identity rotation, or quota evasion were used.
- Changed files were checked for obvious credential values and the snapshot code redacts credential-like fields before persistence.

## Remaining blocker

The full existing test suite and encrypted runtime integration cannot be executed in this checkout without the repository's git-crypt key. The new contract tests provide isolated coverage for the added plaintext surface.

## Final identifiers

- Branch `implement/competitor-audit-2026-12`.
- Implementation commit `f7aed35f44cafdec7fd691126329e769ccd9c083` was pushed successfully to `origin`.
- Verification log commit `6306c38` was pushed successfully to `origin`.
- Final branch tip commit `9a144b9bb652bf4840d3f7ecec24dcf0cdcd0fec` was pushed successfully to `origin`.
- Type-check limitation commit `3e52580ff200eebe018773b136c73828b480cfa0` was pushed successfully to `origin` before this final log refresh.
