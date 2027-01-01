"""Local-first intelligence readiness discovery.

Read-only diagnostics only: this module never installs, starts, downloads,
or contacts an inference service. It reports evidence, not inferred capability.
"""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
from pathlib import Path
from urllib.parse import urlparse
from typing import Any


_RUNTIME_COMMANDS = {
    "ollama": ("ollama",),
    "llama.cpp": ("llama-server", "llama.cpp"),
    "localai": ("local-ai", "localai"),
    "vllm": ("vllm",),
}
_MODEL_SUFFIXES = {".gguf", ".safetensors", ".bin", ".pt", ".pth"}
_MAX_MODEL_FILES = 100
_MAX_SCAN_DEPTH = 3


def _memory_bytes() -> int | None:
    """Return physical memory using optional psutil or safe platform APIs."""
    try:
        import psutil  # type: ignore
        return int(psutil.virtual_memory().total)
    except Exception:
        pass
    if os.name == "nt":
        try:
            import ctypes

            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]
            status = MEMORYSTATUSEX()
            status.dwLength = ctypes.sizeof(status)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return int(status.ullTotalPhys)
        except Exception:
            return None
    try:
        pages = os.sysconf("SC_PHYS_PAGES")
        page_size = os.sysconf("SC_PAGE_SIZE")
        return int(pages * page_size)
    except (AttributeError, OSError, ValueError):
        return None


def _cpu_instruction_features() -> dict[str, bool]:
    """Read OS-confirmed SIMD support without launching a subprocess."""
    if os.name == "nt":
        try:
            import ctypes
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            check = kernel32.IsProcessorFeaturePresent
            check.argtypes = [ctypes.c_uint32]
            check.restype = ctypes.c_int
            return {
                "sse4_2": bool(check(38)),
                "avx": bool(check(39)),
                "avx2": bool(check(40)),
            }
        except Exception:
            return {}
    cpuinfo = Path("/proc/cpuinfo")
    try:
        content = cpuinfo.read_text(encoding="utf-8", errors="ignore").casefold()
    except OSError:
        return {}
    flags_line = next(
        (line for line in content.splitlines()
         if line.startswith("flags") or line.startswith("features")),
        "",
    )
    flags = set(flags_line.partition(":")[2].split())
    if not flags:
        return {}
    return {
        "sse4_2": "sse4_2" in flags,
        "avx": "avx" in flags,
        "avx2": "avx2" in flags,
    }


def _disk_bytes(path: Path) -> dict[str, int] | None:
    try:
        usage = shutil.disk_usage(path)
        return {"total": int(usage.total), "free": int(usage.free)}
    except OSError:
        return None


def hardware_snapshot(project_root: str | Path | None = None) -> dict[str, Any]:
    """Return a conservative hardware snapshot without launching subprocesses."""
    root = Path(project_root or Path.cwd()).expanduser()
    try:
        root = root.resolve()
    except OSError:
        root = Path.cwd()
    memory = _memory_bytes()
    return {
        "platform": platform.platform(),
        "system": platform.system(),
        "release": platform.release(),
        "machine": platform.machine(),
        "processor": platform.processor() or None,
        "logical_cpu_count": os.cpu_count(),
        "cpu_instruction_features": _cpu_instruction_features(),
        "physical_memory_bytes": memory,
        "physical_memory_gib": round(memory / (1024 ** 3), 2) if memory else None,
        "project_disk": _disk_bytes(root),
        "network": {
            "hostname_resolves": None,
            "internet_verified": False,
            "note": "Network reachability is not tested; no network lookup is performed."
        },
        "assessment": _memory_assessment(memory),
    }


def _memory_assessment(memory: int | None) -> str:
    if memory is None:
        return "unknown"
    gib = memory / (1024 ** 3)
    if gib < 6:
        return "minimal"
    if gib < 12:
        return "constrained"
    if gib < 24:
        return "standard"
    return "high_capacity"


