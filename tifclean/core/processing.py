"""核心算法：多光谱 TIF 地面去除（保留光照良好的植被）。

算法与 tif_file.py 完全一致：
1. NDVI Otsu 自适应阈值 + 安全余量 → 排除土壤
2. NIR 下限过滤 → 排除暗色湿土/阴影中的假阳性
3. 形态学清理 + 连通域碎片去除
4. 正确处理输入 nodata 值，输出位深匹配输入

波段映射（M3M 正射镶嵌图）：
Band 1: Green | Band 2: Red | Band 3: RedEdge | Band 4: NIR | Band 5: Alpha

与脚本版差异：
- 所有开关参数由 ProcessingParams 对象传入（不再依赖模块级全局变量）
- progress 回调用于上报处理阶段
- cancel 回调用于协作式取消（各阶段之间检查）
"""
from __future__ import annotations

import os
import time
from typing import Callable, Optional

import cv2
import numpy as np
import rasterio

from ..params import ProcessingParams

__all__ = ["remove_ground", "ProcessingCancelled"]

# 处理阶段标识（GUI/CLI 据此显示状态）
STAGE_READING = "reading"
STAGE_REGISTRATION = "registration"
STAGE_MASKING = "masking"
STAGE_MORPHOLOGY = "morphology"
STAGE_COMPONENTS = "components"
STAGE_ARTIFACTS = "artifacts"
STAGE_SAVING = "saving"
STAGE_VISUALS = "visuals"

ProgressCallback = Callable[[str, str], None]
CancelCallback = Callable[[], bool]


class ProcessingCancelled(Exception):
    """处理被用户取消。"""


def _robust_gradient(image, valid):
    """生成跨光谱波段更容易匹配的归一化梯度图。"""
    values = image[valid]
    if values.size < 100:
        return None
    lo, hi = np.percentile(values, [2, 98])
    if not np.isfinite(lo + hi) or hi <= lo:
        return None
    normalized = np.clip((image - lo) / (hi - lo), 0, 1).astype(np.float32)
    normalized[~valid] = 0
    gx = cv2.Sobel(normalized, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(normalized, cv2.CV_32F, 0, 1, ksize=3)
    return cv2.magnitude(gx, gy)


def _register_red_to_nir(red, nir, red_valid, nir_valid, max_shift, enabled):
    """用梯度 ECC 估计 Red→NIR 平移；失败时安全返回原数据。"""
    info = {"applied": False, "dx": 0.0, "dy": 0.0, "score": None,
            "reason": "disabled"}
    if not enabled:
        return red, red_valid, info

    common = red_valid & nir_valid & np.isfinite(red) & np.isfinite(nir)
    if common.sum() < 1000:
        info["reason"] = "too few common pixels"
        return red, red_valid, info

    height, width = red.shape
    scale = min(1.0, 1024.0 / max(height, width))
    small_size = (max(32, int(round(width * scale))),
                  max(32, int(round(height * scale))))
    red_small = cv2.resize(red, small_size, interpolation=cv2.INTER_AREA)
    nir_small = cv2.resize(nir, small_size, interpolation=cv2.INTER_AREA)
    valid_small = cv2.resize(
        common.astype(np.uint8), small_size, interpolation=cv2.INTER_NEAREST
    ).astype(bool)
    red_grad = _robust_gradient(red_small, valid_small)
    nir_grad = _robust_gradient(nir_small, valid_small)
    if red_grad is None or nir_grad is None:
        info["reason"] = "insufficient dynamic range"
        return red, red_valid, info

    warp = np.eye(2, 3, dtype=np.float32)
    criteria = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 80, 1e-5)
    try:
        score, warp = cv2.findTransformECC(
            nir_grad, red_grad, warp, cv2.MOTION_TRANSLATION,
            criteria, valid_small.astype(np.uint8) * 255, 3
        )
    except cv2.error as exc:
        info["reason"] = f"ECC failed: {str(exc).splitlines()[0]}"
        return red, red_valid, info

    dx = float(warp[0, 2] / scale)
    dy = float(warp[1, 2] / scale)
    info.update(dx=dx, dy=dy, score=float(score))
    if not np.isfinite(dx + dy + score) or score < 0.15:
        info["reason"] = "low confidence"
        return red, red_valid, info
    if np.hypot(dx, dy) > max_shift:
        info["reason"] = "shift exceeds limit"
        return red, red_valid, info

    full_warp = warp.copy()
    full_warp[0, 2] = dx
    full_warp[1, 2] = dy
    flags = cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP
    aligned = cv2.warpAffine(
        red, full_warp, (width, height), flags=flags,
        borderMode=cv2.BORDER_CONSTANT, borderValue=0
    )
    aligned_valid = cv2.warpAffine(
        red_valid.astype(np.uint8), full_warp, (width, height),
        flags=cv2.INTER_NEAREST | cv2.WARP_INVERSE_MAP,
        borderMode=cv2.BORDER_CONSTANT, borderValue=0
    ).astype(bool)
    info.update(applied=True, reason="ok")
    return aligned, aligned_valid, info


