"""隐私脱敏：界面与日志中的本机路径/用户名隐藏。

软件不联网、不上传数据；此处仅把展示给用户看的文本里的
用户目录（如 C:\\Users\\<name>）、%APPDATA% 等系统路径替换为
"~" / "%APPDATA%"，避免截图或分享日志时暴露本机信息。
"""
from __future__ import annotations

import os
import re

__all__ = ["redact"]

_HOME = os.path.expanduser("~")
_APPDATA = os.environ.get("APPDATA") or ""
_USERNAME = os.environ.get("USERNAME") or ""

_PATTERNS: list[tuple[re.Pattern, str]] = []


def _build_patterns() -> None:
    if _PATTERNS:
        return
    # 用户目录（含大小写与斜杠变体）
    if _HOME:
        variants = {_HOME, _HOME.replace("\\", "/"),
                    _HOME.replace("/", "\\")}
        for v in variants:
            _PATTERNS.append((
                re.compile(re.escape(v), re.IGNORECASE), "~"))
    if _APPDATA:
        for v in {_APPDATA, _APPDATA.replace("\\", "/"),
                  _APPDATA.replace("/", "\\")}:
            _PATTERNS.append((
                re.compile(re.escape(v), re.IGNORECASE), "%APPDATA%"))
    # 兜底：C:\Users\<用户名> 形态（防 HOME 环境变量不可靠）
    if _USERNAME:
        user_forms = [re.escape(_USERNAME)]
        user_forms.append(user_forms[0].replace("\\\\", "/"))
        for uf in set(user_forms):
            _PATTERNS.append((
                re.compile(r"C:\\Users\\" + uf, re.IGNORECASE), "~"))
            _PATTERNS.append((
                re.compile(r"C:/Users/" + uf, re.IGNORECASE), "~"))


def redact(text: str | None) -> str:
    """把文本中的本机路径/用户名替换为通用记号。"""
    if not text:
        return text or ""
    _build_patterns()
    # 更具体（更长）的模式优先，避免 HOME 吞掉 APPDATA 等更具体的路径
    patterns = sorted(_PATTERNS,
                      key=lambda item: len(item[0].pattern), reverse=True)
    for pattern, replacement in patterns:
        text = pattern.sub(replacement, text)
    return text
