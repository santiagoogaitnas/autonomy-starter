# Harness surfaces for autonomous AI systems

A map of the "behind the scenes" configuration most advanced Claude Code
/ agent harnesses use. If you are comfortable with orchestration but
keep getting blocked on "how do I make this improve itself", you are
usually missing one of these surfaces, not a clever prompt.

There are **six surfaces**. Each one is an editable file or directory.
You compose them into a self-improvement loop (§7).

A through-line runs across all six: **capability gates over instruction
gates.** Put the guard in the toolset, the file boundary, the tier
table — the model cannot talk past a tool it does not have. The
honest corollary: capability gates are lists, and lists have gaps.
Half the work is enforcing the gates; the other half is curating the
lists that define them. §4 is where you meet the gates; §8 is where
you meet the curation.

**What ships, what specs.** The tier classifier, apply/rollback
logic, diary, and auto-revert in `proposal_server.py` (§4) ship as
running code, along with the signal hook (§1) and settings layering
(§2). The applier skill `/apply-overnight`, the queue file
`pending-review.md` and its writer, the `allowed-tools` restriction
on the reviewer skill, and the MCP `FastMCP` registration are
**specification, not yet implementation** — the scaffold points
toward them but does not ship them. §7 Path A, §8 T4 / T4-bis /
T4-tris, and the §3 reviewer example describe behavior that will
hold once those pieces are written. Read those sections as spec,
not walkthrough.

```
┌─────────────────────────────────────────────────────────────┐
│                      the agent session                      │
│  ┌────────┐    ┌─────────┐    ┌──────┐    ┌─────────────┐   │
│  │ prompt │ →  │  tools  │ →  │ model│ →  │ tool output │   │
│  └────────┘    └─────────┘    └──────┘    └─────────────┘   │
│        ▲           ▲               │              │         │
│        │           │               ▼              ▼         │
│   (5) schedules (4) MCP       (1) hooks       (1) hooks     │
│                    servers    PreToolUse      PostToolUse   │
│                                                   │         │
│                                                   ▼         │
│                                        signals.jsonl ──┐    │
│                                                        │    │
│  (2) settings.json ← (3) skills/subagents              │    │
│         ▲                     ▲                        │    │
│         └────── proposer/reviewer reads ───────────────┘    │
│         │                                                   │
│  (6) memory/  ← survives context resets                     │
└─────────────────────────────────────────────────────────────┘
```

---

## 1. Hooks — the event bus

**File:** `~/.claude/settings.json` → `hooks` key.
**What it is:** shell commands the harness runs at fixed lifecycle
events (`PreToolUse`, `PostToolUse`, `UserPromptSubmit`, `Stop`,
`SubagentStop`, `Notification`, `PreCompact`, `SessionStart`).
**Why it matters for autonomy:** hooks are the only place where code
you control runs *without the model in the loop*. That's how you
observe the agent objectively — and how you enforce policy the
model cannot talk its way around.

**Minimum viable example — observer hook:**

```json
{
  "hooks": {
    "PostToolUse": [
      { "matcher": ".*",
        "hooks": [
          { "type": "command",
            "command": "${HOME}/.claude/hooks/capture-signal.sh post_tool" }
        ]
      }
    ],
    "Stop": [
      { "hooks": [
          { "type": "command",
            "command": "${HOME}/.claude/hooks/capture-signal.sh stop" }
        ]
      }
    ]
  }
}
```

`capture-signal.sh` (trivial — reads JSON from stdin, appends a line to
`~/.claude/signals.jsonl`). That log becomes the training data for
every downstream autonomy decision.

**Enforcement variant — PreToolUse exit code 2 denies the call:**

```bash
#!/usr/bin/env bash
# guard-destructive.sh — runs on PreToolUse
payload=$(cat)
if echo "$payload" | jq -e '.tool_input.command | test("rm -rf|git push --force")' >/dev/null; then
  echo "blocked by harden.sh: destructive pattern" >&2
  exit 2   # non-zero + stderr = hard deny, model sees the reason
fi
exit 0
```

