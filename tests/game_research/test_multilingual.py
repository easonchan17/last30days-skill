"""Multilingual search terms: what is accepted, how it is checked, how it is stored."""

from __future__ import annotations

import pytest

from game_research import lexicon, repository as repo
from game_research import evidence as manual
from game_research.queries import DIMENSIONS, InvalidQuery, normalize_content_language, normalize_language, validate_query
from tests.game_research import support as s


def test_language_labels_are_normalised_to_three_tags():
    assert normalize_language("en-US") == "en"
    assert normalize_language("English") == "en"
    assert normalize_language("zh-Hans") == "zh-CN"
    assert normalize_language("简体中文") == "zh-CN"
    assert normalize_language("zh-Hant") == "zh-TW"
    assert normalize_language("繁體") == "zh-TW"
    with pytest.raises(InvalidQuery):
        normalize_language("xx")
    with pytest.raises(InvalidQuery):
        normalize_language("")


def test_search_terms_are_checked_against_their_labelled_language():
    assert validate_query("why I stopped playing the game", "en") == []
    assert validate_query("为什么弃坑", "zh-CN") == []
    assert validate_query("為什麼棄坑", "zh-TW") == []
    assert any("中文字符" in w for w in validate_query("为什么弃坑", "en"))
    assert any("不含中文" in w for w in validate_query("why I quit", "zh-CN"))
    assert any("简体" in w for w in validate_query("為什麼棄坑", "zh-CN"))
    assert any("繁体" in w for w in validate_query("为什么弃坑", "zh-TW"))
    assert validate_query("   ", "en") == ["搜索词为空"]
    assert any("超过" in w for w in validate_query("很长" * 60, "zh-CN"))


def test_queries_are_stored_with_language_intent_and_warnings(store):
    ids = s.seed(store)
    query_id, created, warnings = repo.add_query(
        store, ids["run"], language="zh-CN", text="假农场 為什麼棄坑", game_id=ids["game"],
        intent="youtube")
    assert created and any("简体" in w for w in warnings)
    row = store.execute("SELECT * FROM search_queries WHERE id = ?", (query_id,)).fetchone()
    assert (row["language"], row["intent"], row["origin"]) == ("zh-CN", "youtube", "model")
    assert row["game_id"] == ids["game"] and "简体" in row["warnings_json"]
    again, created_again, _ = repo.add_query(store, ids["run"], language="zh-CN", text="假农场 為什麼棄坑")
    assert again == query_id and not created_again


def test_a_search_term_needs_a_supported_language_and_a_known_dimension(store):
    ids = s.seed(store)
    with pytest.raises(InvalidQuery):
        repo.add_query(store, ids["run"], language="xx", text="dummy")
    with pytest.raises(InvalidQuery):
        repo.add_question(store, ids["run"], dimension="not_a_dimension", text_zh="假问题")
    question_id = repo.add_question(store, ids["run"], dimension="churn", text_zh="玩家为什么停止游玩？",
                                    text_en="Why do players stop?", game_id=ids["game"])
    assert repo.add_question(store, ids["run"], dimension="churn", text_zh="玩家为什么停止游玩？",
                              game_id=ids["game"]) == question_id
    with pytest.raises(repo.RepositoryError):
        repo.add_query(store, ids["run"], language="en", text="x", intent="scrape")
    unknown_run = max(int(r["id"]) for r in store.execute("SELECT id FROM research_runs")) + 1
    with pytest.raises(repo.RepositoryError):
        repo.add_query(store, unknown_run, language="en", text="x")


def test_platform_language_codes_are_unified_for_the_report():
    assert normalize_content_language("zh-Hans") == "zh-CN"
    assert normalize_content_language("zh-Hant") == "zh-TW"
    assert normalize_content_language("schinese") == "zh-CN"
    assert normalize_content_language("tchinese") == "zh-TW"
    assert normalize_content_language("en-US") == "en"
    assert normalize_content_language("ja") == "ja"
    assert normalize_content_language("") == ""


def test_phrase_banks_are_written_per_community_not_translated():
    assert set(lexicon.PHRASES) == set(DIMENSIONS)
    for banks in lexicon.PHRASES.values():
        assert not set(banks["en"]) & set(banks["zh-CN"])   # no English phrase is reused as Chinese
        assert banks["zh-CN"] != banks["zh-TW"]              # the two scripts are written separately,
        assert set(banks["zh-CN"]) != set(banks["zh-TW"])    # though a term like 二周目 is shared
    assert lexicon.suggest("假农场", "churn", "zh-TW")[0].startswith("假农场 ")
    with pytest.raises(InvalidQuery):
        lexicon.suggest("x", "unknown", "en")
    with pytest.raises(ValueError):
        lexicon.suggest("  ", "churn", "en")


def test_importers_report_the_offending_item(store):
    ids = s.seed(store)
    with pytest.raises(manual.EntryError, match="第 2 条搜索词"):
        manual.import_queries(store, ids["run"], [
            {"language": "en", "text": "dummy one"}, {"language": "xx", "text": "dummy two"}])
    with pytest.raises(manual.EntryError, match="不是对象"):
        manual.import_questions(store, ids["run"], ["nope"])
    with pytest.raises(manual.EntryError, match="第 1 条翻译"):
        manual.import_translations(store, [{"kind": "comment", "id": 99999, "text": "假翻译"}])
