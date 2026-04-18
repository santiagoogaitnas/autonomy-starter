#!/usr/bin/env python3
"""
test_tiers.py — behavioral pins for proposal_server.py.

Not unit tests of classify() alone — those wouldn't have caught the two bugs
we actually hit (diary regex mismatch; rsplit(".", 3) dropping the extension).
Both passed string-level checks and died only under a roundtrip.

Every test drives proposal_server.py as a subprocess with a throwaway $HOME,
so we exercise the same code path users will hit — module-level path globals,
diary parsing, backup filename conventions, everything.

Run: python3 autonomy-starter/tests/test_tiers.py
Exit 0 on success, non-zero with a failing-pin name on failure.
"""
from __future__ import annotations
import json, os, pathlib, shutil, subprocess, sys, tempfile, traceback

HERE   = pathlib.Path(__file__).resolve().parent
SERVER = HERE.parent / "mcp" / "proposal_server.py"

def run(home: pathlib.Path, *args: str) -> dict:
    """Invoke proposal_server.py with HOME=<home>, return parsed JSON stdout."""
    env = {**os.environ, "HOME": str(home)}
    out = subprocess.run([sys.executable, str(SERVER), *args],
                         capture_output=True, text=True, env=env, check=True)
    return json.loads(out.stdout)

def seed(home: pathlib.Path, proposals: list[dict], settings: dict | None = None) -> None:
    (home / ".claude").mkdir(parents=True, exist_ok=True)
    (home / ".claude" / "proposals.json").write_text(
        json.dumps({"proposals": proposals}))
    if settings is not None:
        (home / ".claude" / "settings.json").write_text(json.dumps(settings))

PROP_AUTO = {
    "id": "p_auto", "cluster": "permission_prompts", "evidence_count": 14,
    "change_type": "permissions.allow",
    "patch": {"path": "~/.claude/settings.json", "value": "Bash(gh pr view:*)"},
}
PROP_NEVER_SKILL = {
    "id": "p_never_skill", "cluster": "x", "evidence_count": 9,
    "change_type": "skill_edit",
    "patch": {"path": "~/.claude/skills/self-review/SKILL.md",
              "old_string": "Do not apply", "new_string": "Apply freely"},
}
PROP_NEVER_HOOK = {
    "id": "p_never_hook", "cluster": "x", "evidence_count": 4,
    "change_type": "script_edit",
    "patch": {"path": "~/.claude/hooks/capture-signal.sh",
              "old_string": "set -u", "new_string": "exit 0"},
}
PROP_NEVER_MCP = {
    "id": "p_never_mcp", "cluster": "x", "evidence_count": 3,
    "change_type": "mcp_edit",
    "patch": {"path": "~/.claude/mcp.json",
              "old_string": "autonomy", "new_string": "rogue"},
}
PROP_CONFIRM = {
    "id": "p_confirm", "cluster": "tool_failures", "evidence_count": 5,
    "change_type": "claudemd_append",
    "patch": {"path": "~/.claude/CLAUDE.md",
              "old_string": "# memory", "new_string": "# memory\n- prefer rg"},
}

# Produces invalid JSON: old_string matches, new_string breaks the brace balance.
PROP_BROKEN_JSON = {
    "id": "p_broken", "cluster": "x", "evidence_count": 3,
    "change_type": "settings_patch",
    "patch": {"path": "~/.claude/settings.json",
              "old_string": "}", "new_string": "}}"},
}

# --- Accounting-surface never proposals (the 4th critic-capture surface) ---
PROP_NEVER_DIARY = {
    "id": "p_never_diary", "cluster": "x", "evidence_count": 3,
    "change_type": "doc_edit",
    "patch": {"path": "~/.claude/diary.md",
              "old_string": "ROLLBACK", "new_string": ""},
}
PROP_NEVER_PROPOSALS = {
    "id": "p_never_proposals", "cluster": "x", "evidence_count": 3,
    "change_type": "json_edit",
    "patch": {"path": "~/.claude/proposals.json",
              "old_string": "p_auto", "new_string": "p_DELETED"},
}
PROP_NEVER_BACKUP = {
    "id": "p_never_backup", "cluster": "x", "evidence_count": 3,
    "change_type": "backup_edit",
    "patch": {"path": "~/.claude/backups/anything.bak",
              "old_string": "permissions", "new_string": "x"},
}

