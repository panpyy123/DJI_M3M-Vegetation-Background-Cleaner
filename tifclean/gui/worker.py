"""批量处理与快速试算后台线程：把事件安全桥接到 Qt 信号。

- BatchWorker：多进程/多线程批处理 + 并发降采样预览图生成
- QuickTrialWorker：单文件 ~1 秒降采样试算，用于交互式调参
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import io
import logging
import threading
from typing import Dict, List, Optional

from PySide6.QtCore import QThread, Signal

from ..batch import build_unique_stems, run_batch
from ..core.processing import quick_trial
from ..i18n import stage_label, tr
from ..params import ProcessingParams
from ..performance import resolve_tuning
from ..preview import generate_preview_from_cleaned, render_overview_image
from ..privacy import redact

log = logging.getLogger(__name__)

__all__ = [
    "BatchWorker",
    "QuickTrialWorker",
    "STATUS_OK",
    "STATUS_FAIL",
    "STATUS_CANCELLED",
    "STATUS_RUNNING",
    "status_label",
    "stage_name",
]

STATUS_OK = "ok"
STATUS_FAIL = "fail"
STATUS_CANCELLED = "cancelled"
STATUS_RUNNING = "running"


class BatchWorker(QThread):
    """在后台线程中批量处理多光谱/高光谱影像文件。"""

    file_status = Signal(str, str)        # stem, 状态键
    file_stats = Signal(str, dict)        # stem, 统计字典
    stage_update = Signal(str, str, str)  # stem, 阶段键, 细节
    progress = Signal(int, int)           # 已完成数, 总数
    preview_ready = Signal(str, str, str)  # stem, 预览图, 概览图
    log_message = Signal(str, str)        # 级别(info/warn/error), 文本
    finished_summary = Signal(dict)

    def __init__(self, files: List[str], output_dir: str,
                 params: ProcessingParams, workers: Optional[int] = None,
                 parent=None):
        super().__init__(parent)
        self._files = list(files)
        self._output_dir = output_dir
        self._params = params.normalized()
        self._workers = (None if workers is None
                         else max(1, min(int(workers), 32)))
        self._cancel_event = threading.Event()
        self._completed_count = 0
        self._inputs: Dict[str, str] = dict(build_unique_stems(self._files))
        self._results: Dict[str, str] = {}
        self._stats: Dict[str, dict] = {}

    # ------------------------------------------------------------------
    def request_cancel(self) -> None:
        self._cancel_event.set()

    # ------------------------------------------------------------------
    def run(self) -> None:  # QThread 入口
        summary = {"success": 0, "failed": 0, "cancelled": 0,
                   "elapsed": 0.0, "error": None, "summary_csv": None}
        try:
            summary = run_batch(
                self._files, self._output_dir, self._params,
                workers=self._workers,
                progress_cb=self._on_event,
                cancel_event=self._cancel_event,
            )
            if (summary["success"] and self._params.save_visuals
                    and not self._cancel_event.is_set()):
                self._generate_previews()
        except Exception as exc:
            import traceback
            summary["error"] = redact(traceback.format_exc())
            log.exception("批量处理意外终止")
            self.log_message.emit("error",
                                  f"{tr('log.batch_error')}:\n{exc}")
        self.finished_summary.emit(summary)

    # ------------------------------------------------------------------
    def _on_event(self, event: dict) -> None:
        etype = event.get("type")
        if etype == "log":
            self.log_message.emit(event.get("level", "info"),
                                  event.get("text", ""))
        elif etype == "file_start":
            self.file_status.emit(event.get("file", "?"), STATUS_RUNNING)
        elif etype == "stage":
            self.stage_update.emit(event.get("file", "?"),
                                   event.get("stage", ""),
                                   event.get("detail", ""))
        elif etype == "file_done":
            stem = event.get("file", "?")
            self._completed_count += 1
            if event.get("cancelled"):
                self.file_status.emit(stem, STATUS_CANCELLED)
                self.log_message.emit(
                    "warn", f"[{stem}] {tr('log.file_cancelled')}")
            elif event.get("ok"):
                self._results[stem] = event.get("path")
                stats = event.get("stats") or {}
                self._stats[stem] = stats
                if stats:
                    self.file_stats.emit(stem, stats)
                self.file_status.emit(stem, STATUS_OK)
                self.log_message.emit(
                    "info", f"[{stem}] {tr('log.file_done')}")
            else:
                self.file_status.emit(stem, STATUS_FAIL)
                self.log_message.emit(
                    "error",
                    f"[{stem}] {tr('log.file_failed')}:\n"
                    f"{redact(event.get('error') or '')}")
            self.progress.emit(self._completed_count, len(self._files))

    def _generate_previews(self) -> None:
        tuning = resolve_tuning(
            self._params.performance_profile,
            workers=self._workers if self._workers is not None else 1,
            threads=self._params.threads,
            chunk_mb=self._params.chunk_mb,
            num_tasks=len(self._results),
        )
        items = list(self._results.items())

        def _one(pair):
            stem, path = pair
            if self._cancel_event.is_set():
                return
            try:
                st = self._stats.get(stem) or {}
                thresh = st.get("ndvi_threshold")
                used_index = st.get("veg_index", self._params.veg_index)
                preview, overview = generate_preview_from_cleaned(
                    path, self._inputs[stem], self._output_dir,
                    red_band=self._params.red_band,
                    nir_band=self._params.nir_band,
                    green_band=self._params.green_band,
                    rededge_band=self._params.rededge_band,
                    blue_band=self._params.blue_band,
                    veg_index=used_index,
                    ndvi_thresh=thresh,
                    transparent_background=self._params.transparent_background,
                )
                self.preview_ready.emit(stem, preview, overview)
                self.log_message.emit(
                    "info", f"[{stem}] {tr('log.file_preview_done')}")
            except Exception as exc:
                self.log_message.emit(
                    "warn",
                    f"[{stem}] {tr('log.file_preview_fail')}: "
                    f"{redact(str(exc))}")

        if tuning.preview_workers > 1 and len(items) > 1:
            with ThreadPoolExecutor(max_workers=tuning.preview_workers) as pool:
                list(pool.map(_one, items))
        else:
            for item in items:
                _one(item)


class QuickTrialWorker(QThread):
    """单文件降采样快速试算线程（在主线程之外计算，返回 PNG 字节流）。"""

    trial_ready = Signal(str, bytes, bytes, dict)  # stem, preview_png, overview_png, stats
    trial_failed = Signal(str, str)                # stem, error_text

    def __init__(self, stem: str, input_path: str, params: ProcessingParams,
                 parent=None):
        super().__init__(parent)
        self._stem = stem
        self._input_path = input_path
        self._params = params.normalized()

    def run(self) -> None:
        try:
            ndvi, clean, view_nir, stats = quick_trial(
                self._input_path, self._params, max_dim=1024
            )
            prev_img, over_img = render_overview_image(
                ndvi, clean, view_nir,
                ndvi_thresh=stats.get("threshold"),
                index_name=stats.get("veg_index", self._params.veg_index),
                transparent_background=self._params.transparent_background,
            )
            b_prev = io.BytesIO()
            prev_img.save(b_prev, format="PNG")
            b_over = io.BytesIO()
            over_img.save(b_over, format="PNG")
            self.trial_ready.emit(
                self._stem, b_prev.getvalue(), b_over.getvalue(), stats
            )
        except Exception as exc:
            self.trial_failed.emit(self._stem, redact(str(exc)))


def status_label(status_key: str) -> str:
    """状态键 → 当前语言文本。"""
    return {
        STATUS_OK: tr("status.ok"),
        STATUS_FAIL: tr("status.fail"),
        STATUS_CANCELLED: tr("status.cancelled"),
        STATUS_RUNNING: tr("status.running"),
    }.get(status_key, status_key)


def stage_name(stage_key: str) -> str:
    return stage_label(stage_key)
