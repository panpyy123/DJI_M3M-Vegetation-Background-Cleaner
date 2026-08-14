"""预览图与概览图生成（PNG）。

注意：matplotlib 必须在 import pyplot 之前固定为 Agg 后端，
避免与 GUI 后端冲突；批量模式下在主进程/主线程调用。
"""
from __future__ import annotations

import os

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
import rasterio

__all__ = ["save_visuals", "generate_preview_from_cleaned"]


def save_visuals(filename, output_folder, ndvi, clean, view_data,
                 ndvi_thresh=None):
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
    plt.savefig(os.path.join(output_folder, f"{filename}_overview.png"),
                dpi=150)
    plt.close(fig)

    return (os.path.join(output_folder, f"{filename}_preview.png"),
            os.path.join(output_folder, f"{filename}_overview.png"))


def generate_preview_from_cleaned(cleaned_path, input_path, output_folder):
    """
    只读取必要波段，生成预览图和概览图。
    避免在 worker 进程中使用 matplotlib。
    返回 (preview_path, overview_path)。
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

    paths = save_visuals(filename, output_folder, ndvi, clean, view_data)
    return paths