def _recover_shadow_vegetation(mask, ndvi, valid, threshold, distance,
                               enabled):
    """恢复靠近高置信度植被的低 NDVI 阴影，限制扩张以避免吞入土壤。"""
    if not enabled or distance <= 0 or not mask.any():
        return mask, 0
    weak_threshold = max(0.05, threshold - 0.18)
    weak = valid & np.isfinite(ndvi) & (ndvi > weak_threshold)
    kernel = np.ones((3, 3), np.uint8)
    neighborhood = cv2.dilate(mask, kernel, iterations=int(distance)).astype(bool)
    recovered = weak & neighborhood & ~mask.astype(bool)
    result = mask.astype(bool) | recovered
    return result.astype(np.uint8), int(recovered.sum())


def _normalize_band(image, valid):
    """按有效区域稳健归一化波段，消除不同波段量纲和曝光差异。"""
    values = image[valid & np.isfinite(image)]
    if values.size < 100:
        return np.zeros_like(image, dtype=np.float32)
    lo, hi = np.percentile(values, [2, 98])
    if not np.isfinite(lo + hi) or hi <= lo:
        return np.zeros_like(image, dtype=np.float32)
    normalized = np.clip((image - lo) / (hi - lo), 0, 1).astype(np.float32)
    normalized[~valid] = 0
    return normalized


def _detect_green_artifacts(green, red, nir, valid, threshold, dilation,
                            enabled):
    """检测 Green 异常独占像素，用于删除多光谱错位产生的绿色污染。"""
    if not enabled:
        return np.zeros_like(valid, dtype=np.uint8)
    threshold = float(np.clip(threshold, 0.02, 0.50))
    green_n = _normalize_band(green, valid)
    red_n = _normalize_band(red, valid)
    nir_n = _normalize_band(nir, valid)

    # 强力模式：Green 高于 Red，且 NIR 没有明显压过 Green，即视为
    # 绿色污染。它同时捕获亮绿色彩边和大片暗绿色阴影。
    green_over_red = (green_n - red_n) > threshold
    nir_not_dominant = (nir_n - green_n) < threshold * 0.5
    bright_green = (
        green_n - np.maximum(red_n, nir_n)
    ) > threshold * 0.5
    artifact = valid & (green_n > 0.03) & (
        (green_over_red & nir_not_dominant) | bright_green
    )
    artifact = artifact.astype(np.uint8)
    if artifact.any():
        # 填满绿色斑块内部的小孔，避免留下零星绿色像素。
        artifact = cv2.morphologyEx(
            artifact, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8)
        )
    if dilation > 0 and artifact.any():
        artifact = cv2.dilate(
            artifact, np.ones((3, 3), np.uint8), iterations=int(dilation)
        )
        artifact &= valid.astype(np.uint8)
    return artifact


