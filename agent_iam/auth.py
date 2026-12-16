from dataclasses import dataclass
import jwt


class AuthenticationError(Exception):
    pass


@dataclass(frozen=True)
class Principal:
    subject: str
    roles: frozenset[str]
    client_id: str


class TokenVerifier:
    def __init__(self, issuer, audience, jwks_url=None, key_resolver=None):
        self.issuer, self.audience = issuer, audience
        self.jwks = jwt.PyJWKClient(jwks_url, cache_jwk_set=False, timeout=5) if jwks_url else None
        self.key_resolver = key_resolver

    def check_ready(self):
        try:
            if not self.jwks or not self.jwks.get_jwk_set(refresh=True).keys:
                raise ValueError("No signing keys available")
        except (jwt.PyJWTError, ValueError) as exc:
            raise AuthenticationError("Identity provider unavailable") from exc

    def verify(self, token: str) -> Principal:
        try:
            key = (
                self.key_resolver(token)
                if self.key_resolver
                else self.jwks.get_signing_key_from_jwt(token).key
            )
            claims = jwt.decode(
                token,
                key,
                algorithms=["RS256"],
                issuer=self.issuer,
                audience=self.audience,
                options={"require": ["exp", "iat", "sub", "iss", "aud", "azp"]},
            )
            if not claims["sub"] or not isinstance(claims["azp"], str) or not claims["azp"]:
                raise ValueError("missing identity")
            roles = claims.get("realm_access", {}).get("roles", [])
            if not isinstance(roles, list) or not all(isinstance(r, str) for r in roles):
                raise ValueError("invalid roles")
            return Principal(claims["sub"], frozenset(roles), claims["azp"])
        except (jwt.PyJWTError, ValueError, TypeError, AttributeError) as exc:
            raise AuthenticationError("Invalid or unverifiable access token") from exc
