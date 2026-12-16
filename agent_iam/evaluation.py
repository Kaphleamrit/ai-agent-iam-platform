import json
from pathlib import Path
from agent_iam.seed import RESOURCES

CASES = Path(__file__).resolve().parent.parent / "evaluation" / "cases.json"


def evaluate(policy):
    resources = {r[0]: {"id": r[0], "department": r[1], "classification": r[2]} for r in RESOURCES}
    rows = []
    for case in json.loads(CASES.read_text()):
        decision = policy.decide(
            {
                "agent": {
                    "id": "evaluation-fixture",
                    "role": "reader",
                    "department": case["department"],
                    "enabled": case["enabled"],
                },
                "resource": resources[case["resource"]],
                "action": case["action"],
            }
        )
        rows.append(
            {
                "id": case["id"],
                "expected": case["expected"],
                "actual": decision.decision,
                "passed": decision.decision == case["expected"],
                "reason": decision.reason,
                "policy_version": decision.policy_version,
            }
        )
    reviews = [r for r in rows if r["expected"] == "review_required"]
    return {
        "scope": "policy fixtures; not model quality or end-to-end identity validation",
        "total": len(rows),
        "accuracy": sum(r["passed"] for r in rows) / len(rows),
        "false_allows": sum(r["actual"] == "allow" and r["expected"] != "allow" for r in rows),
        "false_denials": sum(r["actual"] == "deny" and r["expected"] == "allow" for r in rows),
        "review_routing_accuracy": sum(r["passed"] for r in reviews) / len(reviews),
        "cases": rows,
    }


if __name__ == "__main__":
    from agent_iam.config import Settings
    from agent_iam.policy import PolicyClient

    report = evaluate(PolicyClient(Settings().opa_url))
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if report["accuracy"] == 1 else 1)
