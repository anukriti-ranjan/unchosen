"""Issue lifecycle shared by REST and MCP."""
import re
import hashlib
import json
import sqlite3
import uuid
from contextlib import closing
from urllib.parse import urlsplit

from .database import audit, connect, history, save_event
from . import access, credentials, leases, lifecycle
from .context import handoff
from .graph import graph
from .exports import markdown


class Problem(Exception):
    def __init__(self, message, status=422):
        super().__init__(message)
        self.status = status


def read(db, issue, project_id, *, summary=False):
    item = db.execute("""
        SELECT i.*, p.workspace_id, p.code || '-' || i.number AS key, p.name AS project_name
        FROM issues i JOIN projects p ON p.id=i.project_id
        WHERE i.id=? AND (CAST(? AS INTEGER) IS NULL OR i.project_id=?)""", (issue, project_id, project_id)).fetchone()
    if not item:
        raise Problem("Issue not found", 404)
    if summary:
        return handoff(db, item)
    result = dict(item)
    result["blockers"] = lifecycle.blockers(db, issue)
    result["runs"] = [dict(row) for row in db.execute(
        "SELECT * FROM runs WHERE issue=? ORDER BY attempt", (issue,))]
    result["records"] = history(db, issue)
    records = result["records"]
    resolution = next((r for r in reversed(records) if r["kind"] == "complete_issue"), {})
    if any(r["kind"] == "record_decision" for r in records):
        result["decision_disclosure"] = "reported"
    else:
        result["decision_disclosure"] = resolution.get("decision_disclosure", "not reported")
    return result


def decision_detail(state, target):
    records = state["records"]
    decision = next((r for r in records if r["id"] == target and r["kind"] == "record_decision"), None)
    if not decision:
        raise Problem("Decision not found", 404)
    reviews = [r for r in records if r["kind"] == "review" and r["decision"] == target]
    evidence = [r for r in records if r["kind"] == "add_evidence" and r["decision"] == target]
    status = reviews[-1]["verdict"] if reviews else "Pending" if decision["review_required"] else "Unreviewed"
    return dict(decision, reviews=reviews, evidence=evidence, review_state=status,
                provenance="agent_reported")


def text(value, label, limit=2000):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise Problem(f"{label} must be 1–{limit} characters")
    return value.strip()


def number(value, label):
    if type(value) is not int or not 0 < value < 2**63:
        raise Problem(f"Invalid {label}")
    return value


def optional(args, field):
    value = args.get(field)
    return text(value, field) if value is not None else None


def choice(args):
    options = args.get("alternatives", [])
    if not isinstance(options, list) or len(options) > 10:
        raise Problem("Supply up to 10 alternatives")
    selected = args.get("selected")
    chosen = args.get("selected_alternative_id")
    if selected is not None:
        if chosen is not None:
            raise Problem("Use either selected or selected_alternative_id")
        options = [{"label": selected, "disposition": "selected"}, *options]
    elif chosen is None:
        raise Problem("A selected alternative is required")
    result = []
    ids, labels = set(), set()
    for index, option in enumerate(options):
        if not isinstance(option, dict):
            raise Problem("Invalid alternative")
        key = text(option.get("id", str(index)), "Alternative ID", 80)
        label = text(option.get("label"), "Alternative", 180)
        if key in ids or label.casefold() in labels:
            raise Problem("Alternative IDs and labels must be unique")
        ids.add(key)
        labels.add(label.casefold())
        disposition = option.get("disposition", "selected" if key == chosen else "considered")
        if disposition not in ("selected", "discarded", "considered"):
            raise Problem("Invalid disposition")
        if chosen is not None and (key == chosen) != (disposition == "selected"):
            raise Problem("Selected alternative and disposition disagree")
        retrospective = option.get("retrospective")
        if retrospective is not None and type(retrospective) is not bool:
            raise Problem("retrospective must be boolean or null")
        reason = optional(option, "reason")
        if disposition == "discarded" and not reason:
            raise Problem("Discarded alternatives require a reason")
        dimensions = option.get("dimensions", {})
        if not isinstance(dimensions, dict) or len(dimensions) > 12:
            raise Problem("Supply up to 12 named comparison dimensions")
        values = {text(k, "Dimension", 80): text(v, "Dimension value", 500) for k, v in dimensions.items()}
        if len(values) != len(dimensions):
            raise Problem("Duplicate comparison dimension")
        result.append(dict(id=key, label=label, disposition=disposition, reason=reason,
                           description=optional(option, "description"), trade_offs=optional(option, "trade_offs"),
                           retrospective=retrospective, dimensions=values))
    if sum(o["disposition"] == "selected" for o in result) != 1:
        raise Problem("Select exactly one alternative")
    return dict(alternatives=result, rationale=text(args.get("rationale"), "Rationale"))


