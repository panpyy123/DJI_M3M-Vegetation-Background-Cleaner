"""逐图自动场景识别、土壤锚定阈值、手动固定阈值与 v1.6.0 回归测试。"""
import csv
import os

import numpy as np
import pytest
import rasterio

from tifclean.batch import run_batch
from tifclean.core.processing import _fmt_nir, quick_trial, remove_ground
from tifclean.params import (
    INDEX_EXG, INDEX_GNDVI, INDEX_NDVI, INDEX_OSAVI, METHOD_AUTO_SCENE,
    METHOD_MANUAL, ProcessingParams,
)
from tifclean.performance import PERF_AUTO, resolve_tuning
from tifclean.presets import SCENARIO_AUTO, apply_scenario
from tifclean.scene_detect import (
    SCENE_FULL_CANOPY, SCENE_GENERAL, SCENE_GREEN_FRINGE,
    SCENE_MATURE_ROW_CROP, SCENE_RGB_AUTO, SCENE_SEEDLING,
    SCENE_WET_DARK_SOIL, SCENE_YELLOWING_MATURE, detect_scene,
    soil_anchored_otsu,
)


def _write_4band_tif(path: str, green, red, rededge, nir, dtype="float32", nodata=None):
    h, w = red.shape
    profile = {
        "driver": "GTiff", "height": h, "width": w, "count": 4,
        "dtype": dtype, "nodata": nodata,
        "transform": rasterio.transform.from_origin(0, h, 1, 1),
        "crs": "EPSG:32650",
    }
    with rasterio.open(path, "w", **profile) as dst:
        dst.write(green.astype(dtype), 1)
        dst.write(red.astype(dtype), 2)
        dst.write(rededge.astype(dtype), 3)
        dst.write(nir.astype(dtype), 4)
    return path


def test_soil_anchored_otsu_ignores_high_ndvi_forest():
    rng = np.random.default_rng(1)
    soil = rng.uniform(0.08, 0.16, 1200)
    yellow_crop = rng.uniform(0.28, 0.42, 6800)
    forest = rng.uniform(0.75, 0.88, 2000)
    vals = np.concatenate([soil, yellow_crop, forest]).astype(np.float32)

    thr = soil_anchored_otsu(vals, upper_cap=0.45)
    assert 0.16 <= thr <= 0.30


def test_full_canopy_preserves_crop_plots(tmp_path):
    """复现 20240912 浮点反射率影像：全覆盖闭冠 + 周边高 NDVI 树林 + 3% 裸隙。"""
    rng = np.random.default_rng(2024)
    h, w = 100, 100
    g = np.zeros((h, w), np.float32)
    r = np.zeros((h, w), np.float32)
    n = np.zeros((h, w), np.float32)

    # 3% 裸隙 (NDVI ≈ 0.10)
    g[:3, :] = 0.17 + rng.uniform(-0.01, 0.01, (3, w))
    r[:3, :] = 0.18 + rng.uniform(-0.01, 0.01, (3, w))
    n[:3, :] = 0.22 + rng.uniform(-0.01, 0.01, (3, w))
    # 62% 中部试验区作物 (NDVI ≈ 0.52)
    g[3:65, :] = 0.12 + rng.uniform(-0.01, 0.01, (62, w))
    r[3:65, :] = 0.10 + rng.uniform(-0.01, 0.01, (62, w))
    n[3:65, :] = 0.32 + rng.uniform(-0.02, 0.02, (62, w))
    # 35% 四周树林 (NDVI ≈ 0.83)
    g[65:, :] = 0.07 + rng.uniform(-0.005, 0.005, (35, w))
    r[65:, :] = 0.05 + rng.uniform(-0.005, 0.005, (35, w))
    n[65:, :] = 0.55 + rng.uniform(-0.02, 0.02, (35, w))

    src = _write_4band_tif(str(tmp_path / "full_canopy.tif"), g, r, (r + n) * 0.5, n)
    params = apply_scenario(ProcessingParams(), SCENARIO_AUTO)
    stats = {}
    out = remove_ground(src, str(tmp_path / "out"), params=params, stats_out=stats)

    assert stats["detected_scene"] == SCENE_FULL_CANOPY
    assert stats["veg_index"] == INDEX_NDVI
    assert stats["ndvi_threshold"] <= 0.35

    with rasterio.open(out) as dst:
        mask = dst.dataset_mask() > 0
        assert mask[:3, :].mean() < 0.10       # 裸隙已去除
        assert mask[3:65, :].mean() > 0.90     # 中部试验区完整保留


