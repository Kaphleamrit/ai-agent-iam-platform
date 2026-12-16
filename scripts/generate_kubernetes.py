"""Generate local Kubernetes resources from the checked-in deployment configuration."""

import json
from pathlib import Path
from scripts.setup_credentials import load_credentials, private_write

NAMESPACE = "agent-iam"
ROOT = Path(__file__).resolve().parent.parent
items = []


def add(kind, name, **fields):
    obj = {
        "apiVersion": "apps/v1" if kind == "Deployment" else "v1",
        "kind": kind,
        "metadata": {"name": name, "namespace": NAMESPACE},
        **fields,
    }
    items.append(obj)
    return obj


def config(name, files):
    add("ConfigMap", name, data={key: (ROOT / path).read_text() for key, path in files.items()})


def mount_config(name, key, path, secret=False):
    return (
        {"name": name, **({"secret": {"secretName": name}} if secret else {"configMap": {"name": name}})},
        {"name": name, "mountPath": path, "subPath": key, "readOnly": True},
    )


def deployment(name, image, port, env=None, command=None, mounts=(), health=None, memory="512Mi"):
    labels = {"app": name}
    container = {
        "name": name,
        "image": image,
        "imagePullPolicy": "IfNotPresent",
        "ports": [{"containerPort": port}],
        "resources": {
            "requests": {"cpu": "100m", "memory": "128Mi"},
            "limits": {"cpu": "2", "memory": memory},
        },
    }
    if env:
        container["env"] = [
            {
                "name": k,
                **(
                    {"valueFrom": {"secretKeyRef": {"name": "demo-credentials", "key": v[0]}}}
                    if isinstance(v, tuple)
                    else {"value": v}
                ),
            }
            for k, v in env.items()
        ]
    if command:
        container["args"] = command
    if health:
        container["readinessProbe"] = {
            "httpGet": {"path": health, "port": port},
            "periodSeconds": 10,
            "timeoutSeconds": 10,
        }
    volumes, volume_mounts = [], []
    for volume, mount in mounts:
        volumes.append(volume)
        volume_mounts.append(mount)
    if mounts:
        container["volumeMounts"] = volume_mounts
    spec = {"automountServiceAccountToken": False, "containers": [container], "volumes": volumes}
    if name == "api":
        spec["securityContext"] = {"runAsNonRoot": True, "runAsUser": 10001}
    add(
        "Deployment",
        name,
        spec={
            "replicas": 1,
            "strategy": {"type": "Recreate"},
            "selector": {"matchLabels": labels},
            "template": {"metadata": {"labels": labels}, "spec": spec},
        },
    )
    add("Service", name, spec={"selector": labels, "ports": [{"port": port, "targetPort": port}]})


