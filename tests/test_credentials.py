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
