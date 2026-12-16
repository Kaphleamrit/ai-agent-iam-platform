import json

from scripts.generate_realm import realm


def test_independent_realms_do_not_share_credentials():
    first, second = realm(), realm()
    a = [c["secret"] for c in first["clients"] if not c["publicClient"]]
    b = [c["secret"] for c in second["clients"] if not c["publicClient"]]
    assert len(set(a)) == 100
    assert not set(a) & set(b)
    assert first["users"][-1]["credentials"] != second["users"][-1]["credentials"]


def test_setup_preserves_credentials_and_restricts_files(tmp_path):
    from scripts.setup_credentials import setup

    setup(tmp_path)
    original = (tmp_path / ".env").read_bytes()
    realm_before = (tmp_path / "deploy/generated/realm.json").read_bytes()
    setup(tmp_path)
    assert (tmp_path / ".env").read_bytes() == original
    assert (tmp_path / "deploy/generated/realm.json").read_bytes() == realm_before
    for name in (".env", "deploy/generated/credentials.json"):
        assert (tmp_path / name).stat().st_mode & 0o077 == 0
    assert (tmp_path / "deploy/generated").stat().st_mode & 0o077 == 0
    credentials = json.loads((tmp_path / "deploy/generated/credentials.json").read_text())
    generated = json.loads(realm_before)
    assert generated["users"][-1]["credentials"][0]["value"] == credentials["REVIEWER_PASSWORD"]
    assert generated["clients"][0]["secret"] == credentials["clients"][generated["clients"][0]["clientId"]]


def test_setup_refuses_to_replace_existing_environment(tmp_path):
    import pytest
    from scripts.setup_credentials import setup

    existing = tmp_path / ".env"
    existing.write_text("KEEP_THIS_CONFIGURATION=yes\n")
    with pytest.raises(RuntimeError, match="Existing .env"):
        setup(tmp_path)
    assert existing.read_text() == "KEEP_THIS_CONFIGURATION=yes\n"
    assert not (tmp_path / "deploy/generated/credentials.json").exists()


def test_imported_bundle_is_used_for_every_service(tmp_path):
    import secrets
    from scripts.setup_credentials import NAMES, setup

    clients = {c["clientId"]: secrets.token_hex(32) for c in realm()["clients"] if not c["publicClient"]}
    bundle = {name: secrets.token_hex(32) for name in NAMES} | {"clients": clients}
    setup(tmp_path, imported=bundle)
    assert json.loads((tmp_path / "deploy/generated/credentials.json").read_text()) == bundle
    for service, field, key in [
        ("postgres", "POSTGRES_PASSWORD", "POSTGRES_PASSWORD"),
        ("keycloak", "KC_BOOTSTRAP_ADMIN_PASSWORD", "KEYCLOAK_ADMIN_PASSWORD"),
        ("grafana", "GF_SECURITY_ADMIN_PASSWORD", "GRAFANA_PASSWORD"),
        ("api", "IAM_METRICS_TOKEN", "IAM_METRICS_TOKEN"),
    ]:
        path = tmp_path / f"deploy/generated/{service}.env"
        entries = dict(line.split("=", 1) for line in path.read_text().splitlines())
        assert entries[field] == bundle[key]
        assert path.stat().st_mode & 0o077 == 0


def test_invalid_import_does_not_write_secrets(tmp_path):
    import pytest
    from scripts.setup_credentials import setup

    with pytest.raises(ValueError, match="credential bundle"):
        setup(tmp_path, imported={})
    assert not (tmp_path / "deploy/generated/credentials.json").exists()
