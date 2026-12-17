"""Read the screen as text through Windows UI Automation.

The foreground window (plus its open menus/flyouts) is read once per step and
turned into a numbered element list the model can refer to by id. This is the
main speed trick on Windows: most steps need no screenshot at all.

Speed: a UIA CacheRequest fetches the whole on-screen subtree and every property
we need in ONE cross-process call (BuildUpdatedCache). Reading properties one by
one costs a round trip each and was 10-20x slower on busy windows. The old
per-property walker stays as a fallback.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field

import uiautomation as auto
from uiautomation.uiautomation import _AutomationClient

from . import winapi

# Element types the model can act on: always listed when visible.
INTERACTIVE = {
    "Button", "Edit", "MenuItem", "ListItem", "TreeItem", "TabItem", "Hyperlink",
    "CheckBox", "RadioButton", "ComboBox", "Document", "SplitButton", "Slider",
    "Spinner", "DataItem", "HeaderItem",
}
# Context types: listed only when they have a name (labels, section headers).
CONTEXT_IF_NAMED = {
    "Text", "Group", "Menu", "List", "Tree", "Tab", "Table", "DataGrid", "ToolBar",
    "StatusBar", "Header", "Window", "Pane", "Image", "MenuBar", "TitleBar",
}
SKIP_SUBTREE = {"ScrollBar", "Thumb"}
VALUE_TYPES = {"Edit", "ComboBox", "Spinner", "Slider", "Document"}
SELECTABLE = {"ListItem", "TabItem", "TreeItem", "RadioButton", "DataItem"}
EXPANDABLE = {"MenuItem", "TreeItem", "ComboBox", "SplitButton"}

MAX_NAME = 80
MAX_VALUE = 300

P = auto.PropertyId
_CACHED_PROPS = (
    P.NameProperty, P.ControlTypeProperty, P.BoundingRectangleProperty, P.IsOffscreenProperty,
    P.IsEnabledProperty, P.HasKeyboardFocusProperty, P.ValueValueProperty,
    P.ToggleToggleStateProperty, P.SelectionItemIsSelectedProperty,
    P.ExpandCollapseExpandCollapseStateProperty, P.IsTextPatternAvailableProperty,
)


@dataclass
class Element:
    id: int
    ctype: str
    name: str
    value: str
    rect: tuple[int, int, int, int]
    depth: int
    states: list[str]
    root_hwnd: int
    raw: object = field(repr=False)  # IUIAutomationElement or auto.Control
    _control: auto.Control | None = field(default=None, repr=False)

    @property
    def control(self) -> auto.Control:
        """uiautomation wrapper, created only when an action needs it (costs an IPC call)."""
        if self._control is None:
            self._control = (self.raw if isinstance(self.raw, auto.Control)
                             else auto.Control.CreateControlFromElement(self.raw))
        return self._control

    @property
    def center(self) -> tuple[int, int]:
        l, t, r, b = self.rect
        return (l + r) // 2, (t + b) // 2

    @property
    def has_area(self) -> bool:
        l, t, r, b = self.rect
        return r - l > 0 and b - t > 0

    def describe(self) -> str:
        return f'{self.ctype} "{self.name}"' if self.name else self.ctype


@dataclass
class Section:
    title: str
    window: winapi.WinInfo
    elements: list[Element]


@dataclass
class Observation:
    window: winapi.WinInfo | None
    sections: list[Section]
    windows: list[winapi.WinInfo]
    focused: str
    truncated: bool
    elapsed_ms: float
    method: str = "cache"
    settle: str = ""  # how the wait before this read ended (stillness/timeout/uia)
    screenshot_b64: str | None = None
    shot_origin: tuple[int, int] = (0, 0)
    shot_scale: float = 1.0
    shot_size: tuple[int, int] = (0, 0)

    @property
    def elements(self) -> dict[int, Element]:
        return {e.id: e for s in self.sections for e in s.elements}

    def window_by_ref(self, ref: str | int) -> winapi.WinInfo | None:
        text = str(ref).strip().upper().lstrip("W")
        if not text.isdigit():
            return None
        idx = int(text) - 1
        return self.windows[idx] if 0 <= idx < len(self.windows) else None

    def fingerprint(self) -> int:
        """Changes whenever anything the model would see changes."""
        fg = self.window.hwnd if self.window else 0
        items = tuple((e.ctype, e.name, e.value, tuple(e.states), e.rect)
                      for s in self.sections for e in s.elements)
        return hash((fg, self.focused, items))

    def render(self) -> str:
        lines: list[str] = []
        if self.window:
            w = self.window
            lines.append(f'FOREGROUND WINDOW: "{w.title}" [{w.process}]')
        else:
            lines.append("FOREGROUND: desktop (no application window is active)")
        if self.focused:
            lines.append(f"KEYBOARD FOCUS: {self.focused}")
        for section in self.sections:
            lines.append(f"{section.title}:")
            if not section.elements:
                lines.append("  (no accessible elements; consider a screenshot)")
            for el in section.elements:
                indent = "  " + " " * min(max(el.depth - 1, 0), 10)
                text = f'{indent}[{el.id}] {el.ctype}'
                if el.name:
                    text += f' "{_clip(el.name, MAX_NAME)}"'
                if el.value:
                    text += f' value="{_clip(el.value, MAX_VALUE)}"'
                if el.states:
                    text += " {" + ", ".join(el.states) + "}"
                lines.append(text)
        if self.truncated:
            lines.append("(element list truncated - scroll, or take a screenshot, if something is missing)")
        lines.append("OPEN WINDOWS (use focus_window):")
        fg = self.window.hwnd if self.window else None
        for i, w in enumerate(self.windows, 1):
            mark = "*" if w.hwnd == fg else ""
            mini = " (minimized)" if w.minimized else ""
            lines.append(f'  W{i}{mark} "{_clip(w.title, 70)}" [{w.process}]{mini}')
        if self.screenshot_b64:
            sw, sh = self.shot_size
            lines.append(f"SCREENSHOT attached ({sw}x{sh} px). click_xy uses these pixel coordinates.")
        return "\n".join(lines)


def _clip(text: str, limit: int) -> str:
    text = " ".join(text.replace('"', "'").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _type_name(type_id: int) -> str:
    name = auto.ControlTypeNames.get(type_id, "Custom")
    return name[:-7] if name.endswith("Control") else name


def _scalar(value):
    """UIA returns a 'not supported' COM object for unsupported properties."""
    return value if isinstance(value, (str, int, float, bool)) else None


def _states(enabled: bool, ctype: str, toggle, selected, expand, focused: bool) -> list[str]:
    states = []
    if not enabled:
        states.append("disabled")
    if ctype == "CheckBox" and toggle is not None:
        states.append({0: "unchecked", 1: "checked", 2: "mixed"}.get(toggle, "?"))
    if ctype in SELECTABLE and selected:
        states.append("selected")
    if ctype in EXPANDABLE and expand is not None:
        if expand == 0:
            states.append("collapsed")
        elif expand in (1, 2):
            states.append("expanded")
    if focused and ctype in ("Edit", "Document", "ComboBox"):
        states.append("focused")
    return states


def _document_text(control: auto.Control) -> str:
    try:
        tp = control.GetPattern(auto.PatternId.TextPattern)
        if tp is not None:
            return tp.DocumentRange.GetText(MAX_VALUE + 50)
    except Exception:
        pass
    return ""


class _Budget:
    def __init__(self, max_elements: int, max_nodes: int, deadline: float):
        self.max_elements = max_elements
        self.max_nodes = max_nodes
        self.deadline = deadline
        self.next_id = 1
        self.nodes = 0
        self.count = 0
        self.truncated = False
        self.last_name = ""

    def exhausted(self) -> bool:
        if (self.nodes >= self.max_nodes or self.count >= self.max_elements
                or time.perf_counter() > self.deadline):
            self.truncated = True
        return self.truncated

    def keep(self, ctype: str, name: str) -> bool:
        if ctype not in INTERACTIVE and ctype not in CONTEXT_IF_NAMED:
            return False
        if ctype not in INTERACTIVE and not name:
            return False
        if ctype == "Text" and all("" <= ch <= "" for ch in name):
            return False  # icon-font glyphs, meaningless as text
        if ctype == "Text" and name == self.last_name:
            return False  # label repeating the link/button just listed
        self.last_name = name
        return True

    def take_id(self) -> int:
        self.count += 1
        self.next_id += 1
        return self.next_id - 1


# ---------------------------------------------------------------------------
# Fast path: one BuildUpdatedCache call per window
# ---------------------------------------------------------------------------
def _cache_request():
    client = _AutomationClient.instance()
    uia = client.IUIAutomation
    cr = uia.CreateCacheRequest()
    for pid in _CACHED_PROPS:
        cr.AddProperty(pid)
    cr.TreeScope = client.UIAutomationCore.TreeScope_Subtree
    # Raw view, not control view: some apps (Windows 11 Notepad's menu buttons) wrongly mark
    # real buttons as non-control elements. Off-screen elements are skipped provider-side,
    # which shrinks long web pages a lot.
    cr.TreeFilter = uia.CreatePropertyCondition(P.IsOffscreenProperty, False)
    return cr


def _walk_cached(root_hwnd: int, budget: _Budget, cr) -> list[Element]:
    uia = _AutomationClient.instance().IUIAutomation
    root = uia.ElementFromHandleBuildCache(root_hwnd, cr)
    out: list[Element] = []
    stack = [(root, 0)]
    while stack:
        if budget.exhausted():
            break
        el, depth = stack.pop()
        budget.nodes += 1
        try:
            ctype = _type_name(el.CachedControlType)
            if ctype in SKIP_SUBTREE:
                continue
            r = el.CachedBoundingRectangle
            rect = (r.left, r.top, r.right, r.bottom)
            has_area = r.right > r.left and r.bottom > r.top
        except Exception:
            continue
        if depth > 0 and has_area:
            name = (el.CachedName or "").strip()
            if budget.keep(ctype, name):
                gv = el.GetCachedPropertyValue
                value = _scalar(gv(P.ValueValueProperty)) if ctype in VALUE_TYPES else None
                value = value if isinstance(value, str) else ""
                states = _states(bool(el.CachedIsEnabled), ctype,
                                 _scalar(gv(P.ToggleToggleStateProperty)) if ctype == "CheckBox" else None,
                                 _scalar(gv(P.SelectionItemIsSelectedProperty)) if ctype in SELECTABLE else None,
                                 _scalar(gv(P.ExpandCollapseExpandCollapseStateProperty))
                                 if ctype in EXPANDABLE else None,
                                 bool(_scalar(gv(P.HasKeyboardFocusProperty))))
                item = Element(budget.take_id(), ctype, name, value, rect, depth, states, root_hwnd, el)
                if not value and ctype in ("Document", "Edit") and _scalar(gv(P.IsTextPatternAvailableProperty)):
                    item.value = _document_text(item.control)  # editor content (Notepad etc.)
                if item.value.strip() == name:
                    item.value = ""
                out.append(item)
        try:
            kids = el.GetCachedChildren()
        except Exception:
            kids = None
        if kids:
            for i in range(kids.Length - 1, -1, -1):
                stack.append((kids.GetElement(i), depth + 1))
    return out


# ---------------------------------------------------------------------------
# Fallback: per-property live walk (slow, but works when caching fails)
# ---------------------------------------------------------------------------
def _walk_live(root_hwnd: int, budget: _Budget, max_depth: int = 40) -> list[Element]:
    out: list[Element] = []
    stack = [(auto.ControlFromHandle(root_hwnd), 0)]
    while stack:
        if budget.exhausted():
            break
        ctrl, depth = stack.pop()
        budget.nodes += 1
        try:
            ctype = _type_name(ctrl.ControlType)
            if ctype in SKIP_SUBTREE:
                continue
            r = ctrl.BoundingRectangle
            rect = (r.left, r.top, r.right, r.bottom)
            has_area = r.width() > 0 and r.height() > 0
            visible = has_area and not ctrl.IsOffscreen
        except Exception:
            continue
        if depth > 0 and visible:
            name = (ctrl.Name or "").strip()
            if budget.keep(ctype, name):
                value = ""
                if ctype in VALUE_TYPES:
                    try:
                        vp = ctrl.GetPattern(auto.PatternId.ValuePattern)
                        value = (vp.Value if vp is not None else "") or ""
                    except Exception:
                        value = ""
                    if not value and ctype in ("Document", "Edit"):
                        value = _document_text(ctrl)
                if value.strip() == name:
                    value = ""
                states = ["disabled"] if not ctrl.IsEnabled else []
                out.append(Element(budget.take_id(), ctype, name, value, rect, depth, states, root_hwnd, ctrl))
        if depth < max_depth and (has_area or depth == 0):
            kids = []
            child = ctrl.GetFirstChildControl()
            while child is not None:
                kids.append(child)
                child = child.GetNextSiblingControl()
            for kid in reversed(kids):
                stack.append((kid, depth + 1))
    return out


# ---------------------------------------------------------------------------
def observe_settled(before: int, max_wait: float, sleep, max_elements: int = 250,
                    min_unchanged: float = 0.3, frames=None) -> Observation:
    """Wait for the UI to stop changing after an action, then read it.

    Fast path (`frames`, a settle.FrameWatcher): watch the screen's pixels until they
    hold still, then read UI Automation once. A second read follows only if the tree
    still looks like it did before the action, since some apps update their
    accessibility tree a little after they paint.

    Fallback: re-read the screen until two consecutive reads match. `before` is the
    fingerprint seen before acting; if nothing changed yet we keep watching for at
    least `min_unchanged` seconds. `sleep` may raise to abort.
    """
    if frames is not None:
        fg = winapi.foreground_window()
        if frames.covers(winapi.window_rect(fg) if fg else None):
            outcome = frames.wait(sleep, maximum=min(0.5, max_wait))
            if outcome != "unavailable":
                obs = observe(max_elements=max_elements)
                if obs.fingerprint() == before:
                    sleep(0.05)
                    obs = observe(max_elements=max_elements)
                obs.settle = outcome
                return obs
    start = time.monotonic()
    sleep(0.04)
    last = observe(max_elements=max_elements)
    while time.monotonic() - start < max_wait:
        sleep(0)
        current = observe(max_elements=max_elements)
        fp = current.fingerprint()
        if fp == last.fingerprint() and (fp != before or time.monotonic() - start >= min_unchanged):
            current.settle = "uia"
            return current
        last = current
    last.settle = "uia-timeout"
    return last


def observe(max_elements: int = 250, max_nodes: int = 4000, time_budget: float = 3.0,
            exclude_pid: int | None = None) -> Observation:
    """Snapshot the foreground window, its popups and the list of open windows."""
    t0 = time.perf_counter()
    exclude_pid = os.getpid() if exclude_pid is None else exclude_pid
    windows = winapi.list_app_windows(exclude_pid)

    target: winapi.WinInfo | None = None
    fg = winapi.foreground_window()
    if fg and winapi.window_pid(fg) != exclude_pid and winapi.class_name(fg) not in winapi.SHELL_CLASSES:
        target = next((w for w in windows if w.hwnd == fg), None) or winapi.info(fg)
    elif windows:
        target = windows[0]

    budget = _Budget(max_elements, max_nodes, t0 + time_budget)
    method = "cache"
    try:
        cr = _cache_request()
    except Exception:
        cr, method = None, "live"

    def read(hwnd: int) -> list[Element]:
        nonlocal method
        if cr is not None:
            try:
                return _walk_cached(hwnd, budget, cr)
            except Exception:
                method = "live"
        try:
            return _walk_live(hwnd, budget)
        except Exception:
            return []

    sections: list[Section] = []
    if target is not None:
        for popup in winapi.list_popups(target):
            els = read(popup.hwnd)
            if els:
                sections.append(Section(f'POPUP / MENU "{_clip(popup.title, 50)}"', popup, els))
        sections.append(Section("ELEMENTS", target, read(target.hwnd)))

    focused = next((f'{e.ctype} "{_clip(e.name, MAX_NAME)}"' for s in sections for e in s.elements
                    if "focused" in e.states), "")
    if not focused:
        try:
            fc = auto.GetFocusedControl()
            if fc is not None:
                focused = f'{_type_name(fc.ControlType)} "{_clip(fc.Name or "", MAX_NAME)}"'
        except Exception:
            pass

    return Observation(window=target, sections=sections, windows=windows, focused=focused,
                       truncated=budget.truncated, elapsed_ms=(time.perf_counter() - t0) * 1000,
                       method=method)