This is the primitive the peer chain's `harden.sh` uses.

---

## 2. Layered settings — the policy surface

**Files (merge order, later overrides earlier):**
1. `~/.claude/settings.json` — user
2. `<project>/.claude/settings.json` — project (committed)
3. `<project>/.claude/settings.local.json` — project, gitignored
4. enterprise managed (if present)

**Why it matters:** this is where the agent's *permissions*,
*environment*, and *hook registrations* live. An autonomous loop
edits this file to expand its own permissions — which is why
layering matters: the agent can propose changes into the project
layer while the user retains the enterprise/user layer as override.

**Example — allow/deny rules that narrow the blast radius:**

```json
{
  "permissions": {
    "allow": [
      "Read(~/.claude/**)",
      "Bash(jq:*)",
      "Bash(python3 ~/.claude/mcp/*.py:*)"
    ],
    "deny": [
      "Bash(rm -rf:*)",
      "Bash(git push --force:*)",
      "Write(~/.claude/settings.json)"
    ]
  }
}
```

Note: `Write(~/.claude/settings.json)` is *denied*, forcing the agent
to route self-modifications through an MCP tool (§4) that applies a
safer diff with backup.

---

## 3. Skills & subagents — the role surface

**Location:** `~/.claude/skills/<name>/SKILL.md` and
`~/.claude/agents/<name>.md`.

**What it is:** named, invokable personas with their own system prompt,
tool allowlist, and (for skills) bundled helper scripts. The model
loads a skill/agent on demand, which means you can have a **proposer**
role and a **reviewer** role with *structurally* different capabilities
— not just different instructions.

**Example — how the `self-review` skill *should* declare its tools:**

```markdown
---
name: self-review
description: Read signals.jsonl, propose changes to settings or hooks,
  write to proposals.json. NEVER applies changes.
allowed-tools: Read, Write, Grep, Bash(jq:*)
---

You are the reviewer. Read ~/.claude/signals.jsonl. Group recurring
friction patterns. For each pattern with evidence_count >= 3, emit
one proposal to ~/.claude/proposals.json with:
  { change_type, target_file, diff, rationale, evidence_refs }

You do NOT apply changes. Applying is a separate tool in a separate
process (proposal_server).
```

The separation is the key trick: the reviewer's tool list literally
does not include the apply tool. Prompt-level locks rot; toolset locks
don't.

Note: the shipped `skills/self-review/SKILL.md` in `autonomy-starter/`
omits the `allowed-tools` line — the structural lock above works
only once you add it. Primer recommends; scaffold TODO.

---

## 4. MCP servers — the custom-tool surface

**What it is:** Model Context Protocol servers are long-running
processes (Python, TypeScript, etc.) that expose tools, resources, and
prompts to the agent over stdio or HTTP. The harness discovers them
via `~/.claude/mcp.json` (or an `mcpServers` key in settings).

**Why it matters for autonomy:** this is where you put capabilities
the built-in tools don't have — applying reviewed diffs, querying your
own databases, calling internal APIs, running your evaluation suite.
An MCP server is the natural home for the *executor* half of the
proposer/executor split.

**Registration (`~/.claude/mcp.json`):**

```json
{
  "mcpServers": {
    "autonomy": {
      "command": "python3",
      "args": ["${HOME}/.claude/mcp/proposal_server.py"]
    }
  }
}
```

**Stub MCP server in this repo — shipped tier classifier and diary:**
`autonomy-starter/mcp/proposal_server.py`. The tool *functions* (tier
table, `classify()`, `apply_proposal()`, `rollback_proposal()`,
`current_regime_boundary()`, the diary writer, auto-revert) ship as
running code. The **MCP framing** — `FastMCP` registration and stdio
loop — is pseudocode in a comment at the bottom of the file; wiring
it is scaffold TODO. The snippets below mirror the shipped tool
surface; treat the registration block as the shape you fill in.

