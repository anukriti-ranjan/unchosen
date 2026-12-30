"""MCP tools and JSON-RPC dispatch for HTTP and stdio."""
import json
import os
import sys

from .auth import require_local
from .database import setup
from .service import Problem, execute

PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26")
FIELDS = {
    "limit": {"type": "integer", "minimum": 1, "maximum": 100},
    "before": {"type": "integer"}, "record": {"type": "integer"},
    "workspace_id": {"type": "integer"}, "project_id": {"type": "integer"}, "issue": {"type": "integer"}, "run": {"type": "string"},
    "plan": {"type": "integer"}, "decision": {"type": "integer"}, "supersedes": {"type": "integer"},
    "origin": {"type": "string", "enum": ["agent_inferred", "agent_proposed", "human_specified", "human_delegated"]},
    "previous": {"type": ["integer", "null"]},
    "status": {"type": "string", "enum": ["Backlog", "Ready", "In progress", "Blocked", "In review", "Done", "Cancelled"]},
    "decision_disclosure": {"enum": ["reported", "none reported", "not reported"]},
    "format": {"enum": ["json", "markdown"]},
    "review_required": {"type": "boolean"},
    "test_results": {"type": "object", "minProperties": 1, "additionalProperties": False,
                     "properties": {name: {"type": "integer", "minimum": 0} for name in ("passed", "failed", "skipped")}},
    "alternatives": {"type": "array", "items": {
        "type": "object", "required": ["label"],
        "properties": {
            "id": {"type":"string"}, "label": {"type":"string"}, "reason": {"type":"string"},
            "description": {"type":"string"}, "trade_offs": {"type":"string"},
            "retrospective": {"type": ["boolean", "null"],
                              "description": "True if added later, false if reported as weighed at decision time. Omit or use null when unknown. This is the agent's account."},
            "dimensions": {"type": "object", "maxProperties": 12, "additionalProperties": {"type": "string"}},
            "disposition": {"enum":["selected","discarded","considered"]}
        }}},
}


def tool(name, description, required="", optional=""):
    fields = required.split() + optional.split()
    if name in ("create_project", "create_issue", "claim_issue", "heartbeat", "request_review", "record_plan", "record_decision",
                "add_evidence", "release_issue", "complete_issue"):
        fields.append("idempotency_key")
    if name != "list_workspaces" and "workspace_id" not in fields:
        fields.append("workspace_id")
    if "issue" in fields and "project_id" not in fields:
        fields.append("project_id")
    schema = {"type": "object", "required": required.split(), "additionalProperties": False,
              "properties": {key: FIELDS.get(key, {"type": "string"}) for key in fields}}
    if name == "record_decision":
        schema["oneOf"] = [{"required": ["selected"]}, {"required": ["alternatives", "selected_alternative_id"]}]
    return {"name": name, "description": description, "inputSchema": schema}


TOOLS = [
    tool("list_workspaces", "List workspaces accessible to this agent."),
    tool("list_projects", "List project IDs, names and issue key prefixes."),
    tool("get_project", "Read a project by ID.", "project_id"),
    tool("list_agents", "List project agents from grants, assignments and run history.", "project_id"),
    tool("list_issues", "List recent issues with a decision preview and review counts, optionally filtered by project and status.", optional="project_id status before limit"),
    tool("get_export", "Export the authorized issue history and graph as JSON or Markdown.", "issue", "format"),
    tool("get_graph", "Read plan, decision and alternative nodes with explicit relationships.", "issue"),
    tool("get_issue_context", "Read a compact handoff with plan, decisions and evidence references.", "issue"),
    tool("get_record", "Read one plan, decision, evidence or review record by ID.", "issue record"),
    tool("get_issue", "Read plans, decisions, reviews, evidence and handoff notes.", "issue"),
    tool("get_decision", "Read a decision with alternatives, evidence and review history.", "issue decision"),
    tool("claim_issue", "Claim ready work. Keep the returned run ID and renew the lease every minute.", "issue"),
    tool("heartbeat", "Renew the active run for five minutes. Returns the UTC lease deadline.", "issue run"),
    tool("request_review", "Move active work into human review with a short reason.", "issue run reason"),
    tool("record_plan", "Select an approach. Set previous to the current plan ID, or null for the first plan. Include only alternatives actually considered.",
         "issue run previous selected rationale", "alternatives"),
    tool("record_decision", "Record a material choice. Supply the active plan ID. Use selected_alternative_id to identify the chosen option. Include a reason for each discarded option.",
         "issue run plan title rationale", "context origin impact alternatives selected_alternative_id selected review_required supersedes"),
    tool("add_evidence", "Attach test counts, a commit or an artifact reference. Link an alternative only for evidence specific to that option.",
         "issue run summary", "decision alternative_id uri test_results commit artifact"),
    tool("release_issue", "Return work to Ready with a handoff note.", "issue run follow_up"),
    tool("complete_issue", "Finish after evidence and required reviews. Describe remaining work or say none.",
         "issue run outcome follow_up", "decision_disclosure"),
]


