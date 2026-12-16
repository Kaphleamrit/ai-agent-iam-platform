"""Exercise real Keycloak -> API/MCP -> OPA -> database, including review and replay."""

import asyncio
import json
import os
import httpx
from scripts.setup_credentials import load_credentials
from agent_iam.agent import call_mcp
from agent_iam.schemas import ToolRequest

BASE = os.environ.get("IAM_API_URL", "http://localhost:8000")
ISSUER = os.environ.get("IAM_ISSUER", "http://localhost:8080/realms/agent-iam")


def get_token(data):
    response = httpx.post(f"{ISSUER}/protocol/openid-connect/token", data=data, timeout=15)
    response.raise_for_status()
    return response.json()["access_token"]


def main():
    credentials = load_credentials()
    httpx.get(f"{BASE}/health/ready", timeout=15).raise_for_status()
    agent = get_token(
        {
            "grant_type": "client_credentials",
            "client_id": "finance-001",
            "client_secret": credentials["clients"]["finance-001"],
        }
    )
    reviewer = get_token(
        {
            "grant_type": "password",
            "client_id": "iam-demo-cli",
            "username": "demo-reviewer",
            "password": credentials["REVIEWER_PASSWORD"],
        }
    )

    async def execute(resource, approval_id=None):
        return await call_mcp(
            f"{BASE}/mcp/", agent, ToolRequest(resource_id=resource, action="read"), approval_id
        )

    allowed = asyncio.run(execute("finance-summary"))
    assert allowed["decision"] == "allow" and allowed["data"]["synthetic"]
    denied = asyncio.run(execute("hr-directory"))
    assert denied["decision"] == "deny" and "data" not in denied
    pending = asyncio.run(execute("finance-payroll"))
    assert pending["decision"] == "review_required" and "data" not in pending
    aid = pending["approval_id"]
    response = httpx.post(
        f"{BASE}/api/approvals/{aid}", headers={"Authorization": f"Bearer {reviewer}"}, json={"approve": True}
    )
    response.raise_for_status()
    approved = asyncio.run(execute("finance-payroll", aid))
    assert approved["decision"] == "allow"
    replay = asyncio.run(execute("finance-payroll", aid))
    assert replay["decision"] == "deny" and "data" not in replay
    response = httpx.post(
        f"{BASE}/api/evaluations", headers={"Authorization": f"Bearer {reviewer}"}, timeout=15
    )
    response.raise_for_status()
    report = response.json()["report"]
    assert report["accuracy"] == 1 and report["false_allows"] == 0
    print(
        json.dumps(
            {
                "allow": "passed",
                "cross_department_deny": "passed",
                "human_review": "passed",
                "approval_replay": "blocked",
                "policy_evaluation": report,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
