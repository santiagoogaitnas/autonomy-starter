# autonomy-starter

The reason you keep tuning your AI system by hand is that the system has no way to tell you (or itself) where it's failing. Autonomy is not a model property. It's a **loop**: capture signal → review → propose change → apply → repeat.

Every advanced harness exposes the same five surfaces. You're not "unlocking" them — you're just writing the files.

## requirements

- [Claude Code](https://docs.claude.com/en/docs/claude-code/overview) (works with a Claude subscription — no API key required).
- Python 3.9+ for the MCP server and tests.
- `jq` for the capture hook (optional — falls back to raw concat if missing).

## the five surfaces

| Surface       | What it is                                              | File / process                                 |
|---------------|---------------------------------------------------------|------------------------------------------------|
| Hooks         | Shell commands fired on agent events                    | `~/.claude/settings.json` → `hooks` block      |
| Settings      | Permissions, env, model, layered user→project→local     | `~/.claude/settings.json`, `.claude/settings.json` |
| Skills        | Loadable prompt+tools bundles (user-invokable)          | `~/.claude/skills/<name>/SKILL.md`             |
| Subagents     | Role-scoped agents with own system prompt & tool set    | `~/.claude/agents/<name>.md`                   |
| MCP servers   | Long-lived processes exposing tools/resources over stdio| `~/.claude/mcp.json` + a server binary         |
| Schedulers    | Cron triggers and dynamic wake-ups                      | cron (external) or harness scheduler           |

## the loop

```
   ┌──────────────┐
   │  agent runs  │
   └──────┬───────┘
          │ hooks fire on every tool call + stop
          ▼
   ┌──────────────────────┐
   │ signals.jsonl        │   ← capture-signal.sh appends one row per event
   └──────┬───────────────┘
          │ nightly cron
          ▼
   ┌────────────────────────────┐
   │ self-review skill          │   ← reads last N rows, clusters failures
   │  → emits proposals.json    │
   └──────┬─────────────────────┘
          │ user or MCP tool applies
          ▼
   ┌────────────────────────────┐
   │ settings.json / skills/... │   ← agent behavior changes for next run
   └────────────────────────────┘
```

That's it. Every "autonomous" system you admire is a variant of this loop with more surfaces plugged in.

## how to start (in order)

### Step 0 — read your own signals for a week. Don't skip this.

Most of what feels like a config-tuning problem is actually a prompting problem. No amount of automated `settings.json` editing will fix a prompt that was wrong to begin with. A reviewer that clusters your failures before *you* have read them will just launder prompting mistakes into config complexity.

So before you install any skill, any scheduler, any MCP tool:

1. Copy `settings.json` into `~/.claude/settings.json` (or merge the `hooks` block if you already have one).
2. `chmod +x hooks/capture-signal.sh` and drop it at `~/.claude/hooks/capture-signal.sh`.
3. Run agents normally for a week.
4. Every few days, `tail -n 200 ~/.claude/signals.jsonl | jq` and actually read it.

You will notice patterns a reviewer could never tell you: prompts you keep rewriting the same way, tools you keep approving, contexts you keep forgetting to load. Half your "need more automation" problems disappear once you see them. The other half become concrete candidates for steps 1–3 below.

### Step 1 — install the review skill.

Copy `skills/self-review/` into `~/.claude/skills/self-review/`. Invoke it manually (`/self-review`) once. Read `~/.claude/proposals.json`. Apply the ones you trust by hand first — don't wire the applier yet.

### Step 2 — schedule it.

Add the cron entry from `cron.md`. Now the system reviews itself while you sleep. You still read proposals in the morning before applying.

### Step 3 — add MCP for apply.

Wire `mcp/proposal_server.py` via `~/.claude/mcp.json`. The applier ships with a three-tier risk model (`auto` / `confirm` / `never`) and a `rollback` tool. Allow-list additions auto-apply; `learned_append` inside the fence (see below) auto-applies above an evidence threshold; everything else requires confirm; edits to the reviewer, the signal hook, and `mcp.json` are refused outright (critic-capture guard). Every change is logged to `~/.claude/diary.md` with the backup filename, so `rollback <id>` is always available.

### Step 4 — install the CLAUDE.md fence.

Learned lessons never touch your human prose. Paste this block once, into each `CLAUDE.md` you want the reviewer to teach:

```
<!-- autonomy-learned:start -->
<!-- autonomy-learned:end -->
```

The applier only writes between the two markers; prose above and below is untouchable. After each apply it re-reads the file and confirms both markers survived exactly once — any corruption triggers auto-revert.

**Scope is per-cluster, not global.** The reviewer buckets each `user_corrections` cluster by `autonomy_cwd`. A correction dominated by one project → `<project>/CLAUDE.md`. A correction repeated across many projects → `~/.claude/CLAUDE.md`. Install the fence in whichever `CLAUDE.md` you want to be teachable; an un-fenced file returns a paste block instead of silently contaminating the other scope.

## why this is the on-ramp you couldn't find

The advanced setups people show off on social media look magical because the artifacts live in `~/.claude/`, `~/.cursor/`, `~/.config/...` — directories you don't `cd` into during normal work. Nobody commits them. The trick isn't secret, it's just **invisible by default**.

Open those directories. Everything below is editable text.

## what this captures

The capture hook writes one JSON line per agent event to `~/.claude/signals.jsonl`. Each line includes the event type, the working directory, and the raw hook payload (which can include user prompts and tool arguments). **This file stays local.** Nothing is transmitted anywhere. You own it; delete it whenever.

If you'd rather scope what lands in the log, edit `hooks/capture-signal.sh` before installing — the merge step runs once per event and is the right place to redact.

## tests

```
python3 tests/test_tiers.py
```

26 behavioral pins for the applier: tier classification, fence invariants, rollback roundtrip, regime boundary, auto-revert on broken JSON.

## license

MIT. See [LICENSE](LICENSE).
