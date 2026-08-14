# VegExtract · Multispectral TIF Vegetation Extraction

[中文](README.md) | English

[![Tests](https://github.com/panpyy123/DJI_M3M-Vegetation-Background-Cleaner/actions/workflows/tests.yml/badge.svg)](https://github.com/panpyy123/DJI_M3M-Vegetation-Background-Cleaner/actions)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

A vegetation extraction tool for DJI M3M UAV multispectral imagery, based on
**NDVI Otsu thresholding + an NIR percentile floor** — it removes the soil
background and keeps only the vegetation. Refactored from the original
`tif_file.py` script into a production-grade desktop application with a
graphical interface, batch processing, live progress, logging, previews,
parameter presets, and a portable Windows exe.

![Screenshot](assets/ui_preview.png)

## Features

- **Vegetation extraction**: adaptive NDVI Otsu threshold + NIR percentile
  floor to remove soil and retain vegetation (algorithm identical to the
  original `tif_file.py`)
- **Two masking methods**: `tif_file111` (same as the original script) /
  adaptive with high-canopy protection
- **Advanced options**: Red→NIR band registration, shadow-leaf recovery,
  green-fringe / shadow-artifact removal
- **Batch processing**: multi-process parallelism (1–32 workers), per-file
  stage progress, cancel anytime
- **Output**: `<name>_cleaned.tif` (bit depth matches the input; the mask is
  embedded inside the TIFF) + PNG grayscale preview + a three-panel
  NDVI / mask / result overview
- **Bilingual UI**: switch instantly from the dedicated **Language** menu
  (the menu is always labeled "Language" regardless of the active language);
  the choice is remembered across restarts
- **Light/dark theme**: follows the Windows system dark mode by default,
  with a manual override under View → Theme
- **Privacy**: never connects to the network or uploads data; local paths in
  the UI and logs are automatically redacted (the user folder is shown as `~`,
  the config folder as `%APPDATA%`)
- **Engineering**: parameter validation, config & preset persistence, rolling
  file logs, 44 unit tests, GitHub Actions CI, automatic fallback to serial
  processing when a process pool is unavailable

## Band layout (M3M orthomosaic)

| Band | Meaning |
|------|---------|
| 1 | Green |
| 2 | Red |
| 3 | RedEdge |
| 4 | NIR |
| 5 | Alpha |

## Quick start

### Option 1: GUI (recommended)

```powershell
# First-time dependency setup
python -m venv .venv --system-site-packages
.\.venv\Scripts\python -m pip install PySide6

# Launch
.\.venv\Scripts\python main.py
```

1. Click "Browse…" and pick the folder containing the source .tif images
2. Output is saved to `<input folder>\tif_clean` by default
3. Adjust the parameters as needed (defaults match the original script) and
   click "Start"
4. Double-click a file in the list to view its previews
5. Save frequently used parameter sets as presets

### Option 2: Command line

```powershell
python -m tifclean C:\path\to\tifs
python -m tifclean C:\path\to\tifs -o D:\out -j 4 --ndvi-margin 0.05
python -m tifclean --help
```

### Option 3: Portable exe

Run `scripts\build_exe.ps1`; the result is `dist\VegExtract\VegExtract.exe`.
Copy the whole folder to any 64-bit Windows 10/11 machine and run it — no
Python required. You can also zip the folder and attach it to a GitHub Release.

## Directory structure

```
VegExtract-github/
├── main.py                  # GUI entry point
├── tifclean/                # Main package
│   ├── core/processing.py   # Core algorithm (parameterized port of tif_file.py)
│   ├── batch.py             # Multi-process batch + progress/cancel events + serial fallback
│   ├── preview.py           # Preview / overview image generation
│   ├── params.py            # Parameter validation & preset (de)serialization
│   ├── config.py            # Config persistence (%APPDATA%\VegExtract)
│   ├── i18n.py              # Chinese / English internationalization
│   ├── privacy.py           # Local-path redaction
│   ├── cli.py               # Command-line entry point
│   └── gui/                 # PySide6 UI (styles/themes/icons/worker thread)
├── tests/                   # 44 unit tests with synthetic imagery
├── assets/                  # Icons and screenshots
├── scripts/                 # Build scripts (build_exe.ps1, make_icon.py, ...)
├── .github/workflows/       # GitHub Actions CI (runs tests automatically)
└── VegExtract.spec          # PyInstaller config (includes size-trimming filters)
```

## Tests

```powershell
.\.venv\Scripts\python -m pip install pytest
.\.venv\Scripts\python -m pytest tests -q
```

Once pushed to GitHub, `.github/workflows/tests.yml` runs the tests on every
push automatically.

## Packaging

```powershell
.\.venv\Scripts\python -m pip install pyinstaller
.\scripts\build_exe.ps1        # or
.\.venv\Scripts\python -m PyInstaller --noconfirm --clean VegExtract.spec
```

The result is the `dist\VegExtract\` folder (onedir, ~290 MB, including the
GDAL/PROJ runtime).

## Pushing to GitHub

```powershell
# After the repository has been initialized, everyday pushes are just:
git push

# Starting from scratch (when not initialized yet):
git init
git add .
git commit -m "VegExtract: NDVI-Otsu multispectral vegetation extraction"
git branch -M main
git remote add origin https://github.com/panpyy123/DJI_M3M-Vegetation-Background-Cleaner.git
git push -u origin main
```

- Prebuilt executables are not committed (excluded by `.gitignore`); build
  them locally and attach to the **Releases** page for distribution.
- The repository ships with the MIT license; edit the first line of `LICENSE`
  to change the attribution.

## Troubleshooting

| Symptom | Adjustment |
|---------|------------|
| Too much / too little vegetation extracted | Tune "NDVI margin" or "NIR percentile" |
| Green/magenta fringes on leaf edges | Enable "Band registration" + "Green artifact removal" |
| Canopy shadows wrongly removed | Enable "Shadow leaf recovery" (2–5 px) |
| Many tiny fragments remain | Raise "Min. component" |
| Low memory / very large images | Keep "Parallel processes" at 1 |
| Too little vegetation on overall bright canopies | Switch the method to "Adaptive (high-canopy protection)" |

## Known notes

- Processing a large image (>2 GB) in full requires 12 GB+ of RAM and takes
  minutes.
- The PySide6 6.11 shibokensupport signature-loader conflict with `six.moves`
  is avoided by neutralizing that hook at startup.
- In restricted environments (e.g., sandboxes) where multi-processing is
  unavailable, processing falls back to serial mode automatically with a
  notice; results are unaffected.
- Bundle size: unused Qt modules, OpenCV video I/O and modern PIL format
  plugins are stripped in `VegExtract.spec`; the OpenBLAS library required by
  numpy cannot be removed.

## License

[MIT](LICENSE) © 2026 Pan Yanyu
