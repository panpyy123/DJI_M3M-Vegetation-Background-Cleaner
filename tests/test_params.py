"""参数校验与预设序列化测试。"""
import math

import pytest

from tifclean.params import (METHOD_ADAPTIVE, METHOD_STANDARD_OTSU,
                             ProcessingParams)


def test_defaults_are_valid():
    ProcessingParams().validate()


def test_defaults_match_original_script():
    p = ProcessingParams()
    assert p.ndvi_margin == 0.05
    assert p.nir_pct == 15
    assert p.min_veg_pixels == 50
    assert p.use_standard_otsu is True
    assert p.enable_band_registration is False
    assert p.max_shift_pixels == 8.0
    assert p.enable_shadow_recovery is False
    assert p.shadow_recovery_pixels == 3
    assert p.enable_green_artifact_removal is False
    assert p.green_excess_threshold == 0.02
    assert p.green_mask_dilation == 3


@pytest.mark.parametrize("field,value", [
    ("ndvi_margin", -0.3),
    ("ndvi_margin", 0.6),
    ("ndvi_margin", math.nan),
    ("nir_pct", -1),
    ("nir_pct", 51),
    ("min_veg_pixels", -5),
    ("min_veg_pixels", 10_000_001),
    ("min_veg_pixels", 1.5),
    ("min_veg_pixels", True),
    ("max_shift_pixels", 0.0),
    ("max_shift_pixels", 100),
    ("shadow_recovery_pixels", -1),
    ("shadow_recovery_pixels", 51),
    ("green_excess_threshold", 0.01),
    ("green_excess_threshold", 0.6),
    ("green_mask_dilation", -1),
])
def test_invalid_values_rejected(field, value):
    p = ProcessingParams()
    setattr(p, field, value)
    with pytest.raises(ValueError):
        p.validate()


def test_method_roundtrip():
    p = ProcessingParams()
    assert p.method == METHOD_STANDARD_OTSU
    p.set_method(METHOD_ADAPTIVE)
    assert p.method == METHOD_ADAPTIVE
    assert p.use_standard_otsu is False
    # 旧版方法标识仍然兼容
    p.set_method("tif_file111")
    assert p.method == METHOD_STANDARD_OTSU
    with pytest.raises(ValueError):
        p.set_method("nope")


def test_dict_roundtrip():
    p = ProcessingParams(
        ndvi_margin=0.12, nir_pct=8, min_veg_pixels=300,
        use_standard_otsu=False, enable_shadow_recovery=True,
    )
    restored = ProcessingParams.from_dict(p.to_dict())
    assert restored == p


def test_from_dict_accepts_legacy_method_key():
    restored = ProcessingParams.from_dict({"use_tif_file111_method": False})
    assert restored.use_standard_otsu is False
    restored2 = ProcessingParams.from_dict({"use_tif_file111_method": True})
    assert restored2.use_standard_otsu is True


def test_from_dict_tolerates_unknown_and_bad_types():
    restored = ProcessingParams.from_dict({
        "ndvi_margin": 0.2,
        "min_veg_pixels": "not-a-number",   # 回退默认
        "nir_pct": "20",                    # 可转换
        "unknown_key": 123,                 # 忽略
    })
    assert restored.ndvi_margin == 0.2
    assert restored.min_veg_pixels == 50
    assert restored.nir_pct == 20


def test_normalized_returns_validated_copy():
    p = ProcessingParams(ndvi_margin=0.3)
    clone = p.normalized()
    clone.ndvi_margin = 9.9
    with pytest.raises(ValueError):
        clone.validate()
    assert p.ndvi_margin == 0.3  # 原对象不受影响
