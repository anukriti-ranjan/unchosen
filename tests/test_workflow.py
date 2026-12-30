import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from unchosen import database as tracker
from unchosen import auth, leases
from unchosen.service import execute, Problem
from unchosen.api import Handler
from unchosen.listeners import origin


class Workflow(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"DATABASE_URL": ""})
        env.start()
        self.addCleanup(env.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        original = tracker.DATA, tracker.DB
        self.addCleanup(self.restore, original)
        tracker.DATA = Path(self.temp.name)
        tracker.DB = tracker.DATA / "tracker.sqlite3"
        tracker.setup()
        execute("create_issue", dict(title="Pilot", description="Test"), "Human", True)
        execute("set_member", dict(actor="Worker", kind="agent", role="agent", project_ids=[1]), "Owner", True)
        self.token = execute("issue_credential", dict(actor="Worker"), "Owner", True)["token"]

    def restore(self, paths):
        tracker.DATA, tracker.DB = paths

    def call(self, action, actor="Worker", **args):
        return execute(action, dict(issue=1, **args), actor)

    def test_claim_race(self):
        def claim(actor):
            try:
                return self.call("claim_issue", actor)
            except Problem as error:
                return error.status

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(claim, ["Alpha", "Beta"]))
        self.assertEqual(results.count(409), 1)
        self.assertEqual(len(self.call("get_issue")["runs"]), 1)

    def test_lease_renewal_and_recovery(self):
        with patch.object(leases, "now", return_value="2026-01-01T00:00:00+00:00") as clock:
            claim = self.request("POST", "/v1/projects/1/issues/1/claim", {}, agent=True)
            run = claim["run"]
            self.assertEqual(claim["lease_expires_at"], "2026-01-01T00:05:00+00:00")
            self.call("record_plan", run=run, previous=None, selected="Plan", rationale="Keep this")
            self.call("add_evidence", run=run, summary="Partial results")
            clock.return_value = "2026-01-01T00:04:59+00:00"
            self.request("POST", "/v1/issues/1/heartbeat", {"run": run}, agent=True, expected=200)
            clock.return_value = "2026-01-01T00:05:00+00:00"
            self.assertEqual(self.call("get_issue")["status"], "In progress")
            self.assertEqual(self.call("get_issue")["runs"][0]["last_heartbeat"], "2026-01-01T00:04:59+00:00")
            with self.assertRaises(Problem):
                self.call("heartbeat", "Other", run=run)
            clock.return_value = "2026-01-01T00:09:59+00:00"
            self.request("POST", "/v1/issues/1/heartbeat", {"run": run}, agent=True, expected=409)
            state = self.call("get_issue")
            self.assertEqual(state["status"], "Ready")
            self.assertEqual(state["runs"][0]["end_reason"], "expired")
            self.assertEqual([r["kind"] for r in state["records"]],
                             ["record_plan", "add_evidence", "expire_run"])
            self.assertEqual(state["records"][1]["summary"], "Partial results")
            successor = self.call("claim_issue", "Next")["run"]
            self.assertNotEqual(successor, run)
            for operation in ("heartbeat", "add_evidence", "release_issue", "complete_issue"):
                with self.assertRaises(Problem) as failure:
                    self.call(operation, run=run, outcome="Done", follow_up="None", summary="Stale")
                self.assertEqual(failure.exception.status, 409)
            self.assertEqual(self.call("get_issue")["runs"][-1]["agent"], "Next")

    def test_concurrent_recovery_only_expires_once(self):
        with patch.object(leases, "now", return_value="2026-01-01T00:00:00+00:00") as clock:
            self.call("claim_issue")
            clock.return_value = "2026-01-01T00:05:00+00:00"

            def reclaim(agent):
                try:
                    return self.call("claim_issue", agent)
                except Problem as error:
                    return error.status

            with ThreadPoolExecutor(2) as pool:
                results = list(pool.map(reclaim, ["Alpha", "Beta"]))
            self.assertEqual(results.count(409), 1)
            state = self.call("get_issue")
            self.assertEqual(len(state["runs"]), 2)
            self.assertEqual([r["kind"] for r in state["records"]], ["expire_run"])

    def test_mcp_heartbeat(self):
        run = self.call("claim_issue")["run"]
        rpc = dict(jsonrpc="2.0", id=1, method="tools/call",
                   params=dict(name="heartbeat", arguments=dict(project_id=1, issue=1, run=run)))
        response = self.request("POST", "/mcp", rpc, agent=True)
        result = json.loads(response["result"]["content"][0]["text"])
        self.assertEqual(result["lease_expires_at"], self.call("get_issue")["runs"][0]["lease_expires_at"])

    def test_live_board_notifies_on_expiry_without_another_writer(self):
        with patch.object(leases, "now", return_value="2026-01-01T00:00:00+00:00") as clock:
            self.call("claim_issue")

            def wait(*args):
                if clock.return_value.endswith("00:05:00+00:00"):
                    return [object()], [], []
                clock.return_value = "2026-01-01T00:05:00+00:00"
                return [], [], []

            with patch("unchosen.api.select.select", side_effect=wait):
                response = self.request("GET", "/v1/updates", stream=True)
            self.assertEqual(response.count(b"data: changed\n\n"), 2)
            self.assertEqual(self.call("get_issue")["status"], "Ready")

    def test_handoff_review_and_completion(self):
        run = self.call("claim_issue")["run"]
        choice = dict(selected="One", rationale="First approach")
        first = self.call("record_plan", run=run, previous=None, **choice)["id"]
        second = self.call("record_plan", run=run, previous=first, selected="Two", rationale="Revised")["id"]
        with self.assertRaises(Problem):
            self.call("record_plan", run=run, previous=first, **choice)
        decision = self.call("record_decision", run=run, plan=second, title="Design", **choice)["id"]
        review = dict(issue=1, decision=decision, verdict="Changes requested", reason="Revisit")
        with self.assertRaises(Problem):
            execute("review", review, "Worker")
        change = execute("review", review, "Human", True)
        self.call("release_issue", run=run, follow_up="Review changes")
        successor = self.call("claim_issue", "Next")["run"]
        with self.assertRaises(Problem):
            self.call("add_evidence", run=run, summary="Stale")
        state = self.call("get_issue", "Next")
        context = self.call("get_context", "Next")
        self.assertEqual(context["previous_run"]["agent"], "Worker")
        self.assertEqual(context["latest_run"]["agent"], "Next")
        self.assertEqual(context["decisions"][0]["rationale"], "First approach")
        self.assertEqual(state["follow_up"], "Review changes")
        self.assertEqual(state["records"][1]["previous"], first)
        self.call("add_evidence", "Next", run=successor, summary="Test passed")
        finish = dict(run=successor, outcome="Done", follow_up="None")
        with self.assertRaises(Problem):
            self.call("complete_issue", "Next", **finish)
        review.update(verdict="Approved", reason="Verified", previous=change["id"])
        execute("review", review, "Human", True)
        with self.assertRaises(Problem):
            execute("review", review, "Human", True)
        self.call("complete_issue", "Next", **finish)
        self.assertEqual(self.call("get_issue")["status"], "Done")

    def test_mcp_stdio(self):
        messages = [
            dict(id=1, method="initialize", params={"protocolVersion": "2025-11-25"}),
            dict(method="notifications/initialized"),
            dict(id=2, method="tools/list"),
            dict(id=3, method="tools/call", params={"name": "list_issues"}),
        ]
        result = subprocess.run([sys.executable, "-m", "unchosen.mcp"],
                                input="".join(json.dumps(dict(jsonrpc="2.0", **m)) + "\n" for m in messages),
                                env=dict(os.environ, UNCHOSEN_DATA=self.temp.name),
                                stdout=subprocess.PIPE, text=True, check=True)
        init, tools, call = map(json.loads, result.stdout.splitlines())
        self.assertEqual(init["result"]["protocolVersion"], "2025-11-25")
        self.assertIn("list_issues", [t["name"] for t in tools["result"]["tools"]])
        self.assertEqual(json.loads(call["result"]["content"][0]["text"])[0]["title"], "Pilot")

    def test_local_mcp_setup_and_handoff(self):
        from unchosen import mcp

        args = dict(workspace_id=1, name="Inventory", code="INV", idempotency_key="inventory")
        with self.assertRaises(ValueError):
            mcp.call("create_project", args, "Builder")
        with self.assertRaises(Problem):
            mcp.call("create_project", args, "Worker", local_setup=True)
        project = mcp.call("create_project", args, "Builder", local_setup=True)
        self.assertEqual(project, mcp.call("create_project", args, "Builder", local_setup=True))
        issue = mcp.call("create_issue", dict(workspace_id=1, project_id=project["id"],
                                            title="Import", description="Handle revisions"),
                         "Builder", local_setup=True)
        scope = dict(workspace_id=1, **issue)
        run = mcp.call("claim_issue", scope, "Builder")["run"]
        mcp.call("release_issue", dict(scope, run=run, follow_up="Preview"), "Builder")
        mcp.call("claim_issue", scope, "Successor")
        context = mcp.call("get_issue_context", scope, "Successor")
        self.assertEqual(context["previous_run"]["agent"], "Builder")
        self.assertEqual(context["key"], "INV-1")
        with patch.dict(os.environ, {"UNCHOSEN_ALLOW_SETUP": "1"}):
            rpc = dict(jsonrpc="2.0", id=1, method="tools/call",
                       params=dict(name="create_project", arguments=args))
            self.assertTrue(self.request("POST", "/mcp", rpc, agent=True)["result"]["isError"])

    def request(self, method, path, payload=None, origin=origin(3000), agent=False, stream=False,
                gateway=None, extra_headers=(), expected=200):
        body = json.dumps(payload).encode() if payload is not None else b""
        headers = [
            f"{method} {path} HTTP/1.1", "Host: 127.0.0.1:8000",
            "Content-Type: application/json", f"Content-Length: {len(body)}",
            f"Origin: {origin}",
        ]
        if agent:
            headers += ["Authorization: Bearer " + self.token, "X-Agent: Other"]
        headers.extend(extra_headers)
        handler = Handler.__new__(Handler)
        handler.server = type("Server", (), {"gateway": gateway,
                                             "web_origin": gateway.public_url if gateway else "http://127.0.0.1:3000",
                                             "host_header": "127.0.0.1:8000"})()
        handler.rfile = io.BytesIO(("\r\n".join(headers) + "\r\n\r\n").encode() + body)
        handler.wfile = io.BytesIO()
        handler.client_address = ("127.0.0.1", 0)
        handler.connection = object()
        handler.handle_one_request()
        response = handler.wfile.getvalue()
        self.assertIn(f"HTTP/1.0 {expected} ".encode(), response)
        if stream:
            return response
        return json.loads(response.split(b"\r\n\r\n")[1])

    def test_updates_include_commits_from_other_connections(self):
        changes = iter([
            lambda: execute("create_project", dict(name="Design", code="DES"), "Human", True),
            lambda: execute("create_issue", dict(title="Review", description="Test", project_id=2), "Human", True),
            lambda: self.call("claim_issue"),
            lambda: None,
        ])

        def wait(*args):
            change = next(changes, None)
            if change is None:
                return [object()], [], []
            change()
            return [], [], []

        with patch("unchosen.api.select.select", side_effect=wait):
            response = self.request("GET", "/v1/updates", stream=True)
        self.assertIn(b"Content-Type: text/event-stream", response)
        self.assertIn(b"Access-Control-Allow-Origin: http://127.0.0.1:3000", response)
        self.assertEqual(response.count(b"data: changed\n\n"), 4)
        self.request("GET", "/v1/updates", origin="https://other.example", expected=403)

    def test_proxy_identity_and_roles(self):
        secret = "test" * 12
        gateway = auth.Gateway("https://tracker.example", secret)
        config = dict(gateway=gateway, origin=gateway.public_url)
        verified = f"X-Unchosen-Proxy-Secret: {secret}"
        user = "X-Unchosen-User: Reviewer"
        agent = "X-Unchosen-Agent: Builder"
        path = "/v1/projects/1/issues/1"
        for name, kind, role in [("Builder", "agent", "agent"), ("Reviewer", "human", "reviewer")]:
            execute("set_member", dict(actor=name, kind=kind, role=role, project_ids=[1]), "Owner", True)
        self.request("GET", path, extra_headers=[user], expected=401, **config)
        self.request("GET", path, extra_headers=[verified, user, agent], expected=403, **config)
        self.request("POST", path + "/claim", {}, extra_headers=[verified, user], expected=403, **config)
        result = self.request("POST", path + "/claim", {}, extra_headers=[verified, agent], **config)
        self.assertEqual(self.call("get_issue")["runs"][0]["agent"], "Builder")
        plan = self.call("record_plan", "Builder", run=result["run"], previous=None,
                         selected="Plan", rationale="Test")["id"]
        decision = self.call("record_decision", "Builder", run=result["run"], plan=plan,
                             title="Choice", selected="One", rationale="Test")["id"]
        review = f"{path}/decisions/{decision}/review"
        body = dict(verdict="Approved", reason="Confirmed")
        self.request("POST", review, body, extra_headers=[verified, agent], expected=403, **config)
        self.request("POST", review, body, extra_headers=[verified, user, "X-Reviewer: Fake"], **config)
        self.assertEqual(self.call("get_decision", decision=decision)["reviews"][0]["actor"], "Reviewer")

    def test_http_handler(self):
        self.assertEqual(self.request("GET", "/v1/issues/1")["title"], "Pilot")
        self.request("GET", "/v1/issues/1", origin="https://other.example", expected=403)

    def test_mcp_decision_review_round_trip(self):
        run = self.request("POST", "/v1/issues/1/claim", {}, agent=True)["run"]
        plan = self.request("POST", "/v1/issues/1/plans", dict(
            run=run, previous=None, selected="Test storage", rationale="Preserve choices"), agent=True)["id"]
        choice = dict(issue=1, run=run, plan=plan, title="Storage", context="Local use",
                      origin="agent_proposed", impact="Portability", rationale="No external service",
                      selected_alternative_id="db", review_required=True, alternatives=[
                          dict(id="db", label="SQLite", trade_offs="One writer", disposition="selected"),
                          dict(id="pg", label="PostgreSQL", disposition="considered"),
                          dict(id="fs", label="Files", disposition="discarded", reason="No transactions")])
        rpc = dict(jsonrpc="2.0", id=1, method="tools/call",
                   params=dict(name="record_decision", arguments=choice))
        response = self.request("POST", "/mcp", rpc, agent=True)
        decision = json.loads(response["result"]["content"][0]["text"])["id"]
        path = f"/v1/issues/1/decisions/{decision}"
        self.request("POST", "/v1/issues/1/evidence", dict(
            run=run, decision=decision, summary="Write succeeded"), agent=True)
        self.assertEqual(self.request("GET", "/v1/issues")[0]["pending"], 1)
        detail = self.request("GET", path)
        self.assertEqual(detail["review_state"], "Pending")
        self.assertEqual(detail["alternatives"][0]["trade_offs"], "One writer")
        self.assertEqual(detail["alternatives"][1]["disposition"], "considered")
        self.assertEqual(detail["evidence"][0]["summary"], "Write succeeded")
        self.request("POST", path + "/review", dict(verdict="Approved", reason="Verified", previous=None))
        self.assertEqual(self.request("GET", "/v1/issues")[0]["pending"], 0)
        rpc["params"] = dict(name="get_decision", arguments=dict(issue=1, decision=decision))
        response = self.request("POST", "/mcp", rpc, agent=True)
        detail = json.loads(response["result"]["content"][0]["text"])
        self.assertEqual(detail["review_state"], "Approved")
        self.assertEqual(detail["reviews"][0]["reason"], "Verified")

    def test_alternative_timing_round_trip(self):
        run = self.call("claim_issue")["run"]
        plan = self.call("record_plan", run=run, previous=None, selected="Local", rationale="Test")["id"]
        body = dict(run=run, plan=plan, title="Storage", selected="SQLite", rationale="Local",
                    alternatives=[dict(label="Files", disposition="discarded", reason="No transactions"),
                                  dict(label="Server", retrospective=False),
                                  dict(label="Snapshot", retrospective=True)])
        path = "/v1/projects/1/issues/1"
        decision = self.request("POST", path + "/decisions", body, agent=True)["id"]
        self.request("POST", path + "/decisions", dict(body, alternatives=[dict(label="Bad", retrospective=0)]),
                     agent=True, expected=422)
        detail = self.request("GET", path + f"/decisions/{decision}")
        self.assertEqual([a["retrospective"] for a in detail["alternatives"]], [None, None, False, True])
        context = self.call("get_context")["decisions"][0]["alternatives"]
        self.assertEqual([a["retrospective"] for a in context], [None, False])
        graph = self.request("GET", path + "/graph")
        self.assertEqual([n["retrospective"] for n in graph["nodes"] if n["record"] == decision
                          and n["kind"] == "alternative"], [None, None, False, True])
        export = self.request("GET", path + "/export?format=markdown")["markdown"]
        for label in ("timing unknown", "agent reports considering it at the time", "retrospective"):
            self.assertIn(label, export)
        self.call("record_decision", run=run, plan=plan, title="Replay", rationale="Test",
                  alternatives=detail["alternatives"], selected_alternative_id=detail["selected_alternative_id"])

    def test_project_scope_across_rest_and_mcp(self):
        project = self.request("POST", "/v1/projects", dict(name="Engineering", code="eng"))
        self.request("POST", "/v1/workspaces/1/members", dict(
            actor="Worker", kind="agent", role="agent", project_ids=[1, project["id"]]))
        self.assertEqual(project["code"], "ENG")
        self.assertEqual(self.request("GET", "/v1/projects/2"), project)
        path = "/v1/projects/2/issues"
        issue = self.request("POST", path, dict(title="New issue", description="Test"))
        self.assertEqual(issue["project_id"], project["id"])
        self.assertEqual(self.request("GET", path)[0]["key"], "ENG-1")
        self.assertEqual(self.request("GET", "/v1/projects/1/issues")[0]["key"], "UNC-1")
        self.assertEqual(self.request("GET", "/v1/issues?project_id=2&status=Ready"),
                         self.request("GET", path))
        self.request("GET", path + "/1", expected=404)
        self.request("POST", path + "/1/claim", {}, agent=True, expected=404)
        self.assertEqual(self.call("get_issue")["status"], "Ready")
        rpc = dict(jsonrpc="2.0", id=1, method="tools/call",
                   params=dict(name="list_issues", arguments=dict(project_id=2)))
        response = self.request("POST", "/mcp", rpc, agent=True)
        self.assertEqual(json.loads(response["result"]["content"][0]["text"]), self.request("GET", path))
        rpc["params"] = dict(name="get_issue", arguments=dict(project_id=1, issue=issue["issue"]))
        self.assertTrue(self.request("POST", "/mcp", rpc, agent=True)["result"]["isError"])

    def test_upgrade_existing_issue_history(self):
        tracker.DB = tracker.DATA / "old.sqlite3"
        with tracker.connect() as db:
            tracker.migrate(db, 1)
            db.execute("INSERT INTO issues(id,title,description) VALUES (9,'Old','History')")
            db.execute("INSERT INTO runs VALUES ('run',9,'Agent','2026-01-01',NULL)")
            tracker.save_event(db, 9, "run", "record_plan", "Agent", "2026-01-01",
                               dict(revision=1, previous=None, selected="Plan", rationale="Test",
                                    alternatives=[dict(label="Later", retrospective=True), dict(label="Older")]),
                               event_id=1)
        db.close()
        tracker.setup()
        tracker.setup()
        issue = execute("get_issue", dict(issue=9, project_id=1), "Agent")
        self.assertEqual(issue["key"], "UNC-9")
        self.assertEqual(issue["records"][0]["selected"], "Plan")
        self.assertEqual([a["retrospective"] for a in issue["records"][0]["alternatives"]], [None, True, None])
        self.assertEqual(issue["runs"][0]["id"], "run")
        self.assertIsNotNone(issue["runs"][0]["lease_expires_at"])

    def test_workspace_membership_and_project_scope(self):
        second = self.request("POST", "/v1/workspaces", {"name": "Private"})
        prefix = f"/v1/workspaces/{second['id']}"
        project = self.request("POST", prefix + "/projects", dict(name="Unchosen", code="UNC"))
        path = prefix + f"/projects/{project['id']}/issues"
        created = self.request("POST", path, dict(title="Private", description="Secret"))
        self.assertEqual(self.request("GET", path)[0]["key"], "UNC-1")
        self.request("GET", "/v1/issues/" + str(created["issue"]), expected=404)
        self.request("GET", path, agent=True, expected=404)
        self.request("POST", prefix + "/members", dict(
            actor="Worker", kind="agent", role="agent", project_ids=[project["id"]]))
        self.request("GET", path, agent=True, expected=404)
        self.token = self.request("POST", prefix + "/credentials", {"actor": "Worker"})["token"]
        self.assertEqual(len(self.request("GET", path, agent=True)), 1)
        self.request("POST", prefix + "/members", dict(
            actor="Worker", kind="agent", role="agent", project_ids=[1]), expected=404)
        self.request("GET", prefix + "/members", agent=True, expected=403)
        self.request("GET", prefix + "/issues/1", agent=True, expected=404)
        self.request("POST", prefix + "/members", dict(
            actor="Worker", kind="agent", role="agent", project_ids=[]))
        self.assertEqual(self.request("GET", prefix + "/issues", agent=True), [])
        self.request("GET", path, agent=True, expected=404)

    def test_private_gateway_restricts_mcp_and_review(self):
        secret = "test" * 12
        gateway = auth.Gateway("https://tracker.example", secret)
        config = dict(gateway=gateway, origin=gateway.public_url)
        verified = f"X-Unchosen-Proxy-Secret: {secret}"
        viewer = [verified, "X-Unchosen-User: Visitor"]
        agent = [verified, "X-Unchosen-Agent: Builder"]
        self.request("GET", "/v1/projects", extra_headers=viewer, expected=404, **config)
        for name, kind, role in [("Visitor", "human", "viewer"), ("Builder", "agent", "agent")]:
            execute("set_member", dict(actor=name, kind=kind, role=role, project_ids=[1]), "Owner", True)
        project = execute("create_project", dict(name="Other", code="OTH"), "Owner", True)
        issue = execute("create_issue", dict(project_id=project["id"], title="Secret", description="Test"),
                        "Owner", True)["issue"]
        self.request("GET", f"/v1/issues/{issue}", extra_headers=viewer, expected=404, **config)
        self.request("POST", "/v1/issues", dict(title="Test", description="Test"),
                     extra_headers=viewer, expected=403, **config)
        self.request("POST", "/v1/issues/1/decisions/1/review", {},
                     extra_headers=viewer, expected=403, **config)
        rpc = dict(jsonrpc="2.0", id=1, method="tools/call",
                   params=dict(name="get_issue", arguments=dict(issue=issue)))
        result = self.request("POST", "/mcp", rpc, extra_headers=agent, **config)
        self.assertTrue(result["result"]["isError"])

    def test_stream_ignores_private_project_changes(self):
        project = execute("create_project", dict(name="Hidden", code="HID"), "Owner", True)
        execute("set_member", dict(actor="Reader", kind="human", role="viewer", project_ids=[1]), "Owner", True)
        changes = iter([project["id"], 1])

        def wait(*args):
            project_id = next(changes, None)
            if not project_id:
                return [object()], [], []
            execute("create_issue", dict(project_id=project_id, title="New", description="Test"), "Owner", True)
            return [], [], []

        with patch("unchosen.api.select.select", side_effect=wait):
            response = self.request("GET", "/v1/updates", extra_headers=["X-Reviewer: Reader"], stream=True)
        self.assertEqual(response.count(b"data: changed\n\n"), 2)

    def test_stream_notifies_for_another_first_claim(self):
        self.call("claim_issue")
        issue = execute("create_issue", dict(title="Second", description="Test"), "Human", True)["issue"]
        changes = iter([True, False])

        def wait(*args):
            if not next(changes):
                return [object()], [], []
            execute("claim_issue", {"issue": issue}, "Second worker")
            return [], [], []

        with patch("unchosen.api.select.select", side_effect=wait):
            response = self.request("GET", "/v1/updates", stream=True)
        self.assertEqual(response.count(b"data: changed\n\n"), 2)

    def test_agent_credential_revocation_and_expiry(self):
        path = "/v1/workspaces/1/credentials"
        with patch.object(leases, "now", return_value="2026-01-01T00:00:00+00:00") as clock:
            credential = self.request("POST", path, {"actor": "Worker", "lifetime_days": 1})
            self.token = credential["token"]
            self.assertNotIn(self.token, json.dumps(self.request("GET", path)))
            self.assertNotIn("digest", self.request("GET", path)[0])
            run = self.request("POST", "/v1/issues/1/claim", {}, agent=True)["run"]
            self.assertEqual(self.call("get_issue")["runs"][0]["agent"], "Worker")
            self.request("POST", path + f"/{credential['id']}/revoke", {})
            self.request("POST", "/v1/issues/1/heartbeat", {"run": run}, agent=True, expected=401)
            self.request("POST", "/mcp", dict(jsonrpc="2.0", id=1, method="tools/list"), agent=True, expected=401)
            second = self.request("POST", path, {"actor": "Worker", "lifetime_days": 1})
            self.token = second["token"]
            self.request("GET", "/v1/issues", agent=True)
            clock.return_value = second["expires_at"]
            self.request("GET", "/v1/issues", agent=True, expected=401)

    def test_issue_cursor_and_bounded_context(self):
        with tracker.connect() as db:
            db.executemany("INSERT INTO issues(project_id,number,title,description) VALUES (1,?,?,?)",
                           [(n, f"Issue {n}", "Test") for n in range(2, 206)])
        db.close()
        path = "/v1/workspaces/1/projects/1/issues"
        first = self.request("GET", path)
        second = self.request("GET", path + f"?before={first[-1]['id']}")
        last = self.request("GET", path + f"?before={second[-1]['id']}")
        self.assertEqual([row["id"] for row in first + second + last], list(range(205, 0, -1)))
        self.request("GET", path + "?limit=101", expected=422)
        run = self.call("claim_issue")["run"]
        plan = self.call("record_plan", run=run, previous=None, selected="A", rationale="Plan")["id"]
        for n in range(8):
            self.call("record_decision", run=run, plan=plan, title=f"Choice {n}", selected="A",
                      rationale="Test" * 200, review_required=n == 0,
                      alternatives=[dict(label=label, disposition="considered") for label in ("B","C","D")])
            self.call("add_evidence", run=run, summary="Evidence" * 200)
        context = self.request("GET", path + "/1/context")
        self.assertEqual(context["record_count"], 17)
        self.assertEqual(context["plan"]["id"], plan)
        self.assertEqual(len(context["evidence"]), 3)
        self.assertEqual(len(context["decisions"]), 5)
        self.assertEqual(context["decisions"][0]["review_state"], "Pending")
        self.assertEqual(len(context["decisions"][0]["rationale"]), 300)
        self.assertEqual(len(context["decisions"][0]["alternatives"]), 2)
        evidence_id = context["evidence"][0]["id"]
        self.assertEqual(len(self.request("GET", path + f"/1/records/{evidence_id}")["summary"]), 1600)
        self.request("GET", path + f"/2/records/{evidence_id}", expected=404)
        self.assertEqual(self.request("GET", path + "?before=2")[0]["pending"], 1)

    def test_recorded_comparison_and_structured_evidence(self):
        run = self.call("claim_issue")["run"]
        plan = self.call("record_plan", run=run, previous=None, selected="Local", rationale="Plan")["id"]
        decision = self.call("record_decision", run=run, plan=plan, title="Storage", rationale="Local",
                             selected_alternative_id="a", alternatives=[
                                 dict(id="a", label="SQLite", dimensions={"Setup": "Embedded"}),
                                 dict(id="b", label="PostgreSQL", dimensions={"Setup": "Server"})])["id"]
        path = "/v1/projects/1/issues/1"
        body = dict(run=run, decision=decision, summary="Tests", alternative_id="a",
                    test_results={"passed": 2, "skipped": 1}, artifact="results.xml",
                    commit="abc123", uri="https://example.org/commit/abc123")
        self.request("POST", path + "/evidence", body, agent=True)
        self.request("POST", path + "/evidence", dict(body, alternative_id="unknown"), agent=True, expected=422)
        self.request("POST", path + "/evidence", dict(body, test_results={"passed": -1}), agent=True, expected=422)
        detail = self.request("GET", path + f"/decisions/{decision}")
        self.assertEqual(detail["alternatives"][1]["dimensions"], {"Setup": "Server"})
        self.assertEqual(len(detail["evidence"]), 1)
        for key, value in body.items():
            self.assertEqual(detail["evidence"][0][key], value)
        export = self.request("GET", path + "/export?format=markdown")["markdown"]
        self.assertIn("Setup · Embedded", export)
        self.assertIn("2 passed", export)

    def test_agent_directory_is_project_scoped(self):
        self.call("claim_issue")
        other = self.request("POST", "/v1/projects", dict(name="Other", code="OTH"))
        self.request("POST", f"/v1/projects/{other['id']}/issues",
                     dict(title="Internal", description="Private", assignee="Other agent"))
        self.assertEqual(self.request("GET", "/v1/projects/1/agents", agent=True), [{"actor": "Worker"}])
        self.request("GET", f"/v1/projects/{other['id']}/agents", agent=True, expected=404)
        self.assertEqual(self.request("GET", "/v1/projects/1/issues")[0]["last_agent"], "Worker")

    def test_board_shows_latest_choice_once_per_issue(self):
        run = self.call("claim_issue")["run"]
        plan = self.call("record_plan", run=run, previous=None, selected="Local", rationale="Plan")["id"]
        first = self.call("record_decision", run=run, plan=plan, title="Initial", selected="A",
                          rationale="Test")["id"]
        latest = self.call("record_decision", run=run, plan=plan, title="Revised", selected="B",
                           rationale="Test", supersedes=first,
                           alternatives=[dict(label="A", disposition="discarded", reason="Cost"),
                                         dict(label="C", disposition="considered"),
                                         dict(label="D", disposition="considered")])["id"]
        self.call("add_evidence", run=run, decision=latest, summary="Verified")
        rows = self.request("GET", "/v1/projects/1/issues")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["decision_id"], latest)
        self.assertEqual(rows[0]["decision_title"], "Revised")
        self.assertEqual(rows[0]["selected"], "B")
        self.assertEqual(rows[0]["discarded"], "A")
        self.assertEqual(rows[0]["considered"], "C")

    def test_board_prefers_impact_and_only_counts_reviews_due(self):
        run = self.call("claim_issue")["run"]
        plan = self.call("record_plan", run=run, previous=None, selected="Plan", rationale="Test")["id"]
        important = self.call("record_decision", run=run, plan=plan, title="Storage", selected="SQLite",
                              rationale="Local", impact="Deployment")["id"]
        later = self.call("record_decision", run=run, plan=plan, title="Naming", selected="Tasks",
                          rationale="Clarity", review_required=True)["id"]
        rows = self.request("GET", "/v1/projects/1/issues")
        self.assertEqual(rows[0]["decision_id"], important)
        self.assertEqual(rows[0]["decisions"], 2)
        self.assertEqual(rows[0]["pending"], 1)
        self.request("POST", f"/v1/issues/1/decisions/{later}/review",
                     dict(verdict="Approved", reason="Verified"))
        self.assertEqual(self.request("GET", "/v1/projects/1/issues")[0]["pending"], 0)
        self.assertEqual(self.call("get_decision", decision=important)["review_state"], "Unreviewed")

    def test_dependencies_and_intervention(self):
        base = "/v1/workspaces/1/projects/1/issues"
        self.request("POST", base, dict(title="Dependency", description="Test", status="Backlog"))
        self.request("PATCH", base + "/2", dict(status="Ready", reason="Refined", priority="High",
                                              assignee="Worker", acceptance_criteria="Verify", version=1))
        self.request("PATCH", base + "/2", dict(status="Backlog", reason="Stale", version=1), expected=409)
        self.request("POST", base + "/1/dependencies", dict(blocker=2, reason="Needs dependency"))
        self.request("POST", base + "/2/dependencies", dict(blocker=1, reason="Cycle"), expected=409)
        self.assertEqual(self.call("get_issue")["status"], "Blocked")
        self.request("POST", base + "/1/claim", {}, agent=True, expected=409)
        run = self.request("POST", base + "/2/claim", {}, agent=True)["run"]
        self.request("POST", base + "/2/evidence", dict(run=run, summary="Verified"), agent=True)
        self.request("POST", base + "/2/request-review", dict(run=run, reason="Check"), agent=True)
        self.assertEqual(self.request("GET", base + "/2")["status"], "In review")
        self.request("POST", base + "/2/complete", dict(run=run, outcome="Done", follow_up="None"), agent=True)
        self.assertEqual(self.call("get_issue")["status"], "Ready")
        run = self.call("claim_issue")["run"]
        self.request("PATCH", base + "/1", dict(status="Cancelled", reason="No longer needed"))
        self.assertEqual(self.call("get_issue")["records"][-1]["reason"], "No longer needed")
        self.request("POST", base + "/1/heartbeat", dict(run=run), agent=True, expected=409)
        self.request("PATCH", base + "/1", dict(status="Ready", reason="Reopen"))
        self.assertEqual(self.call("get_issue")["status"], "Ready")

    def test_graph_preserves_alternatives_and_supersession(self):
        run = self.call("claim_issue")["run"]
        first = self.call("record_plan", run=run, previous=None, selected="First", rationale="Pilot")["id"]
        plan = self.call("record_plan", run=run, previous=first, selected="Second", rationale="Updated")["id"]
        previous = None
        for index in range(14):
            previous = self.call("record_decision", run=run, plan=plan, title=f"Choice {index}",
                                 selected="A", rationale="Reason", supersedes=previous,
                                 alternatives=[dict(label="B", disposition="considered"),
                                               dict(label="C", disposition="discarded", reason="Cost")])["id"]
        graph = self.request("GET", "/v1/projects/1/issues/1/graph")
        self.assertGreaterEqual(len(graph["nodes"]), 50)
        self.assertEqual(len({node["id"] for node in graph["nodes"]}), len(graph["nodes"]))
        states = {node["state"] for node in graph["nodes"]}
        self.assertEqual(states, {"selected", "superseded", "considered", "discarded"})
        self.assertIn(dict(source=str(first), target=str(plan), kind="superseded_by"), graph["edges"])
        self.assertIn(dict(source=str(plan), target=str(previous), kind="decision"), graph["edges"])
        self.assertIn(dict(source=str(previous), target=f"{previous}:2", kind="alternative"), graph["edges"])

    def test_decision_retry_is_atomic(self):
        run = self.call("claim_issue")["run"]
        plan = self.call("record_plan", run=run, previous=None, selected="One", rationale="Plan")["id"]
        path = "/v1/issues/1/decisions"
        body = dict(run=run, plan=plan, title="Choice", selected="A", rationale="Test")
        def post():
            return self.request("POST", path, body, agent=True, extra_headers=["Idempotency-Key: choice-1"])
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda _: post(), range(2)))
        self.assertEqual(results[0], results[1])
        self.assertEqual(len(self.call("get_issue")["records"]), 2)
        self.request("POST", path, dict(body, title="Different"), agent=True,
                     extra_headers=["Idempotency-Key: choice-1"], expected=409)
        rpc = dict(jsonrpc="2.0", id=3, method="tools/call",
                   params=dict(name="record_decision", arguments=dict(body, issue=1, idempotency_key="choice-1")))
        reply = self.request("POST", "/mcp", rpc, agent=True)
        self.assertEqual(json.loads(reply["result"]["content"][0]["text"]), results[0])

    def test_openapi_matches_routes(self):
        from unchosen.api import ROUTES
        document = self.request("GET", "/openapi.json")
        self.assertEqual(document["openapi"], "3.1.0")
        for method, path, action in ROUTES:
            self.assertIn(method.lower(), document["paths"][path])
        self.assertIn("Idempotency-Key", [p["name"] for p in document["paths"]["/v1/issues/{issue}/decisions"]["post"]["parameters"]])

    def test_scoped_export_and_audit(self):
        run = self.call("claim_issue")["run"]
        plan = self.call("record_plan", run=run, previous=None, selected="A", rationale="Plan")["id"]
        decision = self.call("record_decision", run=run, plan=plan, title="Decision", selected="A", rationale="Test")["id"]
        execute("review", dict(issue=1, decision=decision, verdict="Approved", reason="Verified"), "Human", True)
        path = "/v1/workspaces/1/projects/1/issues/1/export"
        exported = self.request("GET", path)
        self.assertEqual(exported["decision_disclosure"], "reported")
        self.assertTrue(any(event["action"] == "review" and event["actor"] == "Human" for event in exported["audit"]))
        markdown = self.request("GET", path + "?format=markdown")["markdown"]
        self.assertIn("Approved", markdown)
        self.assertIn("Verified", markdown)
        self.assertNotIn(self.token, json.dumps(self.request("GET", "/v1/workspaces/1/audit")))
        self.request("GET", "/v1/workspaces/1/audit", agent=True, expected=403)
        self.request("GET", "/v1/workspaces/2/issues/1/export", expected=404)

    def test_missing_and_explicit_decision_disclosure(self):
        run = self.call("claim_issue")["run"]
        self.assertEqual(self.call("get_export")["decision_disclosure"], "not reported")
        self.call("add_evidence", run=run, summary="Test")
        self.call("complete_issue", run=run, outcome="Done", follow_up="None", decision_disclosure="none reported")
        self.assertEqual(self.call("get_export")["decision_disclosure"], "none reported")
