"""传感器预设、Excel 波长粘贴、ENVI .hdr 解析与性能档位测试。"""
import os

import numpy as np
import pytest
import rasterio

from tifclean.batch import batch_files_in_dir, build_unique_stems, run_batch
from tifclean.core.processing import quick_trial, remove_ground
from tifclean.params import ProcessingParams
from tifclean.performance import (
    PERF_AUTO, PERF_BALANCED, PERF_CUSTOM, PERF_ECO, PERF_FAST, HardwareInfo,
    detect_hardware, resolve_auto_tuning, resolve_tuning,
)
from tifclean.sensors import (
    SENSOR_PRESETS, X20P_WAVELENGTHS, get_sensor_preset, nearest_band,
    parse_envi_hdr, parse_wavelength_text, recommend_veg_bands,
)


def test_builtin_sensor_presets_and_x20p():
    # 至少包含 12 个主流多光谱/高光谱设备预设
    assert len(SENSOR_PRESETS) >= 12
    x20p = get_sensor_preset("cubert_x20p")
    assert x20p is not None
    assert x20p.band_count == 164
    assert x20p.wavelengths[0] == 350.0
    assert x20p.wavelengths[-1] == 1002.0
    assert x20p.wavelengths == X20P_WAVELENGTHS
    wl_map = x20p.wavelength_map()
    assert wl_map[x20p.green_band] == 550.0
    assert wl_map[x20p.red_band] == 670.0
    assert wl_map[x20p.nir_band] == 802.0


def test_parse_excel_two_column_with_header():
    text = (
        "Band\tWavelength (nm)\n"
        "Band 1\t100 nm\n"
        "Band 2\t200nm\n"
        "3\t670\n"
        "B4\t800.5\n"
    )
    pairs = parse_wavelength_text(text)
    assert pairs == [(1, 100.0), (2, 200.0), (3, 670.0), (4, 800.5)]


def test_parse_excel_single_column_and_row():
    col_text = "450\n560\n668\n717\n842\n"
    assert parse_wavelength_text(col_text) == [
        (1, 450.0), (2, 560.0), (3, 668.0), (4, 717.0), (5, 842.0),
    ]
    row_text = "560\t650\t730\t860"
    assert parse_wavelength_text(row_text) == [
        (1, 560.0), (2, 650.0), (3, 730.0), (4, 860.0),
    ]


def test_parse_envi_hdr_x20p_format(tmp_path):
    wls = ",".join(str(w) for w in range(350, 1003, 4))
    hdr = tmp_path / "x20p.hdr"
    hdr.write_text(f"Wavelength = {{{wls}}}\nwavelength units = nm\n",
                   encoding="utf-8")
    pairs = parse_envi_hdr(str(hdr))
    assert len(pairs) == 164
    assert pairs[0] == (1, 350.0)
    assert pairs[-1] == (164, 1002.0)

    wl_map = dict(pairs)
    assert nearest_band(wl_map, 670) == 81
    g, r, n = recommend_veg_bands(wl_map, target_green=550, target_red=670, target_nir=802)
    assert (g, r, n) == (51, 81, 114)


def test_parse_envi_hdr_micrometers(tmp_path):
    hdr = tmp_path / "um.hdr"
    hdr.write_text("Wavelength = {0.55, 0.67, 0.84}\nwavelength units = micrometers\n",
                   encoding="utf-8")
    pairs = parse_envi_hdr(str(hdr))
    assert pairs == [(1, 550.0), (2, 670.0), (3, 840.0)]


