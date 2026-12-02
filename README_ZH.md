# VegExtract · 多光谱 / 高光谱 / RGB 植被提取软件

[English](README.md) | **简体中文**

[![Tests](https://github.com/panpyy123/DJI_M3M-Vegetation-Background-Cleaner/actions/workflows/tests.yml/badge.svg)](https://github.com/panpyy123/DJI_M3M-Vegetation-Background-Cleaner/actions/workflows/tests.yml)
[![Release](https://img.shields.io/github/v/release/panpyy123/DJI_M3M-Vegetation-Background-Cleaner?display_name=tag)](https://github.com/panpyy123/DJI_M3M-Vegetation-Background-Cleaner/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-3b556e.svg)](LICENSE)

> **面向无人机多光谱、高光谱（164~300+ 波段）与普通 RGB 航拍影像的一键去土留绿桌面与命令行工具——纯离线、流式低内存、开箱即用。**

![VegExtract 界面预览](assets/ui_preview.png)

---

## 核心特性

- **5 种分割植被指数**：
  - **NDVI**（`Red + NIR`）：通用默认，适合大多数晴天多光谱农田
  - **OSAVI**（`Red + NIR`，自适应量纲）：苗期/土壤占比大时强力抑制土壤背景干扰
  - **NDRE**（`RedEdge + NIR`）：利用红边波段，解决高密度茂密冠层 NDVI 饱和问题
  - **GNDVI**（`Green + NIR`）：对轻度黄化、生育后期与红壤背景更稳健
  - **ExG**（`2G - R - B`，无需 NIR）：直接兼容**普通 3 波段 RGB 可见光无人机**照片
- **9 种新手一键场景预设**：按照片实际状态直接选择（通用农田 / 苗期裸土 / 封行期茂密冠层 / 强阴影阴天 / 暗色湿土 / 轻度黄化 / 绿边彩边修复 / 高光谱 X20P / 普通 RGB 无人机），无需懂算法细节也能快速出图。
- **14 种主流传感器预设 + Excel 波长粘贴 + ENVI `.hdr` 导入**：内置 **Cubert ULTRIS X20P（164 波段 350–1002 nm）**、大疆 M3M/P4M、MicaSense RedEdge/Altum/Dual、Parrot Sequoia、Sentera 6X、Headwall Nano、Specim FX10、Resonon Pika L、Sentinel-2 与普通 RGB 相机；支持从 Excel 复制波长表直接 `Ctrl+V` 粘贴或拖入 `.hdr` 文件，一键按波长自动匹配波段。
- **高光谱流式低内存引擎**：支持多波段 GeoTIFF 与带 `.hdr` 的 ENVI 高光谱格式（`.bsq/.bil/.bip/.img/.dat`），按需仅读计算波段、分块/分波段流式多线程写出，保留位深、波长标签与内部掩膜。
- **全自动智能资源调度**：自动探测 CPU 核数与可用内存并尽量拉满并发（单图满核多线程，批量自动分配多进程 × 多线程），无需手动设置性能参数。
- **1 秒快速试算**：一键降采样试算当前参数/指数效果，实时预览调参。
- **正式克制界面 & 中英双语 & 隐私脱敏**：低饱和石板灰蓝深浅主题、独立 `Language` 菜单即时切换、禁用滚轮误改数值框、纯离线不联网。

---

## 新手场景预设速查表

| 照片状态 | 推荐场景预设 | 自动配置的指数与关键策略 |
|----------|--------------|--------------------------|
| 常规晴天多光谱农田 | **通用农田** | `NDVI` + 标准 Otsu（余量 0.05，NIR 15%） |
| 幼苗小、裸土面积大 | **苗期 / 土壤占比大** | `OSAVI` 抗土壤背景干扰（余量 0.06，NIR 18%） |
| 封行期、冠层茂密重叠 | **封行期 / 高密度茂密冠层** | `NDRE`（无红边回退 NDVI）+ 高冠层保护 + 阴影恢复 |
| 阴天、树荫或垄沟阴影重 | **强阴影 / 阴天 / 低太阳角** | `NDVI` + 自适应保护 + 阴影恢复（4 px） |
| 刚灌溉、黑湿土或水洼反光 | **暗色湿土 / 灌溉后** | `NDVI` + 高 NIR 下限（25%）+ 严格余量（0.07） |
| 作物轻度发黄或红土背景 | **轻度黄化 / 成熟后期** | `GNDVI` + 自适应保护 |
| 叶片边缘绿边/紫色彩边 | **叶片边缘绿边/紫边** | `NDVI` + Red→NIR 波段配准 + 绿色污染清除 |
| Cubert X20P 164 波段高光谱 | **高光谱 Cubert X20P** | 自动加载 350–1002 nm 波长表 + 自适应保护 |
| 普通消费级无人机 RGB 照片 | **普通 RGB 可见光无人机** | 3 波段 RGB + `ExG` 过绿指数（无需 NIR） |

---

## 快速开始

### 方式一：下载免安装 Windows exe（推荐）

前往 [GitHub Releases](https://github.com/panpyy123/DJI_M3M-Vegetation-Background-Cleaner/releases) 下载最新版 `VegExtract-v*-win64.zip`（由 GitHub Actions 基于官方 Python 3.12 瘦身构建，约 85 MB），解压后双击 `VegExtract.exe` 即可使用。

### 方式二：源码启动 GUI

```powershell
pip install -r requirements.txt
python main.py
```

### 方式三：命令行批处理

```powershell
# 默认大疆 M3M（全自动硬件调度）
python -m tifclean C:\path\to\tifs

# 高光谱 X20P + 封行期茂密冠层（NDRE）
python -m tifclean C:\path\to\x20p --sensor cubert_x20p --scene dense_canopy -o D:\out

# 自定义 .hdr 波长文件 + 苗期 OSAVI 抗土壤干扰
python -m tifclean C:\path\to\cubes --hdr 350-1000.hdr --index osavi

# 普通 3 波段 RGB 无人机航拍图（无需 NIR）
python -m tifclean C:\path\to\rgb_photos --scene rgb_drone

# 查看全部命令行选项
python -m tifclean --help
```

---

## 输出说明

处理结果默认保存在 `<输入目录>\tif_clean`：

1. **`<原名>_cleaned.tif`**：去土留绿后的 GeoTIFF（保留原位深、波段数、波段描述/波长标签，掩膜内嵌在 TIFF 内部）。
2. **`<原名>_overview.png` 与 `<原名>_preview.png`**：降采样三栏质检概览图（指数 / 掩膜 / 结果）与灰度预览图。
3. **`vegextract_summary.csv`**：每张影像的植被覆盖占比（%）、所选指数、Otsu 阈值、NIR 下限、波段配置与耗时汇总表。

---

## 自动化测试与瘦身 Release

```powershell
python -m pytest tests -q
python scripts\gui_smoke.py
```

推送版本标签（如 `git tag v1.5.0 && git push origin v1.5.0`）会自动触发 [`.github/workflows/release.yml`](.github/workflows/release.yml)，在 `windows-latest` 上通过干净的官方 Python 3.12 构建免安装瘦身 zip（约 85 MB）、自动运行单元测试与 exe 双重自检并发布到 GitHub Releases。

---

## 许可证

[MIT](LICENSE) © 2026 Pan Yanyu
