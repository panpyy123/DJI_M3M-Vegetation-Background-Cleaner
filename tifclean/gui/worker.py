"""批量处理后台线程：把 run_batch 的事件桥接到 Qt 信号。

文件状态通过"状态键"传递（ok/fail/cancelled/running），
由界面按当前语言渲染，避免线程与语言耦合。
"""
from __future__ import annotations

import logging
import os
import threading
from typing import List

from PySide6.QtCore import QThread, Signal

from ..batch import run_batch
from ..i18n import stage_label, tr
from ..params import ProcessingParams
from ..preview import generate_preview_from_cleaned
from ..privacy import redact

log = logging.getLogger(__name__)

__all__ = ["BatchWorker"]

STATUS_OK = "ok"
STATUS_FAIL = "fail"
STATUS_CANCELLED = "cancelled"
STATUS_RUNNING = "running"


class BatchWorker(QThread):
    """在后台线程中批量处理 TIF 文件。"""

    file_status = Signal(str, str)        # stem, 状态键
    stage_update = Signal(str, str, str)  # stem, 阶段键, 细节
    progress = Signal(int, int)           # 已完成数, 总数
    preview_ready = Signal(str, str, str)  # stem, 预览图, 概览图
    log_message = Signal(str, str)        # 级别(info/warn/error), 文本
    finished_summary = Signal(dict)

    def __init__(self, files: List[str], output_dir: str,
                 params: ProcessingParams, workers: int = 1,
                 parent=None):
        super().__init__(parent)
        self._files = list(files)
        self._output_dir = output_dir
        self._params = params.normalized()
        self._workers = max(1, min(int(workers), 32))
        self._cancel_event = threading.Event()
        self._completed_count = 0
        self._inputs = {}
        self._results = {}
        for path in self._files:
            stem = os.path.splitext(os.path.basename(path))[0]
            self._inputs[stem] = path

    # ------------------------------------------------------------------
    def request_cancel(self) -> None:
        self._cancel_event.set()

    # ------------------------------------------------------------------
    def run(self) -> None:  # QThread 入口
        summary = {"success": 0, "failed": 0, "cancelled": 0,
                   "elapsed": 0.0, "error": None}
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
        except Exception as exc:  # 兜底：任何意外都要通知界面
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
        for stem, path in self._results.items():
            if self._cancel_event.is_set():
                return
            try:
                preview, overview = generate_preview_from_cleaned(
                    path, self._inputs[stem], self._output_dir
                )
                self.preview_ready.emit(stem, preview, overview)
                self.log_message.emit(
                    "info", f"[{stem}] {tr('log.file_preview_done')}")
            except Exception as exc:
                self.log_message.emit(
                    "warn",
                    f"[{stem}] {tr('log.file_preview_fail')}: "
                    f"{redact(str(exc))}")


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
