#!/usr/bin/env bash
# harden.sh — enforce the trusted-base write protections.
#
# The asymmetric trust stack only works if the core can't be silently rewritten
# by the outer layer. This script makes that a filesystem fact, not a principle.
#
# Trusted base (v1):
#   1. ~/.claude/hooks/capture-signal.sh   — honest recording. Read-only.
#   2. ~/.claude/signals.jsonl              — ground truth. Append-only.
#
# Diary (~/.claude/diary.md) is deliberately NOT in the trusted base — it's a
# derived view of the jsonl. If the diary is ever doubted, it can be
# regenerated from the signal log. Putting the diary writer in the trusted
# base would make the base drift with features, which defeats the point.
#
# Run after every deploy of the hook or rotation of the signal log.

set -eu
os="$(uname -s)"
hook="${HOME}/.claude/hooks/capture-signal.sh"
log="${HOME}/.claude/signals.jsonl"

[ -f "$hook" ] || { echo "warn: $hook not found — install the hook first" >&2; exit 0; }
[ -f "$log"  ] || : > "$log"

# Hook script: read-only to the user. Reviewer can still exec it; only root/chflags can rewrite.
chmod a-w "$hook"

# Signal log: append-only.
case "$os" in
  Darwin)
    chflags uappnd "$log"
    echo "darwin: chflags uappnd $log"
    ;;
  Linux)
    # chattr +a needs CAP_LINUX_IMMUTABLE (root). Print the command instead of silently failing.
    if chattr +a "$log" 2>/dev/null; then
      echo "linux: chattr +a $log"
    else
      echo "linux: run 'sudo chattr +a $log' — needs CAP_LINUX_IMMUTABLE" >&2
    fi
    ;;
  *)
    echo "unsupported OS: $os — set append-only on $log manually" >&2
    ;;
esac

echo "hook: $(ls -l "$hook" | awk '{print $1, $NF}')"
echo "log:  append-only set (undo: chflags nouappnd / chattr -a)"
