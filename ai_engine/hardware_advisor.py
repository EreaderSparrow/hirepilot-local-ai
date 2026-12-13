"""Host hardware detection and Local LLM model recommendations.

Specifically tuned for:
- Windows 16GB GPU VRAM workstations (e.g., RTX 4060 Ti 16GB / RTX 4070 Ti Super / RTX 4080 / RX 7800 XT)
- macOS 18GB Unified RAM Apple Silicon machines (e.g., M3 Pro 18GB Unified Memory)
"""

from __future__ import annotations

import ctypes
import os
import platform
import shutil
import subprocess
from typing import Any


def _run_cmd(args: list[str], timeout: float = 2.0) -> str:
    """Safely run a read-only system probe command with a short timeout."""
    try:
        result = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        if result.returncode == 0:
            return (result.stdout or "").strip()
    except Exception:
        pass
    return ""


def _detect_total_ram_gb(sys_name: str) -> float:
    """Detect total physical RAM in GiB across macOS, Windows, and Linux."""
    try:
        if sys_name == "darwin":
            out = _run_cmd(["sysctl", "-n", "hw.memsize"])
            if out and out.isdigit():
                return round(int(out) / (1024**3), 1)

        if sys_name == "windows":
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
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(stat)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):  # type: ignore[attr-defined]
                return round(stat.ullTotalPhys / (1024**3), 1)

        if os.path.exists("/proc/meminfo"):
            with open("/proc/meminfo", "r", encoding="utf-8", errors="ignore") as fh:
                for line in fh:
                    if line.startswith("MemTotal:"):
                        parts = line.split()
                        if len(parts) >= 2 and parts[1].isdigit():
                            return round(int(parts[1]) / (1024**2), 1)

        if hasattr(os, "sysconf"):
            page_size = os.sysconf("SC_PAGE_SIZE")
            phys_pages = os.sysconf("SC_PHYS_PAGES")
            if page_size > 0 and phys_pages > 0:
                return round((page_size * phys_pages) / (1024**3), 1)
    except Exception:
        pass
    return 16.0


def _detect_cpu_brand(sys_name: str) -> str:
    """Detect human-readable CPU brand string."""
    try:
        if sys_name == "darwin":
            brand = _run_cmd(["sysctl", "-n", "machdep.cpu.brand_string"])
            if brand:
                return brand
        proc = platform.processor()
        if proc:
            return proc
    except Exception:
        pass
    return platform.machine() or "Unknown CPU"


def _detect_nvidia_gpu() -> tuple[str | None, float | None]:
    """Detect discrete NVIDIA GPU name and VRAM in GiB via nvidia-smi if available."""
    try:
        if not shutil.which("nvidia-smi"):
            return None, None
        out = _run_cmd(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.total",
                "--format=csv,noheader,nounits",
            ],
            timeout=2.5,
        )
        if not out:
            return None, None
        first_line = out.splitlines()[0]
        parts = [p.strip() for p in first_line.split(",")]
        gpu_name = parts[0] if parts else None
        vram_gb: float | None = None
        if len(parts) >= 2:
            try:
                vram_gb = round(float(parts[1]) / 1024.0, 1)
            except ValueError:
                vram_gb = None
        return gpu_name, vram_gb
    except Exception:
        return None, None


