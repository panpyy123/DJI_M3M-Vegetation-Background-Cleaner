import numpy as np
import rasterio
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import os
import cv2
import time
import sys
import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed


# =============================================================================
#                         用户设置区（先修改这里）
# =============================================================================
# 输入目录：存放原始 .tif/.tiff 文件的文件夹
INPUT_DIR = r"C:\Users\panyanyu\Desktop\24\boqifei"

# 输出目录：处理结果保存位置
# 留空 "" 时，自动保存到 <输入目录>\tif_clean
OUTPUT_DIR = r""

# 是否在计算 NDVI 前自动配准 Red → NIR（用于减轻绿色/紫色彩边）
ENABLE_BAND_REGISTRATION = False

# 允许自动修正的最大波段偏移（像素）；超过该值会自动放弃配准
MAX_SHIFT_PIXELS = 8.0

# 是否恢复与正常植被相邻的阴影叶片；清除绿色污染时建议关闭
ENABLE_SHADOW_RECOVERY = False

# 阴影恢复最大扩展距离（像素）；建议 2~5，过大会带入土壤
SHADOW_RECOVERY_PIXELS = 3

# 是否清除 Green 波段异常占优的绿色彩边/阴影污染
ENABLE_GREEN_ARTIFACT_REMOVAL = False

# 强力清除阈值：越小删除越彻底；建议 0.02~0.10
GREEN_EXCESS_THRESHOLD = 0.02

# 对绿色异常区域向外扩张的像素数，确保边缘也被清除
GREEN_MASK_DILATION = 3

# 主掩膜严格使用 tif_file111.py：NDVI Otsu + 固定 NIR 百分位
USE_TIF_FILE111_METHOD = True
# =============================================================================


def _validate_params(ndvi_margin, nir_pct, min_veg_pixels):
    """Validate public parameters early and return normalized values."""
    if not np.isfinite(ndvi_margin) or not -0.2 <= ndvi_margin <= 0.5:
        raise ValueError("ndvi_margin 必须是 -0.2~0.5 之间的有限数值")
    if not np.isfinite(nir_pct) or not 0 <= nir_pct <= 50:
        raise ValueError("nir_pct 必须是 0~50 之间的有限数值")
    if isinstance(min_veg_pixels, bool) or int(min_veg_pixels) != min_veg_pixels:
        raise ValueError("min_veg_pixels 必须是整数")
    if not 0 <= int(min_veg_pixels) <= 10_000_000:
        raise ValueError("min_veg_pixels 必须在 0~10000000 之间")
    return float(ndvi_margin), float(nir_pct), int(min_veg_pixels)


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


def _register_red_to_nir(red, nir, red_valid, nir_valid, max_shift):
    """用梯度 ECC 估计 Red→NIR 平移；失败时安全返回原数据。"""
    info = {"applied": False, "dx": 0.0, "dy": 0.0, "score": None,
            "reason": "disabled"}
    if not ENABLE_BAND_REGISTRATION:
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


def _recover_shadow_vegetation(mask, ndvi, valid, threshold, distance):
    """恢复靠近高置信度植被的低 NDVI 阴影，限制扩张以避免吞入土壤。"""
    if not ENABLE_SHADOW_RECOVERY or distance <= 0 or not mask.any():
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


def _detect_green_artifacts(green, red, nir, valid, threshold, dilation):
    """检测 Green 异常独占像素，用于删除多光谱错位产生的绿色污染。"""
    if not ENABLE_GREEN_ARTIFACT_REMOVAL:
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


