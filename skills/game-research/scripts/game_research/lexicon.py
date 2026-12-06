"""Phrase banks: how players actually phrase each research dimension.

These are starting points written per community, not translations of one
another. The skill tells the researcher to adapt them to the game's own
vocabulary (mechanics, nicknames, community slang) before searching.
"""

from __future__ import annotations

from .queries import DIMENSIONS, check_dimension, normalize_language

PHRASES: dict[str, dict[str, tuple[str, ...]]] = {
    "purchase_motivation": {
        "en": ("worth buying", "why I bought", "is it worth it", "got it on sale", "friend convinced me"),
        "zh-CN": ("值得买吗", "为什么入手", "打折入手", "朋友推荐入坑", "首发就买了"),
        "zh-TW": ("值得買嗎", "為什麼入手", "特價入手", "朋友推薦入坑", "首發就買了"),
    },
    "gameplay_preference": {
        "en": ("favorite part of the game", "best mechanic", "most fun part", "I love the"),
        "zh-CN": ("最喜欢的玩法", "最好玩的机制", "最爱的部分", "核心乐趣"),
        "zh-TW": ("最喜歡的玩法", "最好玩的機制", "最愛的部分", "核心樂趣"),
    },
    "engagement": {
        "en": ("why I keep coming back", "hooks me", "one more day", "can't stop playing"),
        "zh-CN": ("为什么一直玩", "上头", "停不下来", "再来一天"),
        "zh-TW": ("為什麼一直玩", "上癮", "停不下來", "再來一天"),
    },
    "replayability": {
        "en": ("replay value", "second playthrough", "start over", "new save"),
        "zh-CN": ("二周目", "重开", "多周目", "开新档", "重玩价值"),
        "zh-TW": ("二周目", "重開", "多周目", "開新檔", "重玩價值"),
    },
    "boredom": {
        "en": ("got boring", "loses steam", "nothing left to do", "burnout"),
        "zh-CN": ("玩腻了", "后期无聊", "没事干了", "审美疲劳"),
        "zh-TW": ("玩膩了", "後期無聊", "沒事幹了", "審美疲勞"),
    },
    "repetition": {
        "en": ("repetitive gameplay", "too grindy", "same loop every day", "feels like chores"),
        "zh-CN": ("重复劳动", "太肝了", "每天一样", "上班感"),
        "zh-TW": ("重複勞動", "太肝了", "每天都一樣", "上班感"),
    },
    "frustration": {
        "en": ("so frustrating", "annoying mechanic", "rage quit", "unfair"),
        "zh-CN": ("太挫败了", "反人类设计", "气到弃坑", "劝退"),
        "zh-TW": ("太挫敗了", "反人類設計", "氣到棄坑", "勸退"),
    },
    "retention": {
        "en": ("still playing after", "why I stayed", "long term", "daily player"),
        "zh-CN": ("还在玩", "为什么留下来", "长期玩", "每天上线"),
        "zh-TW": ("還在玩", "為什麼留下來", "長期玩", "每天上線"),
    },
    "churn": {
        "en": ("why I stopped playing", "quit the game", "uninstalled", "dropped it"),
        "zh-CN": ("为什么弃坑", "退坑了", "卸载了", "不玩了"),
        "zh-TW": ("為什麼棄坑", "退坑了", "卸載了", "不玩了"),
    },
    "improvement": {
        "en": ("wish the devs would", "please add", "quality of life", "should improve"),
        "zh-CN": ("希望官方", "建议增加", "优化一下", "能不能加"),
        "zh-TW": ("希望官方", "建議增加", "優化一下", "能不能加"),
    },
}


def suggest(subject: str, dimension: str, language: str) -> list[str]:
    """Candidate search terms: ``subject`` plus each phrase of the dimension."""
    check_dimension(dimension)
    lang = normalize_language(language)
    subject = (subject or "").strip()
    if not subject:
        raise ValueError("搜索主题不能为空")
    return [f"{subject} {phrase}" for phrase in PHRASES[dimension][lang]]


def coverage() -> dict[str, tuple[str, ...]]:
    """Languages covered for every dimension; used by tests and ``platforms`` output."""
    return {dimension: tuple(sorted(PHRASES[dimension])) for dimension in DIMENSIONS}