def generate():
    items.clear()
    credentials = load_credentials()
    config("postgres-init", {"init.sh": "deploy/postgres/init.sh"})
    add(
        "Secret",
        "keycloak-realm",
        type="Opaque",
        stringData={"realm.json": (ROOT / "deploy/generated/realm.json").read_text()},
    )
    add("Secret", "metrics-token", type="Opaque", stringData={"token": credentials["IAM_METRICS_TOKEN"]})
    config("opa-policy", {"agent_iam.rego": "policies/agent_iam.rego"})
    config("prometheus-config", {"prometheus.yml": "monitoring/prometheus.yml"})
    config("grafana-datasource", {"default.yml": "monitoring/grafana/provisioning/datasources/default.yml"})
    config("grafana-provider", {"default.yml": "monitoring/grafana/provisioning/dashboards/default.yml"})
    config("grafana-dashboard", {"iam.json": "monitoring/grafana/dashboards/iam.json"})
    add(
        "Secret",
        "demo-credentials",
        type="Opaque",
        stringData={
            "iam-password": credentials["IAM_DB_PASSWORD"],
            "metrics-token": credentials["IAM_METRICS_TOKEN"],
            "postgres-password": credentials["POSTGRES_PASSWORD"],
            "keycloak-password": credentials["KEYCLOAK_DB_PASSWORD"],
            "keycloak-admin": credentials["KEYCLOAK_ADMIN_PASSWORD"],
            "grafana-password": credentials["GRAFANA_PASSWORD"],
            "database-url": f"postgresql+psycopg://iam:{credentials['IAM_DB_PASSWORD']}@postgres:5432/iam",
        },
    )
    add(
        "PersistentVolumeClaim",
        "postgres-data",
        spec={"accessModes": ["ReadWriteOnce"], "resources": {"requests": {"storage": "2Gi"}}},
    )
    deployment(
        "postgres",
        "postgres:16.9-alpine",
        5432,
        env={
            "POSTGRES_USER": "postgres",
            "IAM_DB_PASSWORD": ("iam-password",),
            "KEYCLOAK_DB_PASSWORD": ("keycloak-password",),
            "POSTGRES_PASSWORD": ("postgres-password",),
            "PGDATA": "/var/lib/postgresql/data/pgdata",
        },
        mounts=[
            mount_config("postgres-init", "init.sh", "/docker-entrypoint-initdb.d/01-init.sh"),
            (
                {"name": "postgres-data", "persistentVolumeClaim": {"claimName": "postgres-data"}},
                {"name": "postgres-data", "mountPath": "/var/lib/postgresql/data"},
            ),
        ],
    )
    deployment(
        "keycloak",
        "quay.io/keycloak/keycloak:26.2.4",
        8080,
        env={
            "KC_BOOTSTRAP_ADMIN_USERNAME": "admin",
            "KC_BOOTSTRAP_ADMIN_PASSWORD": ("keycloak-admin",),
            "KC_DB": "postgres",
            "KC_DB_URL": "jdbc:postgresql://postgres:5432/keycloak",
            "KC_DB_USERNAME": "keycloak",
            "KC_DB_PASSWORD": ("keycloak-password",),
            "KC_HOSTNAME": "http://localhost:8080",
            "KC_HEALTH_ENABLED": "true",
        },
        command=["start-dev", "--import-realm"],
        mounts=[
            mount_config("keycloak-realm", "realm.json", "/opt/keycloak/data/import/realm.json", secret=True)
        ],
        memory="1Gi",
    )
    deployment(
        "opa",
        "openpolicyagent/opa:1.4.2-static",
        8181,
        command=["run", "--server", "--addr=0.0.0.0:8181", "/policies"],
        mounts=[mount_config("opa-policy", "agent_iam.rego", "/policies/agent_iam.rego")],
        health="/health",
    )
    deployment(
        "api",
        "agent-iam:local",
        8000,
        env={
            "IAM_DATABASE_URL": ("database-url",),
            "IAM_METRICS_TOKEN": ("metrics-token",),
            "IAM_ISSUER": "http://localhost:8080/realms/agent-iam",
            "IAM_JWKS_URL": "http://keycloak:8080/realms/agent-iam/protocol/openid-connect/certs",
            "IAM_OPA_URL": "http://opa:8181",
        },
        health="/health/ready",
    )
    deployment(
        "prometheus",
        "prom/prometheus:v3.4.0",
        9090,
        mounts=[
            mount_config("prometheus-config", "prometheus.yml", "/etc/prometheus/prometheus.yml"),
            mount_config("metrics-token", "token", "/etc/prometheus/metrics-token", secret=True),
        ],
        health="/-/ready",
    )
    deployment(
        "grafana",
        "grafana/grafana:12.0.1",
        3000,
        env={
            "GF_SECURITY_ADMIN_USER": "admin",
            "GF_SECURITY_ADMIN_PASSWORD": ("grafana-password",),
            "GF_USERS_ALLOW_SIGN_UP": "false",
        },
        mounts=[
            mount_config(
                "grafana-datasource", "default.yml", "/etc/grafana/provisioning/datasources/default.yml"
            ),
            mount_config(
                "grafana-provider", "default.yml", "/etc/grafana/provisioning/dashboards/default.yml"
            ),
            mount_config("grafana-dashboard", "iam.json", "/var/lib/grafana/dashboards/iam.json"),
        ],
        health="/api/health",
    )
    return {"apiVersion": "v1", "kind": "List", "items": items}


if __name__ == "__main__":
    target = ROOT / "deploy/kubernetes"
    target.mkdir(parents=True, exist_ok=True)
    (target / "namespace.json").write_text(
        json.dumps({"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": NAMESPACE}}, indent=2)
        + "\n"
    )
    private_write(ROOT / "deploy/generated/kubernetes.json", json.dumps(generate(), indent=2) + "\n")
    print(f"Generated {len(items)} Kubernetes resources")
