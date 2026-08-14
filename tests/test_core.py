"""核心算法与批量处理的合成数据测试。"""
import os

import numpy as np
import pytest
import rasterio

from tifclean.batch import run_batch
from tifclean.core.processing import ProcessingCancelled, remove_ground
from tifclean.params import ProcessingParams

HEIGHT, WIDTH = 160, 200


def make_synthetic_tif(path, bands=4, dtype="uint16", nodata=0,
                       with_nodata_block=True):
    """构造：左半土壤（NDVI<0），右半植被（NDVI≈0.6）。"""
    profile = {
        "driver": "GTiff",
        "height": HEIGHT,
        "width": WIDTH,
        "count": bands,
        "dtype": dtype,
        "nodata": nodata,
        "transform": rasterio.transform.from_origin(0, HEIGHT, 1, 1),
        "crs": "EPSG:32650",
    }
    rng = np.random.default_rng(42)
    soil_red = rng.integers(2800, 3200, (HEIGHT, WIDTH // 2)).astype(dtype)
    soil_nir = rng.integers(1200, 1600, (HEIGHT, WIDTH // 2)).astype(dtype)
    veg_red = rng.integers(800, 1200, (HEIGHT, WIDTH // 2)).astype(dtype)
    veg_nir = rng.integers(3800, 4200, (HEIGHT, WIDTH // 2)).astype(dtype)

    red = np.hstack([soil_red, veg_red])
    nir = np.hstack([soil_nir, veg_nir])
    if with_nodata_block:
        red[:40, WIDTH - 30:] = nodata  # 右上角 nodata 块（Band 2）
    green = (red * 0.9).astype(dtype)
    rededge = (red * 0.6 + nir * 0.4).astype(dtype)

    with rasterio.open(path, "w", **profile) as dst:
        dst.write(green, 1)
        dst.write(red, 2)
        if bands >= 3:
            dst.write(rededge, 3)
        if bands >= 4:
            dst.write(nir, 4)
        if bands >= 5:
            dst.write(np.full((HEIGHT, WIDTH), 255, dtype), 5)
    return path


def test_remove_ground_end_to_end(tmp_path):
    src = make_synthetic_tif(str(tmp_path / "syn.tif"))
    params = ProcessingParams(save_visuals=True)
    out = remove_ground(src, str(tmp_path / "out"), params=params)

    assert os.path.isfile(out)
    assert os.path.basename(out) == "syn_cleaned.tif"

    with rasterio.open(out) as dst:
        assert dst.dtypes[0] == "uint16"      # 位深匹配输入
        assert dst.count == 4                 # 波段数保持
        result = dst.read(4)
        mask = dst.dataset_mask()             # 内部掩膜已写入

    # 右半（植被）应大部分保留，左半（土壤）应大部分去除
    veg_kept = mask[:, WIDTH // 2:].sum() / (HEIGHT * (WIDTH // 2))
    soil_kept = mask[:, : WIDTH // 2].sum() / (HEIGHT * (WIDTH // 2))
    assert veg_kept > 0.75
    assert soil_kept < 0.35

    # nodata 块不应出现在掩膜里
    nodata_block = mask[:40, WIDTH - 30:]
    assert nodata_block.sum() == 0

    # 被掩掉的像素数值应为 0（img * clean）
    assert int(result[mask == 0].sum()) == 0

    # 预览图与概览图（由调用方在主线程生成，避免 worker 进程用 matplotlib）
    from tifclean.preview import generate_preview_from_cleaned
    generate_preview_from_cleaned(out, src, str(tmp_path / "out"))
    assert os.path.isfile(str(tmp_path / "out" / "syn_preview.png"))
    assert os.path.isfile(str(tmp_path / "out" / "syn_overview.png"))


def test_too_few_bands_raises(tmp_path):
    src = make_synthetic_tif(str(tmp_path / "syn3.tif"), bands=3,
                             with_nodata_block=False)
    with pytest.raises(ValueError):
        remove_ground(src, str(tmp_path / "out"), params=ProcessingParams())


def test_cancel_raises(tmp_path):
    src = make_synthetic_tif(str(tmp_path / "syn.tif"))
    with pytest.raises(ProcessingCancelled):
        remove_ground(src, str(tmp_path / "out"), params=ProcessingParams(),
                      cancel=lambda: True)


def test_invalid_params_raise_early(tmp_path):
    src = make_synthetic_tif(str(tmp_path / "syn.tif"))
    with pytest.raises(ValueError):
        remove_ground(src, str(tmp_path / "out"),
                      params=ProcessingParams(ndvi_margin=9.9))


def test_run_batch_multiprocessing(tmp_path):
    files = [
        make_synthetic_tif(str(tmp_path / "a.tif")),
        make_synthetic_tif(str(tmp_path / "b.tif")),
    ]
    events = []
    summary = run_batch(
        files, str(tmp_path / "out"), ProcessingParams(save_visuals=False),
        workers=2, progress_cb=events.append,
    )
    assert summary["success"] == 2
    assert summary["failed"] == 0
    assert os.path.isfile(str(tmp_path / "out" / "a_cleaned.tif"))
    assert os.path.isfile(str(tmp_path / "out" / "b_cleaned.tif"))

    types = {e["type"] for e in events}
    assert {"stage", "file_start", "file_done", "batch_done"} <= types


def test_run_batch_reports_failure(tmp_path):
    good = make_synthetic_tif(str(tmp_path / "good.tif"))
    bad = str(tmp_path / "bad.tif")
    with open(bad, "wb") as fh:
        fh.write(b"not a tif at all")
    summary = run_batch(
        [good, bad], str(tmp_path / "out"),
        ProcessingParams(save_visuals=False), workers=1,
    )
    assert summary["success"] == 1
    assert summary["failed"] == 1
