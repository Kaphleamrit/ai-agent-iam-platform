from mcp.server.fastmcp import Context, FastMCP
from starlette.concurrency import run_in_threadpool
from agent_iam.schemas import ToolRequest


def build_mcp(service):
    mcp = FastMCP("Enterprise Agent IAM", stateless_http=True, json_response=True, streamable_http_path="/")

    @mcp.tool()
    async def enterprise_access(request: ToolRequest, ctx: Context, approval_id: str | None = None) -> dict:
        """Read or export synthetic enterprise data subject to deterministic authorization.

        Review-required results return an approval ID. Only a separate human reviewer
        can approve it. Retry with exactly the same request after approval.
        """
        principal = ctx.request_context.request.state.principal
        return await run_in_threadpool(service.execute, principal, request, approval_id)

    return mcp
