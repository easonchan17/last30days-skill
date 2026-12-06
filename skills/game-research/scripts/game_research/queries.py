"""Research dimensions, supported languages and multilingual query checks.

Search terms themselves are written by the researcher (or the host model, as the
skill instructs). This module only validates what is stored and offers phrase
banks in ``lexicon`` as a starting point; it never machine-translates a query.
"""

from __future__ import annotations

import re

from .config import SUPPORTED_LANGUAGES

# research.md §5.3: the ten research dimensions, in report order.
DIMENSIONS: dict[str, tuple[str, str]] = {
    "purchase_motivation": ("购买动机", "Purchase Motivation"),
    "gameplay_preference": ("玩法偏好", "Gameplay Preference"),
    "engagement": ("持续游玩原因", "Engagement"),
    "replayability": ("重复游玩原因", "Replayability"),
    "boredom": ("无聊体验", "Boredom"),
    "repetition": ("机械重复", "Repetition"),
    "frustration": ("挫败体验", "Frustration"),
    "retention": ("留存原因", "Retention"),
    "churn": ("停止游玩", "Churn"),
    "improvement": ("改进建议", "Improvement"),
}

QUERY_INTENTS = ("discovery", "youtube", "web")

MAX_QUERY_CHARS = 80

_LANGUAGE_ALIASES = {
    "en": "en", "en-us": "en", "en-gb": "en", "english": "en",
    "zh": "zh-CN", "zh-cn": "zh-CN", "zh-hans": "zh-CN", "zh-hans-cn": "zh-CN",
    "simplified": "zh-CN", "简体": "zh-CN", "简体中文": "zh-CN", "中文": "zh-CN",
    "zh-tw": "zh-TW", "zh-hant": "zh-TW", "zh-hant-tw": "zh-TW",
    "traditional": "zh-TW", "繁體": "zh-TW", "繁体": "zh-TW", "繁體中文": "zh-TW", "繁体中文": "zh-TW",
}

_CJK = re.compile(r"[㐀-䶿一-鿿豈-﫿]")

# Character pairs whose simplified and traditional forms differ. Enough to flag
# a query that is labelled with the wrong Chinese script; ambiguous characters
# (游, 后, 里, 面 ...) are left out on purpose.
_SCRIPT_PAIRS = (
    ("这", "這"), ("个", "個"), ("们", "們"), ("来", "來"), ("说", "說"),
    ("时", "時"), ("间", "間"), ("会", "會"), ("学", "學"), ("国", "國"),
    ("爱", "愛"), ("为", "為"), ("对", "對"), ("开", "開"), ("发", "發"),
    ("实", "實"), ("体", "體"), ("样", "樣"), ("问", "問"), ("题", "題"),
    ("动", "動"), ("戏", "戲"), ("点", "點"), ("让", "讓"), ("给", "給"),
    ("经", "經"), ("过", "過"), ("还", "還"), ("没", "沒"), ("么", "麼"),
)
_SIMP_ONLY = frozenset(s for s, _ in _SCRIPT_PAIRS)
_TRAD_ONLY = frozenset(t for _, t in _SCRIPT_PAIRS)


class InvalidQuery(ValueError):
    """A language tag or dimension is not one the tool supports."""


def normalize_language(tag: str) -> str:
    """Return the canonical tag for a language label."""
    key = str(tag or "").strip().lower()
    if key not in _LANGUAGE_ALIASES:
        raise InvalidQuery(
            f"不支持的语言 {tag!r}。支持：{', '.join(SUPPORTED_LANGUAGES)}。"
        )
    return _LANGUAGE_ALIASES[key]


def check_dimension(dimension: str) -> str:
    if dimension not in DIMENSIONS:
        raise InvalidQuery(
            f"未知研究维度 {dimension!r}。可用维度：{', '.join(DIMENSIONS)}"
        )
    return dimension


def has_cjk(text: str) -> bool:
    return bool(_CJK.search(text or ""))


_CONTENT_LANGUAGE_ALIASES = {
    "zh": "zh-CN", "zh-cn": "zh-CN", "zh-hans": "zh-CN", "zh-hans-cn": "zh-CN", "zh-sg": "zh-CN",
    "zh-tw": "zh-TW", "zh-hk": "zh-TW", "zh-hant": "zh-TW", "zh-hant-tw": "zh-TW", "zh-hant-hk": "zh-TW",
    "en": "en", "en-us": "en", "en-gb": "en", "english": "en",
    "schinese": "zh-CN", "simpchinese": "zh-CN", "tchinese": "zh-TW", "tradchinese": "zh-TW",
    "traditional chinese": "zh-TW", "simplified chinese": "zh-CN",
}


def normalize_content_language(tag: str) -> str:
    """Map a platform's language code onto a supported tag; unknown codes pass through.

    Platforms use different codes for the same written language (YouTube:
    ``zh-Hans`` / ``zh-Hant``; Steam: ``schinese`` / ``tchinese``), so the
    report needs one label per language.
    """
    key = str(tag or "").strip().lower()
    if not key:
        return ""
    return _CONTENT_LANGUAGE_ALIASES.get(key, key)


def validate_query(text: str, language: str) -> list[str]:
    """Return warnings for a search term; an empty list means it looks right.

    Warnings are stored with the query and shown to the researcher; they never
    block a search, because slang legitimately mixes scripts.
    """
    warnings: list[str] = []
    text = (text or "").strip()
    if not text:
        warnings.append("搜索词为空")
        return warnings
    if len(text) > MAX_QUERY_CHARS:
        warnings.append(f"搜索词超过 {MAX_QUERY_CHARS} 个字符")
    cjk = has_cjk(text)
    if language == "en" and cjk:
        warnings.append("标注为英语的搜索词含中文字符")
    if language != "en" and not cjk:
        warnings.append("标注为中文的搜索词不含中文字符")
    if language == "zh-CN" and any(ch in _TRAD_ONLY for ch in text):
        warnings.append("标注为简体中文的搜索词含繁体字")
    if language == "zh-TW" and any(ch in _SIMP_ONLY for ch in text):
        warnings.append("标注为繁体中文的搜索词含简体字")
    return warnings