def get_hardware_profiles() -> dict[str, dict[str, Any]]:
    """Return reference profiles for Windows 16GB GPU VRAM and macOS 18GB Unified RAM."""
    return {
        "windows_16gb_gpu": {
            "id": "windows_16gb_gpu",
            "label": "Windows • 16GB GPU VRAM",
            "recommended_provider": "ollama",
            "alternative_providers": ["LM Studio (OpenAI-compatible :1234/v1)", "llama.cpp server"],
            "safe_model_budget_gb": 11.5,
            "recommended_num_ctx": 8192,
            "concurrency_policy": "Sequential (1 job at a time to prevent CUDA VRAM spillover)",
            "primary_model": "qwen2.5:14b-instruct-q4_K_M",
            "summary": (
                "16GB discrete VRAM runs 14B Q4_K_M (~9.0GB weights + ~2.2GB 8K KV cache) "
                "completely inside GPU memory with ~4.8GB headroom for Windows DWM and browser tabs."
            ),
        },
        "macos_18gb_ram": {
            "id": "macos_18gb_ram",
            "label": "macOS • 18GB Unified RAM",
            "recommended_provider": "ollama",
            "alternative_providers": ["mlx_lm.server (OpenAI-compatible)", "LM Studio Metal"],
            "safe_model_budget_gb": 10.5,
            "recommended_num_ctx": 8192,
            "concurrency_policy": "Sequential (1 job at a time to avoid macOS swap pressure)",
            "primary_model": "qwen2.5:14b-instruct-q4_K_M",
            "summary": (
                "18GB Apple Silicon Unified Memory allocates ~12.5-13.5GB max Metal wired working set; "
                "14B Q4_K_M (~9.0GB) at num_ctx=8192 or Llama 3.1 8B Q6_K (~6.6GB) keeps IDE & Chrome responsive."
            ),
        },
    }


def detect_host_hardware() -> dict[str, Any]:
    """Inspect current host OS, CPU, RAM, and GPU budget safely."""
    raw_system = platform.system()
    sys_lower = raw_system.lower()
    if sys_lower == "darwin":
        os_name = "macOS"
    elif sys_lower == "windows":
        os_name = "Windows"
    elif sys_lower == "linux":
        os_name = "Linux"
    else:
        os_name = raw_system or "Unknown"

    arch = platform.machine() or "unknown"
    apple_silicon = sys_lower == "darwin" and arch.lower() in {"arm64", "aarch64"}
    total_ram_gb = _detect_total_ram_gb(sys_lower)
    cpu_brand = _detect_cpu_brand(sys_lower)
    cpu_cores = os.cpu_count() or 1

    gpu_name, gpu_vram_gb = _detect_nvidia_gpu()
    unified_memory = apple_silicon
    metal_working_set_budget_gb: float | None = None

    if apple_silicon and not gpu_name:
        gpu_name = f"{cpu_brand} Integrated Metal GPU (Unified Memory)"
        metal_working_set_budget_gb = round(total_ram_gb * 0.72, 1)

    if sys_lower == "darwin":
        detected_profile = "macos_18gb_ram"
        profile_label = f"macOS ({total_ram_gb} GB {'Unified ' if unified_memory else ''}RAM)"
    elif gpu_vram_gb is not None:
        detected_profile = "windows_16gb_gpu"
        profile_label = f"{os_name} ({gpu_name} • {gpu_vram_gb} GB VRAM)"
    elif sys_lower == "windows":
        detected_profile = "windows_16gb_gpu"
        profile_label = f"Windows ({total_ram_gb} GB System RAM • 16GB GPU Tier)"
    else:
        detected_profile = "windows_16gb_gpu"
        profile_label = f"{os_name} ({arch} • {total_ram_gb} GB RAM)"

    return {
        "os": os_name,
        "platform_system": sys_lower,
        "os_version": platform.platform(),
        "architecture": arch,
        "cpu_brand": cpu_brand,
        "cpu_cores": cpu_cores,
        "total_ram_gb": total_ram_gb,
        "apple_silicon": apple_silicon,
        "unified_memory": unified_memory,
        "gpu_name": gpu_name,
        "gpu_vram_gb": gpu_vram_gb,
        "metal_working_set_budget_gb": metal_working_set_budget_gb,
        "detected_profile": detected_profile,
        "profile_label": profile_label,
        "recommended_num_ctx": 8192,
        "recommended_concurrency": 1,
        "hardware_profiles": get_hardware_profiles(),
    }


