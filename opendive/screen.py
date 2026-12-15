"""Screenshots, used only when UI Automation is not enough (canvas, games, images)."""
from __future__ import annotations

import base64
import io

import mss
from PIL import Image


def capture(near: tuple[int, int, int, int] | None = None, max_width: int = 1280
            ) -> tuple[str, tuple[int, int], float, tuple[int, int]]:
    """Grab the monitor that contains `near` (a window rect).

    Returns (base64 JPEG, monitor origin, scale applied, image size). A pixel
    (x, y) in the image is screen point origin + (x, y) / scale.
    """
    with mss.mss() as sct:
        monitors = sct.monitors[1:] or [sct.monitors[0]]
        mon = monitors[0]
        if near:
            cx, cy = (near[0] + near[2]) // 2, (near[1] + near[3]) // 2
            for m in monitors:
                if m["left"] <= cx < m["left"] + m["width"] and m["top"] <= cy < m["top"] + m["height"]:
                    mon = m
                    break
        raw = sct.grab(mon)
    img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
    scale = min(1.0, max_width / img.width)
    if scale < 1.0:
        img = img.resize((int(img.width * scale), int(img.height * scale)), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=70)
    return base64.b64encode(buf.getvalue()).decode(), (mon["left"], mon["top"]), scale, img.size
