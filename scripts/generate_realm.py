"""Generate development identities with private, random credentials."""

import secrets
from agent_iam.seed import identities


def mappers():
    return [
        {
            "name": "iam-audience",
            "protocol": "openid-connect",
            "protocolMapper": "oidc-audience-mapper",
            "config": {
                "included.custom.audience": "agent-iam",
                "access.token.claim": "true",
                "id.token.claim": "false",
            },
        },
        {
            "name": "realm-roles",
            "protocol": "openid-connect",
            "protocolMapper": "oidc-usermodel-realm-role-mapper",
            "config": {
                "multivalued": "true",
                "claim.name": "realm_access.roles",
                "jsonType.label": "String",
                "access.token.claim": "true",
                "id.token.claim": "false",
            },
        },
    ]


def realm(client_secrets=None, reviewer_password=None):
    clients, users = [], []
    for agent in identities():
        clients.append(
            {
                "clientId": agent["id"],
                "enabled": True,
                "protocol": "openid-connect",
                "publicClient": False,
                "secret": client_secrets[agent["id"]]
                if client_secrets is not None
                else secrets.token_hex(32),
                "serviceAccountsEnabled": True,
                "standardFlowEnabled": False,
                "directAccessGrantsEnabled": False,
                "fullScopeAllowed": True,
                "protocolMappers": mappers(),
            }
        )
        users.append(
            {
                "id": agent["subject"],
                "username": f"service-account-{agent['id']}",
                "enabled": True,
                "serviceAccountClientId": agent["id"],
                "realmRoles": ["agent"],
            }
        )
    clients.extend(
        [
            {
                "clientId": "iam-console",
                "enabled": True,
                "protocol": "openid-connect",
                "publicClient": True,
                "standardFlowEnabled": True,
                "directAccessGrantsEnabled": False,
                "fullScopeAllowed": True,
                "redirectUris": ["http://localhost:8000/"],
                "webOrigins": ["http://localhost:8000"],
                "attributes": {"pkce.code.challenge.method": "S256"},
                "protocolMappers": mappers(),
            },
            {
                "clientId": "iam-demo-cli",
                "enabled": True,
                "protocol": "openid-connect",
                "publicClient": True,
                "standardFlowEnabled": False,
                "directAccessGrantsEnabled": True,
                "fullScopeAllowed": True,
                "protocolMappers": mappers(),
                "description": "LOCAL DEMO ONLY: password grant for automated smoke tests",
            },
        ]
    )
    users.append(
        {
            "username": "demo-reviewer",
            "enabled": True,
            "email": "reviewer@example.invalid",
            "emailVerified": True,
            "firstName": "Demo",
            "lastName": "Reviewer",
            "realmRoles": ["operator", "reviewer"],
            "requiredActions": [],
            "credentials": [
                {"type": "password", "value": reviewer_password or secrets.token_hex(32), "temporary": False}
            ],
        }
    )
    return {
        "realm": "agent-iam",
        "enabled": True,
        "sslRequired": "none",
        "registrationAllowed": False,
        "accessTokenLifespan": 300,
        "roles": {"realm": [{"name": role} for role in ["agent", "operator", "reviewer"]]},
        "clients": clients,
        "users": users,
    }


if __name__ == "__main__":
    from scripts.setup_credentials import setup

    setup()