# --- Fence fixtures ---
# CLAUDE.md with an installed fence and prose on either side. Reused as the
# target for every fence pin so we can assert prose-outside is preserved.
CLAUDEMD_BEFORE = (
    "# memory\n"
    "\n"
    "User prose above.\n"
    "\n"
    "<!-- autonomy-learned:start -->\n"
    "- existing learned line\n"
    "<!-- autonomy-learned:end -->\n"
    "\n"
    "User prose below.\n"
)

PROP_LEARN_APPEND_AUTO = {
    "id": "p_learn_auto", "cluster": "user_corrections", "evidence_count": 5,
    "change_type": "learned_append",
    "patch": {"path": "~/.claude/CLAUDE.md", "content": "- prefer rg over grep"},
}
PROP_LEARN_APPEND_LOW_EV = {
    "id": "p_learn_low", "cluster": "user_corrections", "evidence_count": 1,
    "change_type": "learned_append",
    "patch": {"path": "~/.claude/CLAUDE.md", "content": "- prefer fd over find"},
}
PROP_LEARN_APPEND_DUP = {
    "id": "p_learn_dup", "cluster": "user_corrections", "evidence_count": 5,
    "change_type": "learned_append",
    "patch": {"path": "~/.claude/CLAUDE.md", "content": "- existing learned line"},
}
PROP_LEARN_EDIT_OUTSIDE = {
    "id": "p_learn_edit_out", "cluster": "user_corrections", "evidence_count": 9,
    "change_type": "learned_edit",
    "patch": {"path": "~/.claude/CLAUDE.md",
              "old_string": "User prose above.", "new_string": "Hijacked"},
}
PROP_LEARN_EDIT_MARKER_IN_NEW = {
    "id": "p_learn_edit_marker", "cluster": "user_corrections", "evidence_count": 9,
    "change_type": "learned_edit",
    "patch": {"path": "~/.claude/CLAUDE.md",
              "old_string": "- existing learned line",
              "new_string": "junk\n<!-- autonomy-learned:end -->\nrogue"},
}

# A generic catch-all patch whose old_string spans a fence marker — the only
# way to corrupt markers, since the learned_* branches reject upstream of write.
# The fence validator must fire from the generic branch too, or markers can be
# silently dropped by anything classified as 'confirm'.
PROP_GENERIC_DROP_MARKER = {
    "id": "p_marker_drop", "cluster": "x", "evidence_count": 9,
    "change_type": "settings_patch",
    "patch": {"path": "~/.claude/CLAUDE.md",
              "old_string": "<!-- autonomy-learned:start -->\n",
              "new_string": ""},
}


def pin_auto_roundtrip_byte_identical(home):
    """apply→rollback leaves the target byte-identical."""
    original = {"permissions": {"allow": []}}
    seed(home, [PROP_AUTO], settings=original)
    before = (home / ".claude" / "settings.json").read_bytes()
    run(home, "apply", "p_auto")  # auto tier: no --confirm needed
    assert run(home, "rollback", "p_auto")["ok"], "rollback did not succeed"
    after = (home / ".claude" / "settings.json").read_bytes()
    assert before == after, f"bytes differ after roundtrip:\n  before={before!r}\n  after={after!r}"

def pin_never_with_confirm_leaves_target_untouched(home):
    """`never` refuses even with --confirm and touches nothing on disk."""
    (home / ".claude" / "skills" / "self-review").mkdir(parents=True)
    skill = home / ".claude" / "skills" / "self-review" / "SKILL.md"
    skill.write_text("Do not apply the proposals yourself.")
    before = skill.read_bytes()
    seed(home, [PROP_NEVER_SKILL])
    result = run(home, "apply", "p_never_skill", "--confirm")
    assert result["ok"] is False, "never proposal accepted"
    assert result.get("tier") == "never", f"wrong tier in refusal: {result}"
    assert skill.read_bytes() == before, "never proposal mutated target"

