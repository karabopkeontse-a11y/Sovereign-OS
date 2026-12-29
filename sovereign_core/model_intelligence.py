"""Read-only, hardware-aware model catalogue for SovereignOS."""
from __future__ import annotations
from dataclasses import dataclass
import os
import platform
import shutil
from pathlib import Path

_GIB = 1024 ** 3
_MIB = 1024 ** 2

def _gpu_adapters():
    """Read display-adapter identifiers without installing drivers or running shell commands."""
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes
            class DISPLAY_DEVICEW(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("DeviceName", wintypes.WCHAR * 32),
                    ("DeviceString", wintypes.WCHAR * 128), ("StateFlags", wintypes.DWORD),
                    ("DeviceID", wintypes.WCHAR * 128), ("DeviceKey", wintypes.WCHAR * 128)]
            user32 = ctypes.windll.user32
            adapters = []
            for index in range(16):
                item = DISPLAY_DEVICEW()
                item.cb = ctypes.sizeof(item)
                if not user32.EnumDisplayDevicesW(None, index, ctypes.byref(item), 0):
                    break
                if item.DeviceString:
                    adapters.append({"name": item.DeviceString,
                                     "attached": bool(item.StateFlags & 0x1)})
            return adapters, "measured"
        except Exception:
            return [], "unavailable"
    if platform.system().casefold() == "linux":
        try:
            adapters = []
            for device in sorted(Path("/sys/class/drm").glob("card[0-9]*/device")):
                vendor = (device / "vendor").read_text(encoding="ascii").strip()
                product = (device / "device").read_text(encoding="ascii").strip()
                adapters.append({"name": f"PCI display adapter {vendor}:{product}",
                                 "attached": True})
            return adapters, "measured"
        except OSError:
            return [], "unavailable"
    return [], "unsupported"


def _network_link_status():
    """Report active non-loopback interface links; this does not test internet access."""
    try:
        import psutil
        stats = psutil.net_if_stats()
        addresses = psutil.net_if_addrs()
        candidates = [name for name in stats if name in addresses
                      and not name.casefold().startswith(("lo", "loopback"))]
        if not candidates:
            return "disconnected"
        return "connected" if any(stats[name].isup for name in candidates) else "disconnected"
    except Exception:
        return "unknown"


def _system_memory():
    try:
        import psutil
        m = psutil.virtual_memory()
        return int(m.total), int(m.available)
    except Exception:
        pass
    if os.name == "nt":
        try:
            import ctypes
            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            s = MEMORYSTATUSEX()
            s.dwLength = ctypes.sizeof(s)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s)):
                return int(s.ullTotalPhys), int(s.ullAvailPhys)
        except Exception:
            return None, None
    try:
        size = int(os.sysconf("SC_PAGE_SIZE"))
        return (int(os.sysconf("SC_PHYS_PAGES")) * size,
                int(os.sysconf("SC_AVPHYS_PAGES")) * size)
    except (AttributeError, OSError, ValueError):
        return None, None

