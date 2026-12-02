# VegExtract · Multi/Hyperspectral & RGB Vegetation Extraction

**English** | [简体中文](README_ZH.md)

[![Tests](https://github.com/panpyy123/DJI_M3M-Vegetation-Background-Cleaner/actions/workflows/tests.yml/badge.svg)](https://github.com/panpyy123/DJI_M3M-Vegetation-Background-Cleaner/actions/workflows/tests.yml)
[![Release](https://img.shields.io/github/v/release/panpyy123/DJI_M3M-Vegetation-Background-Cleaner?display_name=tag)](https://github.com/panpyy123/DJI_M3M-Vegetation-Background-Cleaner/releases)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776ab.svg)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-3b556e.svg)](LICENSE)

> **Remove soil background and extract clean vegetation canopies from UAV multispectral, hyperspectral (164–300+ bands), and standard RGB imagery — offline, fast, and beginner-friendly.**

VegExtract turns raw agricultural / remote-sensing orthomosaics into soil-free GeoTIFFs with embedded TIFF internal masks, downsampled diagnostic previews, and per-file coverage summary tables (`vegextract_summary.csv`). Available as a formal **desktop GUI**, **CLI**, and **portable Windows `.exe`** (~85 MB zipped via automated GitHub Releases).

![VegExtract UI Preview](assets/ui_preview.png)

---

## Why VegExtract?

- **5 Vegetation Segmentation Indices** — not just NDVI:
  - **NDVI** (`Red + NIR`) — balanced default for general farmland
  - **OSAVI** (`Red + NIR`, scale-adaptive) — suppresses bright/dark soil background in sparse **seedling** imagery
  - **NDRE** (`RedEdge + NIR`) — prevents saturation in **dense closed canopies**
  - **GNDVI** (`Green + NIR`) — robust for **yellowing leaves** or red-soil backgrounds
  - **ExG** (`2G - R - B`, no NIR needed) — works out-of-the-box on **standard 3-band RGB drones** (Mavic 3 / Mini / P4R)
- **9 One-Click Beginner Scenario Presets** — pick directly by photo condition (General Farmland, Sparse Seedlings, Dense Canopy, Heavy Shadows, Dark Wet Soil, Yellowing Canopy, Green/Magenta Fringes, Cubert X20P 164-band, or Standard RGB Drone).
- **14 Built-in Sensor Presets + Excel Wavelength Paste + ENVI `.hdr`** — includes **Cubert ULTRIS X20P (164 bands, 350–1002 nm)**, DJI M3M/P4M, MicaSense RedEdge/Altum/Dual, Parrot Sequoia, Sentera 6X, Headwall Nano, Specim FX10, Resonon Pika L, Sentinel-2, and Generic RGB. Copy & paste band–wavelength columns directly from Excel (`Ctrl+V`) or drag-and-drop an ENVI `.hdr` file to auto-match bands.
- **Hyperspectral-Ready Streaming Engine** — reads only the 2–3 bands needed for masking, frees memory immediately, and streams multi-band GeoTIFF output in compressed chunks (`LZW`/`DEFLATE`, tiled, `BIGTIFF=IF_SAFER`), keeping memory low even on 164–300 band cubes.
- **Automatic Hardware Resource Scheduling** — automatically detects CPU cores and available RAM at runtime to maximize multi-process + OpenCV/GDAL/chunked multi-thread throughput with zero manual tuning.
- **~1s Quick Trial Preview** — test parameters on a downsampled preview before launching a full batch.
- **Formal Bilingual Desktop App** — understated light/dark themes following Windows, instant **Language** menu (`English` / `中文`), wheel-scroll protection on spinboxes/combos, and 100% offline local path redaction.

---

## Quick Scenario Presets (Beginner Guide)

| Photo Condition | Preset | Index & Key Settings |
|-----------------|--------|----------------------|
| Typical sunny farmland | **General Farmland** | `NDVI`, Standard Otsu (`margin=0.05`, `NIR=15%`) |
| Sparse seedlings / lots of soil | **Seedling / Bare Soil** | `OSAVI`, Standard Otsu (`margin=0.06`, `NIR=18%`) |
| Closed dense crop canopy | **Dense Closed Canopy** | `NDRE` (fallback `NDVI`), Adaptive high-canopy cap + Shadow recovery |
| Overcast / strong canopy shadows | **Heavy Shadows** | `NDVI`, Adaptive (`margin=0.02`, `NIR=5%`) + Shadow recovery (`4 px`) |
| Irrigated dark wet soil / glints | **Dark Wet Soil** | `NDVI`, Strict (`margin=0.07`, `NIR=25%`, `min_px=80`) |
| Yellowing / late stage / red soil | **Yellowing / Red Soil** | `GNDVI`, Adaptive protection |
| Green/magenta fringes on leaf edges | **Band Misalignment Fix** | `NDVI` + Red→NIR ECC Registration + Green Artifact Removal |
| Cubert ULTRIS X20P cube | **Hyperspectral X20P** | Auto-loads 164-band `350–1002 nm` table + Adaptive protection |
| Normal RGB drone photo (no NIR) | **Standard RGB UAV** | Generic 3-band RGB + `ExG` index (`NIR=0`) |

---

## Supported Sensors & Formats

- **Formats**: GeoTIFF (`.tif`, `.tiff`) and ENVI hyperspectral cubes (`.bsq`, `.bil`, `.bip`, `.img`, `.dat` with sidecar `.hdr`).
- **Built-in Sensor Presets (14)**:
  `DJI M3M` · `Cubert ULTRIS X20P (164 bands)` · `DJI P4M` · `MicaSense RedEdge-MX/P` · `MicaSense Altum/PT` · `MicaSense Dual (10-band)` · `Parrot Sequoia` · `Sentera 6X` · `Headwall Nano-Hyperspec (270 bands)` · `Specim FX10 (224 bands)` · `Resonon Pika L (281 bands)` · `Sentinel-2 (4-band)` · `Generic RGB+NIR` · `Generic RGB (3-band)` · `Custom (Excel Paste / .hdr)`

---

## Quick Start

### Option 1: Portable Windows `.exe` (Recommended)

Download the latest `VegExtract-v*-win64.zip` from [GitHub Releases](https://github.com/panpyy123/DJI_M3M-Vegetation-Background-Cleaner/releases), extract it, and double-click `VegExtract.exe`. No Python needed.

### Option 2: Run from Source (GUI)

```bash
pip install -r requirements.txt
python main.py
```

### Option 3: Command Line (Batch & Automation)

```bash
# Default DJI M3M batch (auto hardware scheduling)
python -m tifclean /path/to/tifs

# Cubert X20P 164-band hyperspectral with NDRE dense-canopy preset
python -m tifclean /path/to/x20p_cubes --sensor cubert_x20p --scene dense_canopy -o /path/to/out

# Custom hyperspectral sensor via ENVI .hdr file
python -m tifclean /path/to/cubes --hdr wavelengths.hdr --index osavi

# Standard 3-band RGB drone photos (no NIR needed)
python -m tifclean /path/to/rgb_photos --scene rgb_drone

# Inspect all CLI flags
python -m tifclean --help
```

---

## Outputs

Every batch produces inside `<input>/tif_clean` (or your chosen output directory):

1. **`<name>_cleaned.tif`** — Soil-removed GeoTIFF matching input bit depth & band count, with band descriptions/wavelength tags preserved and an embedded TIFF internal mask.
2. **`<name>_overview.png` & `<name>_preview.png`** — Fast downsampled 3-panel diagnostic overview (`Index / Mask / Result`) and grayscale preview.
3. **`vegextract_summary.csv`** — Ready-to-analyze table recording vegetation coverage (%), index & Otsu threshold, NIR floor, band indices, and elapsed time per file.

---

## Development & Automated Slim Releases

```bash
# Run full unit test suite
python -m pytest tests -q

# Run headless GUI smoke test
QT_QPA_PLATFORM=offscreen python scripts/gui_smoke.py
```

Pushing a version tag (e.g. `git tag v1.5.0 && git push origin v1.5.0`) triggers [`.github/workflows/release.yml`](.github/workflows/release.yml), which builds a clean Python 3.12 Windows portable bundle (~85 MB zipped, free of Conda MKL bloat), runs automated `--smoke` & `--selftest-batch` checks on the frozen `.exe`, and publishes the ZIP + `SHA256SUMS.txt` directly to GitHub Releases.

---

## Citation & License

If VegExtract helps your research, please consider starring the repository and citing it via [`CITATION.cff`](CITATION.cff):

```bibtex
@software{pan_vegextract_2026,
  author  = {Pan, Yanyu},
  title   = {VegExtract: Multi/Hyperspectral and RGB Vegetation Extraction Tool},
  version = {1.5.0},
  year    = {2026},
  license = {MIT},
  url     = {https://github.com/panpyy123/DJI_M3M-Vegetation-Background-Cleaner}
}
```

Released under the [MIT License](LICENSE) © 2026 Pan Yanyu.
