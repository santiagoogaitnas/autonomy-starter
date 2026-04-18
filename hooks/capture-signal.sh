#!/usr/bin/env bash
# capture-signal.sh — append one JSON line per agent event to $AUTONOMY_SIGNAL_LOG.
#
# Invoked by Claude Code hooks. Hook payloads arrive on stdin as JSON.
# We enrich with event_type (arg 1) + timestamp and append. Do not block
# the agent: any failure here silently exits 0.

set -u
event_type="${1:-unknown}"
log="${AUTONOMY_SIGNAL_LOG:-$HOME/.claude/signals.jsonl}"
mkdir -p "$(dirname "$log")" 2>/dev/null || exit 0

payload="$(cat 2>/dev/null || echo '{}')"
[ -z "$payload" ] && payload='{}'

ts="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
cwd="$(pwd)"

# Merge with jq if available, fall back to raw concat.
if command -v jq >/dev/null 2>&1; then
  echo "$payload" | jq -c \
    --arg ts "$ts" --arg ev "$event_type" --arg cwd "$cwd" \
    '. + {autonomy_ts: $ts, autonomy_event: $ev, autonomy_cwd: $cwd}' \
    >> "$log" 2>/dev/null || true
else
  printf '{"autonomy_ts":"%s","autonomy_event":"%s","autonomy_cwd":"%s","raw":%s}\n' \
    "$ts" "$event_type" "$cwd" "$payload" >> "$log" 2>/dev/null || true
fi

exit 0
