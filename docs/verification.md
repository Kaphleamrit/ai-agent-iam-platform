# Verification record

Refreshed on 2026-12-16 on macOS ARM64, Python 3.12.13.

## Executed successfully

- `pytest -q`: **49 passed** using real OPA 1.4.2 and temporary SQLite databases.
- The same **49 tests passed** with the service/API fixtures using real PostgreSQL 16.2, including simultaneous approval consumers and rollback on audit failure. PostgreSQL ran from a project-local `pgserver==0.1.4` installation, not a substitute database implementation.
- Alembic initial migration, repeatable seed, and `alembic check` succeeded against PostgreSQL; no schema drift was detected.
- A native stack with **Keycloak 26.2.4, OPA 1.4.2, PostgreSQL 16.2, and the API** ran `scripts.smoke` successfully. The imported service-account subject IDs matched the registry. Real client-credentials tokens, human reviewer tokens, MCP SDK initialization/tool calls, allow/deny/review/approved execution/replay, and persisted policy evaluation all worked. Keycloak used its development H2 storage for this native check; the application used PostgreSQL.
- Policy fixtures: **12/12** matched their independent labels, with no false allows or false denials.
- Isolated enforcement fixtures: **13/13** matched status, decision, execution outcome, and data-release expectations. These fixtures validate signed JWTs directly and do not substitute for live Keycloak checks.
- `ruff check agent_iam scripts tests`, Python compilation, and `node --check agent_iam/static/app.js` succeeded.
- Docker Compose 2.36.2 `config --quiet` accepted the configuration.
- Terraform 1.12.2 `init -backend=false`, `fmt -check`, and `validate` succeeded with Kubernetes provider 2.37.1.
- Kubeconform 0.6.7 strictly validated **26 Kubernetes objects**, with no invalid or skipped resources.

Private credentials are generated per installation. The current service environment files and Kubernetes Secrets were regenerated from the existing ignored credential bundle without rotation. Credential generation/import tests are included in the 49-test suite.

Machine-readable results: `docs/evidence/native-smoke.json` and `docs/evidence/enforcement.json`. These are finite synthetic fixture results, not estimates of real-world access reliability.

## Not executed here

- Docker image build and Compose runtime: no Docker daemon is installed. The CI workflow includes both the build and full-stack smoke run, but no remote CI run is claimed.
- Keycloak backed by PostgreSQL in the container configuration; native identity verification used H2. The application migrations and execution were tested against PostgreSQL directly.
- Applying Terraform or Kubernetes manifests to a cluster; configuration/schema validation does not establish rollout success.
- Browser-based PKCE sign-in or a visual browser pass. The console HTTP response, authentication routes, JS syntax, and backend role enforcement were tested.
- Downloading/running Qwen through Ollama. Structured model-output validation and the LangGraph denial-preservation path were tested; model quality and latency were not measured.
- Grafana rendering or Prometheus scraping against running containers; their configuration is included and metrics endpoint authentication is tested.

## Review and fixes

An independent review found missing audit events for identity-binding rejection and missing enforcement outcomes in the evaluation report. Regression tests reproduced both gaps before fixes. Identity binding, invalid authentication, invalid API schemas, and rejected review operations now persist sanitized audit events. A separate isolated enforcement evaluator reports and persists API-level outcomes.

No review finding was left intentionally unresolved. Unsupported/malformed MCP protocol messages are rejected by the SDK; the audit log records validated execution requests and application-level rejection paths, not every transport message.

## Reproduce

Use the README's Docker startup and `uv run python -m scripts.smoke` for the standard stack. Run `uv run pytest -q` with OPA installed. For PostgreSQL tests, set `IAM_TEST_DATABASE_URL=postgresql+psycopg://USER:PASSWORD@HOST:PORT/TEST_DB`; the fixture creates and removes unique `test_*` schemas, leaving other schemas untouched.
