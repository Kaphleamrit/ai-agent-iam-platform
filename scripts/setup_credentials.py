"""Create private local credentials once; never rotate a running database implicitly."""

import json
import os
from pathlib import Path
import secrets

from scripts.generate_realm import realm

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


def setup(root=ROOT):
    path = root / "deploy/generated/credentials.json"
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.parent.chmod(0o700)
    env_path = root / ".env"
    if not path.exists():
        if env_path.exists():
            raise RuntimeError("Existing .env found: preserve it and migrate credentials manually first")
        values = {name: secrets.token_hex(32) for name in NAMES}
        generated = realm(reviewer_password=values["REVIEWER_PASSWORD"])
        values["clients"] = {
            c["clientId"]: c["secret"] for c in generated["clients"] if not c["publicClient"]
        }
        private_write(path, json.dumps(values, indent=2) + "\n")
    else:
        values = load_credentials(root)
        generated = realm(values["clients"], values["REVIEWER_PASSWORD"])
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
    setup()
