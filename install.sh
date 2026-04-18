#!/usr/bin/env bash
# install.sh — idempotent installer for capture-signal.sh.
# Dry-run by default. Pass --apply to write.
set -euo pipefail

APPLY=0
[ "${1:-}" = "--apply" ] && APPLY=1

SRC="$(cd "$(dirname "$0")" && pwd)"
DEST="$HOME/.claude"
SETTINGS="$DEST/settings.json"
SIGNALS="$DEST/signals.jsonl"

echo "source: $SRC"
echo "target: $DEST (apply=$APPLY)"

if [ "$APPLY" = 0 ]; then
  echo "would: install hooks/capture-signal.sh -> $DEST/hooks/ (0755)"
  echo "would: backup + merge PostToolUse/UserPromptSubmit/Stop hooks into $SETTINGS (idempotent)"
  echo "would: ensure $SIGNALS exists with a schema=1 init line"
  echo "rerun with --apply to install."
  exit 0
fi

mkdir -p "$DEST/hooks"
install -m 0755 "$SRC/hooks/capture-signal.sh" "$DEST/hooks/capture-signal.sh"
[ -f "$SETTINGS" ] && cp "$SETTINGS" "$SETTINGS.bak.$(date +%s)"

SETTINGS="$SETTINGS" python3 - <<'PY'
import json, os, pathlib
p = pathlib.Path(os.environ["SETTINGS"])
cur = json.loads(p.read_text()) if p.exists() else {}
cur.setdefault("env", {})["AUTONOMY_SIGNAL_LOG"] = "${HOME}/.claude/signals.jsonl"
hooks = cur.setdefault("hooks", {})
entries = {
  "PostToolUse":     {"matcher": ".*", "hooks":[{"type":"command","command":"${HOME}/.claude/hooks/capture-signal.sh post_tool"}]},
  "UserPromptSubmit":{"hooks":[{"type":"command","command":"${HOME}/.claude/hooks/capture-signal.sh user_prompt"}]},
  "Stop":            {"hooks":[{"type":"command","command":"${HOME}/.claude/hooks/capture-signal.sh stop"}]},
}
for ev, entry in entries.items():
    arr = hooks.setdefault(ev, [])
    if not any("capture-signal.sh" in h.get("command","") for a in arr for h in a.get("hooks",[])):
        arr.append(entry)
p.write_text(json.dumps(cur, indent=2) + "\n")
PY

if [ ! -f "$SIGNALS" ]; then
  printf '{"autonomy_schema":1,"autonomy_event":"init","autonomy_ts":"%s"}\n' \
    "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$SIGNALS"
fi

echo "done. restart Claude Code; watch $SIGNALS."
