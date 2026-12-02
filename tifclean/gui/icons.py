"""程序图标：运行时用 QPainter 生成（正式低饱和石板灰蓝风格，无需外部资源文件）。"""
from __future__ import annotations

import os

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QIcon, QImage, QLinearGradient,
                           QPainter, QPainterPath, QPen, QPixmap)

__all__ = ["app_icon", "write_icon_files", "ensure_ui_assets"]

_ICON = None


def _draw(size: int = 256) -> QImage:
    img = QImage(size, size, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    s = float(size)

    # 背景：沉稳深石板灰蓝渐变圆角徽章
    grad = QLinearGradient(0, 0, s, s)
    grad.setColorAt(0.0, QColor("#324252"))
    grad.setColorAt(1.0, QColor("#1c2530"))
    margin = s * 0.04
    p.setPen(QPen(QColor("#485b6e"), max(1.5, s * 0.012)))
    p.setBrush(QBrush(grad))
    p.drawRoundedRect(QRectF(margin, margin, s - 2 * margin,
                             s - 2 * margin), s * 0.20, s * 0.20)

    # 极简银白叶片轮廓
    leaf = QPainterPath()
    leaf.moveTo(0.30 * s, 0.80 * s)
    leaf.cubicTo(0.26 * s, 0.48 * s,
                 0.40 * s, 0.30 * s,
                 0.50 * s, 0.18 * s)
    leaf.cubicTo(0.64 * s, 0.28 * s,
                 0.80 * s, 0.50 * s,
                 0.82 * s, 0.76 * s)
    leaf.cubicTo(0.66 * s, 0.60 * s,
                 0.58 * s, 0.52 * s,
                 0.42 * s, 0.52 * s)
    leaf.closeSubpath()
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(QColor("#edf2f6")))
    p.drawPath(leaf)

    # 主叶脉（低饱和灰绿石板色）
    vein = QPen(QColor("#4f6b60"), max(2.0, s * 0.018))
    vein.setCapStyle(Qt.RoundCap)
    p.setPen(vein)
    p.drawLine(int(0.44 * s), int(0.50 * s), int(0.50 * s), int(0.24 * s))

    # 叶柄
    p.setPen(QPen(QColor("#b8c7d4"), max(2.0, s * 0.02), Qt.SolidLine,
                  Qt.RoundCap))
    p.drawLine(int(0.32 * s), int(0.79 * s), int(0.16 * s), int(0.93 * s))
    p.end()
    return img


def app_icon() -> QIcon:
    global _ICON
    if _ICON is None:
        _ICON = QIcon(QPixmap.fromImage(_draw()))
    return _ICON


def write_icon_files(directory: str):
    """把图标写入目录，返回 (ico 路径, png 路径)。"""
    os.makedirs(directory, exist_ok=True)
    img = _draw()
    ico_path = os.path.join(directory, "app.ico")
    png_path = os.path.join(directory, "app.png")
    img.save(ico_path, "ICO")
    img.save(png_path, "PNG")
    return ico_path, png_path


def _draw_checkmark(size: int = 32) -> QImage:
    """白色对勾（用于 QCheckBox::indicator:checked 的 image）。"""
    img = QImage(size, size, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    pen = QPen(QColor("#ffffff"), max(2.0, size * 0.09))
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    s = float(size)
    p.drawPolyline([
        QPointF(0.28 * s, 0.52 * s),
        QPointF(0.44 * s, 0.68 * s),
        QPointF(0.72 * s, 0.32 * s),
    ])
    p.end()
    return img


def ensure_ui_assets(directory: str | None = None) -> dict:
    """生成 QSS 需要的小图标资源，返回 {"check": 路径或 None}。"""
    if directory is None:
        try:
            from ..config import config_dir
            directory = os.path.join(config_dir(), "assets")
        except Exception:
            return {"check": None}
    try:
        os.makedirs(directory, exist_ok=True)
        check_path = os.path.join(directory, "check.png")
        _draw_checkmark().save(check_path, "PNG")
        return {"check": check_path.replace(os.sep, "/")}
    except Exception:
        return {"check": None}
