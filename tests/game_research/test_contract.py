"""The platform registry is a decision record, and the skill docs match the code."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from game_research import cli, lexicon, transport
from game_research.queries import DIMENSIONS
from game_research.sources import (
    AUTOMATED_KEYS, MANUAL_KEYS, OPT_IN_KEYS, PLATFORMS, PlatformNotAllowed,
    check_manual_url, require_automated, require_opt_in,
)

SKILL_ROOT = Path(__file__).resolve().parents[2] / "skills" / "game-research"
SKILL_DOCS = [SKILL_ROOT / "SKILL.md", *sorted((SKILL_ROOT / "references").glob("*.md"))]


def test_only_steam_and_youtube_collect_automatically():
    assert AUTOMATED_KEYS == {"steam", "youtube"}
    assert OPT_IN_KEYS == {"keylol", "reddit"}
    assert MANUAL_KEYS == {"bilibili", "nga", "tieba", "xiaoheihe", "3dm", "gcores", "taptap"}


def test_every_platform_records_access_auth_and_risk():
    for record in PLATFORMS.values():
        assert record.access_method and record.auth_kind and record.risk_note and record.hosts
        assert record.mode in ("auto", "opt-in", "manual")
        if record.mode == "manual":
            assert record.access_method == "仅人工录入"


@pytest.mark.parametrize("key", sorted(MANUAL_KEYS))
def test_manual_platform_refuses_every_automated_route(key):
    with pytest.raises(PlatformNotAllowed):
        require_automated(key)
    with pytest.raises(PlatformNotAllowed):
        require_opt_in(key, enabled=True)


def test_keylol_stays_off_until_the_user_opts_in():
    with pytest.raises(PlatformNotAllowed):
        require_opt_in("keylol", enabled=False)
    with pytest.raises(PlatformNotAllowed):
        require_opt_in("steam", enabled=True)  # not an opt-in source
    assert require_opt_in("keylol", enabled=True).key == "keylol"


def test_reddit_archive_stays_off_until_the_user_opts_in():
    with pytest.raises(PlatformNotAllowed):
        require_opt_in("reddit", enabled=False)
    # Opting in names the right switch, so the user sees what they are accepting.
    from game_research.sources import platform

    assert "GAME_RESEARCH_ENABLE_REDDIT_ARCHIVE" in platform("reddit").notes
    assert require_opt_in("reddit", enabled=True).key == "reddit"


def test_unknown_platform_is_refused():
    from game_research.sources import platform

    with pytest.raises(PlatformNotAllowed):
        platform("scrapecreators")


def test_json_transport_cannot_reach_any_forbidden_host():
    forbidden = {
        "api.bilibili.com", "bbs.nga.cn", "tieba.baidu.com", "api.scrapecreators.com",
        "www.reddit.com", "xiaoheihe.cn", "bbs.3dmgame.com", "www.taptap.cn", "api.x.ai",
        "xquik.com", "r.jina.ai",
    }
    assert forbidden.isdisjoint(transport.JSON_API_HOSTS)
    assert set(transport.HOST_RATE_PER_SEC) == set(transport.JSON_API_HOSTS)
    # The one deliberate exception (user decision, 2026-12-07): Reddit is read
    # only through the archive, never from reddit.com itself.
    assert "arctic-shift.photon-reddit.com" in transport.JSON_API_HOSTS
    assert "www.reddit.com" not in transport.JSON_API_HOSTS
    # The archive's spacing is the strictest of any host.
    assert (transport.HOST_RATE_PER_SEC["arctic-shift.photon-reddit.com"]
            <= min(rate for host, rate in transport.HOST_RATE_PER_SEC.items()
                   if host != "arctic-shift.photon-reddit.com"))


def test_manual_urls_must_belong_to_their_platform():
    check_manual_url("reddit", "https://www.reddit.com/r/dummy/comments/abc/")
    check_manual_url("tieba", "https://tieba.baidu.com/p/1234567890")
    with pytest.raises(PlatformNotAllowed):
        check_manual_url("reddit", "https://tieba.baidu.com/p/1234567890")
    with pytest.raises(PlatformNotAllowed):
        check_manual_url("reddit", "https://reddit.com.evil.example/thread")
    with pytest.raises(PlatformNotAllowed):
        check_manual_url("scrapecreators", "https://api.scrapecreators.com/v1/reddit/search")


def test_skill_description_fits_the_routing_budget():
    text = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
    match = re.match(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", text, re.DOTALL)
    assert match, "SKILL.md must open with a frontmatter fence"
    lines = [line for line in match.group(1).splitlines() if re.match(r"description\s*:", line)]
    assert len(lines) == 1
    description = yaml.safe_load(lines[0])["description"]
    assert description == description.strip() and len(description) <= 60


def test_every_command_the_skill_docs_show_exists():
    names = set(cli.command_names())
    used: set[str] = set()
    for path in SKILL_DOCS:
        for match in re.finditer(r"game_research ([a-z-]+(?: [a-z-]+)?)", path.read_text(encoding="utf-8")):
            used.add(match.group(1))
    assert used, "no commands found in the skill docs"
    assert used <= names, f"documented but missing: {sorted(used - names)}"
    for name in ("collect steam", "collect youtube", "collect keylol", "evidence add", "finding add",
                 "report", "sync youtube"):
        assert name in names


def test_skill_docs_name_the_research_dimensions_and_the_rules():
    joined = "".join(path.read_text(encoding="utf-8") for path in SKILL_DOCS)
    for zh, _en in DIMENSIONS.values():
        assert zh in joined, f"research dimension {zh} is not documented"
    for phrase in ("不登录", "Cookie", "人工录入", "Reddit for Researchers", "30 天"):
        assert phrase in joined, f"the skill docs must state: {phrase}"


def test_phrase_banks_cover_every_dimension_in_three_languages():
    assert set(lexicon.PHRASES) == set(DIMENSIONS)
    for dimension, banks in lexicon.PHRASES.items():
        assert set(banks) == {"en", "zh-CN", "zh-TW"}
        for language, phrases in banks.items():
            assert phrases and all(phrase.strip() for phrase in phrases), (dimension, language)
    suggestions = lexicon.suggest("Dummy Farm Game", "churn", "zh-TW")
    assert suggestions and all(s.startswith("Dummy Farm Game ") for s in suggestions)
