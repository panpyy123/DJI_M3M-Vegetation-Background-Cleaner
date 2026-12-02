"""主题：正式克制的浅色/深色两套样式表 + Windows 系统深色模式检测。

设计原则（科研仪器 / 专业软件风格，低饱和中性灰蓝配色，无刺眼鲜艳色）：
- 浅色：冷灰底色 (#eef1f4) + 纯白卡片 (#ffffff) + 深石板灰蓝强调 (#2b3e50 / #3b556e)
- 深色：墨岩底色 (#171a1f) + 深灰卡片 (#20252c) + 柔和钢蓝强调 (#587694)
- 所有输入控件等高对齐，标签页采用克制的底部强调线，无高饱和色块。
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
    font-family: "Microsoft YaHei UI", "Segoe UI", "Microsoft YaHei", sans-serif;
    font-size: 9pt;
    color: #242b33;
    background: #eef1f4;
}
QMainWindow { background: #eef1f4; }
QDialog { background: #f6f7f9; }

/* ---------------- 菜单 ---------------- */
QMenuBar { background: #ffffff; border-bottom: 1px solid #dfe3e8; padding: 2px 6px; }
QMenuBar::item { padding: 5px 10px; border-radius: 4px; background: transparent; color: #242b33; }
QMenuBar::item:selected { background: #e8edf2; color: #1e293b; }
QMenu { background: #ffffff; border: 1px solid #d5dbe2; border-radius: 5px; padding: 4px; }
QMenu::item { padding: 5px 24px 5px 12px; border-radius: 4px; }
QMenu::item:selected { background: #e8edf2; color: #1e293b; }
QMenu::separator { height: 1px; background: #e4e8ed; margin: 4px 8px; }

QToolTip {
    background: #ffffff; color: #242b33;
    border: 1px solid #c5cdd6; border-radius: 4px; padding: 6px 9px;
}

/* ---------------- 分组卡片 ---------------- */
QGroupBox {
    background: #ffffff;
    border: 1px solid #dce1e7;
    border-radius: 6px;
    margin-top: 15px;
    padding: 14px 12px 12px 12px;
    font-weight: 600;
}
QGroupBox > QWidget, FolderRow { background: transparent; }
QScrollArea > QWidget > QWidget { background: #ffffff; }
QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 5px;
    color: #2c3a47;
    background: transparent;
}

/* ---------------- 标签 ---------------- */
QLabel { background: transparent; }
QLabel#hintLabel { color: #687380; font-size: 8.5pt; }

/* ---------------- 输入控件 ---------------- */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    background: #ffffff;
    border: 1px solid #c9d1da;
    border-radius: 4px;
    padding: 3px 8px;
    min-height: 22px;
    selection-background-color: #d3dde8;
    selection-color: #1c2630;
}
QLineEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover, QComboBox:hover {
    border-color: #9aa7b6;
}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {
    border-color: #3b556e;
}
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled,
QComboBox:disabled { background: #f2f4f7; color: #95a0ac; border-color: #dfe4ea; }

QSpinBox::up-button, QDoubleSpinBox::up-button {
    width: 18px; background: #f4f6f8;
    border-left: 1px solid #dfe4ea; border-top-right-radius: 3px;
}
QSpinBox::down-button, QDoubleSpinBox::down-button {
    width: 18px; background: #f4f6f8;
    border-left: 1px solid #dfe4ea; border-bottom-right-radius: 3px;
}
QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {
    background: #e7ecf1;
}

QComboBox::drop-down { border: none; width: 22px; }
QComboBox QAbstractItemView {
    background: #ffffff;
    border: 1px solid #c9d1da;
    border-radius: 4px;
    selection-background-color: #e6ecf2;
    selection-color: #1e293b;
    outline: none;
}
QComboBox QAbstractItemView::item { min-height: 24px; padding: 3px 8px; }

/* ---------------- 复选框 ---------------- */
QCheckBox { spacing: 7px; background: transparent; }
QCheckBox::indicator {
    width: 15px; height: 15px;
    border: 1.5px solid #aeb8c4;
    border-radius: 3px;
    background: #ffffff;
}
QCheckBox::indicator:hover { border-color: #3b556e; }
QCheckBox::indicator:checked {
    background: #334a60;
    border-color: #334a60;
    %(check_extra)s
}
QCheckBox::indicator:disabled {
    background: #eef1f4; border-color: #d5dbe2;
}
QCheckBox:disabled { color: #95a0ac; }

/* ---------------- 按钮 ---------------- */
QPushButton {
    background: #ffffff;
    color: #2c3540;
    border: 1px solid #c9d1da;
    border-radius: 4px;
    padding: 6px 14px;
    min-height: 20px;
}
QPushButton:hover { background: #f4f6f9; border-color: #a6b2bf; }
QPushButton:pressed { background: #e8edf2; }
QPushButton:disabled { color: #9aa4b0; background: #f2f4f7; border-color: #e0e5eb; }

QPushButton#primaryButton {
    background: #2b3e50;
    color: #ffffff;
    border: 1px solid #2b3e50;
    font-weight: 600;
    font-size: 9.5pt;
    padding: 7px 24px;
    border-radius: 4px;
}
QPushButton#primaryButton:hover { background: #364d63; border-color: #364d63; }
QPushButton#primaryButton:pressed { background: #223242; }
QPushButton#primaryButton:disabled {
    background: #a9b5c1; border-color: #a9b5c1; color: #f2f5f7;
}

QPushButton#dangerButton {
    background: #ffffff;
    color: #7c3f3f;
    border: 1px solid #d7c7c7;
    padding: 7px 16px;
    border-radius: 4px;
}
QPushButton#dangerButton:hover { background: #f8f2f2; border-color: #b58c8c; }
QPushButton#dangerButton:pressed { background: #f0e6e6; }
QPushButton#dangerButton:disabled { color: #b8a5a5; border-color: #e6dddd; background: #f7f6f6; }

/* ---------------- 表格 ---------------- */
QTableWidget {
    background: #ffffff;
    border: 1px solid #dce1e7;
    border-radius: 5px;
    gridline-color: #eef1f4;
    alternate-background-color: #f8f9fb;
    selection-background-color: #e4eaf0;
    selection-color: #1e293b;
}
QTableWidget::item { padding: 3px 6px; border: none; }
QTableWidget::item:selected { background: #e4eaf0; color: #1e293b; }
QHeaderView::section {
    background: #f4f6f8;
    border: none;
    border-bottom: 1px solid #dce1e7;
    padding: 6px 8px;
    font-weight: 600;
    color: #46525e;
}
QTableCornerButton::section { background: #f4f6f8; border: none; }

/* ---------------- 标签页（正式底部指示线） ---------------- */
QTabWidget::pane {
    border: 1px solid #dce1e7;
    border-radius: 6px;
    background: #ffffff;
    top: -1px;
}
QTabBar::tab {
    background: transparent;
    border: none;
    border-bottom: 2px solid transparent;
    padding: 7px 20px;
    margin-right: 4px;
    color: #5e6a77;
}
QTabBar::tab:selected {
    color: #1e2c3a;
    border-bottom: 2px solid #2b3e50;
    font-weight: 600;
}
QTabBar::tab:hover:!selected { color: #2b3e50; background: #eaeef2; }

/* ---------------- 进度条 ---------------- */
QProgressBar {
    background: #ffffff;
    border: 1px solid #c9d1da;
    border-radius: 6px;
    min-height: 13px;
    max-height: 13px;
    text-align: center;
    color: #242b33;
    font-size: 8pt;
}
QProgressBar::chunk { background: #3b556e; border-radius: 5px; }

/* ---------------- 状态栏 ---------------- */
QStatusBar {
    background: #ffffff;
    border-top: 1px solid #dfe3e8;
    padding: 0 8px;
}
QStatusBar::item { border: none; }
QStatusBar QLabel { color: #4f5b67; padding: 0 2px; }

/* ---------------- 日志面板 ---------------- */
QPlainTextEdit#logView {
    background: #f6f8fa;
    color: #374151;
    font-family: Consolas, "Cascadia Mono", "Courier New", monospace;
    font-size: 8.5pt;
    border: 1px solid #dce1e7;
    border-radius: 5px;
    padding: 6px;
    selection-background-color: #d3dde8;
}

/* ---------------- 停靠窗口 ---------------- */
QDockWidget { titlebar-close-icon: none; titlebar-normal-icon: none; }
QDockWidget::title {
    background: #f4f6f8;
    padding: 6px 10px;
    border-bottom: 1px solid #dce1e7;
    color: #2c3a47;
    font-weight: 600;
}

/* ---------------- 滚动条 ---------------- */
QScrollArea { border: none; background: transparent; }
QScrollBar:vertical { background: transparent; width: 9px; margin: 0; }
QScrollBar::handle:vertical {
    background: #c8d0d9; border-radius: 4px; min-height: 30px;
}
QScrollBar::handle:vertical:hover { background: #aeb8c4; }
QScrollBar:horizontal { background: transparent; height: 9px; margin: 0; }
QScrollBar::handle:horizontal {
    background: #c8d0d9; border-radius: 4px; min-width: 30px;
}
QScrollBar::handle:horizontal:hover { background: #aeb8c4; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

/* ---------------- 分割条 ---------------- */
QSplitter::handle { background: transparent; }
QSplitter::handle:horizontal { width: 6px; }
QSplitter::handle:vertical { height: 6px; }
QSplitter::handle:hover { background: #d5dce3; }

/* ---------------- 顶部正式品牌条（深石板灰蓝，庄重克制） ---------------- */
#appHeader {
    background: #24303c;
    border: 1px solid #1e2832;
    border-radius: 6px;
}
#appHeaderTitle {
    color: #f4f7fa; font-size: 11.5pt; font-weight: 600;
    background: transparent;
}
#appHeaderSub {
    color: #a9b7c6; font-size: 8.5pt;
    background: transparent;
}

/* ---------------- 预览图 ---------------- */
#previewTitle { color: #242b33; font-weight: 600; background: transparent; }
"""