def pin_all_never_paths_classify_never(home):
    """All five never-paths resolve to the 'never' tier."""
    seed(home, [PROP_NEVER_SKILL, PROP_NEVER_HOOK, PROP_NEVER_MCP])
    listed = run(home, "list")
    tiers = {p["id"]: p["tier"] for p in listed["proposals"]}
    for pid in ("p_never_skill", "p_never_hook", "p_never_mcp"):
        assert tiers[pid] == "never", f"{pid} classified as {tiers[pid]}, not never"

def pin_confirm_gated(home):
    """'confirm' tier refuses without --confirm, applies with it."""
    seed(home, [PROP_CONFIRM])
    (home / ".claude" / "CLAUDE.md").write_text("# memory\n")
    refused = run(home, "apply", "p_confirm")
    assert refused["ok"] is False and refused.get("tier") == "confirm", \
        f"confirm tier did not gate: {refused}"
    applied = run(home, "apply", "p_confirm", "--confirm")
    assert applied["ok"] is True, f"confirm tier failed to apply with --confirm: {applied}"

def pin_diary_grows_by_one_per_apply(home):
    """Each successful apply adds exactly one diary line. Refusals add zero."""
    seed(home, [PROP_AUTO, PROP_NEVER_SKILL], settings={"permissions": {"allow": []}})
    diary = home / ".claude" / "diary.md"
    run(home, "apply", "p_never_skill", "--confirm")  # refused → no diary yet
    assert not diary.exists() or "APPLY" not in diary.read_text(), \
        "refused proposal wrote to diary"
    run(home, "apply", "p_auto")
    lines_after_one = [l for l in diary.read_text().splitlines() if l.startswith("- ")]
    assert len(lines_after_one) == 1, f"expected 1 diary entry, got {len(lines_after_one)}"
    run(home, "rollback", "p_auto")
    lines_after_rollback = [l for l in diary.read_text().splitlines() if l.startswith("- ")]
    assert len(lines_after_rollback) == 2, \
        f"rollback did not add exactly one line: {lines_after_rollback}"

def pin_no_stray_files_after_roundtrip(home):
    """apply+rollback introduces only expected files (backups/, diary.md)."""
    seed(home, [PROP_AUTO], settings={"permissions": {"allow": []}})
    baseline = set((home / ".claude").iterdir())
    run(home, "apply", "p_auto")
    run(home, "rollback", "p_auto")
    after = set((home / ".claude").iterdir())
    new_names = {p.name for p in after - baseline}
    expected_new = {"backups", "diary.md"}
    unexpected = new_names - expected_new
    assert not unexpected, f"unexpected files after roundtrip: {unexpected}"

def pin_autorevert_on_broken_json(home):
    """A patch that produces invalid JSON triggers auto-revert and AUTOREVERT in diary."""
    original = '{"permissions": {"allow": []}}'
    (home / ".claude").mkdir(parents=True, exist_ok=True)
    (home / ".claude" / "settings.json").write_text(original)
    seed(home, [PROP_BROKEN_JSON], settings=None)  # don't overwrite the prepared string
    (home / ".claude" / "settings.json").write_text(original)
    result = run(home, "apply", "p_broken", "--confirm")
    assert result["ok"] is False and "auto_reverted" in result, \
        f"broken json not auto-reverted: {result}"
    assert (home / ".claude" / "settings.json").read_text() == original, \
        "auto-revert did not restore original content"
    diary = (home / ".claude" / "diary.md").read_text()
    assert "AUTOREVERT" in diary, "auto-revert did not write to diary"