def project(db, project_id):
    row = db.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
    if not row:
        raise Problem("Project not found", 404)
    return dict(row)


def create_project(db, args, workspace_id):
    name = text(args.get("name"), "Project name", 80)
    code = text(args.get("code"), "Project code", 10).upper()
    if not re.fullmatch("[A-Z][A-Z0-9]{0,9}", code):
        raise Problem("Use a code starting with a letter, followed by letters or digits")
    description = optional(args, "description") or ""
    try:
        project_id = db.execute("INSERT INTO projects(workspace_id,name,code,description) VALUES (?,?,?,?) RETURNING id",
                                (workspace_id, name, code, description)).fetchone()["id"]
    except (sqlite3.IntegrityError, getattr(db, "integrity_error", sqlite3.IntegrityError)) as error:
        raise Problem("Project name or code already exists", 409) from error
    return project(db, project_id)


def workspaces(db, actor, human, trusted):
    result = []
    for row in db.execute("SELECT * FROM workspaces ORDER BY id"):
        scope = access.resolve(db, row["id"], actor, human, trusted)
        if scope:
            result.append(dict(row, role=scope.role, local_credentials=trusted and scope.admin))
    return result


def set_member(db, scope, args):
    actor = text(args.get("actor"), "Member", 80)
    kind = args.get("kind")
    role = args.get("role")
    if kind not in ("human", "agent") or role not in ("admin", "contributor", "reviewer", "viewer", "agent"):
        raise Problem("Invalid member type or role")
    if (kind == "agent") != (role == "agent"):
        raise Problem("Agent roles require an agent identity")
    if role == "admin" and scope.role != "owner":
        raise Problem("Only the owner can grant admin access", 403)
    key = (scope.workspace_id, actor, kind)
    previous = db.execute("SELECT role FROM memberships WHERE workspace_id=? AND actor=? AND kind=?", key).fetchone()
    if previous and previous["role"] in ("owner", "admin"):
        raise Problem("Protected administrator membership", 403)
    ids = args.get("project_ids", [])
    if not isinstance(ids, list):
        raise Problem("Expected an array of project IDs")
    ids = {number(item, "project ID") for item in ids}
    if not ids <= scope.projects:
        raise Problem("Project not found", 404)
    if role == "admin" and ids:
        raise Problem("Admins have access to every project")
    db.execute("INSERT INTO memberships VALUES (?,?,?,?) ON CONFLICT(workspace_id,actor,kind) DO UPDATE SET role=excluded.role",
               (*key, role))
    db.execute("DELETE FROM project_grants WHERE workspace_id=? AND actor=? AND kind=?", key)
    db.executemany("INSERT INTO project_grants VALUES (?,?,?,?)", [(*key, item) for item in ids])
    return dict(actor=actor, kind=kind, role=role, project_ids=sorted(ids))


def issue_fields(args, old):
    fields = {}
    for field, limit in (("title", 180), ("description", 2000), ("assignee", 80), ("acceptance_criteria", 2000)):
        value = args.get(field, old.get(field))
        if field in ("assignee", "acceptance_criteria") and value in (None, ""):
            fields[field] = None if field == "assignee" else ""
        else:
            fields[field] = text(value, field, limit)
    fields["priority"] = args.get("priority", old.get("priority", "Normal"))
    if fields["priority"] not in lifecycle.PRIORITIES:
        raise Problem("Unknown priority")
    return fields


