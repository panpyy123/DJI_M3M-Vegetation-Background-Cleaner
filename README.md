# VegExtract · 多光谱 TIF 植被提取软件

[中文](README.md) | [English](README_EN.md)

[![Tests](https://github.com/panpyy123/DJI_M3M-Vegetation-Background-Cleaner/actions/workflows/tests.yml/badge.svg)](https://github.com/panpyy123/DJI_M3M-Vegetation-Background-Cleaner/actions)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

基于 **NDVI Otsu + NIR 下限** 的 M3M 无人机多光谱影像植被提取软件（去土留绿）。
由 `tif_file.py` 脚本重构而来的成熟桌面软件：图形界面、批量处理、实时进度、
日志、预览图查看、参数预设，并可打包为免安装 Windows exe。

![界面截图](assets/ui_preview.png)

## 功能

- **植被提取**：NDVI Otsu 自适应阈值 + NIR 百分位下限，去除土壤保留植被
  （算法与原脚本 `tif_file.py` 完全一致）
- **两种主掩膜方法**：`tif_file111`（与原脚本一致）/ 自适应高冠层保护
- **高级选项**：Red→NIR 波段配准、阴影叶片恢复、绿色彩边/阴影污染清除
- **批量处理**：多进程并行（1~32 进程）、逐文件阶段进度、随时取消
- **输出**：`<原名>_cleaned.tif`（位深与输入一致，掩膜写入 TIFF 内部）
  + PNG 灰度预览图 + NDVI/掩膜/结果三栏概览图
- **中英文界面**：独立 **Language** 菜单即时切换（菜单标题任何语言下均显示
  "Language"），重启后记忆
- **深浅主题**：默认跟随 Windows 系统深色模式，「视图 → 主题」可手动覆盖
- **隐私保护**：不联网、不上传数据；界面与日志中的本机路径自动脱敏
  （用户目录显示为 `~`，配置目录显示为 `%APPDATA%`）
- **工程化**：参数校验、配置与预设持久化、滚动日志、44 项单元测试、
  GitHub Actions CI、进程池不可用时自动降级串行

## 波段约定（M3M 正射镶嵌图）

| Band | 含义 |
|------|------|
| 1 | Green |
| 2 | Red |
| 3 | RedEdge |
| 4 | NIR |
| 5 | Alpha |

## 快速开始

### 方式一：图形界面（推荐）

```powershell
# 首次安装依赖
python -m venv .venv --system-site-packages
.\.venv\Scripts\python -m pip install PySide6

# 启动
.\.venv\Scripts\python main.py
```

1. 点击「浏览…」选择存放原始 .tif 影像的输入目录
2. 输出默认保存到 `<输入目录>\tif_clean`
3. 按需调整参数（默认与原脚本一致），点击「开始处理」
4. 双击文件列表中的文件名查看预览图
5. 可把常用参数保存为预设

### 方式二：命令行

```powershell
python -m tifclean C:\path\to\tifs
python -m tifclean C:\path\to\tifs -o D:\out -j 4 --ndvi-margin 0.05
python -m tifclean --help
```

### 方式三：免安装 exe

运行 `scripts\build_exe.ps1`，产物在 `dist\VegExtract\VegExtract.exe`，
整个文件夹拷贝到任意 Windows 10/11 64 位电脑即可运行（无需 Python）。
也可把该文件夹压缩后作为 GitHub Release 的附件发布。

## 目录结构

```
VegExtract-github/
├── main.py                  # GUI 启动入口
├── tifclean/                # 主包
│   ├── core/processing.py   # 核心算法（参数化移植自 tif_file.py）
│   ├── batch.py             # 多进程批量 + 进度/取消事件 + 串行降级
│   ├── preview.py           # 预览图/概览图生成
│   ├── params.py            # 参数校验与预设序列化
│   ├── config.py            # 配置持久化（%APPDATA%\VegExtract）
│   ├── i18n.py              # 中英文国际化
│   ├── privacy.py           # 路径脱敏
│   ├── cli.py               # 命令行入口
│   └── gui/                 # PySide6 界面（样式/主题/图标/后台线程）
├── tests/                   # 44 项单元测试与合成数据测试
├── assets/                  # 图标与界面截图
├── scripts/                 # 构建脚本（build_exe.ps1、make_icon.py 等）
├── .github/workflows/       # GitHub Actions CI（自动跑测试）
└── VegExtract.spec          # PyInstaller 配置（含体积瘦身过滤）
```

## 测试

```powershell
.\.venv\Scripts\python -m pip install pytest
.\.venv\Scripts\python -m pytest tests -q
```

推送到 GitHub 后，`.github/workflows/tests.yml` 会在每次 push 自动运行测试。

## 打包

```powershell
.\.venv\Scripts\python -m pip install pyinstaller
.\scripts\build_exe.ps1        # 或
.\.venv\Scripts\python -m PyInstaller --noconfirm --clean VegExtract.spec
```

产物为 `dist\VegExtract\` 文件夹（onedir，约 290 MB，含 GDAL/PROJ 运行时）。

## 上传到 GitHub

```powershell
# 已初始化过仓库后，日常推送只需：
git push

# 若从零开始（未初始化时）：
git init
git add .
git commit -m "VegExtract: NDVI-Otsu multispectral vegetation extraction"
git branch -M main
git remote add origin https://github.com/panpyy123/DJI_M3M-Vegetation-Background-Cleaner.git
git push -u origin main
```

- 预编译 exe 不纳入仓库（.gitignore 已排除），建议打包后上传到
  **Releases** 页面作为附件分发；
- 仓库默认附带 MIT 许可证，署名请编辑 `LICENSE` 第一行。

## 常见问题

| 现象 | 调整 |
|------|------|
| 植被提取过多/过少 | 「NDVI 余量」或「NIR 百分位」 |
| 叶片边缘有绿色/紫色彩边 | 勾选「波段配准」+「绿色污染清除」 |
| 冠层阴影被误删 | 勾选「阴影叶片恢复」（2~5 像素） |
| 大量小碎片 | 增大「最小连通域」 |
| 内存紧张/影像超大 | 「并行进程数」保持 1 |
| 冠层整体偏亮时植被过少 | 分割方法切换为「自适应（高冠层保护）」 |

## 已知说明

- 整幅处理大影像（>2GB）需 12GB+ 内存，处理时间以分钟计。
- PySide6 6.11 的 shibokensupport 签名加载器与 six.moves 冲突问题已在
  启动时中和该钩子规避。
- 在受限环境（如沙箱）中多进程不可用时自动退回串行处理并给出提示，
  结果不受影响。
- 打包体积：未使用的 Qt 模块、OpenCV 视频 I/O、PIL 现代格式插件已在
  `VegExtract.spec` 中剔除；numpy 依赖的 OpenBLAS 不可剔除。

## 许可证

[MIT](LICENSE) © 2026 Pan Yanyu
