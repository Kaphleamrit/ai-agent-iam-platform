from contextlib import asynccontextmanager
import secrets
import os
import sys
import json
import subprocess
from pathlib import Path
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool
from agent_iam.auth import AuthenticationError, TokenVerifier
from agent_iam.config import Settings
from agent_iam.db import make_engine, session_factory
from agent_iam.evaluation import evaluate
from agent_iam.mcp_server import build_mcp
from agent_iam.models import Agent, Approval, Audit, EvaluationRun
from agent_iam.policy import PolicyClient, PolicyUnavailable
from agent_iam.schemas import ExecutionRequest, ReviewRequest, ToolRequest
from agent_iam.service import AccessError, AccessService

ROOT = Path(__file__).parent


def create_app(factory=None, policy=None, verifier=None, settings=None):
    settings = settings or Settings()
    engine = None
    if factory is None:
        engine = make_engine(settings.database_url)
        factory = session_factory(engine)
    policy = policy or PolicyClient(settings.opa_url)
    verifier = verifier or TokenVerifier(settings.issuer, settings.audience, settings.jwks_url)
    service = AccessService(factory, policy, settings.approval_ttl_seconds)
    mcp = build_mcp(service)
    mcp_app = mcp.streamable_http_app()

    @asynccontextmanager
    async def lifespan(app):
        async with mcp.session_manager.run():
            yield
        if engine:
            engine.dispose()

    app = FastAPI(title="Agent IAM", version="0.1.0", lifespan=lifespan)
    app.state.service = service

    def authenticate(request):
        header = request.headers.get("authorization", "")
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer" or not token:
            raise AuthenticationError("Bearer token required")
        return verifier.verify(token)

    def principal(request: Request):
        try:
            request.state.principal = authenticate(request)
            return request.state.principal
        except AuthenticationError as exc:
            service.record_rejection(None, "authentication_failed")
            raise HTTPException(401, str(exc), headers={"WWW-Authenticate": "Bearer"}) from exc

    def operator(p=Depends(principal)):
        if "operator" not in p.roles or "agent" in p.roles:
            raise HTTPException(403, "Human operator role required")
        return p

    @app.middleware("http")
    async def security(request, call_next):
        if request.url.path.startswith("/mcp"):
            try:
                request.state.principal = await run_in_threadpool(authenticate, request)
            except AuthenticationError:
                await run_in_threadpool(service.record_rejection, None, "authentication_failed")
                return JSONResponse(
                    {"detail": "Bearer token required or invalid"},
                    status_code=401,
                    headers={"WWW-Authenticate": "Bearer"},
                )
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = (
            f"default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self' {settings.issuer.split('/realms/')[0]}; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, exc):
        await run_in_threadpool(
            service.record_rejection, getattr(request.state, "principal", None), "invalid_request"
        )
        return JSONResponse({"detail": "Invalid request schema"}, status_code=422)

    @app.exception_handler(AccessError)
    async def access_error(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=exc.status_code)

    @app.exception_handler(SQLAlchemyError)
    async def database_error(request, exc):
        return JSONResponse({"detail": "Database unavailable; operation not released"}, status_code=503)

    @app.exception_handler(PolicyUnavailable)
    async def policy_error(request, exc):
        return JSONResponse({"detail": "Policy service unavailable"}, status_code=503)

    templates = Jinja2Templates(directory=ROOT / "templates")

    @app.get("/", include_in_schema=False)
    def console(request: Request):
        return templates.TemplateResponse(
            request=request, name="index.html", context={"issuer": settings.issuer}
        )

    @app.get("/health/live")
    def live():
        return {"status": "ok"}

    @app.get("/health/ready")
    def ready():
        with factory() as session:
            session.execute(text("SELECT 1 FROM agents LIMIT 1"))
        policy.decide({})
        try:
            verifier.check_ready()
        except AuthenticationError as exc:
            raise HTTPException(503, "Identity provider unavailable") from exc
        return {"status": "ready"}

    @app.get("/metrics", include_in_schema=False)
    def metrics(request: Request):
        if not settings.metrics_token or not secrets.compare_digest(
            request.headers.get("authorization", ""), f"Bearer {settings.metrics_token}"
        ):
            raise HTTPException(401, "Metrics credential required")
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    @app.get("/api/me")
    def me(p=Depends(principal)):
        return {"subject": p.subject, "client_id": p.client_id, "roles": sorted(p.roles)}

    @app.post("/api/execute")
    def execute(body: ExecutionRequest, p=Depends(principal)):
        return service.execute(
            p, ToolRequest(resource_id=body.resource_id, action=body.action), body.approval_id
        )

    @app.get("/api/agents", dependencies=[Depends(operator)])
    def agents():
        with factory() as session:
            return [
                {
                    "id": a.id,
                    "department": a.department,
                    "role": a.role,
                    "owner": a.owner,
                    "enabled": a.enabled,
                }
                for a in session.scalars(select(Agent).order_by(Agent.id))
            ]

    @app.get("/api/approvals", dependencies=[Depends(operator)])
    def approvals():
        with factory() as session:
            return [
                {
                    "id": a.id,
                    "agent_id": a.agent_id,
                    "request": a.request,
                    "status": a.status,
                    "expires_at": a.expires_at,
                    "policy_version": a.policy_version,
                }
                for a in session.scalars(select(Approval).order_by(Approval.created_at.desc()).limit(100))
            ]

    @app.post("/api/approvals/{approval_id}")
    def review(approval_id: str, body: ReviewRequest, p=Depends(principal)):
        return service.review(p, approval_id, body.approve)

    @app.get("/api/audit", dependencies=[Depends(operator)])
    def audit():
        with factory() as session:
            return [
                {
                    "id": a.id,
                    "created_at": a.created_at,
                    "agent_id": a.agent_id,
                    "subject": a.subject,
                    "resource_id": a.resource_id,
                    "action": a.action,
                    "decision": a.decision,
                    "reason": a.reason,
                    "policy_version": a.policy_version,
                    "outcome": a.outcome,
                    "approval_id": a.approval_id,
                }
                for a in session.scalars(select(Audit).order_by(Audit.created_at.desc()).limit(100))
            ]

    @app.get("/api/evaluations", dependencies=[Depends(operator)])
    def evaluations():
        with factory() as session:
            return [
                {"id": r.id, "created_at": r.created_at, "report": r.report}
                for r in session.scalars(
                    select(EvaluationRun).order_by(EvaluationRun.created_at.desc()).limit(20)
                )
            ]

    @app.post("/api/evaluations/enforcement", dependencies=[Depends(operator)])
    def run_enforcement_evaluation():
        try:
            completed = subprocess.run(
                [sys.executable, "-m", "agent_iam.boundary_evaluation"],
                capture_output=True,
                text=True,
                timeout=60,
                check=True,
                env={**os.environ, "IAM_OPA_URL": settings.opa_url},
            )
            report = json.loads(completed.stdout)
        except (subprocess.SubprocessError, ValueError) as exc:
            raise HTTPException(503, "Enforcement evaluation could not complete") from exc
        return persist_evaluation(report)

    def persist_evaluation(report):
        with factory.begin() as session:
            run = EvaluationRun(report=report)
            session.add(run)
            session.flush()
            result = {"id": run.id, "created_at": run.created_at, "report": report}
        return result

    @app.post("/api/evaluations", dependencies=[Depends(operator)])
    def run_evaluation():
        return persist_evaluation(evaluate(policy))

    app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
    app.mount("/mcp", mcp_app)
    return app


app = create_app()
