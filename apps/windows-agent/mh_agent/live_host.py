"""Live Windows host bridge combining mh_relay, screen streaming, input, and voice."""

import argparse
import asyncio
import contextlib
import json
import os
import socket
import sys
import time
from pathlib import Path
from typing import Any
import uvicorn
import websockets
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

from mh_protocol import (
    AccessMode,
    ActionRequest,
    ActionStatus,
    InputEvent,
    IntentRouteType,
    PairingRequest,
    SignalingEnvelope,
    VoiceCommandRequest,
    WakeCapability,
    WakeStatus,
)
from mh_relay.server import create_relay_app
from .ai_agent import AutonomousAIAgent
from .ai_planner import CloudLLMPlannerProvider, SafePlanExecutor
from .apps_discovery import discover_installed_apps, launch_discovered_app, serialize_apps
from .config import AgentConfig
from .pairing import PairingManager, SecretBackend, hash_token
from .remote_session import RemoteSessionManager
from .service import AgentService
from .voice_router import VoiceIntentRouter
from .web_console import WEB_CONSOLE_HTML
from .wol import WakeManager, inspect_wol_capability


DEFAULT_CLOUDFLARE_RELAY = "wss://relay.mediazhub.com"


def _operator_feed_paths() -> list[Path]:
    return [
        Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "MH-Assistant" / "operator_feed.json",
        Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "MH-Assistant" / "operator_feed.json",
    ]


def record_operator_event(
    *,
    source: str,
    kind: str,
    text: str,
    stage: str = "",
    active_app: str = "",
    request_id: str = "",
) -> None:
    """Persist live Mobile <-> Desktop conversation & PC operator progress events."""
    import time as _t

    entry = {
        "id": f"{int(_t.time() * 1000)}-{kind}",
        "ts": _t.strftime("%H:%M"),
        "source": source,
        "kind": kind,
        "text": text,
        "stage": stage,
        "active_app": active_app,
        "request_id": request_id,
    }
    for p in _operator_feed_paths():
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            items: list[dict] = []
            if p.exists():
                raw = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(raw, list):
                    items = raw
            items.append(entry)
            p.write_text(json.dumps(items[-60:], indent=2, ensure_ascii=False), encoding="utf-8")
            break
        except Exception:
            continue


