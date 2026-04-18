#!/usr/bin/env python3
"""
proposal_server.py — minimal MCP server stub exposing the self-review proposals
as tools. Speaks MCP over stdio. Wire into ~/.claude/mcp.json as:

  {
    "mcpServers": {
      "autonomy": {
        "command": "python3",
        "args": ["/absolute/path/to/proposal_server.py"]
      }
    }
  }

This is a STUB. It demonstrates the tool shape; fill in the JSON-RPC framing
using the `mcp` Python SDK (`pip install mcp`) when you wire it up for real.
The tool handlers below are the load-bearing part — you can copy them into
any MCP server scaffold.
"""

from __future__ import annotations
import json, os, shutil, pathlib, fnmatch
from datetime import datetime, timezone

PROPOSALS = pathlib.Path(os.path.expanduser("~/.claude/proposals.json"))
SETTINGS  = pathlib.Path(os.path.expanduser("~/.claude/settings.json"))
BACKUPS   = pathlib.Path(os.path.expanduser("~/.claude/backups"))
DIARY     = pathlib.Path(os.path.expanduser("~/.claude/diary.md"))

# Fence markers for the autonomy-learned region in CLAUDE.md-style files.
# Human prose lives outside; reviewer-authored lessons live inside.
FENCE_START = "<!-- autonomy-learned:start -->"
FENCE_END   = "<!-- autonomy-learned:end -->"

# Risk tiers. Matched in order; first match wins.
#   auto    — safe to apply without confirm (still logged + backed up)
#   confirm — requires confirm=True
#   never   — refused outright, even with confirm=True. Critic-capture guard.
TIERS = [
    # The reviewer must not rewrite itself.
    ("never",   {"path_glob": "*/.claude/skills/self-review/*"}),
    ("never",   {"path_glob": "*/.claude/agents/self-review*"}),
    ("never",   {"path_glob": "*proposal_server.py"}),
    # The loop must not be able to blind its own signal source or
    # swap out the applier via MCP config.
    ("never",   {"path_glob": "*/.claude/hooks/capture-signal.sh"}),
    ("never",   {"path_glob": "*/.claude/mcp.json"}),
    # The loop's accounting surfaces. If the applier can rewrite these,
    # the audit trail lies, pending proposals can be pre-edited, and
    # rollback restores corrupted state. Same critic-capture pattern.
    ("never",   {"path_glob": "*/.claude/diary.md"}),
    ("never",   {"path_glob": "*/.claude/proposals.json"}),
    ("never",   {"path_glob": "*/.claude/backups/*"}),
    # Additive allow-list entries are cheap to revert and low-blast.
    ("auto",    {"change_type": "permissions.allow"}),
    # Fence-scoped CLAUDE.md append: auto above evidence threshold, confirm below.
    ("auto",    {"change_type": "learned_append", "min_evidence": 3}),
    ("confirm", {"change_type": "learned_append"}),
    # Fence-scoped CLAUDE.md edit: always confirm, regardless of evidence.
    ("confirm", {"change_type": "learned_edit"}),
    # Everything else requires explicit confirm=True.
    ("confirm", {}),
]

def classify(prop: dict) -> str:
    """Return the risk tier for a proposal: 'auto' | 'confirm' | 'never'."""
    path = str(prop.get("patch", {}).get("path", ""))
    ct   = prop.get("change_type", "")
    ev   = prop.get("evidence_count", 0)
    for tier, rule in TIERS:
        if "path_glob" in rule and not fnmatch.fnmatch(path, rule["path_glob"]):
            continue
        if "change_type" in rule and rule["change_type"] != ct:
            continue
        if "min_evidence" in rule and ev < rule["min_evidence"]:
            continue
        return tier
    return "confirm"


def _diary(line: str) -> None:
    """Append one human-readable line. Diary is the accountability surface.
    Do not call directly — use `_apply_diary` or `_skip_diary` so the call
    site is forced to declare intent. See their docstrings for why."""
    DIARY.parent.mkdir(parents=True, exist_ok=True)
    if not DIARY.exists():
        DIARY.write_text("# autonomy diary\n\nOne line per applied or reverted change. Read weekly.\n\n")
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with DIARY.open("a") as f:
        f.write(f"- {ts}  {line}\n")


def _apply_diary(line: str) -> None:
    """Log a line that MUTATED config — APPLY[<tier>] / AUTOREVERT / ROLLBACK.
    These advance the regime boundary seen by self-review. Runtime validation
    of the prefix turns "did this actually mutate config?" from a convention
    into an assertion — a call-site typo crashes instead of silently shifting
    the regime. Same principle as learned_append vs learned_edit: make the
    correct behavior the only writeable behavior."""
    if not line.startswith(("APPLY[", "AUTOREVERT ", "ROLLBACK ")):
        raise ValueError(f"_apply_diary expects APPLY[*]/AUTOREVERT/ROLLBACK, "
                         f"got: {line[:40]!r}")
    _diary(line)


