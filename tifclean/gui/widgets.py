"""可复用控件：文件夹选择行、自适应缩放图片标签、禁用滚轮误改过滤器。"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import (
    QAbstractSpinBox, QComboBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QSizePolicy, QWidget,
)

from ..i18n import tr

__all__ = ["FolderRow", "ImageLabel", "NoWheelFilter", "disable_wheel_on_inputs"]


class NoWheelFilter(QObject):
    """拦截数值框/下拉框上的鼠标滚轮事件，避免滚动页面时误聚焦或误改数值。"""

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Wheel:
            event.ignore()
            return True
        return False


def disable_wheel_on_inputs(root: QWidget) -> NoWheelFilter:
    """为容器下所有 SpinBox / DoubleSpinBox / ComboBox 禁用滚轮改值与滚轮获焦。"""
    flt = NoWheelFilter(root)
    for cls in (QAbstractSpinBox, QComboBox):
        for widget in root.findChildren(cls):
            widget.setFocusPolicy(Qt.StrongFocus)
            widget.installEventFilter(flt)
    # 保存引用避免被垃圾回收
    setattr(root, "_no_wheel_filter", flt)
    return flt


class FolderRow(QWidget):
    """标签 + 路径输入框 + 浏览按钮（标签右对齐、控件等高）。"""

    path_changed = Signal(str)

    def __init__(self, label_key: str, placeholder_key: str = "",
                 dialog_title_key: str = "menu.choose_input",
                 parent=None):
        super().__init__(parent)
        self._label_key = label_key
        self._placeholder_key = placeholder_key
        self._dialog_title_key = dialog_title_key
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.caption = QLabel()
        self.caption.setFixedWidth(64)
        self.caption.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        layout.addWidget(self.caption)
        self.edit = QLineEdit()
        self.edit.setMinimumHeight(24)
        self.edit.textChanged.connect(self.path_changed)
        layout.addWidget(self.edit, 1)
        self.button = QPushButton()
        self.button.setMinimumWidth(72)
        self.button.clicked.connect(self.browse)
        layout.addWidget(self.button)
        self.retranslate()

    def retranslate(self) -> None:
        self.caption.setText(tr(self._label_key))
        self.edit.setPlaceholderText(tr(self._placeholder_key)
                                     if self._placeholder_key else "")
        self.button.setText(tr("btn.browse"))

    def browse(self) -> None:
        start = self.text() or ""
        path = QFileDialog.getExistingDirectory(
            self, tr(self._dialog_title_key), start,
            QFileDialog.ShowDirsOnly | QFileDialog.DontResolveSymlinks
        )
        if path:
            self.set_text(path)

    def text(self) -> str:
        return self.edit.text().strip()

    def set_text(self, value: str) -> None:
        self.edit.setText(value)


class ImageLabel(QLabel):
    """保持纵横比、随控件缩放的图片显示标签（画布随主题明暗）。"""

    MARGIN = 10

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumSize(320, 240)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._pixmap = None
        self._text = "暂无图片"
        self._dark = True
        self._hint_color = Qt.gray
        self.set_dark(True)

    def set_dark(self, dark: bool) -> None:
        """按主题切换画布背景与提示文字颜色。"""
        self._dark = dark
        if dark:
            self.setStyleSheet("background: #1b2027; border-radius: 5px;")
            self._hint_color = Qt.gray
        else:
            self.setStyleSheet("background: #f0f2f5; border-radius: 5px;")
            self._hint_color = Qt.darkGray
        self.update()

    def set_image(self, pixmap: QPixmap | None, text: str = "暂无图片") -> None:
        self._pixmap = pixmap
        self._text = text
        self.update()

    def clear_image(self, text: str = "暂无图片") -> None:
        self.set_image(None, text)

    def _canvas_rect(self):
        rect = self.rect().adjusted(self.MARGIN, self.MARGIN,
                                    -self.MARGIN, -self.MARGIN)
        return rect if rect.width() > 0 and rect.height() > 0 else self.rect()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        canvas = self._canvas_rect()
        if self._pixmap is None or self._pixmap.isNull():
            painter = QPainter(self)
            painter.setPen(self._hint_color)
            painter.drawText(canvas, Qt.AlignCenter, self._text)
            painter.end()
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        target = self._pixmap.scaled(
            canvas.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation
        )
        x = canvas.x() + (canvas.width() - target.width()) // 2
        y = canvas.y() + (canvas.height() - target.height()) // 2
        painter.drawPixmap(x, y, target)
        painter.end()