def test_yellowing_mature_preserves_plots_removes_road(tmp_path):
    """复现 20250923 浮点反射率影像：12% 道路 + 68% 黄化成熟作物 + 20% 常绿树林。"""
    rng = np.random.default_rng(2025)
    h, w = 100, 100
    g = np.zeros((h, w), np.float32)
    r = np.zeros((h, w), np.float32)
    n = np.zeros((h, w), np.float32)

    # 12% 道路/裸土 (NDVI ≈ 0.12)
    g[:12, :] = 0.21 + rng.uniform(-0.005, 0.005, (12, w))
    r[:12, :] = 0.22 + rng.uniform(-0.005, 0.005, (12, w))
    n[:12, :] = 0.28 + rng.uniform(-0.005, 0.005, (12, w))
    # 68% 成熟黄化试验区 (NDVI ≈ 0.36)
    g[12:80, :] = 0.18 + rng.uniform(-0.005, 0.005, (68, w))
    r[12:80, :] = 0.14 + rng.uniform(-0.005, 0.005, (68, w))
    n[12:80, :] = 0.30 + rng.uniform(-0.01, 0.01, (68, w))
    # 20% 边界常绿树林 (NDVI ≈ 0.83)
    g[80:, :] = 0.07 + rng.uniform(-0.005, 0.005, (20, w))
    r[80:, :] = 0.05 + rng.uniform(-0.005, 0.005, (20, w))
    n[80:, :] = 0.55 + rng.uniform(-0.01, 0.01, (20, w))

    src = _write_4band_tif(str(tmp_path / "yellowing.tif"), g, r, (r + n) * 0.5, n)
    params = apply_scenario(ProcessingParams(), SCENARIO_AUTO)
    stats = {}
    out = remove_ground(src, str(tmp_path / "out"), params=params, stats_out=stats)

    assert stats["detected_scene"] == SCENE_YELLOWING_MATURE
    assert stats["veg_index"] == INDEX_NDVI
    assert stats["ndvi_threshold"] <= 0.30

    with rasterio.open(out) as dst:
        mask = dst.dataset_mask() > 0
        assert mask[:12, :].mean() < 0.15      # 道路去除
        assert mask[12:80, :].mean() > 0.85    # 黄化作物完整保留


def test_seedling_selects_osavi(tmp_path):
    rng = np.random.default_rng(11)
    h, w = 100, 100
    g = np.full((h, w), 2600, np.float32)
    r = np.full((h, w), 2900, np.float32)
    n = np.full((h, w), 1800, np.float32)
    # 右下 25% 幼苗
    g[50:, 50:] = 1800
    r[50:, 50:] = 850 + rng.uniform(-40, 40, (50, 50))
    n[50:, 50:] = 4200 + rng.uniform(-80, 80, (50, 50))

    src = _write_4band_tif(str(tmp_path / "seedling.tif"), g, r, (r + n) * 0.5, n, dtype="uint16", nodata=0)
    params = apply_scenario(ProcessingParams(), SCENARIO_AUTO)
    stats = {}
    out = remove_ground(src, str(tmp_path / "out"), params=params, stats_out=stats)

    assert stats["detected_scene"] == SCENE_SEEDLING
    assert stats["veg_index"] == INDEX_OSAVI
    with rasterio.open(out) as dst:
        mask = dst.dataset_mask() > 0
        assert mask[50:, 50:].mean() > 0.90
        assert mask[:50, :].mean() < 0.05


