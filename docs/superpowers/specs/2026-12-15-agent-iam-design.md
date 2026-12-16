# AI Agent Identity and Access Management prototype

## Intent

Build a runnable enterprise demonstration that gives AI agents distinct identities, enforces least privilege, and measures access-decision reliability using synthetic data. The requested stack is Python/FastAPI, Keycloak/OIDC, LangGraph, an open-source LLM, MCP, OPA, PostgreSQL, Kubernetes, Terraform, Prometheus, and Grafana.

## Approaches

The proposed approach is local-first: Docker Compose runs the complete service stack, with Kubernetes manifests and Terraform supporting a local cluster. This offers reproducible demonstrations without cloud credentials. An AWS-first approach adds infrastructure cost and setup before the security behavior can be demonstrated. A standalone mocked identity/policy demo is simpler but would not exercise the requested enforcement boundaries. Local-first is the builder's recommendation, pending user approval.

## Scope and behavior

- Seed finance, HR, and customer-support service identities and generate a synthetic registry of 100 agents with department, role, owner, and enabled status.
- Provide a FastAPI operator console for the registry, access simulator, pending approvals, audit events, and evaluation results. Protect operator endpoints with OIDC roles; keep agent and reviewer permissions separate.
- Authenticate service agents using Keycloak client credentials. Validate JWT signature, allowed algorithm, issuer, audience, expiry, and subject; map identity to server-managed registry attributes. Never trust department or role supplied in a tool request.
- Store synthetic financial records, HR records, support tickets, registry entries, approvals, audit events, and evaluation runs in PostgreSQL. Version schema changes and provide repeatable seed commands.
- Enforce OPA policies at the MCP tool execution boundary. Default deny; use explicit department/action/resource permissions, classification restrictions, and disabled-agent checks. Policy and identity service failures must prevent execution.
- Return allow, deny, or review-required with stable reason codes and policy version. Sensitive eligible operations require approval. Explicit denials cannot be approved.
- Bind approval to the authenticated agent, exact canonical tool arguments, resource, action, expiration, and policy version. A distinct reviewer approves or rejects. Execution rechecks current policy and atomically consumes approval to prevent replay; policy changes invalidate stale approval.
- Use LangGraph for request planning, tool invocation, and response generation. Integrate an Ollama-hosted open-source model. Model output is untrusted input, validated against a fixed tool schema; it cannot grant permissions or fabricate approval. Include scripted demonstrations that run without downloading a model, explicitly labeled as scripted.
- Expose real MCP tools for synthetic enterprise operations. Agents cannot connect directly to the database or use an alternative unguarded data endpoint. Apply the same enforcement path to interactive demos and agent calls.
- Record request ID, agent, operation, decision, reasons, policy version, approval reference, and outcome. Avoid tokens and full sensitive payloads in logs. Audit persistence failure prevents privileged execution. Audit storage is append-only at the application interface, not claimed to be tamper-proof.

## Reliability evaluation

Use independently labeled fixtures for allowed access, cross-department access, sensitive operations, disabled identities, malformed tool calls, spoofed attributes, expired credentials, denied-request approval, approval replay, and policy/service failures. Report decision accuracy, false allows, false denials, review-routing correctness, and tool-execution outcomes. Keep authorization correctness separate from model planning quality. Do not treat model confidence as an authorization signal.

## Deployment and observability

Docker Compose includes API/MCP, PostgreSQL, Keycloak with a development realm, OPA with versioned Rego, Prometheus, and Grafana. Ollama is optional because model downloads and available memory vary. Pin dependency and container versions. Provide environment examples, startup/readiness checks, smoke commands, and a short walkthrough covering allow, deny, and human review.

Provide Kubernetes manifests and Terraform for deploying to an existing local Kubernetes cluster. AWS provisioning is outside the first prototype; document that boundary explicitly. Bind development services locally and label development credentials. Production federation, managed secrets, TLS termination, high availability, multi-tenancy, and independent tamper-evident audit retention are outside scope.

## Acceptance criteria

1. A documented startup path brings up the demo stack and seeds identities and data.
2. A finance agent reads permitted finance data; the same identity cannot retrieve HR data.
3. A sensitive eligible operation pauses for a distinct reviewer and runs once after valid approval.
4. Prompt instructions, spoofed identity attributes, direct tool requests, and approval replay cannot bypass deterministic enforcement.
5. Audit records explain each decision, and an evaluation command produces measured results from labeled cases.
6. Automated policy and API/integration tests cover these boundaries; unavailable runtime verification is reported honestly.

## Builder decisions

Use a small server-rendered console to keep scope focused on the security system. Keep resource and action vocabularies explicit and narrow. Use local Kubernetes rather than incur AWS costs. Decide exact library versions and schema layout during implementation. No external deployment or cloud resource creation is included.

## Status

Approved by the user on 2026-12-15. Implementation proceeds with the local-first recommendation.
