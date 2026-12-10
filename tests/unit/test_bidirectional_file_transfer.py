"""Tests for bidirectional file transfer (send & receive) in live_host."""

from __future__ import annotations

import asyncio
import base64
from pathlib import Path

from mh_agent.live_host import build_live_host_app
from mh_agent.pairing import InMemorySecretBackend
from mh_protocol import SignalingEnvelope


def test_bidirectional_file_transfer_handlers(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("webbrowser.open", lambda _url: True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))

    downloads = tmp_path / "Downloads"
    downloads.mkdir(parents=True, exist_ok=True)
    sample = downloads / "report.txt"
    sample.write_bytes(b"hello-mh-transfer")

    app, _pairing, _service, _qr = build_live_host_app(
        host_id="host-ft",
        port=8766,
        secret_backend=InMemorySecretBackend(),
    )

    sent_envelopes: list[SignalingEnvelope] = []

    async def fake_relay_to(_target: str, env: SignalingEnvelope) -> bool:
        sent_envelopes.append(env)
        return True

    monkeypatch.setattr(app.state.relay, "relay_to", fake_relay_to)
    handler = app.state.handle_host_message

    # 1. list_pc_files returns Downloads/report.txt
    asyncio.run(
        handler(
            SignalingEnvelope(
                msg_type="list_pc_files",
                sender_id="dev-1",
                target_id="host-ft",
                payload={"folder": "Downloads"},
            )
        )
    )
    list_envs = [e for e in sent_envelopes if e.msg_type == "pc_files_list"]
    assert len(list_envs) == 1
    names = [f["name"] for f in list_envs[0].payload["files"]]
    assert "report.txt" in names

    # 2. request_file_transfer streams file_transfer_download back
    sent_envelopes.clear()
    asyncio.run(
        handler(
            SignalingEnvelope(
                msg_type="request_file_transfer",
                sender_id="dev-1",
                target_id="host-ft",
                payload={"path": str(sample), "transfer_id": "dl-test-1"},
            )
        )
    )
    dl_envs = [e for e in sent_envelopes if e.msg_type == "file_transfer_download"]
    assert len(dl_envs) == 1
    assert dl_envs[0].payload["filename"] == "report.txt"
    assert base64.b64decode(dl_envs[0].payload["data_b64"]) == b"hello-mh-transfer"

    # 3. file_transfer saves uploaded file into Downloads/MH-Transfers
    sent_envelopes.clear()
    asyncio.run(
        handler(
            SignalingEnvelope(
                msg_type="file_transfer",
                sender_id="dev-1",
                target_id="host-ft",
                payload={
                    "transfer_id": "up-test-1",
                    "filename": "photo.png",
                    "chunk_index": 0,
                    "total_chunks": 1,
                    "data_b64": base64.b64encode(b"png-bytes").decode("ascii"),
                    "copy_to_clipboard": False,
                },
            )
        )
    )
    saved = tmp_path / "Downloads" / "MH-Transfers" / "photo.png"
    assert saved.exists()
    assert saved.read_bytes() == b"png-bytes"
