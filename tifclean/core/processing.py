"""核心算法：多光谱 / 高光谱 / RGB 影像地面去除（保留光照良好的植被）。

支持 5 种分割植被指数：
- NDVI  : (NIR - Red) / (NIR + Red)                   通用农田默认
- OSAVI : 1.16 * (NIR - Red) / (NIR + Red + 0.16*S)   苗期/低覆盖度抗土壤干扰
- NDRE  : (NIR - RedEdge) / (NIR + RedEdge)           茂密高冠层防饱和
- GNDVI : (NIR - Green) / (NIR + Green)               轻度黄化/弱光冠层
- ExG   : (2*Green - Red - Blue) / (R + G + B)        普通 RGB 无人机（无需 NIR）

流式低内存 & 智能多线程：
- 仅按需读取计算指数所需的 2~3 个波段（164~300 波段高光谱同样极低内存）
- 写出前释放计算数组，按性能调度分块/分波段流式多线程写出并支持 BigTIFF/压缩/内部掩膜
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import os
import time
from typing import Callable, Dict, Optional, Tuple

import cv2
import numpy as np
import rasterio
from rasterio.enums import ColorInterp, Resampling
from rasterio.windows import Window

from ..params import (
    INDEX_EXG, INDEX_GNDVI, INDEX_NDRE, INDEX_NDVI, INDEX_OSAVI,
    ProcessingParams,
)
from ..performance import resolve_tuning
from ..scene_detect import detect_scene
from ..sensors import get_sensor_preset

__all__ = [
    "remove_ground",
    "quick_trial",
    "compute_veg_index",
    "ProcessingCancelled",
    "STAGE_READING",
    "STAGE_REGISTRATION",
    "STAGE_MASKING",
    "STAGE_MORPHOLOGY",
    "STAGE_COMPONENTS",
    "STAGE_ARTIFACTS",
    "STAGE_SAVING",
    "STAGE_VISUALS",
]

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


def _fmt_nir(val: Optional[float]) -> str:
    """按量纲格式化 NIR 阈值（反射率 0~1 保留 3 位小数，避免打印为 NIR>0）。"""
    if val is None:
        return "skip"
    return f">{val:.3f}" if abs(val) < 10.0 else f">{val:.0f}"


def _robust_gradient(image: np.ndarray, valid: np.ndarray):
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
    if not enabled or red is None or nir is None:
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


def _recover_shadow_vegetation(mask, index_map, valid, threshold, distance,
                               enabled):
    """恢复靠近高置信度植被的低指数阴影，限制扩张以避免吞入土壤。"""
    if not enabled or distance <= 0 or not mask.any():
        return mask, 0
    weak_threshold = max(0.02, threshold - 0.18)
    weak = valid & np.isfinite(index_map) & (index_map > weak_threshold)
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
    if not enabled or green is None or red is None or nir is None:
        return np.zeros_like(valid, dtype=np.uint8)
    threshold = float(np.clip(threshold, 0.02, 0.50))
    green_n = _normalize_band(green, valid)
    red_n = _normalize_band(red, valid)
    nir_n = _normalize_band(nir, valid)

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
        artifact = cv2.morphologyEx(
            artifact, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8)
        )
    if dilation > 0 and artifact.any():
        artifact = cv2.dilate(
            artifact, np.ones((3, 3), np.uint8), iterations=int(dilation)
        )
        artifact &= valid.astype(np.uint8)
    return artifact


def compute_veg_index(
    index_name: str,
    *,
    red: Optional[np.ndarray] = None,
    nir: Optional[np.ndarray] = None,
    green: Optional[np.ndarray] = None,
    rededge: Optional[np.ndarray] = None,
    blue: Optional[np.ndarray] = None,
    valid_mask: Optional[np.ndarray] = None,
) -> np.ndarray:
    """计算归一化植被指数图，值域统一映射到 [-1.0, 1.0] (float32)。"""
    eps = np.float32(1e-8)

    if index_name == INDEX_NDVI:
        denom = nir + red + eps
        with np.errstate(invalid="ignore", divide="ignore"):
            out = (nir - red) / denom
        np.clip(out, -1.0, 1.0, out=out)
        return out.astype(np.float32, copy=False)

    if index_name == INDEX_OSAVI:
        # 自适应量纲因子 S：反射率(0~1)时 S=1.0；整型 DN(0~65535) 时按 P98 缩放到 0~1
        sample_mask = valid_mask if valid_mask is not None else np.isfinite(nir) & np.isfinite(red)
        v_nir = nir[sample_mask]
        if v_nir.size > 0:
            step = max(1, v_nir.size // 200_000)
            p98 = float(np.percentile(v_nir[::step], 98))
            scale = 1.0 if p98 <= 2.0 else max(p98, 1.0)
        else:
            scale = 1.0
        l_term = np.float32(0.16 * scale)
        denom = nir + red + l_term + eps
        with np.errstate(invalid="ignore", divide="ignore"):
            out = np.float32(1.16) * (nir - red) / denom
        np.clip(out, -1.0, 1.0, out=out)
        return out.astype(np.float32, copy=False)

    if index_name == INDEX_NDRE:
        denom = nir + rededge + eps
        with np.errstate(invalid="ignore", divide="ignore"):
            out = (nir - rededge) / denom
        np.clip(out, -1.0, 1.0, out=out)
        return out.astype(np.float32, copy=False)

    if index_name == INDEX_GNDVI:
        denom = nir + green + eps
        with np.errstate(invalid="ignore", divide="ignore"):
            out = (nir - green) / denom
        np.clip(out, -1.0, 1.0, out=out)
        return out.astype(np.float32, copy=False)

    if index_name == INDEX_EXG:
        denom = red + green + blue + eps
        with np.errstate(invalid="ignore", divide="ignore"):
            out = (np.float32(2.0) * green - red - blue) / denom
        np.clip(out, -1.0, 1.0, out=out)
        return out.astype(np.float32, copy=False)

    raise ValueError(f"不支持的植被指数: {index_name!r}")


def _compute_otsu_from_valid(values: np.ndarray) -> float:
    """仅对有效像素均匀抽样计算 Otsu 阈值（不拷贝整图、不受 NoData 干扰）。"""
    step = max(1, int(np.ceil(values.size / 1_000_000)))
    otsu_values = values[::step]
    otsu_input = np.clip((otsu_values + 1.0) * 127.5, 0, 255) \
        .astype(np.uint8).reshape(-1, 1)
    otsu_u8 = cv2.threshold(
        otsu_input, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU
    )[0]
    return float(otsu_u8 / 255.0 * 2.0 - 1.0)


def _adaptive_vegetation_mask(index_map, nir, valid_mask, ndvi_margin,
                              nir_pct, index_name: str = INDEX_NDVI):
    """生成对高冠层和 NoData 更稳健的自适应植被掩膜。"""
    finite = valid_mask & np.isfinite(index_map)
    if nir is not None:
        finite &= np.isfinite(nir)
    values = index_map[finite]
    if values.size == 0:
        raise ValueError("影像没有可用于植被识别的有效像素")

    otsu = _compute_otsu_from_valid(values)
    q10, q25, q50, q90 = np.percentile(values, [10, 25, 50, 90])
    raw_threshold = otsu + ndvi_margin

    # 不同指数的典型数值动态范围略有差异：NDRE/ExG 偏低，NDVI/OSAVI/GNDVI 较高
    if index_name in (INDEX_NDRE, INDEX_EXG):
        hi_q50, hi_q25, hi_q10, floor_min, ceil_max = 0.38, 0.26, 0.16, 0.04, 0.58
    else:
        hi_q50, hi_q25, hi_q10, floor_min, ceil_max = 0.50, 0.38, 0.26, 0.12, 0.55

    # 仅当连 10% 分位也已是较强植被（即整幅几乎无大片裸土）时，才启用高冠层保护压低阈值；
    # 避免垄沟/行间存在 15%~30% 裸土时把阈值错误压进土壤区间！
    high_canopy = bool(q50 >= hi_q50 and q25 >= hi_q25 and q10 >= hi_q10)
    if high_canopy:
        canopy_cap = max(hi_q10, min(hi_q50, float(q10) + 0.04))
        threshold = min(raw_threshold, canopy_cap)
    else:
        threshold = min(raw_threshold, ceil_max)
    threshold = float(np.clip(threshold, floor_min, ceil_max))
    mask = finite & (index_map > threshold)

    # 自适应模式下同样严格应用 NIR 暗尾过滤，彻底剔除垄沟暗色阴影土假阳性
    nir_floor = None
    if nir is not None and nir_pct > 0:
        nir_valid = nir[finite]
        if nir_valid.size >= 100:
            floor = float(np.percentile(nir_valid, nir_pct))
            if floor < float(nir_valid.max()):
                mask &= nir > floor
                nir_floor = floor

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


def _standard_otsu_vegetation_mask(index_map, nir, valid_mask,
                                   ndvi_margin, nir_pct):
    """标准方法：仅基于有效像素的指数 Otsu + 固定 NIR 百分位下限（nir_pct=0 或无 NIR 时关闭）。"""
    finite = valid_mask & np.isfinite(index_map)
    if nir is not None:
        finite &= np.isfinite(nir)
    values = index_map[finite]
    if values.size == 0:
        raise ValueError("影像没有可用于植被识别的有效像素")

    otsu = _compute_otsu_from_valid(values)
    threshold = float(otsu + ndvi_margin)
    mask = finite & (index_map > threshold)

    applied_floor = None
    if nir is not None and nir_pct > 0:
        nir_valid = nir[finite]
        nir_floor = float(np.percentile(nir_valid, nir_pct))
        nir_max = float(nir_valid.max())
        if nir_floor < nir_max:
            mask &= nir > nir_floor
            applied_floor = nir_floor

    info = {
        "otsu": otsu,
        "threshold": threshold,
        "high_canopy": False,
        "nir_floor": applied_floor,
        "method": "standard",
    }
    return mask.astype(np.uint8), info


def _required_bands(band_count: int, params: ProcessingParams,
                    filename: str) -> Dict[str, Optional[int]]:
    """根据所选植被指数与高级开关，确定并校验需要读取的波段号（1-based）。"""
    idx = params.veg_index
    need: Dict[str, Optional[int]] = {
        "red": None, "nir": None, "green": None, "rededge": None, "blue": None,
    }
    if params.auto_scene:
        sensor = get_sensor_preset(params.sensor_preset)
        if idx == INDEX_EXG or (sensor is not None and sensor.category == "rgb"):
            need["red"] = int(params.red_band)
            need["green"] = int(params.green_band)
            need["blue"] = int(params.blue_band)
        else:
            need["red"] = int(params.red_band)
            need["nir"] = int(params.nir_band)
            if 1 <= int(params.green_band) <= band_count:
                need["green"] = int(params.green_band)
            if 1 <= int(params.rededge_band) <= band_count:
                need["rededge"] = int(params.rededge_band)
    elif idx in (INDEX_NDVI, INDEX_OSAVI):
        need["red"] = int(params.red_band)
        need["nir"] = int(params.nir_band)
    elif idx == INDEX_NDRE:
        need["rededge"] = int(params.rededge_band)
        need["nir"] = int(params.nir_band)
    elif idx == INDEX_GNDVI:
        need["green"] = int(params.green_band)
        need["nir"] = int(params.nir_band)
    elif idx == INDEX_EXG:
        need["red"] = int(params.red_band)
        need["green"] = int(params.green_band)
        need["blue"] = int(params.blue_band)

    if not params.auto_scene and (
        params.enable_green_artifact_removal
        or params.enable_canopy_structure_filter
    ) and idx != INDEX_EXG:
        need["green"] = int(params.green_band)
        need["red"] = int(params.red_band)
        need["nir"] = int(params.nir_band)
        if params.enable_canopy_structure_filter and 1 <= int(params.rededge_band) <= band_count:
            need["rededge"] = int(params.rededge_band)

    for role, bnum in need.items():
        if bnum is not None and (bnum < 1 or bnum > band_count):
            raise ValueError(
                f"[{filename}] 所选 {role.upper()} 波段 (Band {bnum}) 超出影像波段数（共 {band_count} 个波段）"
            )
    return need


def _detect_alpha_band(
    src: rasterio.DatasetReader,
    sensor_preset: str,
) -> Optional[int]:
    """识别显式 Alpha 通道波段号（1-based），兼容 RGBA 与 5 波段 DJI M3M。"""
    src_ci = tuple(src.colorinterp) if src.colorinterp else ()
    for idx_i, ci in enumerate(src_ci, start=1):
        if ci == ColorInterp.alpha:
            return idx_i
    src_descs = src.descriptions or ()
    for idx_i, desc in enumerate(src_descs, start=1):
        if desc and str(desc).strip().lower() == "alpha":
            return idx_i
    if src.count == 5 and sensor_preset == "dji_m3m":
        return 5
    return None


def _canopy_structure_vegetation_mask(
    green: np.ndarray,
    red: np.ndarray,
    nir: np.ndarray,
    valid_mask: np.ndarray,
    rededge: Optional[np.ndarray] = None,
    min_veg_pixels: int = 50,
    linear_scale: float = 1.0,
):
    """像素级多光谱去阴影轮廓与杂草/林带抑制（无粗块形态学失真，保留黄化、高氮及倒伏冠层）。"""
    if not valid_mask.any():
        raise ValueError("影像没有可用于植被识别的有效像素")

    eps = np.float32(1e-8)
    has_re = rededge is not None

    # 全局辐射度锚点采样（<=300k 有效像元，兼顾 float32 反射率与 uint16 DN 量纲）
    flat = np.flatnonzero(valid_mask)
    step = max(1, flat.size // 300_000)
    idx = flat[::step]
    g_s = green.ravel()[idx].astype(np.float32, copy=False)
    r_s = red.ravel()[idx].astype(np.float32, copy=False)
    n_s = nir.ravel()[idx].astype(np.float32, copy=False)

    g90 = np.float32(max(float(np.percentile(g_s, 90)), 1e-6))
    r90 = np.float32(max(float(np.percentile(r_s, 90)), 1e-6))
    n90 = np.float32(max(float(np.percentile(n_s, 90)), 1e-6))

    gndvi_s = np.clip((n_s - g_s) / (n_s + g_s + eps), -1.0, 1.0)
    otsu_ref = _compute_otsu_from_valid(gndvi_s)

    re90 = np.float32(1.0)
    rec_thr = np.float32(0.24)
    if has_re:
        re_s = rededge.ravel()[idx].astype(np.float32, copy=False)
        re90 = np.float32(max(float(np.percentile(re_s, 90)), 1e-6))
        ndvi_s = np.clip((n_s - r_s) / (n_s + r_s + eps), -1.0, 1.0)
        ndre_s = np.clip((n_s - re_s) / (n_s + re_s + eps), -1.0, 1.0)
        rer_s = np.clip((re_s - r_s) / (re_s + r_s + eps), -1.0, 1.0)
        rec_s = rer_s - ndre_s
        crop_pop = (ndvi_s >= 0.22) & (ndvi_s <= 0.65)
        q75_rec = (
            float(np.percentile(rec_s[crop_pop], 75))
            if int(crop_pop.sum()) >= 50 else 0.12
        )
        rec_thr = np.float32(np.clip(q75_rec + 0.12, 0.24, 0.27))

    # 分条带流式处理（1024 行 + 16px 过渡边），大幅降低超大影像瞬时内存
    h, w = red.shape
    strip_h = 1024
    halo = 16
    if linear_scale >= 0.5:
        k_loc = 15
        use_peak_rim = True
    else:
        k_loc = max(5, int(round(15.0 * linear_scale)) | 1)
        use_peak_rim = False

    mask_u8 = np.zeros((h, w), dtype=np.uint8)
    k5 = np.ones((5, 5), np.uint8)

    for y0 in range(0, h, strip_h):
        y1 = min(h, y0 + strip_h)
        hy0 = max(0, y0 - halo)
        hy1 = min(h, y1 + halo)

        mv = valid_mask[hy0:hy1]
        if not mv.any():
            continue
        gs = green[hy0:hy1]
        rs = red[hy0:hy1]
        ns = nir[hy0:hy1]

        ndvi = np.clip((ns - rs) / (ns + rs + eps), -1.0, 1.0)
        gndvi = np.clip((ns - gs) / (ns + gs + eps), -1.0, 1.0)
        grvi = np.clip((gs - rs) / (gs + rs + eps), -1.0, 1.0)

        g_n = gs / g90
        r_n = rs / r90
        n_n = ns / n90

        if has_re:
            res = rededge[hy0:hy1]
            re_n = res / re90
            ndre = np.clip((ns - res) / (ns + res + eps), -1.0, 1.0)
            rer = np.clip((res - rs) / (res + rs + eps), -1.0, 1.0)
            rec = rer - ndre
            lum = np.where(
                mv,
                np.float32(0.40) * n_n + np.float32(0.30) * re_n
                + np.float32(0.18) * r_n + np.float32(0.12) * g_n,
                np.float32(0.0),
            ).astype(np.float32, copy=False)
        else:
            ndre = None
            rer = None
            rec = None
            lum = np.where(
                mv,
                np.float32(0.55) * n_n + np.float32(0.27) * r_n
                + np.float32(0.18) * g_n,
                np.float32(0.0),
            ).astype(np.float32, copy=False)

        concrete = (g_n > 1.45) & (r_n > 1.45) & (ndvi < 0.24)
        if has_re:
            veg_base = mv & (~concrete) & (
                ((ndvi > 0.21) & (gndvi > 0.35))
                | ((ndvi > 0.185) & (gndvi > 0.365) & (ndre > 0.075))
            )
        else:
            veg_base = mv & (~concrete) & (ndvi > 0.21) & (gndvi > 0.35)

        vf = mv.astype(np.float32)
        cnt_loc = np.maximum(
            cv2.GaussianBlur(vf, (k_loc, k_loc), 0), np.float32(1e-6)
        )
        lum_loc = cv2.GaussianBlur(lum, (k_loc, k_loc), 0) / cnt_loc
        not_shadow = (
            (lum > 0.26)
            & (lum > np.float32(0.60) * lum_loc)
            & ((n_n > 0.22) | (r_n > 0.38))
        )
        if use_peak_rim:
            lum_max5 = cv2.dilate(lum, k5)
            not_shadow &= (lum > np.float32(0.40) * lum_max5)

        if has_re:
            weed_mask = (
                ((rec > rec_thr) & (ndvi > 0.50) & (grvi > -0.04))
                | ((ndvi > 0.83) & (grvi > 0.14) & (rer > 0.62))
                | ((grvi > 0.22) & (ndvi > 0.72) & (rec > rec_thr - np.float32(0.04)))
            )
        else:
            weed_mask = (ndvi > 0.82) & (grvi > 0.14)

        u = (veg_base & not_shadow & (~weed_mask)).astype(np.uint8)
        nb = cv2.boxFilter(u.astype(np.float32), -1, (3, 3), normalize=False)
        clean_strip = ((u > 0) & (nb >= 3.0)).astype(np.uint8)
        mask_u8[y0:y1] = clean_strip[y0 - hy0 : y1 - hy0]

    info = {
        "otsu": float(otsu_ref),
        "threshold": 0.21,
        "high_canopy": False,
        "nir_floor": None,
        "method": "canopy_structure",
    }
    return mask_u8, info


def _compute_mask_pipeline(
    bands: Dict[str, Optional[np.ndarray]],
    valids: Dict[str, Optional[np.ndarray]],
    params: ProcessingParams,
    emit: Callable[[str, str], None],
    check_cancel: Callable[[], None],
    min_veg_scale: float = 1.0,
):
    """在按需读取的单波段字典上执行完整植被提取管线。"""
    diag = None
    if params.auto_scene:
        diag = detect_scene(bands, valids, params)
        idx_name = diag.veg_index
        enable_reg = diag.enable_band_registration
        enable_shadow = diag.enable_shadow_recovery
        shadow_px = diag.shadow_recovery_pixels
        enable_green = diag.enable_green_artifact_removal
        green_thr = diag.green_excess_threshold
        green_dil = diag.green_mask_dilation
        enable_canopy_structure = diag.enable_canopy_structure_filter
        min_veg_px = diag.min_veg_pixels
        detected_scene = diag.scene_key
        scene_reason = diag.summary_zh
        emit(STAGE_MASKING, f"自动识别场景: {diag.summary_zh}")
    else:
        idx_name = params.veg_index
        enable_reg = params.enable_band_registration
        enable_shadow = params.enable_shadow_recovery
        shadow_px = params.shadow_recovery_pixels
        enable_green = params.enable_green_artifact_removal
        green_thr = params.green_excess_threshold
        green_dil = params.green_mask_dilation
        enable_canopy_structure = params.enable_canopy_structure_filter
        min_veg_px = params.min_veg_pixels
        detected_scene = ""
        scene_reason = ""

    if min_veg_scale < 1.0 and min_veg_px > 1:
        min_veg_px = max(1, int(round(min_veg_px * min_veg_scale)))

    red_original = bands.get("red")
    red_valid = valids.get("red")
    nir = bands.get("nir")
    nir_valid = valids.get("nir")
    green = bands.get("green")
    green_valid = valids.get("green")
    rededge = bands.get("rededge")
    rededge_valid = valids.get("rededge")
    blue = bands.get("blue")
    blue_valid = valids.get("blue")

    emit(STAGE_REGISTRATION, "波段配准")
    red_for_index = red_original
    red_reg_valid = red_valid
    registration = {"applied": False, "dx": 0.0, "dy": 0.0, "score": None, "reason": "disabled"}
    if enable_reg and red_original is not None and nir is not None:
        red_for_index, red_reg_valid, registration = _register_red_to_nir(
            red_original, nir, red_valid, nir_valid,
            params.max_shift_pixels, True,
        )
        if registration["applied"]:
            emit(STAGE_REGISTRATION,
                 f"波段配准: Red→NIR dx={registration['dx']:.2f}, "
                 f"dy={registration['dy']:.2f}, score={registration['score']:.3f}")
        else:
            emit(STAGE_REGISTRATION,
                 f"波段配准: 跳过（{registration['reason']}）")
    check_cancel()

    # 构建当前指数所需的联合有效区掩膜
    valid_mask = None
    if idx_name in (INDEX_NDVI, INDEX_OSAVI):
        valid_mask = (red_reg_valid & nir_valid
                      & np.isfinite(red_for_index) & np.isfinite(nir))
    elif idx_name == INDEX_NDRE:
        valid_mask = (rededge_valid & nir_valid
                      & np.isfinite(rededge) & np.isfinite(nir))
    elif idx_name == INDEX_GNDVI:
        valid_mask = (green_valid & nir_valid
                      & np.isfinite(green) & np.isfinite(nir))
    elif idx_name == INDEX_EXG:
        valid_mask = (red_valid & green_valid & blue_valid
                      & np.isfinite(red_original) & np.isfinite(green)
                      & np.isfinite(blue))

    green_artifacts = None
    if (enable_green and idx_name != INDEX_EXG
            and green is not None and red_original is not None and nir is not None):
        artifact_valid = (
            green_valid & red_valid & nir_valid
            & np.isfinite(green) & np.isfinite(red_original) & np.isfinite(nir)
        )
        green_artifacts = _detect_green_artifacts(
            green, red_original, nir, artifact_valid,
            green_thr, green_dil, True,
        )

    # ===== 植被指数 + Otsu / 自动场景 / 手动阈值 =====
    idx_label = idx_name.upper()
    emit(STAGE_MASKING, f"计算 {idx_label} 与阈值")
    index_map = compute_veg_index(
        idx_name,
        red=red_for_index,
        nir=nir,
        green=green,
        rededge=rededge,
        blue=blue,
        valid_mask=valid_mask,
    )

    effective_nir = nir if idx_name != INDEX_EXG else None
    effective_nir_pct = params.nir_pct if effective_nir is not None else 0.0

    use_canopy_structure = bool(
        enable_canopy_structure
        and idx_name != INDEX_EXG
        and green is not None
        and red_for_index is not None
        and nir is not None
    )

    if use_canopy_structure:
        has_re = rededge is not None and rededge_valid is not None
        canopy_valid = (
            valid_mask & green_valid & red_reg_valid & nir_valid
            & np.isfinite(green) & np.isfinite(red_for_index) & np.isfinite(nir)
        )
        if has_re:
            canopy_valid = canopy_valid & rededge_valid & np.isfinite(rededge)
        veg_mask, mask_info = _canopy_structure_vegetation_mask(
            green, red_for_index, nir, canopy_valid,
            rededge=(rededge if has_re else None),
            min_veg_pixels=min_veg_px,
            linear_scale=float(np.sqrt(max(min_veg_scale, 1e-6))),
        )
        if diag is not None:
            mask_info["method"] = f"auto:{diag.scene_key}"
            mask_info["otsu"] = diag.otsu_soil_anchored
    elif diag is not None:
        finite = valid_mask & np.isfinite(index_map)
        if effective_nir is not None:
            finite &= np.isfinite(effective_nir)
        veg_mask = finite & (index_map > diag.threshold)
        if effective_nir is not None and diag.nir_floor is not None:
            veg_mask &= effective_nir > diag.nir_floor
        veg_mask = veg_mask.astype(np.uint8)
        mask_info = {
            "otsu": diag.otsu_soil_anchored,
            "otsu_raw": diag.otsu_raw,
            "threshold": diag.threshold,
            "high_canopy": diag.scene_key == "full_canopy",
            "nir_floor": diag.nir_floor,
            "method": f"auto:{diag.scene_key}",
        }
    elif params.use_manual_threshold:
        finite = valid_mask & np.isfinite(index_map)
        if effective_nir is not None:
            finite &= np.isfinite(effective_nir)
        values = index_map[finite]
        if values.size == 0:
            raise ValueError("影像没有可用于植被识别的有效像素")
        otsu = _compute_otsu_from_valid(values)
        threshold = float(params.manual_threshold)
        veg_mask = finite & (index_map > threshold)
        applied_floor = None
        if effective_nir is not None and effective_nir_pct > 0:
            nir_valid_vals = effective_nir[finite]
            if nir_valid_vals.size >= 100:
                nir_floor = float(np.percentile(nir_valid_vals, effective_nir_pct))
                if nir_floor < float(nir_valid_vals.max()):
                    veg_mask &= effective_nir > nir_floor
                    applied_floor = nir_floor
        veg_mask = veg_mask.astype(np.uint8)
        mask_info = {
            "otsu": otsu,
            "threshold": threshold,
            "high_canopy": False,
            "nir_floor": applied_floor,
            "method": "manual",
        }
    elif params.use_standard_otsu:
        veg_mask, mask_info = _standard_otsu_vegetation_mask(
            index_map, effective_nir, valid_mask,
            params.ndvi_margin, effective_nir_pct,
        )
    else:
        veg_mask, mask_info = _adaptive_vegetation_mask(
            index_map, effective_nir, valid_mask,
            params.ndvi_margin, effective_nir_pct, index_name=idx_name,
        )
    idx_thresh = mask_info["threshold"]
    index_map[~valid_mask] = np.nan
    mode = mask_info.get("method", (
        "high-canopy protection" if mask_info["high_canopy"] else "standard"
    ))
    nir_text = _fmt_nir(mask_info["nir_floor"])
    emit(STAGE_MASKING,
         f"{idx_label} Otsu={mask_info['otsu']:.3f}, "
         f"threshold={idx_thresh:.3f} ({mode}), NIR={nir_text}")
    check_cancel()

    veg_mask, recovered_pixels = _recover_shadow_vegetation(
        veg_mask, index_map, valid_mask, idx_thresh,
        shadow_px, enable_shadow
    )
    if enable_shadow:
        recovered_pct = recovered_pixels / max(1, int(valid_mask.sum())) * 100.0
        emit(STAGE_MASKING,
             f"阴影恢复: {recovered_pixels} px ({recovered_pct:.2f}%)")

    # ===== 形态学清理 =====
    if not use_canopy_structure:
        emit(STAGE_MORPHOLOGY, "形态学清理")
        kernel = np.ones((3, 3), np.uint8)
        veg_mask = cv2.morphologyEx(veg_mask, cv2.MORPH_OPEN, kernel)
        veg_mask = cv2.morphologyEx(veg_mask, cv2.MORPH_CLOSE, kernel)
        veg_mask &= valid_mask.astype(np.uint8)
    check_cancel()

    # ===== 去除碎片 =====
    total_px = veg_mask.size
    raw_veg_pct = veg_mask.sum() / max(1, total_px) * 100.0
    if min_veg_px <= 1:
        clean = veg_mask
    elif use_canopy_structure and total_px > 150_000_000:
        clean = veg_mask
    elif total_px > 100_000_000 or raw_veg_pct > 40.0:
        emit(STAGE_COMPONENTS,
             f"跳过连通域过滤 ({total_px / 1e6:.0f}M px, "
             f"veg={raw_veg_pct:.1f}%)")
        clean = veg_mask
    else:
        emit(STAGE_COMPONENTS, "连通域碎片过滤")
        _, labels, stats, _ = cv2.connectedComponentsWithStats(
            veg_mask, connectivity=8
        )
        keep = stats[:, cv2.CC_STAT_AREA] >= min_veg_px
        keep[0] = False
        clean = keep[labels].astype(np.uint8)
    check_cancel()

    removed_green = 0
    if enable_green and green_artifacts is not None:
        emit(STAGE_ARTIFACTS, "清除绿色污染")
        art_bool = green_artifacts.astype(bool)
        removed_green = int((clean.astype(bool) & art_bool).sum())
        clean[art_bool] = 0
        removed_pct = removed_green / max(1, int(valid_mask.sum())) * 100.0
        emit(STAGE_ARTIFACTS,
             f"绿色污染清除: {removed_green} px ({removed_pct:.2f}%)")

    stats_info = {
        "veg_index": idx_name,
        "detected_scene": detected_scene,
        "scene_reason": scene_reason,
        "otsu": mask_info["otsu"],
        "threshold": idx_thresh,
        "nir_floor": mask_info["nir_floor"],
        "mode": mode,
        "registration": registration,
        "recovered_pixels": recovered_pixels,
        "removed_green": removed_green,
    }
    return clean, valid_mask, index_map, stats_info


def _apply_mask_array(band_arr: np.ndarray, mask_bool: np.ndarray,
                      fill_value) -> np.ndarray:
    """将掩膜外的像素安全置为 fill_value（兼容浮点 NaN 与整型位深）。"""
    out = band_arr.copy()
    out[~mask_bool] = fill_value
    return out


def _opaque_alpha_value(dtype: np.dtype):
    if dtype.kind == "f":
        return dtype.type(1.0)
    if dtype == np.uint8:
        return np.uint8(255)
    if dtype == np.uint16:
        return np.uint16(65535)
    return dtype.type(255)


def _write_cleaned_streaming(
    src: rasterio.DatasetReader,
    output_path: str,
    clean_bool: np.ndarray,
    valid_mask: np.ndarray,
    params: ProcessingParams,
    tuning,
    check_cancel: Callable[[], None],
) -> None:
    """按性能调度分块/分波段流式写出结果 GeoTIFF（支持透明背景 NoData / Alpha 与高光谱多线程）。"""
    height, width = src.height, src.width
    band_count = src.count
    out_dtype = np.dtype(src.dtypes[0])
    transparent = bool(params.transparent_background)

    # 判断源影像是否自带 Alpha 通道（例如 RGBA 或 5 波段 M3M）
    src_ci = tuple(src.colorinterp) if src.colorinterp else ()
    alpha_band_1based = _detect_alpha_band(src, params.sensor_preset)

    # 3 波段纯 RGB 开启透明背景时，自动追加第 4 波段 Alpha 通道，确保 Windows/PS/GIS 全兼容透明
    add_rgb_alpha = bool(transparent and band_count == 3 and alpha_band_1based is None)
    out_count = band_count + 1 if add_rgb_alpha else band_count

    # 确定输出 NoData 与填充值：
    # 开启透明背景时若源影像 nodata=None，主动写入显式 nodata（浮点用 NaN，整型用 0），
    # 彻底避免 GIS/ENVI/Pix4D 把清理掉的地面显示成实心黑色。
    if add_rgb_alpha:
        out_nodata = None
        fill_value = out_dtype.type(0)
    elif transparent:
        if src.nodata is not None:
            out_nodata = src.nodata
        elif out_dtype.kind == "f":
            out_nodata = float("nan")
        else:
            out_nodata = 0
        fill_value = (out_dtype.type(np.nan)
                      if (isinstance(out_nodata, float) and np.isnan(out_nodata))
                      else out_dtype.type(out_nodata))
    else:
        out_nodata = src.nodata
        fill_value = out_dtype.type(0 if out_nodata is None else out_nodata)

    opaque_alpha = _opaque_alpha_value(out_dtype)
    zero_alpha = out_dtype.type(0)

    out_profile = {
        "driver": "GTiff",
        "height": height,
        "width": width,
        "count": out_count,
        "dtype": str(out_dtype),
        "crs": src.crs,
        "transform": src.transform,
        "nodata": out_nodata,
        "BIGTIFF": "IF_SAFER",
    }
    if add_rgb_alpha:
        out_profile["photometric"] = "RGB"
    if tuning.compress and tuning.compress != "none":
        out_profile["compress"] = tuning.compress
        if tuning.compress in ("deflate", "lzw"):
            out_profile["predictor"] = 3 if out_dtype.kind == "f" else 2
    if width >= 512 and height >= 512:
        out_profile["tiled"] = True
        out_profile["blockxsize"] = 256
        out_profile["blockysize"] = 256

    budget_bytes = max(8, int(tuning.chunk_mb)) * 1024 * 1024
    bytes_per_row_1band = max(1, width * out_dtype.itemsize * 2)

    if band_count > 16:
        target_bands = max(1, min(band_count, max(4, tuning.threads * 2)))
        strip_rows = max(16, min(height, budget_bytes // (bytes_per_row_1band * target_bands)))
        if height >= 512 and strip_rows >= 256:
            strip_rows = (strip_rows // 256) * 256
    else:
        target_bands = band_count
        strip_rows = max(16, min(height, budget_bytes // (bytes_per_row_1band * band_count)))
        if height >= 512 and strip_rows >= 256:
            strip_rows = (strip_rows // 256) * 256

    wl_map = params.effective_wavelengths()
    env_opts = {
        "GDAL_TIFF_INTERNAL_MASK": True,
        "GDAL_NUM_THREADS": str(tuning.threads),
        "GDAL_CACHEMAX": int(tuning.gdal_cache_mb),
    }

    try:
        with rasterio.Env(**env_opts):
            with rasterio.open(output_path, "w", **out_profile) as dst:
                if add_rgb_alpha:
                    dst.colorinterp = (
                        ColorInterp.red, ColorInterp.green,
                        ColorInterp.blue, ColorInterp.alpha,
                    )
                elif alpha_band_1based is not None and len(src_ci) == out_count:
                    ci_list = list(src_ci)
                    ci_list[alpha_band_1based - 1] = ColorInterp.alpha
                    dst.colorinterp = tuple(ci_list)

                src_descs = src.descriptions or ()
                for b_idx in range(1, band_count + 1):
                    desc = src_descs[b_idx - 1] if b_idx - 1 < len(src_descs) else None
                    if desc:
                        dst.set_band_description(b_idx, desc)
                    elif b_idx in wl_map:
                        wl = wl_map[b_idx]
                        dst.set_band_description(b_idx, f"{wl:g} nm")
                    if b_idx in wl_map:
                        dst.update_tags(b_idx, wavelength=f"{wl_map[b_idx]:g}",
                                        wavelength_units="nm")
                if add_rgb_alpha:
                    dst.set_band_description(out_count, "Alpha")

                use_pool = tuning.threads > 1 and target_bands > 1
                pool = ThreadPoolExecutor(max_workers=min(tuning.threads, target_bands)) if use_pool else None
                try:
                    for row_off in range(0, height, strip_rows):
                        check_cancel()
                        rows = min(strip_rows, height - row_off)
                        win = Window(0, row_off, width, rows)
                        mask_win = clean_bool[row_off:row_off + rows, :]
                        keep_win = mask_win & valid_mask[row_off:row_off + rows, :]

                        for b_start in range(1, band_count + 1, target_bands):
                            check_cancel()
                            b_end = min(band_count, b_start + target_bands - 1)
                            b_list = list(range(b_start, b_end + 1))
                            block = src.read(b_list, window=win)

                            if pool is not None and len(b_list) > 1 and block.size >= 262_144:
                                masked_list = list(pool.map(
                                    lambda i: _apply_mask_array(block[i], mask_win, fill_value),
                                    range(len(b_list)),
                                ))
                                out_block = np.stack(masked_list, axis=0)
                            else:
                                out_block = block
                                out_block[:, ~mask_win] = fill_value

                            # 若本批包含原图 Alpha 波段且开启透明，保留植被原 Alpha、地面置 0（透明）
                            if transparent and alpha_band_1based is not None and alpha_band_1based in b_list:
                                a_pos = b_list.index(alpha_band_1based)
                                orig_a = block[a_pos]
                                out_block[a_pos] = np.where(
                                    keep_win,
                                    np.where(orig_a > 0, orig_a, opaque_alpha),
                                    zero_alpha,
                                )

                            dst.write(out_block, indexes=b_list, window=win)

                        if add_rgb_alpha:
                            alpha_arr = np.where(keep_win, opaque_alpha, zero_alpha).astype(out_dtype)
                            dst.write(alpha_arr, indexes=out_count, window=win)
                finally:
                    if pool is not None:
                        pool.shutdown(wait=True)

                # 同时写出内部 TIFF mask（非 RGBA 通道时由 GDAL 识别透明掩膜）
                if not add_rgb_alpha:
                    for row_off in range(0, height, strip_rows):
                        check_cancel()
                        rows = min(strip_rows, height - row_off)
                        win = Window(0, row_off, width, rows)
                        m_win = (clean_bool[row_off:row_off + rows, :]
                                 & valid_mask[row_off:row_off + rows, :]).astype(np.uint8) * 255
                        dst.write_mask(m_win, window=win)
    except ProcessingCancelled:
        try:
            if os.path.isfile(output_path):
                os.remove(output_path)
        except OSError:
            pass
        raise


def remove_ground(input_path: str,
                  output_folder: str,
                  params: Optional[ProcessingParams] = None,
                  progress: Optional[ProgressCallback] = None,
                  cancel: Optional[CancelCallback] = None,
                  output_stem: Optional[str] = None,
                  stats_out: Optional[Dict] = None) -> str:
    """去除地面（土壤），保留植被区域，返回输出文件路径。"""
    if params is None:
        params = ProcessingParams()
    params.validate()

    def _emit(stage: str, detail: str = "") -> None:
        if progress is not None:
            progress(stage, detail)

    def _check_cancel() -> None:
        if cancel is not None and cancel():
            raise ProcessingCancelled("用户取消了处理")

    _check_cancel()
    os.makedirs(output_folder, exist_ok=True)

    tuning = resolve_tuning(
        params.performance_profile,
        workers=1,
        threads=params.threads,
        chunk_mb=params.chunk_mb,
    )
    try:
        cv2.setNumThreads(tuning.threads)
    except Exception:
        pass

    filename = output_stem or os.path.splitext(os.path.basename(input_path))[0]
    output_path = os.path.join(output_folder, f"{filename}_cleaned.tif")

    t0 = time.time()
    _emit(STAGE_READING, "读取影像波段")

    with rasterio.open(input_path) as src:
        band_count = src.count
        need = _required_bands(band_count, params, filename)
        _check_cancel()

        bands: Dict[str, Optional[np.ndarray]] = {}
        valids: Dict[str, Optional[np.ndarray]] = {}
        alpha_band = _detect_alpha_band(src, params.sensor_preset)
        alpha_valid = None
        if src.nodata is None and alpha_band is not None:
            alpha_valid = src.read(alpha_band) > 0
            _check_cancel()
        for role, bnum in need.items():
            if bnum is None:
                bands[role] = None
                valids[role] = None
                continue
            bands[role] = src.read(bnum, masked=True).filled(0).astype(np.float32)
            v = src.read_masks(bnum) > 0
            if alpha_valid is not None:
                v &= alpha_valid
            valids[role] = v
            _check_cancel()
        del alpha_valid

        clean, valid_mask, _idx_map, mask_stats = _compute_mask_pipeline(
            bands, valids, params, _emit, _check_cancel,
        )

        # 写出前立即释放计算用大数组
        bands.clear()
        valids.clear()
        del _idx_map

        _emit(STAGE_SAVING,
              f"流式保存结果 ({band_count} bands, {tuning.threads}T)")
        clean_bool = clean.astype(bool)
        _write_cleaned_streaming(
            src, output_path, clean_bool, valid_mask, params, tuning, _check_cancel
        )

    elapsed = time.time() - t0
    veg_pct = float(clean.sum()) / max(1, clean.size) * 100.0
    used_index = mask_stats.get("veg_index", params.veg_index)
    nir_val = mask_stats["nir_floor"]
    nir_info = f"NIR{_fmt_nir(nir_val)}" if nir_val is not None else "NIR=skip"
    idx_label = used_index.upper()
    scene_suffix = (f" | 场景={mask_stats['detected_scene']}"
                    if mask_stats.get("detected_scene") else "")
    _emit(STAGE_SAVING,
          f"完成 {elapsed:.1f}s | 植被: {veg_pct:.1f}% | "
          f"{idx_label}>{mask_stats['threshold']:.3f} & {nir_info}{scene_suffix}")

    if stats_out is not None:
        nir_rounded = None
        if nir_val is not None:
            nir_rounded = (round(float(nir_val), 4)
                           if abs(float(nir_val)) < 10.0
                           else round(float(nir_val), 2))
        stats_out.update({
            "file": filename,
            "detected_scene": mask_stats.get("detected_scene", ""),
            "scene_reason": mask_stats.get("scene_reason", ""),
            "veg_index": used_index,
            "band_count": band_count,
            "red_band": params.red_band,
            "nir_band": params.nir_band,
            "green_band": params.green_band,
            "rededge_band": params.rededge_band,
            "blue_band": params.blue_band,
            "veg_pct": round(veg_pct, 2),
            "ndvi_otsu": round(float(mask_stats["otsu"]), 4),
            "ndvi_threshold": round(float(mask_stats["threshold"]), 4),
            "nir_floor": nir_rounded,
            "elapsed": round(elapsed, 2),
            "output_path": output_path,
        })

    return output_path


def quick_trial(
    input_path: str,
    params: Optional[ProcessingParams] = None,
    max_dim: int = 1024,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, Dict]:
    """降采样快速试算（~1 秒出结果），用于 GUI 调参实时预览。"""
    if params is None:
        params = ProcessingParams()
    params.validate()
    filename = os.path.splitext(os.path.basename(input_path))[0]

    with rasterio.open(input_path) as src:
        band_count = src.count
        need = _required_bands(band_count, params, filename)
        scale = min(1.0, float(max_dim) / max(1, src.height, src.width))
        out_h = max(16, int(round(src.height * scale)))
        out_w = max(16, int(round(src.width * scale)))

        bands: Dict[str, Optional[np.ndarray]] = {}
        valids: Dict[str, Optional[np.ndarray]] = {}
        alpha_band = _detect_alpha_band(src, params.sensor_preset)
        alpha_valid = None
        if src.nodata is None and alpha_band is not None:
            alpha_valid = src.read(
                alpha_band, out_shape=(out_h, out_w),
                resampling=Resampling.nearest,
            ) > 0
        for role, bnum in need.items():
            if bnum is None:
                bands[role] = None
                valids[role] = None
                continue
            bands[role] = src.read(
                bnum, out_shape=(out_h, out_w),
                resampling=Resampling.nearest, masked=True,
            ).filled(0).astype(np.float32)
            v = src.read_masks(
                bnum, out_shape=(out_h, out_w),
                resampling=Resampling.nearest,
            ) > 0
            if alpha_valid is not None:
                v &= alpha_valid
            valids[role] = v
        del alpha_valid

    trial_params = params.normalized()
    min_veg_scale = (scale * scale) if scale < 1.0 else 1.0

    clean, _valid, index_map, stats = _compute_mask_pipeline(
        bands, valids, trial_params, lambda _s, _d="": None, lambda: None,
        min_veg_scale=min_veg_scale,
    )
    used_index = stats.get("veg_index", params.veg_index)
    if used_index == INDEX_EXG:
        view_base = (np.float32(0.299) * bands["red"]
                     + np.float32(0.587) * bands["green"]
                     + np.float32(0.114) * bands["blue"])
    else:
        view_base = bands["nir"]
    view_res = view_base * clean
    stats["veg_pct"] = round(float(clean.sum()) / max(1, clean.size) * 100.0, 2)
    stats["scale"] = round(scale, 4)
    return index_map, clean, view_res, stats