def test_wet_dark_soil_selects_osavi_and_removes_furrows(tmp_path):
    rng = np.random.default_rng(22)
    h, w = 100, 100
    g = np.full((h, w), 1800, np.float32)
    r = np.full((h, w), 700, np.float32)
    n = np.full((h, w), 4200, np.float32)
    # 30% 暗湿阴影垄沟（NIR 低，NDVI 在 0.15~0.32 波动）
    g[:30, :] = 700
    r[:30, :] = rng.uniform(540, 680, (30, w))
    n[:30, :] = rng.uniform(900, 1100, (30, w))

    src = _write_4band_tif(str(tmp_path / "wet_furrow.tif"), g, r, (r + n) * 0.5, n, dtype="uint16", nodata=0)
    params = apply_scenario(ProcessingParams(), SCENARIO_AUTO)
    stats = {}
    out = remove_ground(src, str(tmp_path / "out"), params=params, stats_out=stats)

    assert stats["detected_scene"] == SCENE_WET_DARK_SOIL
    assert stats["veg_index"] == INDEX_OSAVI
    with rasterio.open(out) as dst:
        mask = dst.dataset_mask() > 0
        assert mask[:30, :].mean() < 0.10
        assert mask[30:, :].mean() > 0.90


def test_green_fringe_enables_registration_and_cleanup():
    h, w = 100, 100
    g = np.full((h, w), 1800, np.float32)
    r = np.full((h, w), 800, np.float32)
    n = np.full((h, w), 4500, np.float32)
    # 30% 土壤
    g[:30, :] = 2200
    r[:30, :] = 2600
    n[:30, :] = 2200
    # 4% 绿边错位异常
    g[30:34, :] = 4200
    r[30:34, :] = 600
    n[30:34, :] = 900

    valid = np.ones((h, w), dtype=bool)
    diag = detect_scene(
        {"green": g, "red": r, "nir": n},
        {"green": valid, "red": valid, "nir": valid},
        apply_scenario(ProcessingParams(), SCENARIO_AUTO),
    )
    assert diag.scene_key == SCENE_GREEN_FRINGE
    assert diag.enable_band_registration is True
    assert diag.enable_green_artifact_removal is True


def test_general_bimodal_farmland(tmp_path):
    h, w = 100, 100
    g = np.full((h, w), 1800, np.float32)
    r = np.full((h, w), 800, np.float32)
    n = np.full((h, w), 4500, np.float32)
    # 30% 正常亮干土
    g[:30, :] = 2200
    r[:30, :] = 2600
    n[:30, :] = 2000

    src = _write_4band_tif(str(tmp_path / "general.tif"), g, r, (r + n) * 0.5, n, dtype="uint16", nodata=0)
    params = apply_scenario(ProcessingParams(), SCENARIO_AUTO)
    stats = {}
    out = remove_ground(src, str(tmp_path / "out"), params=params, stats_out=stats)

    assert stats["detected_scene"] == SCENE_GENERAL
    assert stats["veg_index"] == INDEX_NDVI
    with rasterio.open(out) as dst:
        mask = dst.dataset_mask() > 0
        assert mask[:30, :].mean() < 0.05
        assert mask[30:, :].mean() > 0.95