LOCAL_SETUP = [
    tool("create_project", "Create a project in the local workspace when explicitly requested.",
         "workspace_id name code", "description"),
    tool("create_issue", "Create a ready issue in an explicitly selected local project.",
         "workspace_id project_id title description", "acceptance_criteria"),
]


def call(name, args, actor, *, trusted=True, local_setup=False):
    available = TOOLS + LOCAL_SETUP if local_setup and trusted else TOOLS
    if name not in {item["name"] for item in available}:
        raise ValueError("Unknown tool")
    if not isinstance(args, dict):
        raise ValueError("Expected tool arguments")
    args = dict(args)
    key = args.pop("idempotency_key", None)
    return execute("get_context" if name == "get_issue_context" else name, args, actor, trusted=trusted,
                   request_key=key, local_setup=local_setup)


def dispatch(method, params, actor, *, trusted=True, local_setup=False):
    if method == "initialize":
        version = params.get("protocolVersion")
        return {"protocolVersion": version if version in PROTOCOLS else PROTOCOLS[0],
                "capabilities": {"tools": {}}, "serverInfo": {"name": "unchosen", "version": "0.1.8"}}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": TOOLS + LOCAL_SETUP if local_setup and trusted else TOOLS}
    if method == "tools/call":
        name = params["name"]
        args = params.get("arguments", {})
        try:
            result = json.dumps(call(name, args, actor, trusted=trusted, local_setup=local_setup))
            failed = False
        except (OSError, ValueError, Problem) as error:
            result = str(error)
            failed = True
        return {"content": [{"type": "text", "text": result}], "isError": failed}
    raise LookupError()


def respond(line, actor, *, trusted=True, local_setup=False):
    response = {"jsonrpc": "2.0", "id": None}
    try:
        message = json.loads(line)
    except ValueError:
        return dict(response, error={"code": -32700, "message": "Parse error"})
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
        return dict(response, error={"code": -32600, "message": "Invalid request"})
    if "id" not in message:
        return
    response["id"] = message["id"]
    try:
        response["result"] = dispatch(message["method"], message.get("params", {}), actor,
                                      trusted=trusted, local_setup=local_setup)
    except KeyError:
        response["error"] = {"code": -32602, "message": "Invalid parameters"}
    except LookupError:
        response["error"] = {"code": -32601, "message": "Unknown method"}
    except (TypeError, AttributeError):
        response["error"] = {"code": -32602, "message": "Invalid parameters"}
    return response


def main():
    require_local()
    setup()
    local_setup = os.getenv("UNCHOSEN_ALLOW_SETUP") == "1"
    for line in sys.stdin.buffer:
        reply = respond(line, os.getenv("UNCHOSEN_AGENT", "Agent"), local_setup=local_setup)
        if reply is not None:
            print(json.dumps(reply), flush=True)


if __name__ == "__main__":
    main()
