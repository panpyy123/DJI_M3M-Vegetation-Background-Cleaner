"""批量处理：多进程并行 + 阶段进度事件 + 协作式取消 + 汇总 CSV 导出。

优化特性：
- workers == 1 时直接同进程串行执行，避免 Windows spawn 冷启动与双倍内存
- 进程池中途崩溃时仅降级续跑未完成文件，不重跑已成功文件
- 支持 GeoTIFF (.tif/.tiff) 与带 .hdr 的高光谱 ENVI 格式 (.bsq/.bil/.bip/.img/.dat)
- 同名不同后缀文件自动去重命名，避免输出互相覆盖
- 批处理完成后自动写入 vegextract_summary.csv 统计表
"""
from __future__ import annotations

import concurrent.futures
import csv
import multiprocessing
import os
import time
import traceback
from concurrent.futures.process import BrokenProcessPool
from typing import Callable, Dict, Iterable, List, Optional, Tuple

from .core.processing import ProcessingCancelled, remove_ground
from .params import ProcessingParams
from .performance import resolve_tuning
from .sensors import find_sidecar_hdr

__all__ = ["run_batch", "batch_files_in_dir", "build_unique_stems", "SUPPORTED_RASTER_EXTS"]

ProgressCallback = Callable[[dict], None]

SUPPORTED_TIFF_EXTS = (".tif", ".tiff")
SUPPORTED_ENVI_EXTS = (".bsq", ".bil", ".bip", ".img", ".dat")
SUPPORTED_RASTER_EXTS = SUPPORTED_TIFF_EXTS + SUPPORTED_ENVI_EXTS

# 进程内共享环境：进程池通过 initializer 注入，串行模式直接写入。
_GLOBALS: dict = {}


def _init_worker_env(report_q=None, cancel_evt=None, direct_cb=None):
    _GLOBALS.update(report_q=report_q, cancel_evt=cancel_evt,
                    direct_cb=direct_cb)


def build_unique_stems(paths: Iterable[str]) -> List[Tuple[str, str]]:
    """为一批文件路径分配唯一输出 stem，防止 a.tif 与 a.tiff 同名碰撞。"""
    path_list = [os.path.abspath(p) for p in paths]
    raw_stems = [os.path.splitext(os.path.basename(p))[0] for p in path_list]
    counts: Dict[str, int] = {}
    for s in raw_stems:
        counts[s.lower()] = counts.get(s.lower(), 0) + 1

    used: set[str] = set()
    result: List[Tuple[str, str]] = []
    for p, stem in zip(path_list, raw_stems):
        out_stem = stem
        if counts[stem.lower()] > 1:
            ext = os.path.splitext(p)[1].lstrip(".").lower() or "img"
            out_stem = f"{stem}_{ext}"
        base_stem = out_stem
        suffix = 2
        while out_stem.lower() in used:
            out_stem = f"{base_stem}_{suffix}"
            suffix += 1
        used.add(out_stem.lower())
        result.append((out_stem, p))
    return result


def _worker_process(payload):
    """在子进程或当前进程中执行单文件处理。"""
    input_path, output_folder, params, stem = payload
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

    if cancel_evt is not None and cancel_evt.is_set():
        return {"file": stem, "input": input_path, "ok": False, "path": None,
                "error": None, "cancelled": True, "stats": None}

    report({"type": "file_start", "file": stem})
    stats: dict = {}
    try:
        out_path = remove_ground(
            input_path, output_folder, params,
            progress=lambda stage, detail="": report(
                {"type": "stage", "file": stem, "stage": stage,
                 "detail": detail}),
            cancel=(cancel_evt.is_set if cancel_evt is not None else None),
            output_stem=stem,
            stats_out=stats,
        )
        return {"file": stem, "input": input_path, "ok": True, "path": out_path,
                "error": None, "cancelled": False, "stats": stats}
    except ProcessingCancelled:
        return {"file": stem, "input": input_path, "ok": False, "path": None,
                "error": None, "cancelled": True, "stats": None}
    except Exception:
        return {"file": stem, "input": input_path, "ok": False, "path": None,
                "error": traceback.format_exc(), "cancelled": False, "stats": None}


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


def _record(emit, summary, result, stats_rows: list) -> None:
    if result.get("cancelled"):
        summary["cancelled"] += 1
    elif result.get("ok"):
        summary["success"] += 1
        if result.get("stats"):
            stats_rows.append(result["stats"])
    else:
        summary["failed"] += 1
    emit({"type": "file_done", **result})