def get_recommended_models(host_hardware: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Return concrete Local LLM model recommendations for Windows 16GB GPU & macOS 18GB RAM."""
    hw = host_hardware or detect_host_hardware()
    detected_profile = hw.get("detected_profile", "macos_18gb_ram")

    windows_models: list[dict[str, Any]] = [
        {
            "id": "qwen2.5:14b-instruct-q4_K_M",
            "model": "qwen2.5:14b-instruct-q4_K_M",
            "tag": "qwen2.5:14b-instruct-q4_K_M",
            "name": "Qwen 2.5 14B Instruct (Q4_K_M)",
            "target_hardware": "Windows 16GB GPU VRAM",
            "hardware_profile": "windows_16gb_gpu",
            "platform": "Windows 16GB GPU VRAM",
            "vram_gb": 9.0,
            "ram_gb": 16.0,
            "memory_gb": "~9.0 GB VRAM",
            "quantization": "Q4_K_M",
            "context_window": 8192,
            "num_ctx": 8192,
            "tier": "Primary Quality",
            "best_for": "Highest accuracy JSON CV parsing, ATS keyword tailoring & executive Letters of Introduction",
            "description": (
                "Uses ~9.0GB VRAM for weights plus ~2.2GB KV cache at 8192 context, fitting comfortably "
                "inside a 16GB Windows GPU with headroom for desktop & browser rendering."
            ),
            "notes": "Recommended default for 16GB NVIDIA/AMD GPUs on Windows.",
            "pull_command": "ollama pull qwen2.5:14b-instruct-q4_K_M",
            "is_recommended_for_host": detected_profile == "windows_16gb_gpu",
        },
        {
            "id": "llama3.1:8b-instruct-q8_0",
            "model": "llama3.1:8b-instruct-q8_0",
            "tag": "llama3.1:8b-instruct-q8_0",
            "name": "Llama 3.1 8B Instruct (Q8_0)",
            "target_hardware": "Windows 16GB GPU VRAM",
            "hardware_profile": "windows_16gb_gpu",
            "platform": "Windows 16GB GPU VRAM",
            "vram_gb": 8.5,
            "ram_gb": 16.0,
            "memory_gb": "~8.5 GB VRAM",
            "quantization": "Q8_0",
            "context_window": 8192,
            "num_ctx": 8192,
            "tier": "High-Precision Fast",
            "best_for": "Near-lossless 8-bit precision for natural cover letters and fast batch CV tailoring",
            "description": (
                "8-bit quantization (~8.5GB VRAM) eliminates low-bit phrasing artifacts while delivering "
                "very high token/sec throughput on 16GB GPUs."
            ),
            "notes": "Ideal when batch-tailoring 10+ job postings sequentially on Windows 16GB VRAM.",
            "pull_command": "ollama pull llama3.1:8b-instruct-q8_0",
            "is_recommended_for_host": detected_profile == "windows_16gb_gpu",
        },
        {
            "id": "gemma2:9b-instruct-q6_K",
            "model": "gemma2:9b-instruct-q6_K",
            "tag": "gemma2:9b-instruct-q6_K",
            "name": "Gemma 2 9B Instruct (Q6_K)",
            "target_hardware": "Windows 16GB GPU VRAM",
            "hardware_profile": "windows_16gb_gpu",
            "platform": "Windows 16GB GPU VRAM",
            "vram_gb": 7.6,
            "ram_gb": 16.0,
            "memory_gb": "~7.6 GB VRAM",
            "quantization": "Q6_K",
            "context_window": 8192,
            "num_ctx": 8192,
            "tier": "Polished Prose",
            "best_for": "Crisp, human-sounding Letters of Introduction and concise bullet point rewrites",
            "description": (
                "Compact ~7.6GB VRAM footprint with strong instruction adherence and polished business writing tone."
            ),
            "notes": "Leaves >6GB free GPU VRAM even during heavy multi-tab browser workflows.",
            "pull_command": "ollama pull gemma2:9b-instruct-q6_K",
            "is_recommended_for_host": detected_profile == "windows_16gb_gpu",
        },
    ]

    macos_models: list[dict[str, Any]] = [
        {
            "id": "qwen2.5:14b-instruct-q4_K_M",
            "model": "qwen2.5:14b-instruct-q4_K_M",
            "tag": "qwen2.5:14b-instruct-q4_K_M",
            "name": "Qwen 2.5 14B Instruct (Q4_K_M)",
            "target_hardware": "macOS 18GB Unified RAM",
            "hardware_profile": "macos_18gb_ram",
            "platform": "macOS 18GB Unified RAM",
            "vram_gb": 9.0,
            "ram_gb": 9.0,
            "memory_gb": "~9.0 GB Unified Metal Working Set",
            "quantization": "Q4_K_M",
            "context_window": 8192,
            "num_ctx": 8192,
            "tier": "Primary Quality",
            "best_for": "Maximum tailoring intelligence & strict JSON adherence on 18GB Apple Silicon",
            "description": (
                "~9.0GB Metal working set at num_ctx=8192 stays safely under macOS's ~13GB wired Metal limit "
                "on an 18GB Unified RAM Mac while delivering 14B-class reasoning."
            ),
            "notes": "Keep num_ctx=8192 and sequential batch mode for zero memory swap on 18GB Macs.",
            "pull_command": "ollama pull qwen2.5:14b-instruct-q4_K_M",
            "is_recommended_for_host": detected_profile == "macos_18gb_ram",
        },
        {
            "id": "llama3.1:8b-instruct-q6_K",
            "model": "llama3.1:8b-instruct-q6_K",
            "tag": "llama3.1:8b-instruct-q6_K",
            "name": "Llama 3.1 8B Instruct (Q6_K)",
            "target_hardware": "macOS 18GB Unified RAM",
            "hardware_profile": "macos_18gb_ram",
            "platform": "macOS 18GB Unified RAM",
            "vram_gb": 6.6,
            "ram_gb": 6.6,
            "memory_gb": "~6.6 GB Unified Metal Working Set",
            "quantization": "Q6_K",
            "context_window": 8192,
            "num_ctx": 8192,
            "tier": "Ultra-Fast Multitasking",
            "best_for": "Ultra-fast tailoring while keeping Chrome, VS Code/IDE, and Docker smooth on 18GB RAM",
            "description": (
                "Uses only ~6.6GB Unified RAM on Apple Metal, leaving >11GB free for macOS, browser tabs, "
                "and development tools with zero thermal throttling."
            ),
            "notes": "Best everyday driver on 18GB MacBook Pro when running heavy browser + IDE sessions.",
            "pull_command": "ollama pull llama3.1:8b-instruct-q6_K",
            "is_recommended_for_host": detected_profile == "macos_18gb_ram",
        },
        {
            "id": "qwen2.5:7b-instruct-q8_0",
            "model": "qwen2.5:7b-instruct-q8_0",
            "tag": "qwen2.5:7b-instruct-q8_0",
            "name": "Qwen 2.5 7B Instruct (Q8_0)",
            "target_hardware": "macOS 18GB Unified RAM",
            "hardware_profile": "macos_18gb_ram",
            "platform": "macOS 18GB Unified RAM",
            "vram_gb": 8.1,
            "ram_gb": 8.1,
            "memory_gb": "~8.1 GB Unified Metal Working Set",
            "quantization": "Q8_0",
            "context_window": 8192,
            "num_ctx": 8192,
            "tier": "High-Fidelity JSON",
            "best_for": "Fast, 8-bit structured CV profile extraction and screening Q&A generation",
            "description": (
                "8-bit quantized 7B model (~8.1GB working set) offering snappy Metal inference and reliable "
                "JSON schema formatting."
            ),
            "notes": "Also pairs well with mlx_lm.server on Apple Silicon.",
            "pull_command": "ollama pull qwen2.5:7b-instruct-q8_0",
            "is_recommended_for_host": detected_profile == "macos_18gb_ram",
        },
    ]

    if detected_profile == "macos_18gb_ram":
        return macos_models + windows_models
    return windows_models + macos_models