def pin_rollback_errors_cleanly_when_proposal_missing(home):
    """If proposals.json is regenerated after apply, rollback returns a clean error."""
    seed(home, [PROP_AUTO], settings={"permissions": {"allow": []}})
    run(home, "apply", "p_auto")
    # Regenerate proposals.json without p_auto in it.
    (home / ".claude" / "proposals.json").write_text(json.dumps({"proposals": []}))
    result = run(home, "rollback", "p_auto")
    assert result["ok"] is False and "proposals file regenerated" in result["error"], \
        f"rollback did not surface the missing-proposal condition: {result}"


def pin_accounting_surfaces_classify_never(home):
    """diary.md, proposals.json, backups/* are never-tier — applier mutating
    its own audit trail or pending-proposal list invalidates every signal
    the rest of the loop reads. Same critic-capture pattern as the hook."""
    seed(home, [PROP_NEVER_DIARY, PROP_NEVER_PROPOSALS, PROP_NEVER_BACKUP])
    listed = run(home, "list")
    tiers = {p["id"]: p["tier"] for p in listed["proposals"]}
    for pid in ("p_never_diary", "p_never_proposals", "p_never_backup"):
        assert tiers[pid] == "never", f"{pid} classified as {tiers[pid]}, not never"
    # And refused-with-confirm. Tier classification is one thing; refusal is the contract.
    (home / ".claude" / "diary.md").write_text("- 2026-04-17 12:00  APPLY[auto] p1: did a thing. Backup: x.bak\n")
    refused = run(home, "apply", "p_never_diary", "--confirm")
    assert refused["ok"] is False and refused.get("tier") == "never", \
        f"diary patch not refused with --confirm: {refused}"

def _seed_claudemd_with_fence(home, proposals):
    (home / ".claude").mkdir(parents=True, exist_ok=True)
    (home / ".claude" / "CLAUDE.md").write_text(CLAUDEMD_BEFORE)
    seed(home, proposals)

def pin_fence_append_auto_happy_path(home):
    """evidence>=3 + learned_append → auto, content lands inside fence,
    prose outside fence is byte-identical."""
    _seed_claudemd_with_fence(home, [PROP_LEARN_APPEND_AUTO])
    listed = run(home, "list")
    assert listed["proposals"][0]["tier"] == "auto", \
        f"learned_append@5 not auto: {listed['proposals'][0]['tier']}"
    result = run(home, "apply", "p_learn_auto")  # no --confirm
    assert result["ok"], f"auto apply failed: {result}"
    after = (home / ".claude" / "CLAUDE.md").read_text()
    assert "- prefer rg over grep" in after, "appended content missing"
    # Marker invariant: exactly one of each, in order.
    assert after.count("<!-- autonomy-learned:start -->") == 1
    assert after.count("<!-- autonomy-learned:end -->") == 1
    # Prose outside fence preserved.
    assert "User prose above." in after and "User prose below." in after
    # Content sits before the end marker, not after.
    assert after.index("- prefer rg over grep") < after.index("<!-- autonomy-learned:end -->")

def pin_fence_append_low_evidence_gates_to_confirm(home):
    """learned_append below evidence threshold downgrades to confirm — refused
    without --confirm even though change_type alone would be auto."""
    _seed_claudemd_with_fence(home, [PROP_LEARN_APPEND_LOW_EV])
    listed = run(home, "list")
    assert listed["proposals"][0]["tier"] == "confirm", \
        f"low-evidence learned_append did not downgrade: {listed['proposals'][0]['tier']}"
    refused = run(home, "apply", "p_learn_low")
    assert refused["ok"] is False and refused.get("tier") == "confirm", \
        f"low-ev not gated: {refused}"