def test_performance_profiles_adapt_to_hardware():
    low_hw = HardwareInfo(cpu_count=4, total_ram_gb=8.0, avail_ram_gb=3.5)
    high_hw = HardwareInfo(cpu_count=24, total_ram_gb=64.0, avail_ram_gb=48.0)

    # 智能满载调度：单任务跑满单文件多线程，多任务尽量占满多核
    auto_single = resolve_auto_tuning(num_tasks=1, hw=high_hw)
    assert auto_single.profile == PERF_AUTO
    assert auto_single.workers == 1
    assert auto_single.threads == 24

    auto_batch_high = resolve_auto_tuning(num_tasks=16, hw=high_hw)
    assert auto_batch_high.workers >= 8
    assert auto_batch_high.workers * auto_batch_high.threads >= 16

    auto_low = resolve_auto_tuning(num_tasks=10, hw=low_hw)
    assert auto_low.workers <= 4
    assert auto_low.threads >= 2

    eco = resolve_tuning(PERF_ECO, hw=low_hw)
    assert eco.workers == 1
    assert eco.threads == 1
    assert eco.chunk_mb <= 32

    custom = resolve_tuning(PERF_CUSTOM, workers=3, threads=6, chunk_mb=128, hw=high_hw)
    assert (custom.workers, custom.threads, custom.chunk_mb) == (3, 6, 128)
    assert detect_hardware().cpu_count >= 1


