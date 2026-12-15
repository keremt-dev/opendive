"""Command box: press the hotkey, type what you want, the agent does it."""
from __future__ import annotations

import threading
import tkinter as tk

from pynput import keyboard

from . import winapi
from .agent import Agent
from .config import Settings
from .overlay import ConfirmDialog, Overlay, UiBridge

HELP = "Kısayol: {hotkey} aç/kapat  ·  Durdur: Esc Esc veya fareyi oynat  ·  Enter: çalıştır"


class CommandBox:
    def __init__(self, root: tk.Tk, bridge: UiBridge, overlay: Overlay, settings: Settings):
        self.root = root
        self.bridge = bridge
        self.overlay = overlay
        self.settings = settings
        self.agent: Agent | None = None

        win = tk.Toplevel(root)
        win.title("OpenDive")
        win.attributes("-topmost", True)
        win.configure(bg="#111827", padx=14, pady=12)
        win.protocol("WM_DELETE_WINDOW", self.quit)
        self.win = win

        row = tk.Frame(win, bg="#111827")
        row.pack(fill="x")
        self.entry = tk.Entry(row, font=("Segoe UI", 13), relief="flat", bg="#1f2937", fg="white",
                              insertbackground="white", width=52)
        self.entry.pack(side="left", fill="x", expand=True, ipady=6)
        self.entry.bind("<Return>", lambda e: self.run())
        win.bind("<Escape>", lambda e: self.hide())
        self.button = tk.Button(row, text="Çalıştır", font=("Segoe UI", 10, "bold"), relief="flat",
                                bg="#22d3ee", fg="#111827", padx=12, command=self.run)
        self.button.pack(side="left", padx=(8, 0), ipady=4)

        hotkey_label = settings.hotkey.replace("<", "").replace(">", "").title()
        tk.Label(win, text=HELP.format(hotkey=hotkey_label), font=("Segoe UI", 9), fg="#9ca3af",
                 bg="#111827").pack(anchor="w", pady=(8, 4))
        self.log = tk.Text(win, height=8, font=("Consolas", 9), bg="#0b1220", fg="#d1d5db", relief="flat",
                           wrap="word", state="disabled")
        self.log.pack(fill="both", expand=True)

        win.update_idletasks()
        pw, _ = winapi.primary_screen()
        win.geometry(f"+{(pw - win.winfo_width()) // 2}+80")
        self.show()

        self.hotkeys = keyboard.GlobalHotKeys({settings.hotkey: lambda: self.bridge.call(self.toggle)})
        self.hotkeys.start()

    # window ---------------------------------------------------------------
    def show(self) -> None:
        self.win.deiconify()
        self.win.lift()
        self.win.focus_force()
        self.entry.focus_set()

    def hide(self) -> None:
        self.win.withdraw()

    def toggle(self) -> None:
        if self.agent is not None:
            self.agent.stop("kısayol ile durduruldu")
            return
        if self.win.state() == "withdrawn":
            self.show()
        else:
            self.hide()

    def write(self, line: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", line + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def quit(self) -> None:
        if self.agent is not None:
            self.agent.stop("uygulama kapatıldı")
        self.hotkeys.stop()
        self.root.quit()

    # run ------------------------------------------------------------------
    def run(self) -> None:
        task = self.entry.get().strip()
        if not task or self.agent is not None:
            return
        self.write(f"\n▶ {task}")
        agent = Agent(self.settings, overlay=self.overlay,
                      on_event=lambda text: self.bridge.call(lambda: self.write(text)))
        agent.executor.confirm = ConfirmDialog(self.root, self.bridge, lambda: agent.guard.stopped)
        self.agent = agent
        self.hide()  # Windows hands the foreground back to the window the user was in

        def worker():
            try:
                agent.run(task)
            finally:
                self.bridge.call(self._done)

        threading.Thread(target=worker, name="opendive-agent", daemon=True).start()

    def _done(self) -> None:
        self.agent = None
        self.entry.delete(0, "end")
        self.show()
