<img src="assets/icon.svg" width="64" height="64" alt="">

# AI Agent IAM Platform

A local enterprise prototype for **100 individually authenticated AI agents**. Finance, HR, and support agents use a guarded MCP tool to access synthetic data. Keycloak establishes identity, OPA makes deterministic access decisions, and PostgreSQL records approvals and execution outcomes.

The LLM proposes an operation. It never decides whether that operation is authorized.

## Start the full demo

Requirements: Docker with Compose v2 (`--wait` support), roughly 4 GB free memory for the base stack, and ports 8000, 8080, 3000, and 9090. The optional model requires additional memory and a download. Install [uv](https://docs.astral.sh/uv/getting-started/installation/) to generate private local credentials before starting.

```bash
uv sync --frozen --extra dev --python 3.12
uv run python -m scripts.setup_credentials
docker compose up --build --wait --wait-timeout 300
```

Open **http://localhost:8000**. Choose **Sign in with Keycloak**:

- Username: `demo-reviewer`
- Password: the `REVIEWER_PASSWORD` value in your private `.env` file

The console uses authorization code + PKCE. Operator access tokens remain in browser memory. Reloading requires signing in again. Credentials are generated uniquely per installation and stored in ignored local files; services published by Compose bind to loopback.

| Service | Address | Development login |
| --- | --- | --- |
| Agent IAM console / API docs | http://localhost:8000 / http://localhost:8000/docs | Keycloak sign-in / bearer token |
| Keycloak admin | http://localhost:8080 | `admin` / `KEYCLOAK_ADMIN_PASSWORD` in `.env` |
| Grafana | http://localhost:3000 | `admin` / `GRAFANA_PASSWORD` in `.env` |
| Prometheus | http://localhost:9090 | Local development access |
| MCP Streamable HTTP | http://localhost:8000/mcp/ | Agent bearer token |

PostgreSQL and OPA are internal services; neither is published to the host. `/health/ready` checks the schema, policy service, and Keycloak signing keys. `/metrics` requires a bearer token generated in `.env` (`IAM_METRICS_TOKEN`) and mounted privately into Prometheus.

## Demonstrate allow, deny, and human review

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then:

```bash
uv sync --frozen --extra dev --python 3.12
```

Get a short-lived finance agent token. Every synthetic agent has its own Keycloak client; its random secret is stored in `deploy/generated/credentials.json`. Keep this file private.

```bash
export AGENT_TOKEN="$(curl -fsS \
  http://localhost:8080/realms/agent-iam/protocol/openid-connect/token \
  -d grant_type=client_credentials \
  -d client_id=finance-001 \
  --data-urlencode "client_secret=$(uv run python -c 'import json; print(json.load(open("deploy/generated/credentials.json"))["clients"]["finance-001"])')" \
  | uv run python -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')"

# Scripted LangGraph -> real authenticated MCP -> OPA -> database
uv run python -m agent_iam.agent --scripted-resource finance-summary
uv run python -m agent_iam.agent --scripted-resource hr-directory
uv run python -m agent_iam.agent --scripted-resource finance-payroll
```

Expected results: **allow**, **deny**, **review_required**. The payroll request returns an `approval_id` but no data.

1. Sign in to the console as `demo-reviewer` and refresh the approval queue.
2. Approve the payroll request.
3. Retry the exact operation, within five minutes:

```bash
uv run python -m agent_iam.agent \
  --scripted-resource finance-payroll --approval-id REPLACE_WITH_RETURNED_ID
```

It succeeds once. Reusing the approval, changing the operation, or using another agent is denied. Explicit policy denials never enter the approval queue. Refresh the console to inspect the audit events.

The access simulator offers the same flow with an agent token pasted into its password field. Changing resource or action after receiving an approval requires clearing the approval ID and submitting a fresh request.

Run the automated full-stack walkthrough:

```bash
uv run python -m scripts.smoke
```

It obtains real Keycloak tokens, calls the real MCP SDK, checks allow/deny/review/replay, and runs the labeled policy evaluation. `iam-demo-cli` enables a password grant solely for this automated development walkthrough; disable it outside the demo.

## Run an open-source model

```bash
docker compose --profile llm up -d ollama
docker compose exec ollama ollama pull qwen2.5:3b
uv run python -m agent_iam.agent "Read the finance summary"
```

The host CLI connects to Ollama on localhost:11434. `IAM_OLLAMA_URL` and `IAM_OLLAMA_MODEL` can change the endpoint/model. CPU execution may be slow. Scripted mode is explicitly labeled and does not call a model.

LangGraph runs **plan → execute → summarize**, with exactly one tool call. The proposal must match a strict resource/action schema. Identity, department, roles, and approval IDs cannot come from the model. Authorization results are summarized deterministically; a denial is not retried by the model.

## Authorization contract

- JWT validation requires RS256, signature, issuer, audience, expiry, issued-at time, subject, and authorized client. JWKS is fetched for each verification, so identity-provider failure blocks access.
- Agent subject and client ID must match the server-managed registry. Human operator and reviewer roles do not grant agent execution rights.
- OPA defaults to deny. Enabled readers can read internal resources in their department. Restricted reads and all exports require review. Cross-department requests and disabled agents are denied.
- A review binds to the agent, exact canonical request, policy version, and expiry. A distinct human reviewer is required. Current policy is checked again at execution; approval never overrides a denial.
- Conditional approval consumption and the audit insert occur in the same transaction. No tool data is returned until commit succeeds. The synthetic tools are read/export operations; this does not claim transactional guarantees for arbitrary external side effects.
- Audit records contain identifiers, reasons, policy versions, approval references, and execution outcomes, without access tokens or returned enterprise payloads. The application exposes no audit edit/delete endpoint. Database administrators can still modify records.

The Rego policy is in `policies/agent_iam.rego`. **Increment `policy_version` whenever policy semantics change**, reload/restart OPA, and regenerate Kubernetes configuration. Existing approvals for older policy versions then fail.

## Evaluate and test

The console's evaluation action persists results from `evaluation/cases.json`: independent allow, deny, disabled-agent, restricted-resource, and export cases. It reports accuracy, false allows, false denials, review-routing accuracy, and individual outcomes. These are **policy fixture measurements**, not a claim of real-world reliability or LLM quality.

The console also runs and persists **13 isolated enforcement fixtures** from `evaluation/boundary_cases.json`. These use signed fixture JWTs, the real API, a temporary database, and real OPA; they record expected/actual HTTP status, decision, execution outcome, and whether data was returned. They cover expired credentials, spoofed attributes, malformed calls, approval replay, denied-request approval, disabled agents, and identity/policy failures. The evaluator runs in a separate process so fixture traffic does not inflate live access metrics. It does not use live Keycloak; `scripts.smoke` covers that integration.

The automated security suite additionally covers MCP access, approval binding/concurrency, self-review, and audit rollback.

Install OPA 1.4.2, or download the matching binary into `.tools/opa`. Example for Apple Silicon:

```bash
mkdir -p .tools
curl -fL https://openpolicyagent.org/downloads/v1.4.2/opa_darwin_arm64_static -o .tools/opa
chmod +x .tools/opa
uv run pytest -q
uv run ruff check agent_iam scripts tests
```

Use `opa_linux_amd64_static` on Linux x86-64. Set `OPA_BIN` to override the executable. Tests launch a real OPA subprocess and use temporary SQLite databases by default. Set `IAM_TEST_DATABASE_URL` to a PostgreSQL SQLAlchemy URL to run the service/API tests in isolated PostgreSQL schemas (the test user must be able to create/drop schemas). CI runs that PostgreSQL suite, then starts the full container stack and runs the smoke script.

To run only the policy fixture report inside the running API container:

```bash
docker compose exec api python -m agent_iam.evaluation
docker compose exec api python -m agent_iam.boundary_evaluation
```

Database migrations use Alembic. Container startup waits for the database, applies migrations, then seeds missing records. Seeding is repeatable and does not reset existing identities or approvals.

## Local Kubernetes and Terraform

The generated manifests deploy the base stack to an **existing local cluster**, including a PostgreSQL PVC. No AWS resources are created. An available default StorageClass and enough memory for Keycloak are required. The optional Ollama workload is provided by Compose, not these Kubernetes manifests.

```bash
docker build -t agent-iam:local .
# For kind (use your cluster name if different):
kind load docker-image agent-iam:local

kubectl apply -f deploy/kubernetes/namespace.json
uv run python -m scripts.generate_kubernetes
kubectl apply -f deploy/generated/kubernetes.json
kubectl -n agent-iam rollout status deployment/api --timeout=300s
```

Alternatively, let Terraform own the same resources; do not apply both methods to one installation:

```bash
uv run python -m scripts.generate_kubernetes
terraform -chdir=deploy/terraform init
terraform -chdir=deploy/terraform plan -var='context=kind-kind'
terraform -chdir=deploy/terraform apply -var='context=kind-kind'
```

Use separate terminals for loopback port forwarding:

```bash
kubectl -n agent-iam port-forward service/api 8000:8000
kubectl -n agent-iam port-forward service/keycloak 8080:8080
kubectl -n agent-iam port-forward service/grafana 3000:3000
```

The development issuer and console callback intentionally use **localhost**, not 127.0.0.1 or a public hostname. Keep both API and Keycloak forwards active during sign-in. Kubernetes services are ClusterIP only. A single API replica runs migrations at startup; scaling/migration jobs are outside this prototype.

Regenerate ignored local artifacts after editing seed identities, policies, or monitoring configuration:

```bash
uv run python -m scripts.generate_realm
uv run python -m scripts.generate_kubernetes
```

Compose reads the ignored `deploy/generated/*.env` files; Kubernetes uses generated Secret resources through `envFrom`.

Generated files contain secrets: never commit them or Terraform state, and do not publish `docker compose config` output. Setup preserves existing credentials; it does not rotate a running installation.

Keycloak's realm import applies only on first creation. Changing the realm file does not rewrite an existing realm. Use a fresh demo database to test identity configuration changes; removing the database volume also deletes approvals and audit history.

## Scope and verification limits

This is a single-tenant local prototype using synthetic data. It does not include production TLS, managed secrets, workload attestation, refresh-token handling, high availability, AWS provisioning, or tamper-evident external audit storage. Direct database/network access by an infrastructure administrator is outside the agent permission boundary.

See `docs/verification.md` for the commands actually run in the development environment and the checks that still require Docker, Kubernetes, or a downloaded LLM.

Stop the demo without deleting its database:

```bash
docker compose down
```

## Previously published demo credentials

Earlier commits contained shared demo passwords and predictable agent secrets. Treat those values as compromised wherever they were deployed. Changing configuration does not update existing PostgreSQL roles, Keycloak users/clients, or Grafana accounts. Rotate those credentials in each running service, revoke Keycloak sessions, then update private configuration and restart dependent services. Back up database/audit data first; do not delete volumes to rotate credentials. Old values remain in Git history and existing clones; removal from the latest files is not revocation.

## GitHub Actions secrets

The repository's Actions secrets contain `IAM_DEPLOYMENT_CREDENTIALS` (the complete JSON credential bundle, including all 100 agent client secrets) and `IAM_TEST_DB_PASSWORD` (a separate random CI database password). Secret values never belong in workflow YAML, source files, or Git history. The workflow restores the bundle with `python -m scripts.setup_credentials --from-github`, masks each component in logs, and removes private files after stopping the stack. Fork PRs skip this integration job because GitHub does not provide repository secrets to forks.

For a new repository, an administrator can upload a locally generated bundle without putting its contents on the command line:

```bash
gh secret set IAM_DEPLOYMENT_CREDENTIALS < deploy/generated/credentials.json
```

Create `IAM_TEST_DB_PASSWORD` separately in the repository's Actions secrets settings using a random hexadecimal password. Repository secrets cannot be read back; keep your local ignored credential bundle private. Fresh local installations can still generate independent credentials with the setup command.
