"""MH-Assistant-Setup.exe — Silent/Progress GUI Installer for MH Assistant Desktop."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import winreg
from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtSvgWidgets import QSvgWidget
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
)


def _resource_path(*parts: str) -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS).joinpath(*parts)
    return Path(__file__).resolve().parents[2].joinpath(*parts)


def _create_shortcut(shortcut_path: Path, target_exe: Path, arguments: str = "") -> None:
    """Create a Windows .lnk shortcut via PowerShell WScript.Shell without showing a console."""
    ps = (
        f'$s=(New-Object -COM WScript.Shell).CreateShortcut("{shortcut_path}");'
        f'$s.TargetPath="{target_exe}";'
        f'$s.Arguments="{arguments}";'
        f'$s.WorkingDirectory="{target_exe.parent}";'
        f'$s.Save()'
    )
    startupinfo = subprocess.STARTUPINFO()
    startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    subprocess.run(
        ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
        startupinfo=startupinfo,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        check=False,
    )


class _InstallWorker(QThread):
    progress = Signal(int, str)
    completed = Signal(str)
    failed = Signal(str)

    def __init__(self, enable_autostart: bool) -> None:
        super().__init__()
        self.enable_autostart = enable_autostart

    def run(self) -> None:
        try:
            self.progress.emit(15, "Preparing MH Assistant directories...")
            install_dir = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Programs" / "MH-Assistant"
            install_dir.mkdir(parents=True, exist_ok=True)
            target_exe = install_dir / "MH-Assistant.exe"

            self.progress.emit(40, "Installing MH Assistant Desktop...")
            payload_exe = _resource_path("payload", "MH-Assistant.exe")
            if not payload_exe.exists():
                payload_exe = Path(__file__).resolve().parents[2] / "dist" / "MH-Assistant.exe"
            if not payload_exe.exists():
                raise FileNotFoundError(f"Installer payload not found: {payload_exe}")
            subprocess.run(
                ["sc", "stop", "MHAssistantPreLogin"],
                capture_output=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            import time as _time
            _time.sleep(1.5)
            subprocess.run(
                ["taskkill", "/F", "/IM", "MH-Assistant.exe", "/T"],
                capture_output=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            _time.sleep(0.5)
            if target_exe.exists():
                try:
                    target_exe.unlink()
                except OSError:
                    old_exe = target_exe.with_suffix(".exe.old")
                    if old_exe.exists():
                        try:
                            old_exe.unlink()
                        except OSError:
                            pass
                    try:
                        target_exe.rename(old_exe)
                    except OSError:
                        pass
            shutil.copy2(payload_exe, target_exe)

            self.progress.emit(65, "Creating Desktop & Start Menu shortcuts...")
            desktop_lnk = Path.home() / "Desktop" / "MH Assistant.lnk"
            start_menu_dir = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
            start_lnk = start_menu_dir / "MH Assistant.lnk"
            _create_shortcut(desktop_lnk, target_exe)
            if start_menu_dir.exists():
                _create_shortcut(start_lnk, target_exe)

            self.progress.emit(78, "Registering MH Assistant in Windows Installed Apps...")
            try:
                size_kb = max(1, target_exe.stat().st_size // 1024)
                uninstall_cmd = (
                    'powershell -NoProfile -WindowStyle Hidden -Command "'
                    "sc.exe stop MHAssistantPreLogin 2>$null; "
                    "sc.exe delete MHAssistantPreLogin 2>$null; "
                    "taskkill /F /IM MH-Assistant.exe /T 2>$null; "
                    f"Remove-Item -Recurse -Force '{install_dir}' -ErrorAction SilentlyContinue; "
                    f"Remove-Item -Force '{desktop_lnk}','{start_lnk}' -ErrorAction SilentlyContinue; "
                    "Remove-Item -Path 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\MH-Assistant' -Force -ErrorAction SilentlyContinue\""
                )
                from mh_agent.config import APP_VERSION

                with winreg.CreateKey(
                    winreg.HKEY_CURRENT_USER,
                    r"Software\Microsoft\Windows\CurrentVersion\Uninstall\MH-Assistant",
                ) as ukey:
                    winreg.SetValueEx(ukey, "DisplayName", 0, winreg.REG_SZ, "MH Assistant")
                    winreg.SetValueEx(ukey, "DisplayVersion", 0, winreg.REG_SZ, APP_VERSION)
                    winreg.SetValueEx(ukey, "Publisher", 0, winreg.REG_SZ, "Mediazz Hub")
                    winreg.SetValueEx(ukey, "DisplayIcon", 0, winreg.REG_SZ, str(target_exe))
                    winreg.SetValueEx(ukey, "InstallLocation", 0, winreg.REG_SZ, str(install_dir))
                    winreg.SetValueEx(ukey, "EstimatedSize", 0, winreg.REG_DWORD, int(size_kb))
                    winreg.SetValueEx(ukey, "NoModify", 0, winreg.REG_DWORD, 1)
                    winreg.SetValueEx(ukey, "NoRepair", 0, winreg.REG_DWORD, 1)
                    winreg.SetValueEx(ukey, "UninstallString", 0, winreg.REG_SZ, uninstall_cmd)
            except Exception:
                pass

            self.progress.emit(85, "Configuring startup preference...")
            if self.enable_autostart:
                with winreg.OpenKey(
                    winreg.HKEY_CURRENT_USER,
                    r"Software\Microsoft\Windows\CurrentVersion\Run",
                    0,
                    winreg.KEY_SET_VALUE,
                ) as key:
                    winreg.SetValueEx(key, "MHComputerAssistant", 0, winreg.REG_SZ, f'"{target_exe}" --minimized')
                try:
                    from mh_agent.config import AgentConfig
                    from mh_agent.live_host import DEFAULT_CLOUDFLARE_RELAY
                    from mh_agent.win_service import install_prelogin_service, save_prelogin_config

                    cfg = AgentConfig()
                    hid = cfg.host_name.lower().replace(" ", "-")
                    save_prelogin_config(hid, cfg.host_name, DEFAULT_CLOUDFLARE_RELAY)
                    install_prelogin_service(target_exe, start_now=True)
                except Exception:
                    pass

            self.progress.emit(100, "Installation completed! Launching MH Assistant...")
            clean_env = {k: v for k, v in os.environ.items() if not k.startswith("_PYI_")}
            subprocess.Popen([str(target_exe)], env=clean_env, close_fds=True)
            self.completed.emit(str(target_exe))
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))


class SetupWizardDialog(QDialog):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("MH Assistant Setup")
        self.setFixedSize(480, 340)
        self.setStyleSheet(
            "QDialog { background-color: #0E0E10; color: #FFFFFF; }"
            "QPushButton { background-color: #FFFFFF; color: #000000; border-radius: 10px; padding: 10px 20px; font-weight: 700; }"
        )
        v = QVBoxLayout(self)
        v.setContentsMargins(28, 24, 28, 24)
        v.setSpacing(14)

        logo = _resource_path("assets", "brand", "mh_logo.svg")
        if logo.exists():
            svg = QSvgWidget(str(logo))
            svg.setFixedSize(64, 64)
            v.addWidget(svg, alignment=Qt.AlignmentFlag.AlignCenter)

        title = QLabel("MH Assistant Setup")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet("font-size: 22px; font-weight: 800;")
        v.addWidget(title)

        self.status_lbl = QLabel("Ready to install MH Assistant on your Windows PC.")
        self.status_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_lbl.setWordWrap(True)
        self.status_lbl.setStyleSheet("color: #A1A1AA; font-size: 13px;")
        v.addWidget(self.status_lbl)

        self.autostart_chk = QCheckBox("Start MH Assistant automatically in background tray at login")
        self.autostart_chk.setChecked(True)
        self.autostart_chk.setStyleSheet("color: #D1D1D6; font-size: 12px;")
        v.addWidget(self.autostart_chk)

        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.bar.setStyleSheet(
            "QProgressBar { background:#1C1C20; border-radius:6px; height:10px; text-align:center; } QProgressBar::chunk { background:#3B82F6; border-radius:6px; }"
        )
        v.addWidget(self.bar)

        self.install_btn = QPushButton("Install MH Assistant")
        self.install_btn.clicked.connect(self._start_install)
        v.addWidget(self.install_btn)

    def _start_install(self) -> None:
        self.install_btn.setEnabled(False)
        self.autostart_chk.setEnabled(False)
        self._worker = _InstallWorker(self.autostart_chk.isChecked())
        self._worker.progress.connect(self._on_progress)
        self._worker.completed.connect(self._on_done)
        self._worker.failed.connect(self._on_failed)
        self._worker.start()

    def _on_progress(self, pct: int, msg: str) -> None:
        self.bar.setValue(pct)
        self.status_lbl.setText(msg)

    def _on_done(self, exe_path: str) -> None:
        self.status_lbl.setText(f"Installed to {exe_path}\nMH Assistant is now running.")
        self.install_btn.setText("Finish")
        self.install_btn.setEnabled(True)
        self.install_btn.clicked.disconnect()
        self.install_btn.clicked.connect(self.accept)

    def _on_failed(self, err: str) -> None:
        self.status_lbl.setText(f"Installation failed: {err}")
        self.install_btn.setText("Retry")
        self.install_btn.setEnabled(True)


def main() -> int:
    if "--auto-update" in sys.argv or "--silent" in sys.argv:
        install_dir = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Programs" / "MH-Assistant"
        install_dir.mkdir(parents=True, exist_ok=True)
        target_exe = install_dir / "MH-Assistant.exe"
        payload_exe = _resource_path("payload", "MH-Assistant.exe")
        if not payload_exe.exists():
            payload_exe = Path(__file__).resolve().parents[2] / "dist" / "MH-Assistant.exe"
        if payload_exe.exists():
            try:
                shutil.copy2(payload_exe, target_exe)
            except PermissionError:
                # Current running process holds lock; stage next-launch binary beside it cleanly.
                shutil.copy2(payload_exe, install_dir / "MH-Assistant.exe.new")
        return 0

    app = QApplication.instance() or QApplication(sys.argv)
    dlg = SetupWizardDialog()
    dlg.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
