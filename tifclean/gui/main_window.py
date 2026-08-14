"""主窗口：文件列表 + 参数面板 + 批量处理 + 日志 + 预览。

- 全部界面文本经 i18n.tr() 渲染，支持中英文实时切换；
- 主题跟随 Windows 深色模式（可手动覆盖）；
- 日志与提示中的本机路径经 privacy.redact() 脱敏。
"""
from __future__ import annotations

import logging
import os
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup, QKeySequence, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDoubleSpinBox,
    QDockWidget, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView,
    QInputDialog, QLabel, QMainWindow, QMenuBar, QMessageBox, QPlainTextEdit,
    QProgressBar, QPushButton, QScrollArea, QSpinBox,
    QSplitter, QTabWidget, QTableWidget, QTableWidgetItem, QVBoxLayout,
    QWidget,
)

from .. import COPYRIGHT, __version__
from ..batch import batch_files_in_dir
from ..config import AppConfig
from ..i18n import (LANG_LABELS, SUPPORTED, get_language, method_label,
                    set_language, stage_label, tr)
from ..params import METHOD_ADAPTIVE, METHOD_STANDARD_OTSU, ProcessingParams
from ..privacy import redact
from .icons import app_icon
from .style import (THEME_AUTO, THEME_DARK, THEME_LABELS, THEME_LIGHT,
                    build_stylesheet, detect_system_dark, resolve_theme)
from .widgets import FolderRow, ImageLabel
from .worker import (STATUS_CANCELLED, STATUS_FAIL, STATUS_OK, STATUS_RUNNING,
                     BatchWorker)

log = logging.getLogger(__name__)

STATUS_WAIT = "wait"

_STATUS_KEYS = {
    STATUS_WAIT: "status.wait",
    STATUS_RUNNING: "status.running",
    STATUS_OK: "status.ok",
    STATUS_FAIL: "status.fail",
    STATUS_CANCELLED: "status.cancelled",
}

# 日志面板配色（随主题切换；浅色主题为浅底深字，深色主题为深底浅字）
_LOG_COLORS_DARK_PANEL = {"info": "#d8dee6", "warn": "#e5c07b",
                           "error": "#e06c75", "ok": "#98c379"}
_LOG_COLORS_LIGHT_PANEL = {"info": "#374151", "warn": "#b45309",
                            "error": "#b91c1c", "ok": "#15803d"}
_LOG_TS_DARK = "#6b7a88"
_LOG_TS_LIGHT = "#9ca3af"


def human_size(num: float) -> str:
    if num >= 1 << 30:
        return f"{num / (1 << 30):.2f} GB"
    if num >= 1 << 20:
        return f"{num / (1 << 20):.1f} MB"
    return f"{num / (1 << 10):.0f} KB"


