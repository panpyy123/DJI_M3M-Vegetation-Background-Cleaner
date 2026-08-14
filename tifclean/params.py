"""处理参数定义、校验与预设序列化。"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, fields

__all__ = [
    "ProcessingParams",
    "METHOD_TIF_FILE111",
    "METHOD_ADAPTIVE",
    "METHOD_LABELS",
]

METHOD_STANDARD_OTSU = "standard"
METHOD_ADAPTIVE = "adaptive"

METHOD_LABELS = {
    METHOD_STANDARD_OTSU: "标准 Otsu（NDVI Otsu + 固定 NIR 百分位）",
    METHOD_ADAPTIVE: "自适应（高冠层保护）",
}

# 旧版方法标识（历史兼容，新配置不再使用）
_LEGACY_METHOD_KEYS = {"tif_file111": METHOD_STANDARD_OTSU}

# 数值范围（与 GUI 控件范围保持一致）
BOUNDS = {
    "ndvi_margin": (-0.2, 0.5),
    "nir_pct": (0.0, 50.0),
    "min_veg_pixels": (0, 10_000_000),
    "max_shift_pixels": (0.1, 64.0),
    "shadow_recovery_pixels": (0, 50),
    "green_excess_threshold": (0.02, 0.50),
    "green_mask_dilation": (0, 50),
}


@dataclass
class ProcessingParams:
    """一次处理运行的全部参数（对应原脚本顶部"用户设置区"）。"""

    ndvi_margin: float = 0.05          # Otsu 阈值安全余量
    nir_pct: float = 15.0              # NIR 暗尾百分位（0 表示关闭 NIR 下限）
    min_veg_pixels: int = 50           # 最小植被连通域像素数（0 关闭过滤）
    use_standard_otsu: bool = True     # 主掩膜是否使用标准 Otsu 方法
    enable_band_registration: bool = False  # 是否自动配准 Red→NIR
    max_shift_pixels: float = 8.0      # 配准允许的最大波段偏移（像素）
    enable_shadow_recovery: bool = False   # 是否恢复相邻阴影叶片
    shadow_recovery_pixels: int = 3    # 阴影恢复最大扩展距离（像素）
    enable_green_artifact_removal: bool = False  # 是否清除绿色彩边/阴影污染
    green_excess_threshold: float = 0.02   # 强力清除阈值（越小删得越彻底）
    green_mask_dilation: int = 3       # 绿色异常区域向外扩张像素
    save_visuals: bool = True          # 是否生成 PNG 预览图与概览图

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
        return self

    # ------------------------------------------------------------------
    @property
    def method(self) -> str:
        """主掩膜方法标识（用于 GUI/CLI/预设）。"""
        return (METHOD_STANDARD_OTSU if self.use_standard_otsu
                else METHOD_ADAPTIVE)

    def set_method(self, method: str) -> None:
        method = _LEGACY_METHOD_KEYS.get(method, method)
        if method not in METHOD_LABELS:
            raise ValueError(f"未知掩膜方法: {method!r}")
        self.use_standard_otsu = (method == METHOD_STANDARD_OTSU)

    # ------------------------------------------------------------------
    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "ProcessingParams":
        """从字典构造；忽略未知键，类型不匹配时回退默认值。

        兼容旧版配置键：use_tif_file111_method → use_standard_otsu。
        """
        if "use_standard_otsu" not in data and "use_tif_file111_method" in data:
            data = dict(data)
            data["use_standard_otsu"] = data["use_tif_file111_method"]
        known = {f.name: f for f in fields(cls)}
        kwargs = {}
        for key, field in known.items():
            if key not in data:
                continue
            value = data[key]
            try:
                # 注意：PEP 563 下 field.type 是字符串（"bool"/"int"/"float"）
                if field.type in (bool, "bool"):
                    kwargs[key] = bool(value)
                elif field.type in (int, "int"):
                    kwargs[key] = int(value)
                else:
                    kwargs[key] = float(value)
            except (TypeError, ValueError):
                continue
        return cls(**kwargs)

    def normalized(self) -> "ProcessingParams":
        """返回校验后的副本（用于界面向核心传递前）。"""
        clone = self.from_dict(self.to_dict())
        clone.validate()
        return clone