def intervene(db, state, args, actor, action, run):
    issue = state["id"]
    reason = text(args.get("reason"), "Reason")
    if "version" in args and args["version"] != state["version"]:
        raise Problem("Issue changed. Reload it before editing.", 409)
    old = state["status"]
    status = args.get("status", old)
    if status not in lifecycle.STATUSES:
        raise Problem("Unknown status")
    fields = issue_fields(args, state)
    if run and fields["assignee"] != state["assignee"]:
        raise Problem("Release this run before reassigning", 409)
    if action == "dependency":
        blocker = number(args.get("blocker"), "blocker")
        target = db.execute("SELECT status FROM issues WHERE project_id=? AND id=?",
                            (state["project_id"], blocker)).fetchone()
        if not target:
            raise Problem("Blocker not found in this project", 404)
        if args.get("remove") is True:
            db.execute("DELETE FROM dependencies WHERE issue=? AND blocker=?", (issue, blocker))
            if old == "Blocked" and not state["blocked_reason"] and not lifecycle.unresolved(db, issue):
                status = "In progress" if run else "Ready"
        else:
            if lifecycle.cycle(db, issue, blocker):
                raise Problem("Blocking dependency cycle", 409)
            if old in ("Done", "Cancelled"):
                raise Problem("Reopen the issue before adding blockers", 409)
            db.execute("INSERT INTO dependencies VALUES (?,?) ON CONFLICT DO NOTHING", (issue, blocker))
            if target["status"] != "Done" and old in ("Ready", "In progress", "In review"):
                status = "Blocked"
    if status != old:
        allowed = {"Backlog": ("Ready", "Cancelled"), "Ready": ("Backlog", "Blocked", "Cancelled"),
                   "In progress": ("In review", "Blocked", "Cancelled"),
                   "In review": ("In progress", "Blocked", "Cancelled"),
                   "Blocked": ("Ready", "In progress", "Cancelled"),
                   "Done": ("Ready",), "Cancelled": ("Ready",)}
        if status not in allowed[old] or (status == "In progress" and not run) or (status == "Ready" and run):
            raise Problem("Invalid transition for this issue", 409)
        if status in ("Ready", "In progress") and lifecycle.unresolved(db, issue):
            raise Problem("Resolve blocking dependencies first", 409)
        if status == "Cancelled" and run:
            db.execute("UPDATE runs SET ended=?,end_reason='cancelled' WHERE id=?", (leases.now(), run))
        if old == "Done" and db.execute("""SELECT 1 FROM dependencies d JOIN issues i ON i.id=d.issue
                                           WHERE d.blocker=? AND i.status IN ('Done','In progress','In review')""",
                                        (issue,)).fetchone():
            raise Problem("Reopen or block dependent work first", 409)
    blocked = state["blocked_reason"] if status == "Blocked" else None
    if status == "Blocked" and old != status and action == "update_issue":
        blocked = reason
    db.execute("""UPDATE issues SET title=?,description=?,assignee=?,priority=?,acceptance_criteria=?,
                  status=?,blocked_reason=?,version=version+1 WHERE id=?""",
               (fields["title"], fields["description"], fields["assignee"], fields["priority"],
                fields["acceptance_criteria"], status, blocked, issue))
    if old == "Done" and status != old:
        db.execute("UPDATE issues SET outcome=NULL WHERE id=?", (issue,))
        db.execute("""UPDATE issues SET status='Blocked',version=version+1 WHERE status='Ready'
                      AND id IN (SELECT issue FROM dependencies WHERE blocker=?)""", (issue,))
    changes = {key: value for key, value in fields.items() if value != state[key]}
    details = dict(previous_status=old, status=status, changes=changes)
    if action == "dependency":
        details.update(blocker=blocker, removed=args.get("remove") is True)
    event = lifecycle.change(db, issue, run, actor, reason, **details)
    return {"id": event, "version": state["version"] + 1, "status": status}


