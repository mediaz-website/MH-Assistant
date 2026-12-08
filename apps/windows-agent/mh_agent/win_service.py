"""Windows Pre-Login Service & Session-0 -> Console/Winlogon Host Launcher.

Allows MH-Assistant to start automatically at PC boot (before Windows login),
connect to the Cloudflare relay with the configured host_id, stream the
Windows Lock/Logon screen, and accept keyboard/mouse input so the user can
unlock/log in remotely after Wake-on-LAN.
"""

from __future__ import annotations

import asyncio
import contextlib
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time
from typing import Any


SERVICE_NAME = "MHAssistantPreLogin"
SERVICE_DISPLAY_NAME = "MH Computer Assistant Pre-Login"
SERVICE_DESCRIPTION = (
    "Starts MH Computer Assistant at Windows boot before login so Wake-on-LAN "
    "sessions can view the lock screen and log in remotely."
)


def program_data_dir() -> Path:
    base = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData"))
    d = base / "MH-Assistant"
    d.mkdir(parents=True, exist_ok=True)
    return d


def prelogin_config_path() -> Path:
    return program_data_dir() / "prelogin_config.json"


def prelogin_status_path() -> Path:
    return program_data_dir() / "prelogin_status.json"


def save_prelogin_config(host_id: str, host_name: str, relay_url: str) -> None:
    """Persist machine-wide host identity so LocalSystem matches the user's paired host_id."""
    data = {
        "host_id": host_id,
        "host_name": host_name,
        "relay_url": relay_url,
    }
    prelogin_config_path().write_text(json.dumps(data, indent=2), encoding="utf-8")


def load_prelogin_config() -> dict[str, str]:
    """Load machine-wide host identity, if configured."""
    p = prelogin_config_path()
    if not p.exists():
        return {}
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return {str(k): str(v) for k, v in raw.items() if v is not None}
    except Exception:
        pass
    return {}


