"""Scoped issue exports with public decision justifications and review history."""
from html import escape


def safe(value):
    return escape(str(value), quote=False).replace("\n", " ").replace("\r", " ")


def option_timing(option):
    if option["retrospective"] is True:
        return "retrospective"
    if option["retrospective"] is False:
        return "agent reports considering it at the time"
    return "timing unknown"


def markdown(item):
    lines = [f"# {item['key']} · {safe(item['title'])}", "", safe(item["description"]), "",
             f"**Status** {item['status']} · **Priority** {item['priority']}",
             f"**Decision disclosure** {item['decision_disclosure']}"]
    if item["acceptance_criteria"]:
        lines.extend(["", "## Acceptance criteria", "", safe(item["acceptance_criteria"])])
    for record in item["records"]:
        kind = record["kind"]
        lines.extend(["", f"## {kind.replace('_', ' ').title()} #{record['id']}", "",
                      f"{safe(record['actor'])} · {record['created']}", ""])
        if kind in ("record_plan", "record_decision"):
            lines.extend([safe(record.get("title", record["selected"])), "", safe(record["rationale"]), ""])
            for option in record["alternatives"]:
                label = option["disposition"]
                if label != "selected" or option["retrospective"] is not None:
                    label += " · " + option_timing(option)
                notes = " · ".join(safe(option[k]) for k in ("description", "trade_offs", "reason") if option[k])
                lines.append(f"- **{label}** {safe(option['label'])}" + (" · " + notes if notes else ""))
                for name, value in option["dimensions"].items():
                    lines.append(f"  - {safe(name)} · {safe(value)}")
            if len(record["alternatives"]) == 1:
                lines.append("- Other alternatives · none reported")
        elif kind == "review":
            lines.append(f"Decision #{record['decision']} · {record['verdict']} · {safe(record['reason'])}")
        elif kind == "add_evidence":
            lines.append(safe(record["summary"]))
            for field in ("alternative_id", "commit", "artifact"):
                if field in record:
                    lines.append(f"{field.replace('_', ' ').title()} · {safe(record[field])}")
            for name, value in record.get("test_results", {}).items():
                lines.append(f"{value} {name}")
            if record.get("uri"):
                lines.append(safe(record["uri"]))
        elif kind == "issue_change":
            if "status" in record:
                lines.append(f"{record['status']} · {safe(record['reason'])}")
            else:
                lines.append(f"Decision disclosure · {safe(record['decision_disclosure'])}")
        else:
            if record.get("outcome"):
                lines.append(safe(record["outcome"]))
            lines.append("Follow-up · " + safe(record["follow_up"]))
    lines.extend(["", "## Audit history", ""])
    for event in item["audit"]:
        lines.append(f"- {event['created']} · {safe(event['actor'])} · {event['action']}")
    return "\n".join(lines) + "\n"
