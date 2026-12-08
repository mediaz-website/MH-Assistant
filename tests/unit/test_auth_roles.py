"""Unit tests for Desktop Admin vs User role authentication."""

from pathlib import Path
from mh_agent.auth_roles import DesktopAccountStore


def test_admin_and_user_login_and_password_update(tmp_path: Path):
    store = DesktopAccountStore(path=tmp_path / "accounts.json")
    assert store.authenticate("8839466719", "Sanjay@123") == "admin"
    assert store.authenticate("user", "user123") == "user"
    assert store.authenticate("8839466719", "wrong") is None

    assert store.update_password("user", "newpass99") is True
    assert store.authenticate("user", "user123") is None
    assert store.authenticate("user", "newpass99") == "user"
