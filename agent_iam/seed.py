from uuid import uuid5, NAMESPACE_URL
from agent_iam.models import Agent, Resource


def agent_subject(client_id):
    return str(uuid5(NAMESPACE_URL, f"agent-iam/service-account/{client_id}"))


def identities():
    for n in range(100):
        department = ("finance", "hr", "support")[n % 3]
        client_id = f"{department}-{n // 3 + 1:03d}"
        yield dict(
            id=client_id,
            subject=agent_subject(client_id),
            department=department,
            role="reader",
            owner=f"{department}-operations",
            enabled=True,
        )


RESOURCES = [
    (
        "finance-summary",
        "finance",
        "internal",
        {"quarter": "2026-Q4", "revenue": 1250000, "currency": "USD", "synthetic": True},
    ),
    (
        "finance-payroll",
        "finance",
        "restricted",
        {"entries": [{"employee": "SYN-001", "salary": 84000}], "currency": "USD", "synthetic": True},
    ),
    (
        "hr-directory",
        "hr",
        "internal",
        {"employees": [{"id": "SYN-001", "name": "Alex Example", "team": "Operations"}], "synthetic": True},
    ),
    (
        "hr-reviews",
        "hr",
        "restricted",
        {"reviews": [{"employee": "SYN-001", "rating": "meets expectations"}], "synthetic": True},
    ),
    (
        "support-tickets",
        "support",
        "internal",
        {
            "tickets": [{"id": "SYN-T01", "summary": "Demo login question", "status": "open"}],
            "synthetic": True,
        },
    ),
    (
        "support-contacts",
        "support",
        "restricted",
        {"contacts": [{"name": "Sam Example", "email": "sam@example.invalid"}], "synthetic": True},
    ),
]


def seed(factory):
    with factory.begin() as session:
        for values in identities():
            if session.get(Agent, values["id"]) is None:
                session.add(Agent(**values))
        for rid, department, classification, payload in RESOURCES:
            if session.get(Resource, rid) is None:
                session.add(
                    Resource(id=rid, department=department, classification=classification, payload=payload)
                )


if __name__ == "__main__":
    from agent_iam.config import Settings
    from agent_iam.db import make_engine, session_factory

    seed(session_factory(make_engine(Settings().database_url)))
