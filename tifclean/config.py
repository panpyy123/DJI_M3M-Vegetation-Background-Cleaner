"""应用配置与预设的持久化（%APPDATA%/VegExtract/config.json）。"""
from __future__ import annotations

import json
import logging
import os
import tempfile
from logging.handlers import RotatingFileHandler

from .params import ProcessingParams

__all__ = ["AppConfig", "config_dir", "log_dir", "setup_logging"]

log = logging.getLogger(__name__)


def config_dir() -> str:
    """配置文件目录：优先 %APPDATA%\\VegExtract，不可写时逐级回退。

    目录存在不代表可写，用一次性探测文件验证真实写入权限。
    """
    import tempfile

    candidates = [
        os.environ.get("APPDATA"),
        os.path.expanduser("~"),
        tempfile.gettempdir(),
        os.getcwd(),
    ]
    for base in candidates:
        if not base:
            continue
        path = os.path.join(base, "VegExtract")
        try:
            os.makedirs(path, exist_ok=True)
            probe = os.path.join(path, ".write-probe")
            with open(probe, "w", encoding="utf-8") as fh:
                fh.write("ok")
            os.remove(probe)
            return path
        except OSError:
            continue
    return os.path.join(os.getcwd(), "VegExtract")


def log_dir() -> str:
    path = os.path.join(config_dir(), "logs")
    os.makedirs(path, exist_ok=True)
    return path


def setup_logging(level: int = logging.INFO) -> str:
    """配置滚动文件日志，返回日志文件路径（失败时返回空串，绝不抛异常）。"""
    root = logging.getLogger()
    if root.handlers:
        return ""
    root.setLevel(level)
    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    )
    try:
        log_path = os.path.join(log_dir(), "tifclean.log")
        handler = RotatingFileHandler(
            log_path, maxBytes=2_000_000, backupCount=3, encoding="utf-8"
        )
        handler.setFormatter(fmt)
        root.addHandler(handler)
        return log_path
    except OSError as exc:
        root.warning("日志文件不可用，仅输出到界面: %s", exc)
        return ""


DEFAULT_CONFIG = {
    "last_input_dir": "",
    "last_output_dir": "",
    "auto_output": True,
    "language": "",
    "theme": "",
    "workers": 1,
    "params": {},
    "presets": {},
    "geometry": "",
}


class AppConfig:
    """读取/保存应用配置（原子写入，损坏时自动回退默认值）。"""

    def __init__(self):
        self.path = os.path.join(config_dir(), "config.json")
        self.data = dict(DEFAULT_CONFIG)
        self.load()

    # ------------------------------------------------------------------
    def load(self) -> None:
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                loaded = json.load(fh)
            if isinstance(loaded, dict):
                self.data.update({k: loaded.get(k, v)
                                  for k, v in DEFAULT_CONFIG.items()})
        except FileNotFoundError:
            pass
        except (json.JSONDecodeError, OSError) as exc:
            log.warning("配置文件读取失败，使用默认值: %s", exc)

    def save(self) -> None:
        try:
            directory = os.path.dirname(self.path)
            os.makedirs(directory, exist_ok=True)
            fd, tmp = tempfile.mkstemp(
                dir=directory, prefix=".config-", suffix=".tmp"
            )
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    json.dump(self.data, fh, ensure_ascii=False, indent=2)
                os.replace(tmp, self.path)
            except BaseException:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
                raise
        except OSError as exc:
            log.warning("配置文件保存失败: %s", exc)

    # ------------------------------------------------------------------
    @property
    def params(self) -> ProcessingParams:
        return ProcessingParams.from_dict(self.data.get("params") or {})

    @params.setter
    def params(self, value: ProcessingParams) -> None:
        self.data["params"] = value.to_dict()

    @property
    def presets(self) -> dict:
        presets = self.data.get("presets") or {}
        return presets if isinstance(presets, dict) else {}

    def save_preset(self, name: str, params: ProcessingParams) -> None:
        presets = dict(self.presets)
        presets[name] = params.to_dict()
        self.data["presets"] = presets
        self.save()

    def delete_preset(self, name: str) -> None:
        presets = dict(self.presets)
        presets.pop(name, None)
        self.data["presets"] = presets
        self.save()
