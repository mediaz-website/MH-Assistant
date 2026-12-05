"""PyInstaller entrypoint for MH Computer Assistant Desktop App."""

import os
import sys

# In PyInstaller --windowed mode, sys.stdout/stderr are None, which breaks uvicorn logging.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

from mh_agent.desktop_ui import main

if __name__ == "__main__":
    raise SystemExit(main())
