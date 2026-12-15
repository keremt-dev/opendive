"""Tool schemas the model sees (OpenAI function-calling format)."""
from __future__ import annotations

_INTENT = {
    "type": "string",
    "description": "Very short description of this step in the user's language (max ~8 words). Shown on screen.",
}
_IRREVERSIBLE = {
    "type": "boolean",
    "description": "true if this step sends, publishes, deletes, purchases, pays or otherwise cannot be "
                   "undone. The user will be asked to confirm.",
}


def _tool(name: str, description: str, props: dict, required: list[str], action: bool = True) -> dict:
    properties = dict(props)
    if action:
        properties["intent"] = _INTENT
        properties["irreversible"] = _IRREVERSIBLE
        required = required + ["intent"]
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": properties, "required": required},
        },
    }


TOOLS = [
    _tool("click", "Click an element from the latest observation by its id.", {
        "element_id": {"type": "integer"},
        "double": {"type": "boolean", "description": "Double-click (e.g. open a file)."},
        "right": {"type": "boolean", "description": "Right-click (context menu)."},
    }, ["element_id"]),
    _tool("type_text", "Type text. If element_id is given the element is focused first; otherwise text "
          "goes to the current keyboard focus. Supports any Unicode.", {
        "text": {"type": "string"},
        "element_id": {"type": "integer"},
        "replace": {"type": "boolean", "description": "Replace the field's current content instead of inserting."},
        "submit": {"type": "boolean", "description": "Press Enter after typing."},
    }, ["text"]),
    _tool("press_keys", "Press a key or key combination, e.g. 'ctrl+s', 'enter', 'alt+f4', 'ctrl+l', "
          "'down'. Do not use alt+tab; use focus_window.", {
        "keys": {"type": "string"},
        "repeat": {"type": "integer", "description": "How many times (default 1, max 20)."},
    }, ["keys"]),
    _tool("scroll", "Scroll the mouse wheel over an element (or the foreground window).", {
        "direction": {"type": "string", "enum": ["up", "down", "left", "right"]},
        "amount": {"type": "integer", "description": "Wheel notches, default 5."},
        "element_id": {"type": "integer"},
    }, ["direction"]),
    _tool("focus_window", "Bring an open window to the front, by its W-number from OPEN WINDOWS.", {
        "window": {"type": "string", "description": "e.g. 'W2'"},
    }, ["window"]),
    _tool("launch_app", "Start an application by name (e.g. 'Not Defteri', 'notepad', 'Hesap Makinesi', "
          "'Ayarlar', 'Dosya Gezgini', 'Edge') or open a URL/path with its default app.", {
        "name": {"type": "string"},
    }, ["name"]),
    _tool("click_xy", "Click at pixel coordinates of the latest SCREENSHOT. Only use when the target is "
          "not in the element list.", {
        "x": {"type": "integer"}, "y": {"type": "integer"},
        "double": {"type": "boolean"}, "right": {"type": "boolean"},
    }, ["x", "y"]),
    _tool("wait", "Wait for the UI to settle (loading, animations).", {
        "seconds": {"type": "number", "description": "0.5-10"},
    }, ["seconds"]),
    _tool("screenshot", "Attach a screenshot of the foreground monitor to the next observation. Use only "
          "when the element list does not show what you need.", {}, [], action=False),
    _tool("finish", "End the task. Call when done, impossible, or user input is needed. May be called in the "
          "same turn right after the final actions (then set verify_text).", {
        "success": {"type": "boolean"},
        "summary": {"type": "string", "description": "Short result for the user, in the user's language."},
        "verify_text": {"type": "string", "description": "When finishing in the same turn as actions: short "
                        "text that must be visible on screen afterwards if the task succeeded."},
    }, ["success", "summary"], action=False),
]
