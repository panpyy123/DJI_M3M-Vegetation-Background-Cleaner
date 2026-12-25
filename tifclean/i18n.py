"""国际化（i18n）：中英文界面切换。

纯 Python 实现（不依赖 Qt），CLI 与 GUI 共用：
- set_language / get_language  切换与读取当前语言
- tr(key, *args)               按当前语言取词条并格式化
- method_label / stage_label   动态标签辅助函数
"""
from __future__ import annotations

__all__ = [
    "LANG_ZH", "LANG_EN", "SUPPORTED", "LANG_LABELS",
    "default_language", "set_language", "get_language",
    "tr", "method_label", "stage_label", "perf_label", "index_label",
    "detected_scene_label",
]

LANG_ZH = "zh"
LANG_EN = "en"
SUPPORTED = (LANG_ZH, LANG_EN)

# 语言名各自用本语言显示（语言菜单惯例）
LANG_LABELS = {LANG_ZH: "中文", LANG_EN: "English"}

_current: str | None = None

STRINGS: dict[str, dict[str, str]] = {
    # ---------------- 应用 ----------------
    "app.title": {"zh": "VegExtract · 多光谱/高光谱植被提取  v{0}",
                  "en": "VegExtract · Multi/Hyperspectral Vegetation Extraction  v{0}"},
    "app.brand": {"zh": "VegExtract · 植被提取",
                  "en": "VegExtract · Vegetation Extraction"},
    "app.subtitle": {"zh": "去土留绿 · 多光谱 / 高光谱 NDVI-Otsu 自动分割",
                     "en": "Soil removal, vegetation kept · Multi/Hyperspectral NDVI-Otsu"},

    # ---------------- 菜单 ----------------
    "menu.file": {"zh": "文件(&F)", "en": "&File"},
    "menu.view": {"zh": "视图(&V)", "en": "&View"},
    "menu.help": {"zh": "帮助(&H)", "en": "&Help"},
    "menu.choose_input": {"zh": "选择输入文件夹…", "en": "Choose Input Folder…"},
    "menu.choose_output": {"zh": "选择输出文件夹…", "en": "Choose Output Folder…"},
    "menu.open_output": {"zh": "打开输出文件夹", "en": "Open Output Folder"},
    "menu.refresh": {"zh": "刷新文件列表", "en": "Refresh File List"},
    "menu.quit": {"zh": "退出", "en": "Exit"},
    "menu.usage": {"zh": "使用说明…", "en": "User Guide…"},
    "menu.about": {"zh": "关于…", "en": "About…"},
    "menu.language": {"zh": "语言", "en": "Language"},
    "menu.theme": {"zh": "主题", "en": "Theme"},
    "theme.auto": {"zh": "跟随系统", "en": "Follow System"},
    "theme.light": {"zh": "浅色", "en": "Light"},
    "theme.dark": {"zh": "深色", "en": "Dark"},

    # ---------------- 目录 ----------------
    "group.dirs": {"zh": "目录", "en": "Directories"},
    "dir.input": {"zh": "输入目录", "en": "Input folder"},
    "dir.input_ph": {"zh": "存放 .tif / ENVI 高光谱影像的文件夹",
                     "en": "Folder containing .tif or ENVI hyperspectral files"},
    "dir.output": {"zh": "输出目录", "en": "Output folder"},
    "dir.output_ph": {"zh": "默认 <输入目录>\\tif_clean",
                      "en": "Defaults to <input>\\tif_clean"},
    "dir.auto_output": {"zh": "自动使用 <输入目录>\\tif_clean",
                        "en": "Auto-use <input>\\tif_clean"},
    "btn.browse": {"zh": "浏览…", "en": "Browse…"},

    # ---------------- 文件列表 ----------------
    "group.files": {"zh": "文件列表（双击查看预览）",
                    "en": "File List (double-click to preview)"},
    "table.name": {"zh": "文件名", "en": "Name"},
    "table.status": {"zh": "状态", "en": "Status"},
    "table.veg_pct": {"zh": "植被占比", "en": "Veg %"},
    "table.size": {"zh": "大小", "en": "Size"},
    "files.none_yet": {"zh": "尚未选择输入目录", "en": "No input folder selected yet"},
    "files.input_missing": {
        "zh": "输入目录不存在，请先选择存放遥感影像的文件夹",
        "en": "Input folder does not exist. Please select a folder with imagery."},
    "files.empty": {"zh": "该目录下没有可处理的 .tif 或 ENVI 高光谱文件",
                    "en": "No processable .tif or ENVI hyperspectral files here."},
    "files.found": {"zh": "发现 {0} 个待处理文件",
                    "en": "Found {0} files to process"},
    "files.total": {"zh": "共 {0} 个文件，合计 {1}",
                    "en": "{0} files, {1} in total"},
    "files.summary_selected": {
        "zh": "共 {0} 个文件 · 已勾选 {1} 个 · 已处理 {2} 个（合计 {3}）",
        "en": "{0} files · {1} selected · {2} done ({3} total)"},
    "files.select_all": {"zh": "全选", "en": "Select All"},
    "files.select_pending": {"zh": "仅选未处理", "en": "Select Unprocessed"},

    # ---------------- 传感器与波段 ----------------
    "group.sensor": {"zh": "传感器与波段选择（多光谱 / 高光谱）",
                     "en": "Sensor & Band Selector (Multi / Hyperspectral)"},
    "sensor.preset": {"zh": "设备预设", "en": "Sensor preset"},
    "sensor.custom": {"zh": "自定义波段 / Excel 粘贴 / .hdr",
                      "en": "Custom bands / Excel paste / .hdr"},
    "band.red": {"zh": "Red", "en": "Red"},
    "band.nir": {"zh": "NIR", "en": "NIR"},
    "band.green": {"zh": "Green", "en": "Green"},
    "band.rededge": {"zh": "RedEdge", "en": "RedEdge"},
    "band.blue": {"zh": "Blue", "en": "Blue"},
    "band.selector_btn": {"zh": "波段波长表 / Excel 粘贴 / .hdr…",
                          "en": "Wavelength Table / Excel Paste / .hdr…"},
    "band.summary": {"zh": "当前波段：{0}  |  {1}  |  {2}（已加载 {3} 个波长）",
                     "en": "Active: {0}  |  {1}  |  {2} ({3} wavelengths)"},
    "band.summary_no_wl": {"zh": "当前波段：{0}  |  {1}  |  {2}",
                           "en": "Active: {0}  |  {1}  |  {2}"},

    # ---------------- 新手场景一键预设 ----------------
    "group.scene": {"zh": "快速场景预设（按照片状态一键选择）",
                    "en": "Quick Scenario Presets (Pick by Photo Condition)"},
    "scene.label": {"zh": "照片场景", "en": "Scenario"},
    "scene.placeholder": {"zh": "— 选择符合当前照片状态的场景 —",
                          "en": "— Choose a preset matching your photos —"},
    "scene.auto": {"zh": "智能场景识别 · 逐图自动适配（推荐）",
                   "en": "Smart Scene Recognition · Auto Per-Image (Recommended)"},
    "scene.auto.desc": {
        "zh": "自动分析每张影像的光谱直方图（全覆盖闭冠 / 成熟黄化 / 苗期裸土 / 暗湿垄沟 / 强阴影 / 彩边等），自动选择指数与土壤锚定阈值，防止周边树木拉高阈值误删试验区。",
        "en": "Automatically diagnoses each image (closed canopy, yellowing crop, seedling, dark wet furrows, shadows, fringes) and picks optimal index, soil-anchored threshold, and NIR floor."},
    "scene.mature_row_crop": {"zh": "成熟/倒伏期作物去阴影除草（保冠层 · 无黑边）",
                              "en": "Mature / Lodged Crop · Crisp Leaf & Weed Removal"},
    "scene.mature_row_crop.desc": {
        "zh": "基于像素级多光谱（含红边）与局部亮度，保留黄化、高氮及倒伏冠层，去除叶片黑边阴影、杂草/林带与裸土道路，避免形状扭曲。",
        "en": "Uses pixel-native multispectral cues (incl. RedEdge) and local brightness to preserve yellowing, green, and lodged canopy while removing dark shadow outlines, weeds, trees, bare soil, and roads without distortion."},
    "scene.general": {"zh": "通用农田（晴天常规 · NDVI）",
                      "en": "General Farmland (Sunny · NDVI)"},
    "scene.general.desc": {"zh": "适合大多数晴天多光谱农田影像，平衡精度与速度。",
                           "en": "Default balanced setup for typical sunny multispectral imagery."},
    "scene.strict_clean": {"zh": "强力深度去土（彻底清除垄沟与阴影裸土）",
                           "en": "Deep Soil Removal (Aggressive Furrow & Shadow Clean)"},
    "scene.strict_clean.desc": {
        "zh": "针对垄沟暗紫土、阴影土残留严重的影像：采用 OSAVI + 严格余量 + 高 NIR 下限 + 绿污染清除。",
        "en": "For heavy residual furrow/shadow soil: OSAVI + strict margin + high NIR floor + green artifact removal."},
    "scene.seedling": {"zh": "苗期 / 土壤占比大（OSAVI 抗土壤干扰）",
                       "en": "Seedling / Mostly Bare Soil (OSAVI)"},
    "scene.seedling.desc": {"zh": "使用 OSAVI 指数抑制裸土背景干扰，适合出苗期与稀疏幼苗。",
                            "en": "Uses OSAVI to suppress bright/dark soil background on sparse seedlings."},
    "scene.dense_canopy": {"zh": "封行期 / 高密度茂密冠层（NDRE + 高冠层保护）",
                           "en": "Dense Closed Canopy (NDRE + High-Canopy Protection)"},
    "scene.dense_canopy.desc": {"zh": "采用红边 NDRE（无红边自动回退 NDVI）与自适应保护，防止 NDVI 饱和和误删冠层暗部。",
                                "en": "Uses RedEdge NDRE (falls back to NDVI) + adaptive cap to avoid saturation & shadow loss."},
    "scene.strong_shadow": {"zh": "强阴影 / 阴天 / 低太阳角（阴影叶片恢复）",
                            "en": "Heavy Shadows / Overcast (Shadow Recovery)"},
    "scene.strong_shadow.desc": {"zh": "降低 NIR 暗尾过滤并开启阴影叶片恢复，救回树荫或垄沟阴影中的叶片。",
                                 "en": "Relaxes NIR floor and expands shadow recovery to preserve shaded leaves."},
    "scene.wet_soil": {"zh": "暗色湿土 / 灌溉后 / 泥水反光（严格去土）",
                       "en": "Dark Wet Soil / Irrigated Field (Strict Soil Removal)"},
    "scene.wet_soil.desc": {"zh": "提高 NIR 下限与安全余量，强力剔除湿土、水洼和反光假阳性。",
                            "en": "Raises NIR floor and safety margin to filter wet soil & water glints."},
    "scene.yellowing": {"zh": "轻度黄化 / 成熟后期 / 红土背景（GNDVI）",
                        "en": "Yellowing / Late Growth / Red Soil (GNDVI)"},
    "scene.yellowing.desc": {"zh": "采用绿光 GNDVI + 自适应保护，在轻度黄化或红壤场景下更稳健。",
                             "en": "Uses GNDVI + adaptive protection for yellowing canopies or red-soil backgrounds."},
    "scene.green_fringe": {"zh": "叶片边缘绿边/紫边（波段错位修复）",
                           "en": "Green / Magenta Fringes (Band Misalignment Fix)"},
    "scene.green_fringe.desc": {"zh": "开启 Red→NIR 自动配准与绿色污染清除，消除多光谱拼接错位彩边。",
                                "en": "Enables Red→NIR registration and green-artifact removal for misaligned bands."},
    "log.scene_applied": {"zh": "已应用场景预设「{0}」",
                          "en": "Applied scenario preset: {0}"},

    # ---------------- 分割植被指数 ----------------
    "param.veg_index": {"zh": "分割指数", "en": "Veg. Index"},
    "index.ndvi": {"zh": "NDVI（通用默认 · Red + NIR）",
                   "en": "NDVI (Default · Red + NIR)"},
    "index.osavi": {"zh": "OSAVI（苗期抗土壤干扰 · Red + NIR）",
                    "en": "OSAVI (Soil-Adjusted for Seedlings · Red + NIR)"},
    "index.ndre": {"zh": "NDRE（茂密冠层防饱和 · RedEdge + NIR）",
                   "en": "NDRE (Dense Canopy · RedEdge + NIR)"},
    "index.gndvi": {"zh": "GNDVI（轻度黄化/红土 · Green + NIR）",
                    "en": "GNDVI (Yellowing / Red Soil · Green + NIR)"},
    "index.exg": {"zh": "ExG（普通 RGB 可见光 · 无需 NIR）",
                  "en": "ExG (Standard RGB · No NIR Needed)"},
    "tip.veg_index": {
        "zh": "选择用于区分植被与土壤的指数：\n"
              "· NDVI：经典通用\n"
              "· OSAVI：苗期/土壤占比大时抑制土壤干扰\n"
              "· NDRE：利用红边波段，解决高密度冠层 NDVI 饱和\n"
              "· GNDVI：对轻度黄化与红土背景更稳健\n"
              "· ExG：支持普通 3 波段 RGB 无人机影像（无需 NIR）",
        "en": "Vegetation index for soil/canopy separation:\n"
              "· NDVI: general default\n"
              "· OSAVI: suppresses soil background in seedling stages\n"
              "· NDRE: uses RedEdge to avoid NDVI saturation in dense canopies\n"
              "· GNDVI: robust for yellowing leaves or red soils\n"
              "· ExG: works on standard 3-band RGB UAV imagery (no NIR)"},

    # ---------------- 波段选择器对话框 ----------------
    "bs.title": {"zh": "波段选择器与波长表（支持 Excel 粘贴 & ENVI .hdr）",
                 "en": "Band Selector & Wavelength Table (Excel Paste & ENVI .hdr)"},
    "bs.hint": {
        "zh": "提示：可直接从 Excel 复制「波段号 + 波长(nm)」或单列波长，按 Ctrl+V 粘贴到下方表格；也可导入 .hdr 文件或加载设备预设。",
        "en": "Tip: Copy Band+Wavelength(nm) or a single wavelength column from Excel and press Ctrl+V, or import an ENVI .hdr file."},
    "bs.preset_label": {"zh": "快速载入设备:", "en": "Load sensor:"},
    "bs.paste_btn": {"zh": "从剪贴板粘贴 (Excel)", "en": "Paste from Clipboard (Excel)"},
    "bs.import_hdr": {"zh": "导入 .hdr…", "en": "Import .hdr…"},
    "bs.detect_file": {"zh": "读取影像元数据", "en": "Read from Raster"},
    "bs.clear": {"zh": "清空", "en": "Clear"},
    "bs.col_band": {"zh": "波段 (Band)", "en": "Band"},
    "bs.col_wl": {"zh": "中心波长 (nm)", "en": "Wavelength (nm)"},
    "bs.col_role": {"zh": "当前用途", "en": "Assigned Role"},
    "bs.set_red": {"zh": "设为 Red", "en": "Set Red"},
    "bs.set_nir": {"zh": "设为 NIR", "en": "Set NIR"},
    "bs.set_green": {"zh": "设为 Green", "en": "Set Green"},
    "bs.set_rededge": {"zh": "设为 RedEdge", "en": "Set RedEdge"},
    "bs.set_blue": {"zh": "设为 Blue", "en": "Set Blue"},
    "bs.auto_match_group": {"zh": "按目标波长自动匹配最近波段 (nm)",
                            "en": "Auto-match Nearest Bands by Wavelength (nm)"},
    "bs.auto_match": {"zh": "一键匹配", "en": "Auto Match"},
    "bs.count": {"zh": "共 {0} 个波段", "en": "{0} bands"},
    "bs.paste_dialog_title": {"zh": "粘贴波长表", "en": "Paste Wavelengths"},
    "bs.paste_dialog_prompt": {
        "zh": "剪贴板未识别到波长数据。可在此粘贴 Excel 内容（如：1\\t350 或 350,354,358 或 ENVI Wavelength={...}）：",
        "en": "No wavelengths found in clipboard. Paste Excel rows (e.g. 1\\t350 or 350,354,358 or ENVI Wavelength={...}):"},
    "bs.paste_empty": {"zh": "未解析到有效的波段/波长数值，请检查格式。",
                       "en": "Could not parse valid band/wavelength values."},
    "bs.paste_ok": {"zh": "已成功导入 {0} 个波段波长，并自动推荐 Red/NIR/Green 波段。",
                    "en": "Imported {0} band wavelengths and auto-matched Red/NIR/Green."},
    "bs.hdr_filter": {"zh": "ENVI 头文件 (*.hdr);;文本/CSV (*.txt *.csv);;所有文件 (*.*)",
                      "en": "ENVI Header (*.hdr);;Text/CSV (*.txt *.csv);;All Files (*.*)"},
    "bs.hdr_fail": {"zh": "未能从该文件中解析出波长信息。",
                    "en": "No wavelength information found in the selected file."},
    "bs.detect_no_file": {"zh": "请先在主界面选择包含遥感影像的输入目录。",
                          "en": "Please select an input folder with imagery first."},
    "bs.detect_fail": {"zh": "未在影像元数据或同名 .hdr 中找到波长信息（共检测到 {0} 个波段）。",
                       "en": "No wavelength metadata or sidecar .hdr found ({0} bands detected)."},
    "bs.apply": {"zh": "应用波段配置", "en": "Apply Bands"},
    "bs.cancel": {"zh": "取消", "en": "Cancel"},

    # ---------------- 性能与并行 ----------------
    "group.perf": {"zh": "性能与并行优化", "en": "Performance & Concurrency"},
    "perf.profile": {"zh": "性能档位", "en": "Performance"},
    "perf.auto": {"zh": "智能满载", "en": "Auto (Max Throughput)"},
    "perf.eco": {"zh": "省内存（低配电脑 / 超大高光谱）",
                 "en": "Eco / Low-RAM (older PCs / huge hyperspectral)"},
    "perf.balanced": {"zh": "均衡（自动推荐）", "en": "Balanced (recommended)"},
    "perf.fast": {"zh": "高性能（多进程 + 多线程加速）",
                  "en": "High Performance (multi-process + multi-thread)"},
    "perf.custom": {"zh": "自定义", "en": "Custom"},
    "perf.hw_info": {"zh": "本机硬件：{0} 核 CPU · {1:.1f} GB 内存（可用 {2:.1f} GB）",
                     "en": "Hardware: {0} CPU cores · {1:.1f} GB RAM ({2:.1f} GB free)"},
    "perf.threads": {"zh": "单任务线程", "en": "Threads / task"},
    "perf.chunk_mb": {"zh": "分块缓存", "en": "Chunk buffer"},
    "perf.threads_auto": {"zh": "自动", "en": "Auto"},

    # ---------------- 参数 ----------------
    "group.basic": {"zh": "基本参数", "en": "Basic Parameters"},
    "group.advanced": {"zh": "高级选项", "en": "Advanced Options"},
    "group.output": {"zh": "输出", "en": "Output"},
    "group.presets": {"zh": "参数预设", "en": "Parameter Presets"},
    "param.method": {"zh": "分割方法", "en": "Method"},
    "param.manual_threshold": {"zh": "手动阈值", "en": "Manual threshold"},
    "param.ndvi_margin": {"zh": "NDVI 余量", "en": "NDVI margin"},
    "param.nir_pct": {"zh": "NIR 百分位", "en": "NIR percentile"},
    "param.min_pixels": {"zh": "最小连通域", "en": "Min. component"},
    "param.workers": {"zh": "并行进程数", "en": "Parallel processes"},
    "unit.pixels": {"zh": " 像素", "en": " px"},
    "unit.mb": {"zh": " MB", "en": " MB"},
    "auto.managed_hint": {
        "zh": "已启用逐图智能场景识别：分割指数、土壤锚定阈值、NIR 过滤与阴影/彩边策略将按每张照片自动决策。",
        "en": "Auto scene recognition active: index, soil-anchored threshold, NIR floor, and shadow/fringe steps are decided automatically per image."},
    "method.auto_scene": {
        "zh": "智能场景识别（逐图自动适配）",
        "en": "Auto Scene Recognition (per-image adaptive)"},
    "method.standard": {
        "zh": "标准 Otsu（NDVI Otsu + 固定 NIR 百分位）",
        "en": "Standard Otsu (NDVI Otsu + fixed NIR percentile)"},
    "method.adaptive": {
        "zh": "自适应（高冠层保护）",
        "en": "Adaptive (high-canopy protection)"},
    "method.manual": {
        "zh": "手动固定阈值（直接指定指数下限）",
        "en": "Manual Fixed Threshold (exact index cutoff)"},
    "detected.full_canopy": {"zh": "全覆盖闭合冠层", "en": "Full Closed Canopy"},
    "detected.mature_row_crop": {"zh": "成熟/倒伏混杂作物（像素级去阴影除草）",
                                 "en": "Mature / Lodged Crop (Pixel Shadow & Weed Filter)"},
    "detected.yellowing_mature": {"zh": "成熟黄化 / 多期混合", "en": "Yellowing / Mature Crop"},
    "detected.seedling": {"zh": "苗期 / 大面积裸土", "en": "Seedling / Bare Soil"},
    "detected.wet_dark_soil": {"zh": "暗色湿土 / 阴影垄沟", "en": "Dark Wet Soil / Furrows"},
    "detected.strong_shadow": {"zh": "强阴影 / 阴天冠层", "en": "Heavy Shadow Canopy"},
    "detected.green_fringe": {"zh": "多光谱绿边错位", "en": "Green Fringe Misalignment"},
    "detected.general": {"zh": "常规双峰农田", "en": "General Bimodal Farmland"},
    "detected.rgb_auto": {"zh": "可见光 RGB 自动分割", "en": "RGB Auto Segmentation"},
    "adv.registration": {"zh": "波段配准（Red→NIR）",
                         "en": "Band registration (Red→NIR)"},
    "adv.shadow": {"zh": "阴影叶片恢复", "en": "Shadow leaf recovery"},
    "adv.green": {"zh": "绿色污染清除", "en": "Green artifact removal"},
    "adv.canopy_structure": {"zh": "成熟/倒伏像素级去阴影除草", "en": "Mature/lodged pixel shadow & weed filter"},
    "adv.threshold_prefix": {"zh": "阈值 ", "en": "Thr. "},
    "adv.dilation_prefix": {"zh": "扩张 ", "en": "Dil. "},
    "out.transparent": {"zh": "清理后的地面背景设为透明（NoData / Alpha 透明通道）",
                        "en": "Make removed ground background transparent (NoData / Alpha)"},
    "out.visuals": {"zh": "生成 PNG 预览图与概览图",
                    "en": "Generate PNG preview & overview"},
    "out.hint": {
        "zh": "输出：<原名>_cleaned.tif（位深与波段保留，地面背景透明）+ vegextract_summary.csv",
        "en": "Output: <name>_cleaned.tif (transparent ground background) + vegextract_summary.csv"},

    # ---------------- 预设 ----------------
    "preset.placeholder": {"zh": "— 选择预设 —", "en": "— Select preset —"},
    "preset.save": {"zh": "保存预设…", "en": "Save Preset…"},
    "preset.delete": {"zh": "删除", "en": "Delete"},
    "preset.save_title": {"zh": "保存预设", "en": "Save Preset"},
    "preset.name_prompt": {"zh": "预设名称:", "en": "Preset name:"},
    "preset.default_name": {"zh": "我的预设", "en": "My Preset"},
    "preset.delete_title": {"zh": "删除预设", "en": "Delete Preset"},
    "preset.delete_confirm": {"zh": "确定删除预设「{0}」？",
                              "en": "Delete preset \"{0}\"?"},

    # ---------------- 按钮 ----------------
    "btn.start": {"zh": "▶  开始处理", "en": "▶  Start"},
    "btn.trial": {"zh": "快速试算", "en": "Quick Trial"},
    "btn.cancel": {"zh": "取消", "en": "Cancel"},
    "btn.open_output": {"zh": "打开输出文件夹", "en": "Open Output Folder"},

    # ---------------- 状态 ----------------
    "status.ready": {"zh": "就绪", "en": "Ready"},
    "status.wait": {"zh": "等待中", "en": "Waiting"},
    "status.running": {"zh": "处理中", "en": "Processing"},
    "status.ok": {"zh": "✓ 已处理", "en": "✓ Done"},
    "status.fail": {"zh": "✗ 失败", "en": "✗ Failed"},
    "status.cancelled": {"zh": "已取消", "en": "Cancelled"},
    "status.running_stage": {"zh": "处理中 · {0}", "en": "Processing · {0}"},
    "status.processing": {"zh": "处理中：{0} · {1}", "en": "Processing: {0} · {1}"},
    "status.done_count": {"zh": "已完成 {0}/{1}", "en": "Done {0}/{1}"},
    "status.cancelling": {"zh": "正在取消…", "en": "Cancelling…"},
    "status.finished": {
        "zh": "完成：成功 {0}，失败 {1}，取消 {2}，耗时 {3}s",
        "en": "Done: {0} ok, {1} failed, {2} cancelled, {3}s"},
    "status.elapsed": {"zh": "耗时 {0}", "en": "Elapsed {0}"},
    "status.trial_running": {"zh": "正在降采样试算 {0}…", "en": "Running quick trial on {0}…"},

    # ---------------- 处理阶段 ----------------
    "stage.reading": {"zh": "读取影像", "en": "Reading image"},
    "stage.registration": {"zh": "波段配准", "en": "Band registration"},
    "stage.masking": {"zh": "计算掩膜", "en": "Computing mask"},
    "stage.morphology": {"zh": "形态学清理", "en": "Morphology cleanup"},
    "stage.components": {"zh": "连通域过滤", "en": "Component filtering"},
    "stage.artifacts": {"zh": "清除绿色污染", "en": "Green artifact removal"},
    "stage.saving": {"zh": "流式保存", "en": "Streaming save"},
    "stage.visuals": {"zh": "生成预览", "en": "Generating previews"},

    # ---------------- 日志 ----------------
    "log.batch_start": {"zh": "开始批量处理 {0} 个文件 → {1}",
                        "en": "Batch processing {0} files → {1}"},
    "log.params": {
        "zh": "参数: 传感器={0}(R={1}/N={2}/G={3}), 方法={4}, NDVI余量={5}, "
              "NIR百分位={6}, 最小连通域={7}, 性能={8}(进程={9}/线程={10})",
        "en": "Params: sensor={0}(R={1}/N={2}/G={3}), method={4}, NDVI margin={5}, "
              "NIR pct={6}, min comp={7}, perf={8}(workers={9}/threads={10})"},
    "log.batch_end": {
        "zh": "批量处理结束：成功 {0}，失败 {1}，取消 {2}，耗时 {3}s",
        "en": "Batch finished: {0} ok, {1} failed, {2} cancelled, {3}s"},
    "log.summary_csv": {"zh": "已导出统计汇总表: {0}",
                        "en": "Exported summary table: {0}"},
    "log.cancelling": {
        "zh": "正在取消…（当前文件会在阶段/分块边界停止）",
        "en": "Cancelling… (current file stops at the next stage/chunk)"},
    "log.file_done": {"zh": "完成", "en": "done"},
    "log.file_failed": {"zh": "失败", "en": "failed"},
    "log.file_cancelled": {"zh": "已取消", "en": "cancelled"},
    "log.file_preview_done": {"zh": "预览图已生成", "en": "previews generated"},
    "log.file_preview_fail": {"zh": "预览图生成失败", "en": "preview generation failed"},
    "log.batch_error": {"zh": "批量处理意外终止", "en": "Batch processing aborted"},
    "log.input_switched": {"zh": "已切换输入目录: {0}", "en": "Input folder switched: {0}"},
    "log.hdr_loaded": {"zh": "已加载 .hdr 波长表（{0} 波段），自动匹配 R=B{1}, N=B{2}, G=B{3}",
                       "en": "Loaded .hdr ({0} bands), matched R=B{1}, N=B{2}, G=B{3}"},
    "log.lang_changed": {"zh": "界面语言已切换为 {0}",
                         "en": "Interface language switched to {0}"},
    "log.theme_changed": {"zh": "主题已切换为 {0}", "en": "Theme switched to {0}"},
    "log.preset_loaded": {"zh": "已载入预设: {0}", "en": "Loaded preset: {0}"},
    "log.preset_saved": {"zh": "已保存预设: {0}", "en": "Saved preset: {0}"},
    "log.preset_deleted": {"zh": "已删除预设: {0}", "en": "Deleted preset: {0}"},
    "log.pool_fallback": {
        "zh": "进程池不可用（{0}），已降级续跑剩余文件，进度仍会实时更新。",
        "en": "Process pool unavailable ({0}); falling back to serial for remaining files."},
    "log.trial_done": {
        "zh": "[{0}] 快速试算完成：植被={1:.1f}% | NDVI阈值={2:.3f} (缩放={3:.2f})",
        "en": "[{0}] Quick trial done: veg={1:.1f}% | NDVI>{2:.3f} (scale={3:.2f})"},
    "log.trial_done_scene": {
        "zh": "[{0}] 快速试算完成：识别场景={1} | 植被={2:.1f}% | {3}>{4:.3f} (缩放={5:.2f})",
        "en": "[{0}] Quick trial done: scene={1} | veg={2:.1f}% | {3}>{4:.3f} (scale={5:.2f})"},
    "log.trial_fail": {"zh": "[{0}] 快速试算失败: {1}",
                       "en": "[{0}] Quick trial failed: {1}"},

    # ---------------- 对话框 ----------------
    "dlg.cannot_start": {"zh": "无法开始", "en": "Cannot Start"},
    "dlg.need_input": {"zh": "请先选择有效的输入目录。",
                       "en": "Please select a valid input folder first."},
    "dlg.need_output": {"zh": "请指定输出目录，或勾选自动输出。",
                        "en": "Specify an output folder, or enable auto output."},
    "dlg.no_tifs": {"zh": "输入目录中没有可处理的 .tif 或 ENVI 高光谱文件。",
                    "en": "No processable .tif or ENVI hyperspectral files in the input folder."},
    "dlg.no_checked": {"zh": "请先在左侧文件列表中勾选至少一个要处理的影像文件。",
                       "en": "Please check at least one image in the file list to process."},
    "dlg.param_error": {"zh": "参数错误", "en": "Parameter Error"},
    "dlg.done_title": {"zh": "处理完成", "en": "Finished"},
    "dlg.done": {"zh": "全部 {0} 个文件处理完成，耗时 {1}s。",
                 "en": "All {0} files processed in {1}s."},
    "dlg.done_fail_title": {"zh": "处理完成（有失败）",
                            "en": "Finished (with failures)"},
    "dlg.done_fail": {"zh": "成功 {0} 个，失败 {1} 个。\n"
                            "失败原因见下方「处理日志」面板。",
                      "en": "{0} succeeded, {1} failed.\n"
                            "See the log panel below for details."},
    "dlg.cancelled_title": {"zh": "已取消", "en": "Cancelled"},
    "dlg.cancelled": {"zh": "处理已取消。成功 {0} 个，取消 {1} 个。",
                      "en": "Cancelled. {0} succeeded, {1} cancelled."},
    "dlg.running_title": {"zh": "处理仍在进行", "en": "Still Processing"},
    "dlg.running_confirm": {"zh": "批量处理尚未结束，确定取消并退出吗？",
                            "en": "Batch is still running. Cancel and quit?"},
    "dlg.output_title": {"zh": "输出目录", "en": "Output Folder"},
    "dlg.output_missing": {"zh": "输出目录尚未生成。完成一次处理后即可打开。",
                           "en": "Output folder not created yet. "
                                 "Run once to create it."},
    "dlg.help_title": {"zh": "使用说明", "en": "User Guide"},
    "dlg.help_html": {
        "zh": (
            "<b>快速上手</b><br>"
            "1. 点击「浏览…」选择存放 .tif 或 ENVI 高光谱影像的输入目录<br>"
            "2. 在「传感器与波段选择」中选择对应设备（如 DJI M3M、Cubert X20P 164波段、MicaSense 等），"
            "或点击「波段波长表」直接从 Excel 粘贴波长 / 导入 .hdr<br>"
            "3. 默认已开启「智能场景识别」，会逐图自动识别闭冠/黄化/苗期/湿土垄沟/强阴影/绿边并计算土壤锚定阈值；"
            "也可切换其他场景预设或使用「手动固定阈值」<br>"
            "4. 可先点击「快速试算」1 秒预览效果，满意后勾选文件并点击「▶ 开始处理」<br><br>"
            "<b>高光谱支持</b><br>"
            "· 支持多波段 GeoTIFF 与带 .hdr 的 ENVI 格式（.bsq/.bil/.bip/.img/.dat）<br>"
            "· 按需读取波段并流式分块写出，智能满载本机多核与内存<br><br>"
            "<b>隐私说明</b><br>"
            "本软件不联网、不上传任何数据；日志与界面中的本机路径已自动脱敏显示。"),
        "en": (
            "<b>Quick Start</b><br>"
            "1. Click \"Browse…\" and select the folder with .tif or ENVI hyperspectral imagery<br>"
            "2. Choose a sensor preset (DJI M3M, Cubert X20P 164-band, MicaSense, etc.), "
            "or open \"Wavelength Table\" to paste from Excel or import an ENVI .hdr file<br>"
            "3. Smart Scene Recognition is enabled by default to automatically adapt index, "
            "soil-anchored threshold, and NIR floor per image; you can also pick a preset or Manual Fixed Threshold<br>"
            "4. Click \"Quick Trial\" to preview in ~1s, then check files and click \"▶ Start\"<br><br>"
            "<b>Hyperspectral Support</b><br>"
            "· Supports multi-band GeoTIFF and ENVI (.bsq/.bil/.bip/.img/.dat with .hdr)<br>"
            "· On-demand band reading + streaming chunked write with automatic multi-core scheduling<br><br>"
            "<b>Privacy</b><br>"
            "100% offline. Local paths in UI and logs are automatically redacted."),
    },
    "dlg.about_title": {"zh": "关于", "en": "About"},
    "dlg.about_html": {
        "zh": ("<b>{0}</b><br>版本 {1}<br><br>"
               "面向多光谱/高光谱/RGB 的智能场景识别与土壤锚定植被提取软件。<br>"
               "支持逐图自动场景诊断、主流无人机传感器预设、Excel 波长粘贴、流式低内存与多线程加速。<br><br>"
               "作者：{2} · PolyForm Noncommercial 1.0.0（仅限非商用）"),
        "en": ("<b>{0}</b><br>Version {1}<br><br>"
               "Automatic per-image scene recognition and soil-anchored vegetation extraction for multi/hyperspectral and RGB imagery.<br>"
               "Supports sensor presets, Excel wavelength paste, ENVI .hdr, streaming low-RAM & multi-threading.<br><br>"
               "Author: {2} · PolyForm Noncommercial 1.0.0 (Noncommercial Only)"),
    },
    "common.yes": {"zh": "是", "en": "Yes"},
    "common.no": {"zh": "否", "en": "No"},
    "common.ok": {"zh": "确定", "en": "OK"},

    # ---------------- 预览页 ----------------
    "tab.params": {"zh": "参数设置", "en": "Parameters"},
    "tab.preview": {"zh": "预览", "en": "Preview"},
    "dock.log": {"zh": "处理日志", "en": "Log"},
    "preview.none": {"zh": "未选择文件", "en": "No file selected"},
    "preview.overview": {"zh": "概览图（NDVI / 掩膜 / 结果）",
                         "en": "Overview (NDVI / Mask / Result)"},
    "preview.gray": {"zh": "灰度预览（结果 NIR）",
                     "en": "Grayscale preview (Result NIR)"},
    "preview.hint": {"zh": "双击左侧文件列表查看预览图，或点击「快速试算」实时调参",
                     "en": "Double-click a file on the left, or click \"Quick Trial\""},
    "preview.not_ready": {"zh": "{0} — 暂无预览图（可点击「快速试算」或处理后查看）",
                          "en": "{0} — no preview yet (run Quick Trial or process first)"},
    "preview.not_ready_hint": {
        "zh": "尚未生成预览图\n点击「快速试算」可快速试算当前参数效果",
        "en": "Preview not generated yet.\nClick \"Quick Trial\" to preview current parameters."},
    "preview.trial_title": {"zh": "{0} — 快速试算（植被 {1:.1f}% · NDVI>{2:.3f}）",
                            "en": "{0} — Quick Trial (Veg {1:.1f}% · NDVI>{2:.3f})"},
    "preview.trial_title_scene": {
        "zh": "{0} — 快速试算 · {1}（植被 {2:.1f}% · {3}>{4:.3f}）",
        "en": "{0} — Quick Trial · {1} (Veg {2:.1f}% · {3}>{4:.3f})"},
    "preview.load_failed": {"zh": "预览图读取失败:", "en": "Failed to load preview:"},
    "preview.read_failed": {"zh": "读取失败", "en": "Load failed"},

    # ---------------- 悬浮提示 ----------------
    "tip.sensor": {
        "zh": "选择常用多光谱/高光谱设备波段预设（含 Cubert X20P 164 波段、大疆 M3M/P4M、MicaSense 等），\n"
              "也可自定义波段或打开波长表从 Excel 粘贴 / 导入 .hdr。",
        "en": "Choose a built-in multispectral/hyperspectral sensor preset (Cubert X20P, DJI M3M/P4M, MicaSense, etc.) or customize bands."},
    "tip.red_band": {"zh": "用于计算 NDVI 的红光波段编号（1-based，通常约 650~675 nm）",
                     "en": "1-based Red band index for NDVI (typically ~650–675 nm)"},
    "tip.nir_band": {"zh": "用于计算 NDVI 和暗尾过滤的近红外波段编号（1-based，通常约 790~860 nm）",
                     "en": "1-based NIR band index for NDVI & dark-tail filtering (~790–860 nm)"},
    "tip.green_band": {"zh": "绿色污染清除使用的绿光波段编号（1-based，通常约 550~560 nm）",
                       "en": "1-based Green band index for green artifact removal (~550–560 nm)"},
    "tip.perf_profile": {
        "zh": "按电脑配置自动调优并发与内存策略：\n"
              "· 省内存：单进程低线程小分块，适合低配电脑或超大高光谱\n"
              "· 均衡：自动匹配安全并行数与适度多线程\n"
              "· 高性能：拉满多进程 + OpenCV/GDAL 多线程流水线",
        "en": "Auto-tune concurrency & memory strategy for your hardware:\n"
              "· Eco: serial, low threads, small chunks for low-RAM PCs / huge hyperspectral\n"
              "· Balanced: safe auto workers & threads\n"
              "· High Performance: multi-process + multi-thread OpenCV/GDAL pipeline"},
    "tip.threads": {"zh": "单个文件内部 OpenCV/GDAL/高光谱分块并发线程数（0=自动）",
                    "en": "Per-task threads for OpenCV, GDAL compression, and chunked write (0=auto)"},
    "tip.chunk_mb": {"zh": "流式写出时每块的目标内存上限（MB）；内存紧张时调小",
                     "en": "Target memory budget per write chunk (MB); lower for tight RAM"},
    "tip.method": {
        "zh": "智能场景识别：逐图分析光谱分布并采用土壤锚定 Otsu，防止周边树木拉高阈值；\n"
              "标准 Otsu：指数 Otsu + 固定 NIR 百分位；\n"
              "自适应：冠层整体偏高时自动压低阈值，防止把冠层阴影当土壤；\n"
              "手动固定阈值：直接使用你填写的指数阈值下限。",
        "en": "Auto Scene Recognition: diagnoses each image and uses soil-anchored Otsu to avoid tree pull;\n"
              "Standard Otsu: index Otsu + fixed NIR percentile;\n"
              "Adaptive: lowers threshold on dense canopies;\n"
              "Manual Fixed Threshold: applies your exact index cutoff."},
    "tip.manual_threshold": {
        "zh": "仅在「手动固定阈值」模式下生效：直接保留指数大于该值的像素（如 0.25）",
        "en": "Active in Manual Fixed Threshold mode: keeps pixels with index strictly above this value (e.g. 0.25)"},
    "tip.ndvi_margin": {"zh": "Otsu 阈值的安全余量，越大保留越严格",
                        "en": "Safety margin on the Otsu threshold; higher keeps "
                              "vegetation more strictly"},
    "tip.nir_pct": {"zh": "排除暗色湿土的 NIR 下限；0 表示关闭",
                    "en": "NIR floor that excludes dark wet soil; 0 disables it"},
    "tip.min_pixels": {"zh": "小于该像素数的植被碎片将被删除；0 关闭",
                       "en": "Fragments smaller than this many pixels are removed; "
                             "0 disables filtering"},
    "tip.workers": {"zh": "并行处理的进程数；低配电脑或大影像建议选「省内存」或保持 1",
                    "en": "Number of parallel processes; keep 1 or use Eco mode when memory is tight"},
    "tip.registration": {"zh": "计算 NDVI 前自动配准 Red 与 NIR，减轻绿色/紫色彩边",
                         "en": "Auto-register Red to NIR before NDVI, reducing "
                               "green/magenta fringes"},
    "tip.max_shift": {"zh": "允许的最大波段偏移；超过则放弃配准",
                      "en": "Maximum allowed band shift; registration is skipped "
                            "beyond this"},
    "tip.shadow": {"zh": "恢复与正常植被相邻的阴影叶片；清除绿色污染时建议关闭",
                   "en": "Recover shadow leaves adjacent to healthy vegetation; "
                         "turn off when removing green artifacts"},
    "tip.shadow_px": {"zh": "阴影恢复最大扩展距离；建议 2~5，过大会带入土壤",
                      "en": "Maximum shadow recovery distance; 2–5 recommended, "
                            "larger values may include soil"},
    "tip.green": {"zh": "清除 Green 波段异常占优的绿色彩边/阴影污染",
                  "en": "Remove green fringes/shadow artifacts where the Green "
                        "band dominates abnormally"},
    "tip.green_th": {"zh": "强力清除阈值：越小删除越彻底；建议 0.02~0.10",
                     "en": "Aggressive removal threshold; smaller removes more; "
                           "0.02–0.10 recommended"},
    "tip.green_dil": {"zh": "绿色异常区域向外扩张像素，确保边缘被清除",
                      "en": "Dilate green artifact regions outward to fully "
                            "remove the edges"},
    "tip.canopy_structure": {
        "zh": "基于像素级多光谱（含红边）与局部亮度去阴影，无粗块失真，保留黄化/白化成熟玉米、高氮玉米及倒伏冠层，去除叶片黑边阴影、杂草/林带与裸路",
        "en": "Uses pixel-native multispectral cues (incl. RedEdge) and local brightness without coarse distortion to keep yellowing, green, and lodged maize while removing dark leaf rims, weeds, tree borders, and roads"},
    "tip.transparent": {
        "zh": "将清理掉的地面/土壤设为透明：\n"
              "· RGB 影像自动写入 Alpha 透明通道\n"
              "· 多光谱/高光谱影像自动设置显式 NoData（浮点用 NaN，整型用 0）与内部掩膜，并在预览 PNG 中使用透明背景",
        "en": "Make removed ground transparent:\n"
              "· Adds Alpha channel for RGB images\n"
              "· Sets explicit NoData + internal TIFF mask for multi/hyperspectral & RGBA transparent preview PNG"},
}


