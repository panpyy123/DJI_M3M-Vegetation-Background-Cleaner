"""预览图与概览图生成（PNG，支持 5 种植被指数与大影像/高光谱降采样）。

优化要点：
- 使用 rasterio out_shape 降采样读取（长边默认上限 1600px），耗内存极低
- 完全基于 NumPy + Pillow（无 matplotlib 全局状态），100% 线程安全
"""
from __future__ import annotations

import os
from typing import Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw
import rasterio
from rasterio.enums import Resampling

from .core.processing import compute_veg_index
from .params import (
    INDEX_EXG, INDEX_GNDVI, INDEX_NDRE, INDEX_NDVI, INDEX_OSAVI,
)

__all__ = [
    "save_visuals",
    "generate_preview_from_cleaned",
    "render_overview_image",
]

# 256 级 RdYlGn 伪彩色查找表
_RDYLGN_STOPS = (
    (0.00, (165, 0, 38)),
    (0.15, (215, 48, 39)),
    (0.30, (244, 109, 67)),
    (0.42, (253, 174, 97)),
    (0.50, (255, 255, 191)),
    (0.62, (166, 217, 106)),
    (0.76, (102, 189, 99)),
    (0.90, (26, 152, 80)),
    (1.00, (0, 104, 55)),
)


def _build_rdylgn_lut() -> np.ndarray:
    lut = np.zeros((256, 3), dtype=np.uint8)
    stops = [int(round(pos * 255)) for pos, _ in _RDYLGN_STOPS]
    colors = [np.array(rgb, dtype=np.float32) for _, rgb in _RDYLGN_STOPS]
    for i in range(len(stops) - 1):
        s0, s1 = stops[i], stops[i + 1]
        c0, c1 = colors[i], colors[i + 1]
        span = max(1, s1 - s0)
        for v in range(s0, s1 + 1):
            t = (v - s0) / span
            lut[v] = np.clip(np.round(c0 * (1.0 - t) + c1 * t), 0, 255).astype(np.uint8)
    return lut


_RDYLGN_LUT = _build_rdylgn_lut()


def _scale_gray(view_data: np.ndarray) -> np.ndarray:
    pos = view_data[np.isfinite(view_data) & (view_data > 0)]
    if pos.size > 0:
        v_min, v_max = np.percentile(pos, [2, 98])
    else:
        v_min, v_max = 0.0, 1.0
    return np.clip(
        (np.nan_to_num(view_data, nan=0.0) - v_min) / (v_max - v_min + 1e-8) * 255.0,
        0, 255,
    ).astype(np.uint8)


def _index_to_rgb(index_map: np.ndarray) -> np.ndarray:
    invalid = ~np.isfinite(index_map)
    idx = np.clip(
        np.round((np.nan_to_num(index_map, nan=0.0) + 1.0) * 127.5), 0, 255
    ).astype(np.uint8)
    rgb = _RDYLGN_LUT[idx]
    if invalid.any():
        rgb[invalid] = (242, 244, 247)
    return rgb


def _fit_panel(img: Image.Image, target_w: int, target_h: int) -> Image.Image:
    if img.width == target_w and img.height == target_h:
        return img
    return img.resize((target_w, target_h), Image.Resampling.BILINEAR)


