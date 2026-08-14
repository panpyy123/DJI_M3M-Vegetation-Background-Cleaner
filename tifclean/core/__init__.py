"""核心算法包：多光谱地面去除（NDVI Otsu + NIR 下限）。"""
from .processing import ProcessingCancelled, remove_ground

__all__ = ["remove_ground", "ProcessingCancelled"]
