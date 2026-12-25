# VegExtract · Multi/Hyperspectral & RGB Vegetation Extraction

**English** | [简体中文](README_ZH.md)

[![Tests](https://github.com/panpyy123/DJI_M3M-Vegetation-Background-Cleaner/actions/workflows/tests.yml/badge.svg)](https://github.com/panpyy123/DJI_M3M-Vegetation-Background-Cleaner/actions/workflows/tests.yml)
[![Release](https://img.shields.io/github/v/release/panpyy123/DJI_M3M-Vegetation-Background-Cleaner?display_name=tag)](https://github.com/panpyy123/DJI_M3M-Vegetation-Background-Cleaner/releases)
[![License: PolyForm Noncommercial 1.0.0](https://img.shields.io/badge/License-PolyForm_Noncommercial_1.0.0-3b556e.svg)](LICENSE)

> **One-click soil removal & clean vegetation extraction for UAV multispectral, hyperspectral (164–300+ bands), and standard RGB imagery — zero setup, offline, and beginner-friendly.**

VegExtract turns raw farmland orthomosaics into soil-free GeoTIFFs with embedded masks, quick diagnostic previews, and a per-file vegetation coverage summary (`vegextract_summary.csv`). No Python, no command line, no parameter guesswork.

![VegExtract UI Preview](assets/ui_preview.png)

---

## Download & Use (3 Steps)

1. Go to [**Releases**](https://github.com/panpyy123/DJI_M3M-Vegetation-Background-Cleaner/releases) and download the latest `VegExtract-v*-win64.zip`.
2. Extract the ZIP anywhere on Windows 10/11 (64-bit) and double-click **`VegExtract.exe`**.
3. Pick your **Input Folder** → select your **Camera / Sensor** → click **Quick Trial** (1s preview) or **Start**! (**Smart Scene Recognition** is enabled by default and adapts each image automatically.)

---

## Key Features

- **Automatic Per-Image Scene Recognition (v1.6.0 Default)** — diagnoses each image's histogram (`full_canopy`, `mature_row_crop`, `yellowing_mature`, `seedling`, `wet_dark_soil`, `strong_shadow`, `green_fringe`, `general`, or `rgb_auto`) and applies **soil-anchored truncated Otsu** thresholding so surrounding high-NDVI trees/weeds never drag the threshold up and wipe out experimental crop plots. For mature/lodged mixed fields (`mature_row_crop`), it applies **pixel-native multispectral (incl. RedEdge) shadow-outline and weed removal** that preserves yellowing, green, and R6 lodged crops without morphological distortion. Also supports **Manual Fixed Threshold** mode when you want an exact index cutoff.
- **5 Vegetation Indices** — choose the best index for any crop stage or camera:
  - **NDVI** (`Red + NIR`) — balanced default for general farmland
  - **OSAVI** (`Red + NIR`, scale-adaptive) — suppresses soil background in sparse **seedling** fields
  - **NDRE** (`RedEdge + NIR`) — prevents saturation in **dense closed canopies**
  - **GNDVI** (`Green + NIR`) — robust for **yellowing leaves** or red-soil backgrounds
  - **ExG** (`2G - R - B`, no NIR needed) — works on **standard 3-band RGB drones** (Mavic 3 / Mini / P4R)
- **10 Presets (1 Auto + 9 Manual Photo-Condition Presets)** — pick purely by how your photos look without overwriting your selected camera, and process different photos in the same folder with different presets using per-file checkboxes + **Select All** / **Select Unprocessed**:

| Photo Condition | Preset | Strategy |
|-----------------|--------|----------|
| Mixed batch / beginner default | **Smart Scene Recognition (Auto)** | Per-image diagnosis + soil-anchored Otsu + smart NIR floor |
| Mature / lodged crop with weeds & shadows | **Mature / Lodged Crop** | Pixel-native multispectral (incl. RedEdge) + local-brightness shadow-rim removal & weed suppression (keeps yellowing, green & R6 lodged canopy without distortion) |
| Typical sunny farmland | **General Farmland** | `NDVI`, Standard Otsu (`margin=0.07`, `NIR=18%`) |
| Heavy furrow / shadow soil left over | **Deep Soil Removal** | `OSAVI`, Strict (`margin=0.14`, `NIR=32%`, `min_px=150`) + Green Artifact Clean |
| Sparse seedlings / mostly soil | **Seedling / Bare Soil** | `OSAVI`, Standard Otsu (`margin=0.10`, `NIR=24%`) |
| Closed dense crop canopy | **Dense Closed Canopy** | `NDRE` (fallback `NDVI`), Adaptive high-canopy cap (`margin=0.06`, `NIR=20%`) |
| Overcast / strong shadows | **Heavy Shadows** | `NDVI`, Adaptive (`margin=0.03`, `NIR=10%`) + Shadow recovery (`3 px`) |
| Dark wet soil / irrigated glints | **Dark Wet Soil** | `OSAVI`, Strict (`margin=0.11`, `NIR=30%`, `min_px=120`) |
| Yellowing / late stage / red soil | **Yellowing / Red Soil** | `GNDVI`, Standard Otsu (`margin=0.06`, `NIR=20%`) |
| Green/magenta fringes on edges | **Band Misalignment Fix** | `NDVI` + Red→NIR Registration + Green Artifact Removal |

- **Transparent Removed Background** — enabled by default: automatically writes Alpha transparency for RGB/5-band M3M, explicit `NoData` + TIFF internal mask for multi/hyperspectral cubes, and RGBA transparent preview PNGs.

- **14 Built-in Cameras + Excel Paste + ENVI `.hdr`**:
  - Built-in presets: **DJI M3M**, **Cubert ULTRIS X20P (164 bands, 350–1002 nm)**, **DJI P4M**, **MicaSense RedEdge-MX/P / Altum / Dual (10-band)**, **Parrot Sequoia**, **Sentera 6X**, **Headwall Nano (270 bands)**, **Specim FX10 (224 bands)**, **Resonon Pika L (281 bands)**, **Sentinel-2**, **Generic RGB+NIR**, and **Generic RGB (3-band)**.
  - Open **Wavelength Table** to paste band–wavelength columns directly from **Excel (`Ctrl+V`)**, or drag-and-drop an ENVI `.hdr` file onto the window to auto-match bands.
- **Hyperspectral-Ready & Automatic Hardware Acceleration**:
  - Reads only needed bands and streams compressed output in chunks (`LZW`/`DEFLATE`, `BIGTIFF=IF_SAFER`), supporting GeoTIFF (`.tif/.tiff`) and ENVI cubes (`.bsq/.bil/.bip/.img/.dat` + `.hdr`).
  - Automatically detects your CPU cores and RAM to maximize multi-process & multi-thread speed with zero manual configuration.
- **Formal Bilingual Desktop App**: clean light/dark themes following Windows, instant **Language** switching (`English` / `中文`), and 100% offline privacy.

---

## Outputs

Saved automatically to `<input folder>\tif_clean`:

1. **`<name>_cleaned.tif`** — Soil-removed GeoTIFF matching input bit depth & band count, with wavelength metadata and embedded internal TIFF mask.
2. **`<name>_overview.png` & `<name>_preview.png`** — Fast 3-panel diagnostic overview (`Index / Mask / Result`) and grayscale preview.
3. **`vegextract_summary.csv`** — Per-file detected scene, vegetation coverage (%), index, Otsu threshold, NIR floor, bands, and elapsed time.

---

## Citation & License

If VegExtract helps your research, please consider starring the repository and citing it via [`CITATION.cff`](CITATION.cff):

```bibtex
@software{pan_vegextract_2026,
  author  = {Pan, Yanyu},
  title   = {VegExtract: Multi/Hyperspectral and RGB Vegetation Extraction Tool},
  version = {1.6.0},
  year    = {2026},
  license = {PolyForm-Noncommercial-1.0.0},
  url     = {https://github.com/panpyy123/DJI_M3M-Vegetation-Background-Cleaner}
}
```

Released under the [PolyForm Noncommercial License 1.0.0](LICENSE) © 2026 Pan Yanyu — free for personal, academic, and noncommercial use, modification, redistribution, and derivative works; commercial use, resale, and sublicensing are prohibited without separate written permission.

`Required Notice: Copyright (c) 2026 Pan Yanyu (https://github.com/panpyy123/DJI_M3M-Vegetation-Background-Cleaner)`
