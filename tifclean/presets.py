"""内置场景化预设：帮助新手按照片实际状态一键选好参数。

除明确指向特定传感器的预设（Cubert X20P、普通 RGB 无人机）外，其余农田状态预设
均保留用户当前选定的传感器与波段配置，不会意外覆盖用户的设备波段。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional, Tuple

from .params import (
    INDEX_EXG, INDEX_GNDVI, INDEX_NDRE, INDEX_NDVI, INDEX_OSAVI,
    ProcessingParams,
)

__all__ = [
    "ScenarioPreset",
    "BUILTIN_SCENARIOS",
    "SCENARIO_ORDER",
    "get_scenario",
    "apply_scenario",
]


@dataclass(frozen=True)
class ScenarioPreset:
    key: str
    label_key: str
    desc_key: str
    veg_index: str
    use_standard_otsu: bool
    ndvi_margin: float
    nir_pct: float
    min_veg_pixels: int
    enable_band_registration: bool = False
    enable_shadow_recovery: bool = False
    shadow_recovery_pixels: int = 3
    enable_green_artifact_removal: bool = False
    green_excess_threshold: float = 0.02
    green_mask_dilation: int = 3
    sensor_override: Optional[str] = None


_SCENARIO_LIST: Tuple[ScenarioPreset, ...] = (
    ScenarioPreset(
        key="general",
        label_key="scene.general",
        desc_key="scene.general.desc",
        veg_index=INDEX_NDVI,
        use_standard_otsu=True,
        ndvi_margin=0.05,
        nir_pct=15.0,
        min_veg_pixels=50,
    ),
    ScenarioPreset(
        key="seedling",
        label_key="scene.seedling",
        desc_key="scene.seedling.desc",
        veg_index=INDEX_OSAVI,
        use_standard_otsu=True,
        ndvi_margin=0.06,
        nir_pct=18.0,
        min_veg_pixels=30,
    ),
    ScenarioPreset(
        key="dense_canopy",
        label_key="scene.dense_canopy",
        desc_key="scene.dense_canopy.desc",
        veg_index=INDEX_NDRE,
        use_standard_otsu=False,
        ndvi_margin=0.03,
        nir_pct=10.0,
        min_veg_pixels=50,
        enable_shadow_recovery=True,
        shadow_recovery_pixels=3,
    ),
    ScenarioPreset(
        key="strong_shadow",
        label_key="scene.strong_shadow",
        desc_key="scene.strong_shadow.desc",
        veg_index=INDEX_NDVI,
        use_standard_otsu=False,
        ndvi_margin=0.02,
        nir_pct=5.0,
        min_veg_pixels=40,
        enable_shadow_recovery=True,
        shadow_recovery_pixels=4,
    ),
    ScenarioPreset(
        key="wet_soil",
        label_key="scene.wet_soil",
        desc_key="scene.wet_soil.desc",
        veg_index=INDEX_NDVI,
        use_standard_otsu=True,
        ndvi_margin=0.07,
        nir_pct=25.0,
        min_veg_pixels=80,
    ),
    ScenarioPreset(
        key="yellowing",
        label_key="scene.yellowing",
        desc_key="scene.yellowing.desc",
        veg_index=INDEX_GNDVI,
        use_standard_otsu=False,
        ndvi_margin=0.03,
        nir_pct=10.0,
        min_veg_pixels=40,
    ),
    ScenarioPreset(
        key="green_fringe",
        label_key="scene.green_fringe",
        desc_key="scene.green_fringe.desc",
        veg_index=INDEX_NDVI,
        use_standard_otsu=True,
        ndvi_margin=0.05,
        nir_pct=15.0,
        min_veg_pixels=50,
        enable_band_registration=True,
        enable_green_artifact_removal=True,
        green_excess_threshold=0.03,
        green_mask_dilation=3,
    ),
    ScenarioPreset(
        key="hyperspectral_x20p",
        label_key="scene.hyperspectral_x20p",
        desc_key="scene.hyperspectral_x20p.desc",
        veg_index=INDEX_NDVI,
        use_standard_otsu=False,
        ndvi_margin=0.04,
        nir_pct=12.0,
        min_veg_pixels=40,
        sensor_override="cubert_x20p",
    ),
    ScenarioPreset(
        key="rgb_drone",
        label_key="scene.rgb_drone",
        desc_key="scene.rgb_drone.desc",
        veg_index=INDEX_EXG,
        use_standard_otsu=True,
        ndvi_margin=0.03,
        nir_pct=0.0,
        min_veg_pixels=50,
        sensor_override="generic_rgb",
    ),
)

BUILTIN_SCENARIOS: Dict[str, ScenarioPreset] = {s.key: s for s in _SCENARIO_LIST}
SCENARIO_ORDER: Tuple[str, ...] = tuple(s.key for s in _SCENARIO_LIST)


def get_scenario(key: str) -> Optional[ScenarioPreset]:
    return BUILTIN_SCENARIOS.get(key)


def apply_scenario(base: ProcessingParams, key: str) -> ProcessingParams:
    """将内置场景预设应用到 base 参数副本上，返回新 ProcessingParams。"""
    sc = BUILTIN_SCENARIOS.get(key)
    if sc is None:
        raise ValueError(f"未知场景预设: {key!r}")

    out = base.from_dict(base.to_dict())
    if base.band_wavelengths and not out.band_wavelengths:
        out.band_wavelengths = dict(base.band_wavelengths)

    if sc.sensor_override:
        out.apply_sensor_preset(sc.sensor_override)

    # 若场景希望使用 NDRE 但当前传感器没有 RedEdge 波段，则自动温和回退到 NDVI
    chosen_index = sc.veg_index
    if chosen_index == INDEX_NDRE and out.rededge_band < 1:
        chosen_index = INDEX_NDVI

    out.veg_index = chosen_index
    out.use_standard_otsu = sc.use_standard_otsu
    out.ndvi_margin = sc.ndvi_margin
    out.nir_pct = sc.nir_pct
    out.min_veg_pixels = sc.min_veg_pixels
    out.enable_band_registration = sc.enable_band_registration
    out.enable_shadow_recovery = sc.enable_shadow_recovery
    out.shadow_recovery_pixels = sc.shadow_recovery_pixels
    out.enable_green_artifact_removal = sc.enable_green_artifact_removal
    out.green_excess_threshold = sc.green_excess_threshold
    out.green_mask_dilation = sc.green_mask_dilation
    return out
