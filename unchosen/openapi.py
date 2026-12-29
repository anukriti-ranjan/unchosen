"""OpenAPI description derived from the registered routes and MCP input schemas."""
import re

from . import mcp

HUMAN_INPUTS = {
    "create_workspace": ("name", ""),
    "set_member": ("actor kind role", "project_ids"),
    "issue_credential": ("actor", "lifetime_days"),
    "revoke_credential": ("", ""),
    "create_project": ("name code", "description"),
    "create_issue": ("title description", "priority assignee acceptance_criteria status"),
    "update_issue": ("reason", "title description priority assignee acceptance_criteria status version"),
    "dependency": ("blocker reason", "remove version"),
    "review": ("verdict reason", "previous"),
}
FIELDS = {
    **mcp.FIELDS,
    "version": {"type": "integer", "minimum": 1},
    "blocker": {"type": "integer", "minimum": 1},
    "remove": {"type": "boolean"},
    "project_ids": {"type": "array", "items": {"type": "integer"}},
    "lifetime_days": {"type": ["integer", "null"], "minimum": 1, "maximum": 365},
    "priority": {"enum": ["Low", "Normal", "High", "Urgent"]},
    "verdict": {"enum": ["Approved", "Changes requested", "Waived"]},
    "kind": {"enum": ["agent", "human"]},
    "role": {"enum": ["admin", "reviewer", "contributor", "viewer", "agent"]},
}


def body_schema(action, path_fields):
    if action in HUMAN_INPUTS:
        required, optional = HUMAN_INPUTS[action]
        names = required.split() + optional.split()
        schema = {"type": "object", "required": required.split(),
                  "properties": {name: FIELDS.get(name, {"type": "string"}) for name in names}}
    else:
        tool = next(t for t in mcp.TOOLS if t["name"] == action)
        schema = tool["inputSchema"]
    omitted = {*path_fields, "idempotency_key"}
    properties = {k: v for k, v in schema["properties"].items() if k not in omitted}
    required = [key for key in schema["required"] if key not in omitted]
    result = {"type": "object", "properties": properties, "required": required}
    if "oneOf" in schema:
        result["oneOf"] = schema["oneOf"]
    return result


def document(routes):
    paths = {}
    for index, (method, path, action) in enumerate(routes):
        names = re.findall(r"{(\w+)}", path)
        params = [{"name": name, "in": "path", "required": True, "schema": {"type": "integer", "minimum": 1}}
                  for name in names]
        operation = {"operationId": f"{action}_{index}", "summary": action.replace("_", " ").capitalize(),
                     "parameters": params, "responses": {
                         "200": {"description": "Success", "content": {"application/json": {
                             "schema": {"type": "array", "items": {"type": "object"}} if action.startswith("list_")
                             else {"type": "object"}}}},
                         "default": {"description": "Request failed", "content": {"application/json": {
                             "schema": {"type": "object", "properties": {"error": {"type": "string"}}}}}}}}
        if action == "list_issues":
            params.extend({"name": field, "in": "query", "schema": FIELDS[field]}
                          for field in ("status", "project_id", "limit", "before") if field not in names)
        if action == "get_export":
            params.append({"name": "format", "in": "query", "schema": FIELDS["format"]})
        if method != "GET":
            operation["requestBody"] = {"required": True, "content": {"application/json": {
                "schema": body_schema(action, names)}}}
            if action != "issue_credential":
                params.append({"name": "Idempotency-Key", "in": "header", "schema": {"type": "string", "maxLength": 128}})
        if method != "GET" and action not in HUMAN_INPUTS:
            operation["security"] = [{"AgentToken": []}]
        paths.setdefault(path, {})[method.lower()] = operation
    paths["/health"] = {"get": {"security": [], "responses": {"200": {"description": "Healthy"}}}}
    paths["/v1/updates"] = {"get": {"responses": {"200": {"description": "Scoped change notifications",
                       "content": {"text/event-stream": {"schema": {"type": "string"}}}}}}}
    return {"openapi": "3.1.0", "info": {"title": "Unchosen REST API", "version": "1"},
            "paths": paths, "components": {"securitySchemes": {"AgentToken": {"type": "http", "scheme": "bearer"}}}}