def remove_ground(input_path, output_folder,
                  ndvi_margin=0.05,
                  nir_pct=15,
                  min_veg_pixels=50,
                  save_visuals=True):
    """
    去除地面（土壤），保留光照良好的植被区域。

    方法：
    1. NDVI Otsu 自适应阈值 + 安全余量 → 排除土壤
    2. NIR 下限过滤 → 排除暗色湿土/阴影中的假阳性
    3. 形态学清理 + 碎片去除
    4. 正确处理输入 nodata 值

    波段映射（M3M正射镶嵌图）：
    Band 1: Green | Band 2: Red | Band 3: RedEdge | Band 4: NIR | Band 5: Alpha
    """
    ndvi_margin, nir_pct, min_veg_pixels = _validate_params(
        ndvi_margin, nir_pct, min_veg_pixels
    )
    os.makedirs(output_folder, exist_ok=True)

    filename = os.path.splitext(os.path.basename(input_path))[0]
    output_path = os.path.join(output_folder, f"{filename}_cleaned.tif")

    t0 = time.time()
    print(f"  [{filename}] reading...")

    with rasterio.open(input_path) as src:
        out_profile = src.profile.copy()
        band_count = src.count
        out_dtype = src.profile['dtype']  # 匹配输入位深，uint8 入 → uint8 出

        # masked=True: nodata 像素会被 mask 掉，避免参与计算
        img_masked = src.read(masked=True)
        img = img_masked.filled(0).astype(np.float32)
        del img_masked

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
        red, red_valid, registration = _register_red_to_nir(
            red, nir, red_valid, nir_valid, MAX_SHIFT_PIXELS
        )
        if registration["applied"]:
            print(f"    band registration: Red→NIR dx={registration['dx']:.2f}, "
                  f"dy={registration['dy']:.2f}, score={registration['score']:.3f}")
        elif ENABLE_BAND_REGISTRATION:
            print(f"    band registration: skipped ({registration['reason']})")

        valid_mask = red_valid & nir_valid
        valid_mask &= np.isfinite(red) & np.isfinite(nir)
        green_valid = src.read_masks(1) > 0
        artifact_valid = (green_valid & (src.read_masks(2) > 0) & nir_valid
                          & np.isfinite(green) & np.isfinite(red_original)
                          & np.isfinite(nir))
        green_artifacts = _detect_green_artifacts(
            green, red_original, nir, artifact_valid,
            GREEN_EXCESS_THRESHOLD, GREEN_MASK_DILATION
        )

        # ===== NDVI + Otsu 自适应阈值 =====
        denom = nir + red + 1e-8
        with np.errstate(invalid='ignore', divide='ignore'):
            ndvi = (nir - red) / denom
        ndvi = np.clip(ndvi, -1, 1)

        if USE_TIF_FILE111_METHOD:
            veg_mask, mask_info = _tif_file111_vegetation_mask(
                ndvi, nir, valid_mask, ndvi_margin, nir_pct
            )
        else:
            veg_mask, mask_info = _adaptive_vegetation_mask(
                ndvi, nir, valid_mask, ndvi_margin, nir_pct
            )
        ndvi_thresh = mask_info["threshold"]
        ndvi[~valid_mask] = np.nan
        mode = mask_info.get("method", (
            "high-canopy protection" if mask_info["high_canopy"] else "standard"
        ))
        nir_text = (f">{mask_info['nir_floor']:.0f}"
                    if mask_info["nir_floor"] is not None else "skip")
        print(f"    NDVI Otsu={mask_info['otsu']:.3f}, "
              f"threshold={ndvi_thresh:.3f} ({mode}), NIR={nir_text}")

        veg_mask, recovered_pixels = _recover_shadow_vegetation(
            veg_mask, ndvi, valid_mask, ndvi_thresh, SHADOW_RECOVERY_PIXELS
        )
        if ENABLE_SHADOW_RECOVERY:
            recovered_pct = recovered_pixels / max(1, valid_mask.sum()) * 100
            print(f"    shadow recovery: {recovered_pixels} px "
                  f"({recovered_pct:.2f}% of valid area)")

        # ===== 形态学清理 =====
        print(f"    morphology...")
        kernel = np.ones((3, 3), np.uint8)
        veg_mask = cv2.morphologyEx(veg_mask, cv2.MORPH_OPEN, kernel)
        veg_mask = cv2.morphologyEx(veg_mask, cv2.MORPH_CLOSE, kernel)
        # 闭运算可能跨越影像边界扩张，必须重新约束到有效区。
        veg_mask &= valid_mask.astype(np.uint8)

        # ===== 去除碎片 =====
        # 对超大影像（>100M 像素）或植被覆盖率 >40% 的情况，
        # 连通域分析极其耗时且收益极低（形态学已基本清理干净）。
        # 此时直接使用形态学结果，跳过连通域碎片过滤。
        total_px = veg_mask.size
        raw_veg_pct = veg_mask.sum() / total_px * 100
        if min_veg_pixels <= 1:
            clean = veg_mask
        elif total_px > 100_000_000 or raw_veg_pct > 40:
            print(f"    skip CC filter ({total_px/1e6:.0f}M px, "
                  f"veg={raw_veg_pct:.1f}%)")
            clean = veg_mask
        else:
            print(f"    connected components...")
            num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(
                veg_mask, connectivity=8
            )
            # 查找表一次完成，避免对每个连通域重复扫描整幅 labels。
            keep = stats[:, cv2.CC_STAT_AREA] >= min_veg_pixels
            keep[0] = False
            clean = keep[labels].astype(np.uint8)

        # 最后执行，防止形态学闭运算重新填回已识别的绿色污染区域。
        if ENABLE_GREEN_ARTIFACT_REMOVAL:
            removed_green = int((clean.astype(bool)
                                 & green_artifacts.astype(bool)).sum())
            clean[green_artifacts.astype(bool)] = 0
            removed_pct = removed_green / max(1, valid_mask.sum()) * 100
            print(f"    green artifact removal: {removed_green} px "
                  f"({removed_pct:.2f}% of valid area)")

        # ===== 保存结果（位深匹配输入）=====
        print(f"    saving...")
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

    elapsed = time.time() - t0
    veg_pct = clean.sum() / clean.size * 100
    nir_info = (f"NIR>{mask_info['nir_floor']:.0f}"
                if mask_info["nir_floor"] is not None else "NIR=skip")
    print(f"  [{filename}] done in {elapsed:.0f}s | veg: {veg_pct:.1f}% | "
          f"NDVI>{ndvi_thresh:.3f} & {nir_info}")

    # ===== 可视化 =====
    if save_visuals:
        view_band_idx = 3 if band_count >= 4 else band_count - 1
        _save_visuals(filename, output_folder, ndvi, clean,
                      result[view_band_idx], ndvi_thresh)

    return output_path


