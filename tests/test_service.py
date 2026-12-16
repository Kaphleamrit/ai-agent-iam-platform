import os
from uuid import uuid4
from sqlalchemy import text
from datetime import datetime, timedelta, timezone
import pytest
from sqlalchemy import select, func
from agent_iam.auth import Principal
from agent_iam.db import make_engine, session_factory
from agent_iam.models import Base, Agent, Approval, Audit
from agent_iam.policy import Decision, PolicyUnavailable
from agent_iam.schemas import ToolRequest
from agent_iam.seed import seed, agent_subject
from agent_iam.service import AccessService, AccessError


class Policy:
    version = "test-v1"

    def decide(self, data):
        a, r = data["agent"], data["resource"]
        if not a["enabled"]:
            return Decision(decision="deny", reason="agent_disabled", policy_version=self.version)
        if a["department"] != r["department"]:
            return Decision(decision="deny", reason="department_mismatch", policy_version=self.version)
        return Decision(
            decision="review_required" if r["classification"] == "restricted" else "allow",
            reason="fixture",
            policy_version=self.version,
        )


@pytest.fixture
def env(tmp_path):
    database_url = os.environ.get("IAM_TEST_DATABASE_URL")
    engine = make_engine(database_url or f"sqlite:///{tmp_path}/test.db")
    schema = None
    if database_url:
        schema = "test_" + uuid4().hex
        with engine.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        engine = engine.execution_options(schema_translate_map={None: schema})
    Base.metadata.create_all(engine)
    factory = session_factory(engine)
    seed(factory)
    policy = Policy()
    yield factory, policy, AccessService(factory, policy)
    if schema:
        with engine.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
    engine.dispose()


def finance():
    return Principal(agent_subject("finance-001"), frozenset({"agent"}), "finance-001")


def reviewer():
    return Principal("reviewer", frozenset({"reviewer", "operator"}), "console")


def req(resource="finance-summary"):
    return ToolRequest(resource_id=resource, action="read")


def test_allow_returns_data_and_audit(env):
    factory, _, service = env
    result = service.execute(finance(), req())
    assert result["decision"] == "allow"
    assert result["data"]["currency"] == "USD"
    with factory() as s:
        assert s.scalar(select(func.count()).select_from(Audit)) == 1


def test_cross_department_denial_has_no_data_or_approval(env):
    result = env[2].execute(finance(), req("hr-directory"))
    assert result["decision"] == "deny"
    assert "data" not in result and "approval_id" not in result


def test_approval_is_single_use_and_bound(env):
    service = env[2]
    pending = service.execute(finance(), req("finance-payroll"))
    aid = pending["approval_id"]
    service.review(reviewer(), aid, True)
    wrong = service.execute(finance(), req(), aid)
    assert wrong["decision"] == "deny"
    allowed = service.execute(finance(), req("finance-payroll"), aid)
    assert allowed["decision"] == "allow" and "data" in allowed
    assert service.execute(finance(), req("finance-payroll"), aid)["decision"] == "deny"


@pytest.mark.parametrize("change", ["policy", "disabled", "expired"])
def test_stale_approval_cannot_execute(env, change):
    factory, policy, service = env
    aid = service.execute(finance(), req("finance-payroll"))["approval_id"]
    service.review(reviewer(), aid, True)
    with factory.begin() as s:
        if change == "disabled":
            s.get(Agent, "finance-001").enabled = False
        elif change == "expired":
            s.get(Approval, aid).expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    if change == "policy":
        policy.version = "new-policy"
    assert service.execute(finance(), req("finance-payroll"), aid)["decision"] == "deny"


def test_subject_spoofing_and_agent_review_rejected(env):
    service = env[2]
    with pytest.raises(AccessError):
        service.execute(Principal("fake-subject", frozenset({"agent"}), "finance-001"), req())
    aid = service.execute(finance(), req("finance-payroll"))["approval_id"]
    with pytest.raises(AccessError):
        service.review(finance(), aid, True)
    with pytest.raises(AccessError):
        service.review(Principal(finance().subject, frozenset({"reviewer"}), "console"), aid, True)


def test_policy_unavailable_does_not_execute(env):
    def unavailable(data):
        raise PolicyUnavailable("offline")

    env[1].decide = unavailable
    result = env[2].execute(finance(), req())
    assert result["decision"] == "deny" and "data" not in result
    assert result["reason"] == "policy_unavailable"


def test_unknown_resource_fails_closed(env):
    assert env[2].execute(finance(), req("missing"))["decision"] == "deny"


def test_seed_is_repeatable_and_has_100_identities(env):
    factory = env[0]
    seed(factory)
    with factory() as s:
        assert s.scalar(select(func.count()).select_from(Agent)) == 100


def test_audit_failure_rolls_back_approval_consumption(env):
    from sqlalchemy import event

    factory, _, service = env
    aid = service.execute(finance(), req("finance-payroll"))["approval_id"]
    service.review(reviewer(), aid, True)

    def fail(*args):
        raise RuntimeError("audit storage failed")

    event.listen(Audit, "before_insert", fail)
    try:
        with pytest.raises(RuntimeError):
            service.execute(finance(), req("finance-payroll"), aid)
    finally:
        event.remove(Audit, "before_insert", fail)
    assert service.execute(finance(), req("finance-payroll"), aid)["decision"] == "allow"


def test_concurrent_approval_consumption(env):
    from concurrent.futures import ThreadPoolExecutor

    service = env[2]
    aid = service.execute(finance(), req("finance-payroll"))["approval_id"]
    service.review(reviewer(), aid, True)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: service.execute(finance(), req("finance-payroll"), aid), range(2)))
    assert sorted(r["decision"] for r in results) == ["allow", "deny"]


def test_rejected_approval_and_double_review(env):
    service = env[2]
    aid = service.execute(finance(), req("finance-payroll"))["approval_id"]
    service.review(reviewer(), aid, False)
    assert service.execute(finance(), req("finance-payroll"), aid)["decision"] == "deny"
    with pytest.raises(AccessError):
        service.review(reviewer(), aid, True)


def test_real_opa_through_execution_boundary(env, real_policy):
    service = AccessService(env[0], real_policy)
    assert service.execute(finance(), req())["decision"] == "allow"
    assert service.execute(finance(), req("hr-directory"))["decision"] == "deny"
    aid = service.execute(finance(), req("finance-payroll"))["approval_id"]
    service.review(reviewer(), aid, True)
    assert service.execute(finance(), req("finance-payroll"), aid)["decision"] == "allow"


def test_identity_binding_denial_is_audited(env):
    factory, _, service = env
    with pytest.raises(AccessError):
        service.execute(Principal("spoofed", frozenset({"agent"}), "finance-001"), req())
    with factory() as session:
        event = session.scalar(select(Audit))
        assert event is not None
        assert event.decision == "deny" and event.reason == "unregistered_identity"
        assert event.resource_id == "finance-summary"


def test_reviewer_authorization_failure_is_audited(env):
    factory, _, service = env
    with pytest.raises(AccessError):
        service.review(finance(), "00000000-0000-0000-0000-000000000000", True)
    with factory() as session:
        assert session.scalar(select(Audit)).reason == "review_rejected"
