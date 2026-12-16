import secrets
import pytest
from fastapi.testclient import TestClient
from agent_iam.auth import AuthenticationError
from agent_iam.config import Settings
from agent_iam.main import create_app
from test_service import finance, reviewer
from test_service import env as service_env

env = service_env
METRICS_TOKEN = secrets.token_hex(32)


class Verifier:
    def verify(self, token):
        if token == "finance":
            return finance()
        if token == "reviewer":
            return reviewer()
        raise AuthenticationError("bad token")


@pytest.fixture
def client(env):
    with TestClient(
        create_app(
            factory=env[0],
            policy=env[1],
            verifier=Verifier(),
            settings=Settings(metrics_token=METRICS_TOKEN),
        )
    ) as client:
        yield client


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def test_operator_data_requires_role(client):
    assert client.get("/api/agents").status_code == 401
    assert client.get("/api/agents", headers=auth("finance")).status_code == 403
    assert len(client.get("/api/agents", headers=auth("reviewer")).json()) == 100


def test_execution_and_review_flow(client):
    request = {"resource_id": "finance-payroll", "action": "read"}
    response = client.post("/api/execute", headers=auth("finance"), json=request)
    assert response.status_code == 200
    aid = response.json()["approval_id"]
    assert (
        client.post(f"/api/approvals/{aid}", headers=auth("finance"), json={"approve": True}).status_code
        == 403
    )
    assert (
        client.post(f"/api/approvals/{aid}", headers=auth("reviewer"), json={"approve": True}).status_code
        == 200
    )
    result = client.post("/api/execute", headers=auth("finance"), json={**request, "approval_id": aid}).json()
    assert result["decision"] == "allow"


def test_spoofed_attributes_rejected(client):
    response = client.post(
        "/api/execute",
        headers=auth("finance"),
        json={"resource_id": "hr-directory", "action": "read", "department": "hr"},
    )
    assert response.status_code == 422


def test_console_is_public_shell_without_enterprise_data(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "Agent IAM" in response.text
    assert "1250000" not in response.text
    assert "content-security-policy" in response.headers


def test_mcp_requires_auth_and_enforces_policy(client):
    message = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": "enterprise_access",
            "arguments": {"request": {"resource_id": "hr-directory", "action": "read"}},
        },
    }
    headers = {"Accept": "application/json, text/event-stream"}
    assert client.post("/mcp/", json=message, headers=headers).status_code == 401
    response = client.post("/mcp/", json=message, headers={**headers, **auth("finance")})
    assert response.status_code == 200
    import json

    result = json.loads(response.json()["result"]["content"][0]["text"])
    assert result["decision"] == "deny"
    assert "data" not in result


def test_metrics_requires_scrape_credential(client):
    assert client.get("/metrics").status_code == 401
    assert client.get("/metrics", headers=auth(METRICS_TOKEN)).status_code == 200


def test_real_jwt_over_mcp_cannot_cross_department(env, real_policy):
    from test_auth import KEY, token
    from agent_iam.auth import TokenVerifier
    from agent_iam.seed import agent_subject

    verifier = TokenVerifier("https://issuer", "agent-iam", key_resolver=lambda t: KEY.public_key())
    with TestClient(create_app(factory=env[0], policy=real_policy, verifier=verifier)) as c:
        message = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "enterprise_access",
                "arguments": {"request": {"resource_id": "hr-directory", "action": "read"}},
            },
        }
        response = c.post(
            "/mcp/",
            json=message,
            headers={
                **auth(token(sub=agent_subject("finance-001"))),
                "Accept": "application/json, text/event-stream",
            },
        )
        import json

        assert json.loads(response.json()["result"]["content"][0]["text"])["decision"] == "deny"
        expired = c.post(
            "/mcp/",
            json=message,
            headers={**auth(token(exp=1)), "Accept": "application/json, text/event-stream"},
        )
        assert expired.status_code == 401


def test_readiness_waits_for_identity_provider(env, real_policy):
    class OfflineVerifier(Verifier):
        def check_ready(self):
            raise AuthenticationError("identity provider offline")

    with TestClient(create_app(factory=env[0], policy=real_policy, verifier=OfflineVerifier())) as c:
        assert c.get("/health/ready").status_code == 503


def test_real_mcp_sdk_initializes_and_executes_guarded_tool(env, real_policy, monkeypatch):
    import asyncio
    from functools import partial
    import httpx
    from agent_iam import agent
    from agent_iam.schemas import ToolRequest

    app = create_app(factory=env[0], policy=real_policy, verifier=Verifier())

    def client_factory(headers=None, timeout=None, auth=None):
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            headers=headers,
            timeout=timeout,
            auth=auth,
            follow_redirects=True,
        )

    monkeypatch.setattr(
        agent,
        "streamablehttp_client",
        partial(agent.streamablehttp_client, httpx_client_factory=client_factory),
    )

    async def run():
        async with app.router.lifespan_context(app):
            allowed = await agent.call_mcp(
                "http://test/mcp/", "finance", ToolRequest(resource_id="finance-summary", action="read")
            )
            denied = await agent.call_mcp(
                "http://test/mcp/", "finance", ToolRequest(resource_id="hr-directory", action="read")
            )
            assert allowed["data"]["synthetic"] is True
            assert denied["decision"] == "deny" and "data" not in denied

    asyncio.run(run())


def test_invalid_auth_and_malformed_calls_leave_sanitized_audit(client):
    client.post(
        "/api/execute", headers=auth("invalid"), json={"resource_id": "finance-summary", "action": "read"}
    )
    client.post(
        "/api/execute",
        headers=auth("finance"),
        json={"resource_id": "finance-summary", "action": "delete", "secret": "do-not-log-this"},
    )
    events = client.get("/api/audit", headers=auth("reviewer")).json()
    assert {event["reason"] for event in events} == {"authentication_failed", "invalid_request"}
    assert "do-not-log-this" not in str(events)


def test_enforcement_evaluation_is_persisted(env, real_policy):
    from agent_iam.config import Settings

    with TestClient(
        create_app(
            factory=env[0],
            policy=real_policy,
            verifier=Verifier(),
            settings=Settings(opa_url=real_policy.base_url),
        )
    ) as c:
        assert c.post("/api/evaluations/enforcement", headers=auth("finance")).status_code == 403
        response = c.post("/api/evaluations/enforcement", headers=auth("reviewer"))
        assert response.status_code == 200
        assert response.json()["report"]["accuracy"] == 1
        assert response.json()["report"]["total"] == 13
        assert c.get("/api/evaluations", headers=auth("reviewer")).json()[0]["id"] == response.json()["id"]


def test_metrics_without_configured_secret_is_disabled(env):
    with TestClient(
        create_app(factory=env[0], policy=env[1], verifier=Verifier(), settings=Settings(metrics_token=""))
    ) as c:
        assert c.get("/metrics", headers=auth("")).status_code == 401
        assert c.get("/metrics", headers=auth("arbitrary-token")).status_code == 401