def _save_visuals(filename, output_folder, ndvi, clean, view_data, ndvi_thresh=None):
    """生成预览图和概览图（统一的绘图入口）"""
    if np.any(view_data > 0):
        v_min, v_max = np.percentile(view_data[view_data > 0], [2, 98])
    else:
        v_min, v_max = 0, 1
    view_scaled = np.clip(
        (view_data - v_min) / (v_max - v_min + 1e-8) * 255, 0, 255
    ).astype(np.uint8)

    plt.imsave(
        os.path.join(output_folder, f"{filename}_preview.png"),
        view_scaled, cmap='gray'
    )

    fig, axes = plt.subplots(1, 3, figsize=(15, 5))
    axes[0].imshow(ndvi, cmap='RdYlGn', vmin=-1, vmax=1)
    axes[0].set_title("NDVI")
    axes[1].imshow(clean, cmap='gray')
    mask_title = (f"Ground Mask (NDVI>{ndvi_thresh:.3f})"
                  if ndvi_thresh is not None else "Ground Mask")
    axes[1].set_title(mask_title)
    axes[2].imshow(view_scaled, cmap='gray')
    axes[2].set_title("Result (NIR)")
    for ax in axes:
        ax.axis('off')
    plt.tight_layout()
    plt.savefig(os.path.join(output_folder, f"{filename}_overview.png"), dpi=150)
    plt.close(fig)


def generate_preview_from_cleaned(cleaned_path, input_path, output_folder):
    """
    在主进程中运行：只读取必要波段，生成预览图和概览图。
    避免了 worker 进程中使用 matplotlib 的问题。
    """
    filename = os.path.splitext(os.path.basename(cleaned_path))[0]
    if filename.lower().endswith('_cleaned'):
        filename = filename[:-len('_cleaned')]

    # 只读取 NIR 波段（rasterio 1-indexed）
    with rasterio.open(cleaned_path) as src_clean:
        band_count = src_clean.count
        view_band_idx = 4 if band_count >= 4 else band_count
        view_data = src_clean.read(view_band_idx, masked=True) \
                           .filled(0).astype(np.float32).squeeze()
        clean = (src_clean.dataset_mask() > 0).astype(np.uint8)

    # 只读取 Red 和 NIR 波段用于 NDVI 计算
    with rasterio.open(input_path) as src_orig:
        orig_band_count = src_orig.count
        if orig_band_count >= 4:
            red_ma = src_orig.read(2, masked=True)
            nir_ma = src_orig.read(4, masked=True)
        else:
            red_ma = src_orig.read(1, masked=True)
            nir_ma = src_orig.read(orig_band_count, masked=True)

    invalid = np.ma.getmaskarray(red_ma) | np.ma.getmaskarray(nir_ma)
    red = red_ma.filled(0).astype(np.float32).squeeze()
    nir = nir_ma.filled(0).astype(np.float32).squeeze()

    with np.errstate(invalid='ignore', divide='ignore'):
        ndvi = (nir - red) / (nir + red + 1e-8)
    ndvi = np.clip(ndvi, -1, 1)
    ndvi[invalid] = np.nan

    _save_visuals(filename, output_folder, ndvi, clean, view_data)
    print(f"  [{filename}] previews generated")


def process_one(args):
    input_path, output_folder, ndvi_margin, nir_pct, min_veg_pixels = args
    filename = os.path.splitext(os.path.basename(input_path))[0]
    try:
        path = remove_ground(
            input_path, output_folder,
            ndvi_margin=ndvi_margin,
            nir_pct=nir_pct,
            min_veg_pixels=min_veg_pixels,
            save_visuals=False,
        )
        return {"file": filename, "path": path, "error": None}
    except Exception:
        import traceback
        return {"file": filename, "path": None, "error": traceback.format_exc()}