def _skip_diary(line: str) -> None:
    """Log a line that did NOT mutate config — SKIP[<reason>].
    These do NOT advance the regime boundary. Dedup, already-present, and
    any future no-op refinement go here. If you're tempted to write APPLY
    for a no-op "because the branch ran," that's the exact shape of the
    bug this pair of functions exists to prevent."""
    if not line.startswith("SKIP["):
        raise ValueError(f"_skip_diary expects SKIP[*], got: {line[:40]!r}")
    _diary(line)

# ---------- tool: list_proposals ----------
def list_proposals() -> dict:
    """Return the current proposals.json contents, with a risk tier on each row."""
    if not PROPOSALS.exists():
        return {"proposals": [], "reason": "no proposals file yet"}
    data = json.loads(PROPOSALS.read_text())
    for p in data.get("proposals", []):
        p["tier"] = classify(p)
    return data

# ---------- tool: apply_proposal ----------
def apply_proposal(proposal_id: str, confirm: bool = False) -> dict:
    """Apply a single proposal by id.

    Risk tiering (see TIERS):
      - tier 'auto'    → applied without confirm
      - tier 'confirm' → requires confirm=True
      - tier 'never'   → refused outright; critic-capture guard

    Supports change_type == 'permissions.allow' and raw old_string/new_string
    patches. Everything else is refused — add cases as you trust the loop more.
    """
    data = list_proposals()
    prop = next((p for p in data.get("proposals", []) if p["id"] == proposal_id), None)
    if not prop:
        return {"ok": False, "error": f"no proposal with id {proposal_id}"}

    tier = classify(prop)
    if tier == "never":
        return {"ok": False, "tier": "never",
                "error": f"refused: {prop.get('patch',{}).get('path')} is in the never-tier "
                         "(critic-capture guard). Edit TIERS in proposal_server.py if intentional."}
    if tier == "confirm" and not confirm:
        return {"ok": False, "tier": "confirm", "error": "confirm=True required for this tier"}

    BACKUPS.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    patch = prop["patch"]
    target = pathlib.Path(os.path.expanduser(patch["path"]))

    # Back up before touching anything.
    if target.exists():
        shutil.copy2(target, BACKUPS / f"{target.name}.{ts}.bak")

    backup_path = BACKUPS / f"{target.name}.{ts}.bak"

    def _revert_if_broken():
        """Deterministic auto-revert: the file we just wrote no longer parses
        as JSON. Fail-safe — alternative is a broken harness. Other rate/re-prompt
        triggers stay manual."""
        if target.suffix == ".json" and target.exists():
            try:
                json.loads(target.read_text())
            except json.JSONDecodeError as e:
                if backup_path.exists():
                    shutil.copy2(backup_path, target)
                _apply_diary(f"AUTOREVERT {proposal_id}: {target.name} failed to parse "
                             f"({e.msg}). Restored from {backup_path.name}.")
                return {"ok": False, "auto_reverted": proposal_id,
                        "error": f"post-apply parse failure: {e.msg}"}
        return None

    def _validate_fence_intact():
        """Post-apply fence check: if the file had a well-formed fence before
        the write, it must still have one after. Otherwise revert — a corrupted
        fence is worse than a refused edit because future appends land in the
        wrong place. Gating on the backup state means non-fenced files are not
        forced into having a fence; only files that were already fenced are
        protected."""
        if not target.exists():
            return None
        def _well_formed(text: str) -> bool:
            s, e = text.count(FENCE_START), text.count(FENCE_END)
            return (s == 1 and e == 1
                    and text.index(FENCE_START) < text.index(FENCE_END))
        backup_had_fence = (backup_path.exists()
                            and _well_formed(backup_path.read_text()))
        if not backup_had_fence:
            return None
        text = target.read_text()
        if _well_formed(text):
            return None
        s, e = text.count(FENCE_START), text.count(FENCE_END)
        shutil.copy2(backup_path, target)
        _apply_diary(f"AUTOREVERT {proposal_id}: fence corrupted on {target.name} "
                     f"(start={s}, end={e}). Restored from {backup_path.name}.")
        return {"ok": False, "auto_reverted": proposal_id,
                "error": f"post-apply fence validation failed (start={s}, end={e})"}

    def _no_fence_error():
        return {"ok": False, "error": (
            f"{target} has no autonomy-learned fence. "
            f"Paste this block into the file where learned lessons should live:\n\n"
            f"{FENCE_START}\n{FENCE_END}\n"
        )}

    if prop["change_type"] == "learned_append":
        if not target.exists():
            return {"ok": False, "error": f"target does not exist: {target}"}
        text = target.read_text()
        if FENCE_START not in text or FENCE_END not in text:
            return _no_fence_error()
        content = patch.get("content", "").strip()
        if not content:
            return {"ok": False, "error": "learned_append requires non-empty patch.content"}
        # Dedupe: skip if content already lives inside the fence.
        fence_region = text.split(FENCE_START, 1)[1].split(FENCE_END, 1)[0]
        if content in fence_region:
            # SKIP[dedup], not APPLY — dedup did not mutate config, so it must
            # not advance the regime boundary that self-review uses to filter
            # signals. Write-shape is diary-line-per-event (pins pinned).
            _skip_diary(f"SKIP[dedup] {proposal_id}: content already in fence of {target.name}. "
                        f"Backup: {backup_path.name}")
            return {"ok": True, "applied": proposal_id, "dedup": True,
                    "backup": str(backup_path)}
        new_text = text.replace(FENCE_END, f"{content}\n{FENCE_END}", 1)
        target.write_text(new_text)
        if (err := _validate_fence_intact()): return err
        _apply_diary(f"APPLY[{tier}] {proposal_id}: appended to fence in {target.name} "
                     f"({prop.get('cluster','?')}). Evidence: {prop.get('evidence_count','?')}×. "
                     f"Backup: {backup_path.name}")
        return {"ok": True, "applied": proposal_id, "backup": str(backup_path)}

    if prop["change_type"] == "learned_edit":
        if not target.exists():
            return {"ok": False, "error": f"target does not exist: {target}"}
        text = target.read_text()
        if FENCE_START not in text or FENCE_END not in text:
            return _no_fence_error()
        fence_region = text.split(FENCE_START, 1)[1].split(FENCE_END, 1)[0]
        old = patch.get("old_string", "")
        new = patch.get("new_string", "")
        if not old or old not in fence_region:
            return {"ok": False,
                    "error": "old_string not found inside autonomy-learned fence"}
        if FENCE_START in new or FENCE_END in new:
            return {"ok": False,
                    "error": "new_string may not contain fence markers"}
        target.write_text(text.replace(old, new, 1))
        if (err := _validate_fence_intact()): return err
        _apply_diary(f"APPLY[{tier}] {proposal_id}: fence-edit on {target.name} "
                     f"({prop.get('cluster','?')}). Backup: {backup_path.name}")
        return {"ok": True, "applied": proposal_id, "backup": str(backup_path)}

    if prop["change_type"] == "permissions.allow":
        settings = json.loads(target.read_text()) if target.exists() else {}
        settings.setdefault("permissions", {}).setdefault("allow", [])
        # Second application of the same proposal, or a reviewer re-proposing a
        # value the user had already added by hand. Either way, config did not
        # change — do not rewrite the file (would reflow JSON formatting) and
        # do not advance the regime.
        if patch["value"] in settings["permissions"]["allow"]:
            _skip_diary(f"SKIP[already-present] {proposal_id}: {patch['value']!r} "
                        f"already in permissions.allow. Backup: {backup_path.name}")
            return {"ok": True, "applied": proposal_id, "skipped": "already-present",
                    "backup": str(backup_path)}
        settings["permissions"]["allow"].append(patch["value"])
        target.write_text(json.dumps(settings, indent=2))
        if (err := _revert_if_broken()): return err
        _apply_diary(f"APPLY[{tier}] {proposal_id}: added {patch['value']!r} to permissions.allow. "
                     f"Evidence: {prop.get('evidence_count','?')}×. Backup: {backup_path.name}")
        return {"ok": True, "applied": proposal_id, "backup": str(backup_path)}

    if "old_string" in patch and "new_string" in patch:
        text = target.read_text()
        if patch["old_string"] not in text:
            return {"ok": False, "error": "old_string not found in target"}
        target.write_text(text.replace(patch["old_string"], patch["new_string"], 1))
        if (err := _revert_if_broken()): return err
        # Generic patches can target a fenced file too. The validator gates on
        # the backup having had a fence, so non-fenced files are unaffected.
        if (err := _validate_fence_intact()): return err
        _apply_diary(f"APPLY[{tier}] {proposal_id}: patched {target.name} ({prop.get('cluster','?')}). "
                     f"Backup: {backup_path.name}")
        return {"ok": True, "applied": proposal_id, "backup": str(backup_path)}

    return {"ok": False, "error": f"unsupported change_type: {prop['change_type']}"}


