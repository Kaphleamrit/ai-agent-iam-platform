from agent_iam.evaluation import evaluate


def test_independent_evaluation_reports_measured_results(real_policy):
    report = evaluate(real_policy)
    assert report["total"] == 12
    assert report["accuracy"] == 1.0
    assert report["false_allows"] == 0
    assert report["false_denials"] == 0
    assert report["review_routing_accuracy"] == 1.0
    assert report["scope"] == "policy fixtures; not model quality or end-to-end identity validation"


def test_enforcement_report_covers_failures_and_execution(real_policy):
    from agent_iam.boundary_evaluation import evaluate_boundaries

    report = evaluate_boundaries(real_policy)
    assert report["total"] >= 12
    assert report["accuracy"] == 1.0
    assert report["false_allows"] == 0
    rows = {row["id"]: row for row in report["cases"]}
    for name in [
        "expired_token",
        "spoofed_attributes",
        "malformed_call",
        "approval_replay",
        "denied_request_approval",
        "policy_unavailable",
        "identity_unavailable",
    ]:
        assert rows[name]["passed"] is True
        assert rows[name]["data_returned"] is False
    assert rows["approved_execution"]["data_returned"] is True
