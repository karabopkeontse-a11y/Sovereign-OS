"""Read-only hardware profiling and conservative local image-model guidance.

This module never installs runtimes, downloads weights, probes arbitrary devices,
or starts background processes. Unknown hardware remains unknown.
"""
from __future__ import annotations

import os
import platform
import shutil
from pathlib import Path


_GIB = 1024 ** 3


def _windows_memory() -> tuple[int | None, int | None]:
    if platform.system() != "Windows":
        return None, None
    try:
        import ctypes

        class MEMORYSTATUSEX(ctypes.Structure):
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

        status = MEMORYSTATUSEX()
        status.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return int(status.ullTotalPhys), int(status.ullAvailPhys)
    except (AttributeError, OSError, TypeError, ValueError):
        pass
    return None, None


def _memory_bytes() -> tuple[int | None, int | None]:
    total, available = _windows_memory()
    if total is not None:
        return total, available
    try:
        page_size = int(os.sysconf("SC_PAGE_SIZE"))
        total_pages = int(os.sysconf("SC_PHYS_PAGES"))
        available_pages = int(os.sysconf("SC_AVPHYS_PAGES"))
        return page_size * total_pages, page_size * available_pages
    except (AttributeError, OSError, TypeError, ValueError):
        return None, None


def _gib(value: int | None) -> float | None:
    return round(value / _GIB, 2) if value is not None else None


def build_hardware_profile(
    *,
    system_name: str | None = None,
    architecture: str | None = None,
    cpu_name: str | None = None,
    cpu_count: int | None = None,
    total_memory_bytes: int | None = None,
    available_memory_bytes: int | None = None,
    free_disk_bytes: int | None = None,
    accelerator: str | None = None,
    collect_missing: bool = True,
) -> dict:
    """Build a deterministic profile; omitted values are collected read-only."""
    system_name = system_name or platform.system() or "unknown"
    architecture = architecture or platform.machine() or "unknown"
    cpu_name = cpu_name or platform.processor() or "unknown"
    cpu_count = cpu_count if cpu_count is not None else (os.cpu_count() or 0)

    if collect_missing and (total_memory_bytes is None or available_memory_bytes is None):
        detected_total, detected_available = _memory_bytes()
        if total_memory_bytes is None:
            total_memory_bytes = detected_total
        if available_memory_bytes is None:
            available_memory_bytes = detected_available
    if collect_missing and free_disk_bytes is None:
        try:
            free_disk_bytes = shutil.disk_usage(Path.home()).free
        except (OSError, RuntimeError):
            free_disk_bytes = None

    # This portable scan deliberately does not infer a GPU from shared memory
    # or a display adapter name. Platform-specific accelerator probes can be
    # added only when they can verify a usable inference backend.
    accelerator_state = (
        {"status": "verified", "name": accelerator}
        if accelerator else {"status": "unknown", "name": None}
    )

    if total_memory_bytes is None:
        profile = "unknown"
    elif total_memory_bytes < 8 * _GIB:
        profile = "minimal"
    elif total_memory_bytes < 16 * _GIB:
        profile = "constrained"
    elif total_memory_bytes < 32 * _GIB:
        profile = "standard"
    else:
        profile = "accelerated_candidate" if accelerator else "standard"

    if total_memory_bytes is None or free_disk_bytes is None:
        image_status = "insufficient_hardware_data"
        image_reason = "RAM or free disk capacity could not be measured; no local model is recommended."
    elif total_memory_bytes < 12 * _GIB:
        image_status = "not_recommended"
        image_reason = "At least 12 GiB RAM is required even for a cautious CPU-only image-model experiment."
    elif free_disk_bytes < 20 * _GIB:
        image_status = "not_recommended"
        image_reason = "At least 20 GiB free disk space is required before considering image-model weights and runtime files."
    elif accelerator:
        image_status = "accelerator_candidate"
        image_reason = "An accelerator was explicitly verified; a backend-specific compatibility and smoke test is still required."
    else:
        image_status = "cpu_experiment_only"
        image_reason = "Hardware may support an opt-in CPU experiment, but performance is not guaranteed and no model is installed."

    return {
        "status": "measured",
        "platform": {"system": system_name, "architecture": architecture},
        "cpu": {"name": cpu_name, "logical_cores": cpu_count or None},
        "memory": {
            "total_bytes": total_memory_bytes,
            "available_bytes": available_memory_bytes,
            "total_gib": _gib(total_memory_bytes),
            "available_gib": _gib(available_memory_bytes),
        },
        "storage": {
            "free_bytes": free_disk_bytes,
            "free_gib": _gib(free_disk_bytes),
        },
        "accelerator": accelerator_state,
        "profile": profile,
        "local_image_model": {
            "status": image_status,
            "recommended": image_status in {"cpu_experiment_only", "accelerator_candidate"},
            "installed": False,
            "automatic_install": False,
            "reason": image_reason,
        },
        "scan": {
            "read_only": True,
            "background_process_started": False,
            "network_accessed": False,
        },
    }


def collect_hardware_profile() -> dict:
    """Collect a best-effort read-only profile from the current machine."""
    return build_hardware_profile()
