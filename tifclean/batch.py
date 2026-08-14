"""批量处理：多进程并行 + 阶段进度事件 + 协作式取消。

进程池不可用（如受限环境禁用命名管道、杀软拦截 spawn）时自动
退回同进程串行执行，并通过 log 事件告知调用方。

事件协议（progress_cb 收到的 dict）：
- {"type": "stage", "file": stem, "stage": str, "detail": str}
  单个文件处理阶段更新
- {"type": "file_start", "file": stem}
  开始处理某个文件
- {"type": "file_done", "file": stem, "ok": bool, "path": str|None,
   "error": str|None, "cancelled": bool}
  单个文件结束
- {"type": "log", "level": "info|warn|error", "text": str}
  运行期提示（如降级为串行处理）
- {"type": "batch_done", "success": int, "failed": int, "cancelled": int,
   "elapsed": float}
  整批结束
"""
from __future__ import annotations

import concurrent.futures
import multiprocessing
import os
import time
import traceback
from concurrent.futures.process import BrokenProcessPool
from typing import Callable, Iterable, Optional

from .core.processing import ProcessingCancelled, remove_ground
from .params import ProcessingParams

__all__ = ["run_batch", "batch_files_in_dir"]

ProgressCallback = Callable[[dict], None]


# 进程内共享环境：进程池通过 initializer 注入，串行模式直接写入。
# Queue/Event 不能作为 submit 参数 pickle（"should only be shared through
# inheritance"），这是跨进程传递它们的标准方式。
_GLOBALS: dict = {}


def _init_worker_env(report_q=None, cancel_evt=None, direct_cb=None):
    _GLOBALS.update(report_q=report_q, cancel_evt=cancel_evt,
                    direct_cb=direct_cb)


def _worker_process(payload):
    """在子进程中执行单文件处理。

    必须是模块级函数：spawn 会把该函数 pickle 到子进程，
    嵌套函数（闭包）无法 pickle。事件经 _GLOBALS 中的队列/回调上报。
    """
    input_path, output_folder, params = payload
    stem = os.path.splitext(os.path.basename(input_path))[0]
    report_q = _GLOBALS.get("report_q")
    cancel_evt = _GLOBALS.get("cancel_evt")
    direct_cb = _GLOBALS.get("direct_cb")

    def report(event: dict) -> None:
        if direct_cb is not None:
            try:
                direct_cb(event)
            except Exception:
                pass
        elif report_q is not None:
            try:
                report_q.put_nowait(event)
            except Exception:
                pass

    report({"type": "file_start", "file": stem})
    try:
        out_path = remove_ground(
            input_path, output_folder, params,
            progress=lambda stage, detail="": report(
                {"type": "stage", "file": stem, "stage": stage,
                 "detail": detail}),
            cancel=(cancel_evt.is_set if cancel_evt is not None else None),
        )
        return {"file": stem, "ok": True, "path": out_path,
                "error": None, "cancelled": False}
    except ProcessingCancelled:
        return {"file": stem, "ok": False, "path": None,
                "error": None, "cancelled": True}
    except Exception:
        return {"file": stem, "ok": False, "path": None,
                "error": traceback.format_exc(), "cancelled": False}


def _drain_queue(report_q, progress_cb):
    """把队列里积压的事件全部转发给 progress_cb。"""
    if progress_cb is None:
        try:
            while True:
                report_q.get_nowait()
        except Exception:
            return
    while True:
        try:
            event = report_q.get_nowait()
        except Exception:
            return
        try:
            progress_cb(event)
        except Exception:
            pass


def _record(emit, summary, result) -> None:
    if result.get("cancelled"):
        summary["cancelled"] += 1
    elif result.get("ok"):
        summary["success"] += 1
    else:
        summary["failed"] += 1
    emit({"type": "file_done", **result})


