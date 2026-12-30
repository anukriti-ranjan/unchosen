"""Review an issue from a local terminal."""
import argparse

from .auth import require_local
from .database import setup
from .exports import option_timing
from .service import Problem, execute


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("issue", type=int)
    parser.add_argument("--reviewer", default="Local reviewer")
    parser.add_argument("--decision", type=int)
    parser.add_argument("--verdict", choices=["Approved", "Changes requested", "Waived"])
    parser.add_argument("--reason")
    args = parser.parse_args()
    require_local()
    setup()
    item = execute("get_issue", {"issue": args.issue}, args.reviewer, human=True)
    records = item["records"]
    if args.decision or args.verdict or args.reason:
        if not all((args.decision, args.verdict, args.reason)):
            parser.error("Provide --decision, --verdict and --reason together")
        previous = next((r["id"] for r in reversed(records)
                         if r["kind"] == "review" and r["decision"] == args.decision), None)
        execute("review", dict(decision=args.decision, issue=args.issue, verdict=args.verdict,
                               reason=args.reason, previous=previous), args.reviewer, human=True)
        print("Review saved")
        return
    print(f'{item["key"]}  {item["title"]}  ·  {item["status"]}\n{item["description"]}')
    latest_plan = next((r["id"] for r in reversed(records) if r["kind"] == "record_plan"), None)
    for record in records:
        print(f'\n#{record["id"]}  {record["actor"]}  {record["created"]}')
        if "selected" in record:
            label = record.get("title")
            if not label:
                status = "Selected" if record["id"] == latest_plan else "Superseded"
                label = f'Plan {record["revision"]} · {status}'
            print(f'{label} → {record["selected"]}\n{record["rationale"]}')
            for option in record["alternatives"]:
                if option["disposition"] == "selected":
                    continue
                notes = option["reason"] or option["trade_offs"] or ""
                print(f'  {option["disposition"].title()} · {option["label"]} · {option_timing(option)}')
                if notes:
                    print(f'  {notes}')
            if len(record["alternatives"]) == 1:
                print("  Alternatives · none reported")
            if record.get("review_required"):
                print("  Review required")
        elif record["kind"] == "review":
            print(f'#{record["decision"]}  {record["verdict"]} — {record["reason"]}')
        else:
            print(record.get("summary") or record.get("outcome") or "Handoff")
            if "follow_up" in record:
                print("Follow-up ·", record["follow_up"])


if __name__ == "__main__":
    try:
        main()
    except Problem as error:
        raise SystemExit(str(error))
