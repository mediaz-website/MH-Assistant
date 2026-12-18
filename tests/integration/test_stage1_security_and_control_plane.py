"""Stage 1 Automated Security, Control Plane, Encryption, OTA & Isolation Tests."""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import sys
import time
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from mh_agent.auth_roles import DesktopAccountStore, validate_strong_password
from mh_agent.credentials_manager import _dpapi_unprotect
from mh_agent.customer_platform import EncryptedKeyVault
from mh_agent.security_signing import (
    IntelligenceBundleManager,
    canonical_json_bytes,
    sha256_bytes,
    sign_manifest,
    verify_release_artifact,
)

# Import control-plane app cleanly
_CP_DIR = str(Path(__file__).resolve().parents[2] / "services" / "control-plane")
if _CP_DIR not in sys.path:
    sys.path.insert(0, _CP_DIR)
from app import create_control_plane_app, sign_token  # noqa: E402


def _gen_ed25519_pair() -> tuple[bytes, bytes]:
    priv = Ed25519PrivateKey.generate()
    priv_pem = priv.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    pub_pem = priv.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return priv_pem, pub_pem


# 1. Local Admin Auth Hardening
def test_auth_no_defaults_strong_pw_scrypt_and_ratelimit(tmp_path: Path) -> None:
    store = DesktopAccountStore(tmp_path / "accounts.json")
    assert store.needs_admin_setup() is True
    assert store.authenticate("admin", "admin") is None
    assert store.authenticate("user", "user123") is None

    # Weak password rejected
    ok_weak, _ = validate_strong_password("weak")
    assert ok_weak is False
    ok_setup_weak, _ = store.setup_initial_admin("rootadmin", "short1!")
    assert ok_setup_weak is False

    # Strong password succeeds with scrypt
    strong_pw = "MhAdm!n#2026$"
    ok_setup, err = store.setup_initial_admin("rootadmin", strong_pw)
    assert ok_setup is True and err == ""
    assert store.needs_admin_setup() is False
    raw = json.loads((tmp_path / "accounts.json").read_text(encoding="utf-8"))
    assert raw["rootadmin"]["hash"].startswith("scrypt$")

    # Second admin setup blocked
    ok_again, _ = store.setup_initial_admin("other", strong_pw)
    assert ok_again is False

    # Auth & session lifecycle
    role = store.authenticate("rootadmin", strong_pw)
    assert role == "admin"
    tok = store.create_session("rootadmin", role)
    assert store.verify_session(tok) is not None
    store.revoke_session(tok)
    assert store.verify_session(tok) is None

    # Rate limit lockout after 5 failures
    for _ in range(5):
        assert store.authenticate("rootadmin", "WrongPass#999") is None
    assert store.is_locked_out("rootadmin") is True
    assert store.authenticate("rootadmin", strong_pw) is None  # Blocked while locked out


def test_auth_legacy_sha256_transparent_upgrade(tmp_path: Path) -> None:
    acc_file = tmp_path / "legacy_accounts.json"
    salt = "deadbeef"
    pw = "LegacyStr0ng!Pw"
    acc_file.write_text(
        json.dumps(
            {
                "alice": {
                    "role": "user",
                    "salt": salt,
                    "hash": hashlib.sha256(f"{salt}:{pw}".encode("utf-8")).hexdigest(),
                }
            }
        ),
        encoding="utf-8",
    )
    store = DesktopAccountStore(acc_file)
    assert store.authenticate("alice", pw) == "user"
    upgraded = json.loads(acc_file.read_text(encoding="utf-8"))
    assert upgraded["alice"]["hash"].startswith("scrypt$")