def test_hyperspectral_164band_x20p_streaming(tmp_path):
    """构造 164 波段 Cubert X20P 合成高光谱 GeoTIFF 并端到端流式处理。"""
    h, w, bands = 64, 80, 164
    src_path = str(tmp_path / "x20p_plot.tif")
    profile = {
        "driver": "GTiff",
        "height": h,
        "width": w,
        "count": bands,
        "dtype": "uint16",
        "nodata": 0,
        "transform": rasterio.transform.from_origin(0, h, 1, 1),
        "crs": "EPSG:32650",
    }
    rng = np.random.default_rng(7)
    cube = rng.integers(1500, 1800, (bands, h, w), dtype=np.uint16)
    # Band 81 (idx 80): Red 670nm; Band 114 (idx 113): NIR 802nm
    cube[80, :, :w // 2] = 3000   # 左半土壤高 Red
    cube[113, :, :w // 2] = 1400  # 左半土壤低 NIR
    cube[80, :, w // 2:] = 900    # 右半植被低 Red
    cube[113, :, w // 2:] = 4200  # 右半植被高 NIR

    with rasterio.open(src_path, "w", **profile) as dst:
        dst.write(cube)

    params = ProcessingParams(performance_profile=PERF_ECO, save_visuals=True)
    params.apply_sensor_preset("cubert_x20p")
    stats = {}
    out_path = remove_ground(src_path, str(tmp_path / "out"),
                             params=params, stats_out=stats)
    assert os.path.isfile(out_path)
    assert stats["band_count"] == 164
    assert stats["red_band"] == 81
    assert stats["nir_band"] == 114
    assert 40.0 <= stats["veg_pct"] <= 60.0

    with rasterio.open(out_path) as dst:
        assert dst.count == 164
        assert dst.dtypes[0] == "uint16"
        assert dst.tags(81).get("wavelength") == "670"
        assert dst.tags(114).get("wavelength") == "802"
        mask = dst.dataset_mask()
        assert mask[:, w // 2:].mean() > 200
        assert mask[:, :w // 2].mean() < 30

    # 快速试算同样支持 164 波段高光谱，且会按 max_dim 正确降采样
    ndvi, clean, view_nir, tstats = quick_trial(src_path, params, max_dim=64)
    assert max(ndvi.shape) == 64
    assert clean.shape == ndvi.shape
    assert 40.0 <= tstats["veg_pct"] <= 60.0

    # 高性能多线程模式同样能稳定处理 164 波段高光谱
    fast_params = ProcessingParams(performance_profile=PERF_FAST, save_visuals=False)
    fast_params.apply_sensor_preset("cubert_x20p")
    out_fast = remove_ground(src_path, str(tmp_path / "out_fast"), params=fast_params)
    assert os.path.isfile(out_fast)


def test_cli_with_sensor_and_profile(tmp_path):
    from tests.test_core import make_synthetic_tif
    from tifclean.cli import main as cli_main
    make_synthetic_tif(str(tmp_path / "m3m.tif"))
    out_dir = str(tmp_path / "cli_out")
    rc = cli_main([
        str(tmp_path), "-o", out_dir,
        "--sensor", "dji_m3m",
        "--profile", "eco",
        "--no-preview",
    ])
    assert rc == 0
    assert os.path.isfile(os.path.join(out_dir, "m3m_cleaned.tif"))
    assert os.path.isfile(os.path.join(out_dir, "vegextract_summary.csv"))


def test_nir_pct_zero_disables_nir_floor_in_standard_mode(tmp_path):
    h, w = 80, 100
    src_path = str(tmp_path / "nir0.tif")
    profile = {
        "driver": "GTiff", "height": h, "width": w, "count": 4,
        "dtype": "uint16", "nodata": 0,
        "transform": rasterio.transform.from_origin(0, h, 1, 1),
        "crs": "EPSG:32650",
    }
    red = np.hstack([np.full((h, 50), 3000, np.uint16), np.full((h, 50), 800, np.uint16)])
    nir = np.hstack([np.full((h, 50), 1200, np.uint16), np.full((h, 50), 4000, np.uint16)])
    with rasterio.open(src_path, "w", **profile) as dst:
        dst.write(red, 1)
        dst.write(red, 2)
        dst.write(red, 3)
        dst.write(nir, 4)

    stats = {}
    remove_ground(src_path, str(tmp_path / "out"),
                  params=ProcessingParams(nir_pct=0.0, use_standard_otsu=True),
                  stats_out=stats)
    assert stats["nir_floor"] is None


def test_unique_stems_and_envi_discovery(tmp_path):
    (tmp_path / "a.tif").write_bytes(b"1")
    (tmp_path / "a.tiff").write_bytes(b"2")
    (tmp_path / "cube.bsq").write_bytes(b"3")
    (tmp_path / "cube.hdr").write_text("Wavelength = {550, 670, 800}", encoding="utf-8")
    (tmp_path / "orphan.dat").write_bytes(b"4")  # 无 .hdr 不应被纳入

    found = list(batch_files_in_dir(str(tmp_path)))
    names = [os.path.basename(p) for p in found]
    assert "a.tif" in names and "a.tiff" in names and "cube.bsq" in names
    assert "orphan.dat" not in names and "cube.hdr" not in names

    stems = [s for s, _ in build_unique_stems(found)]
    assert len(stems) == len(set(stems))
    assert "a_tif" in stems and "a_tiff" in stems


def test_params_export_all_and_validation():
    import tifclean.params as pmod
    for sym in pmod.__all__:
        assert hasattr(pmod, sym), f"Missing exported symbol: {sym}"

    with pytest.raises(ValueError):
        ProcessingParams(red_band=3, nir_band=3).validate()


def test_batch_exports_summary_csv(tmp_path):
    from tests.test_core import make_synthetic_tif
    f1 = make_synthetic_tif(str(tmp_path / "p1.tif"))
    out_dir = str(tmp_path / "out")
    summary = run_batch([f1], out_dir, ProcessingParams(save_visuals=False), workers=1)
    assert summary["success"] == 1
    assert summary["summary_csv"] and os.path.isfile(summary["summary_csv"])


def test_batch_files_in_dir_smart_cleaned_filter(tmp_path):
    # Case 1: standalone *_cleaned.tif is kept, paired a_cleaned.tif is skipped
    d1 = tmp_path / "mixed"
    d1.mkdir()
    (d1 / "a.tif").write_bytes(b"1")
    (d1 / "a_cleaned.tif").write_bytes(b"2")
    (d1 / "N_R6_cleaned.tif").write_bytes(b"3")
    names1 = [os.path.basename(p) for p in batch_files_in_dir(str(d1))]
    assert names1 == ["N_R6_cleaned.tif", "a.tif"]

    # Case 2: output dir containing vegextract_summary.csv skips *_cleaned.tif
    d2 = tmp_path / "out_dir"
    d2.mkdir()
    (d2 / "vegextract_summary.csv").write_text("file\n", encoding="utf-8")
    (d2 / "N_R6_cleaned.tif").write_bytes(b"3")
    names2 = [os.path.basename(p) for p in batch_files_in_dir(str(d2))]
    assert names2 == []
