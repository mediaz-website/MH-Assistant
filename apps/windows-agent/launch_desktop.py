"""PyInstaller entrypoint for MH Computer Assistant Desktop App."""

import os
import sys
import traceback
from pathlib import Path

if not getattr(sys, "frozen", False):
    _repo_root = Path(__file__).resolve().parents[2]
    for _p in (
        _repo_root / "apps" / "windows-agent",
        _repo_root / "packages" / "action-protocol",
        _repo_root / "services" / "signaling-relay",
    ):
        _s = str(_p)
        if _p.is_dir() and _s not in sys.path:
            sys.path.insert(0, _s)

if "--service" in sys.argv or "--prelogin-host" in sys.argv:
    _log_dir = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "MH-Assistant"
    _log_dir.mkdir(parents=True, exist_ok=True)
    _log_file = _log_dir / ("service.log" if "--service" in sys.argv else "prelogin_host.log")
else:
    _log_dir = Path(os.environ.get("LOCALAPPDATA", ".")) / "MH-Assistant"
    _log_dir.mkdir(parents=True, exist_ok=True)
    _log_file = _log_dir / "desktop.log"

# In PyInstaller --windowed mode, sys.stdout/stderr are None, which breaks uvicorn logging.
if sys.stdout is None:
    sys.stdout = open(_log_file, "a", encoding="utf-8", buffering=1)
if sys.stderr is None:
    sys.stderr = open(_log_file, "a", encoding="utf-8", buffering=1)

if "--service" in sys.argv:
    from mh_agent.win_service import run_service
    raise SystemExit(run_service())

if "--prelogin-host" in sys.argv:
    from mh_agent.win_service import run_prelogin_host
    raise SystemExit(run_prelogin_host())

if "--install-service" in sys.argv:
    from mh_agent.win_service import install_prelogin_service
    ok, msg = install_prelogin_service(start_now=True)
    print(msg, flush=True)
    raise SystemExit(0 if ok else 1)

if "--uninstall-service" in sys.argv:
    from mh_agent.win_service import uninstall_prelogin_service
    ok, msg = uninstall_prelogin_service()
    print(msg, flush=True)
    raise SystemExit(0 if ok else 1)

try:
    from mh_agent.desktop_ui import main
except Exception:
    traceback.print_exc()
    raise

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:
        traceback.print_exc()
        raise