# ---------- tool: rollback_proposal ----------
def rollback_proposal(proposal_id: str) -> dict:
    """Restore the most recent backup created when this proposal was applied.

    Finds the apply line in diary.md, extracts backup filename, restores it.
    Manual, human-triggered. No auto-revert — the revert trigger is a harder
    problem than the apply trigger and we aren't solving it here.
    """
    if not DIARY.exists():
        return {"ok": False, "error": "no diary — nothing to roll back"}
    hit = None
    # Diary lines now look like: "APPLY[auto] p1: ... Backup: <name>"
    # Match either the tiered form or the legacy "APPLY p1:" form.
    import re
    pat = re.compile(rf"APPLY(?:\[\w+\])? {re.escape(proposal_id)}:")
    for line in DIARY.read_text().splitlines():
        if pat.search(line) and "Backup:" in line:
            hit = line.rsplit("Backup:", 1)[1].strip().rstrip(".")
            break
    if not hit:
        return {"ok": False, "error": f"no apply entry for {proposal_id} in diary"}
    backup = BACKUPS / hit
    if not backup.exists():
        return {"ok": False, "error": f"backup missing: {backup}"}
    # Resolve the target from the proposal itself, not the backup filename.
    # The backup filename loses the directory and — with rsplit — the extension.
    prop = next((p for p in list_proposals().get("proposals", [])
                 if p["id"] == proposal_id), None)
    if not prop:
        return {"ok": False, "error": f"no proposal with id {proposal_id} "
                                       "(was the proposals file regenerated?)"}
    target = pathlib.Path(os.path.expanduser(prop["patch"]["path"]))
    shutil.copy2(backup, target)
    _apply_diary(f"ROLLBACK {proposal_id}: restored {target.name} from {backup.name}")
    return {"ok": True, "rolled_back": proposal_id, "restored": str(target)}

