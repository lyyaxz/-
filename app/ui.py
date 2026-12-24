# -*- coding: utf-8 -*-
"""PySide6 主界面。"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

from PySide6.QtCore import Qt, QPointF, QProcess, QRectF, QSize, QThread, QTimer, Signal
from PySide6.QtGui import (
    QAction, QBrush, QColor, QFont, QIcon, QLinearGradient, QPainter,
    QPainterPath, QPen, QPixmap, QRadialGradient, QTextCursor,
)
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QComboBox, QDoubleSpinBox,
    QFileDialog, QFormLayout, QFrame, QGraphicsDropShadowEffect, QGridLayout,
    QGroupBox, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox,
    QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QSpinBox,
    QStackedWidget, QStyle, QSystemTrayIcon, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from . import APP_NAME, __version__
from . import core
from .icons import make_icon, make_pixmap
from .paths import ensure_runtime, open_in_explorer, runtime_root, watchdog_dir
from .tasks import install_app_tasks, uninstall_app_tasks


QSS = """
QMainWindow { background: #EDF2FC; color: #263554; }
QWidget { color: #263554; }
QWidget#root, QWidget#glassPage, QStackedWidget, QScrollArea,
QScrollArea > QWidget > QWidget { background: transparent; }
QLabel { background: transparent; }
QWidget#sidebar {
  background: rgba(255, 255, 255, 105);
  border: 1px solid rgba(255, 255, 255, 185);
  border-radius: 18px;
}
QLabel#brand { color: #1B2A4A; font-size: 19px; font-weight: 700; }
QLabel#brandSub { color: #71809C; font-size: 10px; }
QLabel#brandPill {
  color: #5750A5; background: rgba(99, 102, 241, 18);
  border: 1px solid rgba(99, 102, 241, 28);
  border-radius: 8px; padding: 6px 9px; font-size: 10px;
}
QPushButton#nav {
  color: #64718E; background: transparent; border: 1px solid transparent;
  border-radius: 11px; text-align: left; padding: 11px 12px;
  font-size: 13px; min-height: 22px;
}
QPushButton#nav:hover { background: rgba(255, 255, 255, 95); color: #4038A0; }
QPushButton#nav:checked {
  background: rgba(255, 255, 255, 205); color: #4639A6; font-weight: 600;
  border: 1px solid rgba(255, 255, 255, 235); border-left: 4px solid #6366F1;
}
QLabel#sideStatus {
  color: #465676; background: rgba(255, 255, 255, 80);
  border: 1px solid rgba(255, 255, 255, 145);
  border-radius: 10px; padding: 10px 8px; font-size: 11px;
}
QLabel#pageEyebrow { color: #776DB3; font-size: 10px; font-weight: 600; }
QLabel#pageTitle { font-size: 25px; font-weight: 700; color: #1B2A4A; }
QLabel#pageSub { color: #6E7B96; font-size: 12px; }
QFrame#card, QGroupBox {
  background: rgba(255, 255, 255, 142);
  border: 1px solid rgba(255, 255, 255, 218);
  border-radius: 15px;
}
QGroupBox { margin-top: 15px; padding: 19px 14px 13px 14px; font-weight: 600; }
QGroupBox::title {
  subcontrol-origin: margin; subcontrol-position: top left;
  left: 14px; padding: 0 6px; color: #344568; background: transparent;
}
QLabel#cardTitle { color: #74819E; font-size: 11px; }
QLabel#cardValue { color: #1D2D50; font-size: 21px; font-weight: 700; }
QLabel#cardDetail { color: #7B86A0; font-size: 10px; }
QLabel#cardDot { font-size: 13px; }
QFrame#card[level=good] { border-left: 4px solid #22B07D; }
QFrame#card[level=warn] { border-left: 4px solid #E6A23C; }
QFrame#card[level=bad] { border-left: 4px solid #E06472; }
QFrame#card[level=neutral] { border-left: 4px solid #8A94ED; }
QPushButton {
  background: rgba(255, 255, 255, 130); color: #3D4D6E;
  border: 1px solid rgba(255, 255, 255, 215);
  border-radius: 9px; padding: 8px 15px; min-height: 20px;
}
QPushButton:hover { background: rgba(255, 255, 255, 205); color: #3730A3; }
QPushButton:pressed { background: rgba(224, 230, 252, 210); }
QPushButton:disabled { color: #9AA5BA; background: rgba(239, 242, 248, 120); }
QPushButton#primary {
  background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
    stop:0 #6967E8, stop:1 #4388EE);
  color: white; border: 1px solid rgba(255, 255, 255, 110); font-weight: 600;
}
QPushButton#primary:hover {
  background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
    stop:0 #5B59DF, stop:1 #337CE8); color: white;
}
QPushButton#danger {
  background: rgba(254, 226, 230, 130); color: #B84C5B;
  border: 1px solid rgba(224, 100, 114, 55);
}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit {
  background: rgba(255, 255, 255, 155);
  border: 1px solid rgba(197, 207, 229, 145);
  border-radius: 8px; padding: 7px; selection-background-color: #7773E8;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus,
QPlainTextEdit:focus { border: 1px solid #7975E8; }
QComboBox::drop-down { border: 0; width: 28px; }
QComboBox QAbstractItemView {
  background: #F8FAFF; border: 1px solid #DCE3F2;
  selection-background-color: #E4E6FF; selection-color: #3730A3;
}
QCheckBox { spacing: 8px; background: transparent; }
QCheckBox::indicator {
  width: 16px; height: 16px; border-radius: 5px;
  border: 1px solid #B9C4DB; background: rgba(255, 255, 255, 170);
}
QCheckBox::indicator:checked { background: #6967E8; border-color: #6967E8; }
QPlainTextEdit#console {
  background: rgba(20, 29, 52, 238); color: #D1E7DD;
  border: 1px solid rgba(255, 255, 255, 65); border-radius: 12px;
  font-family: Consolas, 'Microsoft YaHei'; font-size: 12px; padding: 11px;
}
QTableWidget {
  background: rgba(255, 255, 255, 140); alternate-background-color: rgba(242, 245, 253, 110);
  border: 1px solid rgba(255, 255, 255, 210); border-radius: 11px;
  gridline-color: rgba(211, 219, 235, 120); selection-background-color: #DDEBFF;
}
QHeaderView::section {
  background: rgba(237, 241, 251, 205); border: 0; padding: 9px; color: #5B6988;
}
QLabel#hint {
  color: #5B6990; background: rgba(99, 102, 241, 16);
  border: 1px solid rgba(99, 102, 241, 30); border-radius: 10px; padding: 11px;
}
QLabel#okText { color: #168563; }
QLabel#errorText { color: #BF4B5B; }
QMenu { background: rgba(250, 252, 255, 245); border: 1px solid #E1E7F2; padding: 5px; }
QMenu::item { padding: 7px 24px; border-radius: 5px; }
QMenu::item:selected { background: #E7EAFF; color: #4038A0; }
QToolTip { background: #25334F; color: white; border: 0; padding: 5px; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: rgba(100, 116, 139, 90); min-height: 28px; border-radius: 4px; }
QScrollBar::handle:vertical:hover { background: rgba(99, 102, 241, 135); }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: rgba(100, 116, 139, 90); min-width: 28px; border-radius: 4px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
"""


class AuroraBackground(QWidget):
    """柔和的渐变与光晕背景；半透明卡片在其上形成玻璃质感。"""

    def paintEvent(self, event):
        del event
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = max(1, self.width()), max(1, self.height())
        base = QLinearGradient(0, 0, w, h)
        base.setColorAt(0.0, QColor("#F5F7FF"))
        base.setColorAt(0.46, QColor("#EAF1FF"))
        base.setColorAt(1.0, QColor("#F6F0FF"))
        p.fillRect(self.rect(), QBrush(base))

        def orb(x, y, radius, color, alpha):
            gradient = QRadialGradient(QPointF(x, y), radius)
            inner = QColor(color)
            inner.setAlpha(alpha)
            outer = QColor(color)
            outer.setAlpha(0)
            gradient.setColorAt(0.0, inner)
            gradient.setColorAt(1.0, outer)
            p.fillRect(QRectF(x - radius, y - radius, radius * 2, radius * 2),
                       QBrush(gradient))

        orb(w * 0.08, h * 0.02, max(w, h) * 0.48, "#8B9CF9", 72)
        orb(w * 0.80, h * 0.06, max(w, h) * 0.43, "#B8A7F8", 58)
        orb(w * 0.92, h * 0.92, max(w, h) * 0.46, "#80C8F5", 54)
        orb(w * 0.32, h * 0.95, max(w, h) * 0.34, "#F2B8D8", 36)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 72), 1.2))
        path = QPainterPath(QPointF(w * 0.46, -20))
        path.cubicTo(QPointF(w * 0.72, h * 0.12),
                     QPointF(w * 0.58, h * 0.38), QPointF(w * 1.04, h * 0.48))
        p.drawPath(path)
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(22):
            x = (i * 137 + 61) % w
            y = (i * 83 + 37) % h
            p.setBrush(QColor(255, 255, 255, 42 + (i % 3) * 12))
            p.drawEllipse(QPointF(x, y), 1.2, 1.2)
        p.end()


def glass_shadow(widget, blur=30, y_offset=7, alpha=25):
    effect = QGraphicsDropShadowEffect(widget)
    effect.setBlurRadius(blur)
    effect.setXOffset(0)
    effect.setYOffset(y_offset)
    effect.setColor(QColor(54, 70, 125, alpha))
    widget.setGraphicsEffect(effect)



class FunctionThread(QThread):
    result = Signal(object)
    failed = Signal(str)

    def __init__(self, func, parent=None):
        super().__init__(parent)
        self.func = func

    def run(self):
        try:
            self.result.emit(self.func())
        except Exception as e:
            self.failed.emit(str(e))


class ProbeThread(QThread):
    result = Signal(dict)
    failed = Signal(str)

    def __init__(self, include_wan=True, parent=None):
        super().__init__(parent)
        self.include_wan = include_wan

    def run(self):
        try:
            self.result.emit(core.probe_snapshot(self.include_wan))
        except Exception as e:
            self.failed.emit(str(e))


def nav_icon(index):
    """统一的 24px 线性导航图标，选中时自动切换强调色。"""
    icon = QIcon()
    modes = [(QIcon.Mode.Normal, QIcon.State.Off, "#7A86A3"),
             (QIcon.Mode.Normal, QIcon.State.On, "#5148C5"),
             (QIcon.Mode.Active, QIcon.State.Off, "#5148C5")]
    for mode, state, color in modes:
        pm = QPixmap(24, 24)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor(color), 1.65, Qt.PenStyle.SolidLine,
                   Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        if index == 0:
            for x, y in ((4, 4), (14, 4), (4, 14), (14, 14)):
                p.drawRoundedRect(QRectF(x, y, 6, 6), 1.5, 1.5)
        elif index == 1:
            p.drawRoundedRect(QRectF(5, 3, 14, 18), 2, 2)
            for y, width in ((8, 8), (12, 8), (16, 5)):
                p.drawLine(QPointF(8, y), QPointF(8 + width, y))
        elif index == 2:
            for y, knob in ((6, 9), (12, 15), (18, 8)):
                p.drawLine(QPointF(4, y), QPointF(20, y))
                p.setBrush(QColor("#F4F6FF"))
                p.drawEllipse(QPointF(knob, y), 2.3, 2.3)
                p.setBrush(Qt.BrushStyle.NoBrush)
        elif index == 3:
            shield = QPainterPath(QPointF(12, 3))
            shield.lineTo(QPointF(19, 6))
            shield.lineTo(QPointF(18.2, 14))
            shield.quadTo(QPointF(17.4, 18), QPointF(12, 21))
            shield.quadTo(QPointF(6.6, 18), QPointF(5.8, 14))
            shield.lineTo(QPointF(5, 6))
            shield.closeSubpath()
            p.drawPath(shield)
            p.drawLine(QPointF(9, 12), QPointF(11, 14))
            p.drawLine(QPointF(11, 14), QPointF(15.5, 9.5))
        else:
            top = QPainterPath(QPointF(12, 3))
            top.lineTo(QPointF(20, 7.5))
            top.lineTo(QPointF(12, 12))
            top.lineTo(QPointF(4, 7.5))
            top.closeSubpath()
            p.drawPath(top)
            for y in (12, 16.5):
                p.drawLine(QPointF(4, y), QPointF(12, y + 4.5))
                p.drawLine(QPointF(12, y + 4.5), QPointF(20, y))
        p.end()
        icon.addPixmap(pm, mode, state)
    return icon


class StatusCard(QFrame):
    def __init__(self, title):
        super().__init__()
        self.setObjectName("card")
        self.setProperty("level", "neutral")
        self.setMinimumHeight(116)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(17, 14, 17, 13)
        layout.setSpacing(5)
        head = QHBoxLayout()
        t = QLabel(title)
        t.setObjectName("cardTitle")
        self.dot = QLabel("●")
        self.dot.setObjectName("cardDot")
        self.dot.setStyleSheet("color:#8A94ED;")
        head.addWidget(t)
        head.addStretch()
        head.addWidget(self.dot)
        self.value = QLabel("—")
        self.value.setObjectName("cardValue")
        self.detail = QLabel("等待检测")
        self.detail.setObjectName("cardDetail")
        self.detail.setWordWrap(True)
        layout.addLayout(head)
        layout.addWidget(self.value)
        layout.addWidget(self.detail)
        layout.addStretch()

    def set_state(self, value, detail="", level="neutral"):
        self.value.setText(value)
        self.detail.setText(detail)
        self.setProperty("level", level)
        self.dot.setStyleSheet("color:%s;" % {
            "good": "#22B07D", "warn": "#E6A23C",
            "bad": "#E06472", "neutral": "#8A94ED",
        }.get(level, "#8A94ED"))
        self.style().unpolish(self)
        self.style().polish(self)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        ensure_runtime()
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(make_icon())
        self.resize(1120, 760)
        self.setMinimumSize(960, 660)
        self.exiting = False
        self.tray_message_shown = False
        self.probe_thread = None
        self.action_threads = []
        self.owned_watchdog = None
        self.last_wan_probe = 0.0
        self.last_snapshot = {}
        self.auth_process = None
        self.config_store = core.ConfigStore()

        root = AuroraBackground()
        root.setObjectName("root")
        self.setCentralWidget(root)
        outer = QHBoxLayout(root)
        outer.setContentsMargins(14, 14, 14, 14)
        outer.setSpacing(14)
        outer.addWidget(self._build_sidebar())
        self.stack = QStackedWidget()
        outer.addWidget(self.stack, 1)
        self.stack.addWidget(self._build_status_page())
        self.stack.addWidget(self._build_log_page())
        self.stack.addWidget(self._build_settings_page())
        self.stack.addWidget(self._build_credential_page())
        self.stack.addWidget(self._build_deploy_page())
        for widget in self.findChildren(QWidget):
            if widget.objectName() == "card" or isinstance(widget, QGroupBox):
                glass_shadow(widget)
        glass_shadow(self.findChild(QWidget, "sidebar"), blur=34, y_offset=8, alpha=22)
        self._build_tray()

        self.local_timer = QTimer(self)
        self.local_timer.timeout.connect(self.refresh_local)
        self.local_timer.start(2500)
        self.probe_timer = QTimer(self)
        self.probe_timer.timeout.connect(self.refresh_probe)
        self.probe_timer.start(30000)
        self.task_timer = QTimer(self)
        self.task_timer.timeout.connect(self.refresh_tasks)
        self.task_timer.start(20000)
        self.log_timer = QTimer(self)
        self.log_timer.timeout.connect(self.refresh_log)
        self.log_timer.start(1200)
        QTimer.singleShot(300, self.refresh_probe)
        QTimer.singleShot(400, self.refresh_local)
        QTimer.singleShot(600, self.refresh_tasks)
        QTimer.singleShot(700, self.refresh_credential_status)

    # ---------- 布局 ----------
    def _build_sidebar(self):
        side = QWidget()
        side.setObjectName("sidebar")
        side.setFixedWidth(216)
        lay = QVBoxLayout(side)
        lay.setContentsMargins(15, 22, 15, 16)
        lay.setSpacing(8)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        logo = QLabel()
        logo.setFixedSize(42, 42)
        logo.setPixmap(make_pixmap(96).scaled(
            42, 42, Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation))
        brand_row.addWidget(logo)
        brand_text = QVBoxLayout()
        brand_text.setSpacing(1)
        brand = QLabel("校园网重连")
        brand.setObjectName("brand")
        sub = QLabel("CAMPUS AUTH")
        sub.setObjectName("brandSub")
        brand_text.addWidget(brand)
        brand_text.addWidget(sub)
        brand_row.addLayout(brand_text)
        brand_row.addStretch()
        lay.addLayout(brand_row)
        pill = QLabel("智能守护  ·  稳定在线")
        pill.setObjectName("brandPill")
        pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(pill)
        lay.addSpacing(20)
        section = QLabel("  工作台")
        section.setObjectName("brandSub")
        lay.addWidget(section)
        lay.addSpacing(2)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        for i, text in enumerate(("运行状态", "实时日志", "参数设置",
                                  "凭据管理", "部署与接管")):
            btn = QPushButton(text)
            btn.setObjectName("nav")
            btn.setCheckable(True)
            btn.setIcon(nav_icon(i))
            btn.setIconSize(QSize(18, 18))
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda checked, index=i: self.stack.setCurrentIndex(index))
            self.nav_group.addButton(btn, i)
            lay.addWidget(btn)
            if i == 0:
                btn.setChecked(True)
        lay.addStretch()
        self.side_status = QLabel("●  正在初始化")
        self.side_status.setObjectName("sideStatus")
        lay.addWidget(self.side_status)
        edition = QLabel("GLASS INTERFACE")
        edition.setObjectName("brandSub")
        lay.addWidget(edition)
        ver = QLabel("Windows 应用  %s" % __version__)
        ver.setObjectName("brandSub")
        lay.addWidget(ver)
        return side

    def _page(self, title, subtitle):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        content.setObjectName("glassPage")
        content.setAutoFillBackground(False)
        scroll.viewport().setAutoFillBackground(False)
        scroll.setWidget(content)
        lay = QVBoxLayout(content)
        lay.setContentsMargins(20, 18, 24, 22)
        lay.setSpacing(14)
        eyebrow = QLabel("CAMPUS AUTH  /  CONTROL CENTER")
        eyebrow.setObjectName("pageEyebrow")
        t = QLabel(title)
        t.setObjectName("pageTitle")
        s = QLabel(subtitle)
        s.setObjectName("pageSub")
        s.setWordWrap(True)
        lay.addWidget(eyebrow)
        lay.addWidget(t)
        lay.addWidget(s)
        return scroll, lay

    def _build_status_page(self):
        page, lay = self._page("运行状态", "真实调用 V2.0 的三重守门与认证流程，不修改路由器侧脚本。")
        grid = QGridLayout()
        grid.setSpacing(12)
        self.cards = {}
        items = [("network", "外网状态"), ("campus", "校园网环境"),
                 ("watchdog", "看门狗"), ("auth", "自动认证"),
                 ("desktop", "认证模式"), ("checked", "最近检测")]
        for i, (key, title) in enumerate(items):
            card = StatusCard(title)
            self.cards[key] = card
            grid.addWidget(card, i // 3, i % 3)
        lay.addLayout(grid)

        actions = QGroupBox("常用操作")
        row = QHBoxLayout(actions)
        self.probe_btn = QPushButton("立即检测")
        self.probe_btn.clicked.connect(lambda: self.refresh_probe(manual=True))
        self.auth_btn = QPushButton("立即认证")
        self.auth_btn.setObjectName("primary")
        self.auth_btn.clicked.connect(self.manual_auth)
        self.pause_btn = QPushButton("暂停应用认证")
        self.pause_btn.clicked.connect(self.toggle_pause)
        self.start_btn = QPushButton("启动守护")
        self.start_btn.clicked.connect(self.start_watchdog)
        self.stop_btn = QPushButton("停止守护")
        self.stop_btn.clicked.connect(self.stop_watchdog)
        for b in (self.probe_btn, self.auth_btn, self.pause_btn, self.start_btn, self.stop_btn):
            row.addWidget(b)
        row.addStretch()
        lay.addWidget(actions)

        event_group = QGroupBox("最近事件")
        ev_layout = QVBoxLayout(event_group)
        self.event_view = QPlainTextEdit()
        self.event_view.setObjectName("console")
        self.event_view.setReadOnly(True)
        self.event_view.setMaximumBlockCount(300)
        self.event_view.setMinimumHeight(170)
        ev_layout.addWidget(self.event_view)
        lay.addWidget(event_group)
        lay.addStretch()
        return page

    def _build_log_page(self):
        page, lay = self._page("实时日志", "日志来自应用运行目录，支持筛选与导出；不会显示密码或签名密钥。")
        row = QHBoxLayout()
        self.log_source = QComboBox()
        self.log_source.addItems(["综合最近事件"] + list(core.LOG_FILES.keys()))
        self.log_source.currentTextChanged.connect(self.refresh_log)
        self.log_filter = QLineEdit()
        self.log_filter.setPlaceholderText("筛选关键字，例如 OFFLINE、GUARD_LOGIN、FAIL")
        self.log_filter.textChanged.connect(self.refresh_log)
        export = QPushButton("导出当前日志")
        export.clicked.connect(self.export_log)
        folder = QPushButton("打开日志目录")
        folder.clicked.connect(lambda: open_in_explorer(watchdog_dir()))
        row.addWidget(self.log_source)
        row.addWidget(self.log_filter, 1)
        row.addWidget(export)
        row.addWidget(folder)
        lay.addLayout(row)
        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("console")
        self.log_view.setReadOnly(True)
        self.log_view.setMinimumHeight(450)
        lay.addWidget(self.log_view, 1)
        return page

    def _build_settings_page(self):
        page, lay = self._page("参数设置", "修改应用副本的 config.json；正在运行的看门狗需重启后读取新周期。")
        box = QGroupBox("探测与恢复")
        form = QFormLayout(box)
        form.setHorizontalSpacing(25)
        form.setVerticalSpacing(14)
        self.interval_spin = QSpinBox()
        self.interval_spin.setRange(30, 3600)
        self.interval_spin.setSuffix(" 秒")
        self.settle_spin = QSpinBox()
        self.settle_spin.setRange(0, 300)
        self.settle_spin.setSuffix(" 秒")
        self.event_check = QCheckBox("启用网络状态变化、睡眠恢复与解锁事件触发")
        self.debounce_spin = QSpinBox()
        self.debounce_spin.setRange(2, 120)
        self.debounce_spin.setSuffix(" 秒")
        form.addRow("轮询兜底周期", self.interval_spin)
        form.addRow("掉线后等待 BRAS 就绪", self.settle_spin)
        form.addRow("事件触发", self.event_check)
        form.addRow("事件去抖窗口", self.debounce_spin)
        lay.addWidget(box)

        auth = QGroupBox("认证与页面适配")
        af = QFormLayout(auth)
        af.setVerticalSpacing(14)
        self.desktop_combo = QComboBox()
        self.desktop_combo.addItem("独立桌面（优先，失败可降级）", "isolated")
        self.desktop_combo.addItem("前台认证（V1.0 行为）", "foreground")
        self.fallback_check = QCheckBox("独立桌面不可用时回退到前台认证")
        self.profile_combo = QComboBox()
        self.threshold_spin = QDoubleSpinBox()
        self.threshold_spin.setRange(0.50, 0.99)
        self.threshold_spin.setSingleStep(0.01)
        self.threshold_spin.setDecimals(2)
        af.addRow("认证桌面", self.desktop_combo)
        af.addRow("降级策略", self.fallback_check)
        af.addRow("页面标定 profile", self.profile_combo)
        af.addRow("模板匹配阈值", self.threshold_spin)
        lay.addWidget(auth)
        hint = QLabel("45 秒 BRAS 等待来自 V1.0 实测，不建议盲目缩短。独立桌面需要交互式登录会话；锁屏时不会尝试认证。")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        row = QHBoxLayout()
        save = QPushButton("保存设置")
        save.setObjectName("primary")
        save.clicked.connect(self.save_settings)
        reset = QPushButton("重新读取")
        reset.clicked.connect(self.load_settings)
        row.addWidget(save)
        row.addWidget(reset)
        row.addStretch()
        lay.addLayout(row)
        self.settings_status = QLabel("")
        lay.addWidget(self.settings_status)
        lay.addStretch()
        self.load_settings()
        return page

    def _build_credential_page(self):
        page, lay = self._page("凭据管理", "账号密码保存在 Windows 凭据管理器，认证脚本只在需要补输时读取。")
        self.cred_status = QLabel("正在检查…")
        self.cred_status.setObjectName("hint")
        self.cred_status.setWordWrap(True)
        lay.addWidget(self.cred_status)
        box = QGroupBox("校园网门户凭据")
        form = QFormLayout(box)
        form.setVerticalSpacing(14)
        self.username_edit = QLineEdit()
        self.username_edit.setPlaceholderText("校园网账号")
        self.password_edit = QLineEdit()
        self.password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.password_edit.setPlaceholderText("校园网密码（不会写入源码或日志）")
        self.show_password = QCheckBox("显示密码")
        self.show_password.toggled.connect(lambda show: self.password_edit.setEchoMode(
            QLineEdit.EchoMode.Normal if show else QLineEdit.EchoMode.Password))
        form.addRow("账号", self.username_edit)
        form.addRow("密码", self.password_edit)
        form.addRow("", self.show_password)
        lay.addWidget(box)
        row = QHBoxLayout()
        save = QPushButton("保存到凭据管理器")
        save.setObjectName("primary")
        save.clicked.connect(self.save_credential)
        delete = QPushButton("删除已保存凭据")
        delete.setObjectName("danger")
        delete.clicked.connect(self.delete_credential)
        row.addWidget(save)
        row.addWidget(delete)
        row.addStretch()
        lay.addLayout(row)
        note = QLabel("说明：Edge 的“记住密码”由浏览器独立保存。本页管理的是脚本补输使用的凭据；更换密码后，也请同步更新独立认证浏览器配置中的保存密码。")
        note.setWordWrap(True)
        note.setStyleSheet("color:#6B778C;")
        lay.addWidget(note)
        lay.addStretch()
        return page

    def _build_deploy_page(self):
        page, lay = self._page("部署与接管", "新应用使用独立计划任务。旧版只禁用、不删除，确认新版本稳定后可随时恢复。")
        self.task_table = QTableWidget(0, 4)
        self.task_table.setHorizontalHeaderLabels(["任务", "状态", "下次运行", "说明"])
        self.task_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.task_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.task_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.task_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.task_table.verticalHeader().setVisible(False)
        self.task_table.setMinimumHeight(190)
        self.task_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        lay.addWidget(self.task_table)
        row1 = QHBoxLayout()
        install = QPushButton("安装应用计划任务")
        install.clicked.connect(self.install_tasks)
        migrate = QPushButton("安装并接管旧版")
        migrate.setObjectName("primary")
        migrate.clicked.connect(self.migrate_tasks)
        start = QPushButton("立即启动应用任务")
        start.clicked.connect(self.start_app_tasks)
        row1.addWidget(install)
        row1.addWidget(migrate)
        row1.addWidget(start)
        row1.addStretch()
        lay.addLayout(row1)
        row2 = QHBoxLayout()
        legacy = QPushButton("恢复旧版脚本任务")
        legacy.clicked.connect(self.restore_legacy)
        remove = QPushButton("卸载应用计划任务")
        remove.setObjectName("danger")
        remove.clicked.connect(self.remove_tasks)
        refresh = QPushButton("刷新状态")
        refresh.clicked.connect(self.refresh_tasks)
        folder = QPushButton("打开应用数据目录")
        folder.clicked.connect(lambda: open_in_explorer(runtime_root()))
        for b in (legacy, remove, refresh, folder):
            row2.addWidget(b)
        row2.addStretch()
        lay.addLayout(row2)
        hint = QLabel("推荐顺序：① 安装应用计划任务；② 确认“立即检测”正常；③ 安装并接管旧版。接管会停止并禁用 CampusAuthWatchdog / CampusAuthGuard，再启动新任务；不会删除旧源码。")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        self.deploy_status = QPlainTextEdit()
        self.deploy_status.setReadOnly(True)
        self.deploy_status.setMaximumHeight(145)
        self.deploy_status.setPlaceholderText("部署操作结果会显示在这里。")
        lay.addWidget(self.deploy_status)
        lay.addStretch()
        return page

    def _build_tray(self):
        self.tray = QSystemTrayIcon(make_icon(), self)
        self.tray.setToolTip(APP_NAME)
        menu = QMenu()
        show = QAction("打开主界面", self)
        show.triggered.connect(self.show_main)
        probe = QAction("立即检测", self)
        probe.triggered.connect(lambda: self.refresh_probe(manual=True))
        auth = QAction("立即认证", self)
        auth.triggered.connect(self.manual_auth)
        pause = QAction("暂停 / 恢复应用认证", self)
        pause.triggered.connect(self.toggle_pause)
        quit_action = QAction("退出应用", self)
        quit_action.triggered.connect(self.really_exit)
        for a in (show, probe, auth, pause):
            menu.addAction(a)
        menu.addSeparator()
        menu.addAction(quit_action)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda reason: self.show_main()
                                    if reason == QSystemTrayIcon.ActivationReason.Trigger else None)
        self.tray.show()

    # ---------- 状态 ----------
    def show_main(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()
        self.refresh_probe(manual=True)

    def refresh_probe(self, manual=False):
        if self.exiting:
            return
        if self.probe_thread and self.probe_thread.isRunning():
            return
        include_wan = manual or (time.time() - self.last_wan_probe > 90)
        self.probe_btn.setEnabled(False)
        self.probe_btn.setText("检测中…")
        self.cards["network"].set_state("检测中", "正在执行真实网络探测", "neutral")
        self.probe_thread = ProbeThread(include_wan, self)
        self.probe_thread.result.connect(self.on_probe_result)
        self.probe_thread.failed.connect(self.on_probe_error)
        self.probe_thread.finished.connect(lambda: self.probe_btn.setEnabled(True))
        self.probe_thread.finished.connect(lambda: self.probe_btn.setText("立即检测"))
        self.probe_thread.start()

    def on_probe_result(self, data):
        if self.exiting:
            return
        self.last_snapshot.update(data)
        if data.get("wan_ip"):
            self.last_wan_probe = time.time()
        state = data.get("state")
        mapping = {
            "online": ("在线", "good"), "need_auth": ("需要认证", "warn"),
            "not_campus": ("非校园网", "neutral"), "net_down": ("链路不可达", "bad"),
        }
        text, level = mapping.get(state, ("未知", "bad"))
        self.cards["network"].set_state(text, data.get("summary", ""), level)
        mt = data.get("mt5000")
        if not mt:
            campus_text, campus_detail, campus_level = "未检测到", "MT5000 管理端口不可达", "neutral"
        elif data.get("campus_wan"):
            campus_text, campus_detail, campus_level = "校园网", "WAN " + data.get("wan_ip", ""), "good"
        elif data.get("wan_ip"):
            campus_text, campus_detail, campus_level = "待确认", "WAN " + data["wan_ip"] + " 不在校园网段", "warn"
        else:
            campus_text, campus_detail, campus_level = "已连接", "MT5000 可达，WAN 暂未刷新", "neutral"
        self.cards["campus"].set_state(campus_text, campus_detail, campus_level)
        self.cards["checked"].set_state(data.get("checked_at", "—")[11:],
                                        data.get("checked_at", ""), "neutral")
        self.side_status.setText("●  " + text)
        color = {"good": "#168563", "warn": "#B97616", "bad": "#D25565"}.get(level, "#66769A")
        self.side_status.setStyleSheet("color:%s;" % color)
        self.tray.setToolTip("%s\n%s" % (APP_NAME, data.get("summary", text)))
        self.refresh_local()

    def on_probe_error(self, message):
        self.cards["network"].set_state("检测失败", message, "bad")

    def refresh_local(self):
        if self.exiting:
            return
        status = core.watchdog_status()
        if status["healthy"]:
            age = status["heartbeat_age"]
            self.cards["watchdog"].set_state("运行中", "PID %s · 心跳 %s 秒前" % (status["pid"], age), "good")
        elif status["alive"]:
            self.cards["watchdog"].set_state("心跳异常", "进程存在，但心跳已过期", "warn")
        else:
            self.cards["watchdog"].set_state("未运行", "可在本页启动，或到部署页安装计划任务", "neutral")
        paused = core.is_paused()
        self.cards["auth"].set_state("已暂停" if paused else "自动执行",
                                     "手动认证不受暂停影响" if paused else "guard 每分钟检查签名标志",
                                     "warn" if paused else "good")
        self.pause_btn.setText("恢复应用认证" if paused else "暂停应用认证")
        try:
            cfg = self.config_store.load()
            mode = cfg.get("auth_desktop", "isolated")
            self.cards["desktop"].set_state("独立桌面" if mode == "isolated" else "前台认证",
                "失败自动降级" if cfg.get("fallback_to_foreground") and mode == "isolated" else "当前配置",
                "good" if mode == "isolated" else "warn")
        except Exception:
            pass
        events = core.recent_events(80)
        self.event_view.setPlainText("\n".join(events[-50:]))
        self.event_view.moveCursor(QTextCursor.MoveOperation.End)
        if self.stack.currentIndex() == 1:
            self.refresh_log()

    # ---------- 操作 ----------
    def toggle_pause(self):
        paused = not core.is_paused()
        core.set_paused(paused)
        self.refresh_local()
        self.tray.showMessage(APP_NAME, "新应用的自动认证已暂停（旧版任务不受影响）" if paused else "新应用的自动认证已恢复",
                              QSystemTrayIcon.MessageIcon.Information, 2500)

    def manual_auth(self):
        if self.auth_process and self.auth_process.state() != QProcess.ProcessState.NotRunning:
            QMessageBox.information(self, APP_NAME, "已有一轮认证正在执行，请等待完成。")
            return
        if not self.isVisible():
            self.showNormal()
        cfg = self.config_store.load()
        mode = "独立桌面；若降级为前台模式，会短暂占用约 13 秒" if cfg.get("auth_desktop") == "isolated" else "前台模式，认证窗口会短暂占用约 13 秒"
        ret = QMessageBox.question(self, "确认立即认证",
            "将打开 Edge 认证页并执行真实键鼠操作。\n当前模式：%s。\n\n认证仍经过校园网判定、二次守门与互斥检查。是否继续？" % mode)
        if ret != QMessageBox.StandardButton.Yes:
            return
        cmd = core.app_command("guard", ["--manual-login"])
        self.auth_process = QProcess(self)
        self.auth_process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.auth_process.setWorkingDirectory(str(watchdog_dir()))
        self.auth_process.readyReadStandardOutput.connect(self.on_auth_output)
        self.auth_process.finished.connect(self.on_auth_finished)
        self.auth_btn.setEnabled(False)
        self.auth_btn.setText("认证中…")
        self.event_view.appendPlainText("[应用] 启动手动认证…")
        self.auth_process.start(cmd[0], cmd[1:])
        self.show_main_no_probe()

    def show_main_no_probe(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def on_auth_output(self):
        if not self.auth_process:
            return
        text = bytes(self.auth_process.readAllStandardOutput()).decode("utf-8", errors="replace")
        if text.strip():
            self.event_view.appendPlainText(text.strip())

    def on_auth_finished(self, code, status):
        self.auth_btn.setEnabled(True)
        self.auth_btn.setText("立即认证")
        self.event_view.appendPlainText("[应用] 认证进程退出，代码 %s" % code)
        self.tray.showMessage(APP_NAME, "认证流程已结束，正在刷新网络状态",
                              QSystemTrayIcon.MessageIcon.Information, 2500)
        QTimer.singleShot(1000, lambda: self.refresh_probe(manual=True))

    def start_watchdog(self):
        if core.watchdog_status()["healthy"]:
            QMessageBox.information(self, APP_NAME, "应用看门狗已经在运行。")
            return
        app_task = core.task_status(core.APP_WATCHDOG_TASK)
        if app_task["exists"]:
            ok, msg = core.start_task(core.APP_WATCHDOG_TASK)
            core.start_task(core.APP_GUARD_TASK)
            if not ok:
                QMessageBox.warning(self, "启动失败", msg)
            QTimer.singleShot(1800, self.refresh_local)
            return
        legacy_running = any(t["exists"] and t["status"] not in {"Disabled", "已禁用"}
                             for t in (core.task_status(n) for n in core.LEGACY_TASKS))
        if legacy_running:
            ret = QMessageBox.warning(self, "检测到旧版任务",
                "旧版计划任务仍存在。并行运行两套 watchdog 可能重复探测，建议先到“部署与接管”页完成接管。\n\n仍要临时启动应用看门狗吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            if ret != QMessageBox.StandardButton.Yes:
                return
        try:
            cmd = core.app_command("watchdog", background=True)
            self.owned_watchdog = subprocess.Popen(
                cmd, cwd=str(watchdog_dir()), stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
                close_fds=True)
            QTimer.singleShot(1800, self.refresh_local)
        except Exception as e:
            QMessageBox.critical(self, "启动失败", str(e))

    def stop_watchdog(self):
        ret = QMessageBox.question(self, "停止守护", "停止应用看门狗？旧版计划任务不受影响。")
        if ret != QMessageBox.StandardButton.Yes:
            return
        messages = []
        if core.task_status(core.APP_WATCHDOG_TASK)["exists"]:
            messages.append(core.stop_task(core.APP_WATCHDOG_TASK)[1])
        ok, msg = core.terminate_watchdog()
        messages.append(msg)
        if self.owned_watchdog and self.owned_watchdog.poll() is None:
            try:
                self.owned_watchdog.wait(timeout=4)
            except subprocess.TimeoutExpired:
                self.owned_watchdog.terminate()  # 工作进程已停，仅清理外层引导进程
        if not messages:
            messages.append("当前没有可停止的应用托管进程")
        self.event_view.appendPlainText("[应用] " + "；".join(messages))
        QTimer.singleShot(1000, self.refresh_local)

    # ---------- 日志 ----------
    def current_log_text(self):
        source = self.log_source.currentText()
        text = "\n".join(core.recent_events(1000)) if source == "综合最近事件" else core.tail_text(core.log_path(source))
        keyword = self.log_filter.text().strip().lower()
        if keyword:
            text = "\n".join(line for line in text.splitlines() if keyword in line.lower())
        return text

    def refresh_log(self):
        if not hasattr(self, "log_view"):
            return
        text = self.current_log_text()
        if text == getattr(self, "_last_log_text", None):
            return
        self._last_log_text = text
        bar = self.log_view.verticalScrollBar()
        at_bottom = bar.value() >= bar.maximum() - 4
        old = bar.value()
        self.log_view.setPlainText(text)
        if at_bottom:
            self.log_view.moveCursor(QTextCursor.MoveOperation.End)
        else:
            bar.setValue(old)

    def export_log(self):
        path, _ = QFileDialog.getSaveFileName(self, "导出日志", "campus-auth-log.txt", "文本文件 (*.txt)")
        if path:
            Path(path).write_text(self.current_log_text(), encoding="utf-8")

    # ---------- 设置 ----------
    def load_settings(self):
        try:
            cfg = self.config_store.load()
            self.interval_spin.setValue(int(cfg["probe_interval"]))
            self.settle_spin.setValue(int(cfg["bras_settle_wait"]))
            self.event_check.setChecked(bool(cfg["event_driven"]))
            self.debounce_spin.setValue(int(cfg["event_debounce"]))
            index = self.desktop_combo.findData(cfg["auth_desktop"])
            self.desktop_combo.setCurrentIndex(max(0, index))
            self.fallback_check.setChecked(bool(cfg["fallback_to_foreground"]))
            ensure_runtime()
            import profile_loader
            profiles = profile_loader.list_profiles()
            active = cfg.get("active_profile")
            if active and active not in profiles:
                profiles.append(active)
            self.profile_combo.clear()
            self.profile_combo.addItems(profiles or [active or "__builtin_v1__"])
            self.profile_combo.setCurrentText(active)
            self.threshold_spin.setValue(float(cfg["template_match_threshold"]))
            self.settings_status.setText("设置已读取。")
        except Exception as e:
            self.settings_status.setText("读取失败：%s" % e)

    def save_settings(self):
        try:
            self.config_store.save({
                "probe_interval": self.interval_spin.value(),
                "bras_settle_wait": self.settle_spin.value(),
                "event_driven": self.event_check.isChecked(),
                "event_debounce": self.debounce_spin.value(),
                "auth_desktop": self.desktop_combo.currentData(),
                "fallback_to_foreground": self.fallback_check.isChecked(),
                "active_profile": self.profile_combo.currentText(),
                "template_match_threshold": self.threshold_spin.value(),
            })
            self.settings_status.setText("已保存。探测周期与事件配置在重启看门狗后生效；认证模式下一轮生效。")
            self.refresh_local()
        except Exception as e:
            QMessageBox.warning(self, "保存失败", str(e))

    # ---------- 凭据 ----------
    def refresh_credential_status(self):
        username = core.credential_username()
        if username:
            self.cred_status.setText("✓ 已保存凭据，账号：%s。密码不会回显，也不会写入应用源码或日志。" % username)
            self.username_edit.setText(username)
        else:
            self.cred_status.setText("尚未读取到门户凭据。请在下方输入账号密码并保存；Edge 自动填充仍需单独维护。")

    def save_credential(self):
        username = self.username_edit.text().strip()
        password = self.password_edit.text()
        if not username or not password:
            QMessageBox.warning(self, "凭据不完整", "账号和密码都不能为空。")
            return
        try:
            core.save_credential(username, password)
            self.password_edit.clear()
            self.show_password.setChecked(False)
            self.refresh_credential_status()
            QMessageBox.information(self, APP_NAME, "已保存到 Windows 凭据管理器。")
        except Exception as e:
            QMessageBox.critical(self, "保存失败", str(e))

    def delete_credential(self):
        ret = QMessageBox.question(self, "删除凭据", "删除后，浏览器未自动填充时脚本将无法补输账号密码。确定删除吗？")
        if ret == QMessageBox.StandardButton.Yes:
            core.delete_credential()
            self.password_edit.clear()
            self.refresh_credential_status()

    # ---------- 部署 ----------
    def refresh_tasks(self):
        if not hasattr(self, "task_table"):
            return
        tasks = core.all_task_status()
        descriptions = {
            core.APP_WATCHDOG_TASK: "新应用：登录后启动看门狗",
            core.APP_GUARD_TASK: "新应用：每分钟消费认证标志",
            "CampusAuthWatchdog": "旧脚本：原有看门狗任务",
            "CampusAuthGuard": "旧脚本：原有认证调度任务",
        }
        self.task_table.setRowCount(len(tasks))
        for row, task in enumerate(tasks):
            for col, key in enumerate(("name", "status", "next_run")):
                item = QTableWidgetItem(str(task.get(key, "—")))
                if key == "status" and task["exists"] and task["status"] not in {"Disabled", "已禁用"}:
                    item.setForeground(QColor("#15803D"))
                self.task_table.setItem(row, col, item)
            self.task_table.setItem(row, 3, QTableWidgetItem(descriptions[task["name"]]))

    def run_deploy_action(self, func, busy_text):
        self.deploy_status.setPlainText(busy_text)
        thread = FunctionThread(func, self)
        self.action_threads.append(thread)

        def done(result):
            ok, msg = result if isinstance(result, tuple) else (True, str(result))
            self.deploy_status.setPlainText(msg)
            self.refresh_tasks()
            self.refresh_local()

        thread.result.connect(done)
        thread.failed.connect(lambda msg: self.deploy_status.setPlainText("操作失败：" + msg))
        thread.finished.connect(lambda: self.action_threads.remove(thread) if thread in self.action_threads else None)
        thread.start()

    def install_tasks(self):
        ret = QMessageBox.question(self, "安装计划任务", "为当前 Windows 用户创建两个应用任务（看门狗登录自启、guard 每分钟运行），不需要管理员权限。是否继续？")
        if ret == QMessageBox.StandardButton.Yes:
            self.run_deploy_action(install_app_tasks, "正在安装应用计划任务…")

    def migrate_tasks(self):
        ret = QMessageBox.warning(self, "接管旧版部署",
            "将执行：\n1. 安装并启动新应用的两个计划任务；\n2. 停止并禁用旧版 CampusAuthWatchdog / CampusAuthGuard。\n\n旧源码和旧任务均保留，可一键恢复。是否继续？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if ret != QMessageBox.StandardButton.Yes:
            return

        def migrate():
            ok, msg = install_app_tasks()
            if not ok:
                return False, "新任务安装失败，未改动旧任务：\n" + msg
            core.start_task(core.APP_WATCHDOG_TASK)
            core.start_task(core.APP_GUARD_TASK)
            ok2, msg2 = core.set_legacy_tasks(False)
            return ok2, msg + "\n\n旧版处理：\n" + msg2
        self.run_deploy_action(migrate, "正在安装新任务并接管旧版…")

    def restore_legacy(self):
        ret = QMessageBox.question(self, "恢复旧版",
            "恢复前会停止并卸载新应用的两个计划任务，再启用旧版脚本任务。是否继续？")
        if ret != QMessageBox.StandardButton.Yes:
            return

        core.terminate_watchdog()
        if self.owned_watchdog and self.owned_watchdog.poll() is None:
            try:
                self.owned_watchdog.wait(timeout=4)
            except subprocess.TimeoutExpired:
                self.owned_watchdog.terminate()

        def restore():
            uninstall_app_tasks()
            return core.set_legacy_tasks(True)
        self.run_deploy_action(restore, "正在恢复旧版脚本任务…")

    def remove_tasks(self):
        ret = QMessageBox.question(self, "卸载应用任务", "只删除新应用的两个计划任务，不删除应用文件、配置或凭据。是否继续？")
        if ret == QMessageBox.StandardButton.Yes:
            self.run_deploy_action(uninstall_app_tasks, "正在卸载应用计划任务…")

    def start_app_tasks(self):
        messages = []
        for name in (core.APP_WATCHDOG_TASK, core.APP_GUARD_TASK):
            ok, msg = core.start_task(name)
            messages.append(msg)
        self.deploy_status.setPlainText("\n".join(messages))
        QTimer.singleShot(1500, self.refresh_local)

    # ---------- 退出 ----------
    def closeEvent(self, event):
        if not self.exiting and QSystemTrayIcon.isSystemTrayAvailable():
            self.hide()
            if not self.tray_message_shown:
                self.tray.showMessage(APP_NAME, "已缩小到系统托盘，后台守护保持运行。",
                                      QSystemTrayIcon.MessageIcon.Information, 3000)
                self.tray_message_shown = True
            event.ignore()
        else:
            event.accept()

    def really_exit(self):
        if self.auth_process and self.auth_process.state() != QProcess.ProcessState.NotRunning:
            QMessageBox.information(self, "认证仍在执行", "为避免遗留认证子进程，请等待本轮认证结束后再退出。")
            return
        self.exiting = True
        for timer in (self.local_timer, self.probe_timer, self.task_timer, self.log_timer):
            timer.stop()
        self.hide()
        self.tray.hide()
        # 网络探测或 schtasks 仍在线程中时先隐藏，待线程退出再销毁 Qt 对象。
        if self.probe_thread and self.probe_thread.isRunning():
            self.probe_thread.finished.connect(self._finish_exit)
        for thread in self.action_threads:
            if thread.isRunning():
                thread.finished.connect(self._finish_exit)
        self._finish_exit()

    def _finish_exit(self):
        if not self.exiting:
            return
        if self.probe_thread and self.probe_thread.isRunning():
            return
        if any(thread.isRunning() for thread in self.action_threads):
            return
        QApplication.quit()
