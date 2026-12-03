#!/usr/bin/env bash
# Repository integrity guard. Runs before git-crypt unlock, so this file must
# stay plaintext (see .gitattributes). It needs only git, no key.
#
# Why it exists: on 2026-12-03 a merge made from a checkout without the
# git-crypt key joined an orphan snapshot commit to main. The merge rolled the
# bot state under data/ back by ~8 hours, committed seven files that should be
# encrypted as plaintext, and dropped the exec bit on the vendored git-crypt.
# Three Auto Lister runs failed. Full record:
# docs/incidents/2026-12-03-unrelated-history-merge.md
#
# Checks:
#   1. history   No root commit other than the known ones. A new root means
#                an unrelated history (a snapshot import) was merged in.
#   2. state     data/ at HEAD is not older than the newest bot state commit.
#                A file whose HEAD blob is an earlier version of that file, or
#                a file that the bot wrote and HEAD lost, is rolled back.
#                STATE_ROLLBACK_MIN_FILES (default 3) or more block; fewer
#                only warn, because a reset queue file repeats an old value.
#   3. crypt     Every path with filter=git-crypt holds an encrypted blob.
#   4. modes     Files that must be executable are committed as 100755.
#
# Exit codes: 0 = pass (warnings possible), 1 = a blocking check failed.
# INTEGRITY_STRICT=1 makes checks 3 and 4 blocking too (push guard).
# Checks 1 and 2 always block: running the bot on rolled-back state can
# relist or reprice items from stale data.
# ALLOW_STATE_ROLLBACK=1 skips check 2 for a deliberate, reviewed rollback.
set -uo pipefail

strict="${INTEGRITY_STRICT:-0}"
state_dir="data"
bot_message="auto: update lister state"
# 5a92f98: the repository's real first commit.
# e54395d: orphan snapshot import merged by mistake in ce6385c (2026-12-03).
#          It is in main's history for good (no force-push on a live bot
#          repository), so it is known and allowed. Never add another root.
known_roots="5a92f9807c5012a4014649e8dd45fe5cc2b25389 e54395dee6bba131be94280bfcb248aefe0d5ac6"
must_be_executable=(.github/vendor/git-crypt run.sh)

errors=0
warnings=0
fail() { echo "::error title=Repo integrity: $1::$2"; errors=$((errors + 1)); }
warn() { echo "::warning title=Repo integrity: $1::$2"; warnings=$((warnings + 1)); }
soft() { if [[ "$strict" == "1" ]]; then fail "$@"; else warn "$@"; fi; }

head_sha="$(git rev-parse HEAD)"
echo "Checking integrity of ${head_sha}"

# 1. history -------------------------------------------------------------
while read -r root; do
  [[ -z "$root" ]] && continue
  if [[ " $known_roots " != *" $root "* ]]; then
    fail "unrelated history" "Root commit ${root} is not a known root of this repository. An unrelated history (for example a snapshot import) was merged into ${head_sha}. Do not run the bot on it; see docs/incidents/2026-12-03-unrelated-history-merge.md."
  fi
done < <(git rev-list --max-parents=0 HEAD)

# 2. state ---------------------------------------------------------------
if [[ "${ALLOW_STATE_ROLLBACK:-0}" == "1" ]]; then
  warn "state check skipped" "ALLOW_STATE_ROLLBACK=1 is set."
else
  bot_commit="$(git log -1 --format=%H --author='github-actions[bot]' --fixed-strings --grep="$bot_message" HEAD)"
  if [[ -z "$bot_commit" ]]; then
    warn "no bot state commit" "No '${bot_message}' commit is reachable from HEAD; state check skipped."
  else
    rolled_back=()
    while IFS=$'\t' read -r meta path; do
      [[ -z "$path" ]] && continue
      # ls-tree reads only the tree, so it works in a blob:none clone.
      head_blob="$(git ls-tree HEAD -- "$path" | awk '{print $3}')"
      if [[ -z "$head_blob" ]]; then
        rolled_back+=("${path} (written by the bot in ${bot_commit:0:10}, missing at HEAD)")
        continue
      fi
      # Is HEAD's version of this file one that the bot commit had already
      # replaced? Then HEAD went back in time for this file.
      if git log -n 400 --format= --raw --no-abbrev "${bot_commit}^" -- "$path" 2>/dev/null \
        | awk '{print $3; print $4}' | grep -qx "$head_blob"; then
        rolled_back+=("${path} (HEAD has an older version than ${bot_commit:0:10})")
      fi
    done < <(git diff --raw --no-abbrev --no-renames "$bot_commit" HEAD -- "$state_dir" | grep -E '^:[0-9]+ [0-9]+ [0-9a-f]+ [0-9a-f]+ [MD]')
    # Small state files legitimately return to an earlier value (an emptied
    # queue is "[]" again), so one or two matches are only a warning. A
    # wholesale revert, like the 47 files of 2026-12-03, blocks.
    min_files="${STATE_ROLLBACK_MIN_FILES:-3}"
    if ((${#rolled_back[@]} > 0)); then
      printf 'Rolled-back state files:\n'; printf '  %s\n' "${rolled_back[@]}"
    fi
    if ((${#rolled_back[@]} > 0 && ${#rolled_back[@]} < min_files)); then
      warn "state file reverted" "${#rolled_back[@]} file(s) under ${state_dir}/ went back to a value they had before the newest bot state commit ${bot_commit:0:10}. Normal for a reset queue; check it if nobody reset one."
    elif ((${#rolled_back[@]} >= min_files)); then
      fail "state rollback" "${#rolled_back[@]} file(s) under ${state_dir}/ at HEAD are older than the newest bot state commit ${bot_commit:0:10}. Restore them from that commit (or from the newest rescue/run-* branch) before the next run; see docs/incidents/2026-12-03-unrelated-history-merge.md."
    fi
  fi
fi

# 3. crypt ---------------------------------------------------------------
plaintext=()
while IFS= read -r -d '' path && IFS= read -r -d '' attr && IFS= read -r -d '' value; do
  [[ "$value" == "git-crypt" ]] || continue
  magic="$(git cat-file blob "HEAD:${path}" 2>/dev/null | head -c 10 | od -An -c | tr -d ' \n')"
  [[ "$magic" == '\0GITCRYPT\0' ]] || plaintext+=("$path")
done < <(git ls-files -z | git check-attr --stdin -z filter)
if ((${#plaintext[@]} > 0)); then
  printf 'Plaintext blobs that .gitattributes marks for encryption:\n'; printf '  %s\n' "${plaintext[@]}"
  soft "plaintext committed" "${#plaintext[@]} file(s) that must be encrypted are committed as plaintext. In an unlocked checkout run 'git-crypt status -f' and commit."
fi

# 4. modes ---------------------------------------------------------------
for path in "${must_be_executable[@]}"; do
  mode="$(git ls-files -s -- "$path" | awk '{print $1}')"
  if [[ -n "$mode" && "$mode" != "100755" ]]; then
    soft "exec bit lost" "${path} is committed as ${mode}, expected 100755. Run 'git update-index --chmod=+x ${path}' and commit (a Windows checkout drops this bit unless core.filemode is respected)."
  fi
done

echo "Integrity check: ${errors} error(s), ${warnings} warning(s)."
((errors == 0))
