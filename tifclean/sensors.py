"""主流多光谱/高光谱/RGB 传感器波段预设、波长表解析与 ENVI .hdr 读取。

支持：
- 14 种主流无人机多光谱、高光谱、卫星与普通 RGB 相机预设（含 Cubert ULTRIS X20P 164 波段）
- 直接从 Excel 粘贴波长映射表（两列 Band/nm、单列/单行纯波长、带单位与表头）
- 解析 ENVI .hdr 头文件中的 Wavelength 字段（支持 nm 与 um 自动换算）
- 从输入影像同目录自动探测同名 .hdr 或 GDAL 波段元数据
- 按目标波长自动匹配 Green / Red / RedEdge / NIR / Blue 最近波段
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

__all__ = [
    "SensorPreset",
    "SENSOR_CUSTOM",
    "SENSOR_PRESETS",
    "SENSOR_ORDER",
    "X20P_WAVELENGTHS",
    "get_sensor_preset",
    "parse_wavelength_text",
    "parse_envi_hdr",
    "find_sidecar_hdr",
    "read_raster_wavelengths",
    "nearest_band",
    "recommend_veg_bands",
    "recommend_all_bands",
    "format_band_wavelength",
]

SENSOR_CUSTOM = "custom"

# Cubert ULTRIS X20 Plus (X20P): 350–1002 nm，间隔 4 nm，共 164 波段
X20P_WAVELENGTHS: Tuple[float, ...] = tuple(float(w) for w in range(350, 1003, 4))


def _linear_wavelengths(start_nm: float, end_nm: float, count: int) -> Tuple[float, ...]:
    if count <= 1:
        return (float(start_nm),)
    step = (end_nm - start_nm) / (count - 1)
    return tuple(round(start_nm + i * step, 2) for i in range(count))


@dataclass(frozen=True)
class SensorPreset:
    """内置传感器波段定义（波段编号均为 1-based；0 表示该传感器无对应波段）。"""

    key: str
    name_zh: str
    name_en: str
    category: str  # "multispectral" | "hyperspectral" | "satellite" | "rgb" | "custom"
    wavelengths: Tuple[float, ...]  # 按 Band 1..N 顺序对应的中心波长 (nm)
    red_band: int
    nir_band: int
    green_band: int
    rededge_band: int = 0
    blue_band: int = 0
    band_names: Tuple[str, ...] = ()

    @property
    def band_count(self) -> int:
        return len(self.wavelengths)

    def wavelength_map(self) -> Dict[int, float]:
        return {i + 1: float(w) for i, w in enumerate(self.wavelengths)}

    def display_name(self, lang: str = "zh") -> str:
        return self.name_zh if lang == "zh" else self.name_en


def nearest_band(wavelengths: Dict[int, float], target_nm: float) -> Optional[int]:
    """在 {band_idx: wavelength_nm} 中查找距离 target_nm 最近的波段号。"""
    if not wavelengths:
        return None
    best_band = None
    best_diff = float("inf")
    for band, wl in wavelengths.items():
        if band < 1:
            continue
        diff = abs(float(wl) - float(target_nm))
        if diff < best_diff:
            best_diff = diff
            best_band = int(band)
    return best_band


def _make_hyperspectral_preset(
    key: str,
    name_zh: str,
    name_en: str,
    wavelengths: Sequence[float],
    target_blue: float = 465.0,
    target_green: float = 550.0,
    target_red: float = 670.0,
    target_rededge: float = 720.0,
    target_nir: float = 800.0,
) -> SensorPreset:
    w_tuple = tuple(float(w) for w in wavelengths)
    w_map = {i + 1: w for i, w in enumerate(w_tuple)}
    return SensorPreset(
        key=key,
        name_zh=name_zh,
        name_en=name_en,
        category="hyperspectral",
        wavelengths=w_tuple,
        blue_band=nearest_band(w_map, target_blue) or 1,
        green_band=nearest_band(w_map, target_green) or 1,
        red_band=nearest_band(w_map, target_red) or 1,
        rededge_band=nearest_band(w_map, target_rededge) or 1,
        nir_band=nearest_band(w_map, target_nir) or len(w_tuple),
    )


def recommend_veg_bands(
    wavelengths: Dict[int, float],
    target_green: float = 555.0,
    target_red: float = 668.0,
    target_nir: float = 820.0,
) -> Tuple[int, int, int]:
    """根据波长表推荐 (green_band, red_band, nir_band)。"""
    if not wavelengths:
        return (1, 2, 4)
    g = nearest_band(wavelengths, target_green) or 1
    r = nearest_band(wavelengths, target_red) or 1
    n = nearest_band(wavelengths, target_nir) or max(wavelengths)
    return (g, r, n)


def recommend_all_bands(
    wavelengths: Dict[int, float],
    *,
    target_blue: float = 465.0,
    target_green: float = 555.0,
    target_red: float = 668.0,
    target_rededge: float = 722.0,
    target_nir: float = 820.0,
) -> Dict[str, int]:
    """根据波长表推荐全套波段 {blue, green, red, rededge, nir}。"""
    if not wavelengths:
        return {"blue": 3, "green": 1, "red": 2, "rededge": 3, "nir": 4}
    return {
        "blue": nearest_band(wavelengths, target_blue) or 1,
        "green": nearest_band(wavelengths, target_green) or 1,
        "red": nearest_band(wavelengths, target_red) or 1,
        "rededge": nearest_band(wavelengths, target_rededge) or 1,
        "nir": nearest_band(wavelengths, target_nir) or max(wavelengths),
    }


# 内置 14 种主流多光谱 / 高光谱 / 卫星 / 普通 RGB 无人机预设
_PRESET_LIST: Tuple[SensorPreset, ...] = (
    SensorPreset(
        key="dji_m3m",
        name_zh="大疆 DJI M3M（4/5波段多光谱，默认）",
        name_en="DJI Mavic 3 Multispectral (M3M, 4/5-band)",
        category="multispectral",
        wavelengths=(560.0, 650.0, 730.0, 860.0),
        green_band=1,
        red_band=2,
        rededge_band=3,
        nir_band=4,
        blue_band=0,
        band_names=("Green", "Red", "RedEdge", "NIR"),
    ),
    SensorPreset(
        key="cubert_x20p",
        name_zh="Cubert ULTRIS X20P（高光谱 164波段 350-1002nm）",
        name_en="Cubert ULTRIS X20 Plus (X20P, 164-band 350-1002nm)",
        category="hyperspectral",
        wavelengths=X20P_WAVELENGTHS,
        blue_band=29,    # 462 nm
        green_band=51,   # 550 nm
        red_band=81,     # 670 nm
        rededge_band=94, # 722 nm
        nir_band=114,    # 802 nm
    ),
    SensorPreset(
        key="dji_p4m",
        name_zh="大疆 DJI P4M（5波段多光谱）",
        name_en="DJI Phantom 4 Multispectral (P4M, 5-band)",
        category="multispectral",
        wavelengths=(450.0, 560.0, 650.0, 730.0, 840.0),
        blue_band=1,
        green_band=2,
        red_band=3,
        rededge_band=4,
        nir_band=5,
        band_names=("Blue", "Green", "Red", "RedEdge", "NIR"),
    ),
    SensorPreset(
        key="micasense_rededge",
        name_zh="MicaSense RedEdge-MX / RedEdge-P（5波段）",
        name_en="MicaSense RedEdge-MX / RedEdge-P (5-band)",
        category="multispectral",
        wavelengths=(475.0, 560.0, 668.0, 717.0, 842.0),
        blue_band=1,
        green_band=2,
        red_band=3,
        rededge_band=4,
        nir_band=5,
        band_names=("Blue", "Green", "Red", "RedEdge", "NIR"),
    ),
    SensorPreset(
        key="micasense_altum",
        name_zh="MicaSense Altum / Altum-PT（6波段含热红外）",
        name_en="MicaSense Altum / Altum-PT (6-band + LWIR)",
        category="multispectral",
        wavelengths=(475.0, 560.0, 668.0, 717.0, 842.0, 11000.0),
        blue_band=1,
        green_band=2,
        red_band=3,
        rededge_band=4,
        nir_band=5,
        band_names=("Blue", "Green", "Red", "RedEdge", "NIR", "LWIR"),
    ),
    SensorPreset(
        key="micasense_dual",
        name_zh="MicaSense RedEdge-MX Dual（10波段多光谱）",
        name_en="MicaSense RedEdge-MX Dual (10-band)",
        category="multispectral",
        wavelengths=(444.0, 475.0, 531.0, 560.0, 650.0, 668.0, 705.0, 717.0, 740.0, 842.0),
        blue_band=2,
        green_band=4,
        red_band=6,
        rededge_band=8,
        nir_band=10,
        band_names=(
            "CoastalBlue", "Blue", "Green-531", "Green",
            "Red-650", "Red", "RedEdge-705", "RedEdge-717", "RedEdge-740", "NIR",
        ),
    ),
    SensorPreset(
        key="parrot_sequoia",
        name_zh="Parrot Sequoia（4波段多光谱）",
        name_en="Parrot Sequoia (4-band)",
        category="multispectral",
        wavelengths=(550.0, 660.0, 735.0, 790.0),
        green_band=1,
        red_band=2,
        rededge_band=3,
        nir_band=4,
        blue_band=0,
        band_names=("Green", "Red", "RedEdge", "NIR"),
    ),
    SensorPreset(
        key="sentera_6x",
        name_zh="Sentera 6X（5波段多光谱）",
        name_en="Sentera 6X (5-band)",
        category="multispectral",
        wavelengths=(475.0, 550.0, 670.0, 715.0, 840.0),
        blue_band=1,
        green_band=2,
        red_band=3,
        rededge_band=4,
        nir_band=5,
        band_names=("Blue", "Green", "Red", "RedEdge", "NIR"),
    ),
    _make_hyperspectral_preset(
        key="headwall_nano",
        name_zh="Headwall Nano-Hyperspec（高光谱 270波段 400-1000nm）",
        name_en="Headwall Nano-Hyperspec (270-band 400-1000nm)",
        wavelengths=_linear_wavelengths(400.0, 1000.0, 270),
    ),
    _make_hyperspectral_preset(
        key="specim_fx10",
        name_zh="Specim FX10（高光谱 224波段 400-1000nm）",
        name_en="Specim FX10 (224-band 400-1000nm)",
        wavelengths=_linear_wavelengths(400.0, 1000.0, 224),
    ),
    _make_hyperspectral_preset(
        key="resonon_pika_l",
        name_zh="Resonon Pika L（高光谱 281波段 400-1000nm）",
        name_en="Resonon Pika L (281-band 400-1000nm)",
        wavelengths=_linear_wavelengths(400.0, 1000.0, 281),
    ),
    SensorPreset(
        key="sentinel2_4b",
        name_zh="Sentinel-2 常用 4 波段（B2/B3/B4/B8）",
        name_en="Sentinel-2 4-band (B2/B3/B4/B8)",
        category="satellite",
        wavelengths=(490.0, 560.0, 665.0, 842.0),
        blue_band=1,
        green_band=2,
        red_band=3,
        rededge_band=0,
        nir_band=4,
        band_names=("Blue", "Green", "Red", "NIR"),
    ),
    SensorPreset(
        key="rgbn_4b",
        name_zh="通用 4 波段 RGB+NIR（R/G/B/NIR）",
        name_en="Generic 4-band RGB+NIR (R/G/B/NIR)",
        category="multispectral",
        wavelengths=(660.0, 550.0, 470.0, 840.0),
        red_band=1,
        green_band=2,
        blue_band=3,
        rededge_band=0,
        nir_band=4,
        band_names=("Red", "Green", "Blue", "NIR"),
    ),
    SensorPreset(
        key="generic_rgb",
        name_zh="普通 RGB 可见光无人机（3波段 R/G/B，配合 ExG 指数）",
        name_en="Generic RGB UAV Camera (3-band R/G/B, for ExG index)",
        category="rgb",
        wavelengths=(660.0, 550.0, 470.0),
        red_band=1,
        green_band=2,
        blue_band=3,
        rededge_band=0,
        nir_band=2,  # RGB 无 NIR，ExG 模式不使用 NIR
        band_names=("Red", "Green", "Blue"),
    ),
)

SENSOR_PRESETS: Dict[str, SensorPreset] = {p.key: p for p in _PRESET_LIST}
SENSOR_ORDER: Tuple[str, ...] = tuple(p.key for p in _PRESET_LIST) + (SENSOR_CUSTOM,)


def get_sensor_preset(key: str) -> Optional[SensorPreset]:
    return SENSOR_PRESETS.get(key)


# ---------------------------------------------------------------------------
# 波长文本解析（Excel 粘贴 / CSV / ENVI .hdr）
# ---------------------------------------------------------------------------
_BAND_PREFIX_RE = re.compile(r"^(?:band|b|波段|ch|channel)?\s*[:#_-]?\s*(\d+)$", re.IGNORECASE)
_NUM_UNIT_RE = re.compile(r"([-+]?\d+(?:\.\d+)?)\s*(nm|μm|um|µm|micrometers?|nanometers?)?", re.IGNORECASE)
_HDR_WL_RE = re.compile(r"wavelength\s*=\s*\{([^}]*)\}", re.IGNORECASE | re.DOTALL)
_HDR_UNIT_RE = re.compile(r"wavelength\s+units\s*=\s*([^\r\n]+)", re.IGNORECASE)


def _to_nm(value: float, unit: str = "") -> float:
    u = (unit or "").strip().lower()
    if u in ("um", "μm", "µm", "micrometer", "micrometers"):
        return round(value * 1000.0, 4)
    return round(value, 4)


def parse_wavelength_text(text: str) -> List[Tuple[int, float]]:
    """解析用户粘贴的波长文本（兼容 Excel 表格、纯列表、ENVI .hdr 片段）。"""
    if not text or not text.strip():
        return []

    raw = text.strip()

    hdr_match = _HDR_WL_RE.search(raw)
    if hdr_match:
        unit_m = _HDR_UNIT_RE.search(raw)
        unit = unit_m.group(1).strip().lower() if unit_m else "nm"
        is_um = any(tok in unit for tok in ("um", "μm", "µm", "micro"))
        nums = re.findall(r"[-+]?\d+(?:\.\d+)?", hdr_match.group(1))
        result: List[Tuple[int, float]] = []
        for idx, s in enumerate(nums, start=1):
            val = float(s)
            if is_um or (0.2 <= val <= 15.0 and not unit_m):
                val *= 1000.0
            result.append((idx, round(val, 4)))
        return result

    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    if not lines:
        return []

    if len(lines) == 1:
        tokens = [t.strip() for t in re.split(r"[\t,;]+", lines[0]) if t.strip()]
        if len(tokens) > 2:
            parsed_single: List[Tuple[int, float]] = []
            for tok in tokens:
                m = _NUM_UNIT_RE.fullmatch(tok)
                if m:
                    parsed_single.append((len(parsed_single) + 1, _to_nm(float(m.group(1)), m.group(2) or "")))
            if parsed_single:
                return parsed_single

    pairs: List[Tuple[int, float]] = []
    singles: List[float] = []

    for ln in lines:
        if "\t" in ln or "," in ln or ";" in ln:
            parts = [p.strip() for p in re.split(r"[\t,;]+", ln) if p.strip()]
        else:
            parts = ln.split()

        if len(parts) >= 2:
            bm = _BAND_PREFIX_RE.match(parts[0])
            wm = _NUM_UNIT_RE.search(parts[1])
            if bm and wm:
                band_idx = int(bm.group(1))
                wl = _to_nm(float(wm.group(1)), wm.group(2) or "")
                if band_idx >= 1:
                    pairs.append((band_idx, wl))
                    continue
            row_nums = []
            all_num = True
            for p in parts:
                m = _NUM_UNIT_RE.fullmatch(p)
                if m:
                    row_nums.append(_to_nm(float(m.group(1)), m.group(2) or ""))
                else:
                    all_num = False
                    break
            if all_num and row_nums:
                singles.extend(row_nums)
                continue
        elif len(parts) == 1:
            m = _NUM_UNIT_RE.fullmatch(parts[0])
            if m:
                singles.append(_to_nm(float(m.group(1)), m.group(2) or ""))

    if pairs and len(pairs) >= len(singles):
        dedup = dict(pairs)
        return sorted(dedup.items(), key=lambda x: x[0])

    if singles:
        if all(0.2 <= v <= 3.0 for v in singles):
            singles = [round(v * 1000.0, 4) for v in singles]
        return [(i + 1, v) for i, v in enumerate(singles)]

    return []


def parse_envi_hdr(hdr_path: str) -> List[Tuple[int, float]]:
    """读取 ENVI .hdr 文件并提取波长列表 [(band_1based, nm), ...]。"""
    for enc in ("utf-8", "utf-8-sig", "gbk", "latin-1"):
        try:
            with open(hdr_path, "r", encoding=enc) as fh:
                content = fh.read()
            break
        except UnicodeDecodeError:
            continue
    else:
        return []
    return parse_wavelength_text(content)


def find_sidecar_hdr(raster_path: str) -> Optional[str]:
    """查找与影像同名的 ENVI .hdr 头文件（支持 a.hdr 与 a.tif.hdr）。"""
    if not raster_path:
        return None
    stem = os.path.splitext(raster_path)[0]
    candidates = [
        stem + ".hdr",
        stem + ".HDR",
        raster_path + ".hdr",
        raster_path + ".HDR",
    ]
    for cand in candidates:
        if os.path.isfile(cand):
            return cand
    return None


def read_raster_wavelengths(raster_path: str) -> List[Tuple[int, float]]:
    """尝试从影像伴随 .hdr 或 GDAL/TIFF 元数据中自动读取波段波长表。"""
    hdr = find_sidecar_hdr(raster_path)
    if hdr:
        parsed = parse_envi_hdr(hdr)
        if parsed:
            return parsed

    try:
        import rasterio
        with rasterio.open(raster_path) as src:
            tags = src.tags()
            for key, val in tags.items():
                if "wavelength" in key.lower() and val:
                    parsed = parse_wavelength_text(f"wavelength = {{{val.strip('{}')}}}")
                    if len(parsed) >= 2:
                        return parsed

            found: List[Tuple[int, float]] = []
            for idx in range(1, src.count + 1):
                btags = src.tags(idx)
                wl_val = None
                for k, v in btags.items():
                    if "wavelength" in k.lower() and v:
                        m = _NUM_UNIT_RE.search(str(v))
                        if m:
                            wl_val = _to_nm(float(m.group(1)), m.group(2) or "")
                            break
                if wl_val is None and src.descriptions and idx - 1 < len(src.descriptions):
                    desc = src.descriptions[idx - 1] or ""
                    m = re.search(r"(\d{3,4}(?:\.\d+)?)\s*nm", desc, re.IGNORECASE)
                    if m:
                        wl_val = float(m.group(1))
                if wl_val is not None:
                    found.append((idx, wl_val))
            if len(found) >= 2:
                return found
    except Exception:
        pass
    return []


def format_band_wavelength(band: int, wavelengths: Optional[Dict[int, float]] = None) -> str:
    """格式化展示，例如 ``Band 81 (670 nm)`` 或 ``Band 2``。"""
    if band <= 0:
        return "—"
    if wavelengths and band in wavelengths:
        wl = wavelengths[band]
        wl_str = f"{wl:.0f}" if abs(wl - round(wl)) < 0.05 else f"{wl:.1f}"
        return f"Band {band} ({wl_str} nm)"
    return f"Band {band}"