def _run_pool_impl(tasks, workers, emit, cancel_event, stage_interval,
                   summary, done_inputs: set, stats_rows: list) -> None:
    """多进程并行；spawn/池失败抛 OSError/BrokenProcessPool，由调用方续跑降级。"""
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
                # 尽早取消尚未进入 worker 的排队任务
                for fut in list(pending):
                    if fut.cancel():
                        pending.discard(fut)
                        t = future_to_task[fut]
                        done_inputs.add(t[0])
                        _record(emit, summary, {
                            "file": t[3], "input": t[0], "ok": False,
                            "path": None, "error": None, "cancelled": True,
                            "stats": None,
                        }, stats_rows)
            for future in finished:
                task = future_to_task.get(future, (None, None, None, "?"))
                try:
                    result = future.result()
                except BrokenProcessPool:
                    raise
                except Exception:
                    result = {"file": task[3], "input": task[0], "ok": False,
                              "path": None, "error": traceback.format_exc(),
                              "cancelled": False, "stats": None}
                done_inputs.add(task[0])
                _record(emit, summary, result, stats_rows)
        _drain_queue(report_q, emit)
    finally:
        executor.shutdown(wait=True, cancel_futures=True)


def _run_serial_impl(tasks, emit, cancel_event, summary,
                     done_inputs: set, stats_rows: list) -> None:
    _init_worker_env(direct_cb=emit, cancel_evt=cancel_event)
    for task in tasks:
        if task[0] in done_inputs:
            continue
        if cancel_event is not None and cancel_event.is_set():
            done_inputs.add(task[0])
            _record(emit, summary,
                    {"file": task[3], "input": task[0], "ok": False,
                     "path": None, "error": None, "cancelled": True,
                     "stats": None}, stats_rows)
            continue
        result = _worker_process(task)
        done_inputs.add(task[0])
        _record(emit, summary, result, stats_rows)


def _write_summary_csv(output_dir: str, stats_rows: list,
                       params: ProcessingParams) -> Optional[str]:
    if not stats_rows:
        return None
    csv_path = os.path.join(output_dir, "vegextract_summary.csv")
    fieldnames = [
        "file", "detected_scene", "veg_index", "band_count", "red_band", "nir_band",
        "green_band", "rededge_band", "blue_band",
        "veg_pct", "ndvi_otsu", "ndvi_threshold", "nir_floor",
        "elapsed", "method", "sensor_preset", "output_file",
    ]
    try:
        with open(csv_path, "w", newline="", encoding="utf-8-sig") as fh:
            writer = csv.DictWriter(fh, fieldnames=fieldnames)
            writer.writeheader()
            for row in stats_rows:
                writer.writerow({
                    "file": row.get("file", ""),
                    "detected_scene": row.get("detected_scene", ""),
                    "veg_index": row.get("veg_index", params.veg_index),
                    "band_count": row.get("band_count", ""),
                    "red_band": row.get("red_band", ""),
                    "nir_band": row.get("nir_band", ""),
                    "green_band": row.get("green_band", ""),
                    "rededge_band": row.get("rededge_band", ""),
                    "blue_band": row.get("blue_band", ""),
                    "veg_pct": row.get("veg_pct", ""),
                    "ndvi_otsu": row.get("ndvi_otsu", ""),
                    "ndvi_threshold": row.get("ndvi_threshold", ""),
                    "nir_floor": ("" if row.get("nir_floor") is None
                                  else row.get("nir_floor")),
                    "elapsed": row.get("elapsed", ""),
                    "method": params.method,
                    "sensor_preset": params.sensor_preset,
                    "output_file": os.path.basename(row.get("output_path", "")),
                })
        return csv_path
    except OSError:
        return None


