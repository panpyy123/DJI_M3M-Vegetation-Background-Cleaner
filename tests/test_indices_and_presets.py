"""多种植被分割指数（NDVI/OSAVI/NDRE/GNDVI/ExG）与 9 种新手场景预设测试。"""
import os

import numpy as np
import pytest
import rasterio

from tifclean.core.processing import quick_trial, remove_ground
from tifclean.params import (
    INDEX_EXG, INDEX_GNDVI, INDEX_NDRE, INDEX_NDVI, INDEX_OSAVI,
    ProcessingParams,
)
from tifclean.presets import BUILTIN_SCENARIOS, SCENARIO_ORDER, apply_scenario
from tifclean.preview import generate_preview_from_cleaned


def _make_5band_ms(path: str):
    """构造 5 波段多光谱（Blue/Green/Red/RedEdge/NIR）：左半土壤，右半植被。"""
    h, w = 80, 100
    profile = {
        "driver": "GTiff", "height": h, "width": w, "count": 5,
        "dtype": "uint16", "nodata": 0,
        "transform": rasterio.transform.from_origin(0, h, 1, 1),
        "crs": "EPSG:32650",
    }
    rng = np.random.default_rng(12)
    # 土壤（左半）：R/G/B 偏高且接近，NIR 低
    soil_b = rng.integers(2400, 2700, (h, 50), dtype=np.uint16)
    soil_g = rng.integers(2600, 2900, (h, 50), dtype=np.uint16)
    soil_r = rng.integers(2900, 3200, (h, 50), dtype=np.uint16)
    soil_re = rng.integers(2500, 2800, (h, 50), dtype=np.uint16)
    soil_n = rng.integers(1400, 1700, (h, 50), dtype=np.uint16)
    # 植被（右半）：G 相对高、R/B 吸收低、RedEdge 中等、NIR 极高
    veg_b = rng.integers(500, 700, (h, 50), dtype=np.uint16)
    veg_g = rng.integers(1800, 2100, (h, 50), dtype=np.uint16)
    veg_r = rng.integers(700, 950, (h, 50), dtype=np.uint16)
    veg_re = rng.integers(1600, 1900, (h, 50), dtype=np.uint16)
    veg_n = rng.integers(4500, 5000, (h, 50), dtype=np.uint16)

    with rasterio.open(path, "w", **profile) as dst:
        dst.write(np.hstack([soil_b, veg_b]), 1)
        dst.write(np.hstack([soil_g, veg_g]), 2)
        dst.write(np.hstack([soil_r, veg_r]), 3)
        dst.write(np.hstack([soil_re, veg_re]), 4)
        dst.write(np.hstack([soil_n, veg_n]), 5)
    return path


def _make_3band_rgb(path: str):
    """构造 3 波段普通 RGB 无人机影像（R/G/B）：左半棕色土壤，右半绿色植被。"""
    h, w = 80, 100
    profile = {
        "driver": "GTiff", "height": h, "width": w, "count": 3,
        "dtype": "uint8", "nodata": 0,
        "transform": rasterio.transform.from_origin(0, h, 1, 1),
        "crs": "EPSG:32650",
    }
    rng = np.random.default_rng(99)
    soil_r = rng.integers(150, 180, (h, 50), dtype=np.uint8)
    soil_g = rng.integers(115, 135, (h, 50), dtype=np.uint8)
    soil_b = rng.integers(85, 105, (h, 50), dtype=np.uint8)

    veg_r = rng.integers(45, 70, (h, 50), dtype=np.uint8)
    veg_g = rng.integers(140, 185, (h, 50), dtype=np.uint8)
    veg_b = rng.integers(40, 65, (h, 50), dtype=np.uint8)

    with rasterio.open(path, "w", **profile) as dst:
        dst.write(np.hstack([soil_r, veg_r]), 1)
        dst.write(np.hstack([soil_g, veg_g]), 2)
        dst.write(np.hstack([soil_b, veg_b]), 3)
    return path


@pytest.mark.parametrize("veg_index", [
    INDEX_NDVI, INDEX_OSAVI, INDEX_NDRE, INDEX_GNDVI, INDEX_EXG,
])
def test_all_five_indices_on_5band_multispectral(tmp_path, veg_index):
    src = _make_5band_ms(str(tmp_path / f"ms_{veg_index}.tif"))
    params = ProcessingParams(veg_index=veg_index)
    params.apply_sensor_preset("micasense_rededge")
    params.veg_index = veg_index
    stats = {}
    out_dir = str(tmp_path / f"out_{veg_index}")
    out = remove_ground(src, out_dir, params=params, stats_out=stats)
    assert os.path.isfile(out)
    assert stats["veg_index"] == veg_index
    assert 40.0 <= stats["veg_pct"] <= 60.0

    with rasterio.open(out) as dst:
        mask = dst.dataset_mask()
        assert mask[:, 50:].mean() > 210
        assert mask[:, :50].mean() < 30

    prev, over = generate_preview_from_cleaned(
        out, src, out_dir,
        red_band=params.red_band, nir_band=params.nir_band,
        green_band=params.green_band, rededge_band=params.rededge_band,
        blue_band=params.blue_band, veg_index=veg_index,
        ndvi_thresh=stats["ndvi_threshold"],
    )
    assert os.path.isfile(prev) and os.path.isfile(over)