def get_lan_ip() -> str:
    """Return the primary LAN IPv4 address of this Windows machine."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return str(s.getsockname()[0])
    except OSError:
        return "127.0.0.1"


def _load_or_create_fixed_pair_identity(default_host_id: str) -> tuple[str, str]:
    """Return a persistent (host_id, 6-digit pairing_code) so Pair ID stays fixed across restarts."""
    import secrets

    candidates = [
        Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "MH-Assistant" / "pair_identity.json",
        Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "MH-Assistant" / "pair_identity.json",
    ]
    for p in candidates:
        if p.exists():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                hid = str(data.get("host_id") or "").strip().lower()
                code = str(data.get("pairing_code") or "").strip()
                if hid and len(code) >= 4:
                    return hid, code
            except Exception:
                pass

    code = f"{secrets.randbelow(900000) + 100000}"
    payload = json.dumps({"host_id": default_host_id, "pairing_code": code}, indent=2)
    for p in candidates:
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(payload, encoding="utf-8")
            break
        except Exception:
            continue
    return default_host_id, code


def build_live_host_app(
    host_id: str | None = None,
    port: int = 8765,
    public_relay_url: str | None = DEFAULT_CLOUDFLARE_RELAY,
    secret_backend: SecretBackend | None = None,
    session_manager: RemoteSessionManager | None = None,
) -> tuple[FastAPI, PairingManager, AgentService, str]:
    """Build a FastAPI relay app wired to the local Windows agent and screen stream."""
    cfg = AgentConfig()
    resolved_host_id = host_id or cfg.host_name.lower().replace(" ", "-")
    fixed_code: str | None = None
    if secret_backend is None:
        resolved_host_id, fixed_code = _load_or_create_fixed_pair_identity(resolved_host_id)
    service = AgentService(cfg)
    service.start()
    session = session_manager or RemoteSessionManager(service)

    lan_ip = get_lan_ip()
    local_ws_url = f"ws://{lan_ip}:{port}"
    # Pairing HTTP endpoints (/api/pairing/*) and local WS auth (/ws/{peer_id}) live on this host.
    # Cloudflare relay (relay.mediazhub.com) does NOT serve /api/pairing/* (returns 404).
    relay_url = (
        local_ws_url
        if (public_relay_url is None or public_relay_url == DEFAULT_CLOUDFLARE_RELAY)
        else public_relay_url
    )
    pairing = PairingManager(
        host_id=resolved_host_id,
        host_name=cfg.host_name,
        relay_url=relay_url,
        secret_backend=secret_backend,
    )
    active_payload = pairing.create_pairing_code(ttl_seconds=3650 * 24 * 3600)
    if fixed_code:
        active_payload.pairing_code = fixed_code
        pairing._active_code = active_payload

    _enroll_failures: dict[str, list[float]] = {}

    def verify_or_enroll(peer_id: str, token: str) -> bool:
        if pairing.is_blocked(peer_id):
            return False
        if not token or token.startswith("paired-") or token.startswith("host-"):
            # Never accept fabricated 'paired-<CODE>' or 'host-*' strings as permanent device credentials.
            service.audit.log("enroll_rejected_weak_token", peer_id=peer_id)
            return False
        if pairing.verify_token(peer_id, token):
            return True
        now = time.time()
        recent = [ts for ts in _enroll_failures.get(peer_id, []) if now - ts < 300.0]
        global_recent = [ts for ts in _enroll_failures.get("__global__", []) if now - ts < 300.0]
        if len(recent) >= 5 or len(global_recent) >= 15:
            service.audit.log("enroll_rate_limited", peer_id=peer_id)
            return False
        recent.append(now)
        global_recent.append(now)
        _enroll_failures[peer_id] = recent
        _enroll_failures["__global__"] = global_recent
        return False

    async def handle_host_message(env: SignalingEnvelope) -> None:
        session.start_session(env.sender_id)
        policy = getattr(app.state, "policy", {})
        if env.msg_type == "input":
            if not policy.get("allow_remote_input", True):
                service.audit.log("input_blocked_by_admin", by=env.sender_id)
                return
            rmgr = getattr(app.state, "remote_manager", None)
            if rmgr is not None:
                from .remote_control_v2 import RemotePermissionLevel
                if env.sender_id not in rmgr.peers:
                    rmgr.grant_access(env.sender_id, env.sender_id, RemotePermissionLevel.FULL_CONTROL)
                allowed, reason = rmgr.authorize_action(env.sender_id, "gui_input")
                if not allowed:
                    service.audit.log("input_blocked_by_permission", by=env.sender_id, reason=reason)
                    deny_env = SignalingEnvelope(
                        msg_type="task_update",
                        sender_id=resolved_host_id,
                        target_id=env.sender_id,
                        payload={"task_id": "remote-input", "state": "failed", "message": reason},
                    )
                    await app.state.relay.relay_to(env.sender_id, deny_env)
                    return
            session.capture.set_backgrounded(False)
            app.state.remote_peers.add(env.sender_id)
            event = InputEvent.model_validate(env.payload)
            await asyncio.to_thread(session.process_control_event, event)
            # Post-action frame state check so remote stream reflects updated UI
            try:
                _frame = await asyncio.to_thread(session.capture.capture_frame)
                app.state.last_remote_frame_bytes = len(_frame.payload_bytes) if _frame else 0
            except Exception:
                pass
        elif env.msg_type == "stream_control":
            paused = bool(env.payload.get("paused", False))
            session.capture.set_backgrounded(paused)
            if not paused:
                app.state.remote_peers.add(env.sender_id)
            if not paused or env.payload.get("sync_state"):
                tasks_snapshot = [
                    {
                        "task_id": t.get("task_id") if isinstance(t, dict) else t.task_id,
                        "title": t.get("command") if isinstance(t, dict) else t.command,
                        "status": t.get("status") if isinstance(t, dict) else t.status,
                        "progress": t.get("progress") if isinstance(t, dict) else t.progress,
                        "result_summary": t.get("result_summary") if isinstance(t, dict) else t.result_summary,
                    }
                    for t in app.state.tasks.list_tasks(limit=10)
                ]
                sync_env = SignalingEnvelope(
                    msg_type="task_update",
                    sender_id=resolved_host_id,
                    target_id=env.sender_id,
                    payload={"task_id": "state_sync", "state": "sync", "tasks": tasks_snapshot},
                )
                await app.state.relay.relay_to(env.sender_id, sync_env)
                if app.state.cf_ws is not None:
                    await app.state.cf_ws.send(sync_env.model_dump_json())
        elif env.msg_type == "stream_quality":
            session.capture.set_backgrounded(False)
            app.state.remote_peers.add(env.sender_id)
            p = session.capture.profile
            p.width = int(env.payload.get("width", p.width))
            p.height = int(env.payload.get("height", p.height))
            p.fps = max(1, min(30, int(env.payload.get("fps", p.fps))))
            rmgr = getattr(app.state, "remote_manager", None)
            if rmgr is not None and ("rtt_ms" in env.payload or "battery_saver" in env.payload):
                rmgr.stream_config.apply_network_profile(
                    float(env.payload.get("rtt_ms", 50.0)),
                    battery_saver=bool(env.payload.get("battery_saver", False)),
                )
        elif env.msg_type in {"cancel_task", "voice_interrupt"}:
            service.audit.log("voice_interrupted", by=env.sender_id)
            target_tid = str(env.payload.get("task_id") or "").strip()
            mc = getattr(app.state, "main_coordinator", None)
            for t in app.state.tasks.list_tasks(limit=10):
                t_id = t.get("task_id") if isinstance(t, dict) else t.task_id
                t_st = t.get("status") if isinstance(t, dict) else t.status
                if target_tid and t_id != target_tid:
                    continue
                if t_st in {"pending", "running", "executing", "planning"}:
                    app.state.tasks.update_task(t_id, status="cancelled", active_operation="Cancelled by user", progress=100)
                    if mc is not None:
                        mc.cancel(t_id)
                    c_env = SignalingEnvelope(
                        msg_type="task_update",
                        sender_id=resolved_host_id,
                        target_id=env.sender_id,
                        payload={"task_id": t_id, "state": "cancelled", "message": "Task cancelled."},
                    )
                    await app.state.relay.relay_to(env.sender_id, c_env)
        elif env.msg_type == "voice_command":
            if not policy.get("allow_voice_commands", True):
                service.audit.log("voice_blocked_by_admin", by=env.sender_id)
                return
            vreq = VoiceCommandRequest.model_validate(env.payload)
            seen_ids: set[str] = getattr(app.state, "seen_voice_ids", set())
            if vreq.request_id in seen_ids:
                return
            seen_ids.add(vreq.request_id)
            if len(seen_ids) > 200:
                seen_ids.clear()
            app.state.seen_voice_ids = seen_ids

            task_mgr: TaskManager = app.state.tasks
            approval_mgr: ApprovalManager = app.state.approvals
            if task_mgr.is_duplicate(vreq.transcript, source="mobile"):
                service.audit.log("duplicate_voice_command_ignored", transcript=vreq.transcript[:80])
                return

            async def _execute_voice_async() -> None:

                # Check if this voice message is confirming or cancelling a pending risky approval.
                latest_pending = approval_mgr.get_latest_pending()
                if latest_pending is not None:
                    verdict = classify_voice_confirmation(vreq.transcript)
                    if verdict in {"approve", "deny"}:
                        outcome, item = approval_mgr.resolve(latest_pending.approval_id, vreq.transcript, resolved_by="mobile_voice")
                        if outcome == "approved" and item is not None:
                            exec_req = item.request.model_copy(update={"approved": True})
                            res = await service.execute_action(exec_req)
                            reply_txt = (
                                f"Approve mil gaya, {item.summary} complete ho gaya hai."
                                if res.status == ActionStatus.COMPLETED
                                else f"Approve mila par dikkat aayi: {res.error}"
                            )
                        else:
                            reply_txt = f"Theek hai, {latest_pending.summary} cancel kar diya hai."
                        record_operator_event(
                            source="pc",
                            kind="ai_reply",
                            text=reply_txt,
                            stage=f"Approval: {outcome}",
                            request_id=vreq.request_id,
                        )
                        out_env = SignalingEnvelope(
                            msg_type="voice_response",
                            sender_id=resolved_host_id,
                            target_id=env.sender_id,
                            payload={"spoken_response": reply_txt, "reply_lang": "en-IN"},
                        )
                        await app.state.relay.relay_to(env.sender_id, out_env)
                        if app.state.cf_ws is not None:
                            await app.state.cf_ws.send(out_env.model_dump_json())
                        return

                active_task = task_mgr.start_task(vreq.transcript, source="mobile")
                record_operator_event(
                    source="mobile",
                    kind="user_msg",
                    text=vreq.transcript,
                    stage="Command received → Understanding",
                    request_id=vreq.request_id,
                )

                reply_lang = "hi-IN" if vreq.preferred_language.strip().lower() == "hindi" else "en-IN"

                async def _push_stage(state: str, stage_msg: str, spoken_msg: str | None = None) -> None:
                    t_env = SignalingEnvelope(
                        msg_type="task_update",
                        sender_id=resolved_host_id,
                        target_id=env.sender_id,
                        payload={
                            "task_id": vreq.request_id,
                            "title": vreq.transcript,
                            "state": state,
                            "message": stage_msg,
                        },
                    )
                    await app.state.relay.relay_to(env.sender_id, t_env)
                    if app.state.cf_ws is not None:
                        await app.state.cf_ws.send(t_env.model_dump_json())
                    if spoken_msg is not None:
                        v_env = SignalingEnvelope(
                            msg_type="voice_response",
                            sender_id=resolved_host_id,
                            target_id=env.sender_id,
                            payload={"request_id": vreq.request_id, "spoken_response": spoken_msg, "reply_lang": reply_lang},
                        )
                        await app.state.relay.relay_to(env.sender_id, v_env)
                        if app.state.cf_ws is not None:
                            await app.state.cf_ws.send(v_env.model_dump_json())

                if not vreq.push_to_talk_confirmed:
                    await _push_stage("ignored", "Ignored: push-to-talk was not active.", spoken_msg="Ignored: push-to-talk was not active.")
                    return

                await _push_stage("understanding", "Command received → Understanding")
                provider = CloudLLMPlannerProvider(model=vreq.preferred_model)
                agent = AutonomousAIAgent(
                    service.router,
                    service.audit,
                    provider=provider,
                    task_manager=task_mgr,
                )
                conv_id = vreq.conversation_id or env.sender_id
                reply_lang = "hi-IN" if vreq.preferred_language.strip().lower() == "hindi" else "en-IN"
                try:
                    pc_ctx = (
                        f"Host PC: {pairing.host_name} ({resolved_host_id}), "
                        f"Access Mode: {service.router.access_mode.value}, OS: Windows"
                    )

                    async def _approve_if_safe(step) -> bool:
                        if step.action == "file_delete":
                            approval_mgr.create(
                                ActionRequest(
                                    request_id=f"{vreq.request_id}-{step.step_id}",
                                    action=step.action,
                                    params=step.params,
                                    approved=False,
                                ),
                                summary=f"Delete file {step.params.get('path', '')}",
                                reason="Permanent file deletion requires owner voice confirmation.",
                                risk_level="L2",
                                source="mobile_voice",
                            )
                            return False
                        if step.action == "run_terminal":
                            cmd_low = str(step.params.get("command") or "").lower()
                            if any(bad in cmd_low for bad in ("remove-item", "del ", "rmdir", "format", "shutdown", "restart-computer")):
                                approval_mgr.create(
                                    ActionRequest(
                                        request_id=f"{vreq.request_id}-{step.step_id}",
                                        action=step.action,
                                        params=step.params,
                                        approved=False,
                                    ),
                                    summary=f"Run destructive command: {str(step.params.get('command', ''))[:60]}",
                                    reason="Destructive system command requires owner voice confirmation.",
                                    risk_level="L3",
                                    source="mobile_voice",
                                )
                                return False
                        return service.router.access_mode in {AccessMode.STANDARD, AccessMode.ADVANCED, AccessMode.FULL_OWNER}

                    async def _on_agent_progress(stage: str, detail: str) -> None:
                        await _push_stage(stage, detail)
                        record_operator_event(
                            source="pc",
                            kind="progress",
                            text=detail,
                            stage=stage,
                            request_id=vreq.request_id,
                        )

                    from .language_translator import format_human_reply, translate_and_normalize
                    tr = translate_and_normalize(vreq.transcript)
                    mc = getattr(app.state, "main_coordinator", None)
                    planned_subs = mc.decompose_goal(tr.normalized_english) if mc is not None else []
                    if mc is not None and planned_subs:
                        await _push_stage("executing", f"Executing {len(planned_subs)} step(s) via MainAgent...")
                        deliv = await mc.execute_objective(
                            tr.normalized_english,
                            task_id=vreq.request_id,
                            subtasks=planned_subs,
                        )
                        created_files = [
                            str(h.data.get("path") or h.data.get("created"))
                            for h in deliv.handoffs
                            if h.status == "completed" and isinstance(h.data, dict) and (h.data.get("path") or h.data.get("created"))
                        ]
                        last_status = "complete" if deliv.verified else deliv.status
                        msg = format_human_reply(
                            style=tr.style,
                            status="verified" if deliv.verified else deliv.status,
                            files_created=created_files,
                            error="" if deliv.verified else deliv.summary,
                            verified=bool(deliv.verified),
                        )
                        if tr.style == "hindi":
                            reply_lang = "hi-IN"
                        task_mgr.update_task(
                            active_task.task_id,
                            status="completed" if last_status == "complete" else last_status,
                            active_operation="Completed" if last_status == "complete" else last_status,
                            progress=100,
                            result_summary=msg,
                        )
                    else:
                        agent_res = await agent.run(
                            vreq.transcript,
                            pc_context=pc_ctx,
                            language_mode=vreq.preferred_language,
                            conversation_id=conv_id,
                            approval_callback=_approve_if_safe,
                            on_progress=_on_agent_progress,
                        )
                        reply_lang = agent_res.reply_lang or reply_lang
                        last_status = agent_res.status
                        msg = agent_res.spoken_reply
                        task_mgr.update_task(
                            active_task.task_id,
                            status="completed" if last_status == "complete" else last_status,
                            active_operation="Completed" if last_status == "complete" else last_status,
                            progress=100 if last_status == "complete" else 60,
                            result_summary=msg,
                        )
                except Exception as exc:  # noqa: BLE001
                    last_status = "failed"
                    raw_err = str(exc)
                    lang_low = (vreq.preferred_language or "").strip().lower()
                    if any(tech in raw_err for tech in ("object has no attribute", "Traceback", "KeyError", "TypeError", "ValueError")):
                        if lang_low == "english":
                            msg = "I ran into a small technical issue while handling that on the PC. Please try saying it once more."
                        elif lang_low == "hindi":
                            msg = "कंप्यूटर पर यह काम करते समय एक छोटी तकनीकी दिक्कत आ गई, कृपया एक बार फिर से बोलें।"
                        else:
                            msg = "Ek chhoti technical dikkat aa gayi, please ek baar dobara boliyega."
                    else:
                        msg = f"Ek dikkat aa gayi thi: {raw_err[:120]}"
                    task_mgr.update_task(
                        active_task.task_id,
                        status="failed",
                        active_operation="Failed",
                        progress=100,
                        error=raw_err[:240],
                    )
                record_operator_event(
                    source="pc",
                    kind="ai_reply",
                    text=msg,
                    stage=f"Completed ({last_status})",
                    request_id=vreq.request_id,
                )
                await _push_stage("completed" if last_status == "complete" else last_status, msg, spoken_msg=msg)

            asyncio.create_task(_execute_voice_async())

        elif env.msg_type == "wake_request":
            mac = str(env.payload.get("mac_address") or app.state.power_profile.mac_address or "")
            broadcast_ip = str(env.payload.get("broadcast_ip") or "255.255.255.255")
            port_num = int(env.payload.get("wol_port") or 9)
            try:
                wreq = app.state.wake_manager.dispatch_wake(
                    device_id=str(env.payload.get("device_id") or resolved_host_id),
                    host_id=resolved_host_id,
                    mac_address=mac,
                    requested_by_device_id=env.sender_id,
                    broadcast_ip=broadcast_ip,
                    wol_port=port_num,
                    wol_capability=app.state.power_profile.wol_capability,
                )
                status_payload = wreq.model_dump(mode="json")
            except Exception as exc:  # noqa: BLE001
                status_payload = {
                    "status": WakeStatus.FAILED.value,
                    "detail": str(exc),
                }
            out_env = SignalingEnvelope(
                msg_type="wake_status",
                sender_id=resolved_host_id,
                target_id=env.sender_id,
                payload=status_payload,
            )
            await app.state.relay.relay_to(env.sender_id, out_env)
            if app.state.cf_ws is not None:
                await app.state.cf_ws.send(out_env.model_dump_json())

        elif env.msg_type == "file_transfer":
            import base64
            import subprocess

            transfer_id = str(env.payload.get("transfer_id") or "ft")
            raw_name = str(env.payload.get("filename") or "received_file.bin")
            safe_name = Path(raw_name).name or "received_file.bin"
            chunk_idx = int(env.payload.get("chunk_index") or 0)
            total_chunks = max(1, int(env.payload.get("total_chunks") or 1))
            data_b64 = str(env.payload.get("data_b64") or "")
            copy_clip = bool(env.payload.get("copy_to_clipboard", True))

            buffers: dict[str, dict[int, bytes]] = getattr(app.state, "file_transfer_buffers", {})
            app.state.file_transfer_buffers = buffers
            try:
                chunk_bytes = base64.b64decode(data_b64)
            except Exception:
                chunk_bytes = b""
            buf = buffers.setdefault(transfer_id, {})
            buf[chunk_idx] = chunk_bytes

            if len(buf) >= total_chunks:
                ordered = b"".join(buf[i] for i in sorted(buf.keys()))
                buffers.pop(transfer_id, None)
                dest_dir = Path.home() / "Downloads" / "MH-Transfers"
                dest_dir.mkdir(parents=True, exist_ok=True)
                dest_path = dest_dir / safe_name
                if dest_path.exists():
                    stem = dest_path.stem
                    suf = dest_path.suffix
                    idx = 1
                    while (dest_dir / f"{stem}_{idx}{suf}").exists():
                        idx += 1
                    dest_path = dest_dir / f"{stem}_{idx}{suf}"
                dest_path.write_bytes(ordered)
                if copy_clip and os.name == "nt":
                    try:
                        escaped = str(dest_path).replace("'", "''")
                        subprocess.run(
                            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", f"Set-Clipboard -Path '{escaped}'"],
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                            timeout=6,
                            check=False,
                        )
                    except Exception:
                        pass
                service.audit.log("file_transfer_received", filename=dest_path.name, bytes=len(ordered), by=env.sender_id)
                reply_msg = f"{dest_path.name} laptop ke Downloads/MH-Transfers mein save aur clipboard par copy ho gaya hai — kahin bhi Ctrl+V se paste kar lo!"
                for out_env in (
                    SignalingEnvelope(
                        msg_type="task_update",
                        sender_id=resolved_host_id,
                        target_id=env.sender_id,
                        payload={
                            "task_id": transfer_id,
                            "title": f"File Transfer: {dest_path.name}",
                            "state": "completed",
                            "message": reply_msg,
                            "saved_path": str(dest_path),
                        },
                    ),
                    SignalingEnvelope(
                        msg_type="voice_response",
                        sender_id=resolved_host_id,
                        target_id=env.sender_id,
                        payload={"spoken_response": reply_msg, "reply_lang": "en-IN"},
                    ),
                ):
                    await app.state.relay.relay_to(env.sender_id, out_env)
                    if app.state.cf_ws is not None:
                        await app.state.cf_ws.send(out_env.model_dump_json())

        elif env.msg_type == "list_pc_files":
            import subprocess

            folder_name = str(env.payload.get("folder") or "Downloads").strip()

            def _collect_pc_files(target_folder: str) -> dict[str, Any]:
                home = Path.home()
                folder_map = {
                    "Downloads": home / "Downloads",
                    "Desktop": home / "Desktop",
                    "Documents": home / "Documents",
                    "Pictures": home / "Pictures",
                    "MH-Transfers": home / "Downloads" / "MH-Transfers",
                }
                clip_files: list[dict[str, Any]] = []
                if os.name == "nt":
                    try:
                        res = subprocess.run(
                            [
                                "powershell",
                                "-NoProfile",
                                "-WindowStyle",
                                "Hidden",
                                "-Command",
                                "Get-Clipboard -Format FileDropList | ForEach-Object { $_.FullName }",
                            ],
                            capture_output=True,
                            text=True,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                            timeout=4,
                            check=False,
                        )
                        for line in (res.stdout or "").splitlines():
                            cp = Path(line.strip())
                            if cp.is_file():
                                st = cp.stat()
                                clip_files.append(
                                    {
                                        "name": cp.name,
                                        "path": str(cp),
                                        "size": st.st_size,
                                        "mtime": int(st.st_mtime),
                                    }
                                )
                    except Exception:
                        pass
                if target_folder == "Clipboard":
                    return {
                        "folder": "Clipboard",
                        "files": clip_files,
                        "clipboard_files": clip_files,
                    }
                target_dir = folder_map.get(target_folder, home / "Downloads")
                items: list[dict[str, Any]] = []
                if target_dir.exists() and target_dir.is_dir():
                    entries = [
                        p
                        for p in target_dir.iterdir()
                        if p.is_file() and not p.name.startswith(".")
                    ]
                    entries.sort(key=lambda p: p.stat().st_mtime, reverse=True)
                    for p in entries[:60]:
                        try:
                            st = p.stat()
                            items.append(
                                {
                                    "name": p.name,
                                    "path": str(p),
                                    "size": st.st_size,
                                    "mtime": int(st.st_mtime),
                                }
                            )
                        except Exception:
                            continue
                return {
                    "folder": target_folder,
                    "files": items,
                    "clipboard_files": clip_files,
                }

            listing = await asyncio.to_thread(_collect_pc_files, folder_name)
            out_env = SignalingEnvelope(
                msg_type="pc_files_list",
                sender_id=resolved_host_id,
                target_id=env.sender_id,
                payload=listing,
            )
            await app.state.relay.relay_to(env.sender_id, out_env)
            if app.state.cf_ws is not None:
                await app.state.cf_ws.send(out_env.model_dump_json())

        elif env.msg_type == "request_file_transfer":
            import base64
            import subprocess

            raw_path = str(env.payload.get("path") or "").strip()
            from_clip = bool(env.payload.get("from_clipboard", False))
            transfer_id = str(
                env.payload.get("transfer_id") or f"dl-{int(time.time() * 1000)}"
            )
            if from_clip and not raw_path and os.name == "nt":
                try:
                    res = subprocess.run(
                        [
                            "powershell",
                            "-NoProfile",
                            "-WindowStyle",
                            "Hidden",
                            "-Command",
                            "Get-Clipboard -Format FileDropList | Select-Object -First 1 -ExpandProperty FullName",
                        ],
                        capture_output=True,
                        text=True,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                        timeout=4,
                        check=False,
                    )
                    raw_path = (res.stdout or "").strip()
                except Exception:
                    raw_path = ""

            target_path = Path(raw_path).resolve() if raw_path else None
            if (
                target_path is None
                or not target_path.exists()
                or not target_path.is_file()
                or target_path.stat().st_size > 50 * 1024 * 1024
            ):
                err_env = SignalingEnvelope(
                    msg_type="task_update",
                    sender_id=resolved_host_id,
                    target_id=env.sender_id,
                    payload={
                        "task_id": transfer_id,
                        "title": "File Receive",
                        "state": "failed",
                        "message": "Requested file not found or exceeds 50 MB limit.",
                    },
                )
                await app.state.relay.relay_to(env.sender_id, err_env)
                if app.state.cf_ws is not None:
                    await app.state.cf_ws.send(err_env.model_dump_json())
                return

            raw_bytes = await asyncio.to_thread(target_path.read_bytes)
            chunk_size = 192 * 1024
            total_chunks = max(1, (len(raw_bytes) + chunk_size - 1) // chunk_size)
            for idx in range(total_chunks):
                chunk = raw_bytes[idx * chunk_size : (idx + 1) * chunk_size]
                dl_env = SignalingEnvelope(
                    msg_type="file_transfer_download",
                    sender_id=resolved_host_id,
                    target_id=env.sender_id,
                    payload={
                        "transfer_id": transfer_id,
                        "filename": target_path.name,
                        "chunk_index": idx,
                        "total_chunks": total_chunks,
                        "total_bytes": len(raw_bytes),
                        "data_b64": base64.b64encode(chunk).decode("ascii"),
                    },
                )
                await app.state.relay.relay_to(env.sender_id, dl_env)
                if app.state.cf_ws is not None:
                    await app.state.cf_ws.send(dl_env.model_dump_json())
                if idx + 1 < total_chunks:
                    await asyncio.sleep(0.015)

            service.audit.log(
                "file_transfer_sent",
                filename=target_path.name,
                bytes=len(raw_bytes),
                to=env.sender_id,
            )

        elif env.msg_type == "request_app_update":
            import base64
            from .config import APP_VERSION

            apk_candidates = [
                Path(r"C:\Antigravity projects\mh-computer-assistant\apps\android\build\app\outputs\flutter-apk\app-release.apk"),
                Path(r"C:\Antigravity projects\mh-computer-assistant\release\MH-Computer-Assistant-v1.0.0\Android\MH-Computer-Assistant-Android.apk"),
            ]
            if getattr(sys, "frozen", False):
                apk_candidates.insert(0, Path(sys.executable).parent / "app-release.apk")
            existing_apks = [p for p in apk_candidates if p.exists() and p.is_file()]
            apk_path = max(existing_apks, key=lambda p: p.stat().st_mtime) if existing_apks else None
            transfer_id = str(env.payload.get("transfer_id") or f"apk-{int(time.time() * 1000)}")
            if apk_path is None:
                err_env = SignalingEnvelope(
                    msg_type="task_update",
                    sender_id=resolved_host_id,
                    target_id=env.sender_id,
                    payload={
                        "task_id": "mobile-relay-update-error",
                        "title": "App Update",
                        "state": "failed",
                        "message": "APK file not found on PC host.",
                    },
                )
                await app.state.relay.relay_to(env.sender_id, err_env)
                if app.state.cf_ws is not None:
                    await app.state.cf_ws.send(err_env.model_dump_json())
                return

            raw_bytes = await asyncio.to_thread(apk_path.read_bytes)
            chunk_size = 192 * 1024
            total_chunks = max(1, (len(raw_bytes) + chunk_size - 1) // chunk_size)
            for idx in range(total_chunks):
                chunk = raw_bytes[idx * chunk_size : (idx + 1) * chunk_size]
                dl_env = SignalingEnvelope(
                    msg_type="file_transfer_download",
                    sender_id=resolved_host_id,
                    target_id=env.sender_id,
                    payload={
                        "transfer_id": transfer_id,
                        "filename": "app-release.apk",
                        "is_app_update": True,
                        "version": APP_VERSION,
                        "chunk_index": idx,
                        "total_chunks": total_chunks,
                        "total_bytes": len(raw_bytes),
                        "data_b64": base64.b64encode(chunk).decode("ascii"),
                    },
                )
                await app.state.relay.relay_to(env.sender_id, dl_env)
                if app.state.cf_ws is not None:
                    await app.state.cf_ws.send(dl_env.model_dump_json())
                if idx + 1 < total_chunks:
                    await asyncio.sleep(0.01)
            service.audit.log("app_update_sent_via_relay", version=APP_VERSION, bytes=len(raw_bytes), to=env.sender_id)

        elif env.msg_type == "list_apps":
            if bool(env.payload.get("refresh", False)):
                app.state.installed_apps = await asyncio.to_thread(discover_installed_apps)
            out_env = SignalingEnvelope(
                msg_type="apps_list",
                sender_id=resolved_host_id,
                target_id=env.sender_id,
                payload={"apps": serialize_apps(app.state.installed_apps)},
            )
            await app.state.relay.relay_to(env.sender_id, out_env)
            if app.state.cf_ws is not None:
                await app.state.cf_ws.send(out_env.model_dump_json())

        elif env.msg_type == "launch_app":
            if not policy.get("allow_app_launches", True):
                service.audit.log("app_launch_blocked_by_admin", by=env.sender_id)
                return
            target = str(env.payload.get("app_id") or env.payload.get("name") or "")
            try:
                launched = launch_discovered_app(target, app.state.installed_apps)
                service.audit.log("app_launched_remote", app=launched.name, by=env.sender_id)
                st, msg = "complete", f"Launched {launched.name}"
            except Exception as exc:  # noqa: BLE001
                st, msg = "failed", str(exc)
            out_env = SignalingEnvelope(
                msg_type="task_update",
                sender_id=resolved_host_id,
                target_id=env.sender_id,
                payload={
                    "task_id": f"app-{target}",
                    "title": f"Launch {target}",
                    "state": st,
                    "message": msg,
                },
            )
            await app.state.relay.relay_to(env.sender_id, out_env)
            if app.state.cf_ws is not None:
                await app.state.cf_ws.send(out_env.model_dump_json())

    app = create_relay_app(
        verify_token=verify_or_enroll,
        host_id=resolved_host_id,
        on_host_message=handle_host_message,
    )
    app.state.session = session
    app.state.service = service
    app.state.pairing = pairing
    app.state.handle_host_message = handle_host_message
    app.state.remote_peers = set()
    app.state.cf_ws = None
    app.state.port = port
    app.state.policy = {
        "allow_remote_input": True,
        "allow_voice_commands": True,
        "allow_app_launches": True,
    }
    app.state.power_profile = inspect_wol_capability(
        host_id=resolved_host_id,
        host_name=service.config.host_name,
    )
    from .ai_tools import AIToolsManager
    from .approval_manager import ApprovalManager, classify_voice_confirmation
    from .credentials_manager import CredentialsManager
    from .mcp_server import MCPServer
    from .task_manager import TaskManager

    app.state.credentials = CredentialsManager()
    app.state.ai_tools = AIToolsManager(app.state.credentials)
    app.state.approvals = ApprovalManager()
    from .persistence import get_operator_db

    app.state.tasks = TaskManager(db=get_operator_db())
    app.state.mcp = MCPServer(service.router, app.state.tasks)
    from .remote_control_v2 import MhToMhRemoteManager
    app.state.remote_manager = MhToMhRemoteManager(owner_device_id=resolved_host_id)

    app.state.installed_apps = discover_installed_apps()
    app.state.wake_manager = WakeManager(
        is_authorized_device=lambda dev_id: any(
            d.device_id == dev_id and not d.revoked for d in pairing.list_devices()
        ),
        audit_fn=lambda msg: service.audit.log(msg),
    )

    class WakeBody(BaseModel):
        mac_address: str = ""
        broadcast_ip: str = "255.255.255.255"
        wol_port: int = 9

    def _authenticate_http(device_id: str | None, authorization: str | None) -> str:
        if not device_id or not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(status_code=401, detail="Missing device credentials.")
        token = authorization.removeprefix("Bearer ").strip()
        if not pairing.verify_token(device_id, token):
            raise HTTPException(status_code=403, detail="Invalid or revoked device token.")
        return device_id

    class LaunchAppBody(BaseModel):
        app_id: str = ""
        name: str = ""

    @app.get("/api/installed-apps")
    async def get_installed_apps(
        refresh: bool = False,
        x_mh_device_id: str | None = Header(default=None),
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        _authenticate_http(x_mh_device_id, authorization)
        if refresh:
            app.state.installed_apps = await asyncio.to_thread(discover_installed_apps)
        return {"apps": serialize_apps(app.state.installed_apps)}

    @app.post("/api/installed-apps/launch")
    async def launch_installed_app_http(
        body: LaunchAppBody,
        x_mh_device_id: str | None = Header(default=None),
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        caller_id = _authenticate_http(x_mh_device_id, authorization)
        target = body.app_id or body.name
        try:
            launched = launch_discovered_app(target, app.state.installed_apps)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        service.audit.log("app_launched_http", app=launched.name, by=caller_id)
        return {"status": "launched", "app": launched.name, "app_id": launched.app_id}

    @app.get("/api/power-profile")
    async def get_power_profile(
        x_mh_device_id: str | None = Header(default=None),
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        _authenticate_http(x_mh_device_id, authorization)
        return app.state.power_profile.model_dump(mode="json")

    @app.get("/api/approvals")
    async def get_approvals(
        x_mh_device_id: str | None = Header(default=None),
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        _authenticate_http(x_mh_device_id, authorization)
        return {
            "pending": app.state.approvals.list_pending(),
            "history": app.state.approvals.list_all(limit=25),
        }

    class ApprovalResponseBody(BaseModel):
        decision: str = ""
        source: str = "ui"

    @app.post("/api/approvals/{approval_id}/respond")
    async def respond_to_approval(
        approval_id: str,
        body: ApprovalResponseBody,
        x_mh_device_id: str | None = Header(default=None),
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        caller_id = _authenticate_http(x_mh_device_id, authorization)
        outcome, item = app.state.approvals.resolve(
            approval_id,
            body.decision,
            resolved_by=body.source or caller_id,
        )
        if outcome == "approved" and item is not None:
            res = await service.execute_action(item.request.model_copy(update={"approved": True}))
            return {
                "outcome": "approved",
                "executed": res.status == ActionStatus.COMPLETED,
                "result": res.model_dump(mode="json"),
            }
        return {"outcome": outcome, "item": item.to_dict() if item else None}

    @app.get("/api/tasks")
    async def get_tasks(
        x_mh_device_id: str | None = Header(default=None),
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        _authenticate_http(x_mh_device_id, authorization)
        return {
            "active": app.state.tasks.active_tasks(),
            "history": app.state.tasks.list_tasks(limit=50),
            "events": app.state.tasks.list_events(limit=50),
        }

    @app.get("/api/credentials")
    async def get_credentials_status(
        x_mh_device_id: str | None = Header(default=None),
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        _authenticate_http(x_mh_device_id, authorization)
        return {
            "credentials_dir": str(app.state.credentials.credentials_dir),
            "providers": app.state.credentials.list_statuses(),
        }

    class CredentialSaveBody(BaseModel):
        provider_id: str
        secret: str

    @app.post("/api/credentials")
    async def save_credential(
        body: CredentialSaveBody,
        x_mh_device_id: str | None = Header(default=None),
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        _authenticate_http(x_mh_device_id, authorization)
        return app.state.credentials.set_credential(body.provider_id, body.secret)

    @app.delete("/api/credentials/{provider_id}")
    async def delete_credential(
        provider_id: str,
        x_mh_device_id: str | None = Header(default=None),
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        _authenticate_http(x_mh_device_id, authorization)
        return app.state.credentials.delete_credential(provider_id)

    @app.get("/api/ai-tools")
    async def list_ai_tools(
        x_mh_device_id: str | None = Header(default=None),
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        _authenticate_http(x_mh_device_id, authorization)
        return {"tools": app.state.ai_tools.list_tools()}

    class AIConsultBody(BaseModel):
        tool_id: str
        prompt: str = ""
        open_browser: bool = True

    @app.post("/api/ai-tools/consult")
    async def consult_ai_tool(
        body: AIConsultBody,
        x_mh_device_id: str | None = Header(default=None),
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        _authenticate_http(x_mh_device_id, authorization)
        if not body.prompt.strip():
            return app.state.ai_tools.open_in_browser(body.tool_id)
        return await asyncio.to_thread(
            app.state.ai_tools.consult,
            body.tool_id,
            body.prompt,
            body.open_browser,
        )

    @app.post("/mcp")
    async def mcp_jsonrpc(
        payload: dict[str, object],
        x_mh_device_id: str | None = Header(default=None),
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        _authenticate_http(x_mh_device_id, authorization)
        return await app.state.mcp.handle_jsonrpc(payload)

    @app.get("/api/system-health")
    async def get_system_health(
        x_mh_device_id: str | None = Header(default=None),
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        _authenticate_http(x_mh_device_id, authorization)
        import psutil
        from .config import APP_VERSION
        res = await service.execute_action(
            ActionRequest(request_id="health-check", action="system_status", params={})
        )
        disk = psutil.disk_usage(os.path.abspath(os.sep))
        return {
            "system": res.data,
            "disk_percent": disk.percent,
            "disk_free_gb": round(disk.free / (1024 ** 3), 2),
            "access_mode": service.router.access_mode.value,
            "pending_approvals": len(app.state.approvals.list_pending()),
            "active_tasks": len(app.state.tasks.active_tasks()),
            "version": APP_VERSION,
        }

    @app.get("/api/logs")
    async def get_audit_logs(
        x_mh_device_id: str | None = Header(default=None),
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        _authenticate_http(x_mh_device_id, authorization)
        entries: list[str] = []
        try:
            log_p = Path(service.audit.log_path)
            if log_p.is_file():
                entries = log_p.read_text(encoding="utf-8", errors="replace").splitlines()[-60:]
        except Exception:
            entries = []
        return {"logs": entries}

    @app.get("/api/files/browse")
    async def browse_approved_files(
        path: str = "Desktop",
        x_mh_device_id: str | None = Header(default=None),
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        _authenticate_http(x_mh_device_id, authorization)
        res = await service.execute_action(
            ActionRequest(request_id="browse-files", action="file_list", params={"path": path})
        )
        return res.model_dump(mode="json")

    class FileUploadBody(BaseModel):
        filename: str
        data_b64: str
        copy_to_clipboard: bool = True

    @app.post("/api/files/upload")
    async def upload_file_to_laptop(
        body: FileUploadBody,
        x_device_id: str | None = Header(default=None, alias="X-Device-Id"),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> dict[str, object]:
        import base64
        import subprocess

        caller_id = _authenticate_http(x_device_id, authorization)
        safe_name = Path(body.filename).name or "uploaded_file.bin"
        raw = base64.b64decode(body.data_b64)
        dest_dir = Path.home() / "Downloads" / "MH-Transfers"
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_path = dest_dir / safe_name
        if dest_path.exists():
            stem, suf, idx = dest_path.stem, dest_path.suffix, 1
            while (dest_dir / f"{stem}_{idx}{suf}").exists():
                idx += 1
            dest_path = dest_dir / f"{stem}_{idx}{suf}"
        dest_path.write_bytes(raw)
        if body.copy_to_clipboard and os.name == "nt":
            try:
                escaped = str(dest_path).replace("'", "''")
                subprocess.run(
                    ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", f"Set-Clipboard -Path '{escaped}'"],
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    timeout=6,
                    check=False,
                )
            except Exception:
                pass
        service.audit.log("file_uploaded_http", filename=dest_path.name, bytes=len(raw), by=caller_id)
        return {"ok": True, "filename": dest_path.name, "path": str(dest_path), "bytes": len(raw)}

    _pair_req_attempts: dict[str, list[float]] = {}

    # Allow instant secure pairing when the user physically scans the live QR on the unlocked PC screen.
    # Blocked devices, invalid/reused codes, rate limits, and real CSPRNG token + WS auth_ok are ALL still enforced.
    app.state.auto_approve_qr = True
    app.state.persistent_qr = True

    @app.post("/api/pairing/request")
    async def submit_pairing_request_http(body: dict[str, Any]) -> dict[str, object]:
        device_id = str(body.get("device_id") or "").strip()
        device_name = str(body.get("device_name") or device_id).strip()
        pairing_code = str(body.get("pairing_code") or "").strip().upper()
        request_nonce = str(body.get("request_nonce") or "").strip()
        if not device_id or not pairing_code:
            raise HTTPException(status_code=400, detail="device_id and pairing_code are required.")
        if pairing.is_blocked(device_id):
            raise HTTPException(status_code=403, detail="Device is blocked.")
        now_ts = time.time()
        recent = [ts for ts in _pair_req_attempts.get(device_id, []) if now_ts - ts < 60.0]
        if len(recent) >= 10:
            service.audit.log("pairing_request_rate_limited", peer_id=device_id)
            raise HTTPException(status_code=429, detail="Too many pairing attempts. Wait a minute and try again.")
        recent.append(now_ts)
        _pair_req_attempts[device_id] = recent
        ok = pairing.submit_pairing_request(
            PairingRequest(
                device_id=device_id,
                device_name=device_name,
                pairing_code=pairing_code,
            ),
            request_nonce=request_nonce,
            persistent_qr=bool(getattr(app.state, "persistent_qr", True)),
        )
        if not ok:
            raise HTTPException(status_code=401, detail="Invalid, expired, or already-used pairing code.")
        if getattr(app.state, "auto_approve_qr", True):
            raw_token = pairing.confirm_pairing(device_id, approved=True, credential_ttl_days=3650)
            if raw_token:
                service.audit.log("pairing_auto_approved_qr", peer_id=device_id)
                return {
                    "ok": True,
                    "status": "approved",
                    "host_id": pairing.host_id,
                    "host_name": pairing.host_name,
                    "relay_url": pairing.relay_url,
                    "device_id": device_id,
                    "token": raw_token,
                }
        service.audit.log("pairing_request_queued", peer_id=device_id)
        return {
            "ok": True,
            "status": "awaiting_approval",
            "host_id": pairing.host_id,
            "host_name": pairing.host_name,
            "relay_url": pairing.relay_url,
            "device_id": device_id,
        }

    def _require_local_host_or_auth(
        request: Request,
        x_mh_device_id: str | None = None,
        authorization: str | None = None,
    ) -> None:
        client_host = (request.client.host if request.client else "").strip().lower()
        if client_host in {"127.0.0.1", "::1", "localhost", "testclient"}:
            return
        _authenticate_http(x_mh_device_id, authorization)

    @app.get("/api/pairing/pending")
    async def list_pending_pairings_http(
        request: Request,
        x_mh_device_id: str | None = Header(default=None),
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        _require_local_host_or_auth(request, x_mh_device_id, authorization)
        return {"pending": pairing.list_pending_requests()}

    @app.get("/api/pairing/status/{device_id}")
    async def pairing_status_http(device_id: str, request_nonce: str = "") -> dict[str, object]:
        st = pairing.get_pairing_status(device_id, request_nonce=request_nonce.strip())
        status = st.get("status")
        if status == "blocked":
            raise HTTPException(status_code=403, detail="Device is blocked.")
        if status == "forbidden":
            raise HTTPException(status_code=403, detail="Request nonce mismatch.")
        return st

    @app.post("/api/pairing/ack")
    async def ack_pairing_delivery_http(body: dict[str, Any]) -> dict[str, object]:
        device_id = str(body.get("device_id") or "").strip()
        request_nonce = str(body.get("request_nonce") or "").strip()
        if not device_id:
            raise HTTPException(status_code=400, detail="device_id is required.")
        ok = pairing.acknowledge_pairing_delivery(device_id, request_nonce=request_nonce)
        return {"ok": ok, "device_id": device_id}

    @app.post("/api/pairing/code/refresh")
    async def refresh_pairing_code_http(
        request: Request,
        x_mh_device_id: str | None = Header(default=None),
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        _require_local_host_or_auth(request, x_mh_device_id, authorization)
        payload = pairing.create_pairing_code(ttl_seconds=3650 * 24 * 3600)
        return {
            "ok": True,
            "host_id": payload.host_id,
            "host_name": payload.host_name,
            "pairing_code": payload.pairing_code,
            "relay_url": payload.relay_url,
            "expires_at": payload.expires_at.isoformat(),
            "qr_json": payload.model_dump_json(),
        }

    @app.post("/api/pairing/confirm")
    async def confirm_pairing_http(
        request: Request,
        body: dict[str, Any],
        x_mh_device_id: str | None = Header(default=None),
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        _require_local_host_or_auth(request, x_mh_device_id, authorization)
        device_id = str(body.get("device_id") or "").strip()
        approved = bool(body.get("approved", False))
        mode = str(body.get("mode") or "keep_connected").strip().lower()
        ttl_days = 1 if mode == "allow_once" else 3650
        if not device_id:
            raise HTTPException(status_code=400, detail="device_id is required.")
        if pairing.is_blocked(device_id):
            raise HTTPException(status_code=403, detail="Device is blocked.")
        raw_token = pairing.confirm_pairing(device_id, approved=approved, credential_ttl_days=ttl_days)
        if not approved:
            service.audit.log("pairing_rejected", peer_id=device_id)
            return {"ok": False, "status": "rejected", "device_id": device_id}
        if raw_token is None:
            raise HTTPException(status_code=404, detail="No pending pairing request for this device_id.")
        service.audit.log("pairing_confirmed", peer_id=device_id, mode=mode)
        return {
            "ok": True,
            "status": "paired",
            "mode": mode,
            "ttl_days": ttl_days,
            "host_id": pairing.host_id,
            "host_name": pairing.host_name,
            "relay_url": pairing.relay_url,
            "device_id": device_id,
            "token": raw_token,
        }

    @app.post("/api/pairing/verify")
    async def verify_pairing_http(body: dict[str, Any]) -> dict[str, object]:
        device_id = str(body.get("device_id") or "").strip()
        token = str(body.get("token") or "").strip()
        if not device_id or not token or token.startswith("paired-"):
            raise HTTPException(status_code=401, detail="Invalid or weak credential rejected.")
        if pairing.is_blocked(device_id):
            raise HTTPException(status_code=403, detail="Device is blocked.")
        if not pairing.verify_token(device_id, token):
            raise HTTPException(status_code=401, detail="Authentication failed: invalid, revoked, or expired token.")
        return {
            "ok": True,
            "status": "authenticated",
            "host_id": pairing.host_id,
            "host_name": pairing.host_name,
            "device_id": device_id,
        }

    @app.get("/api/pairing/history")
    async def get_pairing_history(
        x_mh_device_id: str | None = Header(default=None),
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        _authenticate_http(x_mh_device_id, authorization)
        return {"history": pairing.list_history()}

    @app.post("/api/pairing/{device_id}/unpair")
    async def unpair_device_http(
        device_id: str,
        x_mh_device_id: str | None = Header(default=None),
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        _authenticate_http(x_mh_device_id, authorization)
        return {"ok": pairing.unpair_device(device_id), "device_id": device_id}

    @app.post("/api/pairing/{device_id}/block")
    async def block_device_http(
        device_id: str,
        x_mh_device_id: str | None = Header(default=None),
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        _authenticate_http(x_mh_device_id, authorization)
        return {"ok": pairing.block_device(device_id), "device_id": device_id}

    @app.post("/api/pairing/{device_id}/unblock")
    async def unblock_device_http(
        device_id: str,
        x_mh_device_id: str | None = Header(default=None),
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        _authenticate_http(x_mh_device_id, authorization)
        return {"ok": pairing.unblock_device(device_id), "device_id": device_id}

    @app.post("/devices/{target_device_id}/wake")
    async def wake_device(
        target_device_id: str,
        body: WakeBody,
        x_mh_device_id: str | None = Header(default=None),
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        caller_id = _authenticate_http(x_mh_device_id, authorization)
        mac = body.mac_address or app.state.power_profile.mac_address
        try:
            req = app.state.wake_manager.dispatch_wake(
                device_id=target_device_id,
                host_id=resolved_host_id,
                mac_address=mac,
                requested_by_device_id=caller_id,
                broadcast_ip=body.broadcast_ip,
                wol_port=body.wol_port,
                wol_capability=app.state.power_profile.wol_capability,
            )
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=429, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return req.model_dump(mode="json")

    @app.get("/wake-requests/{request_id}")
    async def get_wake_request(
        request_id: str,
        x_mh_device_id: str | None = Header(default=None),
        authorization: str | None = Header(default=None),
    ) -> dict[str, object]:
        _authenticate_http(x_mh_device_id, authorization)
        req = app.state.wake_manager.get_request(request_id)
        if req is None:
            raise HTTPException(status_code=404, detail="Wake request not found.")
        return req.model_dump(mode="json")

    def _find_apk_path() -> Path | None:
        release_candidates = [
            Path(r"C:\Antigravity projects\mh-computer-assistant\apps\android\build\app\outputs\flutter-apk\app-release.apk"),
            Path(r"C:\Antigravity projects\mh-computer-assistant\dist\MH-Computer-Assistant-Android.apk"),
            Path(r"C:\Antigravity projects\mh-computer-assistant\release\MH-Computer-Assistant-v1.0.0\Android\MH-Computer-Assistant-Android.apk"),
        ]
        if getattr(sys, "frozen", False):
            release_candidates.insert(0, Path(sys.executable).parent / "MH-Computer-Assistant-Android.apk")
        existing_release = [p for p in release_candidates if p.exists() and p.is_file()]
        if existing_release:
            return max(existing_release, key=lambda p: p.stat().st_mtime)
        debug_candidates = [
            Path(r"C:\Antigravity projects\mh-computer-assistant\apps\android\build\app\outputs\flutter-apk\app-debug.apk"),
        ]
        if getattr(sys, "frozen", False):
            debug_candidates.insert(0, Path(sys.executable).parent / "MH-Computer-Assistant-debug.apk")
        existing_debug = [p for p in debug_candidates if p.exists() and p.is_file()]
        if not existing_debug:
            return None
        return max(existing_debug, key=lambda p: p.stat().st_mtime)

    @app.get("/api/app-version")
    async def app_version() -> dict[str, object]:
        from .config import APP_VERSION

        apk = _find_apk_path()
        return {
            "version": APP_VERSION,
            "available": apk is not None,
            "size_bytes": apk.stat().st_size if apk else 0,
            "apk_path": f"/api/app-update.apk?v={APP_VERSION}",
        }

    @app.get("/api/app-update.apk")
    async def app_update_apk() -> FileResponse:
        from .config import APP_VERSION

        apk = _find_apk_path()
        if apk is None:
            raise HTTPException(status_code=404, detail="APK update file not found on host.")
        return FileResponse(
            path=str(apk),
            media_type="application/vnd.android.package-archive",
            filename=f"MH-Assistant-v{APP_VERSION}.apk",
            headers={
                "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
                "Pragma": "no-cache",
            },
        )

    def _find_desktop_exe_path() -> Path | None:
        candidates = [
            Path(r"C:\Antigravity projects\mh-computer-assistant\dist\MH-Assistant.exe"),
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "MH-Assistant" / "MH-Assistant.exe",
        ]
        if getattr(sys, "frozen", False):
            candidates.append(Path(sys.executable))
        existing = [p for p in candidates if p.exists() and p.is_file()]
        if not existing:
            return None
        return max(existing, key=lambda p: p.stat().st_mtime)

    app.state.find_apk_path = _find_apk_path
    app.state.find_desktop_exe_path = _find_desktop_exe_path

    @app.get("/api/desktop-version")
    async def desktop_version() -> dict[str, object]:
        from .config import APP_VERSION

        exe = _find_desktop_exe_path()
        return {
            "version": APP_VERSION,
            "available": exe is not None,
            "size_bytes": exe.stat().st_size if exe else 0,
            "exe_path": "/api/desktop-update.exe",
        }

    @app.get("/api/desktop-update.exe")
    async def desktop_update_exe() -> FileResponse:
        exe = _find_desktop_exe_path()
        if exe is None:
            raise HTTPException(status_code=404, detail="Desktop EXE update file not found on host.")
        return FileResponse(
            path=str(exe),
            media_type="application/octet-stream",
            filename="MH-Assistant.exe",
        )

    @app.get("/", response_class=HTMLResponse)
    @app.get("/web", response_class=HTMLResponse)
    async def web_console() -> HTMLResponse:
        return HTMLResponse(WEB_CONSOLE_HTML)

    from .hybrid_engine import build_default_hybrid_engine
    from .memory_engine import get_memory_engine
    from .multi_agent import MainAgentCoordinator, SubtaskSpec
    from .task_lifecycle import CorrectionEngine, StructuredTaskResult, ViewActionHandler

    memory_engine = get_memory_engine()
    hybrid_engine = build_default_hybrid_engine(service.router, service.audit, memory_engine=memory_engine)
    correction_engine = CorrectionEngine(service.router, memory_engine=memory_engine)
    main_coordinator = MainAgentCoordinator(
        hybrid_engine.local_engine,
        task_manager=hybrid_engine.task_manager,
        memory_engine=memory_engine,
    )
    app.state.memory_engine = memory_engine
    app.state.hybrid_engine = hybrid_engine
    app.state.correction_engine = correction_engine
    app.state.main_coordinator = main_coordinator
    from .agentic_controller import CentralAgenticController
    agentic_controller = CentralAgenticController(
        coordinator=main_coordinator,
        hybrid_engine=hybrid_engine,
    )
    app.state.agentic_controller = agentic_controller

    def _build_artifact_from_ctx(ctx: Any) -> StructuredTaskResult:
        files_created: list[str] = []
        apps_opened: list[str] = []
        output_locations: list[str] = []
        for res in ctx.completed_steps.values():
            data = res.data or {}
            for k in ("path", "destination", "zip_path"):
                if data.get(k):
                    files_created.append(str(data[k]))
            if data.get("folder"):
                output_locations.append(str(data["folder"]))
            if res.action == "launch_app" and data.get("app"):
                apps_opened.append(str(data["app"]))
        art = StructuredTaskResult(
            task_id=ctx.task_id,
            command=ctx.command,
            status="verified" if ctx.state.value == "completed" else ctx.state.value,
            summary=ctx.plan.spoken_reply if ctx.plan else (ctx.error or ctx.state.value),
            planned_steps=[s.action for s in (ctx.plan.steps if ctx.plan else [])],
            completed_steps=list(ctx.completed_steps.keys()),
            files_created=files_created,
            apps_opened=apps_opened,
            output_locations=output_locations,
            verification_results={"verified": ctx.state.value == "completed"},
        )
        correction_engine.register_task(art)
        return art

    @app.post("/api/hybrid/execute")
    async def hybrid_execute(
        body: dict[str, Any],
        x_device_id: str | None = Header(default=None),
        x_device_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        if not verify_or_enroll(x_device_id or "", x_device_token or ""):
            raise HTTPException(status_code=401, detail="Unauthorized device credentials.")
        command = str(body.get("command") or "").strip()
        lang = str(body.get("language_mode") or "Auto")
        ctx = await hybrid_engine.submit_and_run(command, language_mode=lang, context_data=body)
        artifact = _build_artifact_from_ctx(ctx)
        return {
            "task": ctx.to_dict(),
            "result_artifact": artifact.to_dict(),
            "usage": hybrid_engine.usage.snapshot(),
        }

    @app.post("/api/agent/objective")
    async def agent_objective(
        body: dict[str, Any],
        x_device_id: str | None = Header(default=None),
        x_device_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        if not verify_or_enroll(x_device_id or "", x_device_token or ""):
            raise HTTPException(status_code=401, detail="Unauthorized device credentials.")
        goal = str(body.get("goal") or "").strip()
        raw_subs = body.get("subtasks")
        subtasks = (
            [SubtaskSpec(**s) for s in raw_subs]
            if isinstance(raw_subs, list)
            else None
        )
        deliv = await main_coordinator.execute_objective(goal, context=body, subtasks=subtasks)
        files_created = [
            str(h.data["path"])
            for h in deliv.handoffs
            if isinstance(h.data, dict) and h.data.get("path")
        ]
        art = StructuredTaskResult(
            task_id=deliv.task_id,
            command=goal,
            status="verified" if deliv.verified else deliv.status,
            summary=deliv.summary,
            completed_steps=[h.subtask_id for h in deliv.handoffs if h.status == "completed"],
            files_created=files_created,
            verification_results={"verified": deliv.verified, "specialists_used": deliv.specialists_used},
        )
        correction_engine.register_task(art)
        events = hybrid_engine.task_manager.list_events(task_id=deliv.task_id, limit=50)
        return {
            "deliverable": {
                "task_id": deliv.task_id,
                "status": deliv.status,
                "summary": deliv.summary,
                "specialists_used": deliv.specialists_used,
                "verified": deliv.verified,
                "tokens_used": deliv.tokens_used,
                "clarification_question": deliv.clarification_question,
            },
            "result_artifact": art.to_dict(),
            "events": events,
        }

    @app.post("/api/task/view")
    async def task_view_action(
        body: dict[str, Any],
        x_device_id: str | None = Header(default=None),
        x_device_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        if not verify_or_enroll(x_device_id or "", x_device_token or ""):
            raise HTTPException(status_code=401, detail="Unauthorized device credentials.")
        action_type = str(body.get("action_type") or "view_file")
        target = str(body.get("target") or "").strip()
        dry_run = bool(body.get("dry_run", False))
        try:
            return ViewActionHandler.execute_view(action_type, target, service.router, dry_run=dry_run)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/task/correct")
    async def task_correct_action(
        body: dict[str, Any],
        x_device_id: str | None = Header(default=None),
        x_device_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        if not verify_or_enroll(x_device_id or "", x_device_token or ""):
            raise HTTPException(status_code=401, detail="Unauthorized device credentials.")
        tid = str(body.get("task_id") or "").strip()
        req_text = str(body.get("correction_request") or "").strip()
        if not tid or not req_text:
            raise HTTPException(status_code=400, detail="task_id and correction_request are required.")
        try:
            updated = correction_engine.apply_correction(
                tid,
                correction_request=req_text,
                new_name=str(body.get("new_name") or ""),
                new_content=str(body.get("new_content") or ""),
                heading_bold=bool(body.get("heading_bold", True)),
            )
            return {"result_artifact": updated.to_dict()}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/hybrid/status/{task_id}")
    async def hybrid_status(
        task_id: str,
        x_device_id: str | None = Header(default=None),
        x_device_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        if not verify_or_enroll(x_device_id or "", x_device_token or ""):
            raise HTTPException(status_code=401, detail="Unauthorized device credentials.")
        ctx = hybrid_engine.contexts.get(task_id)
        if ctx is None:
            raise HTTPException(status_code=404, detail="Hybrid task not found.")
        return ctx.to_dict()

    @app.post("/api/hybrid/cancel/{task_id}")
    async def hybrid_cancel(
        task_id: str,
        x_device_id: str | None = Header(default=None),
        x_device_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        if not verify_or_enroll(x_device_id or "", x_device_token or ""):
            raise HTTPException(status_code=401, detail="Unauthorized device credentials.")
        ok = hybrid_engine.cancel(task_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Hybrid task not found.")
        return {"cancelled": True, "task_id": task_id}

    @app.post("/api/hybrid/resume/{task_id}")
    async def hybrid_resume(
        task_id: str,
        x_device_id: str | None = Header(default=None),
        x_device_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        if not verify_or_enroll(x_device_id or "", x_device_token or ""):
            raise HTTPException(status_code=401, detail="Unauthorized device credentials.")
        if task_id not in hybrid_engine.contexts:
            raise HTTPException(status_code=404, detail="Hybrid task not found.")
        ctx = await hybrid_engine.resume(task_id)
        return {"task": ctx.to_dict(), "usage": hybrid_engine.usage.snapshot()}

    @app.get("/api/hybrid/usage")
    async def hybrid_usage(
        x_device_id: str | None = Header(default=None),
        x_device_token: str | None = Header(default=None),
    ) -> dict[str, int]:
        if not verify_or_enroll(x_device_id or "", x_device_token or ""):
            raise HTTPException(status_code=401, detail="Unauthorized device credentials.")
        return hybrid_engine.usage.snapshot()

    @app.post("/api/voice/command")
    async def voice_command_http(
        payload: dict[str, Any],
        x_device_id: str | None = Header(default=None),
        x_device_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        if not verify_or_enroll(x_device_id or "", x_device_token or ""):
            raise HTTPException(status_code=401, detail="Unauthorized device credentials.")
        transcript = str(payload.get("transcript") or "").strip()
        if not transcript:
            raise HTTPException(status_code=400, detail="Missing transcript.")
        req_id = str(payload.get("request_id") or f"voice-{int(time.time() * 1000)}")
        res = await agentic_controller.handle_objective(
            transcript,
            task_id=req_id,
            source="voice_http",
            allow_web_research=bool(payload.get("allow_web_research", True)),
            preferred_provider=payload.get("preferred_provider"),
        )
        return {
            "task_id": res.task_id,
            "status": res.status,
            "verified": res.verified,
            "spoken_response": res.human_reply,
            "reply_lang": "hi-IN" if res.style == "hindi" else "en-IN",
            "style": res.style,
            "normalized_english": res.normalized_english,
            "files_created": res.files_created,
            "intent_type": res.intent_type,
            "model_provider": res.model_provider,
            "model_id": res.model_id,
            "research_used": res.research_used,
        }

    @app.get("/api/agentic/decisions")
    async def list_agentic_decisions(
        limit: int = 50,
        x_device_id: str | None = Header(default=None),
        x_device_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        if not verify_or_enroll(x_device_id or "", x_device_token or ""):
            raise HTTPException(status_code=401, detail="Unauthorized device credentials.")
        from .persistence import get_operator_db
        return {
            "decisions": get_operator_db().list_agentic_decisions(limit=limit),
            "provider_health": agentic_controller.model_router.provider_health(),
        }

    @app.get("/api/remote/audit")
    async def remote_audit_log(
        x_device_id: str | None = Header(default=None),
        x_device_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        if not verify_or_enroll(x_device_id or "", x_device_token or ""):
            raise HTTPException(status_code=401, detail="Unauthorized device credentials.")
        rmgr = app.state.remote_manager
        return {
            "owner_device_id": rmgr.owner_device_id,
            "peers": {
                k: {"device_name": p.device_name, "permission": p.permission.value, "revoked": p.revoked}
                for k, p in rmgr.peers.items()
            },
            "audit_trail": list(rmgr.audit_trail[-100:]),
            "stream_config": {
                "fps": rmgr.stream_config.fps,
                "jpeg_quality": rmgr.stream_config.jpeg_quality,
                "max_width": rmgr.stream_config.max_width,
                "low_bandwidth_mode": rmgr.stream_config.low_bandwidth_mode,
            },
        }

    @app.post("/api/remote/permission")
    async def remote_permission_update(
        payload: dict[str, Any],
        x_device_id: str | None = Header(default=None),
        x_device_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        if not verify_or_enroll(x_device_id or "", x_device_token or ""):
            raise HTTPException(status_code=401, detail="Unauthorized device credentials.")
        from .remote_control_v2 import RemotePermissionLevel
        target_id = str(payload.get("device_id") or "").strip()
        action_kind = str(payload.get("action") or "grant").strip().lower()
        if not target_id:
            raise HTTPException(status_code=400, detail="Missing device_id.")
        rmgr = app.state.remote_manager
        if action_kind == "revoke":
            ok = rmgr.revoke_access(target_id)
            return {"ok": ok, "device_id": target_id, "revoked": ok}
        perm_str = str(payload.get("permission") or "view").strip().lower()
        perm = RemotePermissionLevel(perm_str)
        peer = rmgr.grant_access(target_id, str(payload.get("device_name") or target_id), perm)
        return {"ok": True, "device_id": peer.device_id, "permission": peer.permission.value}

    @app.get("/api/capabilities")
    async def list_capabilities(
        x_device_id: str | None = Header(default=None),
        x_device_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        if not verify_or_enroll(x_device_id or "", x_device_token or ""):
            raise HTTPException(status_code=401, detail="Unauthorized device credentials.")
        return main_coordinator.capability_registry.discover()

    @app.get("/api/agents")
    async def list_agents(
        x_device_id: str | None = Header(default=None),
        x_device_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        if not verify_or_enroll(x_device_id or "", x_device_token or ""):
            raise HTTPException(status_code=401, detail="Unauthorized device credentials.")
        return {
            "agents": main_coordinator.agent_registry.list_agents(),
            "performance": memory_engine_perf_list(main_coordinator),
        }

    def memory_engine_perf_list(coord: Any) -> list[dict[str, Any]]:
        db_ref = getattr(coord.message_bus, "db", None)
        if db_ref is not None and hasattr(db_ref, "list_agent_performance"):
            try:
                return db_ref.list_agent_performance()
            except Exception:
                return []
        return []

    @app.get("/api/agents/{agent_id}/status")
    async def get_agent_status(
        agent_id: str,
        x_device_id: str | None = Header(default=None),
        x_device_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        if not verify_or_enroll(x_device_id or "", x_device_token or ""):
            raise HTTPException(status_code=401, detail="Unauthorized device credentials.")
        ag = main_coordinator.agent_registry.get(agent_id)
        if ag is None:
            raise HTTPException(status_code=404, detail=f"Agent '{agent_id}' not found.")
        return ag.get_status()

    @app.get("/api/skills")
    async def list_modular_skills(
        agent_id: str | None = None,
        x_device_id: str | None = Header(default=None),
        x_device_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        if not verify_or_enroll(x_device_id or "", x_device_token or ""):
            raise HTTPException(status_code=401, detail="Unauthorized device credentials.")
        return {"skills": main_coordinator.skill_registry.list_skills(agent_id=agent_id)}

    @app.get("/api/tasks/{task_id}/messages")
    async def list_task_agent_messages(
        task_id: str,
        x_device_id: str | None = Header(default=None),
        x_device_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        if not verify_or_enroll(x_device_id or "", x_device_token or ""):
            raise HTTPException(status_code=401, detail="Unauthorized device credentials.")
        return {"task_id": task_id, "messages": main_coordinator.message_bus.list_for_task(task_id)}

    @app.get("/api/tasks/{task_id}/verification")
    async def get_task_verification(
        task_id: str,
        x_device_id: str | None = Header(default=None),
        x_device_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        if not verify_or_enroll(x_device_id or "", x_device_token or ""):
            raise HTTPException(status_code=401, detail="Unauthorized device credentials.")
        from .persistence import get_operator_db

        match = get_operator_db().get_chat_task_detail(task_id)
        return {"task_id": task_id, "found": match is not None, "detail": match or {}}

    @app.get("/api/models/usage")
    async def list_model_usage(
        limit: int = 50,
        x_device_id: str | None = Header(default=None),
        x_device_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        if not verify_or_enroll(x_device_id or "", x_device_token or ""):
            raise HTTPException(status_code=401, detail="Unauthorized device credentials.")
        from .persistence import get_operator_db
        return {"usage": get_operator_db().list_model_usage(limit=limit)}

    @app.get("/api/kb/list")
    async def kb_list(
        x_device_id: str | None = Header(default=None),
        x_device_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        if not verify_or_enroll(x_device_id or "", x_device_token or ""):
            raise HTTPException(status_code=401, detail="Unauthorized device credentials.")
        return {"knowledge_bases": main_coordinator.knowledge_base.list_kbs()}

    @app.post("/api/kb/create")
    async def kb_create(
        payload: dict[str, Any],
        x_device_id: str | None = Header(default=None),
        x_device_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        if not verify_or_enroll(x_device_id or "", x_device_token or ""):
            raise HTTPException(status_code=401, detail="Unauthorized device credentials.")
        name = str(payload.get("name") or "").strip()
        if not name:
            raise HTTPException(status_code=400, detail="Missing KB name.")
        return main_coordinator.knowledge_base.create_kb(
            name=name,
            category=str(payload.get("category") or "custom"),
            description=str(payload.get("description") or ""),
        )

    @app.post("/api/kb/toggle")
    async def kb_toggle(
        payload: dict[str, Any],
        x_device_id: str | None = Header(default=None),
        x_device_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        if not verify_or_enroll(x_device_id or "", x_device_token or ""):
            raise HTTPException(status_code=401, detail="Unauthorized device credentials.")
        kb_id = str(payload.get("kb_id") or "").strip()
        enabled = bool(payload.get("enabled", True))
        main_coordinator.knowledge_base.set_kb_enabled(kb_id, enabled)
        return {"ok": True, "kb_id": kb_id, "enabled": enabled}

    @app.get("/api/kb/documents")
    async def kb_documents(
        kb_id: str | None = None,
        x_device_id: str | None = Header(default=None),
        x_device_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        if not verify_or_enroll(x_device_id or "", x_device_token or ""):
            raise HTTPException(status_code=401, detail="Unauthorized device credentials.")
        return {"documents": main_coordinator.knowledge_base.list_documents(kb_id=kb_id)}

    @app.post("/api/kb/ingest-file")
    async def kb_ingest_file(
        payload: dict[str, Any],
        x_device_id: str | None = Header(default=None),
        x_device_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        if not verify_or_enroll(x_device_id or "", x_device_token or ""):
            raise HTTPException(status_code=401, detail="Unauthorized device credentials.")
        kb_id = str(payload.get("kb_id") or "kb-personal")
        fpath = str(payload.get("path") or "").strip()
        if not fpath:
            raise HTTPException(status_code=400, detail="Missing path.")
        try:
            return main_coordinator.knowledge_base.ingest_file(
                kb_id,
                fpath,
                tags=list(payload.get("tags") or []),
                title=payload.get("title"),
            )
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/kb/ingest-url")
    async def kb_ingest_url(
        payload: dict[str, Any],
        x_device_id: str | None = Header(default=None),
        x_device_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        if not verify_or_enroll(x_device_id or "", x_device_token or ""):
            raise HTTPException(status_code=401, detail="Unauthorized device credentials.")
        kb_id = str(payload.get("kb_id") or "kb-personal")
        url = str(payload.get("url") or "").strip()
        if not url:
            raise HTTPException(status_code=400, detail="Missing url.")
        try:
            return main_coordinator.knowledge_base.ingest_url(kb_id, url, title=payload.get("title"))
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/kb/search")
    async def kb_search(
        q: str,
        kb_id: str | None = None,
        top_k: int = 5,
        x_device_id: str | None = Header(default=None),
        x_device_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        if not verify_or_enroll(x_device_id or "", x_device_token or ""):
            raise HTTPException(status_code=401, detail="Unauthorized device credentials.")
        hits = main_coordinator.knowledge_base.search(q, kb_ids=[kb_id] if kb_id else None, top_k=top_k)
        return {"query": q, "hits": hits}

    @app.delete("/api/kb/document/{doc_id}")
    async def kb_delete_doc(
        doc_id: str,
        x_device_id: str | None = Header(default=None),
        x_device_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        if not verify_or_enroll(x_device_id or "", x_device_token or ""):
            raise HTTPException(status_code=401, detail="Unauthorized device credentials.")
        main_coordinator.knowledge_base.delete_document(doc_id)
        return {"ok": True, "deleted": doc_id}

    @app.get("/api/memory/inspect")
    async def memory_inspect(
        category: str | None = None,
        x_device_id: str | None = Header(default=None),
        x_device_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        if not verify_or_enroll(x_device_id or "", x_device_token or ""):
            raise HTTPException(status_code=401, detail="Unauthorized device credentials.")
        return memory_engine.inspect_memory(category=category)

    @app.post("/api/memory/entry")
    async def memory_upsert_entry(
        body: dict[str, Any],
        x_device_id: str | None = Header(default=None),
        x_device_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        if not verify_or_enroll(x_device_id or "", x_device_token or ""):
            raise HTTPException(status_code=401, detail="Unauthorized device credentials.")
        cat = str(body.get("category") or "user_preferences").strip()
        key = str(body.get("key") or "").strip()
        if not key:
            raise HTTPException(status_code=400, detail="key is required.")
        try:
            ok = memory_engine.set_preference(key, body.get("value"), category=cat, source="user_edit")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not ok:
            raise HTTPException(status_code=400, detail="Invalid category or learning disabled.")
        return {"ok": True, "category": cat, "key": key}

    @app.delete("/api/memory/entry")
    async def memory_delete_entry(
        body: dict[str, Any],
        x_device_id: str | None = Header(default=None),
        x_device_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        if not verify_or_enroll(x_device_id or "", x_device_token or ""):
            raise HTTPException(status_code=401, detail="Unauthorized device credentials.")
        cat = str(body.get("category") or "user_preferences").strip()
        key = str(body.get("key") or "").strip()
        return {"deleted": memory_engine.delete_entry(cat, key)}

    @app.post("/api/memory/clear")
    async def memory_clear_all(
        x_device_id: str | None = Header(default=None),
        x_device_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        if not verify_or_enroll(x_device_id or "", x_device_token or ""):
            raise HTTPException(status_code=401, detail="Unauthorized device credentials.")
        memory_engine.clear_all()
        return {"cleared": True}

    @app.post("/api/memory/learning")
    async def memory_toggle_learning(
        body: dict[str, Any],
        x_device_id: str | None = Header(default=None),
        x_device_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        if not verify_or_enroll(x_device_id or "", x_device_token or ""):
            raise HTTPException(status_code=401, detail="Unauthorized device credentials.")
        enabled = bool(body.get("enabled", True))
        memory_engine.set_enabled(enabled)
        return {"learning_enabled": memory_engine.enabled}

    @app.get("/api/memory/export")
    async def memory_export(
        x_device_id: str | None = Header(default=None),
        x_device_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        if not verify_or_enroll(x_device_id or "", x_device_token or ""):
            raise HTTPException(status_code=401, detail="Unauthorized device credentials.")
        return {"export_json": memory_engine.export_memory()}

    @app.post("/api/memory/import")
    async def memory_import(
        body: dict[str, Any],
        x_device_id: str | None = Header(default=None),
        x_device_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        if not verify_or_enroll(x_device_id or "", x_device_token or ""):
            raise HTTPException(status_code=401, detail="Unauthorized device credentials.")
        raw_json = str(body.get("raw_json") or "")
        try:
            return memory_engine.import_memory(raw_json)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    return app, pairing, service, active_payload.model_dump_json()


async def stream_loop(app: FastAPI) -> None:
    """Continuously capture frames and push them to connected authenticated phones."""
    relay = app.state.relay
    session: RemoteSessionManager = app.state.session
    pairing: PairingManager = app.state.pairing
    service: AgentService = app.state.service
    while True:
        t0 = time.perf_counter()
        fps = max(1, session.capture.profile.fps)
        peers = list(relay.connections.keys())
        if peers:
            session.capture.set_backgrounded(False)
            for peer_id in peers:
                try:
                    env = await asyncio.to_thread(session.build_frame_envelope, peer_id)
                    if env is not None:
                        env.sender_id = pairing.host_id
                        await asyncio.wait_for(relay.relay_to(peer_id, env), timeout=2.0)
                except Exception as exc:  # noqa: BLE001
                    service.audit.log("stream_error", error=str(exc))
        elapsed = time.perf_counter() - t0
        await asyncio.sleep(max(0.005, (1.0 / fps) - elapsed))


async def _code_lookup_loop(
    relay_url: str,
    pairing: PairingManager,
    service: AgentService,
) -> None:
    """Listen on /ws/code-<code> so any PC or Mobile can pair using only the 6-digit code."""
    while True:
        active = pairing._active_code
        if not active or not active.pairing_code:
            await asyncio.sleep(2.0)
            continue
        code = active.pairing_code.strip().lower()
        code_peer_id = f"code-{code}"
        ws_uri = f"{relay_url.rstrip('/')}/ws/{code_peer_id}"
        try:
            async with websockets.connect(ws_uri, ping_interval=20, ping_timeout=20) as ws:
                await ws.send(
                    json.dumps(
                        {
                            "msg_type": "auth",
                            "sender_id": code_peer_id,
                            "target_id": "relay",
                            "payload": {"token": code_peer_id},
                        }
                    )
                )
                ack = json.loads(await ws.recv())
                if ack.get("msg_type") != "auth_ok":
                    await asyncio.sleep(3.0)
                    continue
                async for raw in ws:
                    try:
                        env = SignalingEnvelope.model_validate_json(raw)
                        if env.msg_type == "pair_lookup":
                            reply = SignalingEnvelope(
                                msg_type="pair_info",
                                sender_id=code_peer_id,
                                target_id=env.sender_id,
                                payload={
                                    "host_id": pairing.host_id,
                                    "host_name": pairing.host_name,
                                    "relay_url": relay_url,
                                    "code": active.pairing_code,
                                    "token": f"paired-{active.pairing_code}",
                                },
                            )
                            await ws.send(reply.model_dump_json())
                    except Exception as exc:  # noqa: BLE001
                        service.audit.log("code_lookup_msg_error", error=str(exc))
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            service.audit.log("code_lookup_reconnect", error=str(exc))
            await asyncio.sleep(1.5)


async def _update_hub_loop(app: FastAPI, relay_url: str) -> None:
    """Serve dynamic APK/EXE update URLs via Cloudflare Relay (/ws/update-hub)."""
    pairing: PairingManager = app.state.pairing
    service: AgentService = app.state.service
    ws_uri = f"{relay_url.rstrip('/')}/ws/update-hub"
    while True:
        apk = app.state.find_apk_path() if hasattr(app.state, "find_apk_path") else None
        exe = app.state.find_desktop_exe_path() if hasattr(app.state, "find_desktop_exe_path") else None
        if apk is None and exe is None:
            await asyncio.sleep(10.0)
            continue
        try:
            async with websockets.connect(ws_uri, ping_interval=20, ping_timeout=20) as ws:
                await ws.send(
                    json.dumps(
                        {
                            "msg_type": "auth",
                            "sender_id": "update-hub",
                            "target_id": "relay",
                            "payload": {"token": "update-hub"},
                        }
                    )
                )
                ack = json.loads(await ws.recv())
                if ack.get("msg_type") != "auth_ok":
                    await asyncio.sleep(5.0)
                    continue
                async for raw in ws:
                    try:
                        env = SignalingEnvelope.model_validate_json(raw)
                        if env.msg_type == "update_lookup":
                            lan_url = f"http://{get_lan_ip()}:{getattr(app.state, 'port', 8765)}"
                            apk_p = app.state.find_apk_path()
                            exe_p = app.state.find_desktop_exe_path()
                            reply = SignalingEnvelope(
                                msg_type="update_info",
                                sender_id="update-hub",
                                target_id=env.sender_id,
                                payload={
                                    "host_id": pairing.host_id,
                                    "host_name": pairing.host_name,
                                    "version": APP_VERSION,
                                    "lan_url": lan_url,
                                    "apk_available": apk_p is not None,
                                    "apk_url": f"{lan_url}/api/app-update.apk" if apk_p else "",
                                    "apk_size": apk_p.stat().st_size if apk_p else 0,
                                    "exe_available": exe_p is not None,
                                    "exe_url": f"{lan_url}/api/desktop-update.exe" if exe_p else "",
                                    "exe_size": exe_p.stat().st_size if exe_p else 0,
                                },
                            )
                            await ws.send(reply.model_dump_json())
                    except Exception as exc:  # noqa: BLE001
                        service.audit.log("update_hub_msg_error", error=str(exc))
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            service.audit.log("update_hub_reconnect", error=str(exc))
            await asyncio.sleep(5.0)


async def _perform_self_update(exe_url: str, service: AgentService) -> None:
    """Download latest MH-Assistant.exe and schedule an in-place service/app restart."""
    import subprocess
    import tempfile
    import urllib.request

    try:
        service.audit.log("remote_update_start", url=exe_url)
        tmp_exe = Path(tempfile.gettempdir()) / "MH-Assistant-remote-update.exe"
        await asyncio.to_thread(urllib.request.urlretrieve, exe_url, str(tmp_exe))
        data = tmp_exe.read_bytes()
        if len(data) < 10_000_000 or data[:2] != b"MZ":
            service.audit.log("remote_update_invalid", size=len(data))
            return
        target_exe = (
            Path(sys.executable)
            if getattr(sys, "frozen", False)
            else Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "MH-Assistant" / "MH-Assistant.exe"
        )
        ps_cmd = (
            "Start-Sleep -Seconds 2; "
            "sc.exe stop MHAssistantPreLogin | Out-Null; "
            "taskkill /F /IM MH-Assistant.exe | Out-Null; "
            "Start-Sleep -Seconds 1; "
            f"Copy-Item -Path '{tmp_exe}' -Destination '{target_exe}' -Force; "
            "sc.exe start MHAssistantPreLogin | Out-Null; "
            f"Start-Process -FilePath '{target_exe}'"
        )
        subprocess.Popen(
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_cmd],
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            close_fds=True,
        )
        service.audit.log("remote_update_scheduled", target=str(target_exe))
    except Exception as exc:  # noqa: BLE001
        service.audit.log("remote_update_error", error=str(exc))


async def cloudflare_outbound_loop(app: FastAPI, relay_url: str) -> None:
    """Maintain an outbound WebSocket to Cloudflare relay for internet/mobile-data control."""
    pairing: PairingManager = app.state.pairing
    session: RemoteSessionManager = app.state.session
    handle_host_message = app.state.handle_host_message
    remote_peers: set[str] = app.state.remote_peers
    ws_uri = f"{relay_url.rstrip('/')}/ws/{pairing.host_id}"

    service = app.state.service
    lookup_task = asyncio.create_task(_code_lookup_loop(relay_url, pairing, service))
    has_apk = hasattr(app.state, "find_apk_path") and app.state.find_apk_path() is not None
    update_task = asyncio.create_task(_update_hub_loop(app, relay_url)) if has_apk else None
    try:
        while True:
            try:
                async with websockets.connect(ws_uri, ping_interval=20, ping_timeout=20) as ws:
                    await ws.send(
                        json.dumps(
                            {
                                "msg_type": "auth",
                                "sender_id": pairing.host_id,
                                "target_id": "relay",
                                "payload": {"token": f"host-{pairing.host_id}"},
                            }
                        )
                    )
                    auth_ack = json.loads(await ws.recv())
                    if auth_ack.get("msg_type") != "auth_ok":
                        service.audit.log("cf_auth_failed", ack=auth_ack)
                        await asyncio.sleep(3)
                        continue
                    app.state.cf_ws = ws
                    service.audit.log("cf_relay_connected", host_id=pairing.host_id)

                    async def _recv_loop() -> None:
                        try:
                            async for raw in ws:
                                env = SignalingEnvelope.model_validate_json(raw)
                                if env.msg_type in {
                                    "input",
                                    "stream_control",
                                    "stream_quality",
                                    "voice_command",
                                    "cancel_task",
                                    "heartbeat",
                                    "list_apps",
                                    "launch_app",
                                    "remote_update",
                                }:
                                    remote_peers.add(env.sender_id)
                                    if env.msg_type == "stream_control":
                                        lan_env = SignalingEnvelope(
                                            msg_type="task_update",
                                            sender_id=pairing.host_id,
                                            target_id=env.sender_id,
                                            payload={
                                                "task_id": "host-lan-url",
                                                "lan_url": f"http://{get_lan_ip()}:{getattr(app.state, 'port', 8765)}",
                                                "mac_address": app.state.power_profile.mac_address,
                                                "wol_capability": app.state.power_profile.wol_capability,
                                            },
                                        )
                                        await ws.send(lan_env.model_dump_json())
                                    if env.msg_type == "remote_update":
                                        exe_url = str(env.payload.get("exe_url") or "").strip()
                                        if exe_url:
                                            asyncio.create_task(_perform_self_update(exe_url, service))
                                    elif env.msg_type != "heartbeat":
                                        try:
                                            await handle_host_message(env)
                                        except Exception as exc:  # noqa: BLE001
                                            service.audit.log("cf_msg_error", msg_type=env.msg_type, error=str(exc))
                                elif env.msg_type == "disconnect":
                                    remote_peers.discard(env.sender_id)
                                    session.end_session()
                        except asyncio.CancelledError:
                            raise
                        except Exception as exc:  # noqa: BLE001
                            service.audit.log("cf_recv_closed", error=str(exc))

                    async def _send_frames_loop() -> None:
                        while True:
                            t0 = time.perf_counter()
                            fps = max(1, min(18, session.capture.profile.fps))
                            if remote_peers:
                                for peer_id in list(remote_peers):
                                    try:
                                        env = await asyncio.to_thread(session.build_frame_envelope, peer_id)
                                        if env is not None:
                                            env.sender_id = pairing.host_id
                                            await asyncio.wait_for(ws.send(env.model_dump_json()), timeout=1.0)
                                    except Exception as exc:  # noqa: BLE001
                                        service.audit.log("cf_frame_error", error=str(exc))
                            elapsed = time.perf_counter() - t0
                            await asyncio.sleep(max(0.005, (1.0 / fps) - elapsed))

                    recv_task = asyncio.create_task(_recv_loop())
                    send_task = asyncio.create_task(_send_frames_loop())
                    done, pending = await asyncio.wait(
                        {recv_task, send_task}, return_when=asyncio.FIRST_COMPLETED
                    )
                    for t in pending:
                        t.cancel()
                        with contextlib.suppress(asyncio.CancelledError):
                            await t
                    for t in done:
                        with contextlib.suppress(Exception):
                            t.result()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                service.audit.log("cf_reconnect", error=str(exc))
                await asyncio.sleep(1.5)
    finally:
        lookup_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await lookup_task
        if update_task is not None:
            update_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await update_task


async def run_server(host: str, port: int, host_id: str | None) -> None:
    app, pairing, service, qr_json = build_live_host_app(host_id=host_id, port=port)
    print("\n" + "=" * 60)
    print("MH COMPUTER ASSISTANT — LIVE HOST BRIDGE RUNNING")
    print(f"Host ID      : {pairing.host_id}")
    print(f"Relay URL    : {pairing.relay_url}")
    print(f"Pairing Code : {pairing._active_code.pairing_code if pairing._active_code else 'N/A'}")
    print(f"QR JSON      : {qr_json}")
    print("=" * 60 + "\n")

    streamer = asyncio.create_task(stream_loop(app))
    cf_task = asyncio.create_task(cloudflare_outbound_loop(app, pairing.relay_url))
    config = uvicorn.Config(app, host=host, port=port, log_level="warning")
    server = uvicorn.Server(config)
    try:
        await server.serve()
    finally:
        for task in (streamer, cf_task):
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        service.stop()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run MH Live Host Bridge")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--host-id", default=None)
    args = parser.parse_args()
    asyncio.run(run_server(args.host, args.port, args.host_id))


if __name__ == "__main__":
    main()
