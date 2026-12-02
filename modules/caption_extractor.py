"""extract_caption(): the original caption exactly as published.

No trimming, re-encoding or emoji stripping happens here: what the creator
wrote is what gets saved to caption.txt.
"""
from __future__ import annotations


def extract_caption(info: dict) -> str:
    """Return the post caption from source metadata (description, falling back to title)."""
    for key in ("description", "title"):
        value = info.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return ""