def _configured_local_endpoints(env: dict[str, str]) -> list[dict[str, str]]:
    specs = (
        ("Ollama", "OLLAMA_MODEL", "OLLAMA_BASE_URL", "http://127.0.0.1:11434"),
        ("llama.cpp", "LLAMACPP_MODEL", "LLAMACPP_BASE_URL", "http://127.0.0.1:8080"),
        ("LocalAI", "LOCALAI_MODEL", "LOCALAI_BASE_URL", "http://127.0.0.1:8081"),
        ("vLLM", "VLLM_MODEL", "VLLM_BASE_URL", "http://127.0.0.1:8000"),
    )
    rows = []
    for name, model_key, url_key, default in specs:
        model = env.get(model_key, "").strip()
        if model:
            url = env.get(url_key, default).strip()
            try:
                parsed = urlparse(url)
                host = parsed.hostname
            except ValueError:
                parsed = None
                host = None
            if parsed is None or parsed.scheme not in {"http", "https"} or host not in {
                "localhost", "127.0.0.1", "::1"
            }:
                continue
            rows.append({"runtime": name, "model": model, "endpoint": url,
                         "configuration": "configured", "operational": "unverified"})
    return rows


def _runtime_executables() -> list[dict[str, str]]:
    rows = []
    for runtime, commands in _RUNTIME_COMMANDS.items():
        found = next((shutil.which(command) for command in commands if shutil.which(command)), None)
        if found:
            rows.append({"runtime": runtime, "executable": str(found),
                         "status": "executable_detected", "operational": "unverified"})
    return rows


def _model_search_roots(env: dict[str, str], home: Path) -> list[Path]:
    candidates = []
    for key in ("SOVEREIGN_MODEL_DIR", "OLLAMA_MODELS", "LLAMACPP_MODEL_DIR"):
        value = env.get(key, "").strip()
        if value:
            candidates.append(Path(value).expanduser())
    candidates.extend((home / ".ollama" / "models", home / ".cache" / "huggingface" / "hub",
                       home / "Models", home / "models"))
    unique = []
    seen = set()
    for item in candidates:
        try:
            resolved = item.resolve()
        except OSError:
            continue
        if resolved not in seen and resolved.is_dir():
            seen.add(resolved)
            unique.append(resolved)
    return unique


def _discover_model_files(roots: list[Path]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for root in roots:
        queue = [(root, 0)]
        while queue and len(found) < _MAX_MODEL_FILES:
            current, depth = queue.pop(0)
            try:
                entries = list(current.iterdir())
            except OSError:
                continue
            for item in entries:
                try:
                    if item.is_symlink():
                        continue
                    if item.is_file() and item.suffix.casefold() in _MODEL_SUFFIXES:
                        stat = item.stat()
                        found.append({"name": item.name, "path": str(item),
                                      "size_bytes": stat.st_size, "status": "file_detected",
                                      "loaded": "not_checked"})
                    elif item.is_dir() and depth < _MAX_SCAN_DEPTH:
                        queue.append((item, depth + 1))
                except OSError:
                    continue
                if len(found) >= _MAX_MODEL_FILES:
                    break
    return found


def local_intelligence_snapshot(
    project_root: str | Path | None = None,
    env: dict[str, str] | None = None,
    home: str | Path | None = None,
) -> dict[str, Any]:
    """Inventory local inference readiness without network calls or side effects."""
    environment = dict(os.environ if env is None else env)
    user_home = Path(home or Path.home()).expanduser()
    executables = _runtime_executables()
    endpoints = _configured_local_endpoints(environment)
    roots = _model_search_roots(environment, user_home)
    model_files = _discover_model_files(roots)
    configured = bool(endpoints)
    runtime_detected = bool(executables)
    models_detected = bool(model_files) or configured
    return {
        "mode": "read_only_discovery",
        "hardware": hardware_snapshot(project_root),
        "runtimes": executables,
        "configured_endpoints": endpoints,
        "model_search_roots": [str(root) for root in roots],
        "model_files": model_files,
        "summary": {
            "runtime_executable_detected": runtime_detected,
            "model_or_endpoint_detected": models_detected,
            "local_inference_operational": False,
            "operational_status": "unverified" if (runtime_detected or models_detected) else "not_configured",
            "reason": "A runtime executable or model file is not proof of successful inference. Run a bounded local inference self-test to verify operation.",
        },
        "safety": {
            "network_requests": 0,
            "processes_started": 0,
            "files_modified": 0,
            "downloads_started": 0,
        },
    }
