"""Phase 8 security & privacy abuse-case verification tests."""

from pathlib import Path
from mh_agent.audit_log import AuditLogger
from mh_agent.pairing import InMemorySecretBackend, PairingManager
from mh_agent.voice_router import VoiceIntentRouter
from mh_protocol import IntentRouteType, PairingRequest, VoiceCommandRequest


def test_no_silent_mic_and_no_secret_leak_in_logs(tmp_path: Path):
    audit = AuditLogger(tmp_path / "audit.jsonl")
    audit.log("auth_attempt", token="secret-jwt-123", otp="994422", password="hunter2")
    tail = audit.tail(1)[0]
    assert tail["token"] == "[REDACTED]"
    assert tail["otp"] == "[REDACTED]"
    assert tail["password"] == "[REDACTED]"

    router = VoiceIntentRouter()
    silent = router.parse(
        VoiceCommandRequest(
            request_id="s1",
            transcript="delete all files",
            push_to_talk_confirmed=False,
        )
    )
    assert silent.route == IntentRouteType.UNKNOWN


def test_revoked_device_cannot_reauthenticate():
    pm = PairingManager("h1", "HP-840", "wss://relay.local", InMemorySecretBackend())
    payload = pm.create_pairing_code()
    assert pm.submit_pairing_request(
        PairingRequest(
            device_id="phone-1",
            device_name="Pixel",
            pairing_code=payload.pairing_code,
        )
    )
    tok = pm.confirm_pairing("phone-1", approved=True)
    assert tok is not None
    assert pm.verify_token("phone-1", tok) is True

    assert pm.revoke_device("phone-1") is True
    assert pm.verify_token("phone-1", tok) is False
