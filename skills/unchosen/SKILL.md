---
name: unchosen
description: Set up Unchosen, resume a tracked issue, review an agent's decisions, or hand off work. Use for Unchosen issue keys such as UNC-24 and requests to check feedback or explain a recorded choice. For standalone Markdown records use unchosen-decision-record.
---

# Work with Unchosen

Help the developer see what changed, why it matters and where they can intervene. Carry forward decisions that still apply. A new session should be able to pick up the work using the issue key. If the developer wants a record in their repository without a server, use `unchosen-decision-record` instead.

## Start with the existing connection

Look for Unchosen MCP tools, including host-prefixed names such as `mcp_unchosen_list_workspaces`. Use the connected tools directly. A configured REST connection also works. Prefer the host's existing identity and data directory. Never put credentials in records or responses. If the task is unrelated to Unchosen, leave the tracker alone.

- **“What did the last agent decide?”** Read the issue context and relevant decisions. Report the selected option, the trade-off and any open feedback. Keep inspection read-only.
- **“Continue INV-1.”** Resolve the project and issue, read the handoff, then claim the work if it is Ready. Continue an active run only if it is yours and you have its run ID.
- **“Set up Unchosen for this project.”** Reuse a working connection and matching project. Follow the setup section below only for missing pieces.

Use `list_workspaces`, then `list_projects` in the selected workspace. Match the issue key prefix to the project code. Use `list_issues` in that project and match the full key. Page with `before` using the last ID if needed. The returned numeric `id` is the issue ID. The number in the key is local to the project. If a key is ambiguous, ask which project the developer means.

## Use the handoff before editing

Call `get_issue_context` with `workspace_id`, `project_id` and `issue`. Check the plan, acceptance criteria, blockers, latest and previous runs, follow-up and evidence. Start with its five most relevant decisions. Use `get_decision` for the full rationale, alternatives and reviews, or `get_record` for specific evidence. Read `get_issue` when you need older history.

Identify the constraints that matter to the next change. For example, an importer processes rows in file order and rejects conflicting revisions. A preview should preserve both behaviors. Check the code and tests before relying on the record. Reuse the current plan if it fits. If a choice changes, explain why and link the earlier decision using `supersedes`.

For authorized work, call `claim_issue` and retain the returned `run`. Include all three scope IDs and the run ID on agent writes. Renew with `heartbeat` every minute, including during long tools. Claims expire after five minutes. If a lease expires or another worker owns the issue, reread the issue before acting. Use distinct identities and separate issues for parallel work.

## Record choices while they matter

**Would the next developer risk changing behavior, breaking a constraint or repeating an investigation without this information?** Record that choice when it arises. Skip routine edits. Record explicit engineering decisions and observable evidence. Leave private reasoning, secrets and invented alternatives out.

1. Use `record_plan` with `selected`, `rationale` and `previous` (null for the first plan, otherwise the latest plan ID). Revise only when the approach changes.
2. Use `record_decision` with the active `plan`, a specific `title`, `rationale` and the selected option. Include context, impact and origin when known. Origin can be `human_specified`, `human_delegated`, `agent_inferred` or `agent_proposed`.
3. For one reported option use `selected`. For multiple options use `alternatives` with distinct string IDs and `selected_alternative_id`. Use `considered` for an open option and `discarded` with a reason for a rejected one. Use matching `dimensions` keys for comparable observations.
4. For each alternative, set `retrospective: false` only if you actually weighed it before making the choice. Use `true` for an option raised later. Omit the flag when the timing is unknown, especially when inheriting someone else's work. Record the decision before editing when possible. A timestamp dates the report.

For example, add the scope and run IDs to this decision body and substitute the actual plan ID.

```json
{
  "plan": 79,
  "title": "How should preview handle repeated item IDs?",
  "impact": "Preview must match import without writing to the database.",
  "rationale": "Later rows must see the effects of earlier rows in the same file.",
  "selected_alternative_id": "pending",
  "alternatives": [
    {"id": "pending", "label": "Track pending rows in memory", "disposition": "selected"},
    {"id": "rollback", "label": "Run import and roll back", "disposition": "discarded", "retrospective": false,
     "reason": "This would still acquire a write lock."}
  ]
}
```

