"""Hardware probe: GPU, ONNX Runtime providers, cameras and camera modes."""
from __future__ import annotations

import json
import platform
import subprocess
import sys
import time


def _cmd(args, timeout=8):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                              errors="replace").stdout.strip()
    except Exception:
        return ""


def gpu_info() -> list[dict]:
    if sys.platform == "win32":
        out = _cmd(["powershell.exe", "-NoProfile", "-Command",
                    "Get-CimInstance Win32_VideoController | Select-Object Name,DriverVersion,AdapterRAM | ConvertTo-Json -Compress"])
        try:
            data = json.loads(out) if out else []
            return data if isinstance(data, list) else [data]
        except Exception:
            return [{"raw": out}] if out else []
    if sys.platform == "darwin":
        out = _cmd(["system_profiler", "SPDisplaysDataType"])
        return [{"raw": out}] if out else []
    out = _cmd(["sh", "-c", "lspci 2>/dev/null | grep -Ei 'vga|3d|display' || true"])
    return [{"raw": line} for line in out.splitlines() if line.strip()]


def onnx_info() -> dict:
    try:
        import onnxruntime as ort
        return {"version": ort.__version__, "device": ort.get_device(),
                "providers": ort.get_available_providers(),
                "selected_order": ["TensorrtExecutionProvider", "CUDAExecutionProvider",
                                   "DmlExecutionProvider", "OpenVINOExecutionProvider",
                                   "CPUExecutionProvider"]}
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}


def camera_info() -> list[dict]:
    try:
        from core import cameras
        return cameras.list_cameras()
    except Exception as exc:
        return [{"error": f"{type(exc).__name__}: {exc}"}]


def probe_camera_modes(index: int = 0, modes=None) -> list[dict]:
    """Try each mode through core.cameras.open_usb and measure delivered frames."""
    modes = modes or [(640, 480, 30), (1280, 720, 30), (1920, 1080, 30), (2560, 1440, 30), (3840, 2160, 30)]
    try:
        from core import cameras
    except Exception as exc:
        return [{"error": f"{type(exc).__name__}: {exc}"}]
    if not cameras.claim("probe", "usb", index):
        return [{"error": "camera is held by another feature"}]
    out = []
    try:
        for w, h, fps in modes:
            cap = cameras.open_usb(index, w, h, fps, "MJPG")
            if cap is None:
                out.append({"requested": [w, h, fps], "opened": False})
                continue
            actual_w = int(cap.get(3) or 0)
            actual_h = int(cap.get(4) or 0)
            actual_fps = float(cap.get(5) or 0)
            # Measure delivered frames over ~1.2 s.
            t0 = time.perf_counter()
            got, last = 0, t0
            while time.perf_counter() - t0 < 1.2:
                ok, frame = cap.read()
                if ok and frame is not None:
                    got += 1
                    last = time.perf_counter()
            elapsed = max(last - t0, 1e-6)
            out.append({"requested": [w, h, fps], "opened": True, "actual": [actual_w, actual_h],
                        "reported_fps": round(actual_fps, 2), "measured_fps": round(got / elapsed, 2),
                        "frames": got})
            cap.release()
    finally:
        cameras.release("probe")
    return out


def collect(probe_cam: bool = False, camera_index: int = 0) -> dict:
    try:
        import psutil
        cores = psutil.cpu_count(logical=True)
        ram_gb = round(psutil.virtual_memory().total / 2 ** 30, 1)
    except Exception:
        cores, ram_gb = None, None
    data = {
        "os": f"{platform.system()} {platform.release()} ({platform.platform()})",
        "python": platform.python_version(),
        "cpu": platform.processor(),
        "logical_cores": cores,
        "ram_gb": ram_gb,
        "gpu": gpu_info(),
        "onnxruntime": onnx_info(),
        "cameras": camera_info(),
    }
    try:
        import cv2
        data["opencv"] = cv2.__version__
    except Exception as exc:
        data["opencv"] = f"missing: {exc}"
    if probe_cam:
        data["camera_modes"] = probe_camera_modes(camera_index)
    return data


if __name__ == "__main__":
    print(json.dumps(collect("--cameras" in sys.argv), indent=2, ensure_ascii=False))