def default_language() -> str:
    """按系统区域默认：中文系统 → zh，否则 en。"""
    try:
        import ctypes
        lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        if lang_id and (lang_id & 0x3FF) == 0x04:
            return LANG_ZH
    except Exception:
        pass
    try:
        import locale
        with __import__("warnings").catch_warnings():
            __import__("warnings").simplefilter("ignore")
            lang, _ = locale.getdefaultlocale() or ("", "")
        if lang and lang.lower().startswith("zh"):
            return LANG_ZH
    except Exception:
        pass
    return LANG_EN


def set_language(lang: str | None) -> None:
    global _current
    _current = lang if lang in SUPPORTED else default_language()


def get_language() -> str:
    global _current
    if _current is None:
        _current = default_language()
    return _current


def tr(key: str, *args) -> str:
    """按当前语言取词条；缺失时回退英文→中文→键名。"""
    table = STRINGS.get(key)
    text = None
    if table:
        text = (table.get(get_language()) or table.get(LANG_EN)
                or table.get(LANG_ZH))
    if text is None:
        text = key
    if args:
        try:
            return text.format(*args)
        except (IndexError, KeyError, ValueError):
            return text
    return text


def method_label(method: str) -> str:
    if method in ("auto_scene", "standard", "adaptive", "manual"):
        return tr(f"method.{method}")
    if method == "tif_file111":
        return tr("method.standard")
    return tr("param.method")


def detected_scene_label(scene_key: str) -> str:
    if scene_key in (
        "full_canopy", "mature_row_crop", "yellowing_mature", "seedling",
        "wet_dark_soil", "strong_shadow", "green_fringe", "general", "rgb_auto",
    ):
        return tr(f"detected.{scene_key}")
    return scene_key or ""


def stage_label(stage: str) -> str:
    return tr(f"stage.{stage}" if stage in (
        "reading", "registration", "masking", "morphology", "components",
        "artifacts", "saving", "visuals",
    ) else "status.running")


def perf_label(profile: str) -> str:
    return tr(f"perf.{profile}" if profile in (
        "auto", "eco", "balanced", "fast", "custom"
    ) else "perf.auto")


def index_label(index_key: str) -> str:
    return tr(f"index.{index_key}" if index_key in (
        "ndvi", "osavi", "ndre", "gndvi", "exg"
    ) else "index.ndvi")
