"""主题：浅色/深色两套样式表 + Windows 系统深色模式检测。

布局原则（两套主题共用）：
- 白色/深色卡片配背景底色，边界清晰；
- 组框标题完全位于边框上方，绝不压线跨色块；
- 所有输入控件同高度、同圆角，视觉对齐；
- 复选框使用运行时生成的勾选图标（check.png）。
"""
from __future__ import annotations

__all__ = [
    "THEME_AUTO", "THEME_LIGHT", "THEME_DARK", "THEME_LABELS",
    "detect_system_dark", "resolve_theme", "build_stylesheet",
]

THEME_AUTO = "auto"
THEME_LIGHT = "light"
THEME_DARK = "dark"
THEME_LABELS = {
    THEME_AUTO: "theme.auto",
    THEME_LIGHT: "theme.light",
    THEME_DARK: "theme.dark",
}


def detect_system_dark() -> bool:
    """读取 Windows 个性化设置：AppsUseLightTheme == 0 表示系统深色。"""
    try:
        import winreg
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return int(value) == 0
    except Exception:
        return False


def resolve_theme(pref: str = THEME_AUTO) -> str:
    """把用户偏好（auto/light/dark）解析为实际主题（light/dark）。"""
    if pref == THEME_LIGHT:
        return THEME_LIGHT
    if pref == THEME_DARK:
        return THEME_DARK
    return THEME_DARK if detect_system_dark() else THEME_LIGHT


