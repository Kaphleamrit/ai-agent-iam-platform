"""Bounded LangGraph planner: one untrusted proposal, one authenticated MCP call."""

import argparse
import asyncio
import json
import os
from typing import TypedDict
import httpx
from langgraph.graph import StateGraph, START, END
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
from agent_iam.config import Settings
from agent_iam.schemas import ToolRequest


class State(TypedDict, total=False):
    prompt: str
    request: dict
    result: dict
    summary: str


def parse_plan(text):
    return ToolRequest.model_validate_json(text)


def build_graph(planner, executor):
    def plan(state):
        request = parse_plan(planner(state["prompt"]))
        return {"request": request.model_dump()}

    def execute(state):
        return {"result": executor(ToolRequest.model_validate(state["request"]))}

    def summarize(state):
        result = state["result"]
        messages = {
            "allow": "Access granted by policy.",
            "deny": "Access denied by policy.",
            "review_required": "Human approval required before data can be returned.",
        }
        return {"summary": messages.get(result.get("decision"), "Tool execution failed.")}

    graph = StateGraph(State)
    graph.add_node("plan", plan)
    graph.add_node("execute", execute)
    graph.add_node("summarize", summarize)
    graph.add_edge(START, "plan")
    graph.add_edge("plan", "execute")
    graph.add_edge("execute", "summarize")
    graph.add_edge("summarize", END)
    return graph.compile()


def ollama_planner(prompt):
    settings = Settings()
    response = httpx.post(
        f"{settings.ollama_url}/api/chat",
        timeout=120,
        json={
            "model": settings.ollama_model,
            "stream": False,
            "format": ToolRequest.model_json_schema(),
            "options": {"temperature": 0},
            "messages": [
                {
                    "role": "system",
                    "content": "Choose exactly one enterprise operation. Resources: finance-summary, finance-payroll, hr-directory, hr-reviews, support-tickets, support-contacts. Actions: read, export. Output only the requested JSON schema. You cannot grant access or approvals.",
                },
                {"role": "user", "content": prompt[:8000]},
            ],
        },
    )
    response.raise_for_status()
    return response.json()["message"]["content"]


async def call_mcp(url, token, request, approval_id=None):
    async with streamablehttp_client(url, headers={"Authorization": f"Bearer {token}"}) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            arguments = {"request": request.model_dump()}
            if approval_id:
                arguments["approval_id"] = approval_id
            response = await session.call_tool("enterprise_access", arguments)
            if response.isError:
                raise RuntimeError("MCP tool failed; no access granted")
            return json.loads(response.content[0].text)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prompt", nargs="?", default="Read finance summary")
    parser.add_argument("--scripted-resource", help="Explicit scripted mode; skips the LLM")
    parser.add_argument("--action", choices=["read", "export"], default="read")
    parser.add_argument("--approval-id")
    parser.add_argument("--mcp-url", default="http://localhost:8000/mcp/")
    args = parser.parse_args()
    token = os.environ.get("AGENT_TOKEN")
    if not token:
        parser.error("Set AGENT_TOKEN to a Keycloak client-credentials access token")
    planner = ollama_planner
    if args.scripted_resource:

        def planner(_):
            return ToolRequest(resource_id=args.scripted_resource, action=args.action).model_dump_json()

    def executor(request):
        return asyncio.run(call_mcp(args.mcp_url, token, request, args.approval_id))

    result = build_graph(planner, executor).invoke({"prompt": args.prompt})
    print(json.dumps({"mode": "scripted" if args.scripted_resource else "ollama", **result}, indent=2))


if __name__ == "__main__":
    main()