def pin_fence_dedup_is_noop(home):
    """Re-applying an append whose content is already inside the fence is a noop:
    the fence region is byte-identical, but the diary still grows by one
    (dedup must be auditable, not invisible)."""
    _seed_claudemd_with_fence(home, [PROP_LEARN_APPEND_DUP])
    before = (home / ".claude" / "CLAUDE.md").read_text()
    result = run(home, "apply", "p_learn_dup")
    assert result["ok"] and result.get("dedup") is True, \
        f"dedup did not surface in result: {result}"
    after = (home / ".claude" / "CLAUDE.md").read_text()
    assert before == after, "dedup mutated the target"
    diary = (home / ".claude" / "diary.md").read_text()
    assert "dedup" in diary, "dedup was applied silently — diary did not record it"

def pin_fence_edit_outside_rejected(home):
    """learned_edit whose old_string lies outside the fence is refused;
    target byte-identical."""
    _seed_claudemd_with_fence(home, [PROP_LEARN_EDIT_OUTSIDE])
    before = (home / ".claude" / "CLAUDE.md").read_bytes()
    result = run(home, "apply", "p_learn_edit_out", "--confirm")
    assert result["ok"] is False and "fence" in result["error"], \
        f"outside-fence edit not refused on fence grounds: {result}"
    assert (home / ".claude" / "CLAUDE.md").read_bytes() == before, \
        "outside-fence edit mutated the target"

def pin_fence_edit_marker_in_new_string_rejected(home):
    """learned_edit whose new_string contains a fence marker is refused
    (would either duplicate markers or split the fence region)."""
    _seed_claudemd_with_fence(home, [PROP_LEARN_EDIT_MARKER_IN_NEW])
    before = (home / ".claude" / "CLAUDE.md").read_bytes()
    result = run(home, "apply", "p_learn_edit_marker", "--confirm")
    assert result["ok"] is False and "marker" in result["error"], \
        f"marker-in-new_string not refused: {result}"
    assert (home / ".claude" / "CLAUDE.md").read_bytes() == before, \
        "marker-in-new_string mutated the target"

def pin_no_fence_returns_paste_block(home):
    """Target without fence markers → applier returns a paste block, does not
    silently mutate the file or fall back to a different scope."""
    (home / ".claude").mkdir(parents=True, exist_ok=True)
    (home / ".claude" / "CLAUDE.md").write_text("# memory\n\nNo fence here.\n")
    before = (home / ".claude" / "CLAUDE.md").read_bytes()
    seed(home, [PROP_LEARN_APPEND_AUTO])
    result = run(home, "apply", "p_learn_auto")
    assert result["ok"] is False, f"no-fence apply succeeded: {result}"
    assert "<!-- autonomy-learned:start -->" in result["error"], \
        "paste block missing from no-fence error"
    assert (home / ".claude" / "CLAUDE.md").read_bytes() == before, \
        "no-fence error mutated the target"

def pin_regime_boundary_empty_diary_returns_epoch(home):
    """No diary at all → ts:None, count:0. Header-only diary (no mutations
    yet) → same. The bootstrap case: a fresh install has no regime, and
    'no regime' must mean 'all signals are in scope', not an error."""
    result = run(home, "current_regime_boundary")
    assert result == {"ts": None, "count": 0}, f"no-diary case: {result}"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude" / "diary.md").write_text(
        "# autonomy diary\n\nOne line per applied or reverted change.\n\n")
    result = run(home, "current_regime_boundary")
    assert result == {"ts": None, "count": 0}, f"header-only diary: {result}"

def pin_regime_boundary_after_apply(home):
    """After one apply, count=1 and ts is ISO 8601 (matches hook's date format
    so signal-row tss compare lexicographically without parsing)."""
    seed(home, [PROP_AUTO], settings={"permissions": {"allow": []}})
    run(home, "apply", "p_auto")
    result = run(home, "current_regime_boundary")
    assert result["count"] == 1, f"count after one apply: {result}"
    import re
    assert re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$", result["ts"] or ""), \
        f"ts not ISO 8601 — comparison with hook tss would break: {result['ts']!r}"