def _progress_bar(done, total, start_time, label=""):
    bar_len = 30
    filled = int(bar_len * done / total) if total > 0 else bar_len
    bar = "#" * filled + "-" * (bar_len - filled)
    elapsed = time.time() - start_time
    eta = (elapsed / done * (total - done)) if done > 0 else 0
    sys.stdout.write(f"\r  [{bar}] {done}/{total} | {elapsed:.0f}s | ETA {eta:.0f}s {label}")
    sys.stdout.flush()


def _build_parser():
    parser = argparse.ArgumentParser(
        description="M3M 多光谱 TIF 地面去除（Band2=Red, Band4=NIR）"
    )
    parser.add_argument(
        "input", nargs="?", default=INPUT_DIR,
        help="包含 TIF 文件的输入目录；默认读取文件顶部的 INPUT_DIR"
    )
    parser.add_argument(
        "-o", "--output", default=OUTPUT_DIR,
        help="输出目录；默认读取文件顶部的 OUTPUT_DIR，留空则为 <input>/tif_clean"
    )
    parser.add_argument("--ndvi-margin", type=float, default=0.05,
                        help="Otsu 阈值安全余量，默认 0.05")
    parser.add_argument("--nir-percentile", type=float, default=15,
                        help="暗尾存在时使用的 NIR 百分位，默认 15")
    parser.add_argument("--min-pixels", type=int, default=50,
                        help="最小植被连通域像素数，默认 50；0 表示关闭")
    parser.add_argument("-j", "--workers", type=int, default=1,
                        help="并行进程数，默认 1；大影像建议保持 1")
    parser.add_argument("--no-preview", action="store_true",
                        help="不生成 PNG 预览和概览图")
    return parser


def main(argv=None):
    args = _build_parser().parse_args(argv)
    input_dir = os.path.abspath(os.path.expanduser(args.input))
    output_dir = os.path.abspath(os.path.expanduser(
        args.output or os.path.join(input_dir, "tif_clean")
    ))

    if not os.path.isdir(input_dir):
        raise SystemExit(f"输入目录不存在: {input_dir}")
    try:
        _validate_params(args.ndvi_margin, args.nir_percentile, args.min_pixels)
    except ValueError as exc:
        raise SystemExit(f"参数错误: {exc}") from exc
    if not 1 <= args.workers <= 32:
        raise SystemExit("参数错误: workers 必须在 1~32 之间")

    os.makedirs(output_dir, exist_ok=True)
    tif_files = sorted(
        os.path.join(input_dir, name)
        for name in os.listdir(input_dir)
        if name.lower().endswith((".tif", ".tiff"))
        and "_cleaned" not in name.lower()
        and os.path.isfile(os.path.join(input_dir, name))
    )
    if not tif_files:
        raise SystemExit(f"未找到 TIF 文件: {input_dir}")

    total = len(tif_files)
    n_workers = min(args.workers, total)
    print(f"Found {total} TIF files, {n_workers} workers")
    print(f"Input : {input_dir}")
    print(f"Output: {output_dir}\n")

    tasks = [
        (path, output_dir, args.ndvi_margin,
         args.nir_percentile, args.min_pixels)
        for path in tif_files
    ]
    t_start = time.time()
    success_results = []
    failed = 0
    with ProcessPoolExecutor(max_workers=n_workers) as executor:
        futures = {executor.submit(process_one, task): task[0] for task in tasks}
        for completed, future in enumerate(as_completed(futures), 1):
            result = future.result()
            if result["error"]:
                failed += 1
                _progress_bar(completed, total, t_start,
                              f"FAIL {result['file']}")
                sys.stdout.write(f"\n  Error:\n{result['error']}\n")
            else:
                _progress_bar(completed, total, t_start, result["file"])
                success_results.append(result)
            sys.stdout.flush()

    print(f"\n\nProcessing done! success={len(success_results)}, "
          f"failed={failed}, total={time.time() - t_start:.0f}s")

    if success_results and not args.no_preview:
        print("\nGenerating preview images...")
        input_by_stem = {
            os.path.splitext(os.path.basename(path))[0]: path for path in tif_files
        }
        for result in success_results:
            try:
                generate_preview_from_cleaned(
                    result["path"], input_by_stem[result["file"]], output_dir
                )
            except Exception as exc:
                print(f"  [{result['file']}] preview FAILED: {exc}")
        print("All previews done!")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