def _adaptive_vegetation_mask(ndvi, nir, valid_mask, ndvi_margin, nir_pct):
    """生成对高 NDVI/NIR 和大面积 NoData 更稳健的植被掩膜。"""
    finite = valid_mask & np.isfinite(ndvi) & np.isfinite(nir)
    values = ndvi[finite]
    if values.size == 0:
        raise ValueError("影像没有可用于植被识别的有效 Red/NIR 像素")

    # Otsu 只看有效像素。超大影像均匀抽样，避免额外复制整幅 uint8 数组。
    step = max(1, int(np.ceil(values.size / 1_000_000)))
    otsu_values = values[::step]
    otsu_input = np.clip((otsu_values + 1.0) * 127.5, 0, 255) \
                         .astype(np.uint8).reshape(-1, 1)
    otsu_u8 = cv2.threshold(
        otsu_input, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU
    )[0]
    otsu = float(otsu_u8 / 255.0 * 2.0 - 1.0)

    q10, q25, q50, q90 = np.percentile(values, [10, 25, 50, 90])
    raw_threshold = otsu + ndvi_margin

    # 冠层整体偏高时，Otsu 往往是在拆分冠层亮部和阴影，而不是植被与土壤。
    high_canopy = bool(q50 >= 0.60 and q25 >= 0.42)
    if high_canopy:
        canopy_cap = max(0.30, min(0.60, float(q10) + 0.04))
        threshold = min(raw_threshold, canopy_cap)
    else:
        threshold = min(raw_threshold, 0.68)
    # 极低阈值会把水体、阴影和传感器零值当作植被。
    threshold = float(np.clip(threshold, 0.08, 0.68))
    mask = finite & (ndvi > threshold)

    # 仅当候选植被里确实存在独立暗尾时才启用 NIR 下限，避免固定误删 15%。
    nir_floor = None
    candidates = nir[mask]
    if nir_pct > 0 and candidates.size >= 100:
        floor, n25, n50, n75 = np.percentile(
            candidates, [nir_pct, 25, 50, 75]
        )
        iqr = max(float(n75 - n25), 1e-6)
        if (n50 - floor) > 1.5 * iqr and floor < float(candidates.max()):
            mask &= nir > floor
            nir_floor = float(floor)

    info = {
        "otsu": otsu,
        "threshold": threshold,
        "high_canopy": high_canopy,
        "nir_floor": nir_floor,
        "q10": float(q10),
        "q50": float(q50),
        "q90": float(q90),
    }
    return mask.astype(np.uint8), info


def _tif_file111_vegetation_mask(ndvi, nir, valid_mask,
                                 ndvi_margin, nir_pct):
    """严格复现 tif_file111.py 的 NDVI Otsu + NIR 下限方法。"""
    finite = valid_mask & np.isfinite(ndvi) & np.isfinite(nir)
    if not finite.any():
        raise ValueError("影像没有可用于植被识别的有效 Red/NIR 像素")

    ndvi_for_otsu = ndvi.copy()
    ndvi_fill = float(np.median(ndvi_for_otsu[finite]))
    ndvi_for_otsu[~finite] = ndvi_fill
    ndvi_u8 = np.clip(
        (ndvi_for_otsu + 1.0) * 127.5, 0, 255
    ).astype(np.uint8)
    otsu_u8 = cv2.threshold(
        ndvi_u8, 0, 1, cv2.THRESH_BINARY + cv2.THRESH_OTSU
    )[0]
    otsu = float(otsu_u8 / 255.0 * 2.0 - 1.0)
    threshold = float(otsu + ndvi_margin)
    mask = finite & (ndvi > threshold)

    nir_valid = nir[finite]
    nir_floor = float(np.percentile(nir_valid, nir_pct))
    nir_max = float(nir_valid.max())
    if nir_floor < nir_max:
        mask &= nir > nir_floor
        applied_floor = nir_floor
    else:
        applied_floor = None

    info = {
        "otsu": otsu,
        "threshold": threshold,
        "high_canopy": False,
        "nir_floor": applied_floor,
        "method": "tif_file111",
    }
    return mask.astype(np.uint8), info


