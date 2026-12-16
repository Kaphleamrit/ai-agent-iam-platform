import hashlib
import json
from datetime import timedelta
from sqlalchemy import select, update
from prometheus_client import Counter
from agent_iam.models import Agent, Approval, Audit, Resource, now, uid
from agent_iam.policy import Decision, PolicyUnavailable
from agent_iam.schemas import ToolRequest

DECISIONS = Counter("iam_access_decisions_total", "Enforced tool access decisions", ["decision", "reason"])


class AccessError(Exception):
    def __init__(self, message, status_code=403):
        self.status_code = status_code
        super().__init__(message)


def fingerprint(request):
    return hashlib.sha256(
        json.dumps(request.model_dump(), sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


class AccessService:
    def __init__(self, factory, policy, approval_ttl=300):
        self.factory, self.policy, self.approval_ttl = factory, policy, approval_ttl

    def record_rejection(self, principal, reason, request=None):
        with self.factory.begin() as session:
            session.add(
                Audit(
                    subject=principal.subject[:100] if principal else "unauthenticated",
                    agent_id=principal.client_id[:64] if principal else None,
                    resource_id=request.resource_id if request else "unvalidated",
                    action=request.action if request else "request",
                    decision="deny",
                    reason=reason,
                    policy_version="not_evaluated",
                    outcome="blocked",
                )
            )
        DECISIONS.labels("deny", reason).inc()

    def execute(self, principal, request: ToolRequest, approval_id=None):
        try:
            return self._execute(principal, request, approval_id)
        except AccessError:
            # The failed execution transaction has ended; persist its denial separately.
            self.record_rejection(principal, "unregistered_identity", request)
            raise

    def _execute(self, principal, request: ToolRequest, approval_id=None):
        # All reads, approval consumption, and the audit insert commit before data leaves this method.
        with self.factory.begin() as session:
            agent = session.scalar(select(Agent).where(Agent.id == principal.client_id).with_for_update())
            if "agent" not in principal.roles or not agent or agent.subject != principal.subject:
                raise AccessError("Registered service identity required")
            resource = session.get(Resource, request.resource_id)
            context = None
            if resource:
                context = {
                    "agent": {
                        "id": agent.id,
                        "department": agent.department,
                        "role": agent.role,
                        "enabled": agent.enabled,
                    },
                    "resource": {
                        "id": resource.id,
                        "department": resource.department,
                        "classification": resource.classification,
                    },
                    "action": request.action,
                }
            try:
                decision = (
                    self.policy.decide(context)
                    if context
                    else Decision(decision="deny", reason="unknown_resource", policy_version="none")
                )
            except PolicyUnavailable:
                decision = Decision(
                    decision="deny", reason="policy_unavailable", policy_version="unavailable"
                )
            outcome = "blocked"
            result = decision.model_dump()
            if approval_id and decision.decision != "deny":
                # Conditional UPDATE protects against concurrent consumers, including SQLite test execution.
                consumed = session.execute(
                    update(Approval)
                    .where(
                        Approval.id == approval_id,
                        Approval.agent_id == agent.id,
                        Approval.subject == principal.subject,
                        Approval.request_hash == fingerprint(request),
                        Approval.policy_version == decision.policy_version,
                        Approval.status == "approved",
                        Approval.expires_at > now(),
                        Approval.reviewer != principal.subject,
                    )
                    .values(status="consumed")
                )
                if consumed.rowcount == 1:
                    result.update(decision="allow", reason="human_approved")
                else:
                    result.update(decision="deny", reason="invalid_approval")
            elif decision.decision == "review_required":
                approval = Approval(
                    id=uid(),
                    agent_id=agent.id,
                    subject=principal.subject,
                    request_hash=fingerprint(request),
                    request=request.model_dump(),
                    policy_version=decision.policy_version,
                    expires_at=now() + timedelta(seconds=self.approval_ttl),
                )
                session.add(approval)
                approval_id = approval.id
                result["approval_id"] = approval_id
                outcome = "awaiting_review"
            if result["decision"] == "allow":
                result["data"] = resource.payload
                outcome = "executed"
            audit = Audit(
                id=uid(),
                subject=principal.subject,
                agent_id=agent.id,
                resource_id=request.resource_id,
                action=request.action,
                decision=result["decision"],
                reason=result["reason"],
                policy_version=result["policy_version"],
                approval_id=approval_id,
                outcome=outcome,
            )
            session.add(audit)
            session.flush()
            result["audit_id"] = audit.id
            result["outcome"] = outcome
        DECISIONS.labels(result["decision"], result["reason"]).inc()
        return result

    def review(self, principal, approval_id, approve):
        try:
            return self._review(principal, approval_id, approve)
        except AccessError:
            self.record_rejection(principal, "review_rejected")
            raise

    def _review(self, principal, approval_id, approve):
        if "reviewer" not in principal.roles or "agent" in principal.roles:
            raise AccessError("Human reviewer role required")
        with self.factory.begin() as session:
            approval = session.scalar(select(Approval).where(Approval.id == approval_id).with_for_update())
            if approval is None:
                raise AccessError("Approval not found", 404)
            if approval.subject == principal.subject:
                raise AccessError("Requester cannot review their own request")
            status = "approved" if approve else "rejected"
            changed = session.execute(
                update(Approval)
                .where(Approval.id == approval_id, Approval.status == "pending", Approval.expires_at > now())
                .values(status=status, reviewer=principal.subject)
                .execution_options(synchronize_session=False)
            )
            if changed.rowcount != 1:
                raise AccessError("Approval expired or already reviewed", 409)
            session.add(
                Audit(
                    subject=principal.subject,
                    agent_id=approval.agent_id,
                    resource_id=approval.request["resource_id"],
                    action="review",
                    decision=status,
                    reason="human_review",
                    policy_version=approval.policy_version,
                    approval_id=approval.id,
                    outcome=status,
                )
            )
        return {"approval_id": approval_id, "status": status}