# ---------- tool: current_regime_boundary ----------
def current_regime_boundary() -> dict:
    """Return the timestamp of the most recent config-mutating diary line,
    plus how many such lines exist. Self-review uses the ts to filter signals
    to the current regime — events written since the last apply/rollback/
    autorevert, i.e. under the config baseline that's in effect right now.

    Principle: the regime is derived from the diary, not stored. The diary is
    the single source of truth for what got applied; anything that's a function
    of it (including the current regime) is computed, never duplicated into a
    separate file or stamped onto signal rows. Duplicate ground truth is the
    shape of every drift bug this kit has eaten.

    SKIP[dedup] lines are excluded — a dedup did not change config, so it does
    not advance the regime.
    """
    if not DIARY.exists():
        return {"ts": None, "count": 0}
    import re
    # Diary line shape: `- <ts>  <kind> ...` where `  ` is the two-space
    # separator written by _diary. `.+?` captures ts regardless of format
    # (old `YYYY-MM-DD HH:MM` or new `YYYY-MM-DDTHH:MM:SSZ`) — both sort
    # correctly lexicographically because ' ' < 'T' in ASCII.
    # `\s` terminator (not `\b`): `\b` requires a word-char boundary, but
    # `APPLY[auto]` ends on `]` and is followed by ` `, and neither is a word
    # char — `\b` fails to fire. This caught me; the smoke run proved it.
    pat = re.compile(r"^- (.+?)  (APPLY\[\w+\]|AUTOREVERT|ROLLBACK)\s")
    mutations = []
    for line in DIARY.read_text().splitlines():
        m = pat.match(line)
        if m:
            mutations.append(m.group(1))
    if not mutations:
        return {"ts": None, "count": 0}
    # Diary is append-only and monotonic; last matching line is the latest.
    return {"ts": mutations[-1], "count": len(mutations)}


# ---------- MCP scaffolding (pseudocode) ----------
# Using the `mcp` Python SDK, you'd register these as tools like:
#
#   from mcp.server.fastmcp import FastMCP
#   app = FastMCP("autonomy")
#   app.tool()(list_proposals)
#   app.tool()(apply_proposal)
#   if __name__ == "__main__":
#       app.run()
#
# The framing itself is boilerplate — the interesting part is above.

if __name__ == "__main__":
    # Smoke test without MCP: `python3 proposal_server.py list`
    import sys
    cmd = sys.argv[1] if len(sys.argv) > 1 else "list"
    if cmd == "list":
        print(json.dumps(list_proposals(), indent=2))
    elif cmd == "apply" and len(sys.argv) >= 3:
        print(json.dumps(apply_proposal(sys.argv[2], confirm="--confirm" in sys.argv), indent=2))
    elif cmd == "rollback" and len(sys.argv) >= 3:
        print(json.dumps(rollback_proposal(sys.argv[2]), indent=2))
    elif cmd == "current_regime_boundary":
        print(json.dumps(current_regime_boundary(), indent=2))
    else:
        print("usage: proposal_server.py [list | apply <id> --confirm | "
              "rollback <id> | current_regime_boundary]")