def test_rgb_auto_scene(tmp_path):
    h, w = 80, 100
    src = str(tmp_path / "rgb_auto.tif")
    profile = {
        "driver": "GTiff", "height": h, "width": w, "count": 3,
        "dtype": "uint8", "nodata": 0,
        "transform": rasterio.transform.from_origin(0, h, 1, 1),
        "crs": "EPSG:32650",
    }
    r = np.hstack([np.full((h, 50), 165, np.uint8), np.full((h, 50), 55, np.uint8)])
    g = np.hstack([np.full((h, 50), 125, np.uint8), np.full((h, 50), 165, np.uint8)])
    b = np.hstack([np.full((h, 50), 95, np.uint8), np.full((h, 50), 50, np.uint8)])
    with rasterio.open(src, "w", **profile) as dst:
        dst.write(r, 1)
        dst.write(g, 2)
        dst.write(b, 3)

    params = ProcessingParams()
    params.apply_sensor_preset("generic_rgb")
    params = apply_scenario(params, SCENARIO_AUTO)
    stats = {}
    out = remove_ground(src, str(tmp_path / "out"), params=params, stats_out=stats)

    assert stats["detected_scene"] == SCENE_RGB_AUTO
    assert stats["veg_index"] == INDEX_EXG
    with rasterio.open(out) as dst:
        alpha = dst.read(4)
        assert alpha[:, :50].mean() < 20
        assert alpha[:, 50:].mean() > 235


def test_manual_fixed_threshold(tmp_path):
    h, w = 90, 90
    r = np.full((h, w), 0.14, np.float32)
    n = np.full((h, w), 0.26, np.float32)  # NDVI = 0.30
    # 顶部 1/3: NDVI = 0.10
    r[:30, :] = 0.18
    n[:30, :] = 0.22
    # 底部 1/3: NDVI = 0.70
    r[60:, :] = 0.06
    n[60:, :] = 0.34
    g = (r + n) * 0.5

    src = _write_4band_tif(str(tmp_path / "manual.tif"), g, r, g, n)
    params = ProcessingParams(nir_pct=0.0, manual_threshold=0.35)
    params.set_method(METHOD_MANUAL)
    stats = {}
    out = remove_ground(src, str(tmp_path / "out"), params=params, stats_out=stats)

    assert params.method == METHOD_MANUAL
    assert stats["ndvi_threshold"] == pytest.approx(0.35, abs=1e-4)
    with rasterio.open(out) as dst:
        mask = dst.dataset_mask() > 0
        assert mask[:60, :].mean() < 0.05
        assert mask[60:, :].mean() > 0.95


