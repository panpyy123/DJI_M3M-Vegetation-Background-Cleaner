"""核心算法包：与 tif_file.py 保持一致的多光谱地面去除算法。"""
from .processing import ProcessingCancelled, remove_ground

__all__ = ["remove_ground", "ProcessingCancelled"]
