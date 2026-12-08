"""Live Windows host bridge combining mh_relay, screen streaming, input, and voice."""

import argparse
import asyncio
import contextlib
import json
import os
import socket
import sys
from pathlib import Path
import uvicorn
import websockets
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

from mh_protocol import (
    AccessMode,
    ActionRequest,
    InputEvent,
    IntentRouteType,
    PairingRequest,
    SignalingEnvelope,
    VoiceCommandRequest,
    WakeCapability,
    WakeStatus,
)
from mh_relay.server import create_relay_app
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
    voice_router = VoiceIntentRouter()

    lan_ip = get_lan_ip()
    relay_url = public_relay_url or f"ws://{lan_ip}:{port}"
    pairing = PairingManager(
        host_id=resolved_host_id,
        host_name=cfg.host_name,
        relay_url=relay_url,
        secret_backend=secret_backend,
    )
    active_payload = pairing.create_pairing_code(ttl_seconds=365 * 24 * 3600)
    if fixed_code:
        active_payload.pairing_code = fixed_code
        pairing._active_code = active_payload

    def verify_or_enroll(peer_id: str, token: str) -> bool:
        if pairing.verify_token(peer_id, token):
            return True
        # Support first-time enrollment from Android PairingScreen ('paired-<CODE>')
        expected_one_time = f"paired-{active_payload.pairing_code}"
        if token == expected_one_time:
            submitted = pairing.submit_pairing_request(
                PairingRequest(
                    device_id=peer_id,
                    device_name=peer_id,
                    pairing_code=active_payload.pairing_code,
                )
            )
            if not submitted:
                return False
            # Store the exact token the phone holds so future reconnects succeed
            from datetime import datetime, timedelta, timezone
            from mh_protocol import DeviceCredential

            pairing._devices[peer_id] = DeviceCredential(
                device_id=peer_id,
                device_name=peer_id,
                token_hash=hash_token(token),
                expires_at=datetime.now(timezone.utc) + timedelta(days=30),
                revoked=False,
            )
            pairing._save_devices()
            return True
        return False

    async def handle_host_message(env: SignalingEnvelope) -> None:
        session.start_session(env.sender_id)
        policy = getattr(app.state, "policy", {})
        if env.msg_type == "input":
            if not policy.get("allow_remote_input", True):
                service.audit.log("input_blocked_by_admin", by=env.sender_id)
                return
            event = InputEvent.model_validate(env.payload)
            await asyncio.to_thread(session.process_control_event, event)
        elif env.msg_type == "stream_control":
            session.capture.set_backgrounded(bool(env.payload.get("paused", False)))
        elif env.msg_type == "stream_quality":
            p = session.capture.profile
            p.width = int(env.payload.get("width", p.width))
            p.height = int(env.payload.get("height", p.height))
            p.fps = max(1, min(30, int(env.payload.get("fps", p.fps))))
        elif env.msg_type in {"cancel_task", "voice_interrupt"}:
            service.audit.log("voice_interrupted", by=env.sender_id)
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

            record_operator_event(
                source="mobile",
                kind="user_msg",
                text=vreq.transcript,
                stage="Command received → Understanding",
                request_id=vreq.request_id,
            )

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
                        payload={"spoken_response": spoken_msg, "reply_lang": vintent.reply_lang},
                    )
                    await app.state.relay.relay_to(env.sender_id, v_env)
                    if app.state.cf_ws is not None:
                        await app.state.cf_ws.send(v_env.model_dump_json())

            vintent = voice_router.parse(vreq)
            await _push_stage("understanding", "Command received → Understanding")
            if vintent.route == IntentRouteType.LOCAL_ACTION and vintent.action:
                await _push_stage("executing", f"Working on PC ({vintent.action})...")
                record_operator_event(
                    source="pc",
                    kind="progress",
                    text=f"Executing {vintent.action}...",
                    stage="Working on PC → Verifying",
                    active_app=str(vintent.params.get("app") or vintent.action),
                    request_id=vreq.request_id,
                )
                res = await service.execute_action(
                    ActionRequest(
                        request_id=vreq.request_id,
                        action=vintent.action,
                        params=vintent.params,
                        approved=True,
                    )
                )
                spoken = res.error or vintent.spoken_response
                if res.status.value == "completed" and res.data:
                    out = res.data
                    if vintent.action == "system_status":
                        spoken = (
                            f"PC CPU {out.get('cpu_percent', '?')}%, "
                            f"RAM {out.get('memory_percent', '?')}% use ho raha hai."
                        )
                    elif vintent.action == "search_files":
                        matches = out.get("matches") or []
                        spoken = (
                            f"Mujhe {len(matches)} matching files mili hain: "
                            + ", ".join(str(m).split("\\")[-1] for m in matches[:3])
                            if matches
                            else "Is naam ki koi file nahi mili."
                        )
                    elif vintent.action == "list_windows":
                        wins = out.get("windows") or []
                        spoken = (
                            f"{len(wins)} windows khuli hain: " + ", ".join(str(w.get("title") if isinstance(w, dict) else w) for w in wins[:4])
                            if wins
                            else "Abhi koi visible window nahi mili."
                        )
                    elif vintent.action == "launch_app":
                        spoken = f"{out.get('app', vintent.params.get('app', 'App'))} open ho gaya hai, remote screen par dekh lo."
                elif res.status.value != "completed":
                    spoken = f"Ek dikkat aa gayi thi: {res.error or res.status.value}"
                record_operator_event(
                    source="pc",
                    kind="ai_reply",
                    text=spoken,
                    stage=f"Completed ({res.status.value})",
                    active_app=str(vintent.params.get("app") or ""),
                    request_id=vreq.request_id,
                )
                await _push_stage(res.status.value, spoken, spoken_msg=spoken)
            elif vintent.route == IntentRouteType.AI_PLANNER:
                provider = CloudLLMPlannerProvider(model=vreq.preferred_model)
                executor = SafePlanExecutor(service.router, service.audit)
                conv_id = vreq.conversation_id or env.sender_id
                reply_lang = "hi-IN" if vreq.preferred_language.strip().lower() == "hindi" else vintent.reply_lang
                try:
                    pc_ctx = (
                        f"Host PC: {pairing.host_name} ({resolved_host_id}), "
                        f"Access Mode: {service.router.access_mode.value}, OS: Windows"
                    )
                    plan = await provider.generate_plan(
                        vreq.transcript,
                        pc_ctx,
                        language_mode=vreq.preferred_language,
                        conversation_id=conv_id,
                    )
                    reply_lang = plan.reply_lang or reply_lang
                    if not plan.steps:
                        last_status = "complete"
                        msg = plan.spoken_reply or vintent.spoken_response
                    else:
                        step_names = ", ".join(s.action for s in plan.steps[:3])
                        await _push_stage("executing", f"Working on PC ({step_names})...")
                        record_operator_event(
                            source="pc",
                            kind="progress",
                            text=f"Running: {step_names}",
                            stage="Working on PC → Verifying",
                            active_app=step_names,
                            request_id=vreq.request_id,
                        )

                        async def _approve_if_safe(step) -> bool:
                            # Allow non-destructive file_write/terminal in Advanced/Full Owner,
                            # but ask explicit approval for file_delete or destructive commands.
                            if step.action == "file_delete":
                                return False
                            if step.action == "run_terminal":
                                cmd_low = str(step.params.get("command") or "").lower()
                                if any(bad in cmd_low for bad in ("remove-item", "del ", "rmdir", "format", "shutdown", "restart-computer")):
                                    return False
                            return service.router.access_mode in {AccessMode.STANDARD, AccessMode.ADVANCED, AccessMode.FULL_OWNER}

                        results = await executor.execute_plan(plan, approval_callback=_approve_if_safe)
                        last_status = results[-1].status.value if results else "complete"
                        fallback_msg = plan.spoken_reply or f"Done, completed {len(results)} step(s)."
                        msg = await provider.summarize_tool_results(
                            vreq.transcript,
                            results,
                            fallback_msg,
                            language_mode=vreq.preferred_language,
                            conversation_id=conv_id,
                        )
                except Exception as exc:  # noqa: BLE001
                    last_status = "failed"
                    msg = f"Ek dikkat aa gayi thi: {exc}"
                record_operator_event(
                    source="pc",
                    kind="ai_reply",
                    text=msg,
                    stage=f"Verified ({last_status})",
                    request_id=vreq.request_id,
                )
                for out_env in (
                    SignalingEnvelope(
                        msg_type="task_update",
                        sender_id=resolved_host_id,
                        target_id=env.sender_id,
                        payload={
                            "task_id": vreq.request_id,
                            "title": vreq.transcript,
                            "state": last_status,
                            "message": msg,
                        },
                    ),
                    SignalingEnvelope(
                        msg_type="voice_response",
                        sender_id=resolved_host_id,
                        target_id=env.sender_id,
                        payload={
                            "spoken_response": msg,
                            "reply_lang": reply_lang,
                        },
                    ),
                ):
                    await app.state.relay.relay_to(env.sender_id, out_env)
                    if app.state.cf_ws is not None:
                        await app.state.cf_ws.send(out_env.model_dump_json())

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
    async def get_power_profile() -> dict[str, object]:
        return app.state.power_profile.model_dump(mode="json")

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
        candidates = [
            Path(r"C:\Antigravity projects\mh-computer-assistant\apps\android\build\app\outputs\flutter-apk\app-release.apk"),
            Path(r"C:\Antigravity projects\mh-computer-assistant\release\MH-Computer-Assistant-v1.0.0\Android\MH-Computer-Assistant-Android.apk"),
            Path(r"C:\Antigravity projects\mh-computer-assistant\apps\android\build\app\outputs\flutter-apk\app-debug.apk"),
        ]
        if getattr(sys, "frozen", False):
            candidates.insert(0, Path(sys.executable).parent / "MH-Computer-Assistant-debug.apk")
        existing = [p for p in candidates if p.exists() and p.is_file()]
        if not existing:
            return None
        return max(existing, key=lambda p: p.stat().st_mtime)

    @app.get("/api/app-version")
    async def app_version() -> dict[str, object]:
        apk = _find_apk_path()
        return {
            "version": "1.0.0+2",
            "available": apk is not None,
            "size_bytes": apk.stat().st_size if apk else 0,
            "apk_path": "/api/app-update.apk",
        }

    @app.get("/api/app-update.apk")
    async def app_update_apk() -> FileResponse:
        apk = _find_apk_path()
        if apk is None:
            raise HTTPException(status_code=404, detail="APK update file not found on host.")
        return FileResponse(
            path=str(apk),
            media_type="application/vnd.android.package-archive",
            filename="MH-Computer-Assistant-Android.apk",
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

    return app, pairing, service, active_payload.model_dump_json()


async def stream_loop(app: FastAPI) -> None:
    """Continuously capture frames and push them to connected authenticated phones."""
    relay = app.state.relay
    session: RemoteSessionManager = app.state.session
    pairing: PairingManager = app.state.pairing
    service: AgentService = app.state.service
    while True:
        fps = max(1, session.capture.profile.fps)
        peers = list(relay.connections.keys())
        if peers:
            for peer_id in peers:
                try:
                    env = await asyncio.to_thread(session.build_frame_envelope, peer_id)
                    if env is not None:
                        env.sender_id = pairing.host_id
                        await relay.relay_to(peer_id, env)
                except Exception as exc:  # noqa: BLE001
                    service.audit.log("stream_error", error=str(exc))
        await asyncio.sleep(1.0 / fps)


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

                    async def _send_frames_loop() -> None:
                        while True:
                            fps = max(1, min(15, session.capture.profile.fps))
                            if remote_peers:
                                for peer_id in list(remote_peers):
                                    try:
                                        env = await asyncio.to_thread(session.build_frame_envelope, peer_id)
                                        if env is not None:
                                            env.sender_id = pairing.host_id
                                            await ws.send(env.model_dump_json())
                                    except Exception as exc:  # noqa: BLE001
                                        service.audit.log("cf_frame_error", error=str(exc))
                            await asyncio.sleep(1.0 / fps)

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
