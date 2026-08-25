from src.config import get_state_file
from src.tenancy.context import tenant_scope


def test_get_state_file_uses_current_tenant_account_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("TENANT_DATA_ROOT", str(tmp_path / "tenants"))
    monkeypatch.delenv("ACCOUNT_STATE_DIR", raising=False)

    root_state_dir = tmp_path / "state"
    root_state_dir.mkdir()
    (root_state_dir / "root.json").write_text("{}", encoding="utf-8")

    tenant_state_dir = tmp_path / "tenants" / "tenant-a" / "state"
    tenant_state_dir.mkdir(parents=True)
    tenant_state = tenant_state_dir / "account.json"
    tenant_state.write_text("{}", encoding="utf-8")

    assert get_state_file() == "state/root.json"
    with tenant_scope("tenant-a"):
        assert get_state_file() == str(tenant_state)