_LIGHT = """
QWidget {
    font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", sans-serif;
    font-size: 9pt;
    color: #2b3138;
    background: #eef1f4;
}
QMainWindow { background: #eef1f4; }
QDialog { background: #ffffff; }

/* ---------------- 菜单 ---------------- */
QMenuBar { background: #ffffff; border-bottom: 1px solid #e2e6ea; padding: 2px 4px; }
QMenuBar::item { padding: 5px 10px; border-radius: 4px; background: transparent; }
QMenuBar::item:selected { background: #e3f2e5; color: #1b5e20; }
QMenu { background: #ffffff; border: 1px solid #d8dde3; border-radius: 6px; padding: 4px; }
QMenu::item { padding: 5px 24px 5px 12px; border-radius: 4px; }
QMenu::item:selected { background: #e3f2e5; color: #1b5e20; }
QMenu::separator { height: 1px; background: #e2e6ea; margin: 4px 8px; }

QToolTip {
    background: #ffffff; color: #2b3138;
    border: 1px solid #c6ced8; border-radius: 4px; padding: 5px 8px;
}

/* ---------------- 分组卡片 ---------------- */
QGroupBox {
    background: #ffffff;
    border: 1px solid #d8dde3;
    border-radius: 8px;
    margin-top: 16px;
    padding: 14px 12px 12px 12px;
    font-weight: 600;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 4px;
    color: #1b5e20;
    background: transparent;
}

/* ---------------- 标签 ---------------- */
QLabel { background: transparent; }
QLabel#hintLabel { color: #7a8490; }

/* ---------------- 输入控件 ---------------- */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    background: #ffffff;
    border: 1px solid #c6ced8;
    border-radius: 5px;
    padding: 3px 8px;
    min-height: 22px;
    selection-background-color: #b7dfc0;
}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {
    border-color: #2e7d32;
}
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled,
QComboBox:disabled { background: #f1f4f6; color: #9aa1a8; }

QSpinBox::up-button, QDoubleSpinBox::up-button {
    width: 18px; background: #f2f5f7;
    border-left: 1px solid #dde2e8; border-top-right-radius: 4px;
}
QSpinBox::down-button, QDoubleSpinBox::down-button {
    width: 18px; background: #f2f5f7;
    border-left: 1px solid #dde2e8; border-bottom-right-radius: 4px;
}
QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {
    background: #e8edf2;
}

QComboBox::drop-down { border: none; width: 22px; }
QComboBox QAbstractItemView {
    background: #ffffff;
    border: 1px solid #c6ced8;
    border-radius: 5px;
    selection-background-color: #e3f2e5;
    selection-color: #1b5e20;
    outline: none;
}
QComboBox QAbstractItemView::item { min-height: 24px; padding: 3px 8px; }

/* ---------------- 复选框 ---------------- */
QCheckBox { spacing: 7px; background: transparent; }
QCheckBox::indicator {
    width: 16px; height: 16px;
    border: 1.5px solid #b6bfc9;
    border-radius: 4px;
    background: #ffffff;
}
QCheckBox::indicator:hover { border-color: #2e7d32; }
QCheckBox::indicator:checked {
    background: #2e7d32;
    border-color: #2e7d32;
    %(check_extra)s
}
QCheckBox::indicator:disabled {
    background: #eef1f4; border-color: #d5dbe1;
}
QCheckBox:disabled { color: #9aa1a8; }

/* ---------------- 按钮 ---------------- */
QPushButton {
    background: #ffffff;
    border: 1px solid #c6ced8;
    border-radius: 5px;
    padding: 6px 14px;
    min-height: 20px;
}
QPushButton:hover { background: #f3f6f9; border-color: #aeb9c4; }
QPushButton:pressed { background: #e8edf2; }
QPushButton:disabled { color: #9aa1a8; background: #f1f4f6; border-color: #dde2e8; }

QPushButton#primaryButton {
    background: #2e7d32;
    color: #ffffff;
    border: 1px solid #2e7d32;
    font-weight: 700;
    font-size: 10pt;
    padding: 8px 28px;
    border-radius: 5px;
}
QPushButton#primaryButton:hover { background: #388e3c; border-color: #388e3c; }
QPushButton#primaryButton:pressed { background: #276a2b; }
QPushButton#primaryButton:disabled {
    background: #b9cab9; border-color: #b9cab9; color: #f2f5f2;
}

QPushButton#dangerButton {
    background: #ffffff;
    color: #c62828;
    border: 1px solid #e0b4b4;
    padding: 8px 18px;
    border-radius: 5px;
}
QPushButton#dangerButton:hover { background: #fdf0f0; border-color: #c62828; }
QPushButton#dangerButton:pressed { background: #f8e0e0; }
QPushButton#dangerButton:disabled { color: #cf9a9a; border-color: #ecd4d4; }

/* ---------------- 表格 ---------------- */
QTableWidget {
    background: #ffffff;
    border: 1px solid #d8dde3;
    border-radius: 6px;
    gridline-color: #eef1f4;
    alternate-background-color: #f7faf9;
    selection-background-color: #dceadf;
    selection-color: #1b5e20;
}
QTableWidget::item { padding: 3px 6px; border: none; }
QTableWidget::item:selected { background: #dceadf; color: #1b5e20; }
QHeaderView::section {
    background: #f2f5f7;
    border: none;
    border-bottom: 1px solid #d8dde3;
    padding: 6px 8px;
    font-weight: 600;
    color: #4a5560;
}
QTableCornerButton::section { background: #f2f5f7; border: none; }

/* ---------------- 标签页 ---------------- */
QTabWidget::pane {
    border: 1px solid #d8dde3;
    border-radius: 8px;
    background: #ffffff;
    top: -1px;
}
QTabBar::tab {
    background: transparent;
    border: none;
    padding: 7px 22px;
    margin-right: 6px;
    color: #5a6470;
}
QTabBar::tab:selected {
    background: #e3f2e5;
    color: #1b5e20;
    font-weight: 600;
}
QTabBar::tab:hover:!selected { background: #e8edf2; }

/* ---------------- 进度条 ---------------- */
QProgressBar {
    background: #ffffff;
    border: 1px solid #c6ced8;
    border-radius: 7px;
    min-height: 14px;
    max-height: 14px;
    text-align: center;
    color: #2b3138;
    font-size: 8pt;
}
QProgressBar::chunk { background: #2e7d32; border-radius: 6px; }

/* ---------------- 状态栏 ---------------- */
QStatusBar {
    background: #ffffff;
    border-top: 1px solid #e2e6ea;
    padding: 0 6px;
}
QStatusBar::item { border: none; }
QStatusBar QLabel { color: #4a5560; padding: 0 2px; }

/* ---------------- 日志面板（浅色） ---------------- */
QPlainTextEdit#logView {
    background: #f6f8fa;
    color: #374151;
    font-family: Consolas, "Courier New", monospace;
    font-size: 8.5pt;
    border: 1px solid #d8dde3;
    border-radius: 6px;
    padding: 6px;
    selection-background-color: #b7dfc0;
}

/* ---------------- 停靠窗口 ---------------- */
QDockWidget { titlebar-close-icon: none; titlebar-normal-icon: none; }
QDockWidget::title {
    background: #f2f5f7;
    padding: 6px 10px;
    border-bottom: 1px solid #d8dde3;
    color: #2b3138;
    font-weight: 600;
}

/* ---------------- 滚动条 ---------------- */
QScrollArea { border: none; background: transparent; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 0; }
QScrollBar::handle:vertical {
    background: #c6ced8; border-radius: 5px; min-height: 30px;
}
QScrollBar::handle:vertical:hover { background: #a9b4c0; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 0; }
QScrollBar::handle:horizontal {
    background: #c6ced8; border-radius: 5px; min-width: 30px;
}
QScrollBar::handle:horizontal:hover { background: #a9b4c0; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

/* ---------------- 分割条 ---------------- */
QSplitter::handle { background: transparent; }
QSplitter::handle:horizontal { width: 6px; }
QSplitter::handle:vertical { height: 6px; }
QSplitter::handle:hover { background: #d5dbe1; }

/* ---------------- 顶部品牌条 ---------------- */
#appHeader {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                                stop:0 #1b5e20, stop:1 #388e3c);
    border-radius: 8px;
}
#appHeaderTitle {
    color: #ffffff; font-size: 12pt; font-weight: 700;
    background: transparent;
}
#appHeaderSub {
    color: #d7ecd9; font-size: 8.5pt;
    background: transparent;
}

/* ---------------- 预览图 ---------------- */
#previewTitle { color: #2b3138; font-weight: 600; background: transparent; }
"""

