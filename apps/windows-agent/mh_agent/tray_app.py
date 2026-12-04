"""PySide6 monochrome Mediazz Hub system tray application (Phase 1)."""

import sys
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

from .service import AgentService


def _create_monochrome_icon() -> QIcon:
    """Render a lightweight monochrome MH badge icon without external assets."""
    pixmap = QPixmap(64, 64)
    pixmap.fill(QColor("#111111"))
    painter = QPainter(pixmap)
    painter.setPen(QColor("#FFFFFF"))
    font = painter.font()
    font.setBold(True)
    font.setPointSize(20)
    painter.setFont(font)
    painter.drawText(pixmap.rect(), 0x0084, "MH")  # AlignCenter
    painter.end()
    return QIcon(pixmap)


class MHTrayApp:
    """Windows system tray controller for MH Computer Assistant."""

    def __init__(self, service: AgentService | None = None) -> None:
        self.service = service or AgentService()
        self.app = QApplication.instance() or QApplication(sys.argv)
        self.app.setQuitOnLastWindowClosed(False)

        self.tray = QSystemTrayIcon(_create_monochrome_icon(), self.app)
        self.tray.setToolTip("MH Computer Assistant — Stopped")

        self.menu = QMenu()
        self.status_action = QAction("Status: Stopped", self.menu)
        self.status_action.setEnabled(False)
        self.toggle_action = QAction("Start Agent", self.menu)
        self.disconnect_action = QAction("Disconnect Remote Session", self.menu)
        self.logs_action = QAction("Show Recent Logs", self.menu)
        self.quit_action = QAction("Quit", self.menu)

        self.menu.addAction(self.status_action)
        self.menu.addSeparator()
        self.menu.addAction(self.toggle_action)
        self.menu.addAction(self.disconnect_action)
        self.menu.addAction(self.logs_action)
        self.menu.addSeparator()
        self.menu.addAction(self.quit_action)

        self.toggle_action.triggered.connect(self._toggle_service)
        self.disconnect_action.triggered.connect(self._disconnect_remote)
        self.logs_action.triggered.connect(self._show_logs)
        self.quit_action.triggered.connect(self._quit)

        self.tray.setContextMenu(self.menu)
        self._refresh_ui()

    def _refresh_ui(self) -> None:
        st = self.service.status()
        if st["running"]:
            remote = st["active_remote_device"] or "None"
            self.status_action.setText(f"Status: Running (Remote: {remote})")
            self.toggle_action.setText("Stop Agent")
            self.tray.setToolTip(f"MH Computer Assistant — Running | Remote: {remote}")
        else:
            self.status_action.setText("Status: Stopped")
            self.toggle_action.setText("Start Agent")
            self.tray.setToolTip("MH Computer Assistant — Stopped")
        self.disconnect_action.setEnabled(bool(st["active_remote_device"]))

    def _toggle_service(self) -> None:
        if self.service.running:
            self.service.stop()
        else:
            self.service.start()
        self._refresh_ui()

    def _disconnect_remote(self) -> None:
        self.service.set_remote_session(None)
        self._refresh_ui()

    def _show_logs(self) -> None:
        entries = self.service.audit.tail(10)
        text = "\n".join(f"{e['ts']} | {e['event']}" for e in entries) or "No logs yet."
        QMessageBox.information(None, "MH Agent Recent Audit Logs", text)

    def _quit(self) -> None:
        self.service.stop()
        self.tray.hide()
        self.app.quit()

    def run(self) -> int:
        """Start the agent and enter the Qt event loop."""
        self.service.start()
        self._refresh_ui()
        self.tray.show()
        return self.app.exec()


def main() -> int:
    return MHTrayApp().run()


if __name__ == "__main__":
    raise SystemExit(main())
