"""PyInstaller entrypoint for MH Computer Assistant Desktop App."""

import sys
from mh_agent.desktop_ui import main

if __name__ == "__main__":
    raise SystemExit(main())