def execute(action, args, actor, human=False, *, trusted=True, request_key=None, request_id=None, local_setup=False):
    if not isinstance(args, dict):
        raise Problem("Expected an object")
    with closing(connect()) as db, db:
        if action not in ("list_projects", "list_workspaces"):
            leases.expire_due(db)
        writing = action not in ("list_workspaces", "list_projects", "get_project", "list_issues",
                                 "get_issue", "get_graph", "get_decision", "get_context", "get_record", "list_members", "list_credentials",
                                 "get_export", "list_audit", "list_agents")
        db.execute("BEGIN IMMEDIATE" if writing else "BEGIN")
        if isinstance(actor, credentials.Credential):
            identity = actor.identity(db)
            if not identity or human:
                raise Problem("Invalid or expired credential", 401)
            bound_workspace, actor = identity
            trusted = False
            if action == "list_workspaces":
                return [row for row in workspaces(db, actor, False, False) if row["id"] == bound_workspace]
            if args.get("workspace_id", bound_workspace) != bound_workspace:
                raise Problem("Workspace not found", 404)
            args = dict(args, workspace_id=bound_workspace)
        actor = text(actor, "Actor", 80)
        if action == "list_workspaces":
            return workspaces(db, actor, human, trusted)
        workspace_id = number(args.get("workspace_id", 1), "workspace_id")
        scope = access.resolve(db, workspace_id, actor, human, trusted)
        if not scope:
            raise Problem("Workspace not found", 404)
        if local_setup and action in ("create_project", "create_issue"):
            if (human or not trusted or args.get("workspace_id") != 1 or
                    db.execute("SELECT 1 FROM memberships WHERE workspace_id=1 AND actor=? AND kind='agent'",
                               (actor,)).fetchone()):
                raise Problem("Setup requires an unrestricted local agent in workspace 1", 403)
            if action == "create_issue" and "project_id" not in args:
                raise Problem("Project ID required")
            scope = access.Access(workspace_id, "admin", scope.projects)

        def apply():
            setup_action = local_setup and action in ("create_project", "create_issue")
            result = perform(db, action, args, actor, human or setup_action, trusted, scope)
            if writing:
                issue = args.get("issue", result.get("issue"))
                project_id = args.get("project_id", result.get("project_id"))
                if issue:
                    project_id = db.execute("SELECT project_id FROM issues WHERE id=?", (issue,)).fetchone()["project_id"]
                if action == "create_project":
                    project_id = result["id"]
                workspace = result["id"] if action == "create_workspace" else workspace_id
                target = result.get("id", result.get("actor", issue))
                audit(db, workspace, project_id, issue, actor, "human" if human else "agent", action,
                      str(target) if target is not None else None, leases.now(), request_id or uuid.uuid4().hex)
            return result
        if request_key is None:
            return apply()
        if not writing or action == "issue_credential":
            raise Problem("Idempotency keys are unavailable for this operation")
        key = text(request_key, "Idempotency key", 128)
        identity = (workspace_id, actor, "human" if human else "agent", key)
        fingerprint = hashlib.sha256(json.dumps([action, args], sort_keys=True).encode()).hexdigest()
        cached = db.execute("""SELECT fingerprint,response FROM idempotency
            WHERE workspace_id=? AND actor=? AND kind=? AND request_key=?""", identity).fetchone()
        if cached:
            if cached["fingerprint"] != fingerprint:
                raise Problem("Idempotency key already used with different input", 409)
            if "issue" in args:
                row = db.execute("SELECT project_id FROM issues WHERE id=?", (args["issue"],)).fetchone()
                if not row or row["project_id"] not in scope.projects:
                    raise Problem("Issue not found", 404)
            if "project_id" in args and args["project_id"] not in scope.projects:
                raise Problem("Project not found", 404)
            return json.loads(cached["response"])
        result = apply()
        db.execute("INSERT INTO idempotency VALUES (?,?,?,?,?,?,?)",
                   (*identity, fingerprint, json.dumps(result), leases.now()))
        return result