@dataclass(frozen=True)
class HardwareProfile:
    memory_total_bytes: int | None
    memory_available_bytes: int | None
    cpu_logical_cores: int | None
    architecture: str
    operating_system: str
    workspace_free_bytes: int | None = None
    gpu_adapters: tuple[dict, ...] = ()
    gpu_detection_status: str = "not_measured"
    network_link_status: str = "unknown"
    internet_connectivity: str = "not_tested"
    cpu_usage_percent: float | None = None
    memory_used_percent: float | None = None
    workspace_total_bytes: int | None = None
    workspace_used_bytes: int | None = None

    @property
    def memory_total_gib(self):
        return round(self.memory_total_bytes / _GIB, 2) if self.memory_total_bytes else None

    @property
    def memory_available_gib(self):
        return round(self.memory_available_bytes / _GIB, 2) if self.memory_available_bytes else None

    @property
    def resource_tier(self):
        total = self.memory_total_bytes
        if total is None: return "unknown"
        if total < 4 * _GIB: return "constrained"
        if total < 8 * _GIB: return "entry"
        if total < 16 * _GIB: return "standard"
        return "high_performance"

    @classmethod
    def detect(cls, workspace_path=None):
        total, available = _system_memory()
        try: cores = os.cpu_count()
        except Exception: cores = None
        free = disk_total = disk_used = None
        if workspace_path:
            try:
                disk = shutil.disk_usage(workspace_path)
                free, disk_total, disk_used = int(disk.free), int(disk.total), int(disk.used)
            except (OSError, ValueError):
                pass
        cpu_usage = None
        memory_used = (round((total - available) * 100 / total, 1)
                       if total and available is not None else None)
        try:
            import psutil
            sample = psutil.cpu_percent(interval=0.1)
            if 0 <= sample <= 100:
                cpu_usage = round(float(sample), 1)
        except Exception:
            pass
        adapters, gpu_status = _gpu_adapters()
        return cls(total, available, int(cores) if cores else None,
                   platform.machine().casefold(), platform.system().casefold(), free,
                   tuple(adapters), gpu_status, _network_link_status(), "not_tested",
                   cpu_usage, memory_used, disk_total, disk_used)

@dataclass(frozen=True)
class ModelManifest:
    model_id: str
    display_name: str
    family: str
    parameter_billions: float
    quantization: str
    artifact_bytes: int
    minimum_total_memory_bytes: int
    minimum_available_memory_bytes: int
    recommended_available_memory_bytes: int
    minimum_disk_free_bytes: int
    supported_architectures: tuple[str, ...]
    supported_tasks: tuple[str, ...]
    runtime: str
    source_url: str
    source_revision: str
    sha256: str
    license_id: str
    provenance: str = "pinned"
    auto_download: bool = False

@dataclass(frozen=True)
class ModelEvaluation:
    model_id: str
    status: str
    eligible: bool
    installed: bool
    reasons: tuple[str, ...]
    resource_tier: str

_BUILTIN = (
    ModelManifest(
        model_id="qwen3.5-0.8b-q4_0",
        display_name="Qwen3.5 0.8B · Q4_0",
        family="Qwen", parameter_billions=0.8, quantization="Q4_0",
        artifact_bytes=563_036_064,
        minimum_total_memory_bytes=3584 * _MIB,
        minimum_available_memory_bytes=1792 * _MIB,
        recommended_available_memory_bytes=2 * _GIB,
        minimum_disk_free_bytes=563_036_064 + 175 * _MIB,
        supported_architectures=("amd64", "x86_64"),
        supported_tasks=("general", "offline_chat", "bounded_planning"),
        runtime="llama.cpp",
        source_url="https://huggingface.co/ggml-org/Qwen3.5-0.8B-GGUF",
        source_revision="9447f74101aeb4e93621884dfa36ee8effb8831b",
        sha256="57d1997790d1744fba5b40a7317df71ea5e2acee28c47e78f0cce39c0703f8cf",
        license_id="apache-2.0",
    ),
)