def _run_pool_impl(tasks, workers, emit, cancel_event, stage_interval,
                   summary) -> None:
    """多进程并行；spawn 失败抛 OSError/BrokenProcessPool，由调用方降级。"""
    ctx = multiprocessing.get_context("spawn")
    report_q = ctx.Queue()
    mp_cancel = ctx.Event()
    executor = concurrent.futures.ProcessPoolExecutor(
        max_workers=workers, mp_context=ctx,
        initializer=_init_worker_env,
        initargs=(report_q, mp_cancel),
    )
    try:
        future_to_task = {}
        for task in tasks:
            future_to_task[executor.submit(_worker_process, task)] = task
        pending = set(future_to_task)
        while pending:
            finished, pending = concurrent.futures.wait(
                pending, timeout=stage_interval)
            _drain_queue(report_q, emit)
            if cancel_event is not None and cancel_event.is_set():
                mp_cancel.set()
            for future in finished:
                task = future_to_task.get(future, (None, None, None))
                try:
                    result = future.result()
                except Exception:
                    stem = (os.path.splitext(os.path.basename(task[0]))[0]
                            if task[0] else "?")
                    result = {"file": stem, "ok": False, "path": None,
                              "error": traceback.format_exc(),
                              "cancelled": False}
                _record(emit, summary, result)
        _drain_queue(report_q, emit)
    finally:
        executor.shutdown(wait=True, cancel_futures=True)


def _run_serial_impl(tasks, emit, cancel_event, summary) -> None:
    _init_worker_env(direct_cb=emit, cancel_evt=cancel_event)
    for task in tasks:
        if cancel_event is not None and cancel_event.is_set():
            stem = os.path.splitext(os.path.basename(task[0]))[0]
            _record(emit, summary,
                    {"file": stem, "ok": False, "path": None,
                     "error": None, "cancelled": True})
            continue
        result = _worker_process(task)
        _record(emit, summary, result)


def run_batch(tif_files: Iterable[str],
              output_dir: str,
              params: ProcessingParams,
              workers: int = 1,
              progress_cb: Optional[ProgressCallback] = None,
              cancel_event=None,
              stage_interval: float = 0.2) -> dict:
    """
    批量处理 TIF 文件。

    cancel_event 可为任意带 is_set() 的对象（如 threading.Event）；
    置位后：尚未开始的文件被跳过，处理中的文件在当前阶段边界退出。

    返回汇总 dict：{"success", "failed", "cancelled", "elapsed"}。
    """
    params = params.normalized()
    tif_files = [os.path.abspath(p) for p in tif_files]
    if not tif_files:
        raise ValueError("没有需要处理的文件")
    if not 1 <= int(workers) <= 32:
        raise ValueError("workers 必须在 1~32 之间")

    os.makedirs(output_dir, exist_ok=True)

    def emit(event: dict) -> None:
        if progress_cb is not None:
            try:
                progress_cb(event)
            except Exception:
                pass

    summary = {"success": 0, "failed": 0, "cancelled": 0, "elapsed": 0.0}
    t_start = time.time()
    tasks = [(path, output_dir, params) for path in tif_files]

    try:
        _run_pool_impl(tasks, workers, emit, cancel_event,
                       stage_interval, summary)
    except (OSError, BrokenProcessPool) as exc:
        from .i18n import tr
        emit({"type": "log", "level": "warn",
              "text": tr("log.pool_fallback", exc)})
        summary = {"success": 0, "failed": 0, "cancelled": 0,
                   "elapsed": 0.0}
        _run_serial_impl(tasks, emit, cancel_event, summary)

    summary["elapsed"] = time.time() - t_start
    emit({"type": "batch_done", **summary})
    return summary


def batch_files_in_dir(input_dir: str, exclude_cleaned: bool = True):
    """列出目录中待处理的 TIF 文件（排除 *_cleaned 输出）。"""
    names = sorted(os.listdir(input_dir))
    for name in names:
        low = name.lower()
        if not low.endswith((".tif", ".tiff")):
            continue
        if exclude_cleaned and "_cleaned" in low:
            continue
        path = os.path.join(input_dir, name)
        if os.path.isfile(path):
            yield path
