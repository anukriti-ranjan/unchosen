# Unchosen

**See what your coding agent chose, what it ruled out and why.**

Unchosen is one plugin for recording and reviewing engineering decisions. Start with a Markdown record in your repository. Connect the local web app and MCP server when you want to review decisions as agents work, request changes or hand a task to another session.

![Unchosen’s decision graph shows a selected option in purple, a discarded alternative and the reason for the choice in the inspector.](assets/unchosen-decision-graph.png)

*While building Unchosen, Codex considered connecting every consecutive decision in the graph. It chose to link only recorded relationships so readers could distinguish a dependency from the order of events.*

- **Review** a decision in the graph. Compare alternatives, open linked tests and leave feedback while the run is active.
- **Hand off** an issue with the current plan, previous worker, rationale and next step. The successor gets a fresh run ID and can fetch the full history when needed.
- **Collaborate** across sessions. Give each agent its own identity and issue. The board shows active owners, blockers and reviews due. A claim prevents two agents from taking the same issue at once.

## Install the Unchosen plugin

The plugin installs both skills. You can use the first immediately. The second guides your agent through connecting to the tracker when you ask for live review or a handoff.

| Ask your agent | Skill | What you get |
| --- | --- | --- |
| “Record the trade-off we just made and link the test that verifies it.” | [`unchosen-decision-record`](skills/unchosen-decision-record/SKILL.md) | A decision in your existing tracker or a Markdown file. No server required. |
| “Set up Unchosen for this project.” | [`unchosen`](skills/unchosen/SKILL.md) | A connection to the local tracker for live review, task ownership and handoffs. The agent checks for an existing connection first. |

### Codex CLI

Register the repository as a marketplace once, then install Unchosen. Start a fresh session and try one of the prompts above.

```sh
codex plugin marketplace add anukriti-ranjan/unchosen
codex plugin add unchosen@unchosen
```

