"""Local REST and stateless MCP server."""
import json
import os
import re
import select
import time
import uuid
from contextlib import closing
from urllib.parse import parse_qs, urlsplit
from http.server import BaseHTTPRequestHandler

from . import access, auth, credentials, database, leases, mcp, openapi
from .service import Problem, execute
from .listeners import bind, origin, port

ROUTES = [
    ("GET", "/v1/workspaces", "list_workspaces"),
    ("POST", "/v1/workspaces", "create_workspace"),
    ("GET", "/v1/workspaces/{workspace_id}/audit", "list_audit"),
    ("GET", "/v1/workspaces/{workspace_id}/members", "list_members"),
    ("POST", "/v1/workspaces/{workspace_id}/members", "set_member"),
    ("GET", "/v1/workspaces/{workspace_id}/credentials", "list_credentials"),
    ("POST", "/v1/workspaces/{workspace_id}/credentials", "issue_credential"),
    ("POST", "/v1/workspaces/{workspace_id}/credentials/{credential}/revoke", "revoke_credential"),
    ("GET", "/v1/projects", "list_projects"),
    ("POST", "/v1/projects", "create_project"),
    ("GET", "/v1/projects/{project_id}", "get_project"),
    ("GET", "/v1/projects/{project_id}/agents", "list_agents"),
]
ISSUE_ROUTES = [
    ("GET", "/v1/issues", "list_issues"),
    ("POST", "/v1/issues", "create_issue"),
    ("GET", "/v1/issues/{issue}", "get_issue"),
    ("PATCH", "/v1/issues/{issue}", "update_issue"),
    ("POST", "/v1/issues/{issue}/dependencies", "dependency"),
    ("POST", "/v1/issues/{issue}/request-review", "request_review"),
    ("GET", "/v1/issues/{issue}/context", "get_context"),
    ("GET", "/v1/issues/{issue}/export", "get_export"),
    ("GET", "/v1/issues/{issue}/graph", "get_graph"),
    ("GET", "/v1/issues/{issue}/records/{record}", "get_record"),
    ("POST", "/v1/issues/{issue}/claim", "claim_issue"),
    ("POST", "/v1/issues/{issue}/heartbeat", "heartbeat"),
    ("POST", "/v1/issues/{issue}/plans", "record_plan"),
    ("POST", "/v1/issues/{issue}/decisions", "record_decision"),
    ("GET", "/v1/issues/{issue}/decisions/{decision}", "get_decision"),
    ("POST", "/v1/issues/{issue}/decisions/{decision}/review", "review"),
    ("POST", "/v1/issues/{issue}/evidence", "add_evidence"),
    ("POST", "/v1/issues/{issue}/release", "release_issue"),
    ("POST", "/v1/issues/{issue}/complete", "complete_issue"),
]


ROUTES.extend(ISSUE_ROUTES)
ROUTES.extend((verb, pattern.replace("/v1/", "/v1/projects/{project_id}/"), action)
              for verb, pattern, action in ISSUE_ROUTES)


ROUTES.extend((verb, pattern.replace("/v1/", "/v1/workspaces/{workspace_id}/", 1), action)
              for verb, pattern, action in list(ROUTES) if not pattern.startswith("/v1/workspaces"))


def route(method, path, args):
    for verb, pattern, action in ROUTES:
        regex = re.sub(r"\{(\w+)\}", r"(?P<\1>[0-9]+)", pattern)
        match = re.fullmatch(regex, path)
        if match and verb == method:
            for key, value in match.groupdict().items():
                if key in args and args[key] != int(value):
                    raise Problem(f"Conflicting {key}")
                args[key] = int(value)
            return action
    raise Problem("Unknown endpoint", 404)