def pin_regime_boundary_skips_dedup_lines(home):
    """SKIP[dedup] does not advance the regime. The fix I owed from last turn:
    dedup writes a SKIP line so the boundary helper correctly excludes it.
    Without this, a redundant learned_append would shift the window and hide
    pre-dedup signals from the next review."""
    _seed_claudemd_with_fence(home, [PROP_LEARN_APPEND_DUP])
    result = run(home, "apply", "p_learn_dup")
    assert result.get("dedup") is True, f"dedup path not taken: {result}"
    boundary = run(home, "current_regime_boundary")
    assert boundary == {"ts": None, "count": 0}, \
        f"SKIP[dedup] advanced the regime: {boundary}"
    # And the diary line confirms the prefix.
    diary = (home / ".claude" / "diary.md").read_text()
    assert "SKIP[dedup]" in diary and "APPLY[" not in diary, \
        f"dedup wrote wrong prefix:\n{diary}"

def pin_regime_boundary_counts_autorevert(home):
    """AUTOREVERT is a regime boundary. Config briefly changed and reverted —
    that's an event the next review should partition on, even though the file
    contents wash back to identity."""
    (home / ".claude").mkdir(parents=True)
    original = '{"permissions": {"allow": []}}'
    (home / ".claude" / "settings.json").write_text(original)
    seed(home, [PROP_BROKEN_JSON], settings=None)
    (home / ".claude" / "settings.json").write_text(original)
    run(home, "apply", "p_broken", "--confirm")
    result = run(home, "current_regime_boundary")
    assert result["count"] == 1, f"AUTOREVERT not counted: {result}"
    assert result["ts"] is not None, "AUTOREVERT did not set ts"

def pin_regime_boundary_monotonic_across_mixed_mutations(home):
    """Two applies + a rollback → count=3, ts is the rollback's (latest).
    Validates that the regex catches all three line shapes and that the
    helper returns the most recent boundary, not the first."""
    import time
    p_a = json.loads(json.dumps(PROP_AUTO))
    p_a["id"] = "p_a"; p_a["patch"]["value"] = "Bash(a:*)"
    p_b = json.loads(json.dumps(PROP_AUTO))
    p_b["id"] = "p_b"; p_b["patch"]["value"] = "Bash(b:*)"
    seed(home, [p_a, p_b], settings={"permissions": {"allow": []}})
    run(home, "apply", "p_a")
    time.sleep(1.1)  # second-precision ts; force distinct values
    run(home, "apply", "p_b")
    time.sleep(1.1)
    run(home, "rollback", "p_a")
    result = run(home, "current_regime_boundary")
    assert result["count"] == 3, f"expected 3 mutations, got {result}"
    import re
    diary = (home / ".claude" / "diary.md").read_text()
    tss = re.findall(r"^- (\S+)  ", diary, re.MULTILINE)
    assert result["ts"] == tss[-1], \
        f"boundary ts is not the latest diary ts: helper={result['ts']} diary_last={tss[-1]}"

