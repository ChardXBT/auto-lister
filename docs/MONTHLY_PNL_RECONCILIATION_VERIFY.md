# Synthetic monthly P&L reconciliation dry-run verifier

`tools/monthly_pnl_reconciliation_verify.py` is an owner-ready dry-run harness for the monthly close. It reads only generated plaintext fixtures under `fixtures/monthly_pnl_reconcile/`; it never reads real CSV exports, encrypted state, secrets, network resources, marketplace accounts or production accounting data, and it changes no prices, caps, thresholds, listings or queue state.

## Normal entry point

```bash
python3 tools/monthly_pnl_reconciliation_verify.py --out /tmp/pnl-reconcile --json
```

The command writes a deterministic package:

- `reconciliation.json` — machine-readable boundary, deduplication, missing-cost, reversal, total, queue and sign-off results.
- `discrepancies.csv` — owner-review rows for conflicting duplicates, missing costs, late reversals and late settlement evidence.
- `queue_drain.json` — idempotent reminder/recheck queue-drain result, including timeout retry and duplicate suppression counts.
- `signoff.md` — portable owner-signoff artifact. It remains unsigned until Eric manually reviews real exports.
- `checksums.json` — SHA-256 checksums for every generated artifact.

## Synthetic coverage

The generated Main/Rukia-shaped CSVs cover both accounts at the exact signed-off UTC cutoff, a post-cutoff sale, exact duplicate exports, a conflicting duplicate payload, blank cost basis in both accounts, identical item names on distinct assets, a post-cutoff reversal of a signed month sale, and post-cutoff settlement evidence. Reordered input rows produce byte-identical artifacts. Malformed rows, duplicate CSV headers, non-integer cents, non-UTC timestamps, stale signoff metadata, duplicate JSON keys and malformed queue records fail before output is written.

The verifier never treats missing cost as zero cost. Conflicting duplicates and missing cost rows make `signoff.ready` false. A late reversal does not rewrite the immutable signed month; it is carried forward for reversal recheck. Settlement rows are cash/evidence rows rather than new P&L revenue; post-cutoff settlement evidence is carried forward for owner review without changing the signed month. Queue draining is idempotent: a timeout is retried once in the fixture, a duplicate idempotency key is suppressed, and no pending synthetic job remains.

Writes use a sibling lock, staging directory and backup swap. A crash while staging leaves the prior package intact; an interrupted swap is recovered or removed on the next run. A prior package is overwritten only when it contains exactly the generated files and their recorded checksums still match.

## Owner handoff

Eric must export the real Main and Rukia CSVs, compare them with this verifier's rules, resolve missing cost rows and conflicting duplicate rows, confirm late-reversal and late-settlement carry-forward treatment, and manually sign the owner artifact. This harness does not perform those live steps.
