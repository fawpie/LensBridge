"""LensBridge Studio — Formal monochrome desktop UI with system tray & real-time color controls."""

from __future__ import annotations

import json
import logging
import os
import subprocess
import threading
import time

import numpy as np
from PySide6.QtCore import QEvent, QObject, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QSystemTrayIcon,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from . import APP_NAME, APP_VERSION, VCAM_FRIENDLY_NAME, adb_helper, paths
from .client import LensBridgeClient, StreamStats
from .image_fx import ImageAdjustments
from .vcam import VirtualCameraHub

log = logging.getLogger("lensbridge.ui")

BITRATE_OPTIONS = [
    ("2 Mbps · Düşük Bant", 2_000_000),
    ("4 Mbps · Standart", 4_000_000),
    ("8 Mbps · Önerilen (FHD)", 8_000_000),
    ("12 Mbps · Yüksek", 12_000_000),
    ("20 Mbps · Ultra (4K / 60 FPS)", 20_000_000),
    ("30 Mbps · Maksimum (USB)", 30_000_000),
]

MONOCHROME_STYLESHEET = """
QMainWindow, QWidget {
    background-color: #09090b;
    color: #e4e4e7;
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 12.5px;
}
QScrollArea {
    border: none;
    background-color: transparent;
}
QScrollBar:vertical {
    background: #09090b;
    width: 6px;
    margin: 0;
}
QScrollBar::handle:vertical {
    background: #27272a;
    border-radius: 3px;
    min-height: 24px;
}
QScrollBar::handle:vertical:hover {
    background: #3f3f46;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}
QFrame#TopBar {
    background-color: #111113;
    border: 1px solid #222226;
    border-radius: 10px;
}
QFrame#Card {
    background-color: #111113;
    border: 1px solid #222226;
    border-radius: 10px;
}
QFrame#PreviewContainer {
    background-color: #050506;
    border: 1px solid #222226;
    border-radius: 10px;
}
QLabel#BrandTitle {
    color: #fafafa;
    font-size: 15px;
    font-weight: 700;
    letter-spacing: 0.3px;
}
QLabel#VersionPill {
    background-color: #18181b;
    border: 1px solid #27272a;
    border-radius: 4px;
    color: #a1a1aa;
    font-family: Consolas, monospace;
    font-size: 10px;
    padding: 2px 6px;
}
QLabel#CardTitle {
    color: #71717a;
    font-size: 10.5px;
    font-weight: 700;
    letter-spacing: 1.0px;
}
QLabel#FieldLabel {
    color: #d4d4d8;
    font-size: 12px;
    font-weight: 500;
}
QLabel#MonoVal {
    color: #f4f4f5;
    font-family: Consolas, monospace;
    font-size: 11.5px;
    font-weight: 600;
}
QLabel#HintLabel {
    color: #71717a;
    font-size: 11px;
}
QTabWidget::pane {
    border: none;
    background: transparent;
    margin-top: 8px;
}
QTabBar::tab {
    background-color: #111113;
    color: #71717a;
    border: 1px solid #222226;
    border-radius: 7px;
    padding: 7px 14px;
    margin-right: 6px;
    font-weight: 600;
    font-size: 12px;
}
QTabBar::tab:selected {
    background-color: #f4f4f5;
    color: #09090b;
    border-color: #f4f4f5;
}
QTabBar::tab:hover:!selected {
    color: #e4e4e7;
    border-color: #3f3f46;
}
QComboBox, QLineEdit, QSpinBox {
    background-color: #18181b;
    border: 1px solid #27272a;
    border-radius: 7px;
    padding: 6px 10px;
    color: #fafafa;
    min-height: 20px;
}
QComboBox:hover, QLineEdit:hover, QSpinBox:hover {
    border-color: #52525b;
}
QComboBox:focus, QLineEdit:focus, QSpinBox:focus {
    border-color: #a1a1aa;
}
QComboBox::drop-down {
    border: none;
    width: 24px;
}
QComboBox QAbstractItemView {
    background-color: #18181b;
    color: #fafafa;
    border: 1px solid #3f3f46;
    selection-background-color: #27272a;
    selection-color: #ffffff;
}
QPushButton {
    background-color: #18181b;
    border: 1px solid #2e2e34;
    border-radius: 7px;
    padding: 7px 13px;
    color: #e4e4e7;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #222226;
    border-color: #52525b;
    color: #ffffff;
}
QPushButton:pressed {
    background-color: #27272a;
}
QPushButton:disabled {
    background-color: #111113;
    color: #3f3f46;
    border-color: #1d1d21;
}
QPushButton#PrimaryBtn {
    background-color: #f4f4f5;
    border: 1px solid #f4f4f5;
    color: #09090b;
    font-weight: 700;
}
QPushButton#PrimaryBtn:hover {
    background-color: #ffffff;
    border-color: #ffffff;
    color: #09090b;
}
QPushButton#PrimaryBtn:disabled {
    background-color: #27272a;
    border-color: #27272a;
    color: #52525b;
}
QPushButton#SubtleDangerBtn {
    background-color: #1a1213;
    border: 1px solid #452427;
    color: #e5a5a8;
    font-weight: 600;
}
QPushButton#SubtleDangerBtn:hover {
    background-color: #261618;
    border-color: #6b3035;
    color: #fecaca;
}
QPushButton#SegBtn {
    background-color: #141417;
    border: 1px solid #242429;
    border-radius: 6px;
    padding: 6px 10px;
    color: #71717a;
    font-weight: 600;
}
QPushButton#SegBtn:checked {
    background-color: #f4f4f5;
    border-color: #f4f4f5;
    color: #09090b;
}
QPushButton#SegBtn:hover:!checked {
    color: #d4d4d8;
    border-color: #3f3f46;
}
QCheckBox {
    spacing: 8px;
    color: #d4d4d8;
}
QCheckBox::indicator {
    width: 15px;
    height: 15px;
    border-radius: 4px;
    border: 1px solid #3f3f46;
    background-color: #18181b;
}
QCheckBox::indicator:checked {
    background-color: #f4f4f5;
    border-color: #f4f4f5;
}
QSlider::groove:horizontal {
    height: 4px;
    border-radius: 2px;
    background: #27272a;
}
QSlider::handle:horizontal {
    background: #fafafa;
    border: 1px solid #18181b;
    width: 14px;
    height: 14px;
    margin: -5px 0;
    border-radius: 7px;
}
QSlider::handle:horizontal:hover {
    background: #ffffff;
}
QSlider::sub-page:horizontal {
    background: #a1a1aa;
    border-radius: 2px;
}
QMenu {
    background-color: #141417;
    border: 1px solid #2e2e34;
    color: #e4e4e7;
    padding: 4px;
}
QMenu::item {
    padding: 6px 18px;
    border-radius: 4px;
}
QMenu::item:selected {
    background-color: #27272a;
    color: #ffffff;
}
QMenu::separator {
    height: 1px;
    background: #27272a;
    margin: 4px 8px;
}
"""


class ClientBridge(QObject):
    connected = Signal()
    disconnected = Signal(str)
    event_received = Signal(dict)
    frame_ready = Signal(QImage)
    stats_updated = Signal(object)
    connect_failed = Signal(str)
    apk_install_done = Signal(bool, str)


