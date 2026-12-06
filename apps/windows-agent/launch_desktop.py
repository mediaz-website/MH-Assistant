"""PyInstaller entrypoint for MH Computer Assistant Desktop App."""

import os
import sys
import traceback
from pathlib import Path

_log_dir = Path(os.environ.get("LOCALAPPDATA", ".")) / "MH-Assistant"
_log_dir.mkdir(parents=True, exist_ok=True)
_log_file = _log_dir / "desktop.log"

# In PyInstaller --windowed mode, sys.stdout/stderr are None, which breaks uvicorn logging.
if sys.stdout is None:
    sys.stdout = open(_log_file, "a", encoding="utf-8", buffering=1)
if sys.stderr is None:
    sys.stderr = open(_log_file, "a", encoding="utf-8", buffering=1)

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
