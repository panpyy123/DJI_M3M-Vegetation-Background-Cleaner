"""处理参数定义、校验与预设序列化（支持 5 种分割植被指数与多/高光谱/RGB 波段）。"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field, fields
from typing import Dict, Tuple

from .performance import PERF_AUTO, PERF_PROFILES
from .sensors import SENSOR_CUSTOM, get_sensor_preset

__all__ = [
    "ProcessingParams",
    "METHOD_AUTO_SCENE",
    "METHOD_STANDARD_OTSU",
    "METHOD_TIF_FILE111",
    "METHOD_ADAPTIVE",
    "METHOD_MANUAL",
    "METHOD_LABELS",
    "INDEX_NDVI",
    "INDEX_OSAVI",
    "INDEX_NDRE",
    "INDEX_GNDVI",
    "INDEX_EXG",
    "VEG_INDICES",
    "BOUNDS",
]

METHOD_AUTO_SCENE = "auto_scene"
METHOD_STANDARD_OTSU = "standard"
METHOD_TIF_FILE111 = METHOD_STANDARD_OTSU  # 兼容旧引用
METHOD_ADAPTIVE = "adaptive"
METHOD_MANUAL = "manual"

METHOD_LABELS = {
    METHOD_AUTO_SCENE: "智能场景识别（逐图自动适配）",
    METHOD_STANDARD_OTSU: "标准 Otsu（指数 Otsu + 固定 NIR 百分位）",
    METHOD_ADAPTIVE: "自适应（高冠层保护）",
    METHOD_MANUAL: "手动固定阈值（直接指定指数下限）",
}

INDEX_NDVI = "ndvi"
INDEX_OSAVI = "osavi"
INDEX_NDRE = "ndre"
INDEX_GNDVI = "gndvi"
INDEX_EXG = "exg"
VEG_INDICES: Tuple[str, ...] = (
    INDEX_NDVI, INDEX_OSAVI, INDEX_NDRE, INDEX_GNDVI, INDEX_EXG,
)

# 旧版方法标识（历史兼容，新配置不再使用）
_LEGACY_METHOD_KEYS = {"tif_file111": METHOD_STANDARD_OTSU}

# 数值范围（与 GUI 控件范围保持一致）
BOUNDS = {
    "ndvi_margin": (-0.2, 0.5),
    "manual_threshold": (-0.5, 0.9),
    "nir_pct": (0.0, 50.0),
    "min_veg_pixels": (0, 10_000_000),
    "max_shift_pixels": (0.1, 64.0),
    "shadow_recovery_pixels": (0, 50),
    "green_excess_threshold": (0.02, 0.50),
    "green_mask_dilation": (0, 50),
    "red_band": (1, 2048),
    "nir_band": (1, 2048),
    "green_band": (1, 2048),
    "rededge_band": (0, 2048),
    "blue_band": (0, 2048),
    "threads": (0, 32),
    "chunk_mb": (8, 512),
}


def _normalize_wavelength_map(raw) -> Dict[int, float]:
    """把 dict/list 规范化为 {1-based band: float_nm}。"""
    if not raw:
        return {}
    out: Dict[int, float] = {}
    if isinstance(raw, dict):
        for k, v in raw.items():
            try:
                band = int(k)
                wl = float(v)
            except (TypeError, ValueError):
                continue
            if band >= 1 and math.isfinite(wl) and wl > 0:
                out[band] = wl
    elif isinstance(raw, (list, tuple)):
        for idx, v in enumerate(raw, start=1):
            try:
                wl = float(v)
            except (TypeError, ValueError):
                continue
            if math.isfinite(wl) and wl > 0:
                out[idx] = wl
    return out


@dataclass
class ProcessingParams:
    """一次处理运行的全部参数（兼容 M3M 多光谱、高光谱与普通 RGB 无人机影像）。"""

    ndvi_margin: float = 0.05          # Otsu 阈值安全余量
    nir_pct: float = 15.0              # NIR 暗尾百分位（0 表示关闭 NIR 下限）
    min_veg_pixels: int = 50           # 最小植被连通域像素数（0 关闭过滤）
    use_standard_otsu: bool = True     # 主掩膜是否使用标准 Otsu 方法
    auto_scene: bool = False           # 是否逐图自动场景识别（默认 False 保持兼容，GUI 新配置默认开启）
    use_manual_threshold: bool = False # 是否直接使用手动固定阈值
    manual_threshold: float = 0.25     # 手动固定阈值（仅 use_manual_threshold=True 时生效）
    veg_index: str = INDEX_NDVI        # 分割植被指数：ndvi / osavi / ndre / gndvi / exg
    enable_band_registration: bool = False  # 是否自动配准 Red→NIR
    max_shift_pixels: float = 8.0      # 配准允许的最大波段偏移（像素）
    enable_shadow_recovery: bool = False   # 是否恢复相邻阴影叶片
    shadow_recovery_pixels: int = 3    # 阴影恢复最大扩展距离（像素）
    enable_green_artifact_removal: bool = False  # 是否清除绿色彩边/阴影污染
    green_excess_threshold: float = 0.02   # 强力清除阈值（越小删得越彻底）
    green_mask_dilation: int = 3       # 绿色异常区域向外扩张像素
    enable_canopy_structure_filter: bool = False  # 冠层纹理保苗去草（保黄化高冠层，去平地杂草/裸土）
    save_visuals: bool = True          # 是否生成 PNG 预览图与概览图
    transparent_background: bool = True  # 清理后的地面背景设为透明（NoData / Alpha 透明通道）

    # 传感器与波段选择（1-based，默认与大疆 M3M 完全一致；0 表示该传感器无此波段）
    sensor_preset: str = "dji_m3m"
    red_band: int = 2
    nir_band: int = 4
    green_band: int = 1
    rededge_band: int = 3
    blue_band: int = 0
    band_wavelengths: Dict[int, float] = field(default_factory=dict)

    # 性能档位与单任务并行调优（默认 auto：智能满载硬件资源）
    performance_profile: str = PERF_AUTO
    threads: int = 0                   # 0 表示按本机硬件智能调度
    chunk_mb: int = 128                # 自定义模式流式写出分块上限（MB）

    # ------------------------------------------------------------------
    def validate(self) -> "ProcessingParams":
        """校验参数，非法时抛出带中文说明的 ValueError。"""
        def _check_number(value: float, name: str, lo: float, hi: float):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{name} 必须是数值")
            if not math.isfinite(float(value)):
                raise ValueError(f"{name} 必须是有限数值")
            if not lo <= float(value) <= hi:
                raise ValueError(f"{name} 必须在 {lo}~{hi} 之间")

        def _check_int(value: int, name: str, lo: int, hi: int):
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"{name} 必须是整数")
            if not lo <= value <= hi:
                raise ValueError(f"{name} 必须在 {lo}~{hi} 之间")

        _check_number(self.ndvi_margin, "ndvi_margin", *BOUNDS["ndvi_margin"])
        _check_number(self.manual_threshold, "manual_threshold",
                      *BOUNDS["manual_threshold"])
        _check_number(self.nir_pct, "nir_pct", *BOUNDS["nir_pct"])
        _check_int(self.min_veg_pixels, "min_veg_pixels",
                   *BOUNDS["min_veg_pixels"])
        _check_number(self.max_shift_pixels, "max_shift_pixels",
                      *BOUNDS["max_shift_pixels"])
        _check_int(self.shadow_recovery_pixels, "shadow_recovery_pixels",
                   *BOUNDS["shadow_recovery_pixels"])
        _check_number(self.green_excess_threshold, "green_excess_threshold",
                      *BOUNDS["green_excess_threshold"])
        _check_int(self.green_mask_dilation, "green_mask_dilation",
                   *BOUNDS["green_mask_dilation"])

        if self.veg_index not in VEG_INDICES:
            raise ValueError(f"veg_index 必须是 {VEG_INDICES} 之一")

        _check_int(self.red_band, "red_band", *BOUNDS["red_band"])
        _check_int(self.nir_band, "nir_band", *BOUNDS["nir_band"])
        _check_int(self.green_band, "green_band", *BOUNDS["green_band"])
        _check_int(self.rededge_band, "rededge_band", *BOUNDS["rededge_band"])
        _check_int(self.blue_band, "blue_band", *BOUNDS["blue_band"])

        if self.auto_scene:
            if self.veg_index == INDEX_EXG:
                if self.blue_band < 1:
                    raise ValueError("使用 ExG（可见光 RGB）指数需要配置有效的 Blue 波段（>=1）")
                if len({self.red_band, self.green_band, self.blue_band}) < 3:
                    raise ValueError("ExG 指数的 Red / Green / Blue 必须为三个不同波段")
            else:
                if self.red_band == self.nir_band:
                    raise ValueError("red_band 与 nir_band 不能为同一个波段")
        elif self.veg_index in (INDEX_NDVI, INDEX_OSAVI):
            if self.red_band == self.nir_band:
                raise ValueError("red_band 与 nir_band 不能为同一个波段")
        elif self.veg_index == INDEX_NDRE:
            if self.rededge_band < 1:
                raise ValueError("使用 NDRE 指数需要配置有效的 RedEdge 波段（>=1）")
            if self.rededge_band == self.nir_band:
                raise ValueError("rededge_band 与 nir_band 不能为同一个波段")
        elif self.veg_index == INDEX_GNDVI:
            if self.green_band == self.nir_band:
                raise ValueError("green_band 与 nir_band 不能为同一个波段")
        elif self.veg_index == INDEX_EXG:
            if self.blue_band < 1:
                raise ValueError("使用 ExG（可见光 RGB）指数需要配置有效的 Blue 波段（>=1）")
            if len({self.red_band, self.green_band, self.blue_band}) < 3:
                raise ValueError("ExG 指数的 Red / Green / Blue 必须为三个不同波段")

        if self.performance_profile not in PERF_PROFILES:
            raise ValueError(
                f"performance_profile 必须是 {PERF_PROFILES} 之一"
            )
        _check_int(self.threads, "threads", *BOUNDS["threads"])
        _check_int(self.chunk_mb, "chunk_mb", *BOUNDS["chunk_mb"])
        self.band_wavelengths = _normalize_wavelength_map(self.band_wavelengths)
        return self

    # ------------------------------------------------------------------
    @property
    def method(self) -> str:
        """主掩膜方法标识（用于 GUI/CLI/预设）。"""
        if self.auto_scene:
            return METHOD_AUTO_SCENE
        if self.use_manual_threshold:
            return METHOD_MANUAL
        return (METHOD_STANDARD_OTSU if self.use_standard_otsu
                else METHOD_ADAPTIVE)

    def set_method(self, method: str) -> None:
        method = _LEGACY_METHOD_KEYS.get(method, method)
        if method not in METHOD_LABELS:
            raise ValueError(f"未知掩膜方法: {method!r}")
        if method == METHOD_AUTO_SCENE:
            self.auto_scene = True
            self.use_manual_threshold = False
        elif method == METHOD_MANUAL:
            self.auto_scene = False
            self.use_manual_threshold = True
        elif method == METHOD_STANDARD_OTSU:
            self.auto_scene = False
            self.use_manual_threshold = False
            self.use_standard_otsu = True
        else:
            self.auto_scene = False
            self.use_manual_threshold = False
            self.use_standard_otsu = False

    def apply_sensor_preset(self, preset_key: str) -> None:
        """应用内置传感器预设（同步更新 Red/NIR/Green/RedEdge/Blue 波段）。"""
        preset = get_sensor_preset(preset_key)
        if preset is None:
            self.sensor_preset = SENSOR_CUSTOM
            return
        self.sensor_preset = preset.key
        self.red_band = preset.red_band
        self.nir_band = preset.nir_band
        self.green_band = preset.green_band
        self.rededge_band = preset.rededge_band
        self.blue_band = preset.blue_band
        self.band_wavelengths = preset.wavelength_map()
        # 普通 RGB 相机默认切至 ExG 并关闭 NIR 下限
        if preset.category == "rgb":
            self.veg_index = INDEX_EXG
            self.nir_pct = 0.0

    def effective_wavelengths(self) -> Dict[int, float]:
        """返回当前生效的波长映射表（优先自定义表，否则取内置预设）。"""
        if self.band_wavelengths:
            return dict(self.band_wavelengths)
        preset = get_sensor_preset(self.sensor_preset)
        return preset.wavelength_map() if preset is not None else {}

    # ------------------------------------------------------------------
    def to_dict(self) -> dict:
        data = asdict(self)
        preset = get_sensor_preset(self.sensor_preset)
        if preset is not None and self.band_wavelengths == preset.wavelength_map():
            data["band_wavelengths"] = {}
        else:
            data["band_wavelengths"] = {
                str(k): v for k, v in sorted(self.band_wavelengths.items())
            }
        return data

    @classmethod
    def from_dict(cls, data: dict) -> "ProcessingParams":
        """从字典构造；忽略未知键，类型不匹配时回退默认值。"""
        if not isinstance(data, dict):
            return cls()
        if "use_standard_otsu" not in data and "use_tif_file111_method" in data:
            data = dict(data)
            data["use_standard_otsu"] = data["use_tif_file111_method"]
        known = {f.name: f for f in fields(cls)}
        kwargs = {}
        for key, fobj in known.items():
            if key not in data:
                continue
            value = data[key]
            try:
                if key == "band_wavelengths":
                    kwargs[key] = _normalize_wavelength_map(value)
                elif fobj.type in (bool, "bool"):
                    kwargs[key] = bool(value)
                elif fobj.type in (int, "int"):
                    if isinstance(value, bool):
                        continue
                    kwargs[key] = int(value)
                elif fobj.type in (str, "str"):
                    kwargs[key] = str(value)
                else:
                    if isinstance(value, bool):
                        continue
                    kwargs[key] = float(value)
            except (TypeError, ValueError):
                continue
        return cls(**kwargs)

    def normalized(self) -> "ProcessingParams":
        """返回校验后的副本（用于界面向核心传递前）。"""
        clone = self.from_dict(self.to_dict())
        if self.band_wavelengths and not clone.band_wavelengths:
            clone.band_wavelengths = dict(self.band_wavelengths)
        clone.validate()
        return clone