class ModelCatalog:
    """Registry of reviewed manifests; evaluation never downloads or activates models."""
    def __init__(self, manifests=None):
        items = _BUILTIN if manifests is None else manifests
        self._manifests = {item.model_id.casefold(): item for item in items}

    def list_models(self):
        return tuple(self._manifests.values())

    def get(self, model_id):
        return self._manifests.get(str(model_id or "").strip().casefold())

    def evaluate(self, model_id, hardware, *, task="general", installed=False):
        manifest = self.get(model_id)
        if manifest is None:
            return ModelEvaluation(str(model_id), "unknown_model", False, installed,
                ("No reviewed manifest exists for this model.",), hardware.resource_tier)
        reasons = []
        if task not in manifest.supported_tasks:
            reasons.append("This manifest does not declare support for the requested task.")
        if hardware.architecture.casefold() not in manifest.supported_architectures:
            reasons.append("The model runtime does not declare support for this CPU architecture.")
        if hardware.memory_total_bytes is None or hardware.memory_available_bytes is None:
            reasons.append("Available system memory could not be measured.")
        else:
            if hardware.memory_total_bytes < manifest.minimum_total_memory_bytes:
                reasons.append("Total physical memory is below the conservative minimum.")
            if hardware.memory_available_bytes < manifest.minimum_available_memory_bytes:
                reasons.append("Currently available memory is below the conservative minimum.")
        if not installed:
            if hardware.workspace_free_bytes is None:
                reasons.append("Free space in the selected workspace could not be verified.")
            elif hardware.workspace_free_bytes < manifest.minimum_disk_free_bytes:
                reasons.append("The selected workspace does not have enough verified free space.")
        eligible = not reasons
        status = "not_recommended" if not eligible else (
            "eligible_installed" if installed else "eligible_to_install")
        if eligible and hardware.memory_available_bytes < manifest.recommended_available_memory_bytes:
            status = "eligible_with_memory_pressure"
        return ModelEvaluation(manifest.model_id, status, eligible, installed,
                               tuple(reasons), hardware.resource_tier)

    def recommend(self, hardware, *, task="general", installed_ids=()):
        installed = {str(value).casefold() for value in installed_ids}
        for manifest in self._manifests.values():
            if task not in manifest.supported_tasks: continue
            result = self.evaluate(manifest.model_id, hardware, task=task,
                                   installed=manifest.model_id.casefold() in installed)
            if result.eligible: return result
        return None

def intelligence_summary(hardware, catalog=None):
    """Plain-data snapshot for onboarding and the hardware dashboard."""
    registry = catalog or ModelCatalog()
    recommendations = {}
    for task in ("general", "offline_chat", "bounded_planning"):
        result = registry.recommend(hardware, task=task)
        recommendations[task] = ({"model_id": result.model_id, "status": result.status}
                                 if result else None)
    return {
        "resource_tier": hardware.resource_tier,
        "memory_total_gib": hardware.memory_total_gib,
        "memory_available_gib": hardware.memory_available_gib,
        "cpu_logical_cores": hardware.cpu_logical_cores,
        "cpu_usage_percent": hardware.cpu_usage_percent,
        "memory_used_percent": hardware.memory_used_percent,
        "workspace_total_bytes": hardware.workspace_total_bytes,
        "workspace_used_bytes": hardware.workspace_used_bytes,
        "architecture": hardware.architecture,
        "operating_system": hardware.operating_system,
        "gpu": {
            "adapters": list(hardware.gpu_adapters),
            "detection_status": hardware.gpu_detection_status,
            "measurement_note": "Adapter identification only; dedicated/shared GPU memory and compute capability are not measured.",
        },
        "connectivity": {
            "network_link_status": hardware.network_link_status,
            "internet_status": hardware.internet_connectivity,
            "internet_tested": False,
            "measurement_note": "Network-interface link state is not proof of internet access. No external connectivity request was made.",
        },
        "measurement_availability": {
            "memory": "measured" if hardware.memory_total_bytes is not None and hardware.memory_available_bytes is not None else "unavailable",
            "cpu": "measured" if hardware.cpu_logical_cores is not None else "unavailable",
            "cpu_load": "measured" if hardware.cpu_usage_percent is not None else "unavailable",
            "memory_pressure": "measured" if hardware.memory_used_percent is not None else "unavailable",
            "workspace_storage": "measured" if hardware.workspace_free_bytes is not None else "unavailable",
            "gpu_adapter": hardware.gpu_detection_status,
            "network_link": hardware.network_link_status,
            "internet": "not_tested",
        },
        "recommendations": recommendations,
        "automatic_downloads_enabled": False,
        "paid_services_enabled": False,
        "note": "Suitability is a conservative estimate, not a performance guarantee.",
    }