# 2. Vault AES-256-GCM & Legacy Migration
def test_vault_aes_gcm_tamper_wrong_key_and_migration(tmp_path: Path) -> None:
    vault_path = tmp_path / "vault.json"
    v = EncryptedKeyVault(vault_path, master_secret="master-secret-key-A-123456")
    v.set_secret("tenant-1", "openai_key", "sk-test-secret-value")
    assert v.get_secret("tenant-1", "openai_key") == "sk-test-secret-value"

    raw = json.loads(vault_path.read_text(encoding="utf-8"))
    assert raw["tenant-1::openai_key"]["alg"] == "AES-256-GCM"

    # Wrong key fails safely
    v_wrong = EncryptedKeyVault(vault_path, master_secret="wrong-secret-key-B-123456")
    with pytest.raises(ValueError):
        v_wrong.get_secret("tenant-1", "openai_key")

    # Tampered ciphertext rejected
    ct_bytes = bytearray(base64.b64decode(raw["tenant-1::openai_key"]["ct"]))
    ct_bytes[0] ^= 0xFF
    raw["tenant-1::openai_key"]["ct"] = base64.b64encode(bytes(ct_bytes)).decode("ascii")
    vault_path.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(ValueError):
        v.get_secret("tenant-1", "openai_key")

    # Legacy v1 XOR migration preserves credentials
    v2_path = tmp_path / "vault_legacy.json"
    v2 = EncryptedKeyVault(v2_path, master_secret="legacy-master-key-123456")
    nonce_old = secrets.token_bytes(16)
    ct_old = v2._legacy_xor(b"legacy-api-key-9876", nonce_old)
    v2_path.write_text(
        json.dumps(
            {
                "custA::key1": {
                    "nonce": base64.b64encode(nonce_old).decode("ascii"),
                    "ct": base64.b64encode(ct_old).decode("ascii"),
                }
            }
        ),
        encoding="utf-8",
    )
    res = v2.migrate_legacy_entries()
    assert res["migrated"] == 1 and res["failed"] == []
    assert v2.get_secret("custA", "key1") == "legacy-api-key-9876"


# 3. Credentials Manager B64 fallback removed
def test_credentials_manager_rejects_b64_fallback() -> None:
    with pytest.raises(RuntimeError, match="B64"):
        _dpapi_unprotect(b"B64:" + base64.b64encode(b"insecure-secret"))


# 4. OTA Ed25519 Signature & Bundle Rollback
def test_ota_ed25519_verification_and_bundle_rollback(tmp_path: Path) -> None:
    priv_pem, pub_pem = _gen_ed25519_pair()
    artifact = b"MH-Assistant-Installer-Bytes-v2.36"
    manifest_body = {"version": "2.36", "sha256": sha256_bytes(artifact)}
    signed = sign_manifest(manifest_body, priv_pem)

    # Valid signed manifest + matching artifact accepted
    ok, err = verify_release_artifact(signed, artifact, pub_pem)
    assert ok is True and err == ""

    # Unsigned rejected
    ok_u, _ = verify_release_artifact(manifest_body, artifact, pub_pem)
    assert ok_u is False

    # Modified artifact rejected
    ok_m, _ = verify_release_artifact(signed, artifact + b"TAMPER", pub_pem)
    assert ok_m is False

    # Invalid signature rejected
    bad_sig = dict(signed)
    bad_sig["version"] = "9.99"
    ok_s, _ = verify_release_artifact(bad_sig, artifact, pub_pem)
    assert ok_s is False

    # Signed Intelligence Bundle atomic activation + rollback + code-exec block
    mgr = IntelligenceBundleManager(tmp_path / "bundles", pub_pem)
    p1 = {"agents": {"QAAgent": {"enabled": True}}}
    b1 = sign_manifest(
        {"package_version": "1.0.0", "min_app_version": "2.0.0", "payload": p1, "payload_sha256": sha256_bytes(canonical_json_bytes(p1))},
        priv_pem,
    )
    assert mgr.activate_bundle(b1, current_app_version="2.35").ok is True

    # Failed v1.1.0 activation rolls back to 1.0.0
    p2 = {"agents": {"QAAgent": {"enabled": True}, "CodingAgent": {"enabled": True}}}
    b2 = sign_manifest(
        {"package_version": "1.1.0", "min_app_version": "2.0.0", "payload": p2, "payload_sha256": sha256_bytes(canonical_json_bytes(p2))},
        priv_pem,
    )
    rb = mgr.activate_bundle(b2, current_app_version="2.35", simulate_activation_failure=True)
    assert rb.ok is False and rb.rolled_back is True and rb.activated_version == "1.0.0"

    # Executable code fields rejected even when properly signed
    p_evil = {"python_code": "import os; os.system('calc')"}
    b_evil = sign_manifest(
        {"package_version": "1.2.0", "min_app_version": "2.0.0", "payload": p_evil, "payload_sha256": sha256_bytes(canonical_json_bytes(p_evil))},
        priv_pem,
    )
    ev = mgr.activate_bundle(b_evil, current_app_version="2.35")
    assert ev.ok is False and "forbidden" in ev.error.lower()


