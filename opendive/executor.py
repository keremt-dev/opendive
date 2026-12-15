"""Turn the model's tool calls into real mouse/keyboard/UIA actions."""
from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass
from typing import Callable, Protocol

import uiautomation as auto

from . import safety, winapi
from .guard import Guard
from .uia import Element, Observation

KNOWN_APPS = {
    "notepad": "notepad.exe", "not defteri": "notepad.exe", "notdefteri": "notepad.exe",
    "calculator": "calc.exe", "hesap makinesi": "calc.exe",
    "explorer": "explorer.exe", "file explorer": "explorer.exe", "dosya gezgini": "explorer.exe",
    "settings": "ms-settings:", "ayarlar": "ms-settings:",
    "paint": "mspaint.exe",
    "edge": "msedge.exe", "microsoft edge": "msedge.exe",
    "chrome": "chrome.exe", "google chrome": "chrome.exe",
    "word": "winword.exe", "excel": "excel.exe", "powerpoint": "powerpnt.exe",
    "outlook": "olk.exe",
}

SHELL_LIKE = re.compile(
    r"(?<!\w)(cmd|powershell|pwsh|wt|terminal|komut istemi|regedit|wscript|cscript|mshta|rundll32)(?:\.exe)?(?!\w)"
    r"|\.(bat|cmd|ps1|vbs|js|msi)\b", re.IGNORECASE)


class OverlayLike(Protocol):
    def show_target(self, rect: tuple[int, int, int, int], label: str) -> None: ...
    def status(self, text: str) -> None: ...


ConfirmFn = Callable[[str, str], bool]  # (action description, reason) -> approved?


@dataclass
class StepResult:
    text: str
    finished: bool = False
    success: bool = False
    summary: str = ""
    wants_screenshot: bool = False


class ToolError(Exception):
    pass


