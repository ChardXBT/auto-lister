# Offline expected-row evidence for issue 70

The verifier reads a separate fixture manifest for October 2026. It contains eight Main identities and three Rukia identities. Each identity has three fields in order — account, transaction ID and asset ID. The expected set covers the complete export, including events after the month cutoff. No prices appear in the manifest.

The test for a complete export uses exactly one copy of each identity. Reordering rows and repeating an identical row preserve totals. The original fixture adds one identical duplicate and one conflicting version. The verifier reports the conflict and keeps sign-off blocked. It also checks the account and asset of each late reversal against the original sale.

Removing one or three identities, adding an identity or replacing one with another fails before publication. The same applies to a missing manifest or a duplicate manifest identity. Each invalid case runs twice against an existing report. Both attempts return exit code 2 and preserve all previous file hashes.

## Checks

Windows, Python 3.14.0. The isolated plaintext suite combined the synthetic files from drafts 39, 49, 58, 67, 68 and 69 with the existing synthetic export tool and fixtures. Run from the fixture checkout root.

```text
py -B -X utf8 -m unittest discover -s tests
```

| Stage | Discovered | Passed | Failed | Skipped |
| --- | ---: | ---: | ---: | ---: |
| Before changes | 59 | 58 | 0 | 1 |
| After changes | 66 | 65 | 0 | 1 |

The existing directory symlink test skipped because Windows denied symlink creation. Counts include the queue and rounding fixes in the same offline review.

## Limits

A missing row is detectable only when the independent manifest contains its identity. A coordinated omission from both inputs remains undetectable. The manifest does not authenticate amounts or prove that an export source is complete. Changes to a single payload may escape identity comparison. The tests used generated data only. They did not inspect encrypted files, production queues, real accounts or live exports.