def test_quick_trial_auto_scene_and_csv_and_threads(tmp_path):
    h, w = 80, 100
    g = np.full((h, w), 0.12, np.float32)
    r = np.full((h, w), 0.10, np.float32)
    n = np.full((h, w), 0.35, np.float32)
    g[:3, :] = 0.17
    r[:3, :] = 0.18
    n[:3, :] = 0.22
    src = _write_4band_tif(str(tmp_path / "trial.tif"), g, r, (r + n) * 0.5, n)

    params = ProcessingParams(save_visuals=False)
    params.set_method(METHOD_AUTO_SCENE)
    _idx, _clean, _view, tstats = quick_trial(src, params, max_dim=100)
    assert tstats["detected_scene"] == SCENE_FULL_CANOPY
    assert tstats["veg_index"] == INDEX_NDVI

    out_dir = str(tmp_path / "batch_out")
    summary = run_batch([src], out_dir, params, workers=1)
    assert summary["success"] == 1
    assert summary["summary_csv"] and os.path.isfile(summary["summary_csv"])
    with open(summary["summary_csv"], "r", encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    assert rows and rows[0]["detected_scene"] == SCENE_FULL_CANOPY

    assert resolve_tuning(PERF_AUTO, threads=8).threads == 8
    assert _fmt_nir(0.092) == ">0.092"
    assert _fmt_nir(1200.4) == ">1200"
    assert _fmt_nir(None) == "skip"


def test_yellowing_mature_bright_dry_soil_not_wet_soil(tmp_path):
    """复现 20250923 jiudi 光谱特征：亮干土/秸秆 + 成熟黄化作物 + 高 NIR 树林。"""
    rng = np.random.default_rng(20250923)
    h, w = 100, 100
    g = np.zeros((h, w), np.float32)
    r = np.zeros((h, w), np.float32)
    n = np.zeros((h, w), np.float32)

    # 24% 亮干土/秸秆 (NDVI ≈ 0.15, NIR ≈ 0.120)
    g[:24, :] = 0.065 + rng.uniform(-0.004, 0.004, (24, w))
    r[:24, :] = 0.089 + rng.uniform(-0.004, 0.004, (24, w))
    n[:24, :] = 0.120 + rng.uniform(-0.008, 0.008, (24, w))
    # 52% 成熟黄化作物 (NDVI ≈ 0.31~0.48, gndvi_diff > 0.08)
    # 其中 10% 偏暗 (NIR < 0.35*p90 且 NDVI < 0.35) + 6% 偏暗 (NDVI 0.35~0.42)
    # 确保旧逻辑 (ndvi < 0.42) 会误判为 wet_dark_soil (>=15%)，新逻辑 (ndvi < 0.35) 正确识别为 yellowing_mature
    g[24:76, :] = 0.047 + rng.uniform(-0.003, 0.003, (52, w))
    r[24:34, :] = 0.053 + rng.uniform(-0.002, 0.002, (10, w))
    n[24:34, :] = 0.104 + rng.uniform(-0.003, 0.003, (10, w))
    r[34:40, :] = 0.046 + rng.uniform(-0.002, 0.002, (6, w))
    n[34:40, :] = 0.104 + rng.uniform(-0.003, 0.003, (6, w))
    r[40:76, :] = 0.060 + rng.uniform(-0.003, 0.003, (36, w))
    n[40:76, :] = rng.uniform(0.125, 0.165, (36, w)).astype(np.float32)
    # 24% 高 NIR 常绿树林 (NDVI ≈ 0.79, NIR ≈ 0.310)
    g[76:, :] = 0.048 + rng.uniform(-0.003, 0.003, (24, w))
    r[76:, :] = 0.036 + rng.uniform(-0.003, 0.003, (24, w))
    n[76:, :] = 0.310 + rng.uniform(-0.015, 0.015, (24, w))

    src = _write_4band_tif(str(tmp_path / "jiudi_like.tif"), g, r, (r + n) * 0.5, n)
    params = apply_scenario(ProcessingParams(), SCENARIO_AUTO)
    stats = {}
    out = remove_ground(src, str(tmp_path / "out"), params=params, stats_out=stats)

    assert stats["detected_scene"] == SCENE_YELLOWING_MATURE
    assert stats["veg_index"] == INDEX_NDVI
    assert stats["ndvi_threshold"] <= 0.30

    with rasterio.open(out) as dst:
        mask = dst.dataset_mask() > 0
        assert mask[:24, :].mean() < 0.15      # 亮干土/秸秆已去除
        assert mask[24:76, :].mean() > 0.80    # 成熟黄化作物保留


def test_mature_row_crop_keeps_yellow_and_green_maize_removes_weeds_and_road(tmp_path):
    """验证成熟/倒伏期作物：像素级保留高氮、黄化及平坦倒伏玉米，清除黑边阴影、杂草、常绿林带与裸路。"""
    rng = np.random.default_rng(20261224)
    h, w = 600, 600
    g = np.zeros((h, w), np.float32)
    r = np.zeros((h, w), np.float32)
    re = np.zeros((h, w), np.float32)
    n = np.zeros((h, w), np.float32)

    yy, xx = np.mgrid[0:h, 0:w]
    sunlit = ((yy // 4) % 2) == 0

    def _fill(mask, gv, rv, rev, nv, noise=0.001):
        cnt = int(mask.sum())
        g[mask] = gv + rng.uniform(-noise, noise, cnt)
        r[mask] = rv + rng.uniform(-noise, noise, cnt)
        re[mask] = rev + rng.uniform(-noise, noise, cnt)
        n[mask] = nv + rng.uniform(-noise, noise, cnt)

    # 1. 高氮绿色玉米 (x<120, y<540): NDVI≈0.72, NDRE≈0.33, RER≈0.51, REC≈0.18 + 深黑阴影间隙
    p_hi = (yy < 540) & (xx < 120)
    _fill(p_hi & sunlit, 0.055, 0.045, 0.140, 0.280, 0.002)
    _fill(p_hi & ~sunlit, 0.010, 0.010, 0.025, 0.045, 0.0005)

    # 2. 低氮黄化/成熟玉米 (120<=x<240, y<540): NDVI≈0.40, GNDVI≈0.53, GRVI≈-0.16, REC≈0.03 + 深黑阴影间隙
    p_lo = (yy < 540) & (xx >= 120) & (xx < 240)
    _fill(p_lo & sunlit, 0.045, 0.062, 0.098, 0.145, 0.002)
    _fill(p_lo & ~sunlit, 0.009, 0.011, 0.024, 0.042, 0.0005)

    # 3. 平坦 R6 倒伏玉米 (240<=x<380, y<540): 低纹理均质冠层, NDVI≈0.48, GNDVI≈0.58, GRVI≈-0.14, REC≈0.07
    p_lodged = (yy < 540) & (xx >= 240) & (xx < 380)
    _fill(p_lodged, 0.042, 0.056, 0.102, 0.160, 0.001)

    # 4. 过道杂草 (380<=x<490, y<540): NDVI≈0.69, GRVI≈+0.12, RER≈0.58, NDRE≈0.19, REC≈0.39
    p_alley = (yy < 540) & (xx >= 380) & (xx < 490)
    _fill(p_alley, 0.036, 0.028, 0.105, 0.155, 0.001)

    # 5. 常绿林带 (x>=490, y<540): NDVI≈0.86, GRVI≈+0.23, RER≈0.71, NDRE≈0.40, REC≈0.31
    p_forest = (yy < 540) & (xx >= 490)
    _fill(p_forest, 0.038, 0.024, 0.140, 0.330, 0.002)

    # 6. 混凝土道路 / 收割茬地 (y>=540): NDVI≈0.12
    p_road = yy >= 540
    _fill(p_road, 0.180, 0.220, 0.260, 0.280, 0.002)

    src = _write_4band_tif(str(tmp_path / "mature_maize.tif"), g, r, re, n)
    params = apply_scenario(ProcessingParams(), SCENARIO_AUTO)
    stats = {}
    out = remove_ground(src, str(tmp_path / "out"), params=params, stats_out=stats)

    assert stats["detected_scene"] == SCENE_MATURE_ROW_CROP
    assert stats["veg_index"] == INDEX_GNDVI
    assert stats["ndvi_threshold"] == pytest.approx(0.21, abs=1e-4)

    with rasterio.open(out) as dst:
        mask = dst.dataset_mask() > 0
        # 保留高氮绿玉米、黄化玉米向光叶，以及平坦 R6 倒伏玉米
        assert mask[20:520, 15:105][sunlit[20:520, 15:105]].mean() > 0.85
        assert mask[20:520, 135:225][sunlit[20:520, 135:225]].mean() > 0.85
        assert mask[20:520, 255:365].mean() > 0.85
        # 彻底清除站立冠层内部深黑阴影间隙（无黑边轮廓）
        assert mask[20:520, 15:105][~sunlit[20:520, 15:105]].mean() < 0.10
        assert mask[20:520, 135:225][~sunlit[20:520, 135:225]].mean() < 0.10
        # 去除过道杂草、常绿林带、底部裸路
        assert mask[20:520, 395:475].mean() < 0.15
        assert mask[20:520, 505:585].mean() < 0.15
        assert mask[555:590, 20:580].mean() < 0.05

    # 验证 quick_trial 同样识别为成熟/倒伏期混杂作物
    _idx, _clean, _view, tstats = quick_trial(src, params, max_dim=600)
    assert tstats["detected_scene"] == SCENE_MATURE_ROW_CROP
    assert tstats["veg_index"] == INDEX_GNDVI