# 5. Control Plane Auth, RBAC, Tenant Isolation & Audit Log
def test_control_plane_security_and_tenant_isolation() -> None:
    secret = secrets.token_urlsafe(32)
    app, store = create_control_plane_app(signing_secret=secret)
    client = TestClient(app)

    admin_tok = sign_token({"sub": "super-1", "role": "super_admin", "exp": time.time() + 3600}, secret)
    admin_hdr = {"Authorization": f"Bearer {admin_tok}"}

    # Missing & legacy paired-* tokens rejected
    assert client.post("/api/admin/tenants", json={"slug": "a", "name": "A"}).status_code == 401
    assert client.get("/api/client/sync", headers={"Authorization": "Bearer paired-123456"}).status_code == 401

    # Expired token rejected
    exp_tok = sign_token({"sub": "dev-x", "role": "device", "tenant_id": "t1", "exp": time.time() - 10}, secret)
    assert client.get("/api/client/sync", headers={"Authorization": f"Bearer {exp_tok}"}).status_code == 401

    # Create Tenant A & Tenant B
    ta = client.post("/api/admin/tenants", json={"slug": "tenant-a", "name": "Tenant A"}, headers=admin_hdr).json()
    tb = client.post("/api/admin/tenants", json={"slug": "tenant-b", "name": "Tenant B"}, headers=admin_hdr).json()

    reg_a = client.post(
        "/api/admin/installations",
        json={"tenant_id": ta["tenant_id"], "device_id": "pc-a1", "platform": "windows", "app_version": "2.35"},
        headers=admin_hdr,
    ).json()
    dev_a_hdr = {"Authorization": f"Bearer {reg_a['device_token']}"}

    # Tenant A can read own installations; cannot read Tenant B
    assert client.get(f"/api/admin/tenants/{ta['tenant_id']}/installations", headers=dev_a_hdr).status_code == 200
    assert client.get(f"/api/admin/tenants/{tb['tenant_id']}/installations", headers=dev_a_hdr).status_code == 403

    # Non-admin device cannot modify global agent configuration
    assert client.post(
        "/api/admin/agents/config",
        json={"agent_id": "QAAgent", "version": "2.0", "system_instructions": "hacked"},
        headers=dev_a_hdr,
    ).status_code == 403

    # Revoked token rejected (JSON body — no query param exposure)
    jti = client.get("/api/admin/audit-logs", headers=admin_hdr).json()["logs"][0]
    assert jti["action"] in {"register_installation", "create_tenant"}
    tok_parts = reg_a["device_token"].split(".")[0]
    pad = "=" * ((4 - len(tok_parts) % 4) % 4)
    dev_jti = json.loads(base64.urlsafe_b64decode(tok_parts + pad).decode("utf-8"))["jti"]
    assert client.post("/api/admin/tokens/revoke", json={"jti": dev_jti}, headers=admin_hdr).status_code == 200
    assert client.get("/api/client/sync", headers=dev_a_hdr).status_code == 401


# 6. Cloudflare Relay Static Security Contract Check
def test_cloudflare_relay_worker_hardened_contract() -> None:
    worker = Path("services/cloudflare-relay/worker.js").read_text(encoding="utf-8")
    assert 'token.startsWith("paired-")' in worker and "Legacy unsigned paired-* tokens are rejected" in worker
    assert '!expectedSecret || token === expectedSecret || token.startsWith("paired-")' not in worker
    assert 'idFromName("global")' not in worker
    assert "idFromName(`tenant:${tenantId}`)" in worker
    assert "Relay authentication not configured" in worker
    assert "status: 503" in worker