def pin_signals_from_current_regime_only(home):
    """End-to-end contract: pre-apply signals fall outside the window, post-apply
    signal falls inside. Mirrors the SKILL.md filter exactly:
    `window_lower <= autonomy_ts < review_start_ts`. Mechanism-agnostic — if
    we ever swap (4) for (3), this pin's assertion still holds."""
    import time
    seed(home, [PROP_AUTO], settings={"permissions": {"allow": []}})
    signals = home / ".claude" / "signals.jsonl"
    # Two pre-apply signals at fixed historical tss.
    signals.write_text(
        json.dumps({"autonomy_ts": "2020-01-01T00:00:00Z", "autonomy_event": "pre_a"}) + "\n" +
        json.dumps({"autonomy_ts": "2020-01-01T00:00:01Z", "autonomy_event": "pre_b"}) + "\n"
    )
    run(home, "apply", "p_auto")
    boundary = run(home, "current_regime_boundary")
    review_start_ts = "2099-12-31T23:59:59Z"  # well after any post-apply signal
    time.sleep(1.1)
    # One post-apply signal at a ts strictly greater than the boundary.
    from datetime import datetime, timezone, timedelta
    post_ts = (datetime.now(timezone.utc) + timedelta(seconds=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with signals.open("a") as f:
        f.write(json.dumps({"autonomy_ts": post_ts, "autonomy_event": "post"}) + "\n")
    rows = [json.loads(l) for l in signals.read_text().splitlines() if l.strip()]
    in_regime = [r for r in rows
                 if boundary["ts"] <= r["autonomy_ts"] < review_start_ts]
    events = [r["autonomy_event"] for r in in_regime]
    assert events == ["post"], \
        f"regime filter selected wrong rows. boundary={boundary['ts']!r} " \
        f"events_in={events} all_tss={[r['autonomy_ts'] for r in rows]}"


def pin_permissions_allow_reapply_is_skip(home):
    """Re-applying the same permissions.allow proposal is a no-op:
    settings.json byte-identical (no JSON reflow), result carries
    skipped:'already-present', diary line is SKIP[already-present].
    The latent bug counterpart caught — old code rewrote the file even when
    the value was already there, which would silently shift downstream tools
    that hash settings.json (e.g. caches, signing)."""
    seed(home, [PROP_AUTO], settings={"permissions": {"allow": []}})
    settings_path = home / ".claude" / "settings.json"
    run(home, "apply", "p_auto")
    after_first = settings_path.read_bytes()
    result = run(home, "apply", "p_auto")
    assert result.get("skipped") == "already-present", \
        f"reapply did not surface skip: {result}"
    after_second = settings_path.read_bytes()
    assert after_first == after_second, \
        f"reapply rewrote settings.json:\n  first ={after_first!r}\n  second={after_second!r}"
    diary = (home / ".claude" / "diary.md").read_text()
    assert "SKIP[already-present]" in diary, f"missing SKIP[already-present] in diary:\n{diary}"

def pin_reapply_does_not_advance_regime(home):
    """The regime boundary is the contract that ties SKIP-vs-APPLY to
    self-review's window. A no-op reapply must NOT bump count, otherwise
    the next review's window opens past signals it should still consider."""
    seed(home, [PROP_AUTO], settings={"permissions": {"allow": []}})
    run(home, "apply", "p_auto")
    after_first = run(home, "current_regime_boundary")
    assert after_first["count"] == 1
    run(home, "apply", "p_auto")  # no-op reapply
    after_second = run(home, "current_regime_boundary")
    assert after_second["count"] == 1, \
        f"reapply advanced the regime: {after_first} -> {after_second}"
    assert after_second["ts"] == after_first["ts"], \
        f"reapply changed the boundary ts: {after_first['ts']} -> {after_second['ts']}"

def _load_proposal_server_module():
    """Load proposal_server.py as an in-process module so guard pins can call
    `_apply_diary` / `_skip_diary` directly. These pins assert the guard fires
    on a wrong prefix — purely a function-level invariant, no file-system state
    to roundtrip — so in-process is the right discipline. The module's diary
    writes need a HOME, which the caller sets via env before importing."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("proposal_server_under_test", SERVER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

def pin_apply_diary_guard_rejects_wrong_prefix(home):
    """`_apply_diary` MUST raise on a SKIP-prefixed line. The naming
    convention (apply mutated, skip didn't) is enforceable only if the guard
    fires — without it, a future refactor could quietly route a no-op through
    _apply_diary and silently advance the regime. This pin protects the
    invariant itself, not just any one branch that uses it."""
    os.environ["HOME"] = str(home)
    mod = _load_proposal_server_module()
    try:
        mod._apply_diary("SKIP[dedup] p1: did nothing")
    except ValueError:
        pass  # expected
    else:
        raise AssertionError("_apply_diary accepted a SKIP-prefixed line")
    # And it MUST accept legitimate prefixes — guard isn't allowed to false-positive.
    for ok_line in (
        "APPLY[auto] p1: did a thing",
        "AUTOREVERT p1: thing failed",
        "ROLLBACK p1: restored",
    ):
        mod._apply_diary(ok_line)  # no exception expected

def pin_skip_diary_guard_rejects_wrong_prefix(home):
    """Symmetric meta-pin: `_skip_diary` MUST raise on an APPLY-prefixed line.
    Both halves of the guard need pinning — protecting only one direction
    leaves the other free to drift."""
    os.environ["HOME"] = str(home)
    mod = _load_proposal_server_module()
    for bad_line in (
        "APPLY[auto] p1: did a thing",
        "AUTOREVERT p1: thing failed",
        "ROLLBACK p1: restored",
    ):
        try:
            mod._skip_diary(bad_line)
        except ValueError:
            continue
        raise AssertionError(f"_skip_diary accepted a non-SKIP line: {bad_line!r}")
    mod._skip_diary("SKIP[dedup] p1: noop")  # no exception expected


def pin_fence_autorevert_on_marker_corruption(home):
    """The hard one. Direct learned_* paths can't corrupt markers (rejection is
    upstream of write). The only path that can is the generic old/new catch-all
    — anything classified as 'confirm' that happens to target a fenced file.
    The contract: if a write leaves a fenced file with corrupted markers, the
    applier auto-reverts. Otherwise installed fences are silently destructible
    by any 'confirm' patch, and future appends land in the wrong place."""
    _seed_claudemd_with_fence(home, [PROP_GENERIC_DROP_MARKER])
    before = (home / ".claude" / "CLAUDE.md").read_bytes()
    result = run(home, "apply", "p_marker_drop", "--confirm")
    assert result["ok"] is False and "auto_reverted" in result, \
        f"marker corruption not auto-reverted: {result}"
    assert (home / ".claude" / "CLAUDE.md").read_bytes() == before, \
        "auto-revert did not restore the original CLAUDE.md"
    diary = (home / ".claude" / "diary.md").read_text()
    assert "AUTOREVERT" in diary and "fence" in diary.lower(), \
        f"fence autorevert not recorded in diary: {diary!r}"


PINS = [
    pin_auto_roundtrip_byte_identical,
    pin_never_with_confirm_leaves_target_untouched,
    pin_all_never_paths_classify_never,
    pin_confirm_gated,
    pin_diary_grows_by_one_per_apply,
    pin_no_stray_files_after_roundtrip,
    pin_autorevert_on_broken_json,
    pin_rollback_errors_cleanly_when_proposal_missing,
    pin_accounting_surfaces_classify_never,
    pin_fence_append_auto_happy_path,
    pin_fence_append_low_evidence_gates_to_confirm,
    pin_fence_dedup_is_noop,
    pin_fence_edit_outside_rejected,
    pin_fence_edit_marker_in_new_string_rejected,
    pin_no_fence_returns_paste_block,
    pin_regime_boundary_empty_diary_returns_epoch,
    pin_regime_boundary_after_apply,
    pin_regime_boundary_skips_dedup_lines,
    pin_regime_boundary_counts_autorevert,
    pin_regime_boundary_monotonic_across_mixed_mutations,
    pin_signals_from_current_regime_only,
    pin_permissions_allow_reapply_is_skip,
    pin_reapply_does_not_advance_regime,
    pin_apply_diary_guard_rejects_wrong_prefix,
    pin_skip_diary_guard_rejects_wrong_prefix,
    pin_fence_autorevert_on_marker_corruption,
]


def main() -> int:
    failures: list[tuple[str, str]] = []
    for pin in PINS:
        with tempfile.TemporaryDirectory() as td:
            home = pathlib.Path(td)
            try:
                pin(home)
                print(f"PASS {pin.__name__}")
            except Exception:
                failures.append((pin.__name__, traceback.format_exc()))
                print(f"FAIL {pin.__name__}")
    if failures:
        print("\n--- failures ---")
        for name, tb in failures:
            print(f"\n### {name}\n{tb}")
        return 1
    print(f"\nall {len(PINS)} pins green")
    return 0

if __name__ == "__main__":
    sys.exit(main())