class Executor:
    def __init__(self, guard: Guard, overlay: OverlayLike, confirm: ConfirmFn, mouse_ms: int = 150,
                 paste_min: int = 12):
        self.guard = guard
        self.overlay = overlay
        self.confirm = confirm
        self.mouse_s = mouse_ms / 1000
        self.paste_min = paste_min  # texts at least this long are pasted (0 disables pasting)
        # Which window keyboard/mouse input must go to. Starts as the observed foreground window
        # and follows focus_window / launch_app within a batch of tool calls.
        self.expected_hwnd: int | None = None
        self.switched = False

    def begin_turn(self, obs: Observation) -> None:
        self.expected_hwnd = obs.window.hwnd if obs.window else None
        self.switched = False

    def _switched_to(self, hwnd: int | None) -> None:
        self.expected_hwnd = hwnd
        self.switched = True

    # entry point ------------------------------------------------------------
    def execute(self, name: str, args: dict, obs: Observation) -> StepResult:
        self.guard.check()
        handler = getattr(self, f"_do_{name}", None)
        if handler is None:
            return StepResult(f"ERROR: unknown tool {name!r}")
        intent = str(args.get("intent") or name)
        if name not in ("finish", "screenshot"):
            self.overlay.status(intent)
        try:
            return handler(args, obs, intent)
        except ToolError as e:
            return StepResult(f"ERROR: {e}")
        except winapi.InputBlocked as e:
            return StepResult(f"ERROR: {e}")

    # helpers ----------------------------------------------------------------
    def _element(self, obs: Observation, element_id) -> Element:
        if self.switched:
            raise ToolError("the window changed earlier in this turn, so element ids from the previous "
                            "observation are not valid. Wait for the next observation.")
        try:
            el = obs.elements.get(int(element_id))
        except (TypeError, ValueError):
            el = None
        if el is None:
            raise ToolError(f"element {element_id} is not in the latest observation (ids change every step)")
        return el

    def _gate(self, description: str, **kw) -> None:
        """Ask the user before risky actions; raise ToolError if they decline."""
        reason = safety.assess(**kw)
        if reason:
            self._ask(description, reason)

    def _ask(self, description: str, reason: str) -> None:
        self.overlay.status("Onayınız bekleniyor…")
        self.guard.paused = True
        try:
            approved = self.confirm(description, reason)
        finally:
            self.guard.resume_after_pause()
        self.guard.check()
        if not approved:
            raise ToolError("the user declined this action. Do not retry it; choose another way or finish.")

    def _target_window(self, obs: Observation) -> winapi.WinInfo | None:
        """The window input will actually reach (for safety checks)."""
        if self.switched:
            return winapi.info(self.expected_hwnd) if self.expected_hwnd else None
        return obs.window

    def _ensure_window(self, obs: Observation, el: Element | None = None) -> None:
        """Make sure input goes where the model expects; never type into a different window."""
        if el is not None and obs.window is not None and el.root_hwnd != obs.window.hwnd:
            return  # popup/menu element: re-activating the owner would close the menu
        target = self.expected_hwnd
        if target is None or winapi.foreground_window() == target:
            return
        if not winapi.activate(target):
            raise ToolError(f'could not bring "{winapi.window_title(target)}" to the front; input was not sent')

    def _click_element(self, el: Element, label: str, double=False, right=False) -> None:
        if el.has_area:
            self.overlay.show_target(el.rect, label)
            x, y = el.center
            winapi.click(x, y, "right" if right else "left", double, self.mouse_s)
            return
        inv = el.control.GetPattern(auto.PatternId.InvokePattern)
        if inv is None or right or double:
            raise ToolError(f"{el.describe()} has no on-screen position")
        inv.Invoke()

    # tools ------------------------------------------------------------------
    def _do_click(self, a, obs, intent):
        el = self._element(obs, a.get("element_id"))
        self._gate(f"{intent}\n→ {el.describe()} öğesine tıklanacak", flagged=bool(a.get("irreversible")),
                   element=el, window=obs.window, clicks=True)
        self._ensure_window(obs, el)
        self.guard.check()
        self._click_element(el, intent, bool(a.get("double")), bool(a.get("right")))
        kind = "double-clicked" if a.get("double") else "right-clicked" if a.get("right") else "clicked"
        return StepResult(f"{kind} {el.describe()}")

    def _do_type_text(self, a, obs, intent):
        text = str(a.get("text", ""))
        el = self._element(obs, a["element_id"]) if a.get("element_id") is not None else None
        submit = bool(a.get("submit"))
        preview = text if len(text) <= 120 else text[:117] + "…"
        self._gate(f"{intent}\n→ yazılacak: “{preview}”" + (" + Enter" if submit else ""),
                   flagged=bool(a.get("irreversible")), element=el, window=self._target_window(obs), submit=submit)
        self._ensure_window(obs, el)
        self.guard.check()
        replaced = False
        if el is not None:
            if el.has_area:
                self.overlay.show_target(el.rect, intent)
            if a.get("replace"):
                vp = el.control.GetPattern(auto.PatternId.ValuePattern)
                if vp is not None and not vp.IsReadOnly:
                    vp.SetValue(text)
                    replaced = True
            if not replaced:
                try:
                    el.control.SetFocus()
                except Exception:
                    self._click_element(el, intent)
                time.sleep(0.05)
        method = "set"
        if not replaced:
            if a.get("replace"):
                winapi.press_combo("ctrl+a")
            if self.paste_min and len(text) >= self.paste_min and winapi.paste_text(text):
                method = "pasted"
            else:
                winapi.type_text(text)
                method = "typed"
        if submit:
            self.guard.check()
            winapi.press_combo("enter")
        target = el.describe() if el else "keyboard focus"
        return StepResult(f"{method} {len(text)} chars into {target}" + (" and pressed Enter" if submit else ""))

    def _do_press_keys(self, a, obs, intent):
        keys = str(a.get("keys", "")).strip()
        combo = winapi.normalize_combo(keys)
        if combo in ("alt+tab", "win+tab"):
            raise ToolError("use focus_window instead of alt+tab")
        repeat = max(1, min(int(a.get("repeat") or 1), 20))
        self._gate(f"{intent}\n→ tuş: {combo}" + (f" ×{repeat}" if repeat > 1 else ""),
                   flagged=bool(a.get("irreversible")), window=self._target_window(obs), keys=combo)
        self._ensure_window(obs)
        for _ in range(repeat):
            self.guard.check()
            winapi.press_combo(combo)
            if repeat > 1:
                time.sleep(0.03)
        return StepResult(f"pressed {combo}" + (f" x{repeat}" if repeat > 1 else ""))

    def _do_scroll(self, a, obs, intent):
        direction = a.get("direction", "down")
        amount = max(1, min(int(a.get("amount") or 5), 30))
        if a.get("element_id") is not None:
            el = self._element(obs, a["element_id"])
            x, y = el.center
        elif obs.window:
            l, t, r, b = obs.window.rect
            x, y = (l + r) // 2, (t + b) // 2
        else:
            x, y = winapi.cursor_pos()
        self._ensure_window(obs)
        winapi.move_mouse(x, y, self.mouse_s)
        sign = 1 if direction in ("up", "right") else -1
        winapi.scroll(sign * amount, horizontal=direction in ("left", "right"))
        return StepResult(f"scrolled {direction} {amount}")

    def _do_focus_window(self, a, obs, intent):
        w = obs.window_by_ref(a.get("window", ""))
        if w is None:
            raise ToolError(f"unknown window {a.get('window')!r}")
        if not winapi.activate(w.hwnd):
            raise ToolError(f'Windows refused to focus "{w.title}"; try launch_app or wait for the next observation')
        self._switched_to(w.hwnd)
        return StepResult(f'focused "{w.title}"')

    def _do_launch_app(self, a, obs, intent):
        name = str(a.get("name", "")).strip()
        if not name:
            raise ToolError("name is required")
        if SHELL_LIKE.search(name):
            self._ask(f"{intent}\n→ başlatılacak: {name}", "komut satırı/betik çalıştırabilen bir program")
        before = winapi.foreground_window()
        target = KNOWN_APPS.get(name.lower(), name)
        started = False
        try:
            os.startfile(target)  # exe on App Paths, URI (ms-settings:), URL or file path
            started = True
        except OSError:
            pass
        if not started:
            # Fall back to Start menu search, like a person would.
            winapi.press_combo("win")
            self.guard.sleep(0.8)
            winapi.type_text(name)
            self.guard.sleep(1.0)
            winapi.press_combo("enter")
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            self.guard.sleep(0.1)
            fg = winapi.foreground_window()
            if fg and fg != before and winapi.window_title(fg):
                # no extra sleep: the agent's settle step waits for the window to finish drawing
                self._switched_to(fg)
                return StepResult(f'launched; foreground is now "{winapi.window_title(fg)}"')
        self._switched_to(None)
        raise ToolError("launch requested but no new foreground window appeared; check OPEN WINDOWS in the "
                        "next observation (the app may already be open: use focus_window)")

    def _do_click_xy(self, a, obs, intent):
        if not obs.screenshot_b64:
            raise ToolError("no screenshot in the latest observation; call screenshot first")
        if self.switched:
            raise ToolError("the window changed earlier in this turn; the screenshot is stale")
        sx = obs.shot_origin[0] + int(int(a["x"]) / obs.shot_scale)
        sy = obs.shot_origin[1] + int(int(a["y"]) / obs.shot_scale)
        self._gate(f"{intent}\n→ ekranda ({sx}, {sy}) noktasına tıklanacak",
                   flagged=bool(a.get("irreversible")))
        self._ensure_window(obs)
        self.guard.check()
        self.overlay.show_target((sx - 14, sy - 14, sx + 14, sy + 14), intent)
        winapi.click(sx, sy, "right" if a.get("right") else "left", bool(a.get("double")), self.mouse_s)
        return StepResult(f"clicked screen point ({sx}, {sy})")

    def _do_wait(self, a, obs, intent):
        secs = max(0.2, min(float(a.get("seconds") or 1), 10))
        self.guard.sleep(secs)
        return StepResult(f"waited {secs:.1f}s")

    def _do_screenshot(self, a, obs, intent):
        return StepResult("screenshot will be attached to the next observation", wants_screenshot=True)

    def _do_finish(self, a, obs, intent):
        return StepResult("finished", finished=True, success=bool(a.get("success")),
                          summary=str(a.get("summary", "")))