def test_rgb_3band_drone_with_generic_rgb_sensor(tmp_path):
    src = _make_3band_rgb(str(tmp_path / "rgb_drone.tif"))
    params = ProcessingParams()
    params.apply_sensor_preset("generic_rgb")
    # 即使再切换任意照片状态场景，普通 RGB 机型仍自动保持 ExG 与 nir_pct=0
    params = apply_scenario(params, "strong_shadow")
    assert params.sensor_preset == "generic_rgb"
    assert params.veg_index == INDEX_EXG
    assert params.nir_pct == 0.0
    assert params.enable_shadow_recovery is True

    stats = {}
    out_dir = str(tmp_path / "out_rgb")
    out = remove_ground(src, out_dir, params=params, stats_out=stats)
    assert os.path.isfile(out)
    assert stats["nir_floor"] is None
    assert 40.0 <= stats["veg_pct"] <= 60.0

    idx_map, clean, view_res, tstats = quick_trial(src, params, max_dim=100)
    assert idx_map.shape == (80, 100)
    assert 40.0 <= tstats["veg_pct"] <= 60.0


def test_all_builtin_scenarios_valid_and_preserve_sensor():
    assert len(SCENARIO_ORDER) == 10
    assert SCENARIO_ORDER[0] == "auto"
    assert "mature_row_crop" in BUILTIN_SCENARIOS
    assert apply_scenario(ProcessingParams(), "mature_row_crop").enable_canopy_structure_filter is True
    assert "strict_clean" in BUILTIN_SCENARIOS
    assert "hyperspectral_x20p" not in BUILTIN_SCENARIOS
    assert "rgb_drone" not in BUILTIN_SCENARIOS
    # 用户已选 X20P，切换“智能场景识别”或“苗期”不应冲掉 X20P 的 164 波段配置
    x20p = ProcessingParams()
    x20p.apply_sensor_preset("cubert_x20p")
    auto_p = apply_scenario(x20p, "auto")
    auto_p.validate()
    assert auto_p.auto_scene is True
    assert auto_p.sensor_preset == "cubert_x20p"
    assert auto_p.red_band == 81 and auto_p.nir_band == 114
    seedling = apply_scenario(x20p, "seedling")
    seedling.validate()
    assert seedling.auto_scene is False
    assert seedling.sensor_preset == "cubert_x20p"
    assert seedling.red_band == 81 and seedling.nir_band == 114
    assert seedling.veg_index == INDEX_OSAVI

    # 若当前传感器无 RedEdge（如 Sentinel-2 4-band），选 dense_canopy 应安全回退 NDVI
    s2 = ProcessingParams()
    s2.apply_sensor_preset("sentinel2_4b")
    assert s2.rededge_band == 0
    dense = apply_scenario(s2, "dense_canopy")
    dense.validate()
    assert dense.veg_index == INDEX_NDVI
    assert dense.use_standard_otsu is False

    # 校验所有内置场景都能通过参数校验
    for key in SCENARIO_ORDER:
        p = apply_scenario(ProcessingParams(), key)
        p.validate()
        assert key in BUILTIN_SCENARIOS


def test_cli_rgb_sensor_end_to_end(tmp_path):
    from tifclean.cli import main as cli_main
    _make_3band_rgb(str(tmp_path / "mavic_rgb.tif"))
    out_dir = str(tmp_path / "rgb_out")
    rc = cli_main([str(tmp_path), "-o", out_dir, "--sensor", "generic_rgb"])
    assert rc == 0
    cleaned = os.path.join(out_dir, "mavic_rgb_cleaned.tif")
    assert os.path.isfile(cleaned)
    assert os.path.isfile(os.path.join(out_dir, "mavic_rgb_overview.png"))
    # 3 波段 RGB 开启透明背景应写出 4 波段 RGBA（第 4 波段为 Alpha 透明通道）
    with rasterio.open(cleaned) as dst:
        assert dst.count == 4
        assert dst.colorinterp[3] == rasterio.enums.ColorInterp.alpha
        alpha = dst.read(4)
        assert alpha[:, :50].mean() < 30   # 地面透明 (0)
        assert alpha[:, 50:].mean() > 220  # 植被不透明 (255)


def test_transparent_background_sets_nodata_and_rgba_preview(tmp_path):
    """源影像 nodata=None 时，透明背景模式必须写入显式 nodata 并生成 RGBA 透明预览 PNG。"""
    from PIL import Image
    src = str(tmp_path / "no_nodata_ms.tif")
    h, w = 80, 100
    profile = {
        "driver": "GTiff", "height": h, "width": w, "count": 4,
        "dtype": "uint16", "nodata": None,
        "transform": rasterio.transform.from_origin(0, h, 1, 1),
        "crs": "EPSG:32650",
    }
    red = np.hstack([np.full((h, 50), 3000, np.uint16), np.full((h, 50), 800, np.uint16)])
    nir = np.hstack([np.full((h, 50), 1200, np.uint16), np.full((h, 50), 4200, np.uint16)])
    with rasterio.open(src, "w", **profile) as dst:
        dst.write(red, 1)
        dst.write(red, 2)
        dst.write(red, 3)
        dst.write(nir, 4)

    params = apply_scenario(ProcessingParams(transparent_background=True), "strict_clean")
    out_dir = str(tmp_path / "out_tr")
    out = remove_ground(src, out_dir, params=params)
    with rasterio.open(out) as dst:
        assert dst.count == 4
        assert dst.nodata == 0  # 显式写入 nodata=0，GIS 不再显示实心黑底

    prev, _over = generate_preview_from_cleaned(
        out, src, out_dir,
        red_band=params.red_band, nir_band=params.nir_band,
        veg_index=params.veg_index, transparent_background=True,
    )
    with Image.open(prev) as im:
        assert im.mode == "RGBA"
        alpha = np.array(im)[:, :, 3]
        assert alpha[:, :50].mean() < 30
        assert alpha[:, 50:].mean() > 220
