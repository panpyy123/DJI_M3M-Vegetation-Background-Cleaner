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
    "tr", "method_label", "stage_label",
]

LANG_ZH = "zh"
LANG_EN = "en"
SUPPORTED = (LANG_ZH, LANG_EN)

# 语言名各自用本语言显示（语言菜单惯例）
LANG_LABELS = {LANG_ZH: "中文", LANG_EN: "English"}

_current: str | None = None

STRINGS: dict[str, dict[str, str]] = {
    # ---------------- 应用 ----------------
    "app.title": {"zh": "VegExtract · 多光谱植被提取  v{0}",
                  "en": "VegExtract · Multispectral Vegetation Extraction  v{0}"},
    "app.brand": {"zh": "VegExtract · 植被提取",
                  "en": "VegExtract · Vegetation Extraction"},
    "app.subtitle": {"zh": "去土留绿 · NDVI-Otsu 自动分割",
                     "en": "Soil removal, vegetation kept · NDVI-Otsu segmentation"},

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
    "dir.input_ph": {"zh": "存放原始 .tif 文件的文件夹",
                     "en": "Folder containing source .tif files"},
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
    "table.size": {"zh": "大小", "en": "Size"},
    "files.none_yet": {"zh": "尚未选择输入目录", "en": "No input folder selected yet"},
    "files.input_missing": {
        "zh": "输入目录不存在，请先选择存放 .tif 文件的文件夹",
        "en": "Input folder does not exist. Please select a folder with .tif files."},
    "files.empty": {"zh": "该目录下没有可处理的 .tif 文件",
                    "en": "No processable .tif files in this folder."},
    "files.found": {"zh": "发现 {0} 个待处理文件",
                    "en": "Found {0} files to process"},
    "files.total": {"zh": "共 {0} 个文件，合计 {1}",
                    "en": "{0} files, {1} in total"},

    # ---------------- 参数 ----------------
    "group.basic": {"zh": "基本参数", "en": "Basic Parameters"},
    "group.advanced": {"zh": "高级选项", "en": "Advanced Options"},
    "group.output": {"zh": "输出", "en": "Output"},
    "group.presets": {"zh": "参数预设", "en": "Parameter Presets"},
    "param.method": {"zh": "分割方法", "en": "Method"},
    "param.ndvi_margin": {"zh": "NDVI 余量", "en": "NDVI margin"},
    "param.nir_pct": {"zh": "NIR 百分位", "en": "NIR percentile"},
    "param.min_pixels": {"zh": "最小连通域", "en": "Min. component"},
    "param.workers": {"zh": "并行进程数", "en": "Parallel processes"},
    "unit.pixels": {"zh": " 像素", "en": " px"},
    "method.tif_file111": {
        "zh": "tif_file111（NDVI Otsu + 固定 NIR 百分位）",
        "en": "tif_file111 (NDVI Otsu + fixed NIR percentile)"},
    "method.adaptive": {
        "zh": "自适应（高冠层保护）",
        "en": "Adaptive (high-canopy protection)"},
    "adv.registration": {"zh": "波段配准（Red→NIR）",
                         "en": "Band registration (Red→NIR)"},
    "adv.shadow": {"zh": "阴影叶片恢复", "en": "Shadow leaf recovery"},
    "adv.green": {"zh": "绿色污染清除", "en": "Green artifact removal"},
    "adv.threshold_prefix": {"zh": "阈值 ", "en": "Thr. "},
    "adv.dilation_prefix": {"zh": "扩张 ", "en": "Dil. "},
    "out.visuals": {"zh": "生成 PNG 预览图与概览图",
                    "en": "Generate PNG preview & overview"},
    "out.hint": {
        "zh": "输出文件名：<原名>_cleaned.tif（位深与输入一致，掩膜写入 TIFF 内部）",
        "en": "Output: <name>_cleaned.tif (same bit depth as input; "
              "mask embedded inside the TIFF)"},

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
    "btn.cancel": {"zh": "取消", "en": "Cancel"},
    "btn.open_output": {"zh": "打开输出文件夹", "en": "Open Output Folder"},

    # ---------------- 状态 ----------------
    "status.ready": {"zh": "就绪", "en": "Ready"},
    "status.wait": {"zh": "等待中", "en": "Waiting"},
    "status.running": {"zh": "处理中", "en": "Processing"},
    "status.ok": {"zh": "✓ 完成", "en": "✓ Done"},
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

    # ---------------- 处理阶段 ----------------
    "stage.reading": {"zh": "读取影像", "en": "Reading image"},
    "stage.registration": {"zh": "波段配准", "en": "Band registration"},
    "stage.masking": {"zh": "计算掩膜", "en": "Computing mask"},
    "stage.morphology": {"zh": "形态学清理", "en": "Morphology cleanup"},
    "stage.components": {"zh": "连通域过滤", "en": "Component filtering"},
    "stage.artifacts": {"zh": "清除绿色污染", "en": "Green artifact removal"},
    "stage.saving": {"zh": "保存结果", "en": "Saving result"},
    "stage.visuals": {"zh": "生成预览", "en": "Generating previews"},

    # ---------------- 日志 ----------------
    "log.batch_start": {"zh": "开始批量处理 {0} 个文件 → {1}",
                        "en": "Batch processing {0} files → {1}"},
    "log.params": {
        "zh": "参数: 方法={0}, NDVI余量={1}, NIR百分位={2}, 最小连通域={3}, "
              "进程数={4}, 配准={5}, 阴影恢复={6}, 绿污染清除={7}",
        "en": "Params: method={0}, NDVI margin={1}, NIR percentile={2}, "
              "min component={3}, workers={4}, registration={5}, "
              "shadow recovery={6}, green removal={7}"},
    "log.batch_end": {
        "zh": "批量处理结束：成功 {0}，失败 {1}，取消 {2}，耗时 {3}s",
        "en": "Batch finished: {0} ok, {1} failed, {2} cancelled, {3}s"},
    "log.cancelling": {
        "zh": "正在取消…（当前文件会在阶段边界停止）",
        "en": "Cancelling… (current file stops at the next stage)"},
    "log.file_done": {"zh": "完成", "en": "done"},
    "log.file_failed": {"zh": "失败", "en": "failed"},
    "log.file_cancelled": {"zh": "已取消", "en": "cancelled"},
    "log.file_preview_done": {"zh": "预览图已生成", "en": "previews generated"},
    "log.file_preview_fail": {"zh": "预览图生成失败", "en": "preview generation failed"},
    "log.batch_error": {"zh": "批量处理意外终止", "en": "Batch processing aborted"},
    "log.input_switched": {"zh": "已切换输入目录: {0}", "en": "Input folder switched: {0}"},
    "log.lang_changed": {"zh": "界面语言已切换为 {0}",
                         "en": "Interface language switched to {0}"},
    "log.theme_changed": {"zh": "主题已切换为 {0}", "en": "Theme switched to {0}"},
    "log.pool_fallback": {
        "zh": "进程池不可用（{0}），已降级为串行处理，进度仍会实时更新。",
        "en": "Process pool unavailable ({0}); switched to serial processing, "
              "progress still updates live."},

    # ---------------- 对话框 ----------------
    "dlg.cannot_start": {"zh": "无法开始", "en": "Cannot Start"},
    "dlg.need_input": {"zh": "请先选择有效的输入目录。",
                       "en": "Please select a valid input folder first."},
    "dlg.need_output": {"zh": "请指定输出目录，或勾选自动输出。",
                        "en": "Specify an output folder, or enable auto output."},
    "dlg.no_tifs": {"zh": "输入目录中没有可处理的 .tif 文件。",
                    "en": "No processable .tif files in the input folder."},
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
            "1. 点击「浏览…」选择存放原始 .tif 影像的输入目录<br>"
            "2. 输出默认保存到 &lt;输入目录&gt;\\tif_clean<br>"
            "3. 按需调整参数（默认参数与原脚本 tif_file.py 一致）<br>"
            "4. 点击「开始处理」，进度和日志实时显示<br>"
            "5. 双击文件列表中的文件名可查看 NDVI / 掩膜 / 结果预览图<br><br>"
            "<b>波段约定（M3M 正射镶嵌图）</b><br>"
            "Band 1: Green | Band 2: Red | Band 3: RedEdge | "
            "Band 4: NIR | Band 5: Alpha<br><br>"
            "<b>常见问题</b><br>"
            "· 植被提取过多/过少 → 调整「NDVI 余量」或「NIR 百分位」<br>"
            "· 叶片边缘有绿色/紫色彩边 → 勾选「波段配准」与「绿色污染清除」<br>"
            "· 冠层阴影被误删 → 勾选「阴影叶片恢复」（2~5 像素）<br>"
            "· 大量小碎片 → 增大「最小连通域」<br><br>"
            "<b>隐私说明</b><br>"
            "本软件不联网、不上传任何数据；日志与界面中的本机路径"
            "已自动脱敏显示（以 ~ 代替用户目录）。"),
        "en": (
            "<b>Quick Start</b><br>"
            "1. Click \"Browse…\" and pick the folder with source .tif images<br>"
            "2. Output defaults to &lt;input&gt;\\tif_clean<br>"
            "3. Adjust parameters as needed (defaults match tif_file.py)<br>"
            "4. Click \"Start\" — progress and logs update live<br>"
            "5. Double-click a file in the list to view NDVI / mask / result "
            "previews<br><br>"
            "<b>Band layout (M3M orthomosaic)</b><br>"
            "Band 1: Green | Band 2: Red | Band 3: RedEdge | "
            "Band 4: NIR | Band 5: Alpha<br><br>"
            "<b>Troubleshooting</b><br>"
            "· Too much / too little vegetation → adjust \"NDVI margin\" "
            "or \"NIR percentile\"<br>"
            "· Green/magenta fringes on leaves → enable \"Band registration\" "
            "and \"Green artifact removal\"<br>"
            "· Canopy shadows wrongly removed → enable \"Shadow leaf recovery\" "
            "(2–5 px)<br>"
            "· Many tiny fragments → raise \"Min. component\"<br><br>"
            "<b>Privacy</b><br>"
            "This software never connects to the network or uploads data; "
            "local paths shown in the UI and logs are automatically redacted "
            "(user folder displayed as ~)."),
    },
    "dlg.about_title": {"zh": "关于", "en": "About"},
    "dlg.about_html": {
        "zh": ("<b>{0}</b><br>版本 {1}<br><br>"
               "基于 NDVI Otsu + NIR 下限的多光谱地面去除软件，"
               "算法移植自 tif_file.py。<br>"
               "输出位深与输入一致，掩膜写入 TIFF 内部。<br><br>"
               "作者：{2} · MIT 许可证"),
        "en": ("<b>{0}</b><br>Version {1}<br><br>"
               "NDVI-Otsu + NIR-floor based ground removal for multispectral "
               "imagery, ported from tif_file.py.<br>"
               "Output bit depth matches input; mask embedded inside the TIFF."
               "<br><br>Author: {2} · MIT License"),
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
    "preview.hint": {"zh": "双击左侧文件列表查看预览图",
                     "en": "Double-click a file on the left to view previews"},
    "preview.not_ready": {"zh": "{0} — 暂无预览图（处理完成后生成）",
                          "en": "{0} — no preview yet (generated after processing)"},
    "preview.not_ready_hint": {
        "zh": "处理完成后自动生成预览图\n双击文件列表行也可手动刷新",
        "en": "Previews are generated after processing.\n"
              "Double-click a row to refresh manually."},
    "preview.load_failed": {"zh": "预览图读取失败:", "en": "Failed to load preview:"},
    "preview.read_failed": {"zh": "读取失败", "en": "Load failed"},

    # ---------------- 悬浮提示 ----------------
    "tip.method": {
        "zh": "tif_file111：NDVI Otsu + 固定 NIR 百分位（与原脚本一致）；\n"
              "自适应：冠层整体偏高时自动压低阈值，防止把冠层阴影当土壤。",
        "en": "tif_file111: NDVI Otsu + fixed NIR percentile (original script);\n"
              "Adaptive: lowers the threshold when the canopy is overall high, "
              "avoiding canopy shadows being treated as soil."},
    "tip.ndvi_margin": {"zh": "Otsu 阈值的安全余量，越大保留越严格",
                        "en": "Safety margin on the Otsu threshold; higher keeps "
                              "vegetation more strictly"},
    "tip.nir_pct": {"zh": "排除暗色湿土的 NIR 下限；0 表示关闭",
                    "en": "NIR floor that excludes dark wet soil; 0 disables it"},
    "tip.min_pixels": {"zh": "小于该像素数的植被碎片将被删除；0 关闭",
                       "en": "Fragments smaller than this many pixels are removed; "
                             "0 disables filtering"},
    "tip.workers": {"zh": "并行处理的进程数；大影像内存紧张时保持 1",
                    "en": "Number of parallel processes; keep 1 when memory is "
                          "tight on large images"},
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
}


def default_language() -> str:
    """按系统区域默认：中文系统 → zh，否则 en。"""
    try:
        import ctypes
        # GetUserDefaultUILanguage 的主语言 ID：0x04 为中文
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
    return tr(f"method.{method}" if method in
              ("tif_file111", "adaptive") else "param.method")


def stage_label(stage: str) -> str:
    return tr(f"stage.{stage}" if stage in (
        "reading", "registration", "masking", "morphology", "components",
        "artifacts", "saving", "visuals",
    ) else "status.running")
