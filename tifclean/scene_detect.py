"""逐图自动场景识别与土壤锚定阈值诊断引擎。

核心思想（治本）：
1. 传统全局 Otsu 在「几乎无裸土、且四周存在高 NDVI 树林/杂草（0.75~0.88）」时，
   会把中低 NDVI 的试验区作物（0.28~0.58）与高 NDVI 树林切开，导致阈值飙到 0.49~0.66，
   直接把整块试验田删光。
2. 土壤锚定截断 Otsu（soil_anchored_otsu）将参与直方图计算的指数上限截断在
   upper_cap（如 0.45~0.58），让周边高冠层树林彻底丧失拉高阈值的能力。
3. 针对单张影像抽样（<=300k 像素，耗时 <0.1s）识别 8 类典型场景，自动决定指数、
   土壤锚定阈值、智能 NIR 下限（杜绝盲切 18% 暗尾误删活体作物）、波段配准、
   阴影恢复与绿边污染清除策略。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional, Tuple

import cv2
import numpy as np

from .params import INDEX_EXG, INDEX_GNDVI, INDEX_NDVI, INDEX_OSAVI, ProcessingParams
from .sensors import get_sensor_preset

__all__ = [
    "SCENE_FULL_CANOPY",
    "SCENE_YELLOWING_MATURE",
    "SCENE_SEEDLING",
    "SCENE_MATURE_ROW_CROP",
    "SCENE_WET_DARK_SOIL",
    "SCENE_STRONG_SHADOW",
    "SCENE_GREEN_FRINGE",
    "SCENE_GENERAL",
    "SCENE_RGB_AUTO",
    "ALL_DETECTED_SCENES",
    "SceneDiagnosis",
    "soil_anchored_otsu",
    "detect_scene",
]

SCENE_FULL_CANOPY = "full_canopy"
SCENE_YELLOWING_MATURE = "yellowing_mature"
SCENE_SEEDLING = "seedling"
SCENE_MATURE_ROW_CROP = "mature_row_crop"
SCENE_WET_DARK_SOIL = "wet_dark_soil"
SCENE_STRONG_SHADOW = "strong_shadow"
SCENE_GREEN_FRINGE = "green_fringe"
SCENE_GENERAL = "general"
SCENE_RGB_AUTO = "rgb_auto"

ALL_DETECTED_SCENES: Tuple[str, ...] = (
    SCENE_FULL_CANOPY,
    SCENE_YELLOWING_MATURE,
    SCENE_SEEDLING,
    SCENE_MATURE_ROW_CROP,
    SCENE_WET_DARK_SOIL,
    SCENE_STRONG_SHADOW,
    SCENE_GREEN_FRINGE,
    SCENE_GENERAL,
    SCENE_RGB_AUTO,
)


@dataclass(frozen=True)
class SceneDiagnosis:
    """单张影像的场景诊断结果与自动选定的分割参数。"""

    scene_key: str
    veg_index: str
    threshold: float
    otsu_raw: float
    otsu_soil_anchored: float
    nir_pct: float
    nir_floor: Optional[float]
    min_veg_pixels: int
    enable_band_registration: bool = False
    enable_shadow_recovery: bool = False
    shadow_recovery_pixels: int = 3
    enable_green_artifact_removal: bool = False
    green_excess_threshold: float = 0.04
    green_mask_dilation: int = 2
    enable_canopy_structure_filter: bool = False
    soil_frac: float = 0.0
    mid_veg_frac: float = 0.0
    high_veg_frac: float = 0.0
    summary_zh: str = ""
    summary_en: str = ""


def soil_anchored_otsu(
    values: np.ndarray,
    upper_cap: float = 0.55,
    lower_cap: float = -0.30,
) -> float:
    """土壤锚定截断 Otsu：将上限截断在 upper_cap，防止高 NDVI 树林拉高阈值。"""
    arr = np.asarray(values, dtype=np.float32).ravel()
    if arr.size == 0:
        return float(lower_cap)
    arr = arr[np.isfinite(arr)]
    if arr.size == 0:
        return float(lower_cap)
    v = np.clip(arr, lower_cap, upper_cap)
    span = float(upper_cap - lower_cap)
    if span < 1e-6 or float(v.max() - v.min()) < 1e-6:
        return float(v[0])
    u8 = np.clip(np.round((v - lower_cap) / span * 255.0), 0, 255).astype(np.uint8)
    hist = np.bincount(u8, minlength=256).astype(np.float64)
    total = float(hist.sum())
    bins = np.arange(256, dtype=np.float64)
    w0 = np.cumsum(hist)
    w1 = total - w0
    valid = (w0 > 0) & (w1 > 0)
    if not np.any(valid):
        return float(v[0])
    sum_total = float(np.dot(hist, bins))
    sum0 = np.cumsum(hist * bins)
    mu0 = np.divide(sum0, w0, out=np.zeros_like(sum0), where=valid)
    mu1 = np.divide(sum_total - sum0, w1, out=np.zeros_like(sum0), where=valid)
    sigma_b2 = np.where(valid, w0 * w1 * (mu0 - mu1) ** 2, -1.0)
    max_var = float(sigma_b2.max())
    if max_var <= 0.0:
        return float(v[0])
    best = np.flatnonzero(sigma_b2 >= max_var * (1.0 - 1e-12))
    thr_bin = 0.5 * (float(best[0]) + float(best[-1]) + 1.0)
    return float(lower_cap + (thr_bin / 255.0) * span)


def _raw_otsu(values: np.ndarray) -> float:
    """标准 [-1, 1] 范围 Otsu（仅用于诊断对比）。"""
    arr = np.asarray(values, dtype=np.float32).ravel()
    if arr.size == 0:
        return 0.0
    u8 = np.clip((arr + 1.0) * 127.5, 0, 255).astype(np.uint8).reshape(-1, 1)
    otsu_u8 = cv2.threshold(
        u8, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU
    )[0]
    return float(float(otsu_u8) / 255.0 * 2.0 - 1.0)


def _sample_indices(
    valid_mask: np.ndarray,
    max_samples: int = 300_000,
) -> np.ndarray:
    """从有效掩膜中均匀抽取一维扁平索引，保证超大影像也能在 <0.1s 内完成诊断。"""
    flat = np.flatnonzero(valid_mask)
    if flat.size == 0:
        return flat
    step = max(1, flat.size // max_samples)
    return flat[::step]


def _compute_osavi_1d(red_s: np.ndarray, nir_s: np.ndarray) -> np.ndarray:
    """与 processing.compute_veg_index(INDEX_OSAVI) 完全一致的量纲自适应 OSAVI。"""
    eps = np.float32(1e-8)
    if nir_s.size > 0:
        p98 = float(np.percentile(nir_s, 98))
        scale = 1.0 if p98 <= 2.0 else max(p98, 1.0)
    else:
        scale = 1.0
    l_term = np.float32(0.16 * scale)
    out = np.float32(1.16) * (nir_s - red_s) / (nir_s + red_s + l_term + eps)
    return np.clip(out, -1.0, 1.0).astype(np.float32, copy=False)


def _norm_1d(arr: np.ndarray) -> np.ndarray:
    """按 P2~P98 归一化到 [0, 1] float32，用于绿边错位异常检测。"""
    if arr.size < 100:
        return np.zeros_like(arr, dtype=np.float32)
    lo, hi = np.percentile(arr, [2, 98])
    if not np.isfinite(lo + hi) or hi <= lo:
        return np.zeros_like(arr, dtype=np.float32)
    return np.clip((arr - lo) / (hi - lo), 0.0, 1.0).astype(np.float32)


def _dark_outlier_nir_floor(
    nir_s: np.ndarray,
    max_pct: float = 2.0,
    dark_ratio: float = 0.18,
) -> Tuple[Optional[float], float]:
    """仅过滤极暗异常点（p1 < dark_ratio * nir_p90），绝不盲切正常低氮/黄化作物。"""
    if nir_s.size < 100:
        return None, 0.0
    nir_p90 = float(np.percentile(nir_s, 90))
    if not np.isfinite(nir_p90) or nir_p90 <= 0:
        return None, 0.0
    nir_p1 = float(np.percentile(nir_s, 1))
    cap = dark_ratio * nir_p90
    if nir_p1 >= cap:
        return None, 0.0
    pct_val = float(np.percentile(nir_s, max_pct))
    floor = min(pct_val, cap)
    if float(nir_s.min()) < floor < float(nir_s.max()):
        return float(floor), float(max_pct)
    return None, 0.0


def _smart_nir_floor(
    nir_s: np.ndarray,
    veg_hint: np.ndarray,
    soil_hint: np.ndarray,
    target_pct: float,
    veg_guard_pct: float = 15.0,
) -> Tuple[Optional[float], float]:
    """智能 NIR 下限：仅在土壤确比植被更暗时启用，且受植被低分位保护。"""
    if target_pct <= 0 or nir_s.size < 100 or int(veg_hint.sum()) < 50:
        return None, 0.0
    if int(soil_hint.sum()) >= 50:
        veg_med = float(np.median(nir_s[veg_hint]))
        soil_med = max(float(np.median(nir_s[soil_hint])), 1e-6)
        if veg_med <= 1.15 * soil_med:
            # 亮沙土/浅色干土：土壤 NIR 不比植被暗，只去除极暗异常噪点
            return _dark_outlier_nir_floor(nir_s, max_pct=2.0)

    floor = min(
        float(np.percentile(nir_s, target_pct)),
        float(np.percentile(nir_s[veg_hint], veg_guard_pct)),
    )
    if float(nir_s.min()) < floor < float(nir_s.max()):
        return float(floor), float(target_pct)
    return None, 0.0



def _fmt_thr(val: Optional[float]) -> str:
    if val is None:
        return "skip"
    return f"{val:.3f}" if abs(val) < 10.0 else f"{val:.0f}"


def detect_scene(
    bands: Dict[str, Optional[np.ndarray]],
    valids: Dict[str, Optional[np.ndarray]],
    params: ProcessingParams,
) -> SceneDiagnosis:
    """分析单张影像的有效像元光谱分布，返回场景诊断及推荐分割策略。"""
    sensor = get_sensor_preset(params.sensor_preset)
    red = bands.get("red")
    red_valid = valids.get("red")
    nir = bands.get("nir")
    nir_valid = valids.get("nir")
    green = bands.get("green")
    green_valid = valids.get("green")
    blue = bands.get("blue")
    blue_valid = valids.get("blue")

    is_rgb_mode = (
        nir is None
        or params.veg_index == INDEX_EXG
        or (sensor is not None and sensor.category == "rgb")
    )
    if is_rgb_mode:
        if red is None or green is None or blue is None:
            raise ValueError("RGB 自动场景识别需要有效的 Red / Green / Blue 波段")
        valid_mask = (
            red_valid & green_valid & blue_valid
            & np.isfinite(red) & np.isfinite(green) & np.isfinite(blue)
        )
        idx = _sample_indices(valid_mask)
        if idx.size == 0:
            raise ValueError("影像没有可用于植被识别的有效像素")
        r_s = red.ravel()[idx].astype(np.float32, copy=False)
        g_s = green.ravel()[idx].astype(np.float32, copy=False)
        b_s = blue.ravel()[idx].astype(np.float32, copy=False)
        eps = np.float32(1e-8)
        exg_s = np.clip((np.float32(2.0) * g_s - r_s - b_s) / (r_s + g_s + b_s + eps), -1.0, 1.0)
        otsu_raw = _raw_otsu(exg_s)
        otsu_anc = soil_anchored_otsu(exg_s, upper_cap=0.30, lower_cap=-0.25)
        soil_frac = float(np.mean(exg_s < 0.04))
        mid_veg_frac = float(np.mean((exg_s >= 0.04) & (exg_s < 0.16)))
        high_veg_frac = float(np.mean(exg_s >= 0.16))
        if soil_frac < 0.08:
            threshold = float(np.clip(min(otsu_anc, 0.08), 0.03, 0.09))
        else:
            threshold = float(np.clip(otsu_anc + 0.01, 0.03, 0.18))
        return SceneDiagnosis(
            scene_key=SCENE_RGB_AUTO,
            veg_index=INDEX_EXG,
            threshold=threshold,
            otsu_raw=otsu_raw,
            otsu_soil_anchored=otsu_anc,
            nir_pct=0.0,
            nir_floor=None,
            min_veg_pixels=50,
            soil_frac=soil_frac,
            mid_veg_frac=mid_veg_frac,
            high_veg_frac=high_veg_frac,
            summary_zh=f"可见光 RGB 自动分割 (裸土≈{soil_frac * 100:.0f}%) → ExG>{threshold:.3f}",
            summary_en=f"RGB auto (soil≈{soil_frac * 100:.0f}%) → ExG>{threshold:.3f}",
        )

    if red is None or nir is None:
        raise ValueError("多光谱/高光谱自动场景识别需要有效的 Red 和 NIR 波段")

    valid_mask = (
        red_valid & nir_valid & np.isfinite(red) & np.isfinite(nir)
    )
    idx = _sample_indices(valid_mask)
    if idx.size == 0:
        raise ValueError("影像没有可用于植被识别的有效像素")

    red_s = red.ravel()[idx].astype(np.float32, copy=False)
    nir_s = nir.ravel()[idx].astype(np.float32, copy=False)
    eps = np.float32(1e-8)
    ndvi_s = np.clip((nir_s - red_s) / (nir_s + red_s + eps), -1.0, 1.0)

    _q05, q10, _q25, q50, _q75, _q90 = [
        float(x) for x in np.percentile(ndvi_s, [5, 10, 25, 50, 75, 90])
    ]
    otsu_raw = _raw_otsu(ndvi_s)
    soil_frac_022 = float(np.mean(ndvi_s < 0.22))
    soil_frac_025 = float(np.mean(ndvi_s < 0.25))
    mid_veg_frac = float(np.mean((ndvi_s >= 0.22) & (ndvi_s < 0.52)))
    high_veg_frac = float(np.mean(ndvi_s >= 0.58))

    nir_p90 = float(np.percentile(nir_s, 90))
    if np.isfinite(nir_p90) and nir_p90 > 0:
        dark_nir = nir_s < (0.35 * nir_p90)
        dark_soil_mask = dark_nir & (ndvi_s < 0.35)
        dark_soil_frac = float(np.mean(dark_soil_mask))
        dark_veg_shadow_frac = float(
            np.mean((nir_s < 0.45 * nir_p90) & (ndvi_s >= 0.25) & (ndvi_s < 0.50))
        )
    else:
        dark_nir = np.zeros_like(nir_s, dtype=bool)
        dark_soil_mask = np.zeros_like(nir_s, dtype=bool)
        dark_soil_frac = 0.0
        dark_veg_shadow_frac = 0.0

    soil_mask_025 = ndvi_s < 0.25
    veg_hint_hi = ndvi_s >= 0.35
    dark_contrast_ok = bool(
        int(dark_soil_mask.sum()) >= 50
        and int(veg_hint_hi.sum()) >= 50
        and int(soil_mask_025.sum()) >= 50
        and float(np.mean(dark_nir[soil_mask_025])) >= 0.35
        and float(np.median(nir_s[veg_hint_hi]))
        > 1.30 * max(float(np.median(nir_s[dark_soil_mask])), 1e-6)
    )

    gndvi_diff = 0.0
    fringe_frac = 0.0
    senescing_veg_frac = 0.0
    lush_weed_frac = 0.0
    if green is not None and green_valid is not None:
        g_s = green.ravel()[idx].astype(np.float32, copy=False)
        gv_s = green_valid.ravel()[idx]
        g_ok = gv_s & np.isfinite(g_s)
        if int(g_ok.sum()) >= 100:
            g_sub = g_s[g_ok]
            r_sub = red_s[g_ok]
            n_sub = nir_s[g_ok]
            ndvi_sub = ndvi_s[g_ok]
            gndvi_s = np.clip((n_sub - g_sub) / (n_sub + g_sub + eps), -1.0, 1.0)
            gndvi_diff = float(np.median(gndvi_s) - np.median(ndvi_sub))
            grvi_sub = np.clip((g_sub - r_sub) / (g_sub + r_sub + eps), -1.0, 1.0)
            senescing_veg_frac = float(np.mean((ndvi_sub >= 0.22) & (grvi_sub <= -0.06)))
            lush_weed_frac = float(np.mean((ndvi_sub >= 0.72) & (grvi_sub >= 0.08)))
            g_n = _norm_1d(g_sub)
            r_n = _norm_1d(r_sub)
            n_n = _norm_1d(n_sub)
            raw_fringe = (
                (g_n > 0.10)
                & ((g_n - r_n) > 0.12)
                & ((g_n - n_n) > 0.05)
                & (n_sub < 1.35 * g_sub)
            )
            fringe_frac = float(np.mean(raw_fringe))

    # 1. 多光谱绿边错位异常（局部错位彩边通常占 2.5%~25%，且 NIR 未远高于 Green）
    if 0.025 <= fringe_frac <= 0.25:
        otsu_anc = soil_anchored_otsu(ndvi_s, upper_cap=0.55)
        threshold = float(np.clip(otsu_anc + 0.04, 0.16, 0.40))
        target_pct = min(12.0, soil_frac_025 * 70.0)
        nir_floor, nir_pct = _smart_nir_floor(
            nir_s, ndvi_s > max(threshold, 0.32), ndvi_s < 0.22, target_pct
        )
        return SceneDiagnosis(
            scene_key=SCENE_GREEN_FRINGE,
            veg_index=INDEX_NDVI,
            threshold=threshold,
            otsu_raw=otsu_raw,
            otsu_soil_anchored=otsu_anc,
            nir_pct=nir_pct,
            nir_floor=nir_floor,
            min_veg_pixels=60,
            enable_band_registration=True,
            enable_green_artifact_removal=True,
            green_excess_threshold=0.04,
            green_mask_dilation=2,
            soil_frac=soil_frac_025,
            mid_veg_frac=mid_veg_frac,
            high_veg_frac=high_veg_frac,
            summary_zh=(
                f"多光谱绿边错位 (异常≈{fringe_frac * 100:.1f}%) → "
                f"NDVI>{threshold:.3f} + 配准&清绿边, NIR>{_fmt_thr(nir_floor)}"
            ),
            summary_en=(
                f"Green fringe ({fringe_frac * 100:.1f}%) → "
                f"NDVI>{threshold:.3f} + align & clean, NIR>{_fmt_thr(nir_floor)}"
            ),
        )

    # 2. 苗期 / 大面积裸土
    if soil_frac_025 >= 0.48:
        osavi_s = _compute_osavi_1d(red_s, nir_s)
        otsu_anc = soil_anchored_otsu(osavi_s, upper_cap=0.58)
        threshold = float(np.clip(otsu_anc + 0.05, 0.16, 0.42))
        target_pct = min(24.0, soil_frac_025 * 50.0)
        nir_floor, nir_pct = _smart_nir_floor(
            nir_s, osavi_s > max(threshold, 0.30), osavi_s < 0.20,
            target_pct, veg_guard_pct=10.0,
        )
        return SceneDiagnosis(
            scene_key=SCENE_SEEDLING,
            veg_index=INDEX_OSAVI,
            threshold=threshold,
            otsu_raw=otsu_raw,
            otsu_soil_anchored=otsu_anc,
            nir_pct=nir_pct,
            nir_floor=nir_floor,
            min_veg_pixels=50,
            soil_frac=soil_frac_025,
            mid_veg_frac=mid_veg_frac,
            high_veg_frac=high_veg_frac,
            summary_zh=(
                f"苗期/大面积裸土 (裸土≈{soil_frac_025 * 100:.0f}%) → "
                f"OSAVI>{threshold:.3f}, NIR>{_fmt_thr(nir_floor)}"
            ),
            summary_en=(
                f"Seedling/bare soil ({soil_frac_025 * 100:.0f}%) → "
                f"OSAVI>{threshold:.3f}, NIR>{_fmt_thr(nir_floor)}"
            ),
        )

    # 2b. 成熟/倒伏混杂作物（纯光谱像素级去阴影轮廓与杂草/林带抑制，完整保留倒伏与黄化冠层）
    if (
        green is not None
        and green_valid is not None
        and max(red.shape) >= 512
        and senescing_veg_frac >= 0.22
        and lush_weed_frac >= 0.04
    ):
        otsu_anc = soil_anchored_otsu(ndvi_s, upper_cap=0.45)
        return SceneDiagnosis(
            scene_key=SCENE_MATURE_ROW_CROP,
            veg_index=INDEX_GNDVI,
            threshold=0.21,
            otsu_raw=otsu_raw,
            otsu_soil_anchored=otsu_anc,
            nir_pct=0.0,
            nir_floor=None,
            min_veg_pixels=50,
            enable_canopy_structure_filter=True,
            soil_frac=soil_frac_025,
            mid_veg_frac=mid_veg_frac,
            high_veg_frac=high_veg_frac,
            summary_zh=(
                f"成熟/倒伏混杂作物 (成熟冠层≈{senescing_veg_frac * 100:.0f}%, 杂草/林带≈{lush_weed_frac * 100:.0f}%) → "
                f"像素级多光谱去阴影除草 (NDVI>0.210)"
            ),
            summary_en=(
                f"Mature/lodged crop (mature≈{senescing_veg_frac * 100:.0f}%, weeds≈{lush_weed_frac * 100:.0f}%) → "
                f"pixel-level shadow & weed filter (NDVI>0.210)"
            ),
        )

    # 3. 全覆盖闭合冠层（防止周边高 NDVI 树林把 Otsu 拉到 0.50~0.66 误删试验区）
    if soil_frac_025 < 0.08 and q10 >= 0.28 and q50 >= 0.48:
        otsu_anc = soil_anchored_otsu(ndvi_s, upper_cap=0.52)
        threshold = float(np.clip(min(otsu_anc, 0.34), 0.20, 0.34))
        nir_floor, nir_pct = _dark_outlier_nir_floor(
            nir_s, max_pct=2.0, dark_ratio=0.18
        )
        return SceneDiagnosis(
            scene_key=SCENE_FULL_CANOPY,
            veg_index=INDEX_NDVI,
            threshold=threshold,
            otsu_raw=otsu_raw,
            otsu_soil_anchored=otsu_anc,
            nir_pct=nir_pct,
            nir_floor=nir_floor,
            min_veg_pixels=40,
            soil_frac=soil_frac_025,
            mid_veg_frac=mid_veg_frac,
            high_veg_frac=high_veg_frac,
            summary_zh=(
                f"全覆盖闭合冠层 (裸土≈{soil_frac_025 * 100:.0f}%, 原始Otsu={otsu_raw:.2f}) → "
                f"土壤锚定 NDVI>{threshold:.3f}, NIR>{_fmt_thr(nir_floor)}"
            ),
            summary_en=(
                f"Full canopy (soil≈{soil_frac_025 * 100:.0f}%, rawOtsu={otsu_raw:.2f}) → "
                f"anchored NDVI>{threshold:.3f}, NIR>{_fmt_thr(nir_floor)}"
            ),
        )

    # 4. 成熟黄化 / 多期混合（防止树林与道路拉高阈值删除黄化作物）
    if (
        soil_frac_022 < 0.30
        and mid_veg_frac >= 0.28
        and (otsu_raw >= 0.36 or (gndvi_diff >= 0.05 and high_veg_frac >= 0.08))
        and dark_soil_frac < 0.15
    ):
        otsu_anc = soil_anchored_otsu(ndvi_s, upper_cap=0.45)
        threshold = float(np.clip(otsu_anc, 0.18, 0.30))
        nir_floor, nir_pct = _dark_outlier_nir_floor(
            nir_s, max_pct=3.0, dark_ratio=0.18
        )
        return SceneDiagnosis(
            scene_key=SCENE_YELLOWING_MATURE,
            veg_index=INDEX_NDVI,
            threshold=threshold,
            otsu_raw=otsu_raw,
            otsu_soil_anchored=otsu_anc,
            nir_pct=nir_pct,
            nir_floor=nir_floor,
            min_veg_pixels=50,
            soil_frac=soil_frac_022,
            mid_veg_frac=mid_veg_frac,
            high_veg_frac=high_veg_frac,
            summary_zh=(
                f"成熟黄化/多期混合 (裸土≈{soil_frac_022 * 100:.0f}%, 中值植被≈{mid_veg_frac * 100:.0f}%) → "
                f"土壤锚定 NDVI>{threshold:.3f}, NIR>{_fmt_thr(nir_floor)}"
            ),
            summary_en=(
                f"Yellowing/mature (soil≈{soil_frac_022 * 100:.0f}%, midVeg≈{mid_veg_frac * 100:.0f}%) → "
                f"anchored NDVI>{threshold:.3f}, NIR>{_fmt_thr(nir_floor)}"
            ),
        )

    # 5. 暗色湿土 / 阴影垄沟
    if dark_soil_frac >= 0.12 and soil_frac_025 >= 0.08 and dark_contrast_ok:
        osavi_s = _compute_osavi_1d(red_s, nir_s)
        otsu_anc = soil_anchored_otsu(osavi_s, upper_cap=0.58)
        threshold = float(np.clip(otsu_anc + 0.06, 0.18, 0.44))
        target_pct = min(28.0, max(12.0, dark_soil_frac * 85.0))
        nir_floor, nir_pct = _smart_nir_floor(
            nir_s,
            osavi_s > max(threshold, 0.32),
            dark_soil_mask,
            target_pct,
            veg_guard_pct=10.0,
        )
        return SceneDiagnosis(
            scene_key=SCENE_WET_DARK_SOIL,
            veg_index=INDEX_OSAVI,
            threshold=threshold,
            otsu_raw=otsu_raw,
            otsu_soil_anchored=otsu_anc,
            nir_pct=nir_pct,
            nir_floor=nir_floor,
            min_veg_pixels=100,
            soil_frac=soil_frac_025,
            mid_veg_frac=mid_veg_frac,
            high_veg_frac=high_veg_frac,
            summary_zh=(
                f"暗色湿土/阴影垄沟 (暗土≈{dark_soil_frac * 100:.0f}%) → "
                f"OSAVI>{threshold:.3f}, NIR>{_fmt_thr(nir_floor)}"
            ),
            summary_en=(
                f"Dark wet soil/furrows ({dark_soil_frac * 100:.0f}%) → "
                f"OSAVI>{threshold:.3f}, NIR>{_fmt_thr(nir_floor)}"
            ),
        )

    # 6. 强阴影 / 阴天冠层
    if dark_veg_shadow_frac >= 0.10 and soil_frac_025 >= 0.08:
        otsu_anc = soil_anchored_otsu(ndvi_s, upper_cap=0.55)
        threshold = float(np.clip(otsu_anc + 0.02, 0.16, 0.38))
        target_pct = min(10.0, soil_frac_025 * 50.0)
        nir_floor, nir_pct = _smart_nir_floor(
            nir_s, ndvi_s > max(threshold, 0.35), ndvi_s < 0.22,
            target_pct, veg_guard_pct=10.0,
        )
        return SceneDiagnosis(
            scene_key=SCENE_STRONG_SHADOW,
            veg_index=INDEX_NDVI,
            threshold=threshold,
            otsu_raw=otsu_raw,
            otsu_soil_anchored=otsu_anc,
            nir_pct=nir_pct,
            nir_floor=nir_floor,
            min_veg_pixels=50,
            enable_shadow_recovery=True,
            shadow_recovery_pixels=3,
            soil_frac=soil_frac_025,
            mid_veg_frac=mid_veg_frac,
            high_veg_frac=high_veg_frac,
            summary_zh=(
                f"强阴影/阴天冠层 (暗植被≈{dark_veg_shadow_frac * 100:.0f}%) → "
                f"NDVI>{threshold:.3f} + 阴影恢复, NIR>{_fmt_thr(nir_floor)}"
            ),
            summary_en=(
                f"Heavy shadow ({dark_veg_shadow_frac * 100:.0f}%) → "
                f"NDVI>{threshold:.3f} + shadow recovery, NIR>{_fmt_thr(nir_floor)}"
            ),
        )

    # 7. 常规双峰农田（兜底）
    otsu_anc = soil_anchored_otsu(ndvi_s, upper_cap=0.58)
    threshold = float(np.clip(otsu_anc + 0.04, 0.16, 0.42))
    target_pct = min(15.0, soil_frac_025 * 70.0)
    nir_floor, nir_pct = _smart_nir_floor(
        nir_s, ndvi_s > max(threshold, 0.32), ndvi_s < 0.22,
        target_pct, veg_guard_pct=15.0,
    )
    return SceneDiagnosis(
        scene_key=SCENE_GENERAL,
        veg_index=INDEX_NDVI,
        threshold=threshold,
        otsu_raw=otsu_raw,
        otsu_soil_anchored=otsu_anc,
        nir_pct=nir_pct,
        nir_floor=nir_floor,
        min_veg_pixels=60,
        soil_frac=soil_frac_025,
        mid_veg_frac=mid_veg_frac,
        high_veg_frac=high_veg_frac,
        summary_zh=(
            f"常规双峰农田 (裸土≈{soil_frac_025 * 100:.0f}%) → "
            f"NDVI>{threshold:.3f}, NIR>{_fmt_thr(nir_floor)}"
        ),
        summary_en=(
            f"General bimodal (soil≈{soil_frac_025 * 100:.0f}%) → "
            f"NDVI>{threshold:.3f}, NIR>{_fmt_thr(nir_floor)}"
        ),
    )
