"""Build graph edges only from recorded relationships."""
def graph(state):
    records = state["records"]
    nodes = []
    edges = []
    superseded = {row["previous"] for row in records if row["kind"] == "record_plan"}
    superseded.update(row["supersedes"] for row in records if row["kind"] == "record_decision")
    reviews = {row["decision"]: row["verdict"] for row in records if row["kind"] == "review"}
    for record in records:
        kind = record["kind"]
        if kind not in ("record_plan", "record_decision"):
            continue
        key = record["id"]
        decision = kind == "record_decision"
        label = record["title"] if decision else f"Plan {record['revision']}"
        node = dict(id=str(key), record=key, kind="decision" if decision else "plan", label=label,
                    state="superseded" if key in superseded else "selected", actor=record["actor"],
                    created=record["created"], run=record["run"])
        if decision:
            node["review_state"] = reviews.get(key, "Pending" if record["review_required"] else "Unreviewed")
            edges.append(dict(source=str(record["plan"]), target=str(key), kind="decision"))
        nodes.append(node)
        previous = record.get("supersedes") if decision else record["previous"]
        if previous is not None:
            edges.append(dict(source=str(previous), target=str(key), kind="superseded_by"))
        for option in record["alternatives"]:
            option_id = f"{key}:{option['id']}"
            nodes.append(dict(id=option_id, record=key, kind="alternative", label=option["label"],
                              state=option["disposition"], retrospective=option["retrospective"]))
            edges.append(dict(source=str(key), target=option_id, kind="alternative"))
    return dict(issue=state["id"], project_id=state["project_id"], workspace_id=state["workspace_id"],
                nodes=nodes, edges=edges)
