"""命令行入口：兼容原 tif_file.py 的用法，并新增全部开关参数。"""
from __future__ import annotations

import argparse
import os
import sys
import time

from . import __version__
from .batch import batch_files_in_dir, run_batch
from .i18n import set_language
from .params import (METHOD_ADAPTIVE, METHOD_LABELS, METHOD_TIF_FILE111,
                     ProcessingParams)
from .preview import generate_preview_from_cleaned
from .privacy import redact

__all__ = ["build_parser", "main"]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="vegextract",
        description="VegExtract · 多光谱 TIF 植被提取（Band2=Red, Band4=NIR）"
    )
    parser.add_argument("--version", action="version",
                        version=f"VegExtract {__version__}")
    parser.add_argument(
        "input", nargs="?",
        help="包含 TIF 文件的输入目录（默认使用当前目录）"
    )
    parser.add_argument(
        "-o", "--output", default="",
        help="输出目录；留空则为 <input>/tif_clean"
    )
    parser.add_argument("--method", choices=list(METHOD_LABELS),
                        default=METHOD_TIF_FILE111,
                        help="主掩膜方法（默认 tif_file111）")
    parser.add_argument("--ndvi-margin", type=float, default=0.05,
                        help="Otsu 阈值安全余量，默认 0.05")
    parser.add_argument("--nir-percentile", type=float, default=15,
                        help="暗尾存在时使用的 NIR 百分位，默认 15")
    parser.add_argument("--min-pixels", type=int, default=50,
                        help="最小植被连通域像素数，默认 50；0 表示关闭")
    parser.add_argument("--band-registration", action="store_true",
                        help="启用 Red→NIR 自动配准")
    parser.add_argument("--max-shift", type=float, default=8.0,
                        help="配准允许的最大波段偏移（像素），默认 8")
    parser.add_argument("--shadow-recovery", action="store_true",
                        help="启用阴影叶片恢复")
    parser.add_argument("--shadow-pixels", type=int, default=3,
                        help="阴影恢复最大扩展距离（像素），默认 3")
    parser.add_argument("--green-removal", action="store_true",
                        help="启用绿色彩边/阴影污染清除")
    parser.add_argument("--green-threshold", type=float, default=0.02,
                        help="绿色污染阈值（越小删得越彻底），默认 0.02")
    parser.add_argument("--green-dilation", type=int, default=3,
                        help="绿色异常区域扩张像素，默认 3")
    parser.add_argument("-j", "--workers", type=int, default=1,
                        help="并行进程数，默认 1；大影像建议保持 1")
    parser.add_argument("--no-preview", action="store_true",
                        help="不生成 PNG 预览和概览图")
    return parser


class _ConsoleProgress:
    """把批量事件渲染为控制台进度条。"""

    def __init__(self, total: int):
        self.total = total
        self.done = 0
        self.t_start = time.time()

    def __call__(self, event: dict) -> None:
        etype = event.get("type")
        if etype == "log":
            sys.stdout.write(f"\n  [注意] {event.get('text', '')}\n")
            sys.stdout.flush()
        elif etype == "stage":
            pass  # 阶段细节不打乱进度条
        elif etype == "file_start":
            pass
        elif etype == "file_done":
            self.done += 1
            stem = event.get("file", "?")
            if event.get("cancelled"):
                self._bar(f"CANCEL {stem}")
                sys.stdout.write("\n")
            elif event.get("ok"):
                self._bar(stem)
            else:
                self._bar(f"FAIL {stem}")
                sys.stdout.write(f"\n  Error:\n{redact(event.get('error'))}\n")
            sys.stdout.flush()
        elif etype == "batch_done":
            pass  # 由 main 打印汇总

    def _bar(self, label: str) -> None:
        bar_len = 30
        filled = (int(bar_len * self.done / self.total)
                  if self.total > 0 else bar_len)
        bar = "#" * filled + "-" * (bar_len - filled)
        elapsed = time.time() - self.t_start
        eta = (elapsed / self.done * (self.total - self.done)
               if self.done > 0 else 0)
        sys.stdout.write(f"\r  [{bar}] {self.done}/{self.total} | "
                         f"{elapsed:.0f}s | ETA {eta:.0f}s {label}")


def main(argv=None) -> int:
    set_language(None)  # 按系统区域选择默认语言（影响降级等提示文本）
    args = build_parser().parse_args(argv)
    input_dir = os.path.abspath(os.path.expanduser(
        args.input or os.getcwd()
    ))
    output_dir = os.path.abspath(os.path.expanduser(
        args.output or os.path.join(input_dir, "tif_clean")
    ))

    if not os.path.isdir(input_dir):
        raise SystemExit(f"输入目录不存在: {input_dir}")

    params = ProcessingParams(
        ndvi_margin=args.ndvi_margin,
        nir_pct=args.nir_percentile,
        min_veg_pixels=args.min_pixels,
        enable_band_registration=args.band_registration,
        max_shift_pixels=args.max_shift,
        enable_shadow_recovery=args.shadow_recovery,
        shadow_recovery_pixels=args.shadow_pixels,
        enable_green_artifact_removal=args.green_removal,
        green_excess_threshold=args.green_threshold,
        green_mask_dilation=args.green_dilation,
        save_visuals=not args.no_preview,
    )
    params.set_method(args.method)
    try:
        params.validate()
    except ValueError as exc:
        raise SystemExit(f"参数错误: {exc}") from exc
    if not 1 <= args.workers <= 32:
        raise SystemExit("参数错误: workers 必须在 1~32 之间")

    tif_files = list(batch_files_in_dir(input_dir))
    if not tif_files:
        raise SystemExit(f"未找到 TIF 文件: {input_dir}")

    total = len(tif_files)
    n_workers = min(args.workers, total)
    print(f"Found {total} TIF files, {n_workers} workers")
    print(f"Input : {input_dir}")
    print(f"Output: {output_dir}\n")

    summary = run_batch(
        tif_files, output_dir, params, workers=n_workers,
        progress_cb=_ConsoleProgress(total),
    )

    print(f"\n\nProcessing done! success={summary['success']}, "
          f"failed={summary['failed']}, cancelled={summary['cancelled']}, "
          f"total={summary['elapsed']:.0f}s")

    if summary["success"] and params.save_visuals:
        print("\nGenerating preview images...")
        input_by_stem = {
            os.path.splitext(os.path.basename(path))[0]: path
            for path in tif_files
        }
        for stem, ipath in input_by_stem.items():
            cleaned = os.path.join(output_dir, f"{stem}_cleaned.tif")
            if not os.path.isfile(cleaned):
                continue
            try:
                generate_preview_from_cleaned(cleaned, ipath, output_dir)
            except Exception as exc:
                print(f"  [{stem}] preview FAILED: {exc}")
        print("All previews done!")

    return 1 if summary["failed"] else 0