def remove_ground(input_path: str,
                  output_folder: str,
                  params: Optional[ProcessingParams] = None,
                  progress: Optional[ProgressCallback] = None,
                  cancel: Optional[CancelCallback] = None) -> str:
    """
    去除地面（土壤），保留光照良好的植被区域，返回输出文件路径。

    Parameters
    ----------
    input_path    : 输入 TIF 路径
    output_folder : 输出目录（自动创建）
    params        : 处理参数；缺省使用默认参数
    progress      : 阶段回调 progress(stage, detail)；可为 None
    cancel        : 取消回调 cancel() -> bool；返回 True 时抛出
                    ProcessingCancelled

    Raises
    ------
    ProcessingCancelled : 用户取消
    ValueError          : 影像波段不足 / 无有效像素
    """
    if params is None:
        params = ProcessingParams()
    params.validate()

    os.makedirs(output_folder, exist_ok=True)

    def _emit(stage: str, detail: str = "") -> None:
        if progress is not None:
            progress(stage, detail)

    def _check_cancel() -> None:
        if cancel is not None and cancel():
            raise ProcessingCancelled("用户取消了处理")

    filename = os.path.splitext(os.path.basename(input_path))[0]
    output_path = os.path.join(output_folder, f"{filename}_cleaned.tif")

    t0 = time.time()
    _emit(STAGE_READING, "读取影像")

    with rasterio.open(input_path) as src:
        out_profile = src.profile.copy()
        band_count = src.count
        out_dtype = src.profile['dtype']  # 匹配输入位深，uint8 入 → uint8 出

        # masked=True: nodata 像素会被 mask 掉，避免参与计算
        img_masked = src.read(masked=True)
        img = img_masked.filled(0).astype(np.float32)
        del img_masked
        _check_cancel()

        if band_count < 4:
            raise ValueError(
                f"[{filename}] 需要至少4个波段 (Green/Red/RedEdge/NIR)，"
                f"但文件只有 {band_count} 个波段"
            )

        # M3M 正射镶嵌图
        # 0: Band 1 = Green | 1: Band 2 = Red | 2: Band 3 = RedEdge | 3: Band 4 = NIR
        green = img[0]  # Band 1: Green
        red_original = img[1]
        red = red_original  # Band 2: Red（配准副本仅用于计算掩膜）
        nir = img[3]    # Band 4: NIR
        # 只用实际参与计算的 Red/NIR 掩膜，避免 Alpha 或无关波段误伤。
        red_valid = src.read_masks(2) > 0
        nir_valid = src.read_masks(4) > 0

        _emit(STAGE_REGISTRATION, "波段配准")
        red, red_valid, registration = _register_red_to_nir(
            red, nir, red_valid, nir_valid,
            params.max_shift_pixels, params.enable_band_registration
        )
        if registration["applied"]:
            _emit(STAGE_REGISTRATION,
                  f"波段配准: Red→NIR dx={registration['dx']:.2f}, "
                  f"dy={registration['dy']:.2f}, score={registration['score']:.3f}")
        elif params.enable_band_registration:
            _emit(STAGE_REGISTRATION,
                  f"波段配准: 跳过（{registration['reason']}）")
        _check_cancel()

        valid_mask = red_valid & nir_valid
        valid_mask &= np.isfinite(red) & np.isfinite(nir)
        green_valid = src.read_masks(1) > 0
        artifact_valid = (green_valid & (src.read_masks(2) > 0) & nir_valid
                          & np.isfinite(green) & np.isfinite(red_original)
                          & np.isfinite(nir))
        green_artifacts = _detect_green_artifacts(
            green, red_original, nir, artifact_valid,
            params.green_excess_threshold, params.green_mask_dilation,
            params.enable_green_artifact_removal
        )

        # ===== NDVI + Otsu 自适应阈值 =====
        _emit(STAGE_MASKING, "计算 NDVI 与 Otsu 阈值")
        denom = nir + red + 1e-8
        with np.errstate(invalid='ignore', divide='ignore'):
            ndvi = (nir - red) / denom
        ndvi = np.clip(ndvi, -1, 1)

        if params.use_tif_file111_method:
            veg_mask, mask_info = _tif_file111_vegetation_mask(
                ndvi, nir, valid_mask, params.ndvi_margin, params.nir_pct
            )
        else:
            veg_mask, mask_info = _adaptive_vegetation_mask(
                ndvi, nir, valid_mask, params.ndvi_margin, params.nir_pct
            )
        ndvi_thresh = mask_info["threshold"]
        ndvi[~valid_mask] = np.nan
        mode = mask_info.get("method", (
            "high-canopy protection" if mask_info["high_canopy"] else "standard"
        ))
        nir_text = (f">{mask_info['nir_floor']:.0f}"
                    if mask_info["nir_floor"] is not None else "skip")
        _emit(STAGE_MASKING,
              f"NDVI Otsu={mask_info['otsu']:.3f}, "
              f"threshold={ndvi_thresh:.3f} ({mode}), NIR={nir_text}")
        _check_cancel()

        veg_mask, recovered_pixels = _recover_shadow_vegetation(
            veg_mask, ndvi, valid_mask, ndvi_thresh,
            params.shadow_recovery_pixels, params.enable_shadow_recovery
        )
        if params.enable_shadow_recovery:
            recovered_pct = recovered_pixels / max(1, valid_mask.sum()) * 100
            _emit(STAGE_MASKING,
                  f"阴影恢复: {recovered_pixels} px ({recovered_pct:.2f}%)")

        # ===== 形态学清理 =====
        _emit(STAGE_MORPHOLOGY, "形态学清理")
        kernel = np.ones((3, 3), np.uint8)
        veg_mask = cv2.morphologyEx(veg_mask, cv2.MORPH_OPEN, kernel)
        veg_mask = cv2.morphologyEx(veg_mask, cv2.MORPH_CLOSE, kernel)
        # 闭运算可能跨越影像边界扩张，必须重新约束到有效区。
        veg_mask &= valid_mask.astype(np.uint8)
        _check_cancel()

        # ===== 去除碎片 =====
        # 对超大影像（>100M 像素）或植被覆盖率 >40% 的情况，
        # 连通域分析极其耗时且收益极低（形态学已基本清理干净）。
        # 此时直接使用形态学结果，跳过连通域碎片过滤。
        total_px = veg_mask.size
        raw_veg_pct = veg_mask.sum() / total_px * 100
        if params.min_veg_pixels <= 1:
            clean = veg_mask
        elif total_px > 100_000_000 or raw_veg_pct > 40:
            _emit(STAGE_COMPONENTS,
                  f"跳过连通域过滤 ({total_px/1e6:.0f}M px, "
                  f"veg={raw_veg_pct:.1f}%)")
            clean = veg_mask
        else:
            _emit(STAGE_COMPONENTS, "连通域碎片过滤")
            num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(
                veg_mask, connectivity=8
            )
            # 查找表一次完成，避免对每个连通域重复扫描整幅 labels。
            keep = stats[:, cv2.CC_STAT_AREA] >= params.min_veg_pixels
            keep[0] = False
            clean = keep[labels].astype(np.uint8)
        _check_cancel()

        # 最后执行，防止形态学闭运算重新填回已识别的绿色污染区域。
        if params.enable_green_artifact_removal:
            _emit(STAGE_ARTIFACTS, "清除绿色污染")
            removed_green = int((clean.astype(bool)
                                 & green_artifacts.astype(bool)).sum())
            clean[green_artifacts.astype(bool)] = 0
            removed_pct = removed_green / max(1, valid_mask.sum()) * 100
            _emit(STAGE_ARTIFACTS,
                  f"绿色污染清除: {removed_green} px ({removed_pct:.2f}%)")

        # ===== 保存结果（位深匹配输入）=====
        _emit(STAGE_SAVING, "保存结果")
        result = img * clean
        # 保留原始 nodata 语义，并额外写出掩膜；避免把合法的 0 当成 nodata。
        out_profile.update(dtype=out_dtype, count=band_count)

        # 使用内部 TIFF mask，确保移动单个 TIF 时掩膜不会丢失。
        with rasterio.Env(GDAL_TIFF_INTERNAL_MASK=True):
            with rasterio.open(output_path, 'w', **out_profile) as dst:
                dst.write(result.astype(out_dtype))
                dst.write_mask(
                    (clean.astype(bool) & valid_mask).astype(np.uint8) * 255
                )
        _check_cancel()

    elapsed = time.time() - t0
    veg_pct = clean.sum() / clean.size * 100
    nir_info = (f"NIR>{mask_info['nir_floor']:.0f}"
                if mask_info["nir_floor"] is not None else "NIR=skip")
    _emit(STAGE_SAVING,
          f"完成 {elapsed:.0f}s | 植被: {veg_pct:.1f}% | "
          f"NDVI>{ndvi_thresh:.3f} & {nir_info}")

    return output_path
