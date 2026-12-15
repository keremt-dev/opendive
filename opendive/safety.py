"""Decide which actions need the user's confirmation before they run.

Two signals: the model flags an action as irreversible, or a heuristic
matches (risky words on the target, risky key combos, Enter in a messaging app).
Over-asking is acceptable; silently sending or deleting is not.
"""
from __future__ import annotations

import re

from .uia import Element
from .winapi import WinInfo, normalize_combo

RISKY_WORDS = re.compile(
    r"(?<!\w)("
    r"gönder\w*|send|sil|silin\w*|sile\w*|siliniyor|delete\w*|kaldır\w*|remove|uninstall\w*|"
    r"satın\w*|buy|purchase|sipariş\w*|order|öde|öde[mny]\w*|pay|payment|checkout|"
    r"yayınla\w*|publish\w*|post|paylaş\w*|share|submit|"
    r"boşalt\w*|empty|kalıcı\w*|permanent\w*|transfer\w*|imzala\w*|"
    r"sıfırla\w*|reset|format\s+(?:disk|drive)|biçimlendir\w*"
    r")(?!\w)",
    re.IGNORECASE,
)

RISKY_KEYS = {"shift+delete", "shift+del", "ctrl+enter", "ctrl+return", "alt+s", "ctrl+shift+delete"}
SUBMIT_KEYS = {"enter", "return", "ctrl+enter", "ctrl+return"}

MESSAGING_PROCS = {
    "ms-teams.exe", "teams.exe", "olk.exe", "outlook.exe", "slack.exe", "whatsapp.exe",
    "whatsapp.root.exe", "discord.exe", "telegram.exe", "signal.exe", "thunderbird.exe",
}


def _messaging(window: WinInfo | None) -> bool:
    return bool(window and window.process.lower() in MESSAGING_PROCS)


def assess(*, flagged: bool, element: Element | None = None, window: WinInfo | None = None,
           keys: str | None = None, submit: bool = False, clicks: bool = False) -> str | None:
    """Return a human-readable reason if the action needs confirmation, else None."""
    if flagged:
        return "model bu adımı geri alınamaz olarak işaretledi"
    if element is not None and clicks:
        m = RISKY_WORDS.search(element.name or "")
        if m:
            return f'hedef öğe riskli görünüyor ("{element.name}")'
    if clicks and window is not None:
        m = RISKY_WORDS.search(window.title or "")
        if m and element is not None and element.ctype in ("Button", "SplitButton", "MenuItem"):
            return f'riskli bir iletişim kutusunda düğmeye basılıyor ("{window.title}")'
    if keys is not None:
        combo = normalize_combo(keys)
        if combo in RISKY_KEYS:
            return f"riskli tuş kombinasyonu ({combo})"
        if combo in SUBMIT_KEYS and _messaging(window):
            return f"mesajlaşma uygulamasında {combo} mesaj gönderebilir"
    if submit and _messaging(window):
        return "mesajlaşma uygulamasında Enter mesaj gönderebilir"
    return None
