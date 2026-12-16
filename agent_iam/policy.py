from typing import Literal
import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError


class PolicyUnavailable(Exception):
    pass


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    decision: Literal["allow", "deny", "review_required"]
    reason: str = Field(min_length=1, max_length=100)
    policy_version: str = Field(min_length=1, max_length=128)


class PolicyClient:
    def __init__(self, base_url, client=None):
        self.base_url = base_url.rstrip("/")
        self.client = client or httpx.Client(timeout=5)

    def decide(self, context: dict) -> Decision:
        try:
            response = self.client.post(
                f"{self.base_url}/v1/data/agent_iam/decision", json={"input": context}
            )
            response.raise_for_status()
            return Decision.model_validate(response.json()["result"])
        except (httpx.HTTPError, ValueError, KeyError, TypeError, ValidationError) as exc:
            raise PolicyUnavailable("Policy service unavailable or invalid") from exc
