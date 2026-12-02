"""extract_hashtags(): hashtags from a caption, without the leading '#'.

Unicode-aware: works for Latin, Khmer, Thai, CJK, etc. (including combining
vowel signs). A tag ends at whitespace, another '#'/'@', punctuation or an emoji.
Duplicates are removed case-insensitively; the first spelling is kept.
"""
from __future__ import annotations

import re
import unicodedata

import emoji

# Candidate: '#' (or full-width '＃') not preceded by a word character, then a run of non-separators.
_CANDIDATE = re.compile(r"(?<![\w&])[#＃]([^\s#＃@]+)")
_ALLOWED_PUNCT = {"_", "‌", "‍"}  # underscore, ZWNJ, ZWJ (needed by some scripts)


def _clean(tag: str) -> str:
    out = []
    for ch in tag:
        if emoji.is_emoji(ch):
            break
        cat = unicodedata.category(ch)
        if cat[0] in "LMN" or ch in _ALLOWED_PUNCT:
            out.append(ch)
        else:
            break  # punctuation/symbol ends the tag: "#fyp," -> "fyp"
    return "".join(out).strip("_")


def extract_hashtags(text: str | None) -> list[str]:
    seen: dict[str, str] = {}
    for match in _CANDIDATE.finditer(text or ""):
        tag = _clean(match.group(1))
        if tag:
            seen.setdefault(tag.casefold(), tag)
    return list(seen.values())
