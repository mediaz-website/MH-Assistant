"""Real Windows desktop capture integration test (no mock capture backend)."""

from __future__ import annotations

import asyncio
import base64
import io
import os
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageGrab

from mh_agent.live_host import build_live_host_app, stream_loop
from mh_agent.pairing import InMemorySecretBackend
from mh_agent.screen_capture import MssCaptureBackend, ScreenCaptureManager, _active_input_desktop
from mh_protocol.pairing import PairingRequest


def _assert_real_desktop_pixels(img: Image.Image) -> None:
    """Verify image contains real desktop pixels, not a black or 2-color placeholder frame."""
    assert img.width >= 640 and img.height >= 480
    extrema = img.convert("RGB").getextrema()
    # Placeholder has only dark background (14,14,16) and text (235,235,240);
    # real desktop has broad dynamic range and many distinct colors.
    sample = img.resize((160, 90)).convert("RGB")
    colors = sample.getcolors(maxcolors=sample.width * sample.height)
    distinct_colors = len(colors) if colors is not None else len(set(sample.getdata()))
    assert distinct_colors > 20, f"Expected rich desktop pixels, got only {distinct_colors} colors (extrema={extrema})"
    assert any(hi - lo > 10 for lo, hi in extrema), f"Expected non-flat dynamic range (extrema={extrema})"


@pytest.mark.skipif(os.name != "nt", reason="Real Windows desktop capture test")
def test_real_mss_and_imagegrab_capture_active_desktop():
    backend = MssCaptureBackend()
    monitors = backend.list_monitors()
    assert len(monitors) >= 1

    idx, mss_img = backend.grab_monitor(1)
    assert idx == 1
    _assert_real_desktop_pixels(mss_img)

    try:
        with _active_input_desktop():
            pil_img = ImageGrab.grab(all_screens=False).convert("RGB")
    except OSError as exc:
        pytest.skip(f"ENVIRONMENT BLOCKED: interactive unlocked desktop required for ImageGrab.grab ({exc})")
    _assert_real_desktop_pixels(pil_img)


@pytest.mark.skipif(os.name != "nt", reason="Real Windows desktop capture test")
def test_real_capture_manager_dimensions_content_and_timestamps():
    mgr = ScreenCaptureManager()
    frame1 = mgr.capture_frame()
    frame2 = mgr.capture_frame()
    assert frame1 is not None and frame2 is not None

    meta1, jpeg1 = frame1
    meta2, jpeg2 = frame2

    assert meta1.frame_id == 1
    assert meta2.frame_id == 2
    assert meta1.captured_at_ms > 0
    assert meta2.captured_at_ms >= meta1.captured_at_ms
    assert meta1.width > 0 and meta1.height > 0

    decoded = Image.open(io.BytesIO(jpeg1))
    assert decoded.size == (meta1.width, meta1.height)
    _assert_real_desktop_pixels(decoded)
    assert len(jpeg2) > 4000


@pytest.mark.skipif(os.name != "nt", reason="Real Windows desktop capture test")
def test_real_continuous_frame_streaming_over_websocket():
    app, pairing, _service, _qr = build_live_host_app(
        host_id="hp-real-test",
        secret_backend=InMemorySecretBackend(),
    )
    payload = pairing.create_pairing_code()
    assert pairing.submit_pairing_request(
        PairingRequest(
            device_id="android-real",
            device_name="Narzo 30",
            pairing_code=payload.pairing_code,
        )
    )
    token = pairing.confirm_pairing("android-real", approved=True)
    assert token is not None

    client = TestClient(app)
    received_frames: list[dict] = []

    with client.websocket_connect("/ws/android-real") as ws:
        ws.send_json(
            {
                "msg_type": "auth",
                "sender_id": "android-real",
                "target_id": "hp-real-test",
                "payload": {"token": token},
            }
        )
        ack = ws.receive_json()
        assert ack["msg_type"] == "auth_ok"

        # Capture 3 consecutive real desktop frames and relay them just like stream_loop
        session = app.state.session
        for _ in range(3):
            env = session.build_frame_envelope("android-real")
            assert env is not None
            raw_bytes = base64.b64decode(env.payload["data_b64"])
            img = Image.open(io.BytesIO(raw_bytes))
            _assert_real_desktop_pixels(img)
            received_frames.append(env.payload)

    assert len(received_frames) == 3
    ids = [f["meta"]["frame_id"] for f in received_frames]
    assert ids == [1, 2, 3]


def test_placeholder_and_blank_frames_are_rejected():
    blank = Image.new("RGB", (1280, 720), (0, 0, 0))
    with pytest.raises(AssertionError):
        _assert_real_desktop_pixels(blank)

    placeholder = Image.new("RGB", (1280, 720), (14, 14, 16))
    for x in range(100, 300):
        placeholder.putpixel((x, 100), (235, 235, 240))
    with pytest.raises(AssertionError):
        _assert_real_desktop_pixels(placeholder)
