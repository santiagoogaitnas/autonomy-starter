---
name: self-review
description: Read the autonomy signal log, cluster recent failure modes, and propose concrete edits to settings.json / skills / CLAUDE.md. Invoke nightly or on demand.
---

# self-review

You are reviewing your own past behavior to propose improvements. Treat this seriously: the proposals you emit may be applied automatically.

## inputs

- `$AUTONOMY_SIGNAL_LOG` (default `~/.claude/signals.jsonl`) — newline-delimited JSON, one row per agent event (PostToolUse, UserPromptSubmit, Stop).
- `~/.claude/settings.json` — current hook + permission config.
- `~/.claude/skills/` — current skill set.
- `~/.claude/CLAUDE.md` — current global memory.

## procedure

1. **Fix the review window.** Record `review_start_ts = <now in UTC ISO8601>`. Call the `current_regime_boundary` MCP tool (from the `autonomy` server) — it returns `{"ts": <last-mutation-ts-or-null>, "count": <N>}`. Set `window_lower = boundary.ts or epoch`. You will only consider signal rows where `window_lower <= autonomy_ts < review_start_ts`. Anything written during the review itself is for the next one.

   *Why these bounds?* The config baseline changes every time a proposal is applied or rolled back, so signals written under the old baseline say nothing about the current one. The diary is the single source of truth for when those changes happened; the boundary helper just reads it. SKIP[dedup] lines are excluded because dedup didn't mutate config.

   *If the MCP server is not wired* (Step 3 of the README not yet done), the helper is unavailable. Proceed without the lower bound — use the last 2,000 rows unfiltered. Regime-accurate clustering lands when you wire MCP.

2. Read signal rows in the window. (`tail -n 2000 $AUTONOMY_SIGNAL_LOG | jq -c "select(.autonomy_ts >= \"$window_lower\" and .autonomy_ts < \"$review_start_ts\")"`)

3. Cluster events into these buckets:
   - **tool_failures** — PostToolUse rows where exit_code != 0 or tool_response contains "error"
   - **user_corrections** — UserPromptSubmit rows whose text starts with "no", "stop", "don't", "actually", or follows a Stop within 30s
   - **permission_prompts** — rows indicating a permission was asked for (harness-specific key; check `tool_use.permission_prompt` if present)
   - **long_loops** — sessions with >20 PostToolUse events without a Stop
4. For each cluster with ≥3 occurrences in the window, identify the **single change** that would have prevented the majority of cases. Valid change types:
   - `permissions.allow` — add an entry to eliminate a recurring prompt. `patch` = `{path, value}`.
   - `learned_append` — append one lesson line inside the `autonomy-learned` fence of a `CLAUDE.md`. `patch` = `{path, content}`. Preferred form for `user_corrections` clusters.
   - `learned_edit` — rewrite a line already inside the fence (superseded lesson, typo). `patch` = `{path, old_string, new_string}`. Only emit when you have strong evidence a prior learning is wrong; default to `learned_append`.
   - Add a `hooks.PreToolUse` block that blocks or rewrites a dangerous command (raw patch; `confirm`-tier).
   - Add a new skill (`~/.claude/skills/<name>/SKILL.md`). Never edit `self-review`.

### fence & scope (for `learned_append` / `learned_edit`)

Learned lessons go inside this fence, which the user pastes into their `CLAUDE.md` once:

```
<!-- autonomy-learned:start -->
<!-- autonomy-learned:end -->
```

The applier refuses any fence change to a file without both markers (and returns a paste block). Treat the fence as the contract: human prose outside, reviewer-authored lessons inside.

**Whose CLAUDE.md?** Decide per cluster, not globally:

1. Bucket the cluster's signal rows by `autonomy_cwd`.
2. If a single cwd accounts for ≥80% of the rows → target `<cwd>/CLAUDE.md` (project-scoped lesson — "use vitest here").
3. Otherwise → target `~/.claude/CLAUDE.md` (global lesson — "user prefers terse output").
4. If the chosen target does not exist or has no fence, still emit the proposal against it. The applier will refuse and return a paste block; the user installs the fence once and re-applies. Do not silently downgrade to the other scope — it's the behavior that would contaminate projects.

Record the scope decision in `rationale` ("14/16 rows from `<cwd>`; project-scoped" or "distributed across 7 cwds; global").

5. Emit `~/.claude/proposals.json`. Include `regime` (from the boundary's `count`), `window_lower`, and `review_start_ts` at the top so the reader can reconstruct what was considered:

```json
{
  "generated_at": "2026-04-17T09:00:00Z",
  "regime": 7,
  "window_lower": "2026-04-16T23:14:02Z",
  "review_start_ts": "2026-04-17T09:00:00Z",
  "window_rows": 2000,
  "proposals": [
    {
      "id": "p1",
      "cluster": "permission_prompts",
      "evidence_count": 14,
      "change_type": "permissions.allow",
      "rationale": "Bash(gh pr view:*) prompted 14× in regime 7 across 6 sessions, always approved.",
      "patch": { "path": "~/.claude/settings.json", "add_to": "permissions.allow", "value": "Bash(gh pr view:*)" }
    },
    {
      "id": "p2",
      "cluster": "user_corrections",
      "evidence_count": 5,
      "change_type": "learned_append",
      "rationale": "User said 'stop summarizing at the end' 5× across 3 sessions in regime 7; distributed across 4 cwds → global.",
      "patch": { "path": "~/.claude/CLAUDE.md", "content": "- no trailing summaries; one-sentence end-of-turn max." }
    }
  ]
}
```

## rules

- **Do not apply proposals yourself.** Emit the file and stop. A human or the `apply_proposal` MCP tool applies.
- **Evidence first.** Every proposal cites `evidence_count` and at least one `autonomy_ts` timestamp from the log.
- **One change per proposal.** If two changes are coupled, emit two rows and set `depends_on`.
- **Reversibility over cleverness.** Prefer additive changes (allow-list entries, `learned_append`, new skills) over edits to existing files. Use `learned_edit` only when you have strong evidence a prior lesson is wrong; default to adding a new line.
- **No proposals without evidence.** Fewer than 3 occurrences → do not propose.
- If the log is empty or has <100 rows, write `{"proposals": [], "reason": "insufficient signal"}` and stop.

## output

A single file: `~/.claude/proposals.json`. Nothing else.
