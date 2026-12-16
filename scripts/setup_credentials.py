"""Create private local credentials once; never rotate a running database implicitly."""

import argparse
import json
import re
import os
from pathlib import Path
import secrets

from scripts.generate_realm import realm
from agent_iam.seed import identities

ROOT = Path(__file__).resolve().parent.parent
NAMES = (
    "POSTGRES_PASSWORD",
    "IAM_DB_PASSWORD",
    "KEYCLOAK_DB_PASSWORD",
    "KEYCLOAK_ADMIN_PASSWORD",
    "GRAFANA_PASSWORD",
    "REVIEWER_PASSWORD",
    "IAM_METRICS_TOKEN",
)


def private_write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as stream:
        os.fchmod(stream.fileno(), 0o600)
        stream.write(content)


def load_credentials(root=ROOT):
    path = root / "deploy/generated/credentials.json"
    if not path.exists():
        raise RuntimeError("Run python -m scripts.setup_credentials first")
    return json.loads(path.read_text())


def validate_bundle(values):
    expected_clients = {agent["id"] for agent in identities()}
    if not isinstance(values, dict) or set(values) != set(NAMES) | {"clients"}:
        raise ValueError("Invalid credential bundle fields")
    clients = values["clients"]
    if not isinstance(clients, dict) or set(clients) != expected_clients:
        raise ValueError("Invalid credential bundle clients")
    if any(
        not isinstance(v, str) or not re.fullmatch(r"[0-9a-f]{64}", v)
        for v in [*(values[n] for n in NAMES), *clients.values()]
    ):
        raise ValueError("Invalid credential bundle values")


def service_environments(values):
    fields = {
        "postgres": {
            "POSTGRES_PASSWORD": "POSTGRES_PASSWORD",
            "IAM_DB_PASSWORD": "IAM_DB_PASSWORD",
            "KEYCLOAK_DB_PASSWORD": "KEYCLOAK_DB_PASSWORD",
        },
        "keycloak": {
            "KC_BOOTSTRAP_ADMIN_PASSWORD": "KEYCLOAK_ADMIN_PASSWORD",
            "KC_DB_PASSWORD": "KEYCLOAK_DB_PASSWORD",
        },
        "grafana": {"GF_SECURITY_ADMIN_PASSWORD": "GRAFANA_PASSWORD"},
        "api": {"IAM_METRICS_TOKEN": "IAM_METRICS_TOKEN"},
    }
    result = {
        service: {field: values[key] for field, key in mapping.items()} for service, mapping in fields.items()
    }
    result["api"]["IAM_DATABASE_URL"] = (
        f"postgresql+psycopg://iam:{values['IAM_DB_PASSWORD']}@postgres:5432/iam"
    )
    return result


def setup(root=ROOT, imported=None):
    if imported is not None:
        validate_bundle(imported)
    path = root / "deploy/generated/credentials.json"
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.parent.chmod(0o700)
    env_path = root / ".env"
    if imported is not None and (path.exists() or env_path.exists()):
        raise RuntimeError("Refusing to overwrite existing local credentials with an imported bundle")
    if not path.exists():
        if env_path.exists():
            raise RuntimeError("Existing .env found: preserve it and migrate credentials manually first")
        values = {name: secrets.token_hex(32) for name in NAMES}
        generated = realm(reviewer_password=values["REVIEWER_PASSWORD"])
        values["clients"] = {
            c["clientId"]: c["secret"] for c in generated["clients"] if not c["publicClient"]
        }
        if imported is not None:
            values = imported
            generated = realm(values["clients"], values["REVIEWER_PASSWORD"])
        private_write(path, json.dumps(values, indent=2) + "\n")
    else:
        values = load_credentials(root)
        generated = realm(values["clients"], values["REVIEWER_PASSWORD"])
    for service, environment in service_environments(values).items():
        private_write(path.parent / f"{service}.env", "".join(f"{k}={v}\n" for k, v in environment.items()))
    if not env_path.exists():
        entries = {name: values[name] for name in NAMES}
        entries["IAM_DATABASE_URL"] = (
            f"postgresql+psycopg://iam:{values['IAM_DB_PASSWORD']}@localhost:5432/iam"
        )
        private_write(env_path, "".join(f"{k}={v}\n" for k, v in entries.items()))
    private_write(root / "deploy/generated/realm.json", json.dumps(generated, indent=2) + "\n")
    private_write(root / "deploy/generated/metrics-token", values["IAM_METRICS_TOKEN"])
    # Container service users need read access through their individual bind mounts.
    # The enclosing host directory remains owner-only.
    for name in ("realm.json", "metrics-token"):
        (path.parent / name).chmod(0o644)
    print("Local credentials ready in .env and deploy/generated/ (keep private).")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--from-github", action="store_true")
    args = parser.parse_args()
    if args.from_github:
        raw = os.environ.pop("IAM_DEPLOYMENT_CREDENTIALS", "")
        if not raw:
            raise SystemExit("IAM_DEPLOYMENT_CREDENTIALS repository secret is required")
        try:
            bundle = json.loads(raw)
        except json.JSONDecodeError:
            raise SystemExit("Invalid credential bundle JSON") from None
        validate_bundle(bundle)
        if os.environ.get("GITHUB_ACTIONS") == "true":
            for value in [*(bundle[n] for n in NAMES), *bundle["clients"].values()]:
                print(f"::add-mask::{value}", flush=True)
        setup(imported=bundle)
    else:
        setup()
