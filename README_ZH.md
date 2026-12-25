# VegExtract · 多光谱 / 高光谱 / RGB 植被提取软件

[English](README.md) | **简体中文**

[![Tests](https://github.com/panpyy123/DJI_M3M-Vegetation-Background-Cleaner/actions/workflows/tests.yml/badge.svg)](https://github.com/panpyy123/DJI_M3M-Vegetation-Background-Cleaner/actions/workflows/tests.yml)
[![Release](https://img.shields.io/github/v/release/panpyy123/DJI_M3M-Vegetation-Background-Cleaner?display_name=tag)](https://github.com/panpyy123/DJI_M3M-Vegetation-Background-Cleaner/releases)
[![License: PolyForm Noncommercial 1.0.0](https://img.shields.io/badge/License-PolyForm_Noncommercial_1.0.0-3b556e.svg)](LICENSE)

> **傻瓜式一键去土留绿桌面软件——支持无人机多光谱、高光谱（164~300+ 波段）与普通 RGB 航拍影像，下载解压即用，纯离线、免装 Python。**

![VegExtract 界面预览](assets/ui_preview.png)

---

## 下载与使用（仅需 3 步）

1. 前往 [**Releases 页面**](https://github.com/panpyy123/DJI_M3M-Vegetation-Background-Cleaner/releases) 下载最新版 `VegExtract-v*-win64.zip`。
2. 在 Windows 10/11（64 位）电脑上解压，直接双击 **`VegExtract.exe`** 启动。
3. 选择 **输入目录** → 选择你的 **相机/传感器型号** → 点击 **快速试算**（1 秒看效果）或 **开始处理**！（默认已开启**智能场景识别**，自动逐图适配。）

---

## 核心特性

- **逐图自动场景识别（v1.6.0 默认）**：自动分析每张影像的光谱直方图（全覆盖闭冠 / 成熟/倒伏混杂作物 / 成熟黄化 / 苗期裸土 / 暗湿垄沟 / 强阴影 / 绿边错位 / 常规农田 / RGB），采用**土壤锚定截断 Otsu** 防止周边高 NDVI 树林把阈值拉高误删试验区，同时避免盲切暗尾误伤低氮/黄化作物；针对成熟/倒伏混杂场景，自动启用**像素级多光谱（含红边）去黑边阴影与除草**，无粗块形态学失真并完整保留黄化、高氮及倒伏冠层。需要精确控制时也可切换**手动固定阈值**模式。
- **5 种分割植被指数**（按需自动或手动切换）：
  - **NDVI**（`Red + NIR`）：通用默认，适合大多数晴天多光谱农田
  - **OSAVI**（`Red + NIR`，自适应量纲）：苗期/裸土占比大时强力抑制土壤背景干扰
  - **NDRE**（`RedEdge + NIR`）：利用红边波段，解决高密度茂密冠层 NDVI 饱和问题
  - **GNDVI**（`Green + NIR`）：对轻度黄化、生育后期或红壤背景更稳健
  - **ExG**（`2G - R - B`，无需 NIR）：直接兼容**普通 3 波段 RGB 无人机**航拍照片
- **10 种预设（1 智能自动 + 9 手动照片状态预设）+ 按图勾选分批处理**（支持勾选单张图、**全选**、**仅选未处理**，处理完成后自动标注「✓ 已处理」并取消勾选，方便同一文件夹里不同照片分别套用不同预设）：

| 照片状态 | 场景预设 | 自动策略 |
|----------|----------|----------|
| 混合批次 / 新手默认 | **智能场景识别（推荐）** | 逐图识别场景 + 土壤锚定 Otsu + 智能 NIR 下限 |
| 成熟期/倒伏期混杂杂草与阴影 | **成熟/倒伏期作物去阴影除草** | 像素级多光谱（含红边）+ 局部亮度去黑边阴影与杂草抑制（保黄化、高氮及倒伏冠层，无扭曲失真） |
| 常规晴天多光谱农田 | **通用农田** | `NDVI` + 标准 Otsu（余量 0.07，NIR 18%） |
| 垄沟暗紫土/阴影土残留多 | **强力深度去土** | `OSAVI` + 严格余量（0.14）+ 高 NIR 下限（32%）+ 绿污染清除 |
| 幼苗小、裸土面积大 | **苗期 / 土壤占比大** | `OSAVI` 抗土壤背景干扰（余量 0.10，NIR 24%） |
| 封行期、冠层茂密重叠 | **封行期 / 高密度茂密冠层** | `NDRE`（无红边回退 NDVI）+ 高冠层保护（余量 0.06，NIR 20%） |
| 阴天、树荫或垄沟阴影重 | **强阴影 / 阴天 / 低太阳角** | `NDVI` + 自适应保护 + 阴影恢复（3 px） |
| 刚灌溉、黑湿土或水洼反光 | **暗色湿土 / 灌溉后** | `OSAVI` + 高 NIR 下限（30%）+ 严格余量（0.11） |
| 作物轻度发黄或红土背景 | **轻度黄化 / 成熟后期** | `GNDVI` + 标准 Otsu（余量 0.06，NIR 20%） |
| 叶片边缘绿边/紫色彩边 | **叶片边缘绿边/紫边** | `NDVI` + Red→NIR 波段配准 + 绿色污染清除 |

- **清理后地面背景透明**（默认开启）：RGB / 5 波段 M3M 自动写入 Alpha 透明通道，多光谱/高光谱自动设置显式 NoData（浮点用 NaN，整型用 0）与 TIFF 内部掩膜，预览 PNG 同步输出 RGBA 透明底图。

- **14 种主流相机/传感器预设 + Excel 粘贴波长 + `.hdr` 导入**：
  - 内置 **大疆 M3M**、**Cubert ULTRIS X20P（164 波段 350–1002 nm）**、**大疆 P4M**、**MicaSense RedEdge-MX/P / Altum / Dual（10 波段）**、**Parrot Sequoia**、**Sentera 6X**、**Headwall Nano（270 波段）**、**Specim FX10（224 波段）**、**Resonon Pika L（281 波段）**、**Sentinel-2**、**通用 RGB+NIR** 与 **普通 RGB 无人机（3 波段）**。
  - 点击「波段波长表」可直接从 **Excel 复制粘贴（`Ctrl+V`）** 波长表，或直接将 ENVI `.hdr` 文件拖进窗口自动匹配波段。
- **高光谱流式低内存 & 全自动硬件满载加速**：
  - 支持 GeoTIFF（`.tif/.tiff`）与带 `.hdr` 的 ENVI 高光谱（`.bsq/.bil/.bip/.img/.dat`），按需读波段并流式压缩写出；
  - 自动探测本机 CPU 核数与内存，无需手动调线程或进程数，性能强自动拉满多核，低配电脑自动稳步运行不爆内存。
- **正式克制界面 & 中英双语 & 纯离线**：低饱和石板灰蓝深浅主题、独立 `Language` 菜单随时切中英文、绝不联网上传数据。

---

## 输出说明

处理结果默认保存在 `<输入目录>\tif_clean`：

1. **`<原名>_cleaned.tif`**：去土留绿后的 GeoTIFF（保留原位深、波段数、波长标签，掩膜内嵌在 TIFF 内部）。
2. **`<原名>_overview.png` 与 `<原名>_preview.png`**：三栏质检概览图（指数 / 掩膜 / 结果）与灰度预览图。
3. **`vegextract_summary.csv`**：每张影像的识别场景、植被覆盖占比（%）、所选指数、Otsu 阈值、NIR 下限与耗时汇总表。

---

## 许可证

[PolyForm Noncommercial License 1.0.0](LICENSE) © 2026 Pan Yanyu

允许出于非商业目的（个人使用、科研、教学等）自由使用、复制、修改、合并、发布及基于本项目开发新软件；**禁止任何商业用途、转卖及再许可（sublicensing）**。如需商业授权，请联系作者获取书面许可。

`Required Notice: Copyright (c) 2026 Pan Yanyu (https://github.com/panpyy123/DJI_M3M-Vegetation-Background-Cleaner)`