def save_prelogin_status(
    *,
    running: bool,
    host_id: str = "",
    relay_url: str = "",
    pairing_code: str = "",
    qr_json: str = "",
) -> None:
    try:
        prelogin_status_path().write_text(
            json.dumps(
                {
                    "running": running,
                    "host_id": host_id,
                    "relay_url": relay_url,
                    "pairing_code": pairing_code,
                    "qr_json": qr_json,
                    "updated_at": time.time(),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
    except Exception:
        pass


def load_prelogin_status() -> dict[str, Any]:
    p = prelogin_status_path()
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _hidden_run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    startupinfo = subprocess.STARTUPINFO()
    startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        startupinfo=startupinfo,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        check=False,
    )


def is_prelogin_service_installed() -> bool:
    if os.name != "nt":
        return False
    res = _hidden_run(["sc", "query", SERVICE_NAME])
    return res.returncode == 0


def is_prelogin_service_running() -> bool:
    if os.name != "nt":
        return False
    res = _hidden_run(["sc", "query", SERVICE_NAME])
    return res.returncode == 0 and "RUNNING" in (res.stdout or "")


def _service_bin_path(exe_path: Path | None = None) -> str:
    if exe_path is not None:
        return f'"{exe_path}" --service'
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --service'
    launcher = Path(__file__).resolve().parents[1] / "launch_desktop.py"
    return f'"{sys.executable}" "{launcher}" --service'


def install_prelogin_service(
    exe_path: Path | None = None,
    *,
    start_now: bool = True,
) -> tuple[bool, str]:
    """Install (or update) and optionally start the Windows Pre-Login Service. Requires Admin."""
    if os.name != "nt":
        return False, "Windows only"

    bin_path = _service_bin_path(exe_path)
    if is_prelogin_service_installed():
        _hidden_run(["sc", "stop", SERVICE_NAME])
        time.sleep(1.0)
        res = _hidden_run(
            ["sc", "config", SERVICE_NAME, "binPath=", bin_path, "start=", "auto"]
        )
    else:
        res = _hidden_run(
            [
                "sc",
                "create",
                SERVICE_NAME,
                "binPath=",
                bin_path,
                "start=",
                "auto",
                "DisplayName=",
                SERVICE_DISPLAY_NAME,
            ]
        )
    if res.returncode != 0:
        err = (res.stderr or res.stdout or "").strip()
        return False, err or "Failed to configure Windows Service (run as Administrator)."

    _hidden_run(["sc", "description", SERVICE_NAME, SERVICE_DESCRIPTION])
    _hidden_run(
        ["sc", "failure", SERVICE_NAME, "reset=", "60", "actions=", "restart/5000/restart/5000/restart/10000"]
    )
    if start_now:
        start_res = _hidden_run(["sc", "start", SERVICE_NAME])
        if start_res.returncode != 0 and "ALREADY" not in (start_res.stdout or "").upper():
            err = (start_res.stderr or start_res.stdout or "").strip()
            return False, err or "Service created, but failed to start."
    return True, "Pre-Login Service installed and running."


def uninstall_prelogin_service() -> tuple[bool, str]:
    """Stop and remove the Windows Pre-Login Service. Requires Admin."""
    if os.name != "nt":
        return False, "Windows only"
    if not is_prelogin_service_installed():
        return True, "Service not installed."
    _hidden_run(["sc", "stop", SERVICE_NAME])
    time.sleep(1.0)
    res = _hidden_run(["sc", "delete", SERVICE_NAME])
    if res.returncode != 0:
        err = (res.stderr or res.stdout or "").strip()
        return False, err or "Failed to remove Windows Service (run as Administrator)."
    return True, "Pre-Login Service removed."


def _pick_available_port(preferred: int = 8765) -> int:
    for port in (preferred, preferred + 1, preferred + 2):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("0.0.0.0", port))
                return port
            except OSError:
                continue
    return 0


async def _serve_prelogin_host() -> None:
    import uvicorn
    from .live_host import build_live_host_app, cloudflare_outbound_loop, stream_loop

    cfg = load_prelogin_config()
    host_id = cfg.get("host_id") or None
    relay_url = cfg.get("relay_url") or None
    port = _pick_available_port(8765)
    if port == 0:
        port = 8767

    kwargs: dict[str, Any] = {"port": port}
    if host_id:
        kwargs["host_id"] = host_id
    if relay_url:
        kwargs["public_relay_url"] = relay_url

    app, pairing, service, qr_json = build_live_host_app(**kwargs)
    if cfg.get("host_name"):
        pairing.host_name = cfg["host_name"]
        service.config.host_name = cfg["host_name"]

    code = pairing._active_code.pairing_code if pairing._active_code else ""
    save_prelogin_status(
        running=True,
        host_id=pairing.host_id,
        relay_url=pairing.relay_url,
        pairing_code=code,
        qr_json=qr_json,
    )

    streamer = asyncio.create_task(stream_loop(app))
    cf_task = asyncio.create_task(cloudflare_outbound_loop(app, pairing.relay_url))
    server = uvicorn.Server(uvicorn.Config(app, host="0.0.0.0", port=port, log_config=None))
    try:
        await server.serve()
    finally:
        save_prelogin_status(running=False)
        for task in (streamer, cf_task):
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        service.stop()


def run_prelogin_host() -> int:
    """Entrypoint for `--prelogin-host`: runs headless relay + capture/input in console session."""
    try:
        asyncio.run(_serve_prelogin_host())
        return 0
    except KeyboardInterrupt:
        return 0


# ---------------------------------------------------------------------------
# Windows Service Control Manager (SCM) Host via ctypes (no pywin32 needed)
# ---------------------------------------------------------------------------

def _spawn_in_console_session(session_id: int) -> int | None:
    """Spawn `--prelogin-host` as LocalSystem inside the active physical console session."""
    kernel32 = ctypes.windll.kernel32
    advapi32 = ctypes.windll.advapi32

    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel32.TerminateProcess.restype = wintypes.BOOL

    advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    advapi32.OpenProcessToken.restype = wintypes.BOOL
    advapi32.DuplicateTokenEx.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    advapi32.DuplicateTokenEx.restype = wintypes.BOOL
    advapi32.SetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    advapi32.SetTokenInformation.restype = wintypes.BOOL
    advapi32.CreateProcessAsUserW.argtypes = [
        wintypes.HANDLE,
        wintypes.LPCWSTR,
        wintypes.LPWSTR,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.BOOL,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.LPCWSTR,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    advapi32.CreateProcessAsUserW.restype = wintypes.BOOL

    TOKEN_ALL_ACCESS = 0xF01FF
    SecurityImpersonation = 2
    TokenPrimary = 1
    TokenSessionId = 12
    CREATE_NO_WINDOW = 0x08000000
    CREATE_UNICODE_ENVIRONMENT = 0x00000400

    class STARTUPINFOW(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("lpReserved", wintypes.LPWSTR),
            ("lpDesktop", wintypes.LPWSTR),
            ("lpTitle", wintypes.LPWSTR),
            ("dwX", wintypes.DWORD),
            ("dwY", wintypes.DWORD),
            ("dwXSize", wintypes.DWORD),
            ("dwYSize", wintypes.DWORD),
            ("dwXCountChars", wintypes.DWORD),
            ("dwYCountChars", wintypes.DWORD),
            ("dwFillAttribute", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("wShowWindow", wintypes.WORD),
            ("cbReserved2", wintypes.WORD),
            ("lpReserved2", ctypes.POINTER(ctypes.c_byte)),
            ("hStdInput", wintypes.HANDLE),
            ("hStdOutput", wintypes.HANDLE),
            ("hStdError", wintypes.HANDLE),
        ]

    class PROCESS_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("hProcess", wintypes.HANDLE),
            ("hThread", wintypes.HANDLE),
            ("dwProcessId", wintypes.DWORD),
            ("dwThreadId", wintypes.DWORD),
        ]

    h_token = wintypes.HANDLE()
    h_dup = wintypes.HANDLE()
    if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), TOKEN_ALL_ACCESS, ctypes.byref(h_token)):
        return None
    try:
        if not advapi32.DuplicateTokenEx(
            h_token,
            TOKEN_ALL_ACCESS,
            None,
            SecurityImpersonation,
            TokenPrimary,
            ctypes.byref(h_dup),
        ):
            return None
        try:
            sid = ctypes.c_uint32(session_id)
            if not advapi32.SetTokenInformation(
                h_dup, TokenSessionId, ctypes.byref(sid), ctypes.sizeof(sid)
            ):
                return None

            if getattr(sys, "frozen", False):
                app_name = sys.executable
                cmd_line = f'"{sys.executable}" --prelogin-host'
                work_dir = str(Path(sys.executable).parent)
            else:
                app_name = sys.executable
                launcher = Path(__file__).resolve().parents[1] / "launch_desktop.py"
                cmd_line = f'"{sys.executable}" "{launcher}" --prelogin-host'
                work_dir = str(launcher.parent)

            si = STARTUPINFOW()
            si.cb = ctypes.sizeof(STARTUPINFOW)
            si.lpDesktop = "winsta0\\default"
            pi = PROCESS_INFORMATION()

            ok = advapi32.CreateProcessAsUserW(
                h_dup,
                app_name,
                ctypes.create_unicode_buffer(cmd_line),
                None,
                None,
                False,
                CREATE_NO_WINDOW | CREATE_UNICODE_ENVIRONMENT,
                None,
                work_dir,
                ctypes.byref(si),
                ctypes.byref(pi),
            )
            if not ok:
                return None
            kernel32.CloseHandle(pi.hThread)
            return int(pi.hProcess)
        finally:
            kernel32.CloseHandle(h_dup)
    finally:
        kernel32.CloseHandle(h_token)