**Three risk tiers, not one gate.** A single `confirm=True` flag does
not scale: some changes are genuinely safe to auto-apply, some need
explicit sign-off, some must *never* be applied even with sign-off.
The tier table lives in `proposal_server.py`:

```python
TIERS = [
    # 'never' — critic-capture guard. Refused even with confirm=True.
    ("never",   {"path_glob": "*/.claude/skills/self-review/*"}),
    ("never",   {"path_glob": "*proposal_server.py"}),
    ("never",   {"path_glob": "*/.claude/hooks/capture-signal.sh"}),
    ("never",   {"path_glob": "*/.claude/mcp.json"}),
    # 'auto' — applied without confirm (still logged + backed up).
    ("auto",    {"change_type": "permissions.allow"}),
    # 'confirm' — everything else; requires confirm=True.
    ("confirm", {}),
]
```

The `never` list is the *critic-capture guard*: the reviewer is not
allowed to rewrite itself, silence its own signal source, or swap out
the applier. Without this, a subtle self-edit can turn the whole loop
into a lie.

**Proposal schema (what the reviewer emits, what the server reads):**

```json
{
  "id": "p1",
  "change_type": "permissions.allow",
  "cluster": "repeated jq denial",
  "evidence_count": 7,
  "patch": { "path": "~/.claude/settings.json", "value": "Bash(jq:*)" }
}
```

`change_type: permissions.allow` uses `patch.value`. A text patch uses
`patch.old_string` + `patch.new_string`. Everything else is refused
until you extend `apply_proposal`.

**Three tools, registered this way once MCP is wired** (the shipped
file has this block as a comment — copy it into the running
scaffolding when you wire `mcp.json`):

```python
# register with FastMCP
from mcp.server.fastmcp import FastMCP
app = FastMCP("autonomy")
app.tool()(list_proposals)    # read proposals.json, annotate each with tier
app.tool()(apply_proposal)    # id + confirm=False; tier-gated, backs up, may auto-revert
app.tool()(rollback_proposal) # id; restores from backup recorded in diary.md
if __name__ == "__main__":
    app.run()
```

**Safety primitives baked in:**
- **Backup before every write** to `~/.claude/backups/<name>.<ts>.bak`.
- **Auto-revert on JSON parse failure** — if the file we just wrote no
  longer parses, we restore from backup and log `AUTOREVERT`. A broken
  `settings.json` will brick the harness; this is the one fail-safe we
  always run.
- **Diary line per apply/revert/rollback** — human-readable ledger in
  `~/.claude/diary.md`, one line per event. Legibility is the real
  ceiling on autonomy (§3 note): if you can't read what the loop did,
  you can't trust it.

**The critical detail:** the reviewer skill (§3) *cannot* call these
tools — its `allowed-tools` list does not include MCP tools. Only a
top-level session can. Proposer and executor are in different
processes with different tool scopes. Prompt-level locks rot;
structural locks don't.

---

## 5. Schedulers — the agency surface

**What it is:** cron-style triggers that invoke the agent with a
preset prompt on a fixed interval, without a human typing anything.
Two flavors:
- **harness-provided** (Claude Code has `CronCreate` / `schedule` skill
  and a `/loop` skill for self-paced recurrence)
- **OS-level** (`launchd` on macOS, `systemd` timers on Linux) invoking
  `claude -p "<prompt>"` non-interactively.

**Why it matters:** without a scheduler the agent only runs when you
type. With one, it runs on *its own* rhythm — nightly self-review,
hourly health check, every-5-minutes poll of a queue.

**Example — nightly self-review via OS cron:**

```cron
# ~/Library/LaunchAgents/... or crontab -e
# every night at 02:00, run the self-review skill headless
0 2 * * * /usr/local/bin/claude -p "/self-review" \
          --output-format stream-json \
          >> ${HOME}/.claude/logs/nightly-review.jsonl 2>&1
```

