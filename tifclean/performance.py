"""硬件检测与智能资源调度（默认自动满载优化，按本机硬件动态压榨多核与内存带宽）。

策略核心：
- 无需用户手动调优，直接基于本机 CPU 逻辑核心数、可用内存与待处理任务数
  智能分配进程数（workers）、单任务内部线程数（threads）与 I/O 缓存：
  · 单文件或少量超大影像：减少进程竞争，把几乎全部 CPU 线程分配给 OpenCV /
    GDAL 多线程压缩与多波段并行掩膜，跑满单任务多核吞吐；
  · 批量多文件：在可用内存安全边界内尽量拉高并行进程数，并让
    workers × threads ≈ CPU 核心数，最大化整批吞吐；
  · 低内存主机（4~8GB）：自动压低单块缓存防止 OOM，但仍尽量调用多核线程加速。
"""
from __future__ import annotations

import ctypes
import os
from dataclasses import dataclass
from typing import Dict, Tuple

__all__ = [
    "PERF_AUTO",
    "PERF_ECO",
    "PERF_BALANCED",
    "PERF_FAST",
    "PERF_CUSTOM",
    "PERF_PROFILES",
    "HardwareInfo",
    "RuntimeTuning",
    "detect_hardware",
    "resolve_tuning",
    "resolve_auto_tuning",
]

PERF_AUTO = "auto"
PERF_ECO = "eco"
PERF_BALANCED = "balanced"
PERF_FAST = "fast"
PERF_CUSTOM = "custom"
PERF_PROFILES: Tuple[str, ...] = (
    PERF_AUTO, PERF_ECO, PERF_BALANCED, PERF_FAST, PERF_CUSTOM,
)


@dataclass(frozen=True)
class HardwareInfo:
    cpu_count: int
    total_ram_gb: float
    avail_ram_gb: float