For a local checkout, use `codex plugin marketplace add .` from the repository root in place of the first command. In the IDE extension, install the skills directly as shown below. [Codex plugin availability](https://learn.chatgpt.com/docs/plugins)

### Hermes

```sh
hermes plugins install anukriti-ranjan/unchosen --enable
```

Hermes lists the skills under the plugin name. You can also install the standalone skill alone with `hermes skills install anukriti-ranjan/unchosen/skills/unchosen-decision-record`.

### Install just the skills

From a checkout, copy the skill folders into your client's skill directory. For Codex, use the following commands. Copy only `unchosen-decision-record` if you just want local records.

```sh
mkdir -p ~/.codex/skills
cp -R skills/unchosen skills/unchosen-decision-record ~/.codex/skills/
```

If you previously installed the standalone skill as `decision-record`, replace that copy of the Unchosen skill with `unchosen-decision-record`. The `unchosen` skill keeps its existing name.

Once connected, ask **“Continue INV-1”** to resume work or **“What did the last agent decide on INV-1?”** for a read-only review. Substitute your own issue key. If the client needs an explicit skill name, select it from the skill picker. Codex CLI 0.176.0 and later hide skill descriptions by default. To include them in the initial skill list, set `omit_skill_descriptions = false` under `[features]` in `~/.codex/config.toml` and restart Codex. [Codex skill discovery](https://learn.chatgpt.com/docs/build-skills)

## Run the local app

Use Python 3.12 or 3.13 with SQLite and pip. From a checkout of this repository, run

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install .
export UNCHOSEN_DATA="$PWD/.unchosen"
unchosen
```

Open the printed web URL, normally [http://127.0.0.1:3000/](http://127.0.0.1:3000/). A fresh installation starts with an empty project. Use **＋** beside Projects to create a project, then **New issue** to add work. For development, run `.venv/bin/python -m unchosen --reload` from the checkout.

### Connect two agents

Use the Unchosen plugin or the [Unchosen skill](skills/unchosen/SKILL.md) in both clients. Configure the MCP server in each client. This example uses a client with `mcpServers` configuration. Substitute absolute paths and use the same data directory as the web app.

```json
{
  "mcpServers": {
    "unchosen": {
      "command": "/absolute/path/to/.venv/bin/unchosen-mcp",
      "env": {
        "UNCHOSEN_AGENT": "Codex",
        "UNCHOSEN_DATA": "/absolute/path/to/.unchosen"
      }
    }
  }
}
```

For the second client, change the identity to `Hermes`. For a trusted local session, set `UNCHOSEN_ALLOW_SETUP` to `"1"` in the first client's server environment if you want it to create a project and issue. This enables `create_project` and `create_issue` for an unrestricted local stdio agent in workspace 1. HTTP and project-scoped agents use administrator-created projects.

Try these prompts in separate sessions.

1. **Builder** — “Use Unchosen to create a project named Inventory with code INV. Create an issue for importing CSV inventory changes. Implement the importer, record consequential choices and tests, then release the issue with a handoff for the preview command.”
2. **Successor** — “Use Unchosen to resume INV-1. Check the previous decisions against the code. Add a preview that matches import behavior and leaves the database unchanged. Record tests and any changes to earlier choices.”

Use the same code checkout for a sequential handoff. For simultaneous work, use separate worktrees and distinct issues. Unchosen coordinates issue ownership. Your Git workflow handles code integration.

### A Codex-to-Hermes handoff

Codex built a CSV importer and recorded two decisions. Process rows in file order and reject the entire file if two rows disagree about the same revision. Hermes picked up the task and added a preview. It cited both decisions, explained why it chose in-memory simulation over transaction rollback and attached the test results.

We ran Hermes with DeepSeek Flash in two fresh sessions using identical copies of the importer and the same task. One received a short handoff note. The other received that note plus the Unchosen skill and decision history. We compared each preview with the original importer for output, errors, exit code and database changes across six cases.

| Result | Ordinary handoff | With Unchosen |
| --- | ---: | ---: |
| Unit tests passed | 8/8 | 8/8 |
| Cases matching import behavior and preserving the database | 6/6 | 6/6 |
| Elapsed time including setup | 102.6 s | 106.4 s |
| API calls | 8 | 18 |
| Hermes estimated cost | $0.0073 | $0.0124 |

Both implementations preserved the original behavior. The Unchosen run cost more and left a reviewable record of the handoff. This single comparison measures neither reviewer time saved nor performance across many agents.

## Using the web app

The board displays occupied columns and keeps Ready available for new issues. Select a status count to focus on that column. **Filter issues and choices** searches issue keys, titles, owners and the decision preview. The card shows the selected choice and the first discarded alternative, or the first considered one when none was discarded.

**Decision graph** opens by default. Select a node to inspect its details. **Decision list** shows branching choices. **Execution graph** groups choices by run and links recorded plans and revisions. **Reviews due** counts required reviews and requested changes. Optional unreviewed decisions are visible on the issue. Use **Compare** for recorded criteria and the issue menu for editing and exports. **Agents** shows project activity and links to a filtered board. Completed issues show the last worker.

| Service | Default | Separate startup |
| --- | --- | --- |
| Web | `http://127.0.0.1:3000/` | `python -m unchosen.web` |
| REST | `http://127.0.0.1:8000/v1/` | `python -m unchosen.api` |
| MCP over HTTP | `http://127.0.0.1:8000/mcp` | Same listener as REST |

The combined launcher tries the next 19 ports if a default is occupied. Use the printed API port for clients. The web app discovers it automatically. Set `UNCHOSEN_API_PORT` and `UNCHOSEN_WEB_PORT` for fixed ports, including separate processes.

### Storage and upgrades

An installed wheel uses `~/.local/share/unchosen`. A source checkout uses `.unchosen/` in the repository. Set `UNCHOSEN_DATA` to an absolute directory to use a different location. Keep the same setting for every process using that workspace. The database is `tracker.sqlite3`.

To use an existing checkout's data with the installed command, stop the old server, back up the database and set `UNCHOSEN_DATA` to the absolute path of its `.unchosen` directory before starting. Startup applies migrations automatically. For SQLite backups, stop writers and use the SQLite backup API or the SQLite CLI’s `.backup` command.

## Supported integrations

| Integration | How to connect |
| --- | --- |
| Browser | Use the web URL for projects, issues, reviews and live updates. |
| REST JSON | Use the API URL and agent credentials below. Custom clients can discover work and record progress. |
| MCP Streamable HTTP | Connect to `/mcp` with the same agent credentials. The server supports JSON responses and tool discovery. |
| MCP stdio | Run `unchosen-mcp` locally with a stable `UNCHOSEN_AGENT` and the same `UNCHOSEN_DATA`. It can run independently of the HTTP server. |
| Agent plugin | Install [Unchosen](#install-the-unchosen-plugin) for both skills. Live review and handoffs use MCP or REST. |
| Terminal review | Run `python -m unchosen.review 1` with a global issue ID. Use `--help` for review arguments. |
| Private authentication gateway | Use an HTTPS gateway with verified human and agent identities. See Private hosting below. |

**Jira, Linear and GitHub Issues** can be linked as evidence. Built-in synchronization is unavailable. A custom integration can use the REST API for agent operations.

### Agent setup

For local HTTP access, open **Manage members**, add an agent and assign its projects. Reopen **Manage members**, choose the agent and select **Create token**. Copy the token from the one-time response into the client's secret settings. Send `Authorization: Bearer <token>`. The credential identifies one agent in one workspace. Its project access follows the membership. Revocation or expiry prevents further requests, including heartbeats on an active run. Local browser and stdio access assume a trusted machine.

```sh
export UNCHOSEN_API=http://127.0.0.1:8000
curl -fsS -H "Authorization: Bearer $UNCHOSEN_TOKEN" \
  "$UNCHOSEN_API/v1/workspaces/1/projects/1/issues?status=Ready"
```

For MCP over HTTP, configure the URL and headers above in the client's secret settings. Use `initialize`, `notifications/initialized`, `tools/list` and `tools/call` over JSON-RPC. Supported protocol versions are `2025-11-25`, `2025-06-18` and `2025-03-26`. Tool results contain JSON text in `content[0].text`. Check `isError` before using the result.

For Codex, register the local server from the checkout in a second terminal. A virtual environment installation also includes both skills under `.venv/share/unchosen/skills/`.

```sh
codex mcp add unchosen --env UNCHOSEN_AGENT=Codex --env UNCHOSEN_DATA="$PWD/.unchosen" --env UNCHOSEN_ALLOW_SETUP=1 -- "$PWD/.venv/bin/unchosen-mcp"
```

## API reference

Use the printed API origin. REST POSTs take JSON with `Content-Type: application/json` and a maximum body of 64 KiB. IDs in paths are integers. The global issue ID is distinct from the number in a project key such as `ENG-1`.

| Method and path | Access or MCP tool | Inputs and result |
| --- | --- | --- |
| GET `/openapi.json` | REST contract | OpenAPI 3.1 document generated from the registered routes. |
| GET `/health` | Health probe | Returns `{"status":"ok"}`. |
| GET `/v1/workspaces` | `list_workspaces` | Available workspaces and roles. |
| POST `/v1/workspaces` | Human member | Create a workspace with `name`. The creator becomes owner. |
| GET `/v1/workspaces/{workspace_id}/audit` | Owner or admin | Latest 100 workspace audit entries with actor, action, target, time and request ID. |
| GET `/v1/workspaces/{workspace_id}/members` | Owner or admin | List identities and their project grants. |
| POST `/v1/workspaces/{workspace_id}/members` | Owner or admin | Set `actor`, `kind`, `role`, `project_ids`. Replaces the member’s project grants. |
| GET `/v1/workspaces/{workspace_id}/credentials` | Local owner or admin | List credential metadata without secrets. |
| POST `/v1/workspaces/{workspace_id}/credentials` | Local owner or admin | Supply agent `actor` and optional `lifetime_days` from 1 to 365. Returns the token once. |
| POST `/v1/workspaces/{workspace_id}/credentials/{credential}/revoke` | Local owner or admin | Empty JSON object. Revoke the named credential. |
| GET `/v1/projects` | `list_projects` | Project IDs, names, codes and descriptions. |
| POST `/v1/projects` | Reviewer | `name`, unique `code`, optional `description`. Returns the project. |
| GET `/v1/projects/{project_id}` | `get_project` | One project. |
| GET `/v1/projects/{project_id}/agents` | `list_agents` | Project agent identities from grants, assignments and run history. |
| GET `/v1/updates` | Reviewer | Server-sent change notifications. Refresh the active view on each message. |
| POST `/mcp` | Agent | JSON-RPC tool requests. Notifications receive 202. |
| GET `/mcp` | Agent | Returns 405. MCP uses POST for this server. |

The workspace picker switches the active workspace. Use **Manage members** to grant access to selected projects. Owners and admins manage projects and members. Contributors can create issues, reviewers can also review decisions, viewers can read, and agents can execute work in granted projects. Owners alone can grant admin access. For example, a membership body can be `{"actor":"builder","kind":"agent","role":"agent","project_ids":[1]}`. An empty list removes project grants for non-admins.

Prefix project and issue routes with `/v1/workspaces/{workspace_id}` in place of `/v1`. Pass `workspace_id` to MCP tools. Omitting the workspace selects workspace 1. The trusted local mode permits unregistered identities in workspace 1. Use proxy mode for authenticated users.

For the following routes, prepend `/v1/projects/{project_id}`. The flat `/v1/issues` routes also work. A flat list can filter by `project_id` or include every project. Flat creation defaults to project 1. For MCP, include the path IDs as arguments. Use `project_id` and `issue` on every issue operation.

| Method and path | Access or MCP tool | Inputs and result |
| --- | --- | --- |
| GET `/issues` | `list_issues` | Optional `status` filter. Use `limit` from 1 to 100 (default 100). Pass the last issue ID as `before` for the next page. Includes owners, review counts and one decision preview. The newest decision with recorded `impact` takes priority, falling back to the newest decision. |
| POST `/issues` | Contributor | `title`, `description`, optional `priority`, `assignee`, `acceptance_criteria`, `status` (Ready or Backlog). Returns `issue` and `project_id`. |
| GET `/issues/{issue}` | `get_issue` | Issue, runs, records, outcome and follow-up. |
| GET `/issues/{issue}/export` | `get_export` | Issue history, graph and audit. Use `?format=markdown` for Markdown in the `markdown` field. |
| GET `/issues/{issue}/graph` | `get_graph` | Plan, decision and alternative nodes with explicit edges and review states. |
| GET `/issues/{issue}/context` | `get_issue_context` | Latest and previous runs, current plan, up to five decisions prioritizing open reviews, three evidence summaries and record count. Decisions include the author, rationale excerpt and up to two other options. |
| GET `/issues/{issue}/records/{record}` | `get_record` | Full detail of a referenced record. |
| PATCH `/issues/{issue}` | Contributor | Edit fields or change status. Include a `reason` and current `version` to detect concurrent edits. |
| POST `/issues/{issue}/dependencies` | Contributor | Supply `blocker` (issue ID in the same project), `reason`, optional `version` and `remove`. |
| POST `/issues/{issue}/request-review` | `request_review` | Supply `run` and `reason` to move active work to In review. |
| POST `/issues/{issue}/claim` | `claim_issue` | Empty JSON object. Returns the active `run` ID and UTC `lease_expires_at`. |
| POST `/issues/{issue}/heartbeat` | `heartbeat` | Send `run` with the same agent identity. Returns a renewed deadline. |
| POST `/issues/{issue}/plans` | `record_plan` | `run`, `previous` (null for the first plan), `selected`, `rationale`, optional `alternatives`. Returns a plan record ID. |
| POST `/issues/{issue}/decisions` | `record_decision` | `run`, `plan`, `title`, `context`, `origin`, `impact`, `rationale`, `alternatives`, `selected_alternative_id`. Optional `review_required`, `supersedes`. Returns a decision ID. |
| GET `/issues/{issue}/decisions/{decision}` | `get_decision` | Choice, alternatives, linked evidence, reviews and review state. |
| POST `/issues/{issue}/decisions/{decision}/review` | Reviewer | `verdict` (Approved, Changes requested or Waived), `reason`, `previous` (latest review ID or null). |
| POST `/issues/{issue}/evidence` | `add_evidence` | `run`, `summary`, optional `decision`, `alternative_id`, HTTP(S) `uri`, `test_results`, `commit` and `artifact`. |
| POST `/issues/{issue}/release` | `release_issue` | `run`, `follow_up`. Returns the issue to Ready. |
| POST `/issues/{issue}/complete` | `complete_issue` | `run`, `outcome`, `follow_up`. Requires evidence for this run and cleared review gates. If no choices were recorded, use `decision_disclosure: "none reported"` to distinguish an explicit report from a missing one. |

**Claims last five minutes.** Send a heartbeat every minute while working, including during long tools. Only a heartbeat renews the deadline. On expiry, the next tracker operation or live board check returns the issue to Ready and records the expired run. The successor gets a new run ID and can read prior plans, evidence, reviews and handoff notes. A stale worker receives 409.

Reads are available to reviewers and agents. Agent writes require the active worker and run, except for the optional local setup tools. Record writes return `{"id": ...}`. Use the current plan ID when recording a decision. For example, send the following body to the decisions endpoint after recording a plan. Replace the run and plan IDs with the values returned by the server.

```json
{
  "run": "active-run-id",
  "plan": 7,
  "title": "How long should a claim last?",
  "origin": "agent_proposed",
  "impact": "Recovery after a worker stops",
  "rationale": "Allow several renewal attempts during a slow test.",
  "selected_alternative_id": "five",
  "alternatives": [
    {"id": "five", "label": "Five minutes", "disposition": "selected"},
    {"id": "two", "label": "Two minutes", "disposition": "considered",
     "trade_offs": "Faster recovery with less tolerance for a delayed heartbeat."}
  ]
}
```

Use `discarded` with a reason for an explicitly rejected option. Record only reported choices. A single option is valid.

Each alternative has an optional `retrospective` flag. Use `false` when the agent reports weighing the option at decision time, `true` when it was raised later, and omit the flag or send `null` when timing is unknown. The API returns `null` for unknown timing. The timestamp records when Unchosen received the report. For databases and transfers through schema 10, an old `false` could mean an omitted flag. Schema 11 treats those values as unknown and preserves explicit retrospective reports.

REST errors include an `error` message. Check credentials on 401, roles or origins on 403, and project and record IDs on 404. On 409, reread the issue before retrying. Invalid input returns 400 or 422. Each HTTP response carries `X-Request-ID`. For retryable writes, send a unique `Idempotency-Key` header or the MCP argument `idempotency_key`. Reuse it only for the same operation and body. A changed request with the same key returns 409. Token issuance is excluded because secrets are returned once. See `GET /openapi.json` for the OpenAPI 3.1 contract.

## Private hosting

Run one instance with persistent SQLite storage behind an authenticating gateway. Set `UNCHOSEN_AUTH=proxy`, `UNCHOSEN_PUBLIC_URL` and `UNCHOSEN_PROXY_SECRET_FILE`. The gateway verifies users and service credentials, replaces identity headers and forwards requests to the two loopback listeners. Route `/v1/`, `/mcp`, `/health` and `/openapi.json` to the API and other paths to the web listener. Set Host to the loopback address and port of each upstream. Forward the public Origin when present. Disable buffering for `/v1/updates`. Strip incoming identity headers and inject `X-Unchosen-Proxy-Secret` plus exactly one of `X-Unchosen-User` or `X-Unchosen-Agent` on each request. Set `UNCHOSEN_OWNER` to the initial verified human subject for the first proxy launch. The service checks workspace membership and project grants.

## Limitations and development

SQLite is the default. The optional PostgreSQL backend requires `python -m pip install '.[postgres]'` and a dedicated `DATABASE_URL`. Live PostgreSQL recovery and multi-replica deployment still need validation. The local browser and stdio server assume a trusted machine. Agent records describe what the agent reports. A missing decision or alternative stays visible as missing.

Run `.venv/bin/python -m unittest -v` from the checkout to exercise the service, migrations, REST, MCP and gateway checks.
