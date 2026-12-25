"""主窗口：文件列表 + 传感器/波段选择器 + 智能资源调度 + 批量处理 + 快速试算 + 日志 + 预览。

- 支持多光谱与高光谱（含 Cubert X20P 164 波段及 13 种主流设备预设、Excel 波长粘贴、ENVI .hdr 导入）；
- 全自动智能资源调度（自动检测本机 CPU 与内存并最大化并发，无需手动设置性能选项）；
- 禁用数值框与下拉框的鼠标滚轮误选/误改；
- 正式克制的低饱和深浅主题，支持中英文实时切换与本地路径脱敏。
"""
from __future__ import annotations

import logging
import os
import time
from typing import Dict

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup, QKeySequence, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDoubleSpinBox,
    QDockWidget, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView,
    QInputDialog, QLabel, QMainWindow, QMenuBar, QMessageBox, QPlainTextEdit,
    QProgressBar, QPushButton, QScrollArea, QSizePolicy, QSpinBox,
    QSplitter, QTabWidget, QTableWidget, QTableWidgetItem, QVBoxLayout,
    QWidget,
)

from .. import COPYRIGHT, __version__
from ..batch import batch_files_in_dir, build_unique_stems
from ..config import AppConfig
from ..i18n import (LANG_LABELS, SUPPORTED, detected_scene_label, get_language,
                    index_label, method_label, perf_label, set_language,
                    stage_label, tr)
from ..params import (INDEX_EXG, INDEX_NDVI, METHOD_ADAPTIVE,
                      METHOD_AUTO_SCENE, METHOD_MANUAL, METHOD_STANDARD_OTSU,
                      VEG_INDICES, ProcessingParams)
from ..performance import (PERF_AUTO, detect_hardware, resolve_auto_tuning)
from ..presets import SCENARIO_AUTO, SCENARIO_ORDER, apply_scenario, get_scenario
from ..privacy import redact
from ..sensors import (SENSOR_CUSTOM, SENSOR_ORDER, format_band_wavelength,
                       get_sensor_preset, parse_envi_hdr, recommend_all_bands)
from .band_dialog import BandSelectorDialog
from .icons import app_icon
from .style import (THEME_AUTO, THEME_DARK, THEME_LABELS, THEME_LIGHT,
                    build_stylesheet, detect_system_dark, resolve_theme)
from .widgets import FolderRow, ImageLabel, disable_wheel_on_inputs
from .worker import (STATUS_CANCELLED, STATUS_FAIL, STATUS_OK, STATUS_RUNNING,
                     BatchWorker, QuickTrialWorker)

log = logging.getLogger(__name__)

STATUS_WAIT = "wait"

_STATUS_KEYS = {
    STATUS_WAIT: "status.wait",
    STATUS_RUNNING: "status.running",
    STATUS_OK: "status.ok",
    STATUS_FAIL: "status.fail",
    STATUS_CANCELLED: "status.cancelled",
}

# 日志面板配色（正式低饱和色系）
_LOG_COLORS_DARK_PANEL = {"info": "#cfd6df", "warn": "#c9ad78",
                           "error": "#c98888", "ok": "#84a993"}
_LOG_COLORS_LIGHT_PANEL = {"info": "#374151", "warn": "#8a6116",
                            "error": "#963838", "ok": "#355f4b"}
