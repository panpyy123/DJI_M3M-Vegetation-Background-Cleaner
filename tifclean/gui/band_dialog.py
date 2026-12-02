"""波段选择器对话框：支持 14 种传感器预设、Excel 直接粘贴波长、ENVI .hdr 导入与全波段自动匹配。"""
from __future__ import annotations

from typing import Dict, Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QDialog, QDialogButtonBox,
    QDoubleSpinBox, QFileDialog, QGroupBox, QHBoxLayout, QHeaderView,
    QLabel, QMessageBox, QPlainTextEdit, QPushButton, QSpinBox,
    QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from ..i18n import get_language, tr
from ..sensors import (
    SENSOR_CUSTOM, SENSOR_ORDER, format_band_wavelength, get_sensor_preset,
    parse_envi_hdr, parse_wavelength_text, read_raster_wavelengths,
    recommend_all_bands,
)
from .widgets import disable_wheel_on_inputs

__all__ = ["BandSelectorDialog"]


class _PasteTextDialog(QDialog):
    """当剪贴板为空或无法识别时，提供多行粘贴输入框。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("bs.paste_dialog_title"))
        self.resize(520, 320)
        layout = QVBoxLayout(self)
        prompt = QLabel(tr("bs.paste_dialog_prompt"))
        prompt.setWordWrap(True)
        layout.addWidget(prompt)
        self.editor = QPlainTextEdit()
        self.editor.setPlaceholderText(
            "Band 1\t350\nBand 2\t354\nBand 3\t358\n...\n"
            "或者直接粘贴 Excel 单列波长 / ENVI Wavelength = {350,354,...}"
        )
        layout.addWidget(self.editor, 1)
        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def text(self) -> str:
        return self.editor.toPlainText()


class BandSelectorDialog(QDialog):
    """交互式波段波长表与 Red/NIR/Green/RedEdge/Blue 选择器。"""

    def __init__(
        self,
        *,
        sensor_preset: str = "dji_m3m",
        red_band: int = 2,
        nir_band: int = 4,
        green_band: int = 1,
        rededge_band: int = 3,
        blue_band: int = 0,
        wavelengths: Optional[Dict[int, float]] = None,
        sample_raster_path: Optional[str] = None,
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowTitle(tr("bs.title"))
        self.resize(800, 650)
        self.setMinimumSize(680, 520)

        self._sensor_preset = sensor_preset
        self._sample_raster_path = sample_raster_path
        self._wavelengths: Dict[int, float] = dict(wavelengths or {})
        if not self._wavelengths:
            preset = get_sensor_preset(sensor_preset)
            if preset is not None:
                self._wavelengths = preset.wavelength_map()

        self._red_band = max(1, int(red_band))
        self._nir_band = max(1, int(nir_band))
        self._green_band = max(1, int(green_band))
        self._rededge_band = max(0, int(rededge_band))
        self._blue_band = max(0, int(blue_band))
        self._populating = False

        self._build_ui()
        disable_wheel_on_inputs(self)
        self._populate_table()
        self._sync_spinboxes()
        self._update_roles_column()

        shortcut = QShortcut(QKeySequence.StandardKey.Paste, self)
        shortcut.activated.connect(self._on_paste_clicked)

    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(10)

        hint = QLabel(tr("bs.hint"))
        hint.setObjectName("hintLabel")
        hint.setWordWrap(True)
        root.addWidget(hint)

        # ---- 顶部：传感器快速载入 ----
        preset_row = QHBoxLayout()
        preset_row.setSpacing(8)
        preset_row.addWidget(QLabel(tr("bs.preset_label")))
        self.preset_combo = QComboBox()
        lang = get_language()
        for key in SENSOR_ORDER:
            preset = get_sensor_preset(key)
            if preset is not None:
                self.preset_combo.addItem(preset.display_name(lang), key)
            else:
                self.preset_combo.addItem(tr("sensor.custom"), SENSOR_CUSTOM)
        idx = self.preset_combo.findData(self._sensor_preset)
        self.preset_combo.setCurrentIndex(max(0, idx))
        self.preset_combo.currentIndexChanged.connect(self._on_preset_changed)
        preset_row.addWidget(self.preset_combo, 1)
        root.addLayout(preset_row)

        tool_row = QHBoxLayout()
        tool_row.setSpacing(8)
        self.paste_btn = QPushButton(tr("bs.paste_btn"))
        self.paste_btn.clicked.connect(self._on_paste_clicked)
        tool_row.addWidget(self.paste_btn)

        self.hdr_btn = QPushButton(tr("bs.import_hdr"))
        self.hdr_btn.clicked.connect(self._on_import_hdr)
        tool_row.addWidget(self.hdr_btn)

        self.detect_btn = QPushButton(tr("bs.detect_file"))
        self.detect_btn.clicked.connect(self._on_detect_from_raster)
        tool_row.addWidget(self.detect_btn)

        tool_row.addStretch(1)
        self.count_label = QLabel()
        self.count_label.setObjectName("hintLabel")
        tool_row.addWidget(self.count_label)

        self.clear_btn = QPushButton(tr("bs.clear"))
        self.clear_btn.clicked.connect(self._on_clear_table)
        tool_row.addWidget(self.clear_btn)
        root.addLayout(tool_row)

        # ---- 中间：波段-波长表格 ----
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels([
            tr("bs.col_band"), tr("bs.col_wl"), tr("bs.col_role"),
        ])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(25)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table.itemChanged.connect(self._on_table_item_changed)
        root.addWidget(self.table, 1)

        # ---- 快捷指定按钮行 ----
        btn_assign = QHBoxLayout()
        btn_assign.setSpacing(6)
        for key, role in (
            ("bs.set_red", "red"),
            ("bs.set_nir", "nir"),
            ("bs.set_green", "green"),
            ("bs.set_rededge", "rededge"),
            ("bs.set_blue", "blue"),
        ):
            btn = QPushButton(tr(key))
            btn.clicked.connect(lambda _c=False, r=role: self._assign_selected(r))
            btn_assign.addWidget(btn)
        btn_assign.addStretch(1)
        root.addLayout(btn_assign)

        # ---- 5 个波段编号微调行（0 表示该相机无该波段） ----
        spin_row = QHBoxLayout()
        spin_row.setSpacing(6)
        self.red_spin = QSpinBox()
        self.red_spin.setRange(1, 2048)
        self.nir_spin = QSpinBox()
        self.nir_spin.setRange(1, 2048)
        self.green_spin = QSpinBox()
        self.green_spin.setRange(1, 2048)
        self.rededge_spin = QSpinBox()
        self.rededge_spin.setRange(0, 2048)
        self.rededge_spin.setSpecialValueText("—")
        self.blue_spin = QSpinBox()
        self.blue_spin.setRange(0, 2048)
        self.blue_spin.setSpecialValueText("—")
        for label_k, sp in (
            ("band.red", self.red_spin),
            ("band.nir", self.nir_spin),
            ("band.green", self.green_spin),
            ("band.rededge", self.rededge_spin),
            ("band.blue", self.blue_spin),
        ):
            spin_row.addWidget(QLabel(tr(label_k)))
            sp.valueChanged.connect(self._on_spin_changed)
            spin_row.addWidget(sp, 1)
        root.addLayout(spin_row)

        # ---- 按目标波长自动匹配 ----
        match_group = QGroupBox(tr("bs.auto_match_group"))
        mlayout = QHBoxLayout(match_group)
        mlayout.setSpacing(6)

        def _wl_spin(val: float) -> QDoubleSpinBox:
            sp = QDoubleSpinBox()
            sp.setRange(300, 2500)
            sp.setDecimals(0)
            sp.setSuffix(" nm")
            sp.setValue(val)
            return sp

        mlayout.addWidget(QLabel("Green:"))
        self.target_green = _wl_spin(555)
        mlayout.addWidget(self.target_green)

        mlayout.addWidget(QLabel("Red:"))
        self.target_red = _wl_spin(670)
        mlayout.addWidget(self.target_red)

        mlayout.addWidget(QLabel("RedEdge:"))
        self.target_rededge = _wl_spin(722)
        mlayout.addWidget(self.target_rededge)

        mlayout.addWidget(QLabel("NIR:"))
        self.target_nir = _wl_spin(800)
        mlayout.addWidget(self.target_nir)

        self.auto_match_btn = QPushButton(tr("bs.auto_match"))
        self.auto_match_btn.clicked.connect(self._on_auto_match)
        mlayout.addWidget(self.auto_match_btn)
        root.addWidget(match_group)

        # ---- 底部状态与确认按钮 ----
        bottom = QHBoxLayout()
        self.summary_label = QLabel()
        self.summary_label.setObjectName("hintLabel")
        bottom.addWidget(self.summary_label, 1)

        self.ok_btn = QPushButton(tr("bs.apply"))
        self.ok_btn.setObjectName("primaryButton")
        self.ok_btn.clicked.connect(self._on_accept)
        self.cancel_btn = QPushButton(tr("bs.cancel"))
        self.cancel_btn.clicked.connect(self.reject)
        bottom.addWidget(self.cancel_btn)
        bottom.addWidget(self.ok_btn)
        root.addLayout(bottom)

    # ------------------------------------------------------------------
    def _populate_table(self) -> None:
        self._populating = True
        try:
            self.table.setRowCount(0)
            for band, wl in sorted(self._wavelengths.items()):
                row = self.table.rowCount()
                self.table.insertRow(row)

                b_item = QTableWidgetItem(f"Band {band}")
                b_item.setData(Qt.UserRole, band)
                b_item.setFlags(b_item.flags() & ~Qt.ItemIsEditable)
                b_item.setTextAlignment(Qt.AlignCenter)
                self.table.setItem(row, 0, b_item)

                w_item = QTableWidgetItem(f"{wl:g}")
                w_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.table.setItem(row, 1, w_item)

                r_item = QTableWidgetItem("")
                r_item.setFlags(r_item.flags() & ~Qt.ItemIsEditable)
                r_item.setTextAlignment(Qt.AlignCenter)
                self.table.setItem(row, 2, r_item)
            self.count_label.setText(tr("bs.count", len(self._wavelengths)))
        finally:
            self._populating = False
        self._update_roles_column()

    def _sync_spinboxes(self) -> None:
        for spin, val in (
            (self.red_spin, self._red_band),
            (self.nir_spin, self._nir_band),
            (self.green_spin, self._green_band),
            (self.rededge_spin, self._rededge_band),
            (self.blue_spin, self._blue_band),
        ):
            spin.blockSignals(True)
            spin.setValue(val)
            spin.blockSignals(False)

    def _update_roles_column(self) -> None:
        self._populating = True
        try:
            for row in range(self.table.rowCount()):
                b_item = self.table.item(row, 0)
                r_item = self.table.item(row, 2)
                if b_item is None or r_item is None:
                    continue
                band = int(b_item.data(Qt.UserRole))
                roles = []
                if band == self._red_band:
                    roles.append("Red")
                if band == self._nir_band:
                    roles.append("NIR")
                if band == self._green_band:
                    roles.append("Green")
                if band == self._rededge_band and self._rededge_band > 0:
                    roles.append("RedEdge")
                if band == self._blue_band and self._blue_band > 0:
                    roles.append("Blue")
                r_item.setText(" / ".join(roles))
        finally:
            self._populating = False

        r_txt = f"R={format_band_wavelength(self._red_band, self._wavelengths)}"
        n_txt = f"NIR={format_band_wavelength(self._nir_band, self._wavelengths)}"
        g_txt = f"G={format_band_wavelength(self._green_band, self._wavelengths)}"
        if self._wavelengths:
            self.summary_label.setText(
                tr("band.summary", r_txt, n_txt, g_txt, len(self._wavelengths))
            )
        else:
            self.summary_label.setText(
                tr("band.summary_no_wl", r_txt, n_txt, g_txt)
            )

    # ------------------------------------------------------------------
    def _on_preset_changed(self, _index: int) -> None:
        key = self.preset_combo.currentData()
        self._sensor_preset = key or SENSOR_CUSTOM
        preset = get_sensor_preset(self._sensor_preset)
        if preset is None:
            return
        self._wavelengths = preset.wavelength_map()
        self._red_band = preset.red_band
        self._nir_band = preset.nir_band
        self._green_band = preset.green_band
        self._rededge_band = preset.rededge_band
        self._blue_band = preset.blue_band
        self._populate_table()
        self._sync_spinboxes()
        self._update_roles_column()

    def _apply_parsed_wavelengths(self, pairs) -> None:
        self._wavelengths = dict(pairs)
        self._sensor_preset = SENSOR_CUSTOM
        self.preset_combo.blockSignals(True)
        idx = self.preset_combo.findData(SENSOR_CUSTOM)
        if idx >= 0:
            self.preset_combo.setCurrentIndex(idx)
        self.preset_combo.blockSignals(False)

        rec = recommend_all_bands(
            self._wavelengths,
            target_green=self.target_green.value(),
            target_red=self.target_red.value(),
            target_rededge=self.target_rededge.value(),
            target_nir=self.target_nir.value(),
        )
        self._blue_band = rec["blue"]
        self._green_band = rec["green"]
        self._red_band = rec["red"]
        self._rededge_band = rec["rededge"]
        self._nir_band = rec["nir"]
        self._populate_table()
        self._sync_spinboxes()
        self._update_roles_column()

    def _on_paste_clicked(self) -> None:
        clip = QApplication.clipboard().text() or ""
        pairs = parse_wavelength_text(clip)
        if not pairs:
            dlg = _PasteTextDialog(self)
            if dlg.exec() != QDialog.Accepted:
                return
            pairs = parse_wavelength_text(dlg.text())
        if not pairs:
            QMessageBox.warning(self, tr("bs.paste_dialog_title"),
                                tr("bs.paste_empty"))
            return
        self._apply_parsed_wavelengths(pairs)
        QMessageBox.information(self, tr("bs.paste_dialog_title"),
                                tr("bs.paste_ok", len(pairs)))

    def _on_import_hdr(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, tr("bs.import_hdr"), "", tr("bs.hdr_filter")
        )
        if not path:
            return
        pairs = parse_envi_hdr(path)
        if not pairs:
            QMessageBox.warning(self, tr("bs.import_hdr"), tr("bs.hdr_fail"))
            return
        self._apply_parsed_wavelengths(pairs)
        QMessageBox.information(self, tr("bs.import_hdr"),
                                tr("bs.paste_ok", len(pairs)))

    def _on_detect_from_raster(self) -> None:
        if not self._sample_raster_path:
            QMessageBox.information(self, tr("bs.detect_file"),
                                    tr("bs.detect_no_file"))
            return
        pairs = read_raster_wavelengths(self._sample_raster_path)
        if pairs:
            self._apply_parsed_wavelengths(pairs)
            QMessageBox.information(self, tr("bs.detect_file"),
                                    tr("bs.paste_ok", len(pairs)))
            return
        count = 0
        try:
            import rasterio
            with rasterio.open(self._sample_raster_path) as src:
                count = src.count
        except Exception:
            pass
        QMessageBox.information(self, tr("bs.detect_file"),
                                tr("bs.detect_fail", count))

    def _on_clear_table(self) -> None:
        self._wavelengths = {}
        self._sensor_preset = SENSOR_CUSTOM
        self.preset_combo.blockSignals(True)
        idx = self.preset_combo.findData(SENSOR_CUSTOM)
        if idx >= 0:
            self.preset_combo.setCurrentIndex(idx)
        self.preset_combo.blockSignals(False)
        self._populate_table()

    def _on_table_item_changed(self, item: QTableWidgetItem) -> None:
        if self._populating or item.column() != 1:
            return
        b_item = self.table.item(item.row(), 0)
        if b_item is None:
            return
        band = int(b_item.data(Qt.UserRole))
        try:
            wl = float(item.text().strip().rstrip("nmNM "))
            if wl > 0:
                self._wavelengths[band] = wl
                self._sensor_preset = SENSOR_CUSTOM
                self._update_roles_column()
        except ValueError:
            pass

    def _assign_selected(self, role: str) -> None:
        row = self.table.currentRow()
        if row < 0:
            return
        b_item = self.table.item(row, 0)
        if b_item is None:
            return
        band = int(b_item.data(Qt.UserRole))
        if role == "red":
            self._red_band = band
        elif role == "nir":
            self._nir_band = band
        elif role == "green":
            self._green_band = band
        elif role == "rededge":
            self._rededge_band = band
        elif role == "blue":
            self._blue_band = band
        self._sync_spinboxes()
        self._update_roles_column()

    def _on_spin_changed(self) -> None:
        self._red_band = self.red_spin.value()
        self._nir_band = self.nir_spin.value()
        self._green_band = self.green_spin.value()
        self._rededge_band = self.rededge_spin.value()
        self._blue_band = self.blue_spin.value()
        self._update_roles_column()

    def _on_auto_match(self) -> None:
        if not self._wavelengths:
            return
        rec = recommend_all_bands(
            self._wavelengths,
            target_green=self.target_green.value(),
            target_red=self.target_red.value(),
            target_rededge=self.target_rededge.value(),
            target_nir=self.target_nir.value(),
        )
        self._blue_band = rec["blue"]
        self._green_band = rec["green"]
        self._red_band = rec["red"]
        self._rededge_band = rec["rededge"]
        self._nir_band = rec["nir"]
        self._sync_spinboxes()
        self._update_roles_column()

    def _on_accept(self) -> None:
        self.accept()

    # ------------------------------------------------------------------
    def result_config(self) -> dict:
        return {
            "sensor_preset": self._sensor_preset,
            "red_band": self._red_band,
            "nir_band": self._nir_band,
            "green_band": self._green_band,
            "rededge_band": self._rededge_band,
            "blue_band": self._blue_band,
            "band_wavelengths": dict(self._wavelengths),
        }