_DARK = """
QWidget {
    font-family: "Microsoft YaHei UI", "Segoe UI", "Microsoft YaHei", sans-serif;
    font-size: 9pt;
    color: #d5dce4;
    background: #171a1f;
}
QMainWindow { background: #171a1f; }
QDialog { background: #1c2026; }

/* ---------------- 菜单 ---------------- */
QMenuBar { background: #1c2128; border-bottom: 1px solid #2a313b; padding: 2px 6px; }
QMenuBar::item { padding: 5px 10px; border-radius: 4px; background: transparent; color: #d5dce4; }
QMenuBar::item:selected { background: #293340; color: #eef3f8; }
QMenu { background: #1c2128; border: 1px solid #323a45; border-radius: 5px; padding: 4px; }
QMenu::item { padding: 5px 24px 5px 12px; border-radius: 4px; }
QMenu::item:selected { background: #293340; color: #eef3f8; }
QMenu::separator { height: 1px; background: #2a313b; margin: 4px 8px; }

QToolTip {
    background: #272d36; color: #dce3eb;
    border: 1px solid #414b58; border-radius: 4px; padding: 6px 9px;
}

/* ---------------- 分组卡片 ---------------- */
QGroupBox {
    background: #20252c;
    border: 1px solid #2f3641;
    border-radius: 6px;
    margin-top: 15px;
    padding: 14px 12px 12px 12px;
    font-weight: 600;
}
QGroupBox > QWidget, FolderRow { background: transparent; }
QScrollArea > QWidget > QWidget { background: #20252c; }
QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 5px;
    color: #c2cedb;
    background: transparent;
}

/* ---------------- 标签 ---------------- */
QLabel { background: transparent; }
QLabel#hintLabel { color: #8c97a4; font-size: 8.5pt; }

/* ---------------- 输入控件 ---------------- */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    background: #191e25;
    border: 1px solid #37404c;
    border-radius: 4px;
    padding: 3px 8px;
    min-height: 22px;
    selection-background-color: #34475c;
    color: #d5dce4;
}
QLineEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover, QComboBox:hover {
    border-color: #4f5d6e;
}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {
    border-color: #6482a0;
}
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled,
QComboBox:disabled { background: #232830; color: #6c7684; border-color: #2e3540; }

QSpinBox::up-button, QDoubleSpinBox::up-button {
    width: 18px; background: #252b34;
    border-left: 1px solid #323a45; border-top-right-radius: 3px;
}
QSpinBox::down-button, QDoubleSpinBox::down-button {
    width: 18px; background: #252b34;
    border-left: 1px solid #323a45; border-bottom-right-radius: 3px;
}
QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {
    background: #2e3641;
}

QComboBox::drop-down { border: none; width: 22px; }
QComboBox QAbstractItemView {
    background: #1c2128;
    border: 1px solid #37404c;
    border-radius: 4px;
    selection-background-color: #2a3644;
    selection-color: #eef3f8;
    outline: none;
    color: #d5dce4;
}
QComboBox QAbstractItemView::item { min-height: 24px; padding: 3px 8px; }

/* ---------------- 复选框 ---------------- */
QCheckBox { spacing: 7px; background: transparent; }
QCheckBox::indicator {
    width: 15px; height: 15px;
    border: 1.5px solid #4c5664;
    border-radius: 3px;
    background: #191e25;
}
QCheckBox::indicator:hover { border-color: #6482a0; }
QCheckBox::indicator:checked {
    background: #4b6884;
    border-color: #4b6884;
    %(check_extra)s
}
QCheckBox::indicator:disabled {
    background: #232830; border-color: #323a45;
}
QCheckBox:disabled { color: #6c7684; }

/* ---------------- 按钮 ---------------- */
QPushButton {
    background: #252b34;
    color: #d5dce4;
    border: 1px solid #39424e;
    border-radius: 4px;
    padding: 6px 14px;
    min-height: 20px;
}
QPushButton:hover { background: #2d3540; border-color: #4f5c6c; }
QPushButton:pressed { background: #21262e; }
QPushButton:disabled { color: #6c7684; background: #22272f; border-color: #2f3641; }

QPushButton#primaryButton {
    background: #3a5168;
    color: #f4f7fa;
    border: 1px solid #455e77;
    font-weight: 600;
    font-size: 9.5pt;
    padding: 7px 24px;
    border-radius: 4px;
}
QPushButton#primaryButton:hover { background: #46607a; border-color: #53718e; }
QPushButton#primaryButton:pressed { background: #314558; }
QPushButton#primaryButton:disabled {
    background: #2f3842; border-color: #37404c; color: #7e8b99;
}

QPushButton#dangerButton {
    background: #252b34;
    color: #c89898;
    border: 1px solid #524042;
    padding: 7px 16px;
    border-radius: 4px;
}
QPushButton#dangerButton:hover { background: #312729; border-color: #775558; }
QPushButton#dangerButton:pressed { background: #2a2123; }
QPushButton#dangerButton:disabled { color: #736062; border-color: #3c3234; }

/* ---------------- 表格 ---------------- */
QTableWidget {
    background: #20252c;
    border: 1px solid #2f3641;
    border-radius: 5px;
    gridline-color: #29303a;
    alternate-background-color: #232931;
    selection-background-color: #2a3644;
    selection-color: #eef3f8;
}
QTableWidget::item { padding: 3px 6px; border: none; }
QTableWidget::item:selected { background: #2a3644; color: #eef3f8; }
QHeaderView::section {
    background: #252b34;
    border: none;
    border-bottom: 1px solid #2f3641;
    padding: 6px 8px;
    font-weight: 600;
    color: #aab5c2;
}
QTableCornerButton::section { background: #252b34; border: none; }

/* ---------------- 标签页 ---------------- */
QTabWidget::pane {
    border: 1px solid #2f3641;
    border-radius: 6px;
    background: #20252c;
    top: -1px;
}
QTabBar::tab {
    background: transparent;
    border: none;
    border-bottom: 2px solid transparent;
    padding: 7px 20px;
    margin-right: 4px;
    color: #8c97a4;
}
QTabBar::tab:selected {
    color: #e6edf3;
    border-bottom: 2px solid #6482a0;
    font-weight: 600;
}
QTabBar::tab:hover:!selected { color: #d5dce4; background: #252b34; }

/* ---------------- 进度条 ---------------- */
QProgressBar {
    background: #191e25;
    border: 1px solid #37404c;
    border-radius: 6px;
    min-height: 13px;
    max-height: 13px;
    text-align: center;
    color: #d5dce4;
    font-size: 8pt;
}
QProgressBar::chunk { background: #587694; border-radius: 5px; }

/* ---------------- 状态栏 ---------------- */
QStatusBar {
    background: #1c2128;
    border-top: 1px solid #2a313b;
    padding: 0 8px;
}
QStatusBar::item { border: none; }
QStatusBar QLabel { color: #a7b2bf; padding: 0 2px; }

/* ---------------- 日志面板 ---------------- */
QPlainTextEdit#logView {
    background: #10141a;
    color: #c8d0da;
    font-family: Consolas, "Cascadia Mono", "Courier New", monospace;
    font-size: 8.5pt;
    border: 1px solid #2a313b;
    border-radius: 5px;
    padding: 6px;
    selection-background-color: #34475c;
}

/* ---------------- 停靠窗口 ---------------- */
QDockWidget { titlebar-close-icon: none; titlebar-normal-icon: none; }
QDockWidget::title {
    background: #252b34;
    padding: 6px 10px;
    border-bottom: 1px solid #2f3641;
    color: #d5dce4;
    font-weight: 600;
}

/* ---------------- 滚动条 ---------------- */
QScrollArea { border: none; background: transparent; }
QScrollBar:vertical { background: transparent; width: 9px; margin: 0; }
QScrollBar::handle:vertical {
    background: #434d5a; border-radius: 4px; min-height: 30px;
}
QScrollBar::handle:vertical:hover { background: #556170; }
QScrollBar:horizontal { background: transparent; height: 9px; margin: 0; }
QScrollBar::handle:horizontal {
    background: #434d5a; border-radius: 4px; min-width: 30px;
}
QScrollBar::handle:horizontal:hover { background: #556170; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

/* ---------------- 分割条 ---------------- */
QSplitter::handle { background: transparent; }
QSplitter::handle:horizontal { width: 6px; }
QSplitter::handle:vertical { height: 6px; }
QSplitter::handle:hover { background: #37404c; }

/* ---------------- 顶部正式品牌条 ---------------- */
#appHeader {
    background: #1f2630;
    border: 1px solid #2f3846;
    border-radius: 6px;
}
#appHeaderTitle {
    color: #eef3f8; font-size: 11.5pt; font-weight: 600;
    background: transparent;
}
#appHeaderSub {
    color: #93a1b2; font-size: 8.5pt;
    background: transparent;
}

/* ---------------- 预览图 ---------------- */
#previewTitle { color: #d5dce4; font-weight: 600; background: transparent; }
"""


def build_stylesheet(theme: str = THEME_LIGHT,
                     check_image: str | None = None) -> str:
    """构建样式表；check_image 为复选框勾选图标（PNG）的本地路径。"""
    template = _DARK if theme == THEME_DARK else _LIGHT
    extra = f"image: url({check_image});" if check_image else ""
    return template % {"check_extra": extra}
