"""内置场景化预设：帮助新手按照片实际状态一键选好参数。

严格与「设备/传感器选择」解耦：
- 仅按照片拍摄状态调整分割指数、阈值余量、NIR 下限与阴影/彩边修复策略；
- 始终保留用户已选定的传感器与波段（不会覆盖机型）；
- 若当前设备为普通 RGB 无人机（无 NIR），自动保持 ExG 指数与 nir_pct=0；
- 若当前设备无 RedEdge 波段，封行期场景自动温和回退到 NDVI。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional, Tuple

from .params import (
    INDEX_EXG, INDEX_GNDVI, INDEX_NDRE, INDEX_NDVI, INDEX_OSAVI,
    ProcessingParams,
)
from .sensors import get_sensor_preset

__all__ = [
    "ScenarioPreset",
    "SCENARIO_AUTO",
    "BUILTIN_SCENARIOS",
    "SCENARIO_ORDER",
    "get_scenario",
    "apply_scenario",
]

SCENARIO_AUTO = "auto"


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
    auto_scene: bool = False
    enable_band_registration: bool = False
    enable_shadow_recovery: bool = False
    shadow_recovery_pixels: int = 3
    enable_green_artifact_removal: bool = False
    green_excess_threshold: float = 0.02
    green_mask_dilation: int = 3
    enable_canopy_structure_filter: bool = False


_SCENARIO_LIST: Tuple[ScenarioPreset, ...] = (
    ScenarioPreset(
        key=SCENARIO_AUTO,
        label_key="scene.auto",
        desc_key="scene.auto.desc",
        veg_index=INDEX_NDVI,
        use_standard_otsu=False,
        ndvi_margin=0.05,
        nir_pct=15.0,
        min_veg_pixels=50,
        auto_scene=True,
    ),
    ScenarioPreset(
        key="mature_row_crop",
        label_key="scene.mature_row_crop",
        desc_key="scene.mature_row_crop.desc",
        veg_index=INDEX_GNDVI,
        use_standard_otsu=False,
        ndvi_margin=0.05,
        nir_pct=0.0,
        min_veg_pixels=50,
        enable_canopy_structure_filter=True,
    ),
    ScenarioPreset(
        key="general",
        label_key="scene.general",
        desc_key="scene.general.desc",
        veg_index=INDEX_NDVI,
        use_standard_otsu=True,
        ndvi_margin=0.07,
        nir_pct=18.0,
        min_veg_pixels=80,
    ),
    ScenarioPreset(
        key="strict_clean",
        label_key="scene.strict_clean",
        desc_key="scene.strict_clean.desc",
        veg_index=INDEX_OSAVI,
        use_standard_otsu=True,
        ndvi_margin=0.14,
        nir_pct=32.0,
        min_veg_pixels=150,
        enable_green_artifact_removal=True,
        green_excess_threshold=0.04,
        green_mask_dilation=2,
    ),
    ScenarioPreset(
        key="seedling",
        label_key="scene.seedling",
        desc_key="scene.seedling.desc",
        veg_index=INDEX_OSAVI,
        use_standard_otsu=True,
        ndvi_margin=0.10,
        nir_pct=24.0,
        min_veg_pixels=60,
    ),
    ScenarioPreset(
        key="dense_canopy",
        label_key="scene.dense_canopy",
        desc_key="scene.dense_canopy.desc",
        veg_index=INDEX_NDRE,
        use_standard_otsu=False,
        ndvi_margin=0.06,
        nir_pct=20.0,
        min_veg_pixels=80,
        enable_shadow_recovery=False,
    ),
    ScenarioPreset(
        key="strong_shadow",
        label_key="scene.strong_shadow",
        desc_key="scene.strong_shadow.desc",
        veg_index=INDEX_NDVI,
        use_standard_otsu=False,
        ndvi_margin=0.03,
        nir_pct=10.0,
        min_veg_pixels=50,
        enable_shadow_recovery=True,
        shadow_recovery_pixels=3,
    ),
    ScenarioPreset(
        key="wet_soil",
        label_key="scene.wet_soil",
        desc_key="scene.wet_soil.desc",
        veg_index=INDEX_OSAVI,
        use_standard_otsu=True,
        ndvi_margin=0.11,
        nir_pct=30.0,
        min_veg_pixels=120,
    ),
    ScenarioPreset(
        key="yellowing",
        label_key="scene.yellowing",
        desc_key="scene.yellowing.desc",
        veg_index=INDEX_GNDVI,
        use_standard_otsu=True,
        ndvi_margin=0.06,
        nir_pct=20.0,
        min_veg_pixels=80,
    ),
    ScenarioPreset(
        key="green_fringe",
        label_key="scene.green_fringe",
        desc_key="scene.green_fringe.desc",
        veg_index=INDEX_NDVI,
        use_standard_otsu=True,
        ndvi_margin=0.08,
        nir_pct=20.0,
        min_veg_pixels=80,
        enable_band_registration=True,
        enable_green_artifact_removal=True,
        green_excess_threshold=0.03,
        green_mask_dilation=3,
    ),
)

BUILTIN_SCENARIOS: Dict[str, ScenarioPreset] = {s.key: s for s in _SCENARIO_LIST}
SCENARIO_ORDER: Tuple[str, ...] = tuple(s.key for s in _SCENARIO_LIST)


def get_scenario(key: str) -> Optional[ScenarioPreset]:
    return BUILTIN_SCENARIOS.get(key)


def apply_scenario(base: ProcessingParams, key: str) -> ProcessingParams:
    """将内置场景预设应用到 base 参数副本上，始终保留当前机型与波段。"""
    sc = BUILTIN_SCENARIOS.get(key)
    if sc is None:
        raise ValueError(f"未知场景预设: {key!r}")

    out = base.from_dict(base.to_dict())
    if base.band_wavelengths and not out.band_wavelengths:
        out.band_wavelengths = dict(base.band_wavelengths)

    sensor = get_sensor_preset(out.sensor_preset)
    is_rgb_only = (sensor is not None and sensor.category == "rgb")

    if is_rgb_only:
        out.veg_index = INDEX_EXG
        out.nir_pct = 0.0
        out.enable_band_registration = False
        out.enable_green_artifact_removal = False
        out.enable_canopy_structure_filter = False
    else:
        chosen_index = sc.veg_index
        if chosen_index == INDEX_NDRE and out.rededge_band < 1:
            chosen_index = INDEX_NDVI
        out.veg_index = chosen_index
        out.nir_pct = sc.nir_pct
        out.enable_band_registration = sc.enable_band_registration
        out.enable_green_artifact_removal = sc.enable_green_artifact_removal
        out.enable_canopy_structure_filter = sc.enable_canopy_structure_filter

    out.auto_scene = sc.auto_scene
    out.use_manual_threshold = False
    out.use_standard_otsu = sc.use_standard_otsu
    out.ndvi_margin = sc.ndvi_margin
    out.min_veg_pixels = sc.min_veg_pixels
    out.enable_shadow_recovery = sc.enable_shadow_recovery
    out.shadow_recovery_pixels = sc.shadow_recovery_pixels
    out.green_excess_threshold = sc.green_excess_threshold
    out.green_mask_dilation = sc.green_mask_dilation
    return out