_DARK = """
QWidget {
    font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", sans-serif;
    font-size: 9pt;
    color: #d8dee6;
    background: #171a1f;
}
QMainWindow { background: #171a1f; }
QDialog { background: #20252c; }

/* ---------------- 菜单 ---------------- */
QMenuBar { background: #1c2128; border-bottom: 1px solid #2a323b; padding: 2px 4px; }
QMenuBar::item { padding: 5px 10px; border-radius: 4px; background: transparent; }
QMenuBar::item:selected { background: #26372c; color: #a5d6a7; }
QMenu { background: #1c2128; border: 1px solid #333b45; border-radius: 6px; padding: 4px; }
QMenu::item { padding: 5px 24px 5px 12px; border-radius: 4px; }
QMenu::item:selected { background: #26372c; color: #a5d6a7; }
QMenu::separator { height: 1px; background: #2a323b; margin: 4px 8px; }

QToolTip {
    background: #2b323c; color: #d8dee6;
    border: 1px solid #454f5b; border-radius: 4px; padding: 5px 8px;
}

/* ---------------- 分组卡片 ---------------- */
QGroupBox {
    background: #20252c;
    border: 1px solid #333b45;
    border-radius: 8px;
    margin-top: 16px;
    padding: 14px 12px 12px 12px;
    font-weight: 600;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 4px;
    color: #a5d6a7;
    background: transparent;
}

/* ---------------- 标签 ---------------- */
QLabel { background: transparent; }
QLabel#hintLabel { color: #8a94a0; }

/* ---------------- 输入控件 ---------------- */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    background: #1a1f26;
    border: 1px solid #3a434e;
    border-radius: 5px;
    padding: 3px 8px;
    min-height: 22px;
    selection-background-color: #2c5a38;
    color: #d8dee6;
}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {
    border-color: #4caf50;
}
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled,
QComboBox:disabled { background: #23282f; color: #6b7683; }

QSpinBox::up-button, QDoubleSpinBox::up-button {
    width: 18px; background: #262c34;
    border-left: 1px solid #333b45; border-top-right-radius: 4px;
}
QSpinBox::down-button, QDoubleSpinBox::down-button {
    width: 18px; background: #262c34;
    border-left: 1px solid #333b45; border-bottom-right-radius: 4px;
}
QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {
    background: #2e3640;
}

QComboBox::drop-down { border: none; width: 22px; }
QComboBox QAbstractItemView {
    background: #1c2128;
    border: 1px solid #3a434e;
    border-radius: 5px;
    selection-background-color: #26372c;
    selection-color: #a5d6a7;
    outline: none;
    color: #d8dee6;
}
QComboBox QAbstractItemView::item { min-height: 24px; padding: 3px 8px; }

/* ---------------- 复选框 ---------------- */
QCheckBox { spacing: 7px; background: transparent; }
QCheckBox::indicator {
    width: 16px; height: 16px;
    border: 1.5px solid #4a5560;
    border-radius: 4px;
    background: #1a1f26;
}
QCheckBox::indicator:hover { border-color: #4caf50; }
QCheckBox::indicator:checked {
    background: #4caf50;
    border-color: #4caf50;
    %(check_extra)s
}
QCheckBox::indicator:disabled {
    background: #23282f; border-color: #333b45;
}
QCheckBox:disabled { color: #6b7683; }

/* ---------------- 按钮 ---------------- */
QPushButton {
    background: #262c34;
    border: 1px solid #3a434e;
    border-radius: 5px;
    padding: 6px 14px;
    min-height: 20px;
}
QPushButton:hover { background: #2e3640; border-color: #4a5560; }
QPushButton:pressed { background: #23282f; }
QPushButton:disabled { color: #6b7683; background: #23282f; border-color: #333b45; }

QPushButton#primaryButton {
    background: #2e7d32;
    color: #ffffff;
    border: 1px solid #2e7d32;
    font-weight: 700;
    font-size: 10pt;
    padding: 8px 28px;
    border-radius: 5px;
}
QPushButton#primaryButton:hover { background: #388e3c; border-color: #388e3c; }
QPushButton#primaryButton:pressed { background: #276a2b; }
QPushButton#primaryButton:disabled {
    background: #3a4a3c; border-color: #3a4a3c; color: #9fb3a1;
}

QPushButton#dangerButton {
    background: #262c34;
    color: #ef7b7b;
    border: 1px solid #5c3a3a;
    padding: 8px 18px;
    border-radius: 5px;
}
QPushButton#dangerButton:hover { background: #3a2626; border-color: #c62828; }
QPushButton#dangerButton:pressed { background: #331f1f; }
QPushButton#dangerButton:disabled { color: #8a5f5f; border-color: #463434; }

/* ---------------- 表格 ---------------- */
QTableWidget {
    background: #20252c;
    border: 1px solid #333b45;
    border-radius: 6px;
    gridline-color: #2a323b;
    alternate-background-color: #232930;
    selection-background-color: #243b2c;
    selection-color: #a5d6a7;
}
QTableWidget::item { padding: 3px 6px; border: none; }
QTableWidget::item:selected { background: #243b2c; color: #a5d6a7; }
QHeaderView::section {
    background: #262c34;
    border: none;
    border-bottom: 1px solid #333b45;
    padding: 6px 8px;
    font-weight: 600;
    color: #aab4bf;
}
QTableCornerButton::section { background: #262c34; border: none; }

/* ---------------- 标签页 ---------------- */
QTabWidget::pane {
    border: 1px solid #333b45;
    border-radius: 8px;
    background: #20252c;
    top: -1px;
}
QTabBar::tab {
    background: transparent;
    border: none;
    padding: 7px 22px;
    margin-right: 6px;
    color: #8a94a0;
}
QTabBar::tab:selected {
    background: #26372c;
    color: #a5d6a7;
    font-weight: 600;
}
QTabBar::tab:hover:!selected { background: #262c34; }

/* ---------------- 进度条 ---------------- */
QProgressBar {
    background: #1a1f26;
    border: 1px solid #3a434e;
    border-radius: 7px;
    min-height: 14px;
    max-height: 14px;
    text-align: center;
    color: #d8dee6;
    font-size: 8pt;
}
QProgressBar::chunk { background: #4caf50; border-radius: 6px; }

/* ---------------- 状态栏 ---------------- */
QStatusBar {
    background: #1c2128;
    border-top: 1px solid #2a323b;
    padding: 0 6px;
}
QStatusBar::item { border: none; }
QStatusBar QLabel { color: #aab4bf; padding: 0 2px; }

/* ---------------- 日志面板 ---------------- */
QPlainTextEdit#logView {
    background: #10141a;
    color: #c8d0da;
    font-family: Consolas, "Courier New", monospace;
    font-size: 8.5pt;
    border: 1px solid #2a323b;
    border-radius: 6px;
    padding: 6px;
    selection-background-color: #2e7d32;
}

/* ---------------- 停靠窗口 ---------------- */
QDockWidget { titlebar-close-icon: none; titlebar-normal-icon: none; }
QDockWidget::title {
    background: #262c34;
    padding: 6px 10px;
    border-bottom: 1px solid #333b45;
    color: #d8dee6;
    font-weight: 600;
}

/* ---------------- 滚动条 ---------------- */
QScrollArea { border: none; background: transparent; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 0; }
QScrollBar::handle:vertical {
    background: #454f5b; border-radius: 5px; min-height: 30px;
}
QScrollBar::handle:vertical:hover { background: #545f6d; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 0; }
QScrollBar::handle:horizontal {
    background: #454f5b; border-radius: 5px; min-width: 30px;
}
QScrollBar::handle:horizontal:hover { background: #545f6d; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

/* ---------------- 分割条 ---------------- */
QSplitter::handle { background: transparent; }
QSplitter::handle:horizontal { width: 6px; }
QSplitter::handle:vertical { height: 6px; }
QSplitter::handle:hover { background: #3a434e; }

/* ---------------- 顶部品牌条 ---------------- */
#appHeader {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                                stop:0 #1b5e20, stop:1 #388e3c);
    border-radius: 8px;
}
#appHeaderTitle {
    color: #ffffff; font-size: 12pt; font-weight: 700;
    background: transparent;
}
#appHeaderSub {
    color: #d7ecd9; font-size: 8.5pt;
    background: transparent;
}

/* ---------------- 预览图 ---------------- */
#previewTitle { color: #d8dee6; font-weight: 600; background: transparent; }
"""


def build_stylesheet(theme: str = THEME_LIGHT,
                     check_image: str | None = None) -> str:
    """构建样式表；check_image 为复选框勾选图标（PNG）的本地路径。"""
    template = _DARK if theme == THEME_DARK else _LIGHT
    extra = f"image: url({check_image});" if check_image else ""
    return template % {"check_extra": extra}