_LOG_TS_DARK = "#6b7684"
_LOG_TS_LIGHT = "#8f9aa6"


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
        self._hw = detect_hardware()
        self.worker: BatchWorker | None = None
        self._trial_worker: QuickTrialWorker | None = None
        self._files = []           # [(unique_stem, full_path)]
        self._total_bytes = 0
        self._done_stems: set[str] = set()
        self._previews = {}        # stem -> {"preview": path, "overview": path}
        self._trial_pixmaps = {}   # stem -> {"preview": QPixmap, "overview": QPixmap, "stats": dict}
        self._log_entries = []     # [(stamp, level, text)] 保留原始时间戳供换主题重绘
        self._band_wavelengths: Dict[int, float] = {}
        self._rededge_band: int = 3
        self._blue_band: int = 0
        self._current_stem = None
        self._t_start = 0.0
        self._running = False
        self._updating_sensor = False
        self._updating_scene = False
        self._updating_checks = False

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
        self.setMinimumSize(1160, 740)
        self.setAcceptDrops(True)

        splitter = QSplitter(Qt.Horizontal)
        splitter.addWidget(self._build_left_panel())
        splitter.addWidget(self._build_right_tabs())
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([800, 580])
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

        # 全局禁用数值框与下拉框的鼠标滚轮误选/误改
        disable_wheel_on_inputs(self)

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

        # ---- 语言：独立顶级菜单，标题恒为 "Language" ----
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
        header = QWidget()
        header.setObjectName("appHeader")
        header.setFixedHeight(56)
        row = QHBoxLayout(header)
        row.setContentsMargins(14, 6, 14, 6)
        row.setSpacing(12)

        icon_label = QLabel()
        icon_label.setPixmap(app_icon().pixmap(34, 34))
        icon_label.setFixedSize(34, 34)
        icon_label.setStyleSheet("background: transparent;")
        row.addWidget(icon_label)

        text_col = QVBoxLayout()
        text_col.setSpacing(1)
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
        out_row_widget.setStyleSheet("background: transparent;")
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

        # ---- 文件列表（勾选框+文件名 / 状态 / 植被占比 / 大小）----
        self.files_group = QGroupBox()
        files_layout = QVBoxLayout(self.files_group)
        files_layout.setSpacing(6)

        sel_bar = QHBoxLayout()
        sel_bar.setContentsMargins(0, 0, 0, 0)
        sel_bar.setSpacing(10)
        self.select_all_chk = QCheckBox()
        self.select_all_chk.setChecked(True)
        self.select_all_chk.clicked.connect(self._on_select_all_clicked)
        sel_bar.addWidget(self.select_all_chk)
        self.select_pending_btn = QPushButton()
        self.select_pending_btn.clicked.connect(self._select_unprocessed_files)
        sel_bar.addWidget(self.select_pending_btn)
        sel_bar.addStretch(1)
        sel_bar_w = QWidget()
        sel_bar_w.setStyleSheet("background: transparent;")
        sel_bar_w.setLayout(sel_bar)
        files_layout.addWidget(sel_bar_w)

        self.table = QTableWidget(0, 4)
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
        header.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        header.setMinimumSectionSize(60)
        self.table.itemChanged.connect(self._on_table_item_changed)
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
        self.start_button.setMinimumWidth(132)
        self.start_button.clicked.connect(self.on_start)
        btn_row.addWidget(self.start_button)

        self.trial_button = QPushButton()
        self.trial_button.setMinimumWidth(96)
        self.trial_button.clicked.connect(self.on_quick_trial)
        btn_row.addWidget(self.trial_button)

        self.cancel_button = QPushButton()
        self.cancel_button.setObjectName("dangerButton")
        self.cancel_button.setMinimumWidth(80)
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
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFrameShape(QScrollArea.NoFrame)
        outer.addWidget(scroll)

        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(10)

        # ---- 新手快速场景预设（按照片状态一键配置） ----
        self.scene_group = QGroupBox()
        sc_layout = QVBoxLayout(self.scene_group)
        sc_layout.setContentsMargins(4, 6, 4, 4)
        sc_layout.setSpacing(6)
        sc_row = QHBoxLayout()
        sc_row.setContentsMargins(0, 0, 0, 0)
        sc_row.setSpacing(10)
        self.label_scene = QLabel()
        self.label_scene.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.scene_combo = QComboBox()
        self.scene_combo.setSizeAdjustPolicy(
            QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.scene_combo.setMinimumContentsLength(10)
        self.scene_combo.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.scene_combo.addItem("", None)
        for key in SCENARIO_ORDER:
            self.scene_combo.addItem("", key)
        self.scene_combo.currentIndexChanged.connect(self._on_scene_selected)
        sc_row.addWidget(self.label_scene)
        sc_row.addWidget(self.scene_combo, 1)
        sc_row_w = QWidget()
        sc_row_w.setStyleSheet("background: transparent;")
        sc_row_w.setLayout(sc_row)
        sc_layout.addWidget(sc_row_w)
        self.scene_desc_label = QLabel()
        self.scene_desc_label.setObjectName("hintLabel")
        self.scene_desc_label.setWordWrap(True)
        sc_layout.addWidget(self.scene_desc_label)
        layout.addWidget(self.scene_group)

        # ---- 传感器与波段选择（多光谱 / 高光谱 / RGB） ----
        self.sensor_group = QGroupBox()
        sgrid = QGridLayout(self.sensor_group)
        sgrid.setContentsMargins(4, 6, 4, 4)
        sgrid.setHorizontalSpacing(10)
        sgrid.setVerticalSpacing(8)
        sgrid.setColumnStretch(0, 0)
        sgrid.setColumnStretch(1, 1)

        self.label_sensor = QLabel()
        self.label_sensor.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        sgrid.addWidget(self.label_sensor, 0, 0)
        self.sensor_combo = QComboBox()
        self.sensor_combo.setSizeAdjustPolicy(
            QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.sensor_combo.setMinimumContentsLength(10)
        self.sensor_combo.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        for key in SENSOR_ORDER:
            self.sensor_combo.addItem("", key)
        self.sensor_combo.currentIndexChanged.connect(self._on_sensor_changed)
        sgrid.addWidget(self.sensor_combo, 0, 1)

        bands_widget = QWidget()
        bands_widget.setStyleSheet("background: transparent;")
        bands_row = QHBoxLayout(bands_widget)
        bands_row.setContentsMargins(0, 0, 0, 0)
        bands_row.setSpacing(6)
        self.label_red_band = QLabel()
        self.red_band_spin = QSpinBox()
        self.red_band_spin.setRange(1, 2048)
        self.red_band_spin.setMinimumWidth(58)
        self.red_band_spin.setValue(2)
        self.red_band_spin.valueChanged.connect(self._on_manual_band_changed)
        self.label_nir_band = QLabel()
        self.nir_band_spin = QSpinBox()
        self.nir_band_spin.setRange(1, 2048)
        self.nir_band_spin.setMinimumWidth(58)
        self.nir_band_spin.setValue(4)
        self.nir_band_spin.valueChanged.connect(self._on_manual_band_changed)
        self.label_green_band = QLabel()
        self.green_band_spin = QSpinBox()
        self.green_band_spin.setRange(1, 2048)
        self.green_band_spin.setMinimumWidth(58)
        self.green_band_spin.setValue(1)
        self.green_band_spin.valueChanged.connect(self._on_manual_band_changed)
        bands_row.addWidget(self.label_red_band)
        bands_row.addWidget(self.red_band_spin, 1)
        bands_row.addWidget(self.label_nir_band)
        bands_row.addWidget(self.nir_band_spin, 1)
        bands_row.addWidget(self.label_green_band)
        bands_row.addWidget(self.green_band_spin, 1)
        sgrid.addWidget(bands_widget, 1, 0, 1, 2)

        self.band_summary_label = QLabel()
        self.band_summary_label.setObjectName("hintLabel")
        self.band_summary_label.setWordWrap(True)
        sgrid.addWidget(self.band_summary_label, 2, 0, 1, 2)

        self.band_selector_btn = QPushButton()
        self.band_selector_btn.clicked.connect(self.open_band_selector)
        sgrid.addWidget(self.band_selector_btn, 3, 0, 1, 2)
        layout.addWidget(self.sensor_group)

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

        self.label_veg_index = _add_label(0, "tip.veg_index")
        self.veg_index_combo = QComboBox()
        self.veg_index_combo.setSizeAdjustPolicy(
            QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.veg_index_combo.setMinimumContentsLength(10)
        self.veg_index_combo.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        for idx_key in VEG_INDICES:
            self.veg_index_combo.addItem("", idx_key)
        grid.addWidget(self.veg_index_combo, 0, 1)

        self.label_method = _add_label(1, "tip.method")
        self.method_combo = QComboBox()
        self.method_combo.setSizeAdjustPolicy(
            QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.method_combo.setMinimumContentsLength(10)
        self.method_combo.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.method_combo.addItem("", METHOD_AUTO_SCENE)
        self.method_combo.addItem("", METHOD_STANDARD_OTSU)
        self.method_combo.addItem("", METHOD_ADAPTIVE)
        self.method_combo.addItem("", METHOD_MANUAL)
        self.method_combo.currentIndexChanged.connect(self._on_method_changed)
        grid.addWidget(self.method_combo, 1, 1)

        self.label_manual_thr = _add_label(2, "tip.manual_threshold")
        self.manual_threshold_spin = QDoubleSpinBox()
        self.manual_threshold_spin.setRange(-0.5, 0.9)
        self.manual_threshold_spin.setDecimals(3)
        self.manual_threshold_spin.setSingleStep(0.02)
        self.manual_threshold_spin.setValue(0.25)
        grid.addWidget(self.manual_threshold_spin, 2, 1)

        self.label_ndvi = _add_label(3, "tip.ndvi_margin")
        self.ndvi_margin_spin = QDoubleSpinBox()
        self.ndvi_margin_spin.setRange(-0.2, 0.5)
        self.ndvi_margin_spin.setDecimals(3)
        self.ndvi_margin_spin.setSingleStep(0.01)
        self.ndvi_margin_spin.setValue(0.05)
        grid.addWidget(self.ndvi_margin_spin, 3, 1)

        self.label_nir = _add_label(4, "tip.nir_pct")
        self.nir_pct_spin = QDoubleSpinBox()
        self.nir_pct_spin.setRange(0, 50)
        self.nir_pct_spin.setDecimals(1)
        self.nir_pct_spin.setSingleStep(1.0)
        self.nir_pct_spin.setValue(15)
        grid.addWidget(self.nir_pct_spin, 4, 1)

        self.label_minpx = _add_label(5, "tip.min_pixels")
        self.min_pixels_spin = QSpinBox()
        self.min_pixels_spin.setRange(0, 10_000_000)
        self.min_pixels_spin.setSingleStep(10)
        self.min_pixels_spin.setValue(50)
        grid.addWidget(self.min_pixels_spin, 5, 1)

        self.auto_managed_label = QLabel()
        self.auto_managed_label.setObjectName("hintLabel")
        self.auto_managed_label.setWordWrap(True)
        grid.addWidget(self.auto_managed_label, 6, 0, 1, 2)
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
        self.green_threshold_spin.setMinimumWidth(86)
        self.green_dilation_spin = QSpinBox()
        self.green_dilation_spin.setRange(0, 50)
        self.green_dilation_spin.setValue(3)
        self.green_dilation_spin.setMinimumWidth(86)
        green_row.addWidget(self.green_threshold_spin, 1)
        green_row.addWidget(self.green_dilation_spin, 1)
        green_widget = QWidget()
        green_widget.setStyleSheet("background: transparent;")
        green_widget.setLayout(green_row)
        agrid.addWidget(green_widget, 2, 1)
        self.green_chk.toggled.connect(self.green_threshold_spin.setEnabled)
        self.green_chk.toggled.connect(self.green_dilation_spin.setEnabled)
        self.green_threshold_spin.setEnabled(False)
        self.green_dilation_spin.setEnabled(False)
        self.canopy_structure_chk = QCheckBox()
        agrid.addWidget(self.canopy_structure_chk, 3, 0, 1, 2)
        layout.addWidget(self.advanced_group)

        # ---- 输出选项 ----
        self.output_group = QGroupBox()
        output_layout = QVBoxLayout(self.output_group)
        output_layout.setSpacing(6)
        self.transparent_chk = QCheckBox()
        self.transparent_chk.setChecked(True)
        output_layout.addWidget(self.transparent_chk)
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
        lang = get_language()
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
        self.select_all_chk.setText(tr("files.select_all"))
        self.select_pending_btn.setText(tr("files.select_pending"))
        self.table.setHorizontalHeaderLabels([
            tr("table.name"), tr("table.status"),
            tr("table.veg_pct"), tr("table.size"),
        ])
        self.start_button.setText(tr("btn.start"))
        self.trial_button.setText(tr("btn.trial"))
        self.cancel_button.setText(tr("btn.cancel"))
        self.open_output_btn.setText(tr("btn.open_output"))
        self.preview_open_btn.setText(tr("btn.open_output"))

        self.tabs.setTabText(0, tr("tab.params"))
        self.tabs.setTabText(1, tr("tab.preview"))

        # 快速场景预设区
        self.scene_group.setTitle(tr("group.scene"))
        self.label_scene.setText(tr("scene.label"))
        self._updating_scene = True
        try:
            self.scene_combo.setItemText(0, tr("scene.placeholder"))
            for i in range(1, self.scene_combo.count()):
                skey = self.scene_combo.itemData(i)
                sc = get_scenario(skey)
                if sc is not None:
                    self.scene_combo.setItemText(i, tr(sc.label_key))
        finally:
            self._updating_scene = False
        cur_sc = get_scenario(self.scene_combo.currentData() or "")
        self.scene_desc_label.setText(
            tr(cur_sc.desc_key) if cur_sc is not None else tr("scene.auto.desc")
        )

        # 传感器与波段区
        self.sensor_group.setTitle(tr("group.sensor"))
        self.label_sensor.setText(tr("sensor.preset"))
        self.label_sensor.setToolTip(tr("tip.sensor"))
        self.sensor_combo.setToolTip(tr("tip.sensor"))
        for i in range(self.sensor_combo.count()):
            key = self.sensor_combo.itemData(i)
            preset = get_sensor_preset(key)
            self.sensor_combo.setItemText(
                i, preset.display_name(lang) if preset else tr("sensor.custom")
            )
        self.label_red_band.setText(tr("band.red"))
        self.red_band_spin.setToolTip(tr("tip.red_band"))
        self.label_nir_band.setText(tr("band.nir"))
        self.nir_band_spin.setToolTip(tr("tip.nir_band"))
        self.label_green_band.setText(tr("band.green"))
        self.green_band_spin.setToolTip(tr("tip.green_band"))
        self.band_selector_btn.setText(tr("band.selector_btn"))
        self._update_band_summary()

        self.basic_group.setTitle(tr("group.basic"))
        self.advanced_group.setTitle(tr("group.advanced"))
        self.output_group.setTitle(tr("group.output"))
        self.preset_group.setTitle(tr("group.presets"))

        self.label_veg_index.setText(tr("param.veg_index"))
        self.label_veg_index.setToolTip(tr("tip.veg_index"))
        self.veg_index_combo.setToolTip(tr("tip.veg_index"))
        for i in range(self.veg_index_combo.count()):
            ikey = self.veg_index_combo.itemData(i)
            self.veg_index_combo.setItemText(i, index_label(ikey))

        self.label_method.setText(tr("param.method"))
        self.label_method.setToolTip(tr("tip.method"))
        self.label_manual_thr.setText(tr("param.manual_threshold"))
        self.label_manual_thr.setToolTip(tr("tip.manual_threshold"))
        self.manual_threshold_spin.setToolTip(tr("tip.manual_threshold"))
        self.auto_managed_label.setText(tr("auto.managed_hint"))
        self.label_ndvi.setText(tr("param.ndvi_margin"))
        self.label_ndvi.setToolTip(tr("tip.ndvi_margin"))
        self.label_nir.setText(tr("param.nir_pct"))
        self.label_nir.setToolTip(tr("tip.nir_pct"))
        self.label_minpx.setText(tr("param.min_pixels"))
        self.label_minpx.setToolTip(tr("tip.min_pixels"))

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
        self.canopy_structure_chk.setText(tr("adv.canopy_structure"))
        self.canopy_structure_chk.setToolTip(tr("tip.canopy_structure"))

        self.transparent_chk.setText(tr("out.transparent"))
        self.transparent_chk.setToolTip(tr("tip.transparent"))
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

        for code, action in self.lang_actions.items():
            action.setChecked(code == lang)

        for row in range(self.table.rowCount()):
            item = self.table.item(row, 1)
            if item is not None:
                key = item.data(Qt.UserRole) or STATUS_WAIT
                item.setText(tr(_STATUS_KEYS.get(key, "status.wait")))

    # ==================================================================
    # 快速场景预设 & 传感器与波段交互
    # ==================================================================
    def _update_method_controls(self) -> None:
        method = self.method_combo.currentData() or METHOD_STANDARD_OTSU
        is_auto = (method == METHOD_AUTO_SCENE)
        is_manual = (method == METHOD_MANUAL)
        enabled = not self._running
        self.auto_managed_label.setVisible(is_auto)
        self.veg_index_combo.setEnabled(enabled and not is_auto)
        self.manual_threshold_spin.setEnabled(enabled and is_manual)
        self.ndvi_margin_spin.setEnabled(enabled and not is_auto and not is_manual)
        self.nir_pct_spin.setEnabled(enabled and not is_auto)
        self.min_pixels_spin.setEnabled(enabled and not is_auto)
        self.reg_chk.setEnabled(enabled and not is_auto)
        self.shadow_chk.setEnabled(enabled and not is_auto)
        self.green_chk.setEnabled(enabled and not is_auto)
        self.canopy_structure_chk.setEnabled(enabled and not is_auto)
        self.max_shift_spin.setEnabled(
            enabled and not is_auto and self.reg_chk.isChecked())
        self.shadow_spin.setEnabled(
            enabled and not is_auto and self.shadow_chk.isChecked())
        self.green_threshold_spin.setEnabled(
            enabled and not is_auto and self.green_chk.isChecked())
        self.green_dilation_spin.setEnabled(
            enabled and not is_auto and self.green_chk.isChecked())

    def _on_method_changed(self, _index: int) -> None:
        method = self.method_combo.currentData() or METHOD_STANDARD_OTSU
        self._updating_scene = True
        try:
            if method == METHOD_AUTO_SCENE:
                auto_idx = self.scene_combo.findData(SCENARIO_AUTO)
                if auto_idx >= 0:
                    self.scene_combo.setCurrentIndex(auto_idx)
                self.scene_desc_label.setText(tr("scene.auto.desc"))
            elif self.scene_combo.currentData() == SCENARIO_AUTO:
                self.scene_combo.setCurrentIndex(0)
        finally:
            self._updating_scene = False
        self._update_method_controls()

    def _on_scene_selected(self, index: int) -> None:
        if self._updating_scene:
            return
        key = self.scene_combo.itemData(index)
        sc = get_scenario(key or "")
        if sc is None:
            return
        new_params = apply_scenario(self.collect_params(), key)
        self.apply_params(new_params)
        self.scene_desc_label.setText(tr(sc.desc_key))
        self._log("info", tr("log.scene_applied", tr(sc.label_key)))

    def _effective_wavelengths(self) -> Dict[int, float]:
        if self._band_wavelengths:
            return self._band_wavelengths
        preset = get_sensor_preset(self.sensor_combo.currentData() or "")
        return preset.wavelength_map() if preset else {}

    def _update_band_summary(self) -> None:
        wls = self._effective_wavelengths()
        r_txt = f"Red={format_band_wavelength(self.red_band_spin.value(), wls)}"
        n_txt = f"NIR={format_band_wavelength(self.nir_band_spin.value(), wls)}"
        g_txt = f"Green={format_band_wavelength(self.green_band_spin.value(), wls)}"
        if wls:
            self.band_summary_label.setText(
                tr("band.summary", r_txt, n_txt, g_txt, len(wls))
            )
        else:
            self.band_summary_label.setText(
                tr("band.summary_no_wl", r_txt, n_txt, g_txt)
            )

    def _on_sensor_changed(self, _index: int) -> None:
        if self._updating_sensor:
            return
        key = self.sensor_combo.currentData() or SENSOR_CUSTOM
        preset = get_sensor_preset(key)
        if preset is not None:
            self._updating_sensor = True
            try:
                self._band_wavelengths = preset.wavelength_map()
                self._rededge_band = preset.rededge_band
                self._blue_band = preset.blue_band
                self.red_band_spin.setValue(preset.red_band)
                self.nir_band_spin.setValue(preset.nir_band)
                self.green_band_spin.setValue(preset.green_band)
                if preset.category == "rgb":
                    idx = self.veg_index_combo.findData(INDEX_EXG)
                    if idx >= 0:
                        self.veg_index_combo.setCurrentIndex(idx)
                    self.nir_pct_spin.setValue(0.0)
            finally:
                self._updating_sensor = False
        self._update_band_summary()

    def _on_manual_band_changed(self) -> None:
        if self._updating_sensor:
            return
        preset = get_sensor_preset(self.sensor_combo.currentData() or "")
        if preset is not None and (
            self.red_band_spin.value() != preset.red_band
            or self.nir_band_spin.value() != preset.nir_band
            or self.green_band_spin.value() != preset.green_band
        ):
            self._updating_sensor = True
            try:
                idx = self.sensor_combo.findData(SENSOR_CUSTOM)
                if idx >= 0:
                    self.sensor_combo.setCurrentIndex(idx)
            finally:
                self._updating_sensor = False
        self._update_band_summary()

    def open_band_selector(self) -> None:
        sample_path = None
        row = self.table.currentRow()
        if 0 <= row < len(self._files):
            sample_path = self._files[row][1]
        elif self._files:
            sample_path = self._files[0][1]

        dlg = BandSelectorDialog(
            sensor_preset=self.sensor_combo.currentData() or SENSOR_CUSTOM,
            red_band=self.red_band_spin.value(),
            nir_band=self.nir_band_spin.value(),
            green_band=self.green_band_spin.value(),
            rededge_band=self._rededge_band,
            blue_band=self._blue_band,
            wavelengths=self._effective_wavelengths(),
            sample_raster_path=sample_path,
            parent=self,
        )
        if dlg.exec() != BandSelectorDialog.Accepted:
            return
        res = dlg.result_config()
        self._updating_sensor = True
        try:
            self._band_wavelengths = dict(res["band_wavelengths"])
            self._rededge_band = int(res.get("rededge_band", 0))
            self._blue_band = int(res.get("blue_band", 0))
            idx = self.sensor_combo.findData(res["sensor_preset"])
            self.sensor_combo.setCurrentIndex(max(0, idx))
            self.red_band_spin.setValue(res["red_band"])
            self.nir_band_spin.setValue(res["nir_band"])
            self.green_band_spin.setValue(res["green_band"])
        finally:
            self._updating_sensor = False
        self._update_band_summary()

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
        saved_params = data.get("params") or {}
        loaded_params = self.config.params
        if "auto_scene" not in saved_params:
            loaded_params = apply_scenario(loaded_params, SCENARIO_AUTO)
        self.apply_params(loaded_params)
        self._reload_preset_combo()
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
            pass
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
            manual_threshold=self.manual_threshold_spin.value(),
            nir_pct=self.nir_pct_spin.value(),
            min_veg_pixels=self.min_pixels_spin.value(),
            veg_index=self.veg_index_combo.currentData() or INDEX_NDVI,
            enable_band_registration=self.reg_chk.isChecked(),
            max_shift_pixels=self.max_shift_spin.value(),
            enable_shadow_recovery=self.shadow_chk.isChecked(),
            shadow_recovery_pixels=self.shadow_spin.value(),
            enable_green_artifact_removal=self.green_chk.isChecked(),
            green_excess_threshold=self.green_threshold_spin.value(),
            green_mask_dilation=self.green_dilation_spin.value(),
            enable_canopy_structure_filter=self.canopy_structure_chk.isChecked(),
            save_visuals=self.visuals_chk.isChecked(),
            transparent_background=self.transparent_chk.isChecked(),
            sensor_preset=self.sensor_combo.currentData() or SENSOR_CUSTOM,
            red_band=self.red_band_spin.value(),
            nir_band=self.nir_band_spin.value(),
            green_band=self.green_band_spin.value(),
            rededge_band=self._rededge_band,
            blue_band=self._blue_band,
            band_wavelengths=dict(self._band_wavelengths),
            # 性能与并发全部智能调度（尽量满载硬件资源）
            performance_profile=PERF_AUTO,
            threads=0,
        )
        params.set_method(self.method_combo.currentData())
        return params

    def apply_params(self, params: ProcessingParams) -> None:
        self._updating_sensor = True
        try:
            idx = self.sensor_combo.findData(params.sensor_preset)
            self.sensor_combo.setCurrentIndex(max(0, idx))
            self._band_wavelengths = dict(params.effective_wavelengths())
            self._rededge_band = int(params.rededge_band)
            self._blue_band = int(params.blue_band)
            self.red_band_spin.setValue(params.red_band)
            self.nir_band_spin.setValue(params.nir_band)
            self.green_band_spin.setValue(params.green_band)
        finally:
            self._updating_sensor = False
        self._update_band_summary()

        vidx = self.veg_index_combo.findData(params.veg_index)
        self.veg_index_combo.setCurrentIndex(max(0, vidx))
        self.method_combo.blockSignals(True)
        try:
            self.method_combo.setCurrentIndex(
                max(0, self.method_combo.findData(params.method)))
        finally:
            self.method_combo.blockSignals(False)
        self.manual_threshold_spin.setValue(params.manual_threshold)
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
        self.canopy_structure_chk.setChecked(params.enable_canopy_structure_filter)
        self.visuals_chk.setChecked(params.save_visuals)
        self.transparent_chk.setChecked(params.transparent_background)
        self._updating_scene = True
        try:
            if params.auto_scene:
                auto_idx = self.scene_combo.findData(SCENARIO_AUTO)
                if auto_idx >= 0:
                    self.scene_combo.setCurrentIndex(auto_idx)
                self.scene_desc_label.setText(tr("scene.auto.desc"))
            elif self.scene_combo.currentData() == SCENARIO_AUTO:
                self.scene_combo.setCurrentIndex(0)
        finally:
            self._updating_scene = False
        self._update_method_controls()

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
    # 文件列表（支持单文件勾选 / 全选 / 仅选未处理 / 已处理标注保留）
    # ==================================================================
    def refresh_file_list(self) -> None:
        if self.worker is not None:
            return
        self._updating_checks = True
        try:
            self.table.setRowCount(0)
            self._files = []
            self._total_bytes = 0
            self._done_stems.clear()
            input_dir = self.input_row.text()
            if not input_dir or not os.path.isdir(input_dir):
                self.file_count_label.setText(tr("files.input_missing"))
                self.status_label.setText(tr("status.ready"))
                self.select_all_chk.setChecked(False)
                return
            raw_paths = list(batch_files_in_dir(input_dir))
            self._files = build_unique_stems(raw_paths)
            total_bytes = 0
            for stem, path in self._files:
                try:
                    sz = os.path.getsize(path)
                    total_bytes += sz
                    size_text = human_size(sz)
                except OSError:
                    size_text = "?"
                row = self.table.rowCount()
                self.table.insertRow(row)

                name_item = QTableWidgetItem(stem)
                name_item.setData(Qt.UserRole, path)
                name_item.setFlags(
                    name_item.flags() | Qt.ItemIsUserCheckable
                )
                name_item.setCheckState(Qt.Checked)
                self.table.setItem(row, 0, name_item)

                status_item = QTableWidgetItem()
                status_item.setTextAlignment(Qt.AlignCenter)
                status_item.setData(Qt.UserRole, STATUS_WAIT)
                status_item.setText(tr("status.wait"))
                self.table.setItem(row, 1, status_item)

                veg_item = QTableWidgetItem("—")
                veg_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.table.setItem(row, 2, veg_item)

                size_item = QTableWidgetItem(size_text)
                size_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.table.setItem(row, 3, size_item)

            self._total_bytes = total_bytes
        finally:
            self._updating_checks = False

        if self._files:
            self._update_selection_summary()
            self.status_label.setText(tr("files.found", len(self._files)))
        else:
            self.file_count_label.setText(tr("files.empty"))
            self.select_all_chk.setChecked(False)

    def _checked_rows(self) -> list[int]:
        rows = []
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item is not None and item.checkState() == Qt.Checked:
                rows.append(row)
        return rows

    def _on_select_all_clicked(self, checked: bool) -> None:
        if self._updating_checks or self._running:
            return
        state = Qt.Checked if checked else Qt.Unchecked
        self._updating_checks = True
        try:
            for row in range(self.table.rowCount()):
                item = self.table.item(row, 0)
                if item is not None:
                    item.setCheckState(state)
        finally:
            self._updating_checks = False
        self._update_selection_summary()

    def _select_unprocessed_files(self) -> None:
        if self._running:
            return
        self._updating_checks = True
        try:
            for row in range(self.table.rowCount()):
                name_item = self.table.item(row, 0)
                status_item = self.table.item(row, 1)
                if name_item is None:
                    continue
                is_done = (status_item is not None
                           and status_item.data(Qt.UserRole) == STATUS_OK)
                name_item.setCheckState(
                    Qt.Unchecked if is_done else Qt.Checked
                )
        finally:
            self._updating_checks = False
        self._update_selection_summary()

    def _on_table_item_changed(self, item: QTableWidgetItem) -> None:
        if self._updating_checks or item.column() != 0:
            return
        self._update_selection_summary()

    def _update_selection_summary(self) -> None:
        total = self.table.rowCount()
        checked = len(self._checked_rows())
        done = 0
        for row in range(total):
            st = self.table.item(row, 1)
            if st is not None and st.data(Qt.UserRole) == STATUS_OK:
                done += 1
        self._updating_checks = True
        try:
            self.select_all_chk.setChecked(total > 0 and checked == total)
        finally:
            self._updating_checks = False
        if total > 0:
            self.file_count_label.setText(tr(
                "files.summary_selected",
                total, checked, done, human_size(self._total_bytes),
            ))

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
    # 快速试算预览（~1s 降采样调参）
    # ==================================================================
    def on_quick_trial(self) -> None:
        if self.worker is not None or self._trial_worker is not None:
            return
        if not self._files:
            QMessageBox.warning(self, tr("dlg.cannot_start"),
                                tr("dlg.no_tifs"))
            return
        try:
            params = self.collect_params().normalized()
        except ValueError as exc:
            QMessageBox.warning(self, tr("dlg.param_error"), str(exc))
            return

        row = self.table.currentRow()
        if not (0 <= row < len(self._files)):
            row = 0
            self.table.selectRow(0)
        stem, path = self._files[row]
        self._current_stem = stem
        self.trial_button.setEnabled(False)
        self.status_label.setText(tr("status.trial_running", stem))

        self._trial_worker = QuickTrialWorker(stem, path, params, parent=self)
        self._trial_worker.trial_ready.connect(self._on_trial_ready)
        self._trial_worker.trial_failed.connect(self._on_trial_failed)
        self._trial_worker.finished.connect(self._on_trial_finished)
        self._trial_worker.start()

    def _on_trial_ready(self, stem: str, prev_bytes: bytes,
                        over_bytes: bytes, stats: dict) -> None:
        p_pix = QPixmap()
        p_pix.loadFromData(prev_bytes, "PNG")
        o_pix = QPixmap()
        o_pix.loadFromData(over_bytes, "PNG")
        self._trial_pixmaps[stem] = {
            "preview": p_pix, "overview": o_pix, "stats": stats,
        }
        self._current_stem = stem
        self._reload_preview(prefer_trial=True)
        sc_key = stats.get("detected_scene", "")
        idx_name = (stats.get("veg_index") or "ndvi").upper()
        if sc_key:
            self._log("info", tr(
                "log.trial_done_scene", stem,
                detected_scene_label(sc_key),
                stats.get("veg_pct", 0.0),
                idx_name,
                stats.get("threshold", 0.0),
                stats.get("scale", 1.0),
            ))
        else:
            self._log("info", tr(
                "log.trial_done", stem,
                stats.get("veg_pct", 0.0),
                stats.get("threshold", 0.0),
                stats.get("scale", 1.0),
            ))
        self.status_label.setText(tr("status.ready"))

    def _on_trial_failed(self, stem: str, err: str) -> None:
        self._log("error", tr("log.trial_fail", stem, err))
        self.status_label.setText(tr("status.ready"))
        QMessageBox.warning(self, tr("dlg.param_error"), err)

    def _on_trial_finished(self) -> None:
        if self._trial_worker is not None:
            self._trial_worker.deleteLater()
            self._trial_worker = None
        if not self._running:
            self.trial_button.setEnabled(True)

    # ==================================================================
    # 批量处理流程（智能满载本机资源）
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

        selected_rows = self._checked_rows()
        if not selected_rows:
            QMessageBox.warning(self, tr("dlg.cannot_start"),
                                tr("dlg.no_checked"))
            return

        paths = [self._files[r][1] for r in selected_rows if r < len(self._files)]
        # 每次启动实时探测可用内存与核心数，智能拉满并发资源
        hw = detect_hardware()
        tuning = resolve_auto_tuning(num_tasks=len(paths), hw=hw)

        self._log("info", tr("log.batch_start", len(paths),
                             redact(output_dir)))
        self._log("info", tr(
            "log.params", params.sensor_preset,
            params.red_band, params.nir_band, params.green_band,
            method_label(params.method), params.ndvi_margin,
            params.nir_pct, params.min_veg_pixels,
            perf_label(tuning.profile), tuning.workers, tuning.threads,
        ))

        self._set_running(True)
        # 仅重置本次勾选待处理的行，保留此前已完成文件的「✓ 已处理」标注与植被占比
        for row in selected_rows:
            self._render_row_status(row, STATUS_WAIT)
            veg_item = self.table.item(row, 2)
            if veg_item is not None:
                veg_item.setText("—")
        self.progress_bar.setRange(0, len(paths))
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(True)
        self._t_start = time.time()
        self._elapsed_timer.start()

        self.worker = BatchWorker(
            paths, output_dir, params,
            workers=tuning.workers, parent=self)
        self.worker.file_status.connect(self._on_file_status)
        self.worker.file_stats.connect(self._on_file_stats)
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
        self.trial_button.setEnabled(not running)
        self.cancel_button.setEnabled(running)
        self.select_all_chk.setEnabled(not running)
        self.select_pending_btn.setEnabled(not running)
        self.scene_combo.setEnabled(not running)
        self.sensor_combo.setEnabled(not running)
        self.red_band_spin.setEnabled(not running)
        self.nir_band_spin.setEnabled(not running)
        self.green_band_spin.setEnabled(not running)
        self.band_selector_btn.setEnabled(not running)
        self.veg_index_combo.setEnabled(not running)
        self.method_combo.setEnabled(not running)
        self.ndvi_margin_spin.setEnabled(not running)
        self.nir_pct_spin.setEnabled(not running)
        self.min_pixels_spin.setEnabled(not running)
        self.input_row.setEnabled(not running)
        self.output_row.setEnabled(
            not running and not self.auto_output_chk.isChecked())
        self.auto_output_chk.setEnabled(not running)
        self.reg_chk.setEnabled(not running)
        self.shadow_chk.setEnabled(not running)
        self.green_chk.setEnabled(not running)
        self.canopy_structure_chk.setEnabled(not running)
        self.transparent_chk.setEnabled(not running)
        self.visuals_chk.setEnabled(not running)
        self.max_shift_spin.setEnabled(not running and self.reg_chk.isChecked())
        self.shadow_spin.setEnabled(not running and self.shadow_chk.isChecked())
        self.green_threshold_spin.setEnabled(
            not running and self.green_chk.isChecked())
        self.green_dilation_spin.setEnabled(
            not running and self.green_chk.isChecked())
        self.preset_combo.setEnabled(not running)
        self.save_preset_btn.setEnabled(not running)
        self.del_preset_btn.setEnabled(not running)
        self._update_method_controls()

    # ---- worker 信号槽 ----
    def _on_file_status(self, stem: str, key: str) -> None:
        row = self._row_for_stem(stem)
        if row is not None:
            self._render_row_status(row, key)
        if key == STATUS_OK and row is not None:
            self._done_stems.add(stem)
            # 处理完成后自动取消该行勾选，便于用户直接勾选下一批用不同预设处理
            name_item = self.table.item(row, 0)
            if name_item is not None:
                self._updating_checks = True
                try:
                    name_item.setCheckState(Qt.Unchecked)
                finally:
                    self._updating_checks = False
            self.table.selectRow(row)
            self._update_selection_summary()

    def _on_file_stats(self, stem: str, stats: dict) -> None:
        row = self._row_for_stem(stem)
        if row is None:
            return
        veg = stats.get("veg_pct")
        idx_name = (stats.get("veg_index") or "ndvi").upper()
        thresh = stats.get("ndvi_threshold")
        sc_key = stats.get("detected_scene", "")
        sc_lbl = detected_scene_label(sc_key) if sc_key else ""
        if veg is not None and thresh is not None:
            core_tip = f"{idx_name}>{thresh:.3f} | 植被 {veg:.1f}%"
            tip = f"{sc_lbl} | {core_tip}" if sc_lbl else core_tip
        else:
            tip = ""
        if veg is not None:
            item = self.table.item(row, 2)
            if item is not None:
                item.setText(f"{veg:.1f}%")
                if tip:
                    item.setToolTip(tip)
        st_item = self.table.item(row, 1)
        if st_item is not None and tip:
            st_item.setToolTip(tip)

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
        self._trial_pixmaps.pop(stem, None)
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
        if summary.get("summary_csv"):
            self._log("info", tr("log.summary_csv",
                                 redact(summary["summary_csv"])))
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
    # 预览（支持磁盘历史预览图自动回退 + 快速试算内存图）
    # ==================================================================
    def _show_preview_for_row(self, row: int) -> None:
        item = self.table.item(row, 0)
        if item is None:
            return
        self._current_stem = item.text()
        self._reload_preview()

    def _find_preview_entry(self, stem: str) -> dict | None:
        entry = self._previews.get(stem)
        if entry:
            return entry
        out_dir = self._output_dir()
        if out_dir and os.path.isdir(out_dir):
            over = os.path.join(out_dir, f"{stem}_overview.png")
            prev = os.path.join(out_dir, f"{stem}_preview.png")
            if os.path.isfile(over) or os.path.isfile(prev):
                found = {
                    "overview": over if os.path.isfile(over) else prev,
                    "preview": prev if os.path.isfile(prev) else over,
                }
                self._previews[stem] = found
                return found
        return None

    def _reload_preview(self, prefer_trial: bool = False) -> None:
        stem = self._current_stem
        if not stem:
            return
        kind = self.preview_combo.currentData()
        key = "overview" if kind == "overview" else "preview"

        trial = self._trial_pixmaps.get(stem)
        entry = None if prefer_trial else self._find_preview_entry(stem)
        if entry is None and trial is not None:
            pix = trial.get(key)
            if pix is not None and not pix.isNull():
                stats = trial.get("stats") or {}
                self.image_label.set_image(pix)
                sc_key = stats.get("detected_scene", "")
                idx_name = (stats.get("veg_index") or "ndvi").upper()
                if sc_key:
                    self.preview_title.setText(tr(
                        "preview.trial_title_scene", stem,
                        detected_scene_label(sc_key),
                        stats.get("veg_pct", 0.0),
                        idx_name,
                        stats.get("threshold", 0.0),
                    ))
                else:
                    self.preview_title.setText(tr(
                        "preview.trial_title", stem,
                        stats.get("veg_pct", 0.0), stats.get("threshold", 0.0),
                    ))
                if self.tabs is not None:
                    self.tabs.setCurrentIndex(1)
                return

        if not entry:
            self.preview_title.setText(tr("preview.not_ready", stem))
            self.image_label.clear_image(tr("preview.not_ready_hint"))
            return
        path = entry.get(key)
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
    def _render_log_line(self, stamp: str, level: str, text: str) -> None:
        colors = (_LOG_COLORS_DARK_PANEL if self._dark
                  else _LOG_COLORS_LIGHT_PANEL)
        ts_color = _LOG_TS_DARK if self._dark else _LOG_TS_LIGHT
        color = colors.get(level, colors["info"])
        self.log_view.appendHtml(
            f'<span style="color:{ts_color}">[{stamp}]</span> '
            f'<span style="color:{color}">{_html_escape(redact(text))}</span>'
        )

    def _rerender_log(self) -> None:
        self.log_view.clear()
        for stamp, level, text in self._log_entries:
            self._render_log_line(stamp, level, text)

    def _log(self, level: str, text: str) -> None:
        clean = redact(text)
        stamp = time.strftime("%H:%M:%S")
        self._log_entries.append((stamp, level, clean))
        if len(self._log_entries) > 3000:
            del self._log_entries[:500]
        self._render_log_line(stamp, level, clean)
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
    # 事件（支持拖入文件夹或 ENVI .hdr 波长文件）
    # ==================================================================
    def _on_auto_output_toggled(self, checked: bool) -> None:
        self.output_row.setEnabled(not checked and not self._running)

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        for url in event.mimeData().urls():
            path = url.toLocalFile()
            if not path:
                continue
            if os.path.isdir(path):
                self.input_row.set_text(path)
                self.refresh_file_list()
                self._log("info", tr("log.input_switched", redact(path)))
                break
            if os.path.isfile(path) and path.lower().endswith(".hdr"):
                pairs = parse_envi_hdr(path)
                if pairs:
                    wl_map = dict(pairs)
                    rec = recommend_all_bands(wl_map)
                    self._updating_sensor = True
                    try:
                        self._band_wavelengths = wl_map
                        self._rededge_band = rec["rededge"]
                        self._blue_band = rec["blue"]
                        idx = self.sensor_combo.findData(SENSOR_CUSTOM)
                        self.sensor_combo.setCurrentIndex(max(0, idx))
                        self.red_band_spin.setValue(rec["red"])
                        self.nir_band_spin.setValue(rec["nir"])
                        self.green_band_spin.setValue(rec["green"])
                    finally:
                        self._updating_sensor = False
                    self._update_band_summary()
                    self._log("info", tr("log.hdr_loaded", len(wl_map),
                                         rec["red"], rec["nir"], rec["green"]))
                break

    def closeEvent(self, event) -> None:
        if self.worker is not None:
            if not self._ask_yes_no(tr("dlg.running_title"),
                                    tr("dlg.running_confirm")):
                event.ignore()
                return
            self.worker.request_cancel()
            self.worker.wait(8000)
        if self._trial_worker is not None:
            self._trial_worker.wait(3000)
        self._save_config()
        self._elapsed_timer.stop()
        self._theme_timer.stop()
        event.accept()


def _html_escape(text: str) -> str:
    return (text.replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;"))
