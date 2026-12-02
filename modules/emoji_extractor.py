"""extract_emojis(): every distinct emoji in a caption, in order of first use.

Uses the `emoji` package so multi-codepoint emojis (skin tones, flags,
ZWJ families like 👨‍👩‍👧) are kept whole.
"""
from __future__ import annotations

import emoji


def extract_emojis(text: str | None) -> list[str]:
    text = text or ""
    seen: dict[str, None] = {}
    for match in emoji.emoji_list(text):
        end = match["match_end"]
        if text[end:end + 1] == "\ufe0f":  # keep the emoji-style variation selector as typed
            end += 1
        seen.setdefault(text[match["match_start"]:end], None)
    return list(seen)
