"""On-screen layer: target highlight, status pill and the confirmation dialog.

Tk is single-threaded, so the agent thread never touches widgets directly:
it queues callables through UiBridge, which the Tk thread runs.
"""
from __future__ import annotations

import queue
import threading
import tkinter as tk
from contextlib import contextmanager
from typing import Callable

from . import winapi

KEY_COLOR = "#ff00fe"  # made fully transparent
ACCENT = "#22d3ee"
PILL_BG = "#111827"


class UiBridge:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.queue: queue.Queue[Callable[[], None]] = queue.Queue()
        self.main_thread = threading.current_thread()
        root.after(20, self._pump)

    def _pump(self) -> None:
        while True:
            try:
                fn = self.queue.get_nowait()
            except queue.Empty:
                break
            try:
                fn()
            except Exception as e:  # never let a UI glitch kill the loop
                print(f"[ui] {e!r}")
        self.root.after(20, self._pump)

    def call(self, fn: Callable[[], None]) -> None:
        if threading.current_thread() is self.main_thread:
            fn()
        else:
            self.queue.put(fn)

    def call_sync(self, fn: Callable[[], object], timeout: float = 3.0):
        if threading.current_thread() is self.main_thread:
            return fn()
        done = threading.Event()
        box: dict = {}

        def wrapper():
            try:
                box["value"] = fn()
            finally:
                done.set()

        self.queue.put(wrapper)
        done.wait(timeout)
        return box.get("value")


class Overlay:
    """Full-desktop, click-through, never-focused transparent window."""

    def __init__(self, root: tk.Tk, bridge: UiBridge):
        self.bridge = bridge
        vx, vy, vw, vh = winapi.virtual_screen()
        self.offset = (vx, vy)
        win = tk.Toplevel(root)
        win.withdraw()
        win.overrideredirect(True)
        win.geometry(f"{vw}x{vh}+{vx}+{vy}")
        win.configure(bg=KEY_COLOR)
        win.attributes("-topmost", True)
        win.attributes("-transparentcolor", KEY_COLOR)
        self.canvas = tk.Canvas(win, bg=KEY_COLOR, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        win.deiconify()
        win.update_idletasks()
        winapi.make_click_through(int(win.wm_frame(), 16))
        self.win = win
        self._target_job = None

    # public, thread-safe ----------------------------------------------------
    def show_target(self, rect: tuple[int, int, int, int], label: str) -> None:
        self.bridge.call(lambda: self._draw_target(rect, label))

    def status(self, text: str) -> None:
        self.bridge.call(lambda: self._draw_status(text))

    def clear(self) -> None:
        self.bridge.call(lambda: self.canvas.delete("all"))

    @contextmanager
    def hidden(self):
        """Hide drawings while a screenshot is taken."""
        self.bridge.call_sync(lambda: (self.canvas.itemconfigure("all", state="hidden"), self.win.update()))
        try:
            yield
        finally:
            self.bridge.call(lambda: self.canvas.itemconfigure("all", state="normal"))

    # Tk thread only ---------------------------------------------------------
    def _xy(self, x: int, y: int) -> tuple[int, int]:
        return x - self.offset[0], y - self.offset[1]

    def _draw_target(self, rect, label) -> None:
        c = self.canvas
        c.delete("target")
        l, t = self._xy(rect[0], rect[1])
        r, b = self._xy(rect[2], rect[3])
        pad = 4
        c.create_rectangle(l - pad, t - pad, r + pad, b + pad, outline=ACCENT, width=3, tags="target")
        if label:
            text_id = c.create_text(l - pad + 8, t - pad - 14, text=label, anchor="w", fill="white",
                                    font=("Segoe UI", 10, "bold"), tags="target")
            x0, y0, x1, y1 = c.bbox(text_id)
            bg = c.create_rectangle(x0 - 6, y0 - 3, x1 + 6, y1 + 3, fill=ACCENT, outline=ACCENT, tags="target")
            c.tag_lower(bg, text_id)
            c.itemconfigure(text_id, fill=PILL_BG)
        if self._target_job:
            c.after_cancel(self._target_job)
        self._target_job = c.after(1500, lambda: c.delete("target"))

    def _draw_status(self, text: str) -> None:
        c = self.canvas
        c.delete("status")
        pw, ph = winapi.primary_screen()
        cx, cy = self._xy(pw // 2, ph - 110)
        label = f"✦ OpenDive  ·  {text}    (durdur: Esc Esc / fareyi oynat)"
        text_id = c.create_text(cx, cy, text=label, fill="white", font=("Segoe UI", 11), tags="status")
        x0, y0, x1, y1 = c.bbox(text_id)
        bg = c.create_rectangle(x0 - 16, y0 - 8, x1 + 16, y1 + 8, fill=PILL_BG, outline=ACCENT, width=1,
                                tags="status")
        c.tag_lower(bg, text_id)


class ConfirmDialog:
    """Blocking (for the agent thread) yes/no prompt with a short forced pause."""

    def __init__(self, root: tk.Tk, bridge: UiBridge, is_stopped: Callable[[], bool], delay_s: int = 3):
        self.root = root
        self.bridge = bridge
        self.is_stopped = is_stopped
        self.delay_s = delay_s

    def __call__(self, description: str, reason: str) -> bool:
        done = threading.Event()
        state: dict = {"ok": False, "win": None}
        self.bridge.call(lambda: self._build(description, reason, state, done))
        while not done.wait(0.1):
            if self.is_stopped():
                self.bridge.call(lambda: state["win"] and state["win"].destroy())
                return False
        return bool(state["ok"])

    def _build(self, description, reason, state, done) -> None:
        win = tk.Toplevel(self.root)
        state["win"] = win
        win.title("OpenDive – onay gerekiyor")
        win.attributes("-topmost", True)
        win.resizable(False, False)
        win.configure(bg="white", padx=22, pady=18)
        tk.Label(win, text="OpenDive şu adımı atmak istiyor:", font=("Segoe UI", 11, "bold"),
                 bg="white").pack(anchor="w")
        tk.Label(win, text=description, font=("Segoe UI", 10), bg="white", justify="left",
                 wraplength=520).pack(anchor="w", pady=(8, 4))
        tk.Label(win, text=f"Neden soruluyor: {reason}", font=("Segoe UI", 9), fg="#6b7280", bg="white",
                 justify="left", wraplength=520).pack(anchor="w", pady=(0, 14))
        row = tk.Frame(win, bg="white")
        row.pack(anchor="e")

        def finish(ok: bool):
            state["ok"] = ok
            done.set()
            win.destroy()

        cancel = tk.Button(row, text="İptal", width=12, command=lambda: finish(False))
        cancel.pack(side="right")
        approve = tk.Button(row, text="Onayla", width=14, state="disabled", command=lambda: finish(True))
        approve.pack(side="right", padx=(0, 8))
        win.bind("<Escape>", lambda e: finish(False))
        win.protocol("WM_DELETE_WINDOW", lambda: finish(False))

        def tick(n: int):
            if not win.winfo_exists():
                return
            if n > 0:
                approve.configure(text=f"Onayla ({n})")
                win.after(1000, lambda: tick(n - 1))
            else:
                approve.configure(text="Onayla", state="normal")

        tick(self.delay_s)
        win.update_idletasks()
        pw, ph = winapi.primary_screen()
        win.geometry(f"+{(pw - win.winfo_width()) // 2}+{(ph - win.winfo_height()) // 3}")
        win.lift()
        win.focus_force()
        cancel.focus_set()
