"""Explicit, time-bounded webcam capture helper.

No camera is opened on import. Call run_camera_session() only after the user
requests camera access. The camera is always released, including on errors.
Frames stay local unless the supplied callback explicitly sends them elsewhere.
"""
from __future__ import annotations

import time
from typing import Callable, Optional


def run_camera_session(
    on_frame: Callable[[object], None],
    *,
    duration_seconds: float = 60.0,
    camera_index: int = 0,
    frame_interval: float = 0.03,
) -> int:
    """Deliver webcam frames to on_frame for at most duration_seconds.

    Returns the number of frames delivered. Requires opencv-python.
    On macOS, grant camera permission to the Terminal/Python app that launches
    JARVIS in System Settings > Privacy & Security > Camera.
    """
    if duration_seconds <= 0:
        raise ValueError("duration_seconds must be greater than zero")
    if frame_interval < 0:
        raise ValueError("frame_interval cannot be negative")

    try:
        import cv2
    except ImportError as exc:
        raise RuntimeError(
            "OpenCV is missing. Install it with: python -m pip install opencv-python"
        ) from exc

    backend = cv2.CAP_AVFOUNDATION if __import__("platform").system() == "Darwin" else cv2.CAP_ANY
    camera = cv2.VideoCapture(camera_index, backend)
    if not camera.isOpened():
        camera.release()
        raise RuntimeError(
            f"Could not open camera {camera_index}. Check macOS camera permission."
        )

    delivered = 0
    deadline = time.monotonic() + float(duration_seconds)
    try:
        while time.monotonic() < deadline:
            ok, frame = camera.read()
            if not ok or frame is None:
                raise RuntimeError("The camera stopped returning frames.")
            on_frame(frame)
            delivered += 1
            remaining = deadline - time.monotonic()
            if remaining > 0 and frame_interval:
                time.sleep(min(frame_interval, remaining))
    finally:
        camera.release()
    return delivered
