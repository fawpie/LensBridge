"""LensBridge Desktop Application entry point with single-instance tray IPC and logging."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

_PC_DIR = str(Path(__file__).resolve().parent)
if _PC_DIR not in sys.path:
    sys.path.insert(0, _PC_DIR)

from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

from lensbridge import APP_NAME, paths
from lensbridge.ui import LensBridgeMainWindow

INSTANCE_KEY = "LensBridge_Studio_SingleInstance_v1"


def _setup_logging() -> None:
    log_file = paths.log_dir() / "lensbridge.log"
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[logging.FileHandler(log_file, encoding="utf-8")],
    )


def _try_notify_running_instance() -> bool:
    sock = QLocalSocket()
    sock.connectToServer(INSTANCE_KEY)
    if sock.waitForConnected(250):
        sock.write(b"SHOW")
        sock.flush()
        sock.waitForBytesWritten(250)
        sock.disconnectFromServer()
        return True
    return False


def main() -> int:
    _setup_logging()
    start_minimized = "--minimized" in sys.argv

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)

    if _try_notify_running_instance():
        return 0

    QLocalServer.removeServer(INSTANCE_KEY)
    ipc_server = QLocalServer(app)
    ipc_server.listen(INSTANCE_KEY)

    window = LensBridgeMainWindow(start_minimized=start_minimized)

    def _on_ipc_connection() -> None:
        conn = ipc_server.nextPendingConnection()
        if conn is None:
            return
        conn.waitForReadyRead(200)
        conn.readAll()
        conn.close()
        conn.deleteLater()
        window.restore_from_tray()

    ipc_server.newConnection.connect(_on_ipc_connection)

    if not start_minimized and not window.chk_start_minimized.isChecked():
        window.show()

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