## Review and finish

Set `review_required: true` when approval is needed. Use `request_review` with a reason to ask for review and pause before acting outside delegated authority. Check `get_decision` for feedback at checkpoints and before completion. Resolve requested changes and wait for required approval or waiver. A developer can inspect the decision graph and give feedback while the run is active.

Use `add_evidence` with a summary and the relevant decision ID. Include observed `test_results` counts, a `commit`, an `artifact` or an HTTP(S) `uri` where available. Use `alternative_id` only for results specific to that option.

- **Handoff** — Use `release_issue` with a `follow_up` that names the next action, the code location, relevant decision IDs and any blocker. Give the successor the issue key and code revision.
- **Completion** — Reread the issue. After evidence and review gates, use `complete_issue` with `outcome` and `follow_up` (use “None” if empty). If you explicitly found no material choices, set `decision_disclosure` to `none reported`.

Use a distinct `idempotency_key` per write, or `Idempotency-Key` for REST. Retry only the same operation and arguments with the same key. When the result is uncertain, inspect the issue first.

## One-time setup when requested

If the connection already works, skip installation. If tools are missing, check the client's existing server configuration and whether `unchosen-mcp` is installed. A connection failure alone is a reason to diagnose the existing configuration before creating a new database.

For a requested local install, use Python 3.12 or 3.13 and an existing Unchosen checkout, or clone `https://github.com/anukriti-ranjan/unchosen.git` into a separate directory. Create a dedicated virtual environment and run its Python with `-m pip install .` from that checkout. Keep the code project separate. Use the existing absolute `UNCHOSEN_DATA` path if known. For a fresh installation use the Unchosen checkout's `.unchosen` directory.

Configure the host's stdio MCP server with the absolute path to the virtual environment's `unchosen-mcp`, the shared `UNCHOSEN_DATA` and a distinct stable `UNCHOSEN_AGENT` for each worker. For Codex, use `codex mcp get unchosen` to check for a registration. If absent, use `codex mcp add unchosen --env UNCHOSEN_AGENT=Codex --env UNCHOSEN_DATA=/absolute/data/path -- /absolute/venv/bin/unchosen-mcp` with actual paths. For Hermes, use its `mcp_servers` configuration with `command`, `args: []` and `env`. Preserve other configured servers.

For an explicitly requested project creation on trusted local stdio, the administrator can enable `UNCHOSEN_ALLOW_SETUP=1` for an unrestricted agent in workspace 1. Use `create_project` with `workspace_id`, `name` and a unique letter-prefixed `code` of up to ten letters or digits. Use its returned `id` as `project_id` for `create_issue` with a title and description. If setup tools are unavailable, use the web app's Projects and New issue controls with administrator access. Check existing projects and issues before creating either.

Verify with `list_workspaces` and `list_projects`. If the client needs a fresh session to load tools, say so. For the web view reuse the running app or run `unchosen` with the same data path and report the printed URL. Give the developer the project or issue key and a concrete next prompt, such as “Continue INV-1 and show me any choices that need review.”

## REST equivalents

Use `GET /v1/workspaces` first. Replace the `/v1` prefix in the following paths with `/v1/workspaces/{workspace_id}`. Use `GET /v1/projects` and `GET /v1/projects/{project_id}/issues?status=Ready` for discovery. For a specific issue, start with `/v1/projects/{project_id}/issues/{issue}`. Read `/context` for a bounded handoff or append `/records/{record}` or `/decisions/{decision}` for detail. POST to `/request-review`, `/claim`, `/heartbeat`, `/plans`, `/decisions`, `/evidence`, `/complete` or `/release` with the corresponding tool arguments as JSON, omitting IDs already in the path. In local mode send `Authorization: Bearer <token>` with the token issued for this agent. In proxy mode use the gateway's agent credentials.
