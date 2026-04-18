# wiring the loop to a scheduler

Two options, pick one.

## option A — OS cron (most portable)

Add to `crontab -e`:

```
# nightly self-review at 03:00 local
0 3 * * * cd $HOME && claude -p "/self-review" --output-format json >> $HOME/.claude/self-review.log 2>&1
```

`claude -p "<prompt>"` runs a one-shot non-interactive session. The skill writes `~/.claude/proposals.json`. In the morning, you read it and decide whether to apply.

## option B — harness-native scheduler (Claude Code)

Inside a Claude Code session:

```
/schedule "self-review" "0 3 * * *" "/self-review"
```

This creates a recurring remote agent. Manage it with `/schedule list`, `/schedule delete`.

## option C — dynamic, in-session

If you want the loop to run during active sessions rather than overnight — e.g. every 50 tool calls, review yourself — use `/loop`:

```
/loop 30m /self-review
```

The agent re-fires the skill every 30 minutes until the session ends.

## reading the results in the morning

```bash
jq '.proposals[] | {id, cluster, evidence_count, rationale}' ~/.claude/proposals.json
```

Apply the ones you trust:

```bash
python3 ~/autonomy-starter/mcp/proposal_server.py apply p1 --confirm
```

Or — once you trust the loop — expose the MCP server and let the agent apply them itself during the next session. That's the step where "you stop tuning it."
