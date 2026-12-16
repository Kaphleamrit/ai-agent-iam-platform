from datetime import datetime, timedelta, timezone
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from agent_iam.auth import TokenVerifier, AuthenticationError

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def token(**overrides):
    claims = {
        "sub": "agent-subject",
        "iss": "https://issuer",
        "aud": "agent-iam",
        "exp": datetime.now(timezone.utc) + timedelta(minutes=5),
        "iat": datetime.now(timezone.utc),
        "azp": "finance-001",
        "realm_access": {"roles": ["agent"]},
    }
    claims.update(overrides)
    return jwt.encode(claims, KEY, algorithm="RS256", headers={"kid": "test"})


def test_valid_identity_and_roles():
    p = TokenVerifier("https://issuer", "agent-iam", key_resolver=lambda t: KEY.public_key()).verify(token())
    assert p.subject == "agent-subject"
    assert p.client_id == "finance-001"
    assert p.roles == frozenset({"agent"})


@pytest.mark.parametrize("overrides", [{"aud": "other"}, {"iss": "https://evil"}, {"exp": 1}, {"sub": ""}])
def test_invalid_claims_rejected(overrides):
    with pytest.raises(AuthenticationError):
        TokenVerifier("https://issuer", "agent-iam", key_resolver=lambda t: KEY.public_key()).verify(
            token(**overrides)
        )


def test_invalid_signature_rejected():
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with pytest.raises(AuthenticationError):
        TokenVerifier("https://issuer", "agent-iam", key_resolver=lambda t: other.public_key()).verify(
            token()
        )