def render_overview_image(
    index_map: np.ndarray,
    clean: np.ndarray,
    view_data: np.ndarray,
    ndvi_thresh: Optional[float] = None,
    max_panel_dim: int = 720,
    index_name: str = INDEX_NDVI,
    transparent_background: bool = True,
) -> Tuple[Image.Image, Image.Image]:
    """渲染 (透明背景预览 PIL.Image, 三栏概览 PIL.Image)，纯内存、线程安全。"""
    view_scaled = _scale_gray(view_data)
    mask_u8 = (clean.astype(bool)).astype(np.uint8) * 255
    if transparent_background:
        rgba = np.stack([view_scaled, view_scaled, view_scaled, mask_u8], axis=-1)
        preview_img = Image.fromarray(rgba, mode="RGBA")
    else:
        preview_img = Image.fromarray(view_scaled, mode="L")

    h, w = view_scaled.shape
    scale = min(1.0, float(max_panel_dim) / max(1, h, w))
    pw = max(64, int(round(w * scale)))
    ph = max(64, int(round(h * scale)))

    idx_img = _fit_panel(Image.fromarray(_index_to_rgb(index_map), mode="RGB"), pw, ph)
    mask_img = _fit_panel(Image.fromarray(mask_u8, mode="L").convert("RGB"), pw, ph)
    res_img = _fit_panel(Image.fromarray(view_scaled, mode="L").convert("RGB"), pw, ph)

    pad = 16
    title_h = 34
    canvas_w = pw * 3 + pad * 4
    canvas_h = ph + title_h + pad * 2
    canvas = Image.new("RGB", (canvas_w, canvas_h), (255, 255, 255))
    draw = ImageDraw.Draw(canvas)

    idx_label = (index_name or INDEX_NDVI).upper()
    mask_title = (
        f"Vegetation Mask ({idx_label} > {ndvi_thresh:.3f})"
        if ndvi_thresh is not None else "Vegetation Mask"
    )
    res_title = "Result (RGB Gray)" if index_name == INDEX_EXG else "Result (NIR)"
    panels = [
        (f"{idx_label} (-1 .. +1)", idx_img),
        (mask_title, mask_img),
        (res_title, res_img),
    ]
    for i, (title, pimg) in enumerate(panels):
        x = pad + i * (pw + pad)
        y = pad + title_h
        canvas.paste(pimg, (x, y))
        draw.rectangle([x - 1, y - 1, x + pw, y + ph], outline=(210, 216, 224), width=1)
        bbox = draw.textbbox((0, 0), title)
        tw = bbox[2] - bbox[0]
        tx = x + max(0, (pw - tw) // 2)
        draw.text((tx, pad + 8), title, fill=(38, 46, 56))

    return preview_img, canvas


def save_visuals(
    filename: str,
    output_folder: str,
    index_map: np.ndarray,
    clean: np.ndarray,
    view_data: np.ndarray,
    ndvi_thresh: Optional[float] = None,
    index_name: str = INDEX_NDVI,
    transparent_background: bool = True,
) -> Tuple[str, str]:
    """生成并保存预览图（支持透明背景 RGBA）和三栏概览图。"""
    os.makedirs(output_folder, exist_ok=True)
    preview_img, overview_img = render_overview_image(
        index_map, clean, view_data,
        ndvi_thresh=ndvi_thresh, index_name=index_name,
        transparent_background=transparent_background,
    )
    preview_path = os.path.join(output_folder, f"{filename}_preview.png")
    overview_path = os.path.join(output_folder, f"{filename}_overview.png")
    preview_img.save(preview_path, format="PNG", optimize=True)
    overview_img.save(overview_path, format="PNG", optimize=True)
    return preview_path, overview_path


def generate_preview_from_cleaned(
    cleaned_path: str,
    input_path: str,
    output_folder: str,
    red_band: int = 2,
    nir_band: int = 4,
    green_band: int = 1,
    rededge_band: int = 3,
    blue_band: int = 0,
    veg_index: str = INDEX_NDVI,
    max_dim: int = 1600,
    ndvi_thresh: Optional[float] = None,
    transparent_background: bool = True,
) -> Tuple[str, str]:
    """降采样读取必要波段并生成预览图与概览图（兼容多/高光谱与 RGB）。"""
    filename = os.path.splitext(os.path.basename(cleaned_path))[0]
    if filename.lower().endswith("_cleaned"):
        filename = filename[:-len("_cleaned")]

    with rasterio.open(cleaned_path) as src_clean:
        band_count = src_clean.count
        scale = min(1.0, float(max_dim) / max(1, src_clean.height, src_clean.width))
        out_h = max(16, int(round(src_clean.height * scale)))
        out_w = max(16, int(round(src_clean.width * scale)))

        if veg_index == INDEX_EXG and band_count >= max(red_band, green_band, blue_band, 1):
            r_c = src_clean.read(red_band, out_shape=(out_h, out_w),
                                 resampling=Resampling.bilinear, masked=True).filled(0).astype(np.float32)
            g_c = src_clean.read(green_band, out_shape=(out_h, out_w),
                                 resampling=Resampling.bilinear, masked=True).filled(0).astype(np.float32)
            b_c = src_clean.read(blue_band, out_shape=(out_h, out_w),
                                 resampling=Resampling.bilinear, masked=True).filled(0).astype(np.float32)
            view_data = np.float32(0.299) * r_c + np.float32(0.587) * g_c + np.float32(0.114) * b_c
        else:
            view_band_idx = nir_band if 1 <= nir_band <= band_count else band_count
            view_data = src_clean.read(
                view_band_idx, out_shape=(out_h, out_w),
                resampling=Resampling.bilinear, masked=True,
            ).filled(0).astype(np.float32)

        clean_mask = src_clean.dataset_mask(
            out_shape=(out_h, out_w),
            resampling=Resampling.nearest,
        )
        clean = (clean_mask > 0).astype(np.uint8)

    with rasterio.open(input_path) as src_orig:
        orig_count = src_orig.count

        def _read_ma(idx_num: int, fallback: int):
            b = idx_num if 1 <= idx_num <= orig_count else fallback
            return src_orig.read(
                b, out_shape=(out_h, out_w),
                resampling=Resampling.bilinear, masked=True,
            )

        kwargs = {}
        invalid = np.zeros((out_h, out_w), dtype=bool)
        if veg_index in (INDEX_NDVI, INDEX_OSAVI):
            rm = _read_ma(red_band, 1)
            nm = _read_ma(nir_band, orig_count)
            invalid = np.ma.getmaskarray(rm) | np.ma.getmaskarray(nm)
            kwargs["red"] = rm.filled(0).astype(np.float32)
            kwargs["nir"] = nm.filled(0).astype(np.float32)
        elif veg_index == INDEX_NDRE:
            rem = _read_ma(rededge_band, min(3, orig_count))
            nm = _read_ma(nir_band, orig_count)
            invalid = np.ma.getmaskarray(rem) | np.ma.getmaskarray(nm)
            kwargs["rededge"] = rem.filled(0).astype(np.float32)
            kwargs["nir"] = nm.filled(0).astype(np.float32)
        elif veg_index == INDEX_GNDVI:
            gm = _read_ma(green_band, 1)
            nm = _read_ma(nir_band, orig_count)
            invalid = np.ma.getmaskarray(gm) | np.ma.getmaskarray(nm)
            kwargs["green"] = gm.filled(0).astype(np.float32)
            kwargs["nir"] = nm.filled(0).astype(np.float32)
        elif veg_index == INDEX_EXG:
            rm = _read_ma(red_band, 1)
            gm = _read_ma(green_band, min(2, orig_count))
            bm = _read_ma(blue_band, min(3, orig_count))
            invalid = np.ma.getmaskarray(rm) | np.ma.getmaskarray(gm) | np.ma.getmaskarray(bm)
            kwargs["red"] = rm.filled(0).astype(np.float32)
            kwargs["green"] = gm.filled(0).astype(np.float32)
            kwargs["blue"] = bm.filled(0).astype(np.float32)

    index_map = compute_veg_index(veg_index, valid_mask=~invalid, **kwargs)
    index_map[invalid] = np.nan

    return save_visuals(
        filename, output_folder, index_map, clean, view_data,
        ndvi_thresh=ndvi_thresh, index_name=veg_index,
        transparent_background=transparent_background,
    )