def perform(db, action, args, actor, human, trusted, scope):
    workspace_id = scope.workspace_id
    if action == "create_workspace":
        if not human:
            raise Problem("Workspace creation unavailable", 403)
        name = text(args.get("name"), "Workspace name", 80)
        workspace_id = db.execute("INSERT INTO workspaces(name) VALUES (?) RETURNING id", (name,)).fetchone()["id"]
        db.execute("INSERT INTO memberships VALUES (?,?,'human','owner')", (workspace_id, actor))
        return dict(id=workspace_id, name=name, role="owner")
    if action in ("list_members", "set_member", "create_project") and not scope.admin:
        raise Problem("Workspace administrator required", 403)
    if action in ("issue_credential", "list_credentials", "revoke_credential"):
        if not trusted or not scope.admin:
            raise Problem("Local administrator required", 403)
        if action == "list_credentials":
            return credentials.listing(db, workspace_id)
        if action == "revoke_credential":
            key = number(args.get("credential"), "credential")
            result = db.execute("""UPDATE credentials SET revoked_at=COALESCE(revoked_at,?)
                                   WHERE workspace_id=? AND id=?""", (leases.now(), workspace_id, key))
            if not result.rowcount:
                raise Problem("Credential not found", 404)
            return {"id": key, "revoked": True}
        agent = text(args.get("actor"), "Agent", 80)
        member = access.resolve(db, workspace_id, agent, False, False)
        if not member or not member.projects:
            raise Problem("Assign the agent to at least one project first")
        days = args.get("lifetime_days")
        if days is not None and (type(days) is not int or not 1 <= days <= 365):
            raise Problem("Lifetime must be 1–365 days or null")
        return credentials.issue(db, workspace_id, agent, days)
    if action == "list_audit":
        if not scope.admin:
            raise Problem("Workspace administrator required", 403)
        return [dict(row) for row in db.execute(
            "SELECT * FROM audit_log WHERE workspace_id=? ORDER BY id DESC LIMIT 100", (workspace_id,))]
    if action == "list_members":
        members = []
        for row in db.execute("SELECT actor,kind,role FROM memberships WHERE workspace_id=? ORDER BY actor", (workspace_id,)):
            member = dict(row)
            member["project_ids"] = sorted(access.resolve(db, workspace_id, row["actor"], row["kind"] == "human", False).projects)
            members.append(member)
        return members
    if action == "set_member":
        return set_member(db, scope, args)
    if action == "list_projects":
        return [dict(row) for row in db.execute("SELECT * FROM projects WHERE workspace_id=? ORDER BY name", (workspace_id,))
                if row["id"] in scope.projects]
    project_id = None
    if "project_id" in args:
        project_id = number(args["project_id"], "project_id")
        if project_id not in scope.projects:
            raise Problem("Project not found", 404)
        if action == "get_project":
            return project(db, project_id)
    elif action == "get_project":
        raise Problem("Project ID required")
    if action == "list_agents":
        if not project_id:
            raise Problem("Project ID required")
        return [dict(row) for row in db.execute("""
            SELECT actor FROM project_grants WHERE project_id=? AND kind='agent'
            UNION SELECT assignee FROM issues WHERE project_id=? AND assignee IS NOT NULL
            UNION SELECT r.agent FROM runs r JOIN issues i ON i.id=r.issue WHERE i.project_id=?
            ORDER BY actor""", (project_id, project_id, project_id))]
    if "issue" in args or action in ("get_context", "get_record"):
        issue = number(args.get("issue"), "issue")
        row = db.execute("SELECT project_id FROM issues WHERE id=?", (issue,)).fetchone()
        if not row or row["project_id"] not in scope.projects or (project_id and row["project_id"] != project_id):
            raise Problem("Issue not found", 404)
    if action == "list_issues":
        status = args.get("status")
        if status is not None and status not in lifecycle.STATUSES:
            raise Problem("Invalid status")
        before = number(args["before"], "before") if "before" in args else None
        limit = number(args.get("limit", 100), "limit")
        if limit > 100:
            raise Problem("Limit must be at most 100")
        if not scope.projects:
            return []
        placeholders = ",".join("?" for _ in scope.projects)
        return [dict(row) for row in db.execute(f"""
            SELECT i.id, p.workspace_id, i.project_id, p.code || '-' || i.number AS key,
                i.title, i.status, i.priority, i.assignee, i.version, r.agent,
                (SELECT agent FROM runs WHERE issue=i.id ORDER BY attempt DESC LIMIT 1) AS last_agent,
                (SELECT started FROM runs WHERE issue=i.id ORDER BY attempt DESC LIMIT 1) AS last_started,
                latest.id AS decision_id, latest.title AS decision_title, choice.label AS selected,
                (SELECT a.label FROM alternatives a
                 WHERE a.record=latest.id AND a.disposition='discarded' ORDER BY a.position LIMIT 1) AS discarded,
                (SELECT a.label FROM alternatives a
                 WHERE a.record=latest.id AND a.disposition='considered' ORDER BY a.position LIMIT 1) AS considered,
                (SELECT COUNT(*) FROM events e WHERE e.issue=i.id AND e.kind='record_decision') AS decisions,
                (SELECT COUNT(*) FROM events e JOIN decisions d ON d.id=e.id
                 WHERE e.issue=i.id AND COALESCE(
                     (SELECT verdict FROM reviews WHERE decision=d.id ORDER BY id DESC LIMIT 1),
                     CASE WHEN d.review_required THEN 'Pending' END
                 ) IN ('Pending','Changes requested')) AS pending
            FROM issues i JOIN projects p ON p.id=i.project_id
            LEFT JOIN runs r ON r.issue=i.id AND r.ended IS NULL
            LEFT JOIN decisions latest ON latest.id=(SELECT e.id FROM events e JOIN decisions d ON d.id=e.id
                WHERE e.issue=i.id ORDER BY CASE WHEN d.impact IS NULL THEN 1 ELSE 0 END, e.id DESC LIMIT 1)
            LEFT JOIN alternatives choice ON choice.record=latest.id AND choice.disposition='selected'
            WHERE i.project_id IN ({placeholders}) AND (CAST(? AS TEXT) IS NULL OR i.status=?) AND (CAST(? AS INTEGER) IS NULL OR i.project_id=?)
              AND (CAST(? AS INTEGER) IS NULL OR i.id < ?)
            ORDER BY i.id DESC LIMIT ?""", (*scope.projects, status, status, project_id, project_id,
                                                before, before, limit))]
    if action == "get_context":
        return read(db, number(args.get("issue"), "issue"), project_id, summary=True)
    if action == "get_record":
        records = history(db, issue, number(args.get("record"), "record"))
        if not records:
            raise Problem("Record not found", 404)
        return records[0]
    if action in ("get_issue", "get_graph", "get_decision", "get_export"):
        state = read(db, number(args.get("issue"), "issue"), project_id)
        if action == "get_graph":
            return graph(state)
        if action == "get_decision":
            detail = decision_detail(state, number(args.get("decision"), "decision"))
            return dict(detail, workspace_id=workspace_id, project_id=state["project_id"], issue_key=state["key"])
        state["graph"] = graph(state)
        if action == "get_export":
            state["audit"] = [dict(row) for row in db.execute(
                "SELECT * FROM audit_log WHERE issue=? AND workspace_id=? ORDER BY id", (state["id"], workspace_id))]
            if args.get("format") == "markdown":
                return {"markdown": markdown(state)}
            if args.get("format", "json") != "json":
                raise Problem("Format must be json or markdown")
        return state
    if human != (action in ("review", "create_issue", "create_project", "update_issue", "dependency")):
        raise Problem("Action unavailable for this actor", 403)
    if action == "create_project":
        return create_project(db, args, workspace_id)
    if action == "review" and scope.role not in ("owner", "admin", "reviewer"):
        raise Problem("Reviewer access required", 403)
    if action == "create_issue":
        if scope.role not in ("owner", "admin", "contributor", "reviewer"):
            raise Problem("Contributor access required", 403)
        project_id = project_id or 1
        if project_id not in scope.projects:
            raise Problem("Project not found", 404)
        fields = issue_fields(args, {})
        status = args.get("status", "Ready")
        if status not in ("Ready", "Backlog"):
            raise Problem("New issues start in Backlog or Ready")
        issue = db.execute("""
            INSERT INTO issues(project_id, number, title, description, priority, assignee, acceptance_criteria, status)
            SELECT ?, COALESCE(MAX(number), 0) + 1, ?, ?, ?, ?, ?, ? FROM issues WHERE project_id=? RETURNING id
            """, (project_id, fields["title"], fields["description"], fields["priority"],
                  fields["assignee"], fields["acceptance_criteria"], status, project_id)).fetchone()["id"]
        return {"issue": issue, "project_id": project_id}
    issue = number(args.get("issue"), "issue")
    state = read(db, issue, project_id)
    records = state["records"]
    plans = [r for r in records if r["kind"] == "record_plan"]
    decisions = [r for r in records if r["kind"] == "record_decision"]
    reviews = {r["decision"]: r for r in records if r["kind"] == "review"}
    active = state["runs"][-1] if state["runs"] and not state["runs"][-1]["ended"] else None
    run = active["id"] if active else None
    if action in ("update_issue", "dependency"):
        if scope.role == "viewer":
            raise Problem("Contributor access required", 403)
        return intervene(db, state, args, actor, action, run)
    if action == "claim_issue":
        if state["status"] != "Ready" or lifecycle.unresolved(db, issue) or state["assignee"] not in (None, actor):
            raise Problem("Issue is unavailable", 409)
        run = uuid.uuid4().hex
        started = leases.now()
        expires = leases.deadline(started)
        db.execute("INSERT INTO runs(id,issue,agent,started,lease_expires_at,attempt) VALUES (?,?,?,?,?,?)",
                   (run, issue, actor, started, expires, len(state["runs"]) + 1))
        db.execute("UPDATE issues SET status='In progress',version=version+1 WHERE id=?", (issue,))
        return {"issue": issue, "run": run, "project_id": state["project_id"], "lease_expires_at": expires}
    if action == "review":
        target = number(args.get("decision"), "decision")
        if not any(d["id"] == target for d in decisions):
            raise Problem("Decision not found", 404)
        if state["status"] in ("Done", "Cancelled"):
            raise Problem("Issue already completed", 409)
        verdict = args.get("verdict")
        if verdict not in ("Approved", "Changes requested", "Waived"):
            raise Problem("Invalid verdict")
        previous = reviews.get(target, {}).get("id")
        if previous != args.get("previous"):
            raise Problem("Review changed. Refresh and try again.", 409)
        body = dict(decision=target, verdict=verdict, reason=text(args.get("reason"), "Reason"))
        if state["status"] == "In review" and verdict == "Changes requested":
            db.execute("UPDATE issues SET status='In progress',version=version+1 WHERE id=?", (issue,))
    else:
        if not active or args.get("run") != run or actor != active["agent"]:
            raise Problem("Active run required", 409)
        timestamp = leases.now()
        if active["lease_expires_at"] <= timestamp:
            raise Problem("Lease expired", 409)
        if action == "heartbeat":
            expires = leases.deadline(timestamp)
            db.execute("UPDATE runs SET last_heartbeat=?,lease_expires_at=? WHERE id=?",
                       (timestamp, expires, run))
            return {"run": run, "lease_expires_at": expires}
        if action == "request_review":
            if state["status"] != "In progress":
                raise Problem("Issue must be in progress", 409)
            db.execute("UPDATE issues SET status='In review',version=version+1 WHERE id=?", (issue,))
            return {"id": lifecycle.change(db, issue, run, actor, text(args.get("reason"), "Reason"),
                                           previous_status="In progress", status="In review")}
        if state["status"] == "Blocked" and action != "release_issue":
            raise Problem("Issue is blocked", 409)
        current = plans[-1]["id"] if plans else None
        if action == "record_plan":
            if "previous" not in args or args["previous"] != current:
                raise Problem("Plan changed. Read the issue first.", 409)
            body = dict(choice(args), previous=current, revision=len(plans)+1)
        elif action == "record_decision":
            if not current or args.get("plan") != current:
                raise Problem("Select the current plan first", 409)
            required = args.get("review_required", False)
            if type(required) is not bool:
                raise Problem("review_required must be boolean")
            origin = args.get("origin")
            if origin not in (None, "agent_inferred", "agent_proposed", "human_specified", "human_delegated"):
                raise Problem("Invalid decision origin")
            supersedes = args.get("supersedes")
            if supersedes is not None:
                decision_detail(state, number(supersedes, "supersedes"))
            body = dict(choice(args), title=text(args.get("title"), "Title", 180),
                        plan=current, review_required=required, context=optional(args, "context"),
                        impact=optional(args, "impact"), origin=origin, supersedes=supersedes)
        elif action == "add_evidence":
            target = args.get("decision")
            if target is not None:
                decision_detail(state, number(target, "decision"))
            uri = optional(args, "uri")
            if uri:
                parsed = urlsplit(uri)
                if parsed.scheme not in ("http", "https") or not parsed.netloc:
                    raise Problem("Expected an HTTP or HTTPS evidence link")
            body = dict(summary=text(args.get("summary"), "Evidence"), decision=target, uri=uri)
            if "alternative_id" in args:
                option = text(args["alternative_id"], "Alternative ID", 80)
                if target is None or not any(a["id"] == option for a in decision_detail(state, target)["alternatives"]):
                    raise Problem("Alternative must belong to the linked decision")
                body["alternative_id"] = option
            if "test_results" in args:
                counts = args["test_results"]
                if not isinstance(counts, dict) or not counts or set(counts) - {"passed", "failed", "skipped"}:
                    raise Problem("Supply passed, failed or skipped test counts")
                if any(type(n) is not int or not 0 <= n <= 2**31-1 for n in counts.values()):
                    raise Problem("Test counts must be nonnegative integers")
                body["test_results"] = counts
            for field in ("commit", "artifact"):
                if field in args:
                    body[field] = text(args[field], field.title(), 200)
        elif action in ("release_issue", "complete_issue"):
            done = action == "complete_issue"
            body = dict(follow_up=text(args.get("follow_up"), "Follow-up"))
            if done:
                if lifecycle.unresolved(db, issue):
                    raise Problem("Resolve blocking dependencies first", 409)
                for decision in decisions:
                    verdict = reviews.get(decision["id"], {}).get("verdict")
                    if verdict == "Changes requested" or (decision["review_required"] and not verdict):
                        raise Problem("Resolve outstanding reviews first", 409)
                if not any(r["kind"] == "add_evidence" and r["run"] == run for r in records):
                    raise Problem("Add evidence for this run first", 409)
                body["outcome"] = text(args.get("outcome"), "Outcome")
                disclosure = args.get("decision_disclosure", "reported" if decisions else "not reported")
                if disclosure not in (("reported",) if decisions else ("none reported", "not reported")):
                    raise Problem("Disclosure must match the recorded decisions")
                body["decision_disclosure"] = disclosure
            db.execute("UPDATE runs SET ended=?,end_reason=? WHERE id=?",
                       (timestamp, "completed" if done else "released", run))
            next_status = "Done" if done else "Ready"
            if not done and (state["blocked_reason"] or lifecycle.unresolved(db, issue)):
                next_status = "Blocked"
            db.execute("UPDATE issues SET status=?,outcome=?,follow_up=?,version=version+1 WHERE id=?",
                       (next_status, body.get("outcome"), body["follow_up"], issue))
            if done:
                lifecycle.refresh_dependents(db, issue)
        else:
            raise Problem("Unknown action", 404)
    return {"id": save_event(db, issue, run, action, actor, leases.now(), body)}
