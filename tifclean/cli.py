"""命令行入口：批量多光谱/高光谱影像植被提取。"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import os
import sys
import time

from . import __version__
from .batch import batch_files_in_dir, build_unique_stems, run_batch
from .i18n import set_language
from .params import (INDEX_NDVI, METHOD_AUTO_SCENE, METHOD_LABELS,
                     METHOD_MANUAL, METHOD_STANDARD_OTSU, VEG_INDICES,
                     ProcessingParams)
from .performance import (PERF_AUTO, PERF_PROFILES, detect_hardware,
                          resolve_tuning)
from .presets import SCENARIO_ORDER, apply_scenario
from .preview import generate_preview_from_cleaned
from .privacy import redact
from .sensors import (SENSOR_ORDER, get_sensor_preset, parse_envi_hdr,
                      recommend_all_bands)

__all__ = ["build_parser", "main"]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="vegextract",
        description="VegExtract · 多光谱/高光谱影像植被提取（支持自定义波段与 X20P 等设备预设）"
    )
    parser.add_argument("--version", action="version",
                        version=f"VegExtract {__version__}")
    parser.add_argument(
        "input", nargs="?",
        help="包含 TIF / ENVI 高光谱文件的输入目录（默认当前目录）"
    )
    parser.add_argument(
        "-o", "--output", default="",
        help="输出目录；留空则为 <input>/tif_clean"
    )
    parser.add_argument(
        "--scene", choices=list(SCENARIO_ORDER), default=None,
        help="内置场景预设（如 auto, mature_row_crop, general, strict_clean, seedling, dense_canopy, strong_shadow, wet_soil, yellowing, green_fringe）"
    )
    parser.add_argument(
        "--index", choices=list(VEG_INDICES), default=None,
        help="分割植被指数：ndvi / osavi / ndre / gndvi / exg"
    )
    parser.add_argument(
        "--sensor", choices=list(SENSOR_ORDER), default="dji_m3m",
        help="传感器预设（如 dji_m3m, cubert_x20p, micasense_rededge, generic_rgb, custom）"
    )
    parser.add_argument("--hdr", default="",
                        help="指定 ENVI .hdr 波长文件，自动匹配波段")
    parser.add_argument("--red-band", type=int, default=None,
                        help="覆盖 Red 波段编号（1-based）")
    parser.add_argument("--nir-band", type=int, default=None,
                        help="覆盖 NIR 波段编号（1-based）")
    parser.add_argument("--green-band", type=int, default=None,
                        help="覆盖 Green 波段编号（1-based）")
    parser.add_argument("--rededge-band", type=int, default=None,
                        help="覆盖 RedEdge 波段编号（1-based，用于 NDRE）")
    parser.add_argument("--blue-band", type=int, default=None,
                        help="覆盖 Blue 波段编号（1-based，用于 ExG）")
    parser.add_argument("--method", choices=list(METHOD_LABELS),
                        default=METHOD_STANDARD_OTSU,
                        help="主掩膜方法：auto_scene / standard / adaptive / manual（默认 standard）")
    parser.add_argument("--auto-scene", action="store_true",
                        help="启用逐图自动场景识别与土壤锚定阈值")
    parser.add_argument("--manual-threshold", type=float, default=None,
                        help="直接指定手动固定阈值（范围 -0.5~0.9，自动切换到 manual 模式）")
    parser.add_argument("--ndvi-margin", type=float, default=0.05,
                        help="Otsu 阈值安全余量，默认 0.05")
    parser.add_argument("--nir-percentile", type=float, default=15,
                        help="NIR 下限百分位（0 表示关闭），默认 15")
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
    parser.add_argument("--canopy-structure", action="store_true",
                        help="启用冠层纹理保苗去草（区分高冠层作物与平地杂草/裸土）")
    parser.add_argument("--profile", choices=list(PERF_PROFILES),
                        default=PERF_AUTO,
                        help="性能档位：默认 auto(智能满载) / eco / balanced / fast / custom")
    parser.add_argument("-j", "--workers", type=int, default=None,
                        help="并行进程数（未指定时按性能档位自动决定）")
    parser.add_argument("--threads", type=int, default=0,
                        help="单任务内部线程数（0 表示按性能档位自动决定）")
    parser.add_argument("--chunk-mb", type=int, default=64,
                        help="自定义模式下流式分块缓存大小（MB，8~512）")
    parser.add_argument("--no-transparent", action="store_true",
                        help="关闭地面背景透明输出（默认开启透明背景）")
    parser.add_argument("--no-preview", action="store_true",
                        help="不生成 PNG 预览和概览图")
    return parser


class _ConsoleProgress:
    """把批量事件渲染为控制台进度条。"""

    def __init__(self, total: int):
        self.total = total
        self.done = 0
        self.t_start = time.time()
        self.stats_by_stem: dict[str, dict] = {}

    def __call__(self, event: dict) -> None:
        etype = event.get("type")
        if etype == "log":
            sys.stdout.write(f"\n  [注意] {event.get('text', '')}\n")
            sys.stdout.flush()
        elif etype == "file_done":
            self.done += 1
            stem = event.get("file", "?")
            if event.get("cancelled"):
                self._bar(f"CANCEL {stem}")
                sys.stdout.write("\n")
            elif event.get("ok"):
                if event.get("stats"):
                    self.stats_by_stem[stem] = event["stats"]
                self._bar(stem)
            else:
                self._bar(f"FAIL {stem}")
                sys.stdout.write(f"\n  Error:\n{redact(event.get('error'))}\n")
            sys.stdout.flush()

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
    set_language(None)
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
        enable_canopy_structure_filter=args.canopy_structure,
        save_visuals=not args.no_preview,
        transparent_background=not args.no_transparent,
        performance_profile=args.profile,
        threads=args.threads,
        chunk_mb=args.chunk_mb,
    )
    params.set_method(args.method)

    if get_sensor_preset(args.sensor) is not None:
        params.apply_sensor_preset(args.sensor)
    else:
        params.sensor_preset = args.sensor

    if args.hdr:
        hdr_path = os.path.abspath(os.path.expanduser(args.hdr))
        if not os.path.isfile(hdr_path):
            raise SystemExit(f"HDR 文件不存在: {hdr_path}")
        pairs = parse_envi_hdr(hdr_path)
        if not pairs:
            raise SystemExit(f"未能从 HDR 文件解析出波长信息: {hdr_path}")
        wl_map = dict(pairs)
        rec = recommend_all_bands(wl_map)
        params.sensor_preset = "custom"
        params.band_wavelengths = wl_map
        params.blue_band = rec["blue"]
        params.green_band = rec["green"]
        params.red_band = rec["red"]
        params.rededge_band = rec["rededge"]
        params.nir_band = rec["nir"]

    if args.scene:
        params = apply_scenario(params, args.scene)
    if args.index:
        params.veg_index = args.index
    if args.auto_scene:
        params.set_method(METHOD_AUTO_SCENE)
    if args.manual_threshold is not None:
        params.manual_threshold = args.manual_threshold
        params.set_method(METHOD_MANUAL)

    if args.red_band is not None:
        params.red_band = args.red_band
    if args.nir_band is not None:
        params.nir_band = args.nir_band
    if args.green_band is not None:
        params.green_band = args.green_band
    if args.rededge_band is not None:
        params.rededge_band = args.rededge_band
    if args.blue_band is not None:
        params.blue_band = args.blue_band

    try:
        params.validate()
    except ValueError as exc:
        raise SystemExit(f"参数错误: {exc}") from exc

    tif_files = list(batch_files_in_dir(input_dir))
    if not tif_files:
        raise SystemExit(f"未找到可处理的遥感影像文件: {input_dir}")

    total = len(tif_files)
    hw = detect_hardware()
    tuning = resolve_tuning(
        params.performance_profile,
        workers=args.workers if args.workers is not None else 1,
        threads=params.threads,
        chunk_mb=params.chunk_mb,
        num_tasks=total,
        hw=hw,
    )
    req_workers = args.workers if args.workers is not None else tuning.workers
    if not 1 <= req_workers <= 32:
        raise SystemExit("参数错误: workers 必须在 1~32 之间")

    n_workers = min(req_workers, total)
    print(f"Hardware: {hw.cpu_count} CPU, {hw.total_ram_gb:.1f} GB RAM "
          f"| Profile={tuning.profile} (workers={n_workers}, threads={tuning.threads})")
    print(f"Sensor  : {params.sensor_preset} "
          f"(Green=B{params.green_band}, Red=B{params.red_band}, NIR=B{params.nir_band})")
    print(f"Found {total} files")
    print(f"Input   : {input_dir}")
    print(f"Output  : {output_dir}\n")

    progress = _ConsoleProgress(total)
    summary = run_batch(
        tif_files, output_dir, params, workers=n_workers,
        progress_cb=progress,
    )

    print(f"\n\nProcessing done! success={summary['success']}, "
          f"failed={summary['failed']}, cancelled={summary['cancelled']}, "
          f"total={summary['elapsed']:.1f}s")

    if summary["success"] and params.save_visuals:
        print("\nGenerating preview images...")
        stem_pairs = build_unique_stems(tif_files)

        def _gen_one(item):
            stem, ipath = item
            cleaned = os.path.join(output_dir, f"{stem}_cleaned.tif")
            if not os.path.isfile(cleaned):
                return
            st = progress.stats_by_stem.get(stem) or {}
            try:
                generate_preview_from_cleaned(
                    cleaned, ipath, output_dir,
                    red_band=params.red_band,
                    nir_band=params.nir_band,
                    green_band=params.green_band,
                    rededge_band=params.rededge_band,
                    blue_band=params.blue_band,
                    veg_index=st.get("veg_index", params.veg_index),
                    ndvi_thresh=st.get("ndvi_threshold"),
                    transparent_background=params.transparent_background,
                )
            except Exception as exc:
                print(f"  [{stem}] preview FAILED: {exc}")

        if tuning.preview_workers > 1 and len(stem_pairs) > 1:
            with ThreadPoolExecutor(max_workers=tuning.preview_workers) as pool:
                list(pool.map(_gen_one, stem_pairs))
        else:
            for item in stem_pairs:
                _gen_one(item)
        print("All previews done!")

    return 1 if summary["failed"] else 0
