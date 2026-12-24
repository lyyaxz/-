# -*- coding: utf-8 -*-
"""应用与托盘图标，避免依赖外部图标文件。"""
from PySide6.QtCore import Qt, QRectF, QPointF
from PySide6.QtGui import (QBrush, QColor, QConicalGradient, QIcon, QLinearGradient,
                           QPainter, QPainterPath, QPen, QPixmap)


def make_pixmap(size: int = 256) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = size / 256.0
    p.scale(s, s)
    bg = QLinearGradient(20, 10, 235, 246)
    bg.setColorAt(0, QColor("#1E3A8A"))
    bg.setColorAt(1, QColor("#2563EB"))
    p.setBrush(QBrush(bg))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(QRectF(8, 8, 240, 240), 56, 56)

    pen = QPen(QColor("white"), 13, Qt.PenStyle.SolidLine,
               Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawArc(QRectF(50, 55, 156, 150), 42 * 16, 96 * 16)
    p.drawArc(QRectF(78, 88, 100, 102), 42 * 16, 96 * 16)
    p.drawArc(QRectF(105, 119, 46, 52), 42 * 16, 96 * 16)
    p.setBrush(QColor("white"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(QRectF(118, 165, 20, 20))

    p.setBrush(QColor("#16A34A"))
    p.setPen(QPen(QColor("white"), 7))
    p.drawEllipse(QRectF(158, 158, 72, 72))
    check = QPainterPath(QPointF(174, 193))
    check.lineTo(QPointF(188, 207))
    check.lineTo(QPointF(216, 177))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor("white"), 8, Qt.PenStyle.SolidLine,
                  Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.drawPath(check)
    p.end()
    return pm


def make_icon() -> QIcon:
    icon = QIcon()
    pm = make_pixmap(256)
    for size in (16, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(pm.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation))
    return icon