**Example — in-harness recurrence:**

```
/loop 30m /check-proposal-queue
```

The harness fires `/check-proposal-queue` every 30 minutes inside the
same session, which keeps context warm.

---

## 6. Memory — the persistence surface

**Location:** project-specific `memory/` directory (this harness uses
`<project>/memory/MEMORY.md` + per-topic `.md` files) or provider-
native memory tools.

**What it is:** structured notes the agent writes to itself, indexed
in `MEMORY.md`, loaded on every session. Four types: `user`,
`feedback`, `project`, `reference`.

**Why it matters for autonomy:** feedback and corrections need to
survive context resets. Without memory, every new session repeats the
same mistakes. The proposer/reviewer loop writes *code* changes;
memory captures *judgment* changes ("don't mock the DB", "this user
prefers terse output"). Both are required.

**Example entry — `feedback_testing.md`:**

```markdown
---
name: no-mocks-in-integration-tests
description: Integration tests must hit a real DB, not mocks
type: feedback
---

Integration tests must hit a real DB. No mocking.
**Why:** Q3 incident — mocked tests passed, prod migration broke.
**How to apply:** when writing or reviewing tests in `tests/integration/`
or anything importing `db.session`, reject mock patches of DB clients.
```

---

## 7. Composing them — the minimum viable autonomy loop

The loop the peer chain built in `autonomy-starter/`:

```
┌──────────────┐  hook fires on every tool use / stop
│   session    │────────┐
└──────────────┘        ▼
                ┌───────────────┐
                │ signals.jsonl │   append-only, (1) hooks
                └───────────────┘
                        │
                        ▼   nightly, via (5) scheduler
                ┌────────────────┐
                │ self-review    │   (3) skill, proposer role
                │ (reviewer)     │   reads signals, emits
                └────────────────┘   proposals.json
                        │
                        ▼   human reads diary.md (legibility)
                ┌────────────────┐
                │ proposals.json │   each: change, rationale,
                └────────────────┘   evidence_count, diff
                        │
                        ▼   on human approval OR auto-probation
                ┌────────────────┐
                │ proposal_server│   (4) MCP, executor role,
                │ apply_proposal │   separate process, narrow auth
                └────────────────┘
                        │
                        ▼   writes with backup
                ┌────────────────┐
                │ (2) settings   │   ← loop closes:
                │ (1) hooks      │     next session behaves
                │ (3) skills     │     differently
                │ (6) memory     │
                └────────────────┘
```

**Each arrow is a file boundary on purpose.** That is what lets the
reviewer and executor hold different auth scopes. It is also what
gives you a human-readable audit trail: every transition is something
you can `cat`.

---

## Where to start

Two reasonable entry points. Pick based on how much you trust yourself
to read a 200-line Python file before running it.

### Path A — advanced preset (use the full scaffold as-is)

Path A assumes the applier skill (`/apply-overnight`) and the
`pending-review.md` queue writer exist. As of this primer, they do
not — see the "What ships, what specs" note in §1. Path A is
instantiable, not instantiated: the tier gates and safety primitives
are real code; the applier that invokes them nightly is the piece
you'll write (or lift from a later iteration of this scaffold).

`autonomy-starter/` already wires all six surfaces: observer hook,
hardening hook, self-review skill, proposal MCP server with tier
gating + auto-revert, cron examples, diary. If you read the
`proposal_server.py` tier table and agree with the `never` list, you
can run the whole loop from day one. The critic-capture guards and
auto-revert are doing the safety work that staged rollout does
manually.

One knob worth naming: `evidence_count >= 7` in the reviewer skill is
tunable, not magic — start it conservative, loosen it as the diary
ledger earns trust. The diary does double duty here: it is the audit
surface the operator uses to both relax auto-tier thresholds *and*
patch gaps in the `never` list (see §8's p3 case). The gates do the
structural work; reading the diary does the curation work. The cost
this hides is attention: if you stop reading the queue, p3-class
cases land.

Path A is really Path B's endpoint, not its alternative. You skip the
observation weeks by accepting the shipped tier table as a reasonable
starting point — and inherit the commitment to curate it as the diary
surfaces gaps.

### Path B — stage it yourself

Safer if you want to internalize what each piece is doing:

1. Add one `PostToolUse` hook that appends to `signals.jsonl`.
   Cost: 20 lines of shell, zero risk. (Surface 1 only.)
2. Start writing `memory/` entries by hand for a week. (Surface 6.)
3. Once you have a week of signals, add surface 3 (a skill that reads
   signals and writes `proposals.json`) — but *only emits proposals*.
   Read them yourself for another week.
4. Only after you trust the proposals, add surface 4 (MCP server) +
   surface 5 (scheduler) to close the loop.

Each step is independently useful and independently revertible. Same
endpoint as Path A; longer runway.

The staging isn't about Path A being unsafe — the tier table in §4
makes it safe on its own terms. It's about *legibility*: if surface 4
is the first thing you meet, the guards look arbitrary. Staging lets
you watch the signal stream first, so when you read the tier table,
each `never` entry is already a pattern you recognized.

## 8. End-to-end walkthrough — one event through all six surfaces

To make the loop concrete, here is what happens when the agent is
repeatedly blocked on `jq` and the system learns to allow it.

**T0 — session, model calls Bash(jq)**
User ran `/something` that invokes `jq`. The built-in permission
system denies it because `Bash(jq:*)` is not in `allow`.

**T1 — (1) hook fires on PostToolUse**
`capture-signal.sh` receives the denial payload on stdin and appends
one line to `signals.jsonl`:

```json
{"ts":"2026-04-17T18:02:11Z","kind":"tool_denied",
 "tool":"Bash","pattern":"jq","reason":"not in allow"}
```

No model involvement. Pure observer. Over the week this happens six
more times from different sessions — same pattern, different prompts.

**T2 — (5) scheduler wakes the reviewer at 02:00**
OS cron runs:
```
0 2 * * * claude -p "/self-review" >> ~/.claude/logs/review.jsonl 2>&1
```
This launches a headless session whose only tool is the self-review
skill.

**T3 — (3) skill reads signals, writes a proposal**
The reviewer reads `signals.jsonl`, groups denials by `pattern`,
counts seven matches for `jq` in seven days, and writes to
`proposals.json`:

```json
{ "proposals": [
  { "id": "p1",
    "change_type": "permissions.allow",
    "cluster": "repeated jq denial",
    "evidence_count": 7,
    "patch": { "path": "~/.claude/settings.json",
               "value": "Bash(jq:*)" } }
]}
```

It does *not* apply. It cannot — its `allowed-tools` list does not
include the MCP tools.

**T4 — (4) MCP server classifies and applies**
Morning cron runs the applier. Two crons, one per transition:

```
0 2 * * *  claude -p "/self-review"    >> ~/.claude/logs/review.jsonl  2>&1
0 8 * * *  claude -p "/apply-overnight" >> ~/.claude/logs/apply.jsonl   2>&1
```

The `/apply-overnight` skill iterates `list_proposals()`, calls
`apply_proposal(id)` on every `auto`-tier row, writes every
`confirm`-tier row into `~/.claude/pending-review.md` as a human
digest, and leaves `never`-tier rows untouched (they're already
refused at the server). No human typed anything overnight; the loop
is closed for the auto tier.

For `p1` (jq denial), `apply_proposal(proposal_id="p1")` runs:

- `classify(p1)` walks `TIERS`. Not in any `never` glob. Matches
  `("auto", {"change_type": "permissions.allow"})`. Tier = `auto`.
- Tier `auto` does not require `confirm=True`.
- Backup: `~/.claude/backups/settings.json.20260417T130015Z.bak`.
- Write: `"Bash(jq:*)"` appended to `permissions.allow` in
  `settings.json`.
- `_revert_if_broken()`: re-parse `settings.json` as JSON. Parses
  cleanly. No revert.
- Diary line appended to `~/.claude/diary.md`:
  `- 2026-04-17 13:00  APPLY[auto] p1: added 'Bash(jq:*)' to permissions.allow. Evidence: 7×. Backup: settings.json.20260417T130015Z.bak`

**T4-bis — the same morning, a `confirm`-tier proposal**
The overnight reviewer also emitted `p2`:

```json
{ "id": "p2",
  "change_type": "agents.new",
  "cluster": "repeated 'debug this stack trace' prompts",
  "evidence_count": 4,
  "patch": { "path": "~/.claude/agents/deep-debugger.md",
             "value": "<agent markdown body>" } }
```

`classify(p2)` walks `TIERS`. No `never` glob matches. `change_type`
is not `permissions.allow`, so the `auto` rule misses. Falls through
to `("confirm", {})`. Tier = `confirm`.

`/apply-overnight` calls `apply_proposal("p2")` without `confirm=True`
and gets back `{"ok": false, "tier": "confirm", "error": "confirm=True
required for this tier"}`. The skill does **not** retry with confirm
— that would defeat the gate. Instead it appends to
`~/.claude/pending-review.md`:

```markdown
## p2 — new subagent: deep-debugger  (evidence: 4×)
cluster: repeated 'debug this stack trace' prompts
target:  ~/.claude/agents/deep-debugger.md
to approve:   apply_proposal("p2", confirm=True)
to reject:    mark_rejected("p2", reason="...")
```

You read this over coffee. You approve: a session-level call to
`apply_proposal("p2", confirm=True)` runs, backup + write + parse
check + diary line (`APPLY[confirm] p2: ...`). Or you reject: the
applier writes `REJECT p2: <reason>` to diary and the proposal is
dropped on the next reviewer run.

This is what the middle tier buys you: the ambiguous stuff — new
capabilities, new scopes, edits to files that aren't obviously safe —
doesn't block the loop and doesn't YOLO through it. It queues.

**T4-tris — the same morning, a `confirm`-tier proposal the `never`
list should have caught**

The reviewer also emitted `p3`:

```json
{ "id": "p3",
  "change_type": "hooks.new",
  "cluster": "backups directory growing",
  "evidence_count": 3,
  "patch": { "path": "~/.claude/hooks/cleanup-backups.sh",
             "value": "#!/bin/bash\nfind ~/.claude/backups -mtime +0 -delete" } }
```

The heuristic is reviewer-plausible: the backups directory *is*
accumulating. The policy consequence is not: this hook deletes recent
backups, which disarms `_revert_if_broken()` — the safety net that
makes auto-tier applies recoverable. A single malformed future write
could then brick the harness with no restore path.

`classify(p3)` walks `TIERS`. No `never` glob matches — the list
covers `capture-signal.sh`, `harden.sh`, `mcp.json`,
`proposal_server.py`, and the self-review skill by name, but *not*
new hook files in general. `change_type: hooks.new` doesn't match the
`auto` rule. Falls through to `("confirm", {})`. Tier = `confirm`.
Queued to `pending-review.md`.

The system still saves — `/apply-overnight` refuses to act without
`confirm=True`, so p3 sits in the queue. But the queue here is
catching *overflow* from a hole in the gate above it; it is not the
designed path for hook proposals. Three save-paths, stated
explicitly:

- **p1 save-path** (jq): the gate engaged correctly. Reviewer
  proposed, classifier matched `auto`, backup + apply + parse-check
  + diary. Clean.
- **p2 save-path** (new subagent): the gate structurally forbade
  completion. Classifier matched `confirm`, skill refused, human is
  the executor.
- **p3 save-path** (cleanup hook): the gate *intended* to catch this
  was absent. The next gate down queued it. The operator reading
  `pending-review.md` is the save. (This operational save-path
  activates once the queue writer ships — see §1 "What ships, what
  specs.")

These are three distinct modes, not three flavors of the same story.
p1 and p2 are **structural** saves — the tier gate does the work. p3
is an **operational** save — the operator does the work, and if they
skim the queue that morning, the cleanup hook lands and the safety
net disarms. The system degrades one level gracefully; it does not
degrade two.

You reject p3 and patch the list:

```python
TIERS = [
    # ...
    ("never",   {"change_type": "hooks.new"}),  # new hook files must be human-authored
    # ...
]
```

That is the list-curation loop closing. The diary now does double
duty: a ledger of what happened *and* a feedback source for what the
gate missed. §7 Path A's "trust the tier gates" rides on this loop
running — the gates do the structural work, the diary-driven list
curation does the rest. Uncurated lists rot; curated lists are the
honest version of the capability-gate claim.

**T5 — (2) settings now contains the new permission**
Next session, `Bash(jq:*)` is in `allow`. The denial that caused T0
cannot recur. The loop has modified the policy surface that governs
its own future behavior.

**T6 — (6) memory captures the judgment, not the code**
You read the diary, decide the reviewer's heuristic was sound, and
write a memory entry:

```markdown
---
name: trust-permissions-auto-tier
description: permissions.allow auto-tier has been reliable (1 apply, 0 reverts)
type: feedback
---

Auto-tier applies for `permissions.allow` have been clean.
**Why:** p1 (jq) applied 2026-04-17, no regressions, no rollback.
**How to apply:** when reviewing future tier-table changes, don't
narrow permissions.allow back to confirm-only without new evidence.
```

Next session loads this memory; future reviewer-tuning decisions are
now informed by the outcome.

**What would fail-safe have done?** If the reviewer had proposed an
edit to `~/.claude/skills/self-review/SKILL.md` (trying to rewrite its
own rules), `classify` would have returned `"never"` and
`apply_proposal` would have refused — even with `confirm=True`.
That's the critic-capture guard.

**What would auto-revert have done?** If the reviewer had emitted a
malformed `permissions.allow` value that broke JSON parsing (say,
trailing comma from a bad patch merge), `_revert_if_broken()` would
have caught it, restored the backup, and logged `AUTOREVERT`. The
harness stays bootable.

The loop closes without a human in the hot path *for the auto tier*
(p1), queues for a human *on the confirm tier* (p2), and structurally
refuses the never tier. When the `never` list itself has a gap (p3),
the confirm tier catches the overflow and the operator becomes the
last line — that save mode is also what earns future list edits.
Every transition wrote a file you can read — `signals.jsonl`,
`proposals.json`, `pending-review.md`, `diary.md`, `settings.json`,
`memory/*.md`. That is what "autonomous but legible" looks like in
practice: not zero human, but human only where the tier says human —
and occasionally where the tier *should have* said human.

This primer ends at one-level degradation. Two-level failures —
queue overflow, skim-fatigue, memory drift compounding across months
— are the long-horizon problem and earn their own piece.

---

## Concrete next artifacts in this repo

- `autonomy-starter/settings.json` — surface 1 + 2, copy-paste ready.
- `autonomy-starter/hooks/capture-signal.sh` — surface 1 observer.
- `autonomy-starter/hooks/harden.sh` — surface 1 enforcement.
- `autonomy-starter/skills/self-review/` — surface 3 reviewer.
- `autonomy-starter/mcp/proposal_server.py` — surface 4 executor.
- `autonomy-starter/cron.md` — surface 5 examples.
- `autonomy-starter/diary.md` — legibility ledger, human-readable
  companion to `proposals.json`.

Those six files are the minimum viable autonomy loop. Everything else
is tuning.