class MainWindow(QMainWindow):
    def __init__(self, check_image: str | None = None, parent=None):
        super().__init__(parent)
        self.config = AppConfig()
        self._check_image = check_image
        self.worker: BatchWorker | None = None
        self._files = []           # [(stem, full_path)]
        self._previews = {}        # stem -> {"preview": path, "overview": path}
        self._log_entries = []     # [(level, text)] 环形缓冲，供换主题重渲染
        self._current_stem = None
        self._t_start = 0.0
        self._running = False

        data = self.config.data
        self._theme_pref = data.get("theme") or THEME_AUTO
        self._dark = resolve_theme(self._theme_pref) == THEME_DARK

        self._elapsed_timer = QTimer(self)
        self._elapsed_timer.setInterval(1000)
        self._elapsed_timer.timeout.connect(self._update_elapsed)
        self._theme_timer = QTimer(self)
        self._theme_timer.setInterval(3000)
        self._theme_timer.timeout.connect(self._check_system_theme)
        self._theme_timer.start()

        self._build_ui()
        self._apply_theme()
        self._retranslate()
        self._load_config()
        self.refresh_file_list()

    # ==================================================================
    # 界面搭建（只建控件，文本统一在 retranslate 中设置）
    # ==================================================================
    def _build_ui(self) -> None:
        self.resize(1400, 900)
        self.setMinimumSize(1180, 760)
        self.setAcceptDrops(True)

        splitter = QSplitter(Qt.Horizontal)
        splitter.addWidget(self._build_left_panel())
        splitter.addWidget(self._build_right_tabs())
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([860, 520])
        self.setCentralWidget(splitter)

        self._build_menus()

        self.log_dock = QDockWidget(self)
        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("logView")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(3000)
        self.log_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.log_view.setFrameShape(QPlainTextEdit.NoFrame)
        self.log_dock.setWidget(self.log_view)
        self.addDockWidget(Qt.BottomDockWidgetArea, self.log_dock)

        self._build_status_bar()

    def _build_menus(self) -> None:
        menu_bar = QMenuBar(self)
        self.setMenuBar(menu_bar)

        self.file_menu = menu_bar.addMenu("")
        self.act_choose_input = QAction(self)
        self.act_choose_input.setShortcut(QKeySequence("Ctrl+I"))
        self.act_choose_input.triggered.connect(self.input_row.browse)
        self.file_menu.addAction(self.act_choose_input)
        self.act_choose_output = QAction(self)
        self.act_choose_output.setShortcut(QKeySequence("Ctrl+O"))
        self.act_choose_output.triggered.connect(self.output_row.browse)
        self.file_menu.addAction(self.act_choose_output)
        self.act_open_output = QAction(self)
        self.act_open_output.setShortcut(QKeySequence("Ctrl+E"))
        self.act_open_output.triggered.connect(self.open_output_dir)
        self.file_menu.addAction(self.act_open_output)
        self.file_menu.addSeparator()
        self.act_refresh = QAction(self)
        self.act_refresh.setShortcut(QKeySequence("F5"))
        self.act_refresh.triggered.connect(self.refresh_file_list)
        self.file_menu.addAction(self.act_refresh)
        self.file_menu.addSeparator()
        self.act_quit = QAction(self)
        self.act_quit.setShortcut(QKeySequence("Alt+F4"))
        self.act_quit.triggered.connect(self.close)
        self.file_menu.addAction(self.act_quit)

        # ---- 语言：独立顶级菜单，标题恒为 "Language"（任何语言下可识别）----
        self.lang_menu = menu_bar.addMenu("Language")
        self.lang_group = QActionGroup(self)
        self.lang_group.setExclusive(True)
        self.lang_actions = {}
        for code in SUPPORTED:
            act = QAction(LANG_LABELS[code], self)
            act.setCheckable(True)
            act.setData(code)
            act.triggered.connect(
                lambda _checked=False, c=code: self._on_language_changed(c))
            self.lang_group.addAction(act)
            self.lang_menu.addAction(act)
            self.lang_actions[code] = act

        # ---- 视图：主题 ----
        self.view_menu = menu_bar.addMenu("")
        self.theme_menu = self.view_menu.addMenu("")
        self.theme_group = QActionGroup(self)
        self.theme_group.setExclusive(True)
        self.theme_actions = {}
        for code in (THEME_AUTO, THEME_LIGHT, THEME_DARK):
            act = QAction(self)
            act.setCheckable(True)
            act.setData(code)
            act.triggered.connect(
                lambda _checked=False, c=code: self._on_theme_changed(c))
            self.theme_group.addAction(act)
            self.theme_menu.addAction(act)
            self.theme_actions[code] = act

        self.help_menu = menu_bar.addMenu("")
        self.act_help = QAction(self)
        self.act_help.setShortcut(QKeySequence("F1"))
        self.act_help.triggered.connect(self.show_help)
        self.help_menu.addAction(self.act_help)
        self.act_about = QAction(self)
        self.act_about.triggered.connect(self.show_about)
        self.help_menu.addAction(self.act_about)

    def _build_header(self) -> QWidget:
        """顶部品牌条：图标 + 应用名 + 副标题。"""
        header = QWidget()
        header.setObjectName("appHeader")
        header.setFixedHeight(56)
        row = QHBoxLayout(header)
        row.setContentsMargins(14, 6, 14, 6)
        row.setSpacing(12)

        icon_label = QLabel()
        icon_label.setPixmap(app_icon().pixmap(36, 36))
        icon_label.setFixedSize(36, 36)
        icon_label.setStyleSheet("background: transparent;")
        row.addWidget(icon_label)

        text_col = QVBoxLayout()
        text_col.setSpacing(0)
        self.header_title = QLabel()
        self.header_title.setObjectName("appHeaderTitle")
        self.header_subtitle = QLabel()
        self.header_subtitle.setObjectName("appHeaderSub")
        text_col.addWidget(self.header_title)
        text_col.addWidget(self.header_subtitle)
        row.addLayout(text_col)
        row.addStretch(1)
        return header

    def _build_left_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(10)

        # ---- 顶部品牌条 ----
        layout.addWidget(self._build_header())

        # ---- 输入/输出目录 ----
        self.dirs_group = QGroupBox()
        dir_layout = QVBoxLayout(self.dirs_group)
        dir_layout.setSpacing(6)
        self.input_row = FolderRow("dir.input", "dir.input_ph",
                                   "menu.choose_input")
        self.input_row.path_changed.connect(self._on_input_path_changed)
        dir_layout.addWidget(self.input_row)

        out_row_widget = QWidget()
        out_row_layout = QVBoxLayout(out_row_widget)
        out_row_layout.setContentsMargins(0, 0, 0, 0)
        out_row_layout.setSpacing(4)
        self.output_row = FolderRow("dir.output", "dir.output_ph",
                                    "menu.choose_output")
        out_row_layout.addWidget(self.output_row)
        self.auto_output_chk = QCheckBox()
        self.auto_output_chk.setChecked(True)
        self.auto_output_chk.toggled.connect(self._on_auto_output_toggled)
        out_row_layout.addWidget(self.auto_output_chk)
        dir_layout.addWidget(out_row_widget)
        layout.addWidget(self.dirs_group)

        # ---- 文件列表 ----
        self.files_group = QGroupBox()
        files_layout = QVBoxLayout(self.files_group)
        files_layout.setSpacing(6)
        self.table = QTableWidget(0, 3)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(27)
        self.table.setShowGrid(False)
        self.table.setFocusPolicy(Qt.NoFocus)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        header.setMinimumSectionSize(64)
        self.table.cellDoubleClicked.connect(
            lambda row, _col: self._show_preview_for_row(row))
        files_layout.addWidget(self.table)
        self.file_count_label = QLabel()
        self.file_count_label.setObjectName("hintLabel")
        files_layout.addWidget(self.file_count_label)
        layout.addWidget(self.files_group, 1)

        # ---- 操作按钮 ----
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.start_button = QPushButton()
        self.start_button.setObjectName("primaryButton")
        self.start_button.setMinimumWidth(140)
        self.start_button.clicked.connect(self.on_start)
        btn_row.addWidget(self.start_button)

        self.cancel_button = QPushButton()
        self.cancel_button.setObjectName("dangerButton")
        self.cancel_button.setMinimumWidth(84)
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(self.on_cancel)
        btn_row.addWidget(self.cancel_button)

        btn_row.addStretch(1)
        self.open_output_btn = QPushButton()
        self.open_output_btn.setMinimumWidth(116)
        self.open_output_btn.clicked.connect(self.open_output_dir)
        btn_row.addWidget(self.open_output_btn)
        layout.addLayout(btn_row)

        return panel

    def _build_right_tabs(self) -> QWidget:
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_params_tab(), "")
        self.tabs.addTab(self._build_preview_tab(), "")
        return self.tabs

    def _build_params_tab(self) -> QWidget:
        container = QWidget()
        outer = QVBoxLayout(container)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        outer.addWidget(scroll)

        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        # ---- 基本参数 ----
        self.basic_group = QGroupBox()
        grid = QGridLayout(self.basic_group)
        grid.setContentsMargins(4, 6, 4, 4)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(10)
        grid.setColumnStretch(0, 0)
        grid.setColumnStretch(1, 1)

        def _add_label(row: int, tip_key: str = "") -> QLabel:
            label = QLabel()
            label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            if tip_key:
                label.setObjectName(f"_tip_{tip_key}")
            grid.addWidget(label, row, 0)
            return label

        self.label_method = _add_label(0, "tip.method")
        self.method_combo = QComboBox()
        self.method_combo.addItem("", METHOD_STANDARD_OTSU)
        self.method_combo.addItem("", METHOD_ADAPTIVE)
        grid.addWidget(self.method_combo, 0, 1)

        self.label_ndvi = _add_label(1, "tip.ndvi_margin")
        self.ndvi_margin_spin = QDoubleSpinBox()
        self.ndvi_margin_spin.setRange(-0.2, 0.5)
        self.ndvi_margin_spin.setDecimals(3)
        self.ndvi_margin_spin.setSingleStep(0.01)
        self.ndvi_margin_spin.setValue(0.05)
        grid.addWidget(self.ndvi_margin_spin, 1, 1)

        self.label_nir = _add_label(2, "tip.nir_pct")
        self.nir_pct_spin = QDoubleSpinBox()
        self.nir_pct_spin.setRange(0, 50)
        self.nir_pct_spin.setDecimals(1)
        self.nir_pct_spin.setSingleStep(1.0)
        self.nir_pct_spin.setValue(15)
        grid.addWidget(self.nir_pct_spin, 2, 1)

        self.label_minpx = _add_label(3, "tip.min_pixels")
        self.min_pixels_spin = QSpinBox()
        self.min_pixels_spin.setRange(0, 10_000_000)
        self.min_pixels_spin.setSingleStep(10)
        self.min_pixels_spin.setValue(50)
        grid.addWidget(self.min_pixels_spin, 3, 1)

        self.label_workers = _add_label(4, "tip.workers")
        self.workers_spin = QSpinBox()
        self.workers_spin.setRange(1, 32)
        self.workers_spin.setValue(1)
        grid.addWidget(self.workers_spin, 4, 1)
        layout.addWidget(self.basic_group)

        # ---- 高级选项 ----
        self.advanced_group = QGroupBox()
        agrid = QGridLayout(self.advanced_group)
        agrid.setContentsMargins(4, 6, 4, 4)
        agrid.setHorizontalSpacing(12)
        agrid.setVerticalSpacing(10)
        agrid.setColumnStretch(0, 0)
        agrid.setColumnStretch(1, 1)

        self.reg_chk = QCheckBox()
        agrid.addWidget(self.reg_chk, 0, 0, Qt.AlignLeft | Qt.AlignVCenter)
        self.max_shift_spin = QDoubleSpinBox()
        self.max_shift_spin.setRange(0.1, 64)
        self.max_shift_spin.setDecimals(1)
        self.max_shift_spin.setValue(8)
        agrid.addWidget(self.max_shift_spin, 0, 1)
        self.reg_chk.toggled.connect(self.max_shift_spin.setEnabled)
        self.max_shift_spin.setEnabled(False)

        self.shadow_chk = QCheckBox()
        agrid.addWidget(self.shadow_chk, 1, 0, Qt.AlignLeft | Qt.AlignVCenter)
        self.shadow_spin = QSpinBox()
        self.shadow_spin.setRange(0, 50)
        self.shadow_spin.setValue(3)
        agrid.addWidget(self.shadow_spin, 1, 1)
        self.shadow_chk.toggled.connect(self.shadow_spin.setEnabled)
        self.shadow_spin.setEnabled(False)

        self.green_chk = QCheckBox()
        agrid.addWidget(self.green_chk, 2, 0, Qt.AlignLeft | Qt.AlignVCenter)
        green_row = QHBoxLayout()
        green_row.setContentsMargins(0, 0, 0, 0)
        green_row.setSpacing(6)
        self.green_threshold_spin = QDoubleSpinBox()
        self.green_threshold_spin.setRange(0.02, 0.50)
        self.green_threshold_spin.setDecimals(2)
        self.green_threshold_spin.setSingleStep(0.01)
        self.green_threshold_spin.setValue(0.02)
        self.green_dilation_spin = QSpinBox()
        self.green_dilation_spin.setRange(0, 50)
        self.green_dilation_spin.setValue(3)
        green_row.addWidget(self.green_threshold_spin, 1)
        green_row.addWidget(self.green_dilation_spin, 1)
        green_widget = QWidget()
        green_widget.setLayout(green_row)
        agrid.addWidget(green_widget, 2, 1)
        self.green_chk.toggled.connect(self.green_threshold_spin.setEnabled)
        self.green_chk.toggled.connect(self.green_dilation_spin.setEnabled)
        self.green_threshold_spin.setEnabled(False)
        self.green_dilation_spin.setEnabled(False)
        layout.addWidget(self.advanced_group)

        # ---- 输出选项 ----
        self.output_group = QGroupBox()
        output_layout = QVBoxLayout(self.output_group)
        self.visuals_chk = QCheckBox()
        self.visuals_chk.setChecked(True)
        output_layout.addWidget(self.visuals_chk)
        self.output_hint = QLabel()
        self.output_hint.setObjectName("hintLabel")
        self.output_hint.setWordWrap(True)
        output_layout.addWidget(self.output_hint)
        layout.addWidget(self.output_group)

        # ---- 预设 ----
        self.preset_group = QGroupBox()
        preset_layout = QHBoxLayout(self.preset_group)
        preset_layout.setSpacing(8)
        self.preset_combo = QComboBox()
        self.preset_combo.setMinimumWidth(140)
        self.preset_combo.currentIndexChanged.connect(self._on_preset_selected)
        preset_layout.addWidget(self.preset_combo, 1)
        self.save_preset_btn = QPushButton()
        self.save_preset_btn.setMinimumWidth(92)
        self.save_preset_btn.clicked.connect(self.save_preset)
        preset_layout.addWidget(self.save_preset_btn)
        self.del_preset_btn = QPushButton()
        self.del_preset_btn.setMinimumWidth(64)
        self.del_preset_btn.clicked.connect(self.delete_preset)
        preset_layout.addWidget(self.del_preset_btn)
        layout.addWidget(self.preset_group)

        layout.addStretch(1)
        scroll.setWidget(content)
        return container

    def _build_preview_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(10, 12, 10, 10)
        layout.setSpacing(8)

        top_row = QHBoxLayout()
        top_row.setSpacing(8)
        self.preview_title = QLabel()
        self.preview_title.setObjectName("previewTitle")
        self.preview_title.setTextInteractionFlags(Qt.TextSelectableByMouse)
        top_row.addWidget(self.preview_title, 1)
        self.preview_combo = QComboBox()
        self.preview_combo.setMinimumWidth(230)
        self.preview_combo.addItem("", "overview")
        self.preview_combo.addItem("", "preview")
        self.preview_combo.currentIndexChanged.connect(self._reload_preview)
        top_row.addWidget(self.preview_combo)
        layout.addLayout(top_row)

        self.image_label = ImageLabel()
        layout.addWidget(self.image_label, 1)

        self.preview_open_btn = QPushButton()
        self.preview_open_btn.clicked.connect(self.open_output_dir)
        layout.addWidget(self.preview_open_btn, 0, Qt.AlignRight)
        return tab

    def _build_status_bar(self) -> None:
        bar = self.statusBar()
        bar.setSizeGripEnabled(False)
        self.status_label = QLabel()
        bar.addWidget(self.status_label)
        bar.addWidget(QLabel(""), 1)
        self.elapsed_label = QLabel("")
        bar.addWidget(self.elapsed_label)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFixedWidth(200)
        self.progress_bar.setVisible(False)
        bar.addWidget(self.progress_bar)

    # ==================================================================
    # 文本渲染（retranslate）
    # ==================================================================
    def _retranslate(self) -> None:
        self.setWindowTitle(tr("app.title", __version__))

        self.file_menu.setTitle(tr("menu.file"))
        self.view_menu.setTitle(tr("menu.view"))
        self.help_menu.setTitle(tr("menu.help"))
        self.act_choose_input.setText(tr("menu.choose_input"))
        self.act_choose_output.setText(tr("menu.choose_output"))
        self.act_open_output.setText(tr("menu.open_output"))
        self.act_refresh.setText(tr("menu.refresh"))
        self.act_quit.setText(tr("menu.quit"))
        self.act_help.setText(tr("menu.usage"))
        self.act_about.setText(tr("menu.about"))
        # 语言菜单标题保持恒定 "Language"，不做翻译
        self.theme_menu.setTitle(tr("menu.theme"))
        for code, action in self.theme_actions.items():
            action.setText(tr(THEME_LABELS[code]))

        self.header_title.setText(tr("app.brand"))
        self.header_subtitle.setText(
            f"{tr('app.subtitle')}  ·  v{__version__}")

        self.dirs_group.setTitle(tr("group.dirs"))
        self.input_row.retranslate()
        self.output_row.retranslate()
        self.auto_output_chk.setText(tr("dir.auto_output"))

        self.files_group.setTitle(tr("group.files"))
        self.table.setHorizontalHeaderLabels(
            [tr("table.name"), tr("table.status"), tr("table.size")])
        self.start_button.setText(tr("btn.start"))
        self.cancel_button.setText(tr("btn.cancel"))
        self.open_output_btn.setText(tr("btn.open_output"))
        self.preview_open_btn.setText(tr("btn.open_output"))

        self.tabs.setTabText(0, tr("tab.params"))
        self.tabs.setTabText(1, tr("tab.preview"))

        self.basic_group.setTitle(tr("group.basic"))
        self.advanced_group.setTitle(tr("group.advanced"))
        self.output_group.setTitle(tr("group.output"))
        self.preset_group.setTitle(tr("group.presets"))

        self.label_method.setText(tr("param.method"))
        self.label_method.setToolTip(tr("tip.method"))
        self.label_ndvi.setText(tr("param.ndvi_margin"))
        self.label_ndvi.setToolTip(tr("tip.ndvi_margin"))
        self.label_nir.setText(tr("param.nir_pct"))
        self.label_nir.setToolTip(tr("tip.nir_pct"))
        self.label_minpx.setText(tr("param.min_pixels"))
        self.label_minpx.setToolTip(tr("tip.min_pixels"))
        self.label_workers.setText(tr("param.workers"))
        self.label_workers.setToolTip(tr("tip.workers"))

        for i in range(self.method_combo.count()):
            key = self.method_combo.itemData(i)
            self.method_combo.setItemText(i, method_label(key))
        self.min_pixels_spin.setSuffix(tr("unit.pixels"))

        self.reg_chk.setText(tr("adv.registration"))
        self.reg_chk.setToolTip(tr("tip.registration"))
        self.max_shift_spin.setSuffix(tr("unit.pixels"))
        self.max_shift_spin.setToolTip(tr("tip.max_shift"))
        self.shadow_chk.setText(tr("adv.shadow"))
        self.shadow_chk.setToolTip(tr("tip.shadow"))
        self.shadow_spin.setSuffix(tr("unit.pixels"))
        self.shadow_spin.setToolTip(tr("tip.shadow_px"))
        self.green_chk.setText(tr("adv.green"))
        self.green_chk.setToolTip(tr("tip.green"))
        self.green_threshold_spin.setPrefix(tr("adv.threshold_prefix"))
        self.green_threshold_spin.setToolTip(tr("tip.green_th"))
        self.green_dilation_spin.setPrefix(tr("adv.dilation_prefix"))
        self.green_dilation_spin.setSuffix(tr("unit.pixels"))
        self.green_dilation_spin.setToolTip(tr("tip.green_dil"))

        self.visuals_chk.setText(tr("out.visuals"))
        self.output_hint.setText(tr("out.hint"))
        self.save_preset_btn.setText(tr("preset.save"))
        self.del_preset_btn.setText(tr("preset.delete"))
        self._reload_preset_combo()

        self.preview_combo.setItemText(0, tr("preview.overview"))
        self.preview_combo.setItemText(1, tr("preview.gray"))
        if self._current_stem:
            self._reload_preview()
        else:
            self.preview_title.setText(tr("preview.none"))
            self.image_label.clear_image(tr("preview.hint"))

        self.log_dock.setWindowTitle(tr("dock.log"))
        if not self._running:
            self.status_label.setText(tr("status.ready"))

        # 语言菜单勾选态
        current = get_language()
        for code, action in self.lang_actions.items():
            action.setChecked(code == current)

        # 表格状态列按新语言重绘
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 1)
            if item is not None:
                key = item.data(Qt.UserRole) or STATUS_WAIT
                item.setText(tr(_STATUS_KEYS.get(key, "status.wait")))

    # ==================================================================
    # 主题
    # ==================================================================
    def _apply_theme(self) -> None:
        theme = THEME_DARK if self._dark else THEME_LIGHT
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(build_stylesheet(theme, self._check_image))
        if hasattr(self, "image_label"):
            self.image_label.set_dark(self._dark)
        if hasattr(self, "log_view"):
            self._rerender_log()

    def _check_system_theme(self) -> None:
        if self._theme_pref != THEME_AUTO:
            return
        dark = detect_system_dark()
        if dark != self._dark:
            self._dark = dark
            self._apply_theme()

    def _on_theme_changed(self, pref: str) -> None:
        self._theme_pref = pref
        self._dark = resolve_theme(pref) == THEME_DARK
        self._apply_theme()
        for code, action in self.theme_actions.items():
            action.setChecked(code == pref)
        self.config.data["theme"] = pref
        self.config.save()
        self._log("info", tr("log.theme_changed", tr(THEME_LABELS[pref])))

    # ==================================================================
    # 语言
    # ==================================================================
    def _on_language_changed(self, code: str) -> None:
        if code == get_language():
            return
        set_language(code)
        self._retranslate()
        self.refresh_file_list()
        self.config.data["language"] = code
        self.config.save()
        self._log("info", tr("log.lang_changed", LANG_LABELS[code]))

    # ==================================================================
    # 配置读写
    # ==================================================================
    def _load_config(self) -> None:
        data = self.config.data
        if data.get("last_input_dir"):
            self.input_row.set_text(data["last_input_dir"])
        if data.get("last_output_dir"):
            self.output_row.set_text(data["last_output_dir"])
        self.auto_output_chk.setChecked(bool(data.get("auto_output", True)))
        self._on_auto_output_toggled(self.auto_output_chk.isChecked())
        self.apply_params(self.config.params)
        self._reload_preset_combo()
        # 菜单勾选态
        pref = self._theme_pref
        for code, action in self.theme_actions.items():
            action.setChecked(code == pref)
        lang = get_language()
        for code, action in self.lang_actions.items():
            action.setChecked(code == lang)
        if data.get("geometry"):
            try:
                self.restoreGeometry(bytes.fromhex(data["geometry"]))
            except ValueError:
                pass

    def _save_config(self) -> None:
        try:
            self.config.params = self.collect_params()
        except ValueError:
            pass  # 参数非法时不写配置
        self.config.data["last_input_dir"] = self.input_row.text()
        self.config.data["last_output_dir"] = self.output_row.text()
        self.config.data["auto_output"] = self.auto_output_chk.isChecked()
        self.config.data["language"] = get_language()
        self.config.data["theme"] = self._theme_pref
        self.config.data["geometry"] = bytes(self.saveGeometry()).hex()
        self.config.save()

    # ==================================================================
    # 参数收集/应用/预设
    # ==================================================================
    def collect_params(self) -> ProcessingParams:
        params = ProcessingParams(
            ndvi_margin=self.ndvi_margin_spin.value(),
            nir_pct=self.nir_pct_spin.value(),
            min_veg_pixels=self.min_pixels_spin.value(),
            enable_band_registration=self.reg_chk.isChecked(),
            max_shift_pixels=self.max_shift_spin.value(),
            enable_shadow_recovery=self.shadow_chk.isChecked(),
            shadow_recovery_pixels=self.shadow_spin.value(),
            enable_green_artifact_removal=self.green_chk.isChecked(),
            green_excess_threshold=self.green_threshold_spin.value(),
            green_mask_dilation=self.green_dilation_spin.value(),
            save_visuals=self.visuals_chk.isChecked(),
        )
        params.set_method(self.method_combo.currentData())
        return params

    def apply_params(self, params: ProcessingParams) -> None:
        self.method_combo.setCurrentIndex(
            max(0, self.method_combo.findData(params.method)))
        self.ndvi_margin_spin.setValue(params.ndvi_margin)
        self.nir_pct_spin.setValue(params.nir_pct)
        self.min_pixels_spin.setValue(params.min_veg_pixels)
        self.reg_chk.setChecked(params.enable_band_registration)
        self.max_shift_spin.setValue(params.max_shift_pixels)
        self.shadow_chk.setChecked(params.enable_shadow_recovery)
        self.shadow_spin.setValue(params.shadow_recovery_pixels)
        self.green_chk.setChecked(params.enable_green_artifact_removal)
        self.green_threshold_spin.setValue(params.green_excess_threshold)
        self.green_dilation_spin.setValue(params.green_mask_dilation)
        self.visuals_chk.setChecked(params.save_visuals)

    def _reload_preset_combo(self) -> None:
        self.preset_combo.blockSignals(True)
        self.preset_combo.clear()
        self.preset_combo.addItem(tr("preset.placeholder"), None)
        for name in sorted(self.config.presets):
            self.preset_combo.addItem(name, name)
        self.preset_combo.blockSignals(False)

    def _on_preset_selected(self, index: int) -> None:
        name = self.preset_combo.itemData(index)
        if not name:
            return
        data = self.config.presets.get(name)
        if not data:
            return
        self.apply_params(ProcessingParams.from_dict(data))
        self._log("info", tr("log.preset_loaded", name))

    def save_preset(self) -> None:
        name, ok = QInputDialog.getText(
            self, tr("preset.save_title"), tr("preset.name_prompt"),
            text=tr("preset.default_name"))
        name = (name or "").strip()
        if not ok or not name:
            return
        self.config.save_preset(name, self.collect_params())
        self._reload_preset_combo()
        idx = self.preset_combo.findData(name)
        if idx >= 0:
            self.preset_combo.setCurrentIndex(idx)
        self._log("info", tr("log.preset_saved", name))

    def delete_preset(self) -> None:
        name = self.preset_combo.currentData()
        if not name:
            return
        if not self._ask_yes_no(tr("preset.delete_title"),
                                tr("preset.delete_confirm", name)):
            return
        self.config.delete_preset(name)
        self._reload_preset_combo()
        self._log("info", tr("log.preset_deleted", name))

    # ==================================================================
    # 文件列表
    # ==================================================================
    def refresh_file_list(self) -> None:
        if self.worker is not None:
            return
        self.table.setRowCount(0)
        self._files = []
        input_dir = self.input_row.text()
        if not input_dir or not os.path.isdir(input_dir):
            self.file_count_label.setText(tr("files.input_missing"))
            self.status_label.setText(tr("status.ready"))
            return
        total_bytes = 0
        for path in batch_files_in_dir(input_dir):
            stem = os.path.splitext(os.path.basename(path))[0]
            try:
                total_bytes += os.path.getsize(path)
            except OSError:
                pass
            self._files.append((stem, path))
        for stem, path in self._files:
            row = self.table.rowCount()
            self.table.insertRow(row)
            name_item = QTableWidgetItem(stem)
            name_item.setData(Qt.UserRole, path)
            self.table.setItem(row, 0, name_item)
            status_item = QTableWidgetItem()
            status_item.setTextAlignment(Qt.AlignCenter)
            status_item.setData(Qt.UserRole, STATUS_WAIT)
            self.table.setItem(row, 1, status_item)
            try:
                size_text = human_size(os.path.getsize(path))
            except OSError:
                size_text = "?"
            size_item = QTableWidgetItem(size_text)
            size_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.table.setItem(row, 2, size_item)
        if self._files:
            self.file_count_label.setText(
                tr("files.total", len(self._files),
                   human_size(total_bytes)))
            self.status_label.setText(tr("files.found", len(self._files)))
        else:
            self.file_count_label.setText(tr("files.empty"))

    def _render_row_status(self, row: int, key: str,
                           stage: str | None = None) -> None:
        item = self.table.item(row, 1)
        if item is None:
            return
        item.setData(Qt.UserRole, key)
        if key == STATUS_RUNNING and stage:
            item.setText(tr("status.running_stage", stage))
        else:
            item.setText(tr(_STATUS_KEYS.get(key, "status.wait")))

    # ==================================================================
    # 处理流程
    # ==================================================================
    def _on_input_path_changed(self, _path: str) -> None:
        self.refresh_file_list()

    def _output_dir(self) -> str:
        if self.auto_output_chk.isChecked():
            return os.path.join(self.input_row.text(), "tif_clean")
        return self.output_row.text().strip()

    def on_start(self) -> None:
        if self.worker is not None:
            return
        input_dir = self.input_row.text().strip()
        if not input_dir or not os.path.isdir(input_dir):
            QMessageBox.warning(self, tr("dlg.cannot_start"),
                                tr("dlg.need_input"))
            return
        output_dir = self._output_dir()
        if not output_dir:
            QMessageBox.warning(self, tr("dlg.cannot_start"),
                                tr("dlg.need_output"))
            return
        if self._files and input_dir != os.path.dirname(self._files[0][1]):
            self.refresh_file_list()
        if not self._files:
            QMessageBox.warning(self, tr("dlg.cannot_start"),
                                tr("dlg.no_tifs"))
            return
        try:
            params = self.collect_params().normalized()
        except ValueError as exc:
            QMessageBox.warning(self, tr("dlg.param_error"), str(exc))
            return

        paths = [path for _stem, path in self._files]
        self._log("info", tr("log.batch_start", len(paths),
                             redact(output_dir)))
        self._log("info", tr(
            "log.params", method_label(params.method), params.ndvi_margin,
            params.nir_pct, params.min_veg_pixels, self.workers_spin.value(),
            params.enable_band_registration, params.enable_shadow_recovery,
            params.enable_green_artifact_removal))

        self._set_running(True)
        for row in range(self.table.rowCount()):
            self._render_row_status(row, STATUS_WAIT)
        self.progress_bar.setRange(0, len(paths))
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(True)
        self._t_start = time.time()
        self._elapsed_timer.start()

        self.worker = BatchWorker(
            paths, output_dir, params,
            workers=self.workers_spin.value(), parent=self)
        self.worker.file_status.connect(self._on_file_status)
        self.worker.stage_update.connect(self._on_stage)
        self.worker.progress.connect(self._on_progress)
        self.worker.preview_ready.connect(self._on_preview_ready)
        self.worker.log_message.connect(self._log)
        self.worker.finished_summary.connect(self._on_finished)
        self.worker.finished.connect(self._on_thread_finished)
        self.worker.start()

    def on_cancel(self) -> None:
        if self.worker is None:
            return
        self._log("warn", tr("log.cancelling"))
        self.cancel_button.setEnabled(False)
        self.status_label.setText(tr("status.cancelling"))
        self.worker.request_cancel()

    def _set_running(self, running: bool) -> None:
        self._running = running
        self.start_button.setEnabled(not running)
        self.cancel_button.setEnabled(running)
        self.method_combo.setEnabled(not running)
        self.ndvi_margin_spin.setEnabled(not running)
        self.nir_pct_spin.setEnabled(not running)
        self.min_pixels_spin.setEnabled(not running)
        self.workers_spin.setEnabled(not running)
        self.input_row.setEnabled(not running)
        self.output_row.setEnabled(not running)
        self.auto_output_chk.setEnabled(not running)
        self.reg_chk.setEnabled(not running)
        self.shadow_chk.setEnabled(not running)
        self.green_chk.setEnabled(not running)
        self.visuals_chk.setEnabled(not running)
        self.max_shift_spin.setEnabled(not running and self.reg_chk.isChecked())
        self.shadow_spin.setEnabled(not running and self.shadow_chk.isChecked())
        self.green_threshold_spin.setEnabled(
            not running and self.green_chk.isChecked())
        self.green_dilation_spin.setEnabled(
            not running and self.green_chk.isChecked())
        self.preset_combo.setEnabled(not running)
        self.table.setEnabled(not running)

    # ---- worker 信号槽 ----
    def _on_file_status(self, stem: str, key: str) -> None:
        row = self._row_for_stem(stem)
        if row is not None:
            self._render_row_status(row, key)
        if key == STATUS_OK and row is not None:
            self.table.selectRow(row)

    def _on_stage(self, stem: str, stage_key: str, detail: str) -> None:
        label = stage_label(stage_key)
        row = self._row_for_stem(stem)
        if row is not None:
            self._render_row_status(row, STATUS_RUNNING, label)
        self.status_label.setText(tr("status.processing", stem, label))
        self._log("info", f"[{stem}] {label}"
                  + (f" — {redact(detail)}" if detail else ""))

    def _on_progress(self, done: int, total: int) -> None:
        self.progress_bar.setValue(done)
        self.status_label.setText(tr("status.done_count", done, total))

    def _on_preview_ready(self, stem: str, preview: str, overview: str) -> None:
        self._previews[stem] = {"preview": preview, "overview": overview}
        if stem == self._current_stem:
            self._reload_preview()

    def _on_finished(self, summary: dict) -> None:
        self._elapsed_timer.stop()
        self._set_running(False)
        self.progress_bar.setVisible(False)
        success = summary.get("success", 0)
        failed = summary.get("failed", 0)
        cancelled = summary.get("cancelled", 0)
        elapsed = summary.get("elapsed", time.time() - self._t_start)
        self.status_label.setText(
            tr("status.finished", success, failed, cancelled, f"{elapsed:.0f}"))
        self._log("info", tr("log.batch_end", success, failed, cancelled,
                             f"{elapsed:.0f}"))
        if summary.get("error"):
            self._log("error", redact(summary["error"]))
        if failed and not cancelled:
            QMessageBox.warning(self, tr("dlg.done_fail_title"),
                                tr("dlg.done_fail", success, failed))
        elif cancelled:
            QMessageBox.information(self, tr("dlg.cancelled_title"),
                                    tr("dlg.cancelled", success, cancelled))
        else:
            QMessageBox.information(self, tr("dlg.done_title"),
                                    tr("dlg.done", success, f"{elapsed:.0f}"))
        self._save_config()

    def _on_thread_finished(self) -> None:
        """QThread 真正结束后再释放，避免 'destroyed while running'。"""
        if self.worker is not None:
            self.worker.deleteLater()
            self.worker = None

    def _row_for_stem(self, stem: str):
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item and item.text() == stem:
                return row
        return None

    def _update_elapsed(self) -> None:
        if self.worker is None:
            return
        elapsed = time.time() - self._t_start
        self.elapsed_label.setText(
            tr("status.elapsed",
               f"{int(elapsed // 60):02d}:{int(elapsed % 60):02d}"))

    # ==================================================================
    # 预览
    # ==================================================================
    def _show_preview_for_row(self, row: int) -> None:
        item = self.table.item(row, 0)
        if item is None:
            return
        self._current_stem = item.text()
        self._reload_preview()

    def _reload_preview(self) -> None:
        stem = self._current_stem
        if not stem:
            return
        entry = self._previews.get(stem)
        if not entry:
            self.preview_title.setText(tr("preview.not_ready", stem))
            self.image_label.clear_image(tr("preview.not_ready_hint"))
            return
        kind = self.preview_combo.currentData()
        path = entry.get("overview" if kind == "overview" else "preview")
        pixmap = QPixmap(path)
        if pixmap.isNull():
            self.image_label.clear_image(tr("preview.load_failed")
                                         + f"\n{redact(path)}")
            self.preview_title.setText(
                f"{stem} — {tr('preview.read_failed')}")
            return
        self.image_label.set_image(pixmap)
        self.preview_title.setText(f"{stem} — {os.path.basename(path)}")
        if self.tabs is not None:
            self.tabs.setCurrentIndex(1)

    # ==================================================================
    # 日志与对话框
    # ==================================================================
    def _render_log_line(self, level: str, text: str) -> None:
        colors = (_LOG_COLORS_DARK_PANEL if self._dark
                  else _LOG_COLORS_LIGHT_PANEL)
        ts_color = _LOG_TS_DARK if self._dark else _LOG_TS_LIGHT
        color = colors.get(level, colors["info"])
        stamp = time.strftime("%H:%M:%S")
        self.log_view.appendHtml(
            f'<span style="color:{ts_color}">[{stamp}]</span> '
            f'<span style="color:{color}">{_html_escape(redact(text))}</span>'
        )

    def _rerender_log(self) -> None:
        """按当前主题重绘全部日志（切换主题时调用）。"""
        self.log_view.clear()
        for level, text in self._log_entries:
            self._render_log_line(level, text)

    def _log(self, level: str, text: str) -> None:
        clean = redact(text)
        self._log_entries.append((level, clean))
        if len(self._log_entries) > 3000:
            del self._log_entries[:500]
        self._render_log_line(level, clean)
        fn = getattr(log, level if level in ("info", "warn", "error")
                     else "info")
        fn(clean)

    def _ask_yes_no(self, title: str, text: str) -> bool:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Question)
        box.setWindowTitle(title)
        box.setText(text)
        yes = box.addButton(tr("common.yes"), QMessageBox.YesRole)
        box.addButton(tr("common.no"), QMessageBox.NoRole)
        box.exec()
        return box.clickedButton() is yes

    def open_output_dir(self) -> None:
        output_dir = self._output_dir()
        if output_dir and os.path.isdir(output_dir):
            os.startfile(output_dir)  # noqa: S606 - Windows 专用
        else:
            QMessageBox.information(self, tr("dlg.output_title"),
                                    tr("dlg.output_missing"))

    def show_help(self) -> None:
        QMessageBox.information(self, tr("dlg.help_title"),
                                tr("dlg.help_html"))

    def show_about(self) -> None:
        QMessageBox.about(
            self, tr("dlg.about_title"),
            tr("dlg.about_html", tr("app.brand"), __version__, COPYRIGHT))

    # ==================================================================
    # 事件
    # ==================================================================
    def _on_auto_output_toggled(self, checked: bool) -> None:
        self.output_row.setEnabled(not checked)

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        for url in event.mimeData().urls():
            path = url.toLocalFile()
            if path and os.path.isdir(path):
                self.input_row.set_text(path)
                self.refresh_file_list()
                self._log("info", tr("log.input_switched", redact(path)))
                break

    def closeEvent(self, event) -> None:
        if self.worker is not None:
            if not self._ask_yes_no(tr("dlg.running_title"),
                                    tr("dlg.running_confirm")):
                event.ignore()
                return
            self.worker.request_cancel()
            self.worker.wait(8000)
        self._save_config()
        self._elapsed_timer.stop()
        self._theme_timer.stop()
        event.accept()


def _html_escape(text: str) -> str:
    return (text.replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;"))
