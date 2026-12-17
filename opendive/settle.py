"""Pixel-level settle detection with DXGI Desktop Duplication.

Idea from PandaDive by AICodeKing (https://github.com/aicodeking/PandaDive), which
keeps a ScreenCaptureKit stream on macOS and treats the screen as settled once no
visible change happened for a short window. On Windows, Desktop Duplication gives
the same signal almost for free: `grab()` returns None (in ~0.2 ms) when nothing
was presented since the last call, so the agent learns "the UI stopped changing"
without re-reading the whole UI Automation tree several times.

Each new frame is reduced to a 32x18 grayscale signature; the largest per-cell
difference decides whether it is a real change, so a blinking caret or a ticking
clock does not count but a small popup does.

Only the primary display is watched. Anywhere else, or if duplication is not
available (remote desktop, secure desktop, old drivers), `available` is False and
callers fall back to re-reading UI Automation.
"""
from __future__ import annotations

import threading
import time
from typing import Callable

SIG_W, SIG_H = 32, 18
THRESHOLD = 12        # per-cell change (0-255) that counts as "the screen changed"
MINIMUM = 0.05        # never settle sooner than this after the action
WINDOW = 0.06         # the screen must hold still this long
MAXIMUM = 0.5         # give up waiting (the caller reads the UI anyway)
POLL = 0.008


def signature(frame) -> bytes:
    """32x18 grayscale cell means of a BGRA numpy frame (subsampled for speed)."""
    import numpy as np

    g = frame[::4, ::4, 1]  # green channel ~ luminance, every 4th pixel
    h, w = g.shape
    ch, cw = h // SIG_H, w // SIG_W
    cells = g[: ch * SIG_H, : cw * SIG_W].reshape(SIG_H, ch, SIG_W, cw).mean(axis=(1, 3))
    return cells.astype(np.uint8).tobytes()


def difference(a: bytes | None, b: bytes | None) -> int:
    if a is None or b is None or len(a) != len(b):
        return 255
    return max(abs(x - y) for x, y in zip(a, b))



class FrameWatcher:
    """Tells when the primary screen stopped changing. Thread-safe, created lazily."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cam = None
        self._failed = False
        self._last: bytes | None = None
        self.size: tuple[int, int] = (0, 0)

    def _camera(self):
        if self._cam is None and not self._failed:
            try:
                import dxcam

                self._cam = dxcam.create(output_color="BGRA")
                self.size = (self._cam.width, self._cam.height)
            except Exception:
                self._failed = True
        return self._cam

    def covers(self, rect: tuple[int, int, int, int] | None) -> bool:
        """True if the window rect's centre is on the watched (primary) display."""
        if self._camera() is None:
            return False
        if rect is None:
            return True
        cx, cy = (rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2
        return 0 <= cx < self.size[0] and 0 <= cy < self.size[1]

    def _grab(self) -> bytes | None:
        cam = self._camera()
        if cam is None:
            return None
        try:
            frame = cam.grab()
        except Exception:
            self._failed, self._cam = True, None
            return None
        return None if frame is None else signature(frame)

    def mark(self) -> None:
        """Call right before acting: absorbs frames presented before the action."""
        with self._lock:
            sig = self._grab()
            if sig is not None:
                self._last = sig

    def wait(self, sleep: Callable[[float], None], minimum: float = MINIMUM, window: float = WINDOW,
             maximum: float = MAXIMUM) -> str:
        """Block until the screen held still. Returns 'stillness', 'timeout' or 'unavailable'.

        A frame must be presented after the action; until then (an effect that has not
        painted, or no effect at all) the wait runs to `maximum`.
        """
        with self._lock:
            if self._camera() is None:
                return "unavailable"
            start = time.monotonic()
            changed_at: float | None = None
            last_sig = self._last
            while True:
                now = time.monotonic()
                sig = self._grab()
                if self._failed:
                    return "unavailable"
                if sig is not None:
                    # The first frame after the action counts whatever its size (a small
                    # change may sit under the threshold); after that only real changes do.
                    if changed_at is None or difference(last_sig, sig) > THRESHOLD:
                        changed_at = now
                    last_sig = sig
                    self._last = sig
                if changed_at is not None and now - start >= minimum and now - changed_at >= window:
                    return "stillness"
                if now - start >= maximum:
                    return "timeout"
                sleep(POLL)


_WATCHER: FrameWatcher | None = None


def watcher() -> FrameWatcher:
    global _WATCHER
    if _WATCHER is None:
        _WATCHER = FrameWatcher()
    return _WATCHER