class VideoPreviewWidget(QWidget):
    """Minimalist aspect-ratio preserving video canvas with click-to-autofocus."""

    clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._pixmap: QPixmap | None = None
        self._title = APP_NAME
        self._subtitle = "USB (ADB) veya Wi-Fi üzerinden telefonunuzu bağlayın."
        self.setMinimumSize(460, 300)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setCursor(Qt.PointingHandCursor)

    def set_frame(self, image: QImage) -> None:
        self._pixmap = QPixmap.fromImage(image)
        self.update()

    def clear_frame(self, title: str | None = None, subtitle: str | None = None) -> None:
        self._pixmap = None
        if title is not None:
            self._title = title
        if subtitle is not None:
            self._subtitle = subtitle
        self.update()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and self._pixmap is not None:
            self.clicked.emit()
        super().mousePressEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)

        rect = self.rect()
        painter.fillRect(rect, QColor("#050506"))

        if self._pixmap is not None and not self._pixmap.isNull():
            scaled = self._pixmap.scaled(rect.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            x = (rect.width() - scaled.width()) // 2
            y = (rect.height() - scaled.height()) // 2
            painter.drawPixmap(x, y, scaled)
        else:
            painter.setPen(QColor("#e4e4e7"))
            painter.setFont(QFont("Segoe UI", 15, QFont.DemiBold))
            painter.drawText(rect.adjusted(24, -18, -24, -18), Qt.AlignCenter, self._title)

            painter.setPen(QColor("#71717a"))
            painter.setFont(QFont("Segoe UI", 10))
            painter.drawText(
                rect.adjusted(36, 24, -36, 24),
                Qt.AlignCenter | Qt.TextWordWrap,
                self._subtitle,
            )


def _make_card(title: str) -> tuple[QFrame, QVBoxLayout]:
    card = QFrame()
    card.setObjectName("Card")
    layout = QVBoxLayout(card)
    layout.setContentsMargins(14, 12, 14, 14)
    layout.setSpacing(9)

    hdr = QLabel(title.upper())
    hdr.setObjectName("CardTitle")
    layout.addWidget(hdr)
    return card, layout


class LensBridgeMainWindow(QMainWindow):
    def __init__(self, start_minimized: bool = False) -> None:
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} — Studio")
        self.resize(1260, 770)
        self.setMinimumSize(940, 620)
        self.setStyleSheet(MONOCHROME_STYLESHEET)

        ico_path = paths.asset_path("lensbridge.ico")
        if ico_path.is_file():
            self.setWindowIcon(QIcon(str(ico_path)))

        self._settings = self._load_settings()
        self._vcam = VirtualCameraHub(VCAM_FRIENDLY_NAME)
        self._vcam_driver_ok = self._vcam.any_available
        self._cameras: list[dict] = []
        self._adb_devices: list[adb_helper.AdbDevice] = []
        self._populating_ui = False
        self._streaming = False
        self._vcam_active = False
        self._torch_on = False
        self._device_model = ""
        self._connecting = False
        self._user_disconnected = False
        self._quitting = False
        self._tray_hint_shown = False

        self._bridge = ClientBridge()
        self._bridge.connected.connect(self._on_connected)
        self._bridge.disconnected.connect(self._on_disconnected)
        self._bridge.event_received.connect(self._on_event)
        self._bridge.frame_ready.connect(self._on_frame)
        self._bridge.stats_updated.connect(self._on_stats)
        self._bridge.connect_failed.connect(self._on_connect_failed)
        self._bridge.apk_install_done.connect(self._on_apk_install_done)

        self._client = LensBridgeClient(
            vcam=self._vcam,
            on_connected=self._bridge.connected.emit,
            on_disconnected=self._bridge.disconnected.emit,
            on_event=self._bridge.event_received.emit,
            on_frame=self._emit_rgb_frame,
            on_stats=self._bridge.stats_updated.emit,
        )

        self._zoom_debounce = QTimer(self)
        self._zoom_debounce.setSingleShot(True)
        self._zoom_debounce.setInterval(40)
        self._zoom_debounce.timeout.connect(self._send_zoom_now)

        self._reconnect_timer = QTimer(self)
        self._reconnect_timer.setSingleShot(True)
        self._reconnect_timer.setInterval(3000)
        self._reconnect_timer.timeout.connect(self._attempt_auto_reconnect)

        self._build_ui()
        self._setup_tray()
        self._apply_saved_settings()
        self._refresh_adb_devices()

        if start_minimized or self.chk_start_minimized.isChecked():
            QTimer.singleShot(0, self.hide_to_tray)

    def _emit_rgb_frame(self, rgb: np.ndarray) -> None:
        h, w, ch = rgb.shape
        img = QImage(rgb.data, w, h, w * ch, QImage.Format_RGB888).copy()
        self._bridge.frame_ready.emit(img)

    # --- UI Construction ---

    def _build_ui(self) -> None:
        root = QWidget()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(12)

        outer.addWidget(self._build_top_bar())

        content = QHBoxLayout()
        content.setSpacing(12)

        # LEFT: Live Preview
        left_col = QVBoxLayout()
        left_col.setSpacing(8)

        preview_box = QFrame()
        preview_box.setObjectName("PreviewContainer")
        pb_layout = QVBoxLayout(preview_box)
        pb_layout.setContentsMargins(4, 4, 4, 4)
        self.preview = VideoPreviewWidget()
        self.preview.clicked.connect(self._on_trigger_af)
        pb_layout.addWidget(self.preview)
        left_col.addWidget(preview_box, 1)

        footer = QHBoxLayout()
        lbl_tip = QLabel("Önizleme ekranına tıklayarak hızlı otomatik odaklama (AF) yapabilirsiniz.")
        lbl_tip.setObjectName("HintLabel")
        self.lbl_fx_indicator = QLabel("")
        self.lbl_fx_indicator.setObjectName("HintLabel")
        footer.addWidget(lbl_tip)
        footer.addStretch(1)
        footer.addWidget(self.lbl_fx_indicator)
        left_col.addLayout(footer)

        content.addLayout(left_col, 7)

        # RIGHT: Clean Tabbed Studio Sidebar
        self.tabs = QTabWidget()
        self.tabs.setMinimumWidth(368)
        self.tabs.setMaximumWidth(404)

        self.tabs.addTab(self._wrap_scroll(self._build_camera_tab()), "Kamera")
        self.tabs.addTab(self._wrap_scroll(self._build_image_tab()), "Görüntü")
        self.tabs.addTab(self._wrap_scroll(self._build_system_tab()), "Sistem")

        self._set_camera_controls_enabled(False)
        content.addWidget(self.tabs, 3)

        outer.addLayout(content, 1)

    def _wrap_scroll(self, widget: QWidget) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(widget)
        return scroll

    def _build_top_bar(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("TopBar")
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(14, 9, 14, 9)
        layout.setSpacing(12)

        # Logo + Brand
        logo_lbl = QLabel()
        logo_path = paths.asset_path("lensbridge.png")
        if logo_path.is_file():
            pm = QPixmap(str(logo_path)).scaled(26, 26, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            logo_lbl.setPixmap(pm)
        layout.addWidget(logo_lbl)

        title = QLabel(APP_NAME)
        title.setObjectName("BrandTitle")
        layout.addWidget(title)

        ver = QLabel(f"v{APP_VERSION}")
        ver.setObjectName("VersionPill")
        layout.addWidget(ver)

        sep = QFrame()
        sep.setFrameShape(QFrame.VLine)
        sep.setStyleSheet("color: #27272a;")
        layout.addWidget(sep)

        self.lbl_conn_badge = QLabel("● BAĞLI DEĞİL")
        self.lbl_conn_badge.setStyleSheet("color: #71717a; font-weight: 600; font-size: 11.5px;")
        layout.addWidget(self.lbl_conn_badge)

        self.lbl_telemetry = QLabel("—   ·   — FPS   ·   — Mbps")
        self.lbl_telemetry.setStyleSheet(
            "color: #a1a1aa; font-family: Consolas, monospace; font-size: 11.5px;"
        )
        layout.addWidget(self.lbl_telemetry, 1)

        self.lbl_vcam_badge = QLabel("SANAL KAMERA KAPALI")
        self.lbl_vcam_badge.setStyleSheet(
            "background-color: #18181b; color: #71717a; border: 1px solid #27272a; "
            "border-radius: 5px; padding: 4px 10px; font-weight: 600; font-size: 10.5px;"
        )
        layout.addWidget(self.lbl_vcam_badge)

        self.btn_minimize_tray = QPushButton("Arka Plana Al")
        self.btn_minimize_tray.setToolTip("Pencereyi sistem tepsisine küçültür, sanal kamera çalışmaya devam eder.")
        self.btn_minimize_tray.clicked.connect(self.hide_to_tray)
        layout.addWidget(self.btn_minimize_tray)

        return bar

    # --- Tab 1: Kamera (Connection, Lens/Res/FPS, Virtual Camera) ---

    def _build_camera_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 6, 0)
        layout.setSpacing(10)

        # Card 1: Connection
        c_conn, l_conn = _make_card("Bağlantı")

        mode_row = QHBoxLayout()
        mode_row.setSpacing(6)
        self.btn_mode_usb = QPushButton("USB (ADB)")
        self.btn_mode_usb.setObjectName("SegBtn")
        self.btn_mode_usb.setCheckable(True)
        self.btn_mode_usb.setChecked(True)

        self.btn_mode_wifi = QPushButton("Wi-Fi (IP)")
        self.btn_mode_wifi.setObjectName("SegBtn")
        self.btn_mode_wifi.setCheckable(True)

        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)
        self.mode_group.addButton(self.btn_mode_usb, 0)
        self.mode_group.addButton(self.btn_mode_wifi, 1)
        self.mode_group.idClicked.connect(self._on_mode_changed)

        mode_row.addWidget(self.btn_mode_usb)
        mode_row.addWidget(self.btn_mode_wifi)
        l_conn.addLayout(mode_row)

        self.usb_panel = QWidget()
        usb_l = QVBoxLayout(self.usb_panel)
        usb_l.setContentsMargins(0, 0, 0, 0)
        usb_l.setSpacing(7)

        dev_row = QHBoxLayout()
        dev_row.setSpacing(6)
        self.combo_adb = QComboBox()
        self.btn_refresh_adb = QPushButton("Yenile")
        self.btn_refresh_adb.setFixedWidth(68)
        self.btn_refresh_adb.clicked.connect(self._refresh_adb_devices)
        dev_row.addWidget(self.combo_adb, 1)
        dev_row.addWidget(self.btn_refresh_adb)
        usb_l.addLayout(dev_row)

        self.chk_auto_launch = QCheckBox("Telefonda uygulamayı otomatik aç")
        self.chk_auto_launch.setChecked(True)
        usb_l.addWidget(self.chk_auto_launch)
        l_conn.addWidget(self.usb_panel)

        self.wifi_panel = QWidget()
        wifi_l = QHBoxLayout(self.wifi_panel)
        wifi_l.setContentsMargins(0, 0, 0, 0)
        wifi_l.setSpacing(6)
        self.edit_wifi_ip = QLineEdit()
        self.edit_wifi_ip.setPlaceholderText("192.168.1.50")
        self.spin_port = QSpinBox()
        self.spin_port.setRange(1024, 65535)
        self.spin_port.setValue(adb_helper.DEFAULT_PORT)
        self.spin_port.setFixedWidth(82)
        wifi_l.addWidget(self.edit_wifi_ip, 1)
        wifi_l.addWidget(self.spin_port)
        self.wifi_panel.setVisible(False)
        l_conn.addWidget(self.wifi_panel)

        conn_btn_row = QHBoxLayout()
        conn_btn_row.setSpacing(6)
        self.btn_connect = QPushButton("Bağlan")
        self.btn_connect.setObjectName("PrimaryBtn")
        self.btn_connect.setMinimumHeight(36)
        self.btn_connect.clicked.connect(self._on_connect_clicked)

        self.btn_install_apk = QPushButton("APK Kur")
        self.btn_install_apk.setToolTip("Bağlı Android telefona LensBridge APK'sını USB üzerinden kurar.")
        self.btn_install_apk.setMinimumHeight(36)
        self.btn_install_apk.setFixedWidth(84)
        self.btn_install_apk.clicked.connect(self._on_install_apk_clicked)

        conn_btn_row.addWidget(self.btn_connect, 1)
        conn_btn_row.addWidget(self.btn_install_apk)
        l_conn.addLayout(conn_btn_row)
        layout.addWidget(c_conn)

        # Card 2: Camera, Resolution, FPS
        c_cam, l_cam = _make_card("Kamera & Yayın")

        l_cam.addWidget(self._field_label("Kamera (Lens)"))
        self.combo_camera = QComboBox()
        self.combo_camera.currentIndexChanged.connect(self._on_camera_changed)
        l_cam.addWidget(self.combo_camera)

        l_cam.addWidget(self._field_label("Çözünürlük"))
        self.combo_resolution = QComboBox()
        self.combo_resolution.currentIndexChanged.connect(self._on_resolution_changed)
        l_cam.addWidget(self.combo_resolution)

        fps_bit = QHBoxLayout()
        fps_bit.setSpacing(8)
        fc = QVBoxLayout()
        fc.setSpacing(4)
        fc.addWidget(self._field_label("FPS"))
        self.combo_fps = QComboBox()
        self.combo_fps.currentIndexChanged.connect(self._on_fps_changed)
        fc.addWidget(self.combo_fps)

        bc = QVBoxLayout()
        bc.setSpacing(4)
        bc.addWidget(self._field_label("Bit Hızı"))
        self.combo_bitrate = QComboBox()
        for label, bps in BITRATE_OPTIONS:
            self.combo_bitrate.addItem(label, bps)
        self.combo_bitrate.setCurrentIndex(2)
        self.combo_bitrate.currentIndexChanged.connect(self._on_bitrate_changed)
        bc.addWidget(self.combo_bitrate)

        fps_bit.addLayout(fc, 4)
        fps_bit.addLayout(bc, 6)
        l_cam.addLayout(fps_bit)

        act_row = QHBoxLayout()
        act_row.setSpacing(6)
        self.btn_apply_stream = QPushButton("Yayını Uygula")
        self.btn_apply_stream.setObjectName("PrimaryBtn")
        self.btn_apply_stream.clicked.connect(self._apply_stream_settings)
        self.btn_stop_stream = QPushButton("Durdur")
        self.btn_stop_stream.setFixedWidth(84)
        self.btn_stop_stream.clicked.connect(self._on_stop_stream)
        act_row.addWidget(self.btn_apply_stream, 1)
        act_row.addWidget(self.btn_stop_stream)
        l_cam.addLayout(act_row)
        layout.addWidget(c_cam)

        # Card 3: Virtual Camera Output
        c_vc, l_vc = _make_card("Sanal Kamera Çıkışı")

        self.btn_vcam = QPushButton("Sanal Kamerayı Başlat")
        self.btn_vcam.setObjectName("PrimaryBtn")
        self.btn_vcam.setMinimumHeight(36)
        self.btn_vcam.clicked.connect(self._on_toggle_vcam)
        l_vc.addWidget(self.btn_vcam)

        self.btn_test_camera = QPushButton("Windows Kamera ile Test Et")
        self.btn_test_camera.clicked.connect(self._on_open_windows_camera)
        l_vc.addWidget(self.btn_test_camera)

        if self._vcam.native_available:
            hint = (
                f"Diğer uygulamalarda (Zoom, Discord, WhatsApp, Teams, OBS, Meet, Chrome, Windows Kamera) "
                f"kamera olarak \"{VCAM_FRIENDLY_NAME}\" seçin."
            )
        elif self._vcam.obs_available:
            hint = "Diğer uygulamalarda kamera olarak \"OBS Virtual Camera\" seçin."
        else:
            hint = "Sanal kamera sürücüsü kayıtlı değil. Kurulumu yönetici olarak çalıştırın."
            self.btn_vcam.setEnabled(False)

        self.lbl_vcam_hint = QLabel(hint)
        self.lbl_vcam_hint.setObjectName("HintLabel")
        self.lbl_vcam_hint.setWordWrap(True)
        l_vc.addWidget(self.lbl_vcam_hint)
        layout.addWidget(c_vc)

        layout.addStretch(1)
        return page

    # --- Tab 2: Görüntü (Geometry, Lens, Real-Time Color/Tone FX) ---

    def _build_image_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 6, 0)
        layout.setSpacing(10)

        # Card 1: Optics & Geometry
        c_geo, l_geo = _make_card("Yön & Optik Kontrol")

        l_geo.addWidget(self._field_label("Döndürme"))
        rot_row = QHBoxLayout()
        rot_row.setSpacing(6)
        self.rot_group = QButtonGroup(self)
        self.rot_group.setExclusive(True)
        for deg in (0, 90, 180, 270):
            btn = QPushButton(f"{deg}°")
            btn.setObjectName("SegBtn")
            btn.setCheckable(True)
            if deg == 0:
                btn.setChecked(True)
            self.rot_group.addButton(btn, deg)
            rot_row.addWidget(btn)
        self.rot_group.idClicked.connect(self._on_rotation_changed)
        l_geo.addLayout(rot_row)

        self.chk_mirror = QCheckBox("Yatay Çevir (Ayna Modu)")
        self.chk_mirror.toggled.connect(self._on_mirror_toggled)
        l_geo.addWidget(self.chk_mirror)

        zoom_hdr = QHBoxLayout()
        zoom_hdr.addWidget(self._field_label("Zoom"))
        zoom_hdr.addStretch(1)
        self.lbl_zoom_val = QLabel("1.0x")
        self.lbl_zoom_val.setObjectName("MonoVal")
        zoom_hdr.addWidget(self.lbl_zoom_val)
        l_geo.addLayout(zoom_hdr)

        self.slider_zoom = QSlider(Qt.Horizontal)
        self.slider_zoom.setRange(100, 500)
        self.slider_zoom.setValue(100)
        self.slider_zoom.setEnabled(False)
        self.slider_zoom.valueChanged.connect(self._on_zoom_slider_changed)
        l_geo.addWidget(self.slider_zoom)

        lens_row = QHBoxLayout()
        lens_row.setSpacing(6)
        self.btn_torch = QPushButton("Flaş: Kapalı")
        self.btn_torch.setEnabled(False)
        self.btn_torch.clicked.connect(self._on_toggle_torch)
        self.btn_af = QPushButton("Odakla (AF)")
        self.btn_af.setEnabled(False)
        self.btn_af.clicked.connect(self._on_trigger_af)
        lens_row.addWidget(self.btn_torch, 1)
        lens_row.addWidget(self.btn_af, 1)
        l_geo.addLayout(lens_row)
        layout.addWidget(c_geo)

        # Card 2: Color & Tone (Image Processing)
        c_fx, l_fx = _make_card("Görüntü İşleme (Renk & Ton)")

        self.slider_brightness, self.lbl_brightness = self._add_fx_slider(
            l_fx, "Parlaklık", -100, 100, 0, lambda v: f"{v:+d}"
        )
        self.slider_contrast, self.lbl_contrast = self._add_fx_slider(
            l_fx, "Kontrast", 50, 200, 100, lambda v: f"{v / 100.0:.2f}x"
        )
        self.slider_saturation, self.lbl_saturation = self._add_fx_slider(
            l_fx, "Doygunluk", 0, 200, 100, lambda v: f"{v}%"
        )
        self.slider_gamma, self.lbl_gamma = self._add_fx_slider(
            l_fx, "Gama / Pozlama", 40, 220, 100, lambda v: f"{v / 100.0:.2f}"
        )
        self.slider_sharpness, self.lbl_sharpness = self._add_fx_slider(
            l_fx, "Keskinlik", 0, 100, 0, lambda v: f"{v}%"
        )
        self.slider_temp, self.lbl_temp = self._add_fx_slider(
            l_fx, "Renk Sıcaklığı", -50, 50, 0, lambda v: f"{v:+d}"
        )

        self.btn_reset_fx = QPushButton("Renk & Ton Ayarlarını Sıfırla")
        self.btn_reset_fx.clicked.connect(self._reset_fx_sliders)
        l_fx.addWidget(self.btn_reset_fx)

        layout.addWidget(c_fx)
        layout.addStretch(1)
        return page

    def _add_fx_slider(self, parent_layout: QVBoxLayout, label: str, lo: int, hi: int, default: int, fmt):
        hdr = QHBoxLayout()
        hdr.addWidget(self._field_label(label))
        hdr.addStretch(1)
        val_lbl = QLabel(fmt(default))
        val_lbl.setObjectName("MonoVal")
        hdr.addWidget(val_lbl)
        parent_layout.addLayout(hdr)

        slider = QSlider(Qt.Horizontal)
        slider.setRange(lo, hi)
        slider.setValue(default)

        def on_changed(v: int) -> None:
            val_lbl.setText(fmt(v))
            self._push_fx_adjustments()

        slider.valueChanged.connect(on_changed)
        parent_layout.addWidget(slider)
        return slider, val_lbl

    # --- Tab 3: Sistem (Background, Tray, Autostart, Diagnostics) ---

    def _build_system_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 6, 0)
        layout.setSpacing(10)

        c_bg, l_bg = _make_card("Arka Plan & Sistem Tepsisi")

        self.chk_close_to_tray = QCheckBox("Kapatınca sistem tepsisine küçült (arka planda çalış)")
        self.chk_close_to_tray.setChecked(True)
        self.chk_close_to_tray.toggled.connect(lambda _: self._save_settings())
        l_bg.addWidget(self.chk_close_to_tray)

        self.chk_min_to_tray = QCheckBox("Simge durumuna küçültülünce tepsiye gizle")
        self.chk_min_to_tray.setChecked(False)
        self.chk_min_to_tray.toggled.connect(lambda _: self._save_settings())
        l_bg.addWidget(self.chk_min_to_tray)

        self.chk_start_minimized = QCheckBox("Sistem tepsisinde küçültülmüş başlat")
        self.chk_start_minimized.setChecked(False)
        self.chk_start_minimized.toggled.connect(lambda _: self._save_settings())
        l_bg.addWidget(self.chk_start_minimized)

        self.chk_autostart = QCheckBox("Windows açılışında otomatik başlat")
        self.chk_autostart.setChecked(paths.is_autostart_enabled())
        self.chk_autostart.toggled.connect(self._on_autostart_toggled)
        l_bg.addWidget(self.chk_autostart)

        layout.addWidget(c_bg)

        c_auto, l_auto = _make_card("Otomasyon & Çıkış")

        self.chk_auto_vcam = QCheckBox("Bağlanınca sanal kamerayı otomatik başlat")
        self.chk_auto_vcam.setChecked(True)
        self.chk_auto_vcam.toggled.connect(lambda _: self._save_settings())
        l_auto.addWidget(self.chk_auto_vcam)

        self.chk_auto_reconnect = QCheckBox("Bağlantı koparsa otomatik yeniden bağlan")
        self.chk_auto_reconnect.setChecked(True)
        self.chk_auto_reconnect.toggled.connect(lambda _: self._save_settings())
        l_auto.addWidget(self.chk_auto_reconnect)

        self.chk_obs_mirror = QCheckBox("Ayrıca \"OBS Virtual Camera\" çıkışına yansıt")
        self.chk_obs_mirror.setChecked(False)
        self.chk_obs_mirror.setVisible(self._vcam.native_available and self._vcam.obs_available)
        self.chk_obs_mirror.toggled.connect(self._on_obs_mirror_toggled)
        l_auto.addWidget(self.chk_obs_mirror)

        layout.addWidget(c_auto)

        c_diag, l_diag = _make_card("Sistem Durumu")

        drv_status = "Kurulu (Windows 11 MF)" if self._vcam.native_available else "Eksik"
        adb_status = "Dahili (Gömülü)" if adb_helper.is_using_bundled_adb() else (
            "Sistem PATH" if adb_helper.find_adb() else "Bulunamadı"
        )
        apk_status = "Dahili APK Hazır" if paths.bundled_apk_path() else "Harici"

        for k, v in (
            ("Sanal Kamera Sürücüsü", drv_status),
            ("ADB Motoru", adb_status),
            ("Android APK Paketi", apk_status),
            ("Sürüm", f"{APP_NAME} v{APP_VERSION}"),
        ):
            row = QHBoxLayout()
            lk = QLabel(k)
            lk.setObjectName("HintLabel")
            lv = QLabel(v)
            lv.setObjectName("MonoVal")
            row.addWidget(lk)
            row.addStretch(1)
            row.addWidget(lv)
            l_diag.addLayout(row)

        btn_open_cfg = QPushButton("Ayarlar Klasörünü Aç")
        btn_open_cfg.clicked.connect(lambda: os.startfile(str(paths.config_dir())))
        l_diag.addWidget(btn_open_cfg)

        btn_quit_all = QPushButton("Uygulamadan Tamamen Çık")
        btn_quit_all.setObjectName("SubtleDangerBtn")
        btn_quit_all.clicked.connect(self.quit_application)
        l_diag.addWidget(btn_quit_all)

        layout.addWidget(c_diag)
        layout.addStretch(1)
        return page

    @staticmethod
    def _field_label(text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setObjectName("FieldLabel")
        return lbl

    # --- System Tray & Background Execution ---

    def _setup_tray(self) -> None:
        self._tray = QSystemTrayIcon(self)
        self._update_tray_icon(live=False)
        self._tray.setToolTip(f"{APP_NAME} — Hazır")
        self._tray.activated.connect(self._on_tray_activated)

        menu = QMenu()
        self.act_tray_status = QAction("Durum: Bağlı Değil", self)
        self.act_tray_status.setEnabled(False)
        menu.addAction(self.act_tray_status)
        menu.addSeparator()

        act_show = QAction(f"{APP_NAME}'i Göster", self)
        act_show.triggered.connect(self.restore_from_tray)
        menu.addAction(act_show)

        self.act_tray_vcam = QAction("Sanal Kamerayı Başlat", self)
        self.act_tray_vcam.triggered.connect(self._on_toggle_vcam)
        menu.addAction(self.act_tray_vcam)

        self.act_tray_conn = QAction("Bağlan", self)
        self.act_tray_conn.triggered.connect(self._on_connect_clicked)
        menu.addAction(self.act_tray_conn)

        menu.addSeparator()
        act_quit = QAction("Tamamen Çık", self)
        act_quit.triggered.connect(self.quit_application)
        menu.addAction(act_quit)

        self._tray.setContextMenu(menu)
        self._tray.show()

    def _update_tray_icon(self, live: bool) -> None:
        fname = "tray_live.png" if live else "tray_idle.png"
        p = paths.asset_path(fname)
        if not p.is_file():
            p = paths.asset_path("lensbridge.ico")
        if p.is_file():
            self._tray.setIcon(QIcon(str(p)))

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            if self.isVisible() and not self.isMinimized():
                self.activateWindow()
                self.raise_()
            else:
                self.restore_from_tray()

    def hide_to_tray(self) -> None:
        self._client.set_preview_active(False)
        self.hide()
        if not self._tray_hint_shown and self._tray.isVisible():
            self._tray_hint_shown = True
            self._tray.showMessage(
                APP_NAME,
                "Arka planda çalışıyor. Sanal kamera aktif kalır; geri açmak için simgeye tıklayın.",
                QSystemTrayIcon.NoIcon,
                2500,
            )

    def restore_from_tray(self) -> None:
        self.showNormal()
        self.activateWindow()
        self.raise_()
        self._client.set_preview_active(True)

    def changeEvent(self, event) -> None:
        if event.type() == QEvent.WindowStateChange:
            if self.isMinimized():
                self._client.set_preview_active(False)
                if self.chk_min_to_tray.isChecked():
                    QTimer.singleShot(0, self.hide_to_tray)
            else:
                self._client.set_preview_active(True)
        super().changeEvent(event)

    def quit_application(self) -> None:
        self._quitting = True
        self._reconnect_timer.stop()
        self._save_settings()
        try:
            if self._client.is_connected:
                self._client.stop_stream()
        except Exception:
            pass
        self._client.disconnect(notify=False, keep_vcam=False)
        self._vcam.stop()
        self._tray.hide()
        QApplication.quit()

    def closeEvent(self, event) -> None:
        if not self._quitting and self.chk_close_to_tray.isChecked():
            event.ignore()
            self.hide_to_tray()
            return
        self._quitting = True
        self._reconnect_timer.stop()
        self._save_settings()
        try:
            if self._client.is_connected:
                self._client.stop_stream()
        except Exception:
            pass
        self._client.disconnect(notify=False, keep_vcam=False)
        self._vcam.stop()
        self._tray.hide()
        super().closeEvent(event)

    # --- Settings Persistence ---

    def _load_settings(self) -> dict:
        sp = paths.settings_path()
        try:
            if sp.is_file():
                return json.loads(sp.read_text(encoding="utf-8"))
        except Exception:
            pass
        return {}

    def _save_settings(self) -> None:
        data = {
            "mode": "wifi" if self.btn_mode_wifi.isChecked() else "usb",
            "wifi_ip": self.edit_wifi_ip.text().strip(),
            "port": self.spin_port.value(),
            "auto_launch": self.chk_auto_launch.isChecked(),
            "auto_vcam": self.chk_auto_vcam.isChecked(),
            "auto_reconnect": self.chk_auto_reconnect.isChecked(),
            "close_to_tray": self.chk_close_to_tray.isChecked(),
            "min_to_tray": self.chk_min_to_tray.isChecked(),
            "start_minimized": self.chk_start_minimized.isChecked(),
            "obs_mirror": self.chk_obs_mirror.isChecked(),
            "rotation": self.rot_group.checkedId(),
            "mirror": self.chk_mirror.isChecked(),
            "bitrate_idx": self.combo_bitrate.currentIndex(),
            "fx": self._current_adjustments().to_dict(),
        }
        try:
            paths.settings_path().write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception:
            pass

    def _apply_saved_settings(self) -> None:
        s = self._settings
        if s.get("mode") == "wifi":
            self.btn_mode_wifi.setChecked(True)
            self._on_mode_changed(1)
        if s.get("wifi_ip"):
            self.edit_wifi_ip.setText(str(s["wifi_ip"]))
        if s.get("port"):
            self.spin_port.setValue(int(s["port"]))
        for key, chk in (
            ("auto_launch", self.chk_auto_launch),
            ("auto_vcam", self.chk_auto_vcam),
            ("auto_reconnect", self.chk_auto_reconnect),
            ("close_to_tray", self.chk_close_to_tray),
            ("min_to_tray", self.chk_min_to_tray),
            ("start_minimized", self.chk_start_minimized),
            ("obs_mirror", self.chk_obs_mirror),
        ):
            if key in s:
                chk.setChecked(bool(s[key]))
        self._vcam.set_obs_mirror(self.chk_obs_mirror.isChecked())

        rot = int(s.get("rotation", 0))
        if btn := self.rot_group.button(rot):
            btn.setChecked(True)
            self._client.set_rotation(rot)
        mirror = bool(s.get("mirror", False))
        self.chk_mirror.setChecked(mirror)
        self._client.set_mirror(mirror)
        b_idx = int(s.get("bitrate_idx", 2))
        if 0 <= b_idx < self.combo_bitrate.count():
            self.combo_bitrate.setCurrentIndex(b_idx)

        fx = ImageAdjustments.from_dict(s.get("fx"))
        self._set_fx_sliders(fx)

    # --- Image FX Sliders ---

    def _current_adjustments(self) -> ImageAdjustments:
        return ImageAdjustments(
            brightness=self.slider_brightness.value(),
            contrast=self.slider_contrast.value() / 100.0,
            saturation=self.slider_saturation.value() / 100.0,
            gamma=self.slider_gamma.value() / 100.0,
            sharpness=self.slider_sharpness.value(),
            temperature=self.slider_temp.value(),
        )

    def _set_fx_sliders(self, fx: ImageAdjustments) -> None:
        self.slider_brightness.setValue(fx.brightness)
        self.slider_contrast.setValue(int(round(fx.contrast * 100)))
        self.slider_saturation.setValue(int(round(fx.saturation * 100)))
        self.slider_gamma.setValue(int(round(fx.gamma * 100)))
        self.slider_sharpness.setValue(fx.sharpness)
        self.slider_temp.setValue(fx.temperature)
        self._push_fx_adjustments()

    def _reset_fx_sliders(self) -> None:
        self._set_fx_sliders(ImageAdjustments())
        self._save_settings()

    def _push_fx_adjustments(self) -> None:
        adj = self._current_adjustments()
        self._client.set_adjustments(adj)
        self.lbl_fx_indicator.setText("" if adj.is_neutral else "Renk & Ton İşleme Aktif")

    # --- Connection, Auto-Reconnect & APK Install ---

    def _on_mode_changed(self, mode_id: int) -> None:
        is_usb = mode_id == 0
        self.usb_panel.setVisible(is_usb)
        self.wifi_panel.setVisible(not is_usb)

    def _refresh_adb_devices(self) -> None:
        self.combo_adb.clear()
        try:
            devices = adb_helper.list_devices()
        except Exception as exc:
            self._adb_devices = []
            self.combo_adb.addItem(f"ADB hatası: {exc}", None)
            return

        self._adb_devices = devices
        if not devices:
            self.combo_adb.addItem("Bağlı USB cihaz bulunamadı", None)
        else:
            for d in devices:
                self.combo_adb.addItem(d.display_name, d.serial)

    def _on_install_apk_clicked(self) -> None:
        serial = self.combo_adb.currentData()
        if not serial:
            self._refresh_adb_devices()
            serial = self.combo_adb.currentData()
        if not serial:
            QMessageBox.warning(
                self,
                "Cihaz Bulunamadı",
                "ADB üzerinden bağlı bir Android telefon bulunamadı. USB Hata Ayıklama açık olmalıdır.",
            )
            return

        apk = paths.bundled_apk_path()
        if apk is None:
            chosen, _ = QFileDialog.getOpenFileName(
                self, "LensBridge APK Seç", str(paths.app_dir()), "Android Paketi (*.apk)"
            )
            if not chosen:
                return
            apk = chosen

        self.btn_install_apk.setEnabled(False)
        self.btn_install_apk.setText("Kuruluyor")

        def worker() -> None:
            try:
                adb_helper.install_apk(serial, apk)
                self._bridge.apk_install_done.emit(
                    True,
                    "LensBridge APK telefona kuruldu ve açıldı. Telefondan kamera iznini onaylayıp 'Bağlan'a tıklayın.",
                )
            except Exception as exc:
                self._bridge.apk_install_done.emit(False, str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _on_apk_install_done(self, ok: bool, msg: str) -> None:
        self.btn_install_apk.setEnabled(True)
        self.btn_install_apk.setText("APK Kur")
        if ok:
            QMessageBox.information(self, "Kurulum Tamamlandı", msg)
        else:
            QMessageBox.warning(self, "APK Kurulum Hatası", msg)

    def _on_connect_clicked(self) -> None:
        self._reconnect_timer.stop()
        if self._client.is_connected or self._connecting:
            self._user_disconnected = True
            self._connecting = False
            self._client.disconnect(notify=True, reason="Bağlantı kullanıcı tarafından kesildi.", keep_vcam=False)
            return

        self._user_disconnected = False
        self._initiate_connection(silent=False)

    def _initiate_connection(self, silent: bool = False) -> None:
        is_usb = self.btn_mode_usb.isChecked()
        port = self.spin_port.value() if not is_usb else adb_helper.DEFAULT_PORT

        if is_usb:
            serial = self.combo_adb.currentData()
            if not serial:
                self._refresh_adb_devices()
                serial = self.combo_adb.currentData()
            if not serial:
                if not silent:
                    QMessageBox.warning(
                        self,
                        "Telefon Bulunamadı",
                        "ADB üzerinden bağlı bir Android cihaz bulunamadı.\n"
                        "USB kablosunu ve USB Hata Ayıklama ayarını kontrol edin.",
                    )
                elif self.chk_auto_reconnect.isChecked() and not self._user_disconnected:
                    self._reconnect_timer.start()
                return
            self._start_connect_thread("usb", serial, "127.0.0.1", port, self.chk_auto_launch.isChecked())
        else:
            ip = self.edit_wifi_ip.text().strip()
            if not ip:
                if not silent:
                    QMessageBox.warning(self, "IP Adresi Eksik", "Telefondaki Wi-Fi IP adresini girin.")
                return
            self._start_connect_thread("wifi", None, ip, port, False)

    def _attempt_auto_reconnect(self) -> None:
        if self._quitting or self._user_disconnected or self._client.is_connected or self._connecting:
            return
        self._initiate_connection(silent=True)

    def _start_connect_thread(
        self, mode: str, serial: str | None, host: str, port: int, auto_launch: bool
    ) -> None:
        self._connecting = True
        self.btn_connect.setText("Bağlanıyor...")
        self.btn_connect.setEnabled(False)
        self.preview.clear_frame("Bağlanıyor...", "Cihaz sunucusu ile bağlantı kuruluyor...")

        def worker() -> None:
            try:
                if mode == "usb" and serial:
                    adb_helper.setup_forward(serial, port, adb_helper.DEFAULT_PORT)
                    if auto_launch:
                        adb_helper.launch_phone_app(serial)

                last_err: Exception | None = None
                attempts = 6 if (mode == "usb" and auto_launch) else 2
                for _ in range(attempts):
                    if not self._connecting:
                        return
                    try:
                        self._client.connect(host, port, timeout=3.0)
                        return
                    except Exception as exc:
                        last_err = exc
                        time.sleep(0.7)
                raise last_err or ConnectionError("Bağlantı kurulamadı")
            except Exception as exc:
                self._bridge.connect_failed.emit(str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _on_connect_failed(self, err: str) -> None:
        self._connecting = False
        self.btn_connect.setEnabled(True)
        self.btn_connect.setText("Bağlan")
        self.btn_connect.setObjectName("PrimaryBtn")
        self._repolish(self.btn_connect)
        self.preview.clear_frame(
            "Bağlantı Kurulamadı",
            f"{err}\n\nTelefonda {APP_NAME} uygulamasının açık ve izinlerin verilmiş olduğundan emin olun.",
        )
        if not self._user_disconnected and self.chk_auto_reconnect.isChecked():
            self._reconnect_timer.start()

    def _on_connected(self) -> None:
        self._connecting = False
        self._reconnect_timer.stop()
        self.btn_connect.setEnabled(True)
        self.btn_connect.setText("Bağlantıyı Kes")
        self.btn_connect.setObjectName("SubtleDangerBtn")
        self._repolish(self.btn_connect)
        self.act_tray_conn.setText("Bağlantıyı Kes")
        self.lbl_conn_badge.setText("● BAĞLI")
        self.lbl_conn_badge.setStyleSheet("color: #e4e4e7; font-weight: 600; font-size: 11.5px;")
        self.preview.clear_frame("Cihaz Bağlandı", "Kamera yetenekleri alınıyor...")
        self._save_settings()

    def _on_disconnected(self, reason: str) -> None:
        self._connecting = False
        self._streaming = False
        if self._user_disconnected:
            self._set_vcam_ui_state(False)
        self._set_camera_controls_enabled(False)
        self.btn_connect.setEnabled(True)
        self.btn_connect.setText("Bağlan")
        self.btn_connect.setObjectName("PrimaryBtn")
        self._repolish(self.btn_connect)
        self.act_tray_conn.setText("Bağlan")
        self.act_tray_status.setText("Durum: Bağlı Değil")
        self._tray.setToolTip(f"{APP_NAME} — Bağlı Değil")
        self._update_tray_icon(live=False)
        self.lbl_conn_badge.setText("● BAĞLI DEĞİL")
        self.lbl_conn_badge.setStyleSheet("color: #71717a; font-weight: 600; font-size: 11.5px;")
        self.lbl_telemetry.setText("—   ·   — FPS   ·   — Mbps")
        self.preview.clear_frame("Bağlantı Kesildi", reason or "Yeniden bağlanmak için 'Bağlan'a tıklayın.")

        if not self._quitting and not self._user_disconnected and self.chk_auto_reconnect.isChecked():
            self._reconnect_timer.start()

    # --- Phone Events & Dynamic Camera/Res/FPS ---

    def _on_event(self, event: dict) -> None:
        ev = event.get("event")
        if ev == "capabilities":
            self._handle_capabilities(event)
        elif ev == "stream_started":
            self._streaming = True
            self._update_tray_icon(live=True)
            self._sync_stream_started(event)
        elif ev == "stream_stopped":
            self._streaming = False
            self._update_tray_icon(live=False)
            self.preview.clear_frame("Yayın Durduruldu", "Devam etmek için 'Yayını Uygula' butonuna tıklayın.")
        elif ev == "torch_changed":
            self._torch_on = bool(event.get("enabled", False))
            self.btn_torch.setText("Flaş: Açık" if self._torch_on else "Flaş: Kapalı")
        elif ev == "vcam_error":
            self._set_vcam_ui_state(False)
            QMessageBox.warning(self, "Sanal Kamera Hatası", str(event.get("message", "Bilinmeyen hata")))
        elif ev == "error":
            QMessageBox.warning(self, "Kamera Hatası", str(event.get("message", "Bilinmeyen hata")))

    def _handle_capabilities(self, data: dict) -> None:
        self._device_model = str(data.get("deviceModel", "Android"))
        wifi_ip = str(data.get("wifiIp", ""))
        if wifi_ip and not self.edit_wifi_ip.text().strip():
            self.edit_wifi_ip.setText(wifi_ip)

        self.lbl_conn_badge.setText(f"● {self._device_model}")
        self._cameras = list(data.get("cameras", []))

        self._populating_ui = True
        try:
            self.combo_camera.clear()
            for cam in self._cameras:
                self.combo_camera.addItem(cam.get("label", f"Kamera {cam.get('id')}"), cam.get("id"))
            if self._cameras:
                self.combo_camera.setCurrentIndex(0)
                self._populate_resolutions_for_camera(0, prefer_size=(1920, 1080), prefer_fps=30)
        finally:
            self._populating_ui = False

        self._set_camera_controls_enabled(bool(self._cameras))

        if self._cameras:
            if self.chk_auto_vcam.isChecked() and self._vcam_driver_ok and not self._vcam_active:
                self._enable_vcam()
            self._apply_stream_settings()

    def _populate_resolutions_for_camera(
        self, cam_idx: int, prefer_size: tuple[int, int] | None = None, prefer_fps: int | None = None
    ) -> None:
        self.combo_resolution.clear()
        self.combo_fps.clear()
        if not (0 <= cam_idx < len(self._cameras)):
            return

        cam = self._cameras[cam_idx]
        resolutions = cam.get("resolutions", [])
        best_res_idx = 0

        for idx, res in enumerate(resolutions):
            w, h = int(res["width"]), int(res["height"])
            self.combo_resolution.addItem(res.get("label", f"{w}x{h}"), (w, h))
            if prefer_size and (w, h) == prefer_size:
                best_res_idx = idx

        if not prefer_size or (
            resolutions
            and (int(resolutions[best_res_idx]["width"]), int(resolutions[best_res_idx]["height"])) != prefer_size
        ):
            for target in ((1920, 1080), (1280, 720)):
                for idx, res in enumerate(resolutions):
                    if (int(res["width"]), int(res["height"])) == target:
                        best_res_idx = idx
                        break
                else:
                    continue
                break

        if resolutions:
            self.combo_resolution.setCurrentIndex(best_res_idx)
            self._populate_fps_for_resolution(cam_idx, best_res_idx, prefer_fps=prefer_fps)

        min_z = float(cam.get("minZoom", 1.0))
        max_z = float(cam.get("maxZoom", 1.0))
        self.slider_zoom.blockSignals(True)
        self.slider_zoom.setRange(int(round(min_z * 100)), max(int(round(min_z * 100)) + 1, int(round(max_z * 100))))
        self.slider_zoom.setValue(int(round(max(min_z, 1.0) * 100)))
        self.slider_zoom.setEnabled(max_z > min_z + 0.05)
        self.lbl_zoom_val.setText(f"{self.slider_zoom.value() / 100.0:.1f}x")
        self.slider_zoom.blockSignals(False)

        self.btn_torch.setEnabled(bool(cam.get("hasFlash", False)))
        self._torch_on = False
        self.btn_torch.setText("Flaş: Kapalı")
        self.btn_af.setEnabled(True)

    def _populate_fps_for_resolution(self, cam_idx: int, res_idx: int, prefer_fps: int | None = None) -> None:
        self.combo_fps.clear()
        if not (0 <= cam_idx < len(self._cameras)):
            return
        resolutions = self._cameras[cam_idx].get("resolutions", [])
        if not (0 <= res_idx < len(resolutions)):
            return

        fps_list = [int(x) for x in resolutions[res_idx].get("fps", [30])]
        best_idx = 0
        for idx, fps in enumerate(fps_list):
            self.combo_fps.addItem(f"{fps} FPS", fps)
            if prefer_fps is not None and fps == prefer_fps:
                best_idx = idx

        if prefer_fps is None or (fps_list and fps_list[best_idx] != prefer_fps):
            if 30 in fps_list:
                best_idx = fps_list.index(30)
            elif fps_list:
                best_idx = len(fps_list) - 1

        if fps_list:
            self.combo_fps.setCurrentIndex(best_idx)

    def _on_camera_changed(self, cam_idx: int) -> None:
        if self._populating_ui or cam_idx < 0:
            return
        cur_size = self.combo_resolution.currentData()
        cur_fps = self.combo_fps.currentData()
        self._populating_ui = True
        try:
            self._populate_resolutions_for_camera(cam_idx, prefer_size=cur_size, prefer_fps=cur_fps)
        finally:
            self._populating_ui = False
        if self._client.is_connected:
            self._apply_stream_settings()

    def _on_resolution_changed(self, res_idx: int) -> None:
        if self._populating_ui or res_idx < 0:
            return
        cam_idx = self.combo_camera.currentIndex()
        cur_fps = self.combo_fps.currentData()
        self._populating_ui = True
        try:
            self._populate_fps_for_resolution(cam_idx, res_idx, prefer_fps=cur_fps)
        finally:
            self._populating_ui = False
        if self._client.is_connected:
            self._apply_stream_settings()

    def _on_fps_changed(self, fps_idx: int) -> None:
        if self._populating_ui or fps_idx < 0:
            return
        if self._client.is_connected:
            self._apply_stream_settings()

    def _on_bitrate_changed(self, idx: int) -> None:
        if self._populating_ui or idx < 0:
            return
        bps = self.combo_bitrate.currentData()
        if bps and self._client.is_connected and self._streaming:
            self._client.set_bitrate(int(bps))

    def _apply_stream_settings(self) -> None:
        if not self._client.is_connected:
            return
        cam_id = self.combo_camera.currentData()
        size = self.combo_resolution.currentData()
        fps = self.combo_fps.currentData()
        bps = self.combo_bitrate.currentData() or 8_000_000
        if not cam_id or not size or not fps:
            return
        w, h = size
        self._client.start_stream(str(cam_id), int(w), int(h), int(fps), int(bps))

    def _on_stop_stream(self) -> None:
        if self._client.is_connected:
            self._client.stop_stream()

    def _sync_stream_started(self, event: dict) -> None:
        cam_id = str(event.get("cameraId", ""))
        w = int(event.get("width", 0))
        h = int(event.get("height", 0))
        fps = int(event.get("fps", 30))

        cam_idx = self.combo_camera.findData(cam_id)
        if cam_idx >= 0 and cam_idx != self.combo_camera.currentIndex():
            self._populating_ui = True
            try:
                self.combo_camera.setCurrentIndex(cam_idx)
                self._populate_resolutions_for_camera(cam_idx, prefer_size=(w, h), prefer_fps=fps)
            finally:
                self._populating_ui = False

    # --- Optics, System & Virtual Camera Controls ---

    def _on_rotation_changed(self, deg: int) -> None:
        self._client.set_rotation(deg)
        self._save_settings()

    def _on_mirror_toggled(self, checked: bool) -> None:
        self._client.set_mirror(checked)
        self._save_settings()

    def _on_zoom_slider_changed(self, val: int) -> None:
        self.lbl_zoom_val.setText(f"{val / 100.0:.1f}x")
        self._zoom_debounce.start()

    def _send_zoom_now(self) -> None:
        if self._client.is_connected and self._streaming:
            self._client.set_zoom(self.slider_zoom.value() / 100.0)

    def _on_toggle_torch(self) -> None:
        if not self._client.is_connected or not self._streaming:
            return
        self._torch_on = not self._torch_on
        self.btn_torch.setText("Flaş: Açık" if self._torch_on else "Flaş: Kapalı")
        self._client.set_torch(self._torch_on)

    def _on_trigger_af(self) -> None:
        if self._client.is_connected and self._streaming:
            self._client.trigger_af()

    def _on_obs_mirror_toggled(self, checked: bool) -> None:
        self._vcam.set_obs_mirror(checked)
        self._save_settings()

    def _on_autostart_toggled(self, checked: bool) -> None:
        paths.set_autostart_enabled(checked)

    def _on_open_windows_camera(self) -> None:
        if not self._vcam_active and self._vcam_driver_ok:
            self._enable_vcam()
        try:
            os.startfile("microsoft.windows.camera:")
        except Exception:
            subprocess.Popen(["cmd", "/c", "start", "", "microsoft.windows.camera:"])

    def _on_toggle_vcam(self) -> None:
        if self._vcam_active:
            self._disable_vcam()
        else:
            self._enable_vcam()

    def _enable_vcam(self) -> None:
        if not self._vcam_driver_ok:
            QMessageBox.warning(self, "Sürücü Eksik", "LensBridge sanal kamera sürücüsü kayıtlı değil.")
            return
        size = self.combo_resolution.currentData()
        fps = self.combo_fps.currentData() or 30
        w, h = size if size else (1920, 1080)
        ok, err = self._client.set_vcam_enabled(True, int(w), int(h), int(fps))
        if not ok:
            QMessageBox.warning(self, "Sanal Kamera Hatası", err)
            return
        self._set_vcam_ui_state(True)

    def _disable_vcam(self) -> None:
        self._client.set_vcam_enabled(False)
        self._set_vcam_ui_state(False)

    def _set_vcam_ui_state(self, active: bool) -> None:
        self._vcam_active = active
        if active:
            self.btn_vcam.setText("Sanal Kamerayı Durdur")
            self.btn_vcam.setObjectName("SubtleDangerBtn")
            self.act_tray_vcam.setText("Sanal Kamerayı Durdur")
            self.lbl_vcam_badge.setText(f"● {self._vcam.primary_name.upper()}")
            self.lbl_vcam_badge.setStyleSheet(
                "background-color: #1c1c20; color: #fafafa; border: 1px solid #52525b; "
                "border-radius: 5px; padding: 4px 10px; font-weight: 700; font-size: 10.5px;"
            )
        else:
            self.btn_vcam.setText("Sanal Kamerayı Başlat")
            self.btn_vcam.setObjectName("PrimaryBtn")
            self.act_tray_vcam.setText("Sanal Kamerayı Başlat")
            self.lbl_vcam_badge.setText("SANAL KAMERA KAPALI")
            self.lbl_vcam_badge.setStyleSheet(
                "background-color: #18181b; color: #71717a; border: 1px solid #27272a; "
                "border-radius: 5px; padding: 4px 10px; font-weight: 600; font-size: 10.5px;"
            )
        self._repolish(self.btn_vcam)

    # --- Preview & Telemetry ---

    def _on_frame(self, img: QImage) -> None:
        if self.isVisible() and not self.isMinimized():
            self.preview.set_frame(img)

    def _on_stats(self, stats: StreamStats) -> None:
        line = f"{stats.width}×{stats.height}   ·   {stats.fps:.1f} FPS   ·   {stats.mbps:.1f} Mbps   ·   {stats.rtt_ms:.0f} ms"
        self.lbl_telemetry.setText(line)
        self.act_tray_status.setText(f"Yayında: {stats.width}×{stats.height} @ {stats.fps:.0f} FPS")
        self._tray.setToolTip(f"{APP_NAME} — {stats.width}×{stats.height} · {stats.fps:.0f} FPS")
        if stats.vcam_active and not self._vcam_active:
            self._set_vcam_ui_state(True)

    def _set_camera_controls_enabled(self, enabled: bool) -> None:
        self.combo_camera.setEnabled(enabled)
        self.combo_resolution.setEnabled(enabled)
        self.combo_fps.setEnabled(enabled)
        self.combo_bitrate.setEnabled(enabled)
        self.btn_apply_stream.setEnabled(enabled)
        self.btn_stop_stream.setEnabled(enabled)
        if not enabled:
            self.slider_zoom.setEnabled(False)
            self.btn_torch.setEnabled(False)
            self.btn_af.setEnabled(False)

    @staticmethod
    def _repolish(widget: QWidget) -> None:
        widget.style().unpolish(widget)
        widget.style().polish(widget)
        widget.update()