@dataclass(frozen=True)
class RuntimeTuning:
    """运行期并发与内存调度参数。"""

    profile: str
    workers: int          # 批量文件级并行进程数 (1..32)
    threads: int          # 单文件内部 OpenCV/GDAL/分块线程数 (1..32)
    chunk_mb: int         # 流式写出每个分块目标内存占用 (MB, 8..512)
    gdal_cache_mb: int    # GDAL_CACHEMAX (MB)
    compress: str         # 输出 TIFF 压缩算法 ("lzw" / "deflate" / "none")
    preview_workers: int  # 预览图并行生成线程数


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def _detect_ram_gb() -> Tuple[float, float]:
    """返回 (总物理内存 GB, 当前可用内存 GB)；跨平台安全回退。"""
    if os.name == "nt":
        try:
            stat = _MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                gb = float(1 << 30)
                return round(stat.ullTotalPhys / gb, 1), round(stat.ullAvailPhys / gb, 1)
        except Exception:
            pass
    try:
        mem_total = 0.0
        mem_avail = 0.0
        with open("/proc/meminfo", "r", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("MemTotal:"):
                    mem_total = int(line.split()[1]) / (1024.0 * 1024.0)
                elif line.startswith("MemAvailable:"):
                    mem_avail = int(line.split()[1]) / (1024.0 * 1024.0)
        if mem_total > 0:
            return round(mem_total, 1), round(mem_avail or mem_total * 0.5, 1)
    except Exception:
        pass
    return 8.0, 4.0


def detect_hardware() -> HardwareInfo:
    cpu = max(1, os.cpu_count() or 4)
    total_gb, avail_gb = _detect_ram_gb()
    return HardwareInfo(cpu_count=cpu, total_ram_gb=total_gb, avail_ram_gb=avail_gb)


def resolve_auto_tuning(
    *,
    num_tasks: int = 0,
    hw: HardwareInfo | None = None,
) -> RuntimeTuning:
    """智能高利用率调度：根据硬件与任务数自动拉满可用 CPU 与内存带宽。"""
    hw = hw or detect_hardware()
    cpu = max(1, hw.cpu_count)
    total_ram = max(2.0, hw.total_ram_gb)
    avail_ram = max(1.0, hw.avail_ram_gb)
    # 以总内存的 75% 与当前可用内存的 85% 中较稳妥者估算并发内存上限
    usable_ram = min(total_ram * 0.75, max(avail_ram * 0.85, total_ram * 0.35))

    # 每个 worker 预留约 1.8 GB 内存余量（流式写出已将峰值大幅压低）
    ram_workers = max(1, int(usable_ram // 1.8))
    # 尽量抢占多核：多文件时最多使用 cpu 个进程（上限 24），再按任务数裁剪
    max_workers = max(1, min(cpu, ram_workers, 24))
    if num_tasks > 0:
        workers = min(max_workers, num_tasks)
    else:
        # 未知任务数时，若核心数较多，按 cpu // 2 与 ram_workers 的较高值取并发，
        # 让多文件批处理与单任务多线程兼得
        workers = max(1, min(max_workers, max(1, cpu // 2) if cpu >= 4 else cpu))

    # 把剩余 CPU 核心全部交给单任务内部多线程（OpenCV / GDAL / 分块并行）
    threads = max(1, min(32, max(2 if cpu >= 2 else 1, cpu // workers)))

    # 根据单 worker 可分摊内存决定流式分块与 GDAL 缓存大小
    ram_per_worker = usable_ram / max(1, workers)
    if ram_per_worker >= 6.0:
        chunk_mb = 256
        gdal_cache_mb = 512
    elif ram_per_worker >= 3.0:
        chunk_mb = 128
        gdal_cache_mb = 256
    elif ram_per_worker >= 1.8:
        chunk_mb = 64
        gdal_cache_mb = 128
    else:
        chunk_mb = 32
        gdal_cache_mb = 64

    return RuntimeTuning(
        profile=PERF_AUTO,
        workers=workers,
        threads=threads,
        chunk_mb=chunk_mb,
        gdal_cache_mb=gdal_cache_mb,
        compress="lzw",  # LZW 多线程压缩吞吐高且无损
        preview_workers=max(1, min(cpu, 8)),
    )


def resolve_tuning(
    profile: str = PERF_AUTO,
    *,
    workers: int = 1,
    threads: int = 0,
    chunk_mb: int = 64,
    num_tasks: int = 0,
    hw: HardwareInfo | None = None,
) -> RuntimeTuning:
    """按档位解析运行期并发和缓存策略（默认 auto 智能满载调度）。"""
    hw = hw or detect_hardware()
    cpu = max(1, hw.cpu_count)
    ram = max(2.0, hw.total_ram_gb)

    if profile in (PERF_AUTO, "", None, PERF_FAST):
        tuning = resolve_auto_tuning(num_tasks=num_tasks, hw=hw)
        if threads > 0:
            t = max(1, min(32, int(threads)))
            return RuntimeTuning(
                profile=tuning.profile,
                workers=tuning.workers,
                threads=t,
                chunk_mb=tuning.chunk_mb,
                gdal_cache_mb=tuning.gdal_cache_mb,
                compress=tuning.compress,
                preview_workers=tuning.preview_workers,
            )
        return tuning

    if profile == PERF_ECO:
        return RuntimeTuning(
            profile=PERF_ECO,
            workers=1,
            threads=1 if cpu <= 4 else 2,
            chunk_mb=24,
            gdal_cache_mb=64,
            compress="deflate",
            preview_workers=1,
        )

    if profile == PERF_CUSTOM:
        w = max(1, min(32, int(workers)))
        t = int(threads)
        if t <= 0:
            t = max(1, min(32, cpu // w))
        else:
            t = max(1, min(32, t))
        c = max(8, min(512, int(chunk_mb)))
        return RuntimeTuning(
            profile=PERF_CUSTOM,
            workers=w,
            threads=t,
            chunk_mb=c,
            gdal_cache_mb=min(512, max(64, c * 2)),
            compress="lzw" if c >= 64 else "deflate",
            preview_workers=min(8, max(1, t)),
        )

    # PERF_BALANCED（兼容旧配置/CLI 参数）
    ram_cap = max(1, int(ram // 4))
    auto_workers = max(1, min(max(1, cpu // 2), ram_cap, 12))
    if num_tasks > 0:
        auto_workers = min(auto_workers, num_tasks)
    per_worker_threads = max(1, min(16, cpu // max(1, auto_workers)))
    return RuntimeTuning(
        profile=PERF_BALANCED,
        workers=auto_workers,
        threads=per_worker_threads,
        chunk_mb=128 if ram >= 12 else 64,
        gdal_cache_mb=256 if ram >= 12 else 128,
        compress="lzw",
        preview_workers=min(4, max(1, per_worker_threads)),
    )


def preset_defaults_table(hw: HardwareInfo | None = None) -> Dict[str, RuntimeTuning]:
    hw = hw or detect_hardware()
    return {
        PERF_AUTO: resolve_auto_tuning(hw=hw),
        PERF_ECO: resolve_tuning(PERF_ECO, hw=hw),
        PERF_BALANCED: resolve_tuning(PERF_BALANCED, hw=hw),
        PERF_FAST: resolve_tuning(PERF_FAST, hw=hw),
    }
