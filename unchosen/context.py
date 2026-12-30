"""Small, resumable issue summaries with references to the full records."""

from .database import retrospective_flag


def handoff(db, item):
    issue = item["id"]
    result = {key: item[key] for key in ("id", "key", "workspace_id", "project_id", "title", "status")}
    result["blockers"] = [dict(row) for row in db.execute("""
        SELECT i.id, i.status FROM dependencies d JOIN issues i ON i.id=d.blocker
        WHERE d.issue=? AND i.status<>'Done' ORDER BY i.id LIMIT 10""", (issue,))]
    result["blocked_reason"] = item["blocked_reason"]
    result["acceptance_criteria"] = item["acceptance_criteria"][:500]
    result["description"] = item["description"][:500]
    result["follow_up"] = (item["follow_up"] or "")[:500]
    runs = db.execute("""SELECT id, agent, started, ended, end_reason, lease_expires_at
                         FROM runs WHERE issue=? ORDER BY attempt DESC LIMIT 2""", (issue,)).fetchall()
    result["latest_run"] = dict(runs[0]) if runs else None
    if len(runs) == 2:
        result["previous_run"] = dict(runs[1])
    plan = db.execute("""
        SELECT p.id, p.revision, a.label AS selected, substr(p.rationale,1,400) AS rationale
        FROM plans p JOIN events e ON e.id=p.id JOIN alternatives a ON a.record=p.id
        WHERE e.issue=? AND a.disposition='selected' ORDER BY p.id DESC LIMIT 1
    """, (issue,)).fetchone()
    result["plan"] = dict(plan) if plan else None
    decisions = db.execute("""
        SELECT d.id, d.title, a.label AS selected, e.actor, e.run, substr(d.rationale,1,300) AS rationale,
            COALESCE((SELECT verdict FROM reviews WHERE decision=d.id ORDER BY id DESC LIMIT 1),
                CASE WHEN d.review_required THEN 'Pending' ELSE 'Unreviewed' END) AS review_state
        FROM decisions d JOIN events e ON e.id=d.id JOIN alternatives a ON a.record=d.id
        WHERE e.issue=? AND a.disposition='selected'
        ORDER BY review_state IN ('Pending','Changes requested') DESC, d.id DESC LIMIT 5
    """, (issue,))
    result["decisions"] = [dict(row) for row in decisions]
    for decision in result["decisions"]:
        options = db.execute("""
            SELECT label, disposition, retrospective, substr(reason,1,200) AS reason,
                   substr(trade_offs,1,200) AS trade_offs
            FROM alternatives WHERE record=? AND disposition<>'selected'
            ORDER BY CASE WHEN disposition='discarded' THEN 0 ELSE 1 END, position LIMIT 2
        """, (decision["id"],))
        decision["alternatives"] = [dict(row, retrospective=retrospective_flag(row["retrospective"])) for row in options]
    evidence = db.execute("""
        SELECT v.id, v.decision, substr(v.summary,1,250) AS summary
        FROM evidence v JOIN events e ON e.id=v.id WHERE e.issue=? ORDER BY v.id DESC LIMIT 3
    """, (issue,))
    result["evidence"] = [dict(row) for row in evidence]
    result["record_count"] = db.execute("SELECT COUNT(*) AS total FROM events WHERE issue=?", (issue,)).fetchone()["total"]
    return result
