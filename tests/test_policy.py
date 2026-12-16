import httpx
import pytest
from agent_iam.policy import PolicyClient, PolicyUnavailable


def test_opa_failure_and_malformed_response_fail_closed():
    for payload in [
        {},
        {"result": {"decision": "allow"}},
        {"result": {"decision": "maybe", "reason": "ok", "policy_version": "v1"}},
    ]:
        client = PolicyClient(
            "http://opa",
            httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=payload))),
        )
        with pytest.raises(PolicyUnavailable):
            client.decide({})


def test_opa_denial_is_preserved():
    client = PolicyClient(
        "http://opa",
        httpx.Client(
            transport=httpx.MockTransport(
                lambda r: httpx.Response(
                    200,
                    json={
                        "result": {
                            "decision": "deny",
                            "reason": "department_mismatch",
                            "policy_version": "v1",
                        }
                    },
                )
            )
        ),
    )
    assert client.decide({}).decision == "deny"


def test_real_policy_against_independent_cases(real_policy):
    import json
    from pathlib import Path
    from agent_iam.seed import RESOURCES

    resources = {r[0]: {"id": r[0], "department": r[1], "classification": r[2]} for r in RESOURCES}
    for case in json.loads(Path("evaluation/cases.json").read_text()):
        result = real_policy.decide(
            {
                "agent": {
                    "id": "test",
                    "role": "reader",
                    "department": case["department"],
                    "enabled": case["enabled"],
                },
                "resource": resources[case["resource"]],
                "action": case["action"],
            }
        )
        assert result.decision == case["expected"], case["id"]


@pytest.mark.parametrize("context", [{}, {"agent": {"department": "finance"}}, {"action": "delete"}])
def test_real_policy_denies_invalid_context(real_policy, context):
    assert real_policy.decide(context).decision == "deny"