class Handler(BaseHTTPRequestHandler):
    def end_headers(self):
        self.send_header("X-Request-ID", self.request_id)
        super().end_headers()

    def stream_updates(self, actor):
        # Use one connection for the stream. SQLite's data_version is relative
        # to this connection and includes commits by separate stdio agents.
        self.close_connection = True
        with closing(database.connect()) as db:
            trusted = not self.server.gateway
            visible = access.visible_state(db, actor, trusted)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Access-Control-Allow-Origin", self.server.web_origin)
            self.send_header("Vary", "Origin")
            self.end_headers()
            self.wfile.write(b"retry: 1000\n\n")
            reload_id = getattr(self.server, "reload_id", None)
            if reload_id:
                self.wfile.write(f"event: reload\ndata: {reload_id}\n\n".encode())
            version = None
            heartbeat = time.monotonic() + 15
            while True:
                expired = leases.expire_due(db)
                latest = database.revision(db)
                if expired or latest != version:
                    current = access.visible_state(db, actor, trusted)
                    if version is None or current != visible:
                        self.wfile.write(b"data: changed\n\n")
                    visible = current
                    version = latest
                elif time.monotonic() >= heartbeat:
                    self.wfile.write(b": keep-alive\n\n")
                    heartbeat = time.monotonic() + 15
                self.wfile.flush()
                if select.select([self.connection], [], [], 0.25)[0]:
                    return

    def respond(self, status, result=None):
        body = json.dumps(result).encode() if result is not None else b""
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        if self.headers.get("Origin") == self.server.web_origin:
            self.send_header("Access-Control-Allow-Origin", self.server.web_origin)
            self.send_header("Vary", "Origin")
        if self.command == "OPTIONS":
            self.send_header("Access-Control-Allow-Methods", "GET, POST, PATCH")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Reviewer, Idempotency-Key")
        self.end_headers()
        self.wfile.write(body)

    def handle_request(self):
        request_origin = self.headers.get("Origin", self.server.web_origin)
        if self.headers.get("Host") != self.server.host_header or request_origin != self.server.web_origin:
            raise Problem("Invalid host or origin", 403)
        if self.command == "OPTIONS":
            return self.respond(204)
        if self.path == "/health" and self.command == "GET":
            return self.respond(200, {"status": "ok"})
        if self.path == "/openapi.json" and self.command == "GET":
            return self.respond(200, openapi.document(ROUTES))
        if self.server.gateway:
            human, actor = self.server.gateway.identity(self.headers)
            if human and self.command in ("POST", "PATCH") and self.headers.get("Origin") != self.server.web_origin:
                raise Problem("Web origin required", 403)
        else:
            authorization = self.headers.get("Authorization")
            human = not authorization
            if human:
                if self.headers.get("Origin") != self.server.web_origin:
                    raise Problem("Bearer token required", 401)
                actor = self.headers.get("X-Reviewer", "Local reviewer")
            else:
                if not authorization.startswith("Bearer "):
                    raise Problem("Bearer token required", 401)
                actor = credentials.Credential.from_token(authorization[7:])
                with closing(database.connect()) as db:
                    if not actor.identity(db):
                        raise Problem("Invalid or expired credential", 401)
        if self.path == "/v1/updates" and self.command == "GET":
            if not human:
                raise Problem("Reviewer required", 403)
            return self.stream_updates(actor)
        if self.path == "/mcp":
            if human:
                raise Problem("Agent token required", 401)
            if self.command == "GET":
                return self.respond(405)
        body = b"{}"
        if self.command in ("POST", "PATCH"):
            if self.headers.get_content_type() != "application/json":
                raise Problem("Expected JSON", 415)
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 65536:
                raise Problem("Invalid body size", 413)
            body = self.rfile.read(size)
        if self.path == "/mcp":
            if self.headers.get("MCP-Protocol-Version", mcp.PROTOCOLS[0]) not in mcp.PROTOCOLS:
                raise Problem("Unsupported MCP version", 400)
            result = mcp.respond(body, actor, trusted=not self.server.gateway)
            return self.respond(202 if result is None else 200, result)
        args = json.loads(body)
        if not isinstance(args, dict):
            raise Problem("Expected an object")
        url = urlsplit(self.path)
        action = route(self.command, url.path, args)
        if url.query:
            query = parse_qs(url.query, keep_blank_values=True)
            allowed = {"list_issues": {"status", "project_id", "before", "limit"}, "get_export": {"format"}}
            if set(query) - allowed.get(action, set()):
                raise Problem("Unsupported query")
            for field, values in query.items():
                if len(values) != 1 or field in args:
                    raise Problem(f"Conflicting {field}")
                args[field] = values[0] if field in ("status", "format") else int(values[0])
        result = execute(action, args, actor, human, trusted=not self.server.gateway,
                         request_key=self.headers.get("Idempotency-Key"), request_id=self.request_id)
        self.respond(200, result)

    def do_GET(self):
        self.request_id = uuid.uuid4().hex
        try:
            self.handle_request()
        except Problem as error:
            self.respond(error.status, {"error": str(error)})
        except (ValueError, RecursionError):
            self.respond(400, {"error": "Invalid request"})
        except ConnectionError:
            self.close_connection = True

    do_POST = do_PATCH = do_OPTIONS = do_GET


def configure(server, web_port):
    server.host_header = f"127.0.0.1:{server.server_port}"
    server.gateway = auth.gateway()
    server.web_origin = server.gateway.public_url if server.gateway else origin(web_port)
    database.setup()
    if server.gateway:
        with closing(database.connect()) as db:
            access.bootstrap_owner(db, os.getenv("UNCHOSEN_OWNER", "").strip())
        print("REST and MCP upstream at", origin(server.server_port), flush=True)
        return
    print("REST and MCP at", origin(server.server_port), flush=True)


def serve():
    with bind("API", Handler) as server:
        configure(server, port("WEB"))
        server.serve_forever()


if __name__ == "__main__":
    serve()
