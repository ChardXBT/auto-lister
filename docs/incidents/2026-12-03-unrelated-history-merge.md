# Incident 2026-12-03: unrelated-history merge broke Auto Lister runs

Status: resolved. All times are UTC.

This file is plaintext on purpose (see `.gitattributes`) so it is readable on
GitHub. It holds no account, inventory, price or credential data.

## Summary

A merge commit pushed to `main` at 13:36 was made in a local checkout that did
not have the git-crypt key. Its first parent was an orphan "snapshot" commit,
not the real `main`. The merge:

1. Rolled back all bot state under `data/` (47 files) to a snapshot from about
   03:59, about 8 hours older than the newest bot state commit.
2. Changed `.github/vendor/git-crypt` and `run.sh` from mode `100755` to
   `100644`.
3. Committed 7 new files (source, tests, docs) as plaintext, although
   `.gitattributes` marks them for git-crypt encryption.
4. Deleted the tracked file `.claude/settings.local.json`.

Three Auto Lister runs failed in a row. The bot did no marketplace work in two
of them. The state of the third run was saved on a rescue branch and has now
been restored to `main`.

## Impact

| Run | Created | Result | Effect |
|---|---|---|---|
| [47112549465](https://github.com/ChardXBT/auto-lister/actions/runs/47112549465) | 13:08 | failed at "Commit and push updated state" | The bot ran fully. Its state commit could not be replayed onto the new `main` and was pushed to `rescue/run-47112549465-1`. |
| [47134862790](https://github.com/ChardXBT/auto-lister/actions/runs/47134862790) | 15:08 | failed at "Unlock encrypted files" | No bot work. |
| [47158852165](https://github.com/ChardXBT/auto-lister/actions/runs/47158852165) | 17:08 | failed at "Unlock encrypted files" | No bot work. |

No state was lost. If a run had started on the rolled-back `data/`, the bot
would have acted on 8-hour-old listing, ledger and cost data. The run failures
prevented that by accident, not by design.

## Timeline

- 2026-12-02 22:59 (-05:00): in a local agent work folder, a new repository is
  made with `git init` plus a copy of the locked (still encrypted) work tree:
  commit `e54395d` "chore: import upstream repository snapshot". It is a root
  commit with no link to the real history. The copy is made on Windows with
  `core.filemode=false`, so the exec bits are lost.
- 2026-12-03 12:14: bot state commit `3906e1b` lands on `main` (last good tip).
- 12:33-12:44: commits `f7aed35`..`adba695` are made on a branch from
  `3906e1b`. That folder has no git-crypt filter configured, so the 7 new files
  are committed as plaintext.
- 13:08: run 47112549465 starts on `3906e1b` and runs the bot normally.
- 13:36: `ce6385c` "Merge safe listing contracts" merges the branch into the
  orphan local `main`, keeping the snapshot side for every conflicting path.
  It is pushed to `origin/main`. GitHub accepts it as a fast-forward, because
  the merge contains `3906e1b` through its second parent.
- 14:16: run 47112549465 commits its state, then rebases it onto the new tip.
  The rebase checks out `.github/vendor/git-crypt` with mode `100644`. The
  git-crypt smudge filter fails with `git-crypt: Permission denied`, the replay
  fails, and the state goes to `rescue/run-47112549465-1`.
- 15:08 and 17:08: the next two runs check out `ce6385c`.
  `prepare_git_crypt.sh` runs `chmod +x` on the tracked binary. That changes
  the work tree, and `git-crypt unlock` stops with
  `Error: Working directory not clean.`
- 18:03: `c9c79e2` "chore: refresh external marketplace cost feed" lands on
  top of `ce6385c`. It changes only `data/external_costs.json`.
- 18:3x: fix merge pushed: state restored, protections added (see below).

## Root cause

The direct cause was the merge `ce6385c`. Four separate weaknesses let it
reach `main` and break the runs:

1. **Work in a locked checkout.** The agent folder could not decrypt, so it
   could not see that `data/` was state, could not encrypt new files, and could
   not resolve the conflicts on encrypted files. git-crypt does not stop a
   commit in a folder where its filter is not configured.
2. **Unrelated histories were merged.** The orphan root made every encrypted
   file a conflict, and the "ours" side (the old snapshot) won.
3. **The prepare script changed a tracked file.** `chmod +x` on
   `.github/vendor/git-crypt` was a no-op only while the committed mode was
   `100755`. With `100644` it dirtied the tree before `git-crypt unlock`.
4. **No check between push and run.** Nothing compared the pushed `main` with
   the bot's own last state before the bot used it.

## Fix

Restore (one commit on `main`):

- The fix commit merges `rescue/run-47112549465-1` (`e74e158`), and its
  `data/` is byte-for-byte that commit's tree. That is the state the 13:08 run
  wrote, on top of `3906e1b`. No run has written state since, so this is the
  newest real state. Merging (not copying) keeps the bot commit in `main`'s
  history, which the state check needs. One exception: `data/external_costs.json`
  is taken from `c9c79e2` (a full feed refresh pushed at 18:03), because it is
  newer than the rescue copy and the bot does not write it.
- `.claude/settings.local.json` is restored from the same tree.
- `.github/vendor/git-crypt` and `run.sh` are `100755` again.
- The 7 plaintext files are re-committed encrypted (`git-crypt status -f`).
  Their plaintext versions stay in history (`f7aed35`..`ce6385c`). They are
  source, tests and design docs, with no keys or account data, and the
  repository is private. Rewriting `main` on a live bot repository is a larger
  risk than this exposure.

Protection:

- `.github/scripts/prepare_git_crypt.sh` copies the vendored binary to
  `$RUNNER_TEMP/git-crypt-bin`, checks its SHA-256 again, and runs it from
  there. It never changes the tracked file. The committed mode no longer
  matters for a run.
- `.github/scripts/check_repo_integrity.sh` (plaintext, runs without the key):
  - **history:** fails if `HEAD` has a root commit other than the two known
    ones (`5a92f98`, the real first commit, and `e54395d`, the orphan that is
    now in history for good). Any new unrelated history fails.
  - **state:** finds the newest `auto: update lister state` commit by
    `github-actions[bot]`. Counts the files under `data/` at `HEAD` that
    are an older version of themselves, or that the bot wrote and `HEAD`
    lost. 3 or more (`STATE_ROLLBACK_MIN_FILES`) fail; 1 or 2 only warn,
    because a small file such as an emptied queue can repeat an old value.
    Normal human edits to `data/config.json` (new content) pass.
    `ALLOW_STATE_ROLLBACK=1` skips this check for a reviewed, deliberate
    rollback.
  - **crypt:** every path with `filter=git-crypt` must hold a blob that
    starts with the git-crypt header.
  - **modes:** `.github/vendor/git-crypt` and `run.sh` must be `100755`.
- The Auto Lister workflow runs the guard right after "Sync latest main",
  before any key or marketplace call. History and state problems stop the
  run. Crypt and mode problems are warnings there.
- The new **Repo Integrity** workflow runs the guard in strict mode on every
  push and pull request to `main`. All four checks fail the workflow.
- "Unlock encrypted files" now prints the dirty files and `git diff
  --summary` when the tree is not clean, and writes the key to
  `$RUNNER_TEMP` instead of the work tree.

The guard was tested against `ce6385c` (fails: 47-file state rollback,
plaintext, both modes), `3906e1b` and the rescue commit (pass), a new human edit to
`data/config.json` (passes), a single reverted state file (warns) and the
fix commit itself (passes strict).

## Rules for people and agents

- Commit to this repository only from a checkout where `git-crypt status`
  works and shows no `NOT ENCRYPTED` warnings. A checkout without the key is
  read-only.
- Never `git init` a copy of this repository, and never merge with
  `--allow-unrelated-histories`. Clone it.
- Never resolve a conflict under `data/` by hand or with `-s ours` /
  `-X ours`. Bot state is always newer on `main`.
- On Windows, git cannot see exec bits (`core.filemode=false`). Before a
  push, run `git diff --summary origin/main` and look for `mode change` lines.
  Restore a lost bit with `git update-index --chmod=+x <path>`.
- Before a push, follow the live-actions rule: wait until no Auto Lister run
  is queued or running, fetch, rebase, push.
- A red Repo Integrity run on `main` needs a fix before the next bot run (the
  external dispatcher starts one every 2 hours).

## How to recover if it happens again

1. Find the newest good state: the newest `auto: update lister state` commit
   on `main`, or the newest `rescue/run-*` branch if it is newer.
2. In an unlocked clone on the current `main`, start a merge of the good
   commit and take its `data/` whole:
   `git merge --no-commit -s ours <good>`, then
   `git rm -r -q --cached data && rm -rf data && git checkout <good> -- data`.
   Merge, do not only copy: the good bot commit must be in `main`'s history.
3. Fix modes with `git update-index --chmod=+x <path>` and plaintext with
   `git-crypt status -f`.
4. Run `bash .github/scripts/check_repo_integrity.sh` with
   `INTEGRITY_STRICT=1`. It must pass.
5. Commit and push when no run is active, then dispatch Auto Lister and watch
   it finish green.