def run_batch(tif_files: Iterable[str],
              output_dir: str,
              params: ProcessingParams,
              workers: Optional[int] = None,
              progress_cb: Optional[ProgressCallback] = None,
              cancel_event=None,
              stage_interval: float = 0.2,
              write_summary_csv: bool = True) -> dict:
    """
    批量处理多光谱/高光谱影像文件。

    workers=None 时按本机 CPU/内存与任务数自动满载调度（workers × threads ≈ CPU 核数）。
    cancel_event 可为任意带 is_set() 的对象（如 threading.Event）；
    置位后：尚未开始的文件被跳过，处理中的文件在当前阶段/分块边界退出。

    返回汇总 dict：{"success", "failed", "cancelled", "elapsed", "summary_csv"}。
    """
    params = params.normalized()
    stem_pairs = build_unique_stems(tif_files)
    if not stem_pairs:
        raise ValueError("没有需要处理的文件")

    tuning = resolve_tuning(
        params.performance_profile,
        workers=workers if workers is not None else 1,
        threads=params.threads,
        chunk_mb=params.chunk_mb,
        num_tasks=len(stem_pairs),
    )
    if workers is None:
        workers = tuning.workers
    else:
        workers = int(workers)
        if not 1 <= workers <= 32:
            raise ValueError("workers 必须在 1~32 之间")

    effective_workers = min(workers, len(stem_pairs))
    # 若未显式锁定单任务线程数，按最终进程数把剩余 CPU 核全部分配给每任务内部线程
    if params.threads == 0:
        cpu = max(1, os.cpu_count() or 4)
        params.threads = max(1, min(32, cpu // max(1, effective_workers)))

    os.makedirs(output_dir, exist_ok=True)

    def emit(event: dict) -> None:
        if progress_cb is not None:
            try:
                progress_cb(event)
            except Exception:
                pass

    summary = {"success": 0, "failed": 0, "cancelled": 0,
               "elapsed": 0.0, "summary_csv": None}
    t_start = time.time()
    tasks = [(path, output_dir, params, stem) for stem, path in stem_pairs]
    done_inputs: set[str] = set()
    stats_rows: list = []

    if effective_workers <= 1:
        # 单进程模式直接同进程串行，省去 Windows spawn 启动与额外内存开销
        _run_serial_impl(tasks, emit, cancel_event, summary,
                         done_inputs, stats_rows)
    else:
        try:
            _run_pool_impl(tasks, effective_workers, emit, cancel_event,
                           stage_interval, summary, done_inputs, stats_rows)
        except (OSError, BrokenProcessPool) as exc:
            from .i18n import tr
            emit({"type": "log", "level": "warn",
                  "text": tr("log.pool_fallback", exc)})
            # 仅续跑未完成任务，保留已成功/已失败计数
            remaining = [t for t in tasks if t[0] not in done_inputs]
            if remaining:
                _run_serial_impl(remaining, emit, cancel_event, summary,
                                 done_inputs, stats_rows)

    if write_summary_csv and stats_rows:
        summary["summary_csv"] = _write_summary_csv(
            output_dir, stats_rows, params
        )

    summary["elapsed"] = time.time() - t_start
    emit({"type": "batch_done", **summary})
    return summary


def _is_supported_raster(path: str, low_name: str) -> bool:
    if low_name.endswith(SUPPORTED_TIFF_EXTS):
        return True
    if low_name.endswith(SUPPORTED_ENVI_EXTS) and find_sidecar_hdr(path):
        return True
    return False


def batch_files_in_dir(input_dir: str, exclude_cleaned: bool = True):
    """列出目录中待处理的多光谱/高光谱影像文件。

    排除策略（exclude_cleaned=True）：
    - 若目录中存在 vegextract_summary.csv，视为本工具输出目录，跳过 *_cleaned 输出；
    - 否则仅跳过与同目录源文件配对的 <stem>_cleaned 输出及 *_cleaned_cleaned 二次输出，
      保留独立存在的用户原始输入文件（例如单独放入目录的 N_R6_cleaned.tif）。

    支持：
    - GeoTIFF: .tif, .tiff
    - ENVI 高光谱: .bsq, .bil, .bip, .img, .dat（要求同目录存在伴随 .hdr）
    """
    names = sorted(os.listdir(input_dir))
    is_output_dir = any(n.lower() == "vegextract_summary.csv" for n in names)

    candidates = []
    source_stems: set[str] = set()
    for name in names:
        path = os.path.join(input_dir, name)
        if not os.path.isfile(path):
            continue
        low = name.lower()
        if not _is_supported_raster(path, low):
            continue
        stem_low = os.path.splitext(name)[0].lower()
        candidates.append((name, low, stem_low, path))
        if not stem_low.endswith("_cleaned"):
            source_stems.add(stem_low)

    for _name, low, stem_low, path in candidates:
        if exclude_cleaned and "_cleaned" in low:
            if is_output_dir or "_cleaned_cleaned" in low:
                continue
            if stem_low.endswith("_cleaned"):
                orig_stem = stem_low[:-len("_cleaned")]
                if orig_stem in source_stems:
                    continue
        yield path