def _is_process_alive(h_proc: int | None) -> bool:
    if not h_proc:
        return False
    WAIT_TIMEOUT = 0x00000102
    res = ctypes.windll.kernel32.WaitForSingleObject(wintypes.HANDLE(h_proc), 0)
    return res == WAIT_TIMEOUT


def _kill_process(h_proc: int | None) -> None:
    if not h_proc:
        return
    kernel32 = ctypes.windll.kernel32
    kernel32.TerminateProcess(wintypes.HANDLE(h_proc), 0)
    kernel32.CloseHandle(wintypes.HANDLE(h_proc))


def run_service() -> int:
    """Entrypoint for `--service`: runs under Windows Service Control Manager (SCM)."""
    if os.name != "nt":
        return 1

    advapi32 = ctypes.windll.advapi32
    kernel32 = ctypes.windll.kernel32

    SERVICE_WIN32_OWN_PROCESS = 0x00000010
    SERVICE_START_PENDING = 0x00000002
    SERVICE_STOP_PENDING = 0x00000003
    SERVICE_RUNNING = 0x00000004
    SERVICE_STOPPED = 0x00000001
    SERVICE_ACCEPT_STOP = 0x00000001
    SERVICE_ACCEPT_SHUTDOWN = 0x00000004
    SERVICE_ACCEPT_SESSIONCHANGE = 0x00000080
    SERVICE_CONTROL_STOP = 0x00000001
    SERVICE_CONTROL_SHUTDOWN = 0x00000005

    class SERVICE_STATUS(ctypes.Structure):
        _fields_ = [
            ("dwServiceType", wintypes.DWORD),
            ("dwCurrentState", wintypes.DWORD),
            ("dwControlsAccepted", wintypes.DWORD),
            ("dwWin32ExitCode", wintypes.DWORD),
            ("dwServiceSpecificExitCode", wintypes.DWORD),
            ("dwCheckPoint", wintypes.DWORD),
            ("dwWaitHint", wintypes.DWORD),
        ]

    HANDLER_EX = ctypes.WINFUNCTYPE(
        wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p
    )
    SERVICE_MAIN = ctypes.WINFUNCTYPE(None, wintypes.DWORD, ctypes.POINTER(wintypes.LPWSTR))

    class SERVICE_TABLE_ENTRYW(ctypes.Structure):
        _fields_ = [
            ("lpServiceName", wintypes.LPWSTR),
            ("lpServiceProc", SERVICE_MAIN),
        ]

    advapi32.RegisterServiceCtrlHandlerExW.restype = wintypes.HANDLE
    advapi32.SetServiceStatus.argtypes = [wintypes.HANDLE, ctypes.POINTER(SERVICE_STATUS)]

    stop_event = threading.Event()
    status_handle_ref: list[int] = [0]

    def set_status(state: int, accept: int = 0, wait_hint: int = 0) -> None:
        if not status_handle_ref[0]:
            return
        st = SERVICE_STATUS(
            dwServiceType=SERVICE_WIN32_OWN_PROCESS,
            dwCurrentState=state,
            dwControlsAccepted=accept,
            dwWin32ExitCode=0,
            dwServiceSpecificExitCode=0,
            dwCheckPoint=0,
            dwWaitHint=wait_hint,
        )
        advapi32.SetServiceStatus(wintypes.HANDLE(status_handle_ref[0]), ctypes.byref(st))

    def ctrl_handler(control: int, event_type: int, event_data: Any, context: Any) -> int:
        if control in (SERVICE_CONTROL_STOP, SERVICE_CONTROL_SHUTDOWN):
            set_status(SERVICE_STOP_PENDING, wait_hint=5000)
            stop_event.set()
        return 0

    handler_cb = HANDLER_EX(ctrl_handler)

    def service_main(argc: int, argv: Any) -> None:
        h = advapi32.RegisterServiceCtrlHandlerExW(SERVICE_NAME, handler_cb, None)
        status_handle_ref[0] = int(h or 0)
        set_status(SERVICE_START_PENDING, wait_hint=5000)
        set_status(
            SERVICE_RUNNING,
            accept=SERVICE_ACCEPT_STOP | SERVICE_ACCEPT_SHUTDOWN | SERVICE_ACCEPT_SESSIONCHANGE,
        )

        child_proc: int | None = None
        child_session: int | None = None
        try:
            while not stop_event.is_set():
                active_sid = int(kernel32.WTSGetActiveConsoleSessionId())
                if active_sid != 0xFFFFFFFF:
                    alive = _is_process_alive(child_proc)
                    if not alive or child_session != active_sid:
                        if child_proc:
                            _kill_process(child_proc)
                            child_proc = None
                        child_proc = _spawn_in_console_session(active_sid)
                        child_session = active_sid if child_proc else None
                stop_event.wait(2.0)
        finally:
            if child_proc:
                _kill_process(child_proc)
            set_status(SERVICE_STOPPED)

    main_cb = SERVICE_MAIN(service_main)
    table = (SERVICE_TABLE_ENTRYW * 2)(
        SERVICE_TABLE_ENTRYW(SERVICE_NAME, main_cb),
        SERVICE_TABLE_ENTRYW(None, SERVICE_MAIN()),
    )
    ok = advapi32.StartServiceCtrlDispatcherW(table)
    return 0 if ok else 1
