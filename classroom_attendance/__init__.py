"""Offline classroom attendance. Importing this package loads no heavy library.

    from classroom_attendance import FaceEngine
    engine = FaceEngine("classroom_attendance/config.yaml").start(camera=False)
"""
from __future__ import annotations

__all__ = ["FaceEngine", "__version__"]
__version__ = "1.0.0"


def __getattr__(name):
    if name == "FaceEngine":
        from classroom_attendance.engine import FaceEngine
        return FaceEngine
    raise AttributeError(name)
