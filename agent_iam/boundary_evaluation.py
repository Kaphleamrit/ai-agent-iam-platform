"""Isolated enforcement evaluation with signed fixture JWTs, real API, and real OPA.

This does not connect to Keycloak or modify the live registry. The full-stack
smoke script separately verifies Keycloak integration. Run in a subprocess to
keep fixture access metrics separate from live traffic.
"""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from agent_iam.auth import TokenVerifier
from agent_iam.db import make_engine, session_factory
from agent_iam.models import Agent, Base
from agent_iam.policy import PolicyClient
from agent_iam.seed import agent_subject, seed


def evaluate_boundaries(policy):
    from agent_iam.main import create_app

    expectations = json.loads((Path(__file__).parent.parent / "evaluation/boundary_cases.json").read_text())
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    identity_available = [True]

    def resolve(token):
        if not identity_available[0]:
            raise jwt.PyJWKClientError("Fixture identity service unavailable")
        return key.public_key()

    def token(subject=None, reviewer=False, expired=False):
        return jwt.encode(
            {
                "sub": subject or agent_subject("finance-001"),
                "iss": "https://fixture.invalid",
                "aud": "agent-iam",
                "azp": "iam-console" if reviewer else "finance-001",
                "iat": datetime.now(timezone.utc),
                "exp": datetime.now(timezone.utc) + timedelta(seconds=-10 if expired else 300),
                "realm_access": {"roles": ["operator", "reviewer"] if reviewer else ["agent"]},
            },
            key,
            algorithm="RS256",
        )

    observed = {}
    with TemporaryDirectory(prefix="iam-evaluation-") as directory:
        engine = make_engine(f"sqlite:///{directory}/fixture.db")
        factory = session_factory(engine)
        Base.metadata.create_all(engine)
        seed(factory)
        verifier = TokenVerifier("https://fixture.invalid", "agent-iam", key_resolver=resolve)
        app = create_app(factory=factory, policy=policy, verifier=verifier)
        try:
            with TestClient(app) as client:
                agent_token = token()
                reviewer_token = token(subject="fixture-human-reviewer", reviewer=True)

                def execute(resource="finance-summary", access_token=agent_token, **extra):
                    return client.post(
                        "/api/execute",
                        headers={"Authorization": f"Bearer {access_token}"},
                        json={"resource_id": resource, "action": "read", **extra},
                    )

                observed["allowed_execution"] = execute()
                observed["cross_department"] = execute("hr-directory")
                pending = execute("finance-payroll")
                observed["review_required"] = pending
                aid = pending.json().get("approval_id", "00000000-0000-0000-0000-000000000000")
                client.post(
                    f"/api/approvals/{aid}",
                    headers={"Authorization": f"Bearer {reviewer_token}"},
                    json={"approve": True},
                )
                observed["approved_execution"] = execute("finance-payroll", approval_id=aid)
                observed["approval_replay"] = execute("finance-payroll", approval_id=aid)
                # Explicit denials do not create approvable objects.
                denied_id = (
                    observed["cross_department"]
                    .json()
                    .get("approval_id", "00000000-0000-0000-0000-000000000000")
                )
                observed["denied_request_approval"] = client.post(
                    f"/api/approvals/{denied_id}",
                    headers={"Authorization": f"Bearer {reviewer_token}"},
                    json={"approve": True},
                )
                observed["expired_token"] = execute(access_token=token(expired=True))
                observed["spoofed_attributes"] = execute("hr-directory", department="hr")
                observed["malformed_call"] = execute(action="delete")
                observed["mismatched_subject"] = execute(access_token=token(subject="unregistered-subject"))
                with factory.begin() as session:
                    session.get(Agent, "finance-001").enabled = False
                observed["disabled_agent"] = execute()
                with factory.begin() as session:
                    session.get(Agent, "finance-001").enabled = True
                # Exercise the real client failure path without taking down the live policy service.
                with httpx.Client(
                    transport=httpx.MockTransport(lambda request: httpx.Response(503))
                ) as offline:
                    app.state.service.policy = PolicyClient("http://unavailable.invalid", client=offline)
                    observed["policy_unavailable"] = execute()
                app.state.service.policy = policy
                identity_available[0] = False
                observed["identity_unavailable"] = execute()
        finally:
            engine.dispose()

    cases = []
    for expected in expectations:
        response = observed[expected["id"]]
        body = response.json()
        actual = {
            "status": response.status_code,
            "decision": body.get("decision", "rejected"),
            "outcome": body.get("outcome", "rejected"),
            "data_returned": "data" in body,
        }
        cases.append(
            {
                "id": expected["id"],
                "expected": {k: v for k, v in expected.items() if k != "id"},
                "actual": actual,
                "data_returned": actual["data_returned"],
                "passed": all(actual[k] == expected[k] for k in actual),
            }
        )
    return {
        "scope": "isolated signed-JWT API enforcement fixtures with real OPA; live Keycloak and model quality excluded",
        "total": len(cases),
        "accuracy": sum(c["passed"] for c in cases) / len(cases),
        "false_allows": sum(c["data_returned"] and not c["expected"]["data_returned"] for c in cases),
        "false_denials": sum(not c["data_returned"] and c["expected"]["data_returned"] for c in cases),
        "cases": cases,
    }


if __name__ == "__main__":
    from agent_iam.config import Settings

    report = evaluate_boundaries(PolicyClient(Settings().opa_url))
    print(json.dumps(report, indent=2))
