"""The whole research flow, offline: design → collect → manual entry → findings → report."""

from __future__ import annotations

import io
import json

import pytest

from game_research import cli, collect, report, transport
from game_research import evidence as manual
from game_research import repository as repo
from tests.game_research import support as s

REDDIT_URL = "https://www.reddit.com/r/dummy/comments/abc/"


def _manual_batch():
    return [
        {"platform": "reddit", "url": REDDIT_URL, "kind": "thread", "ref": "t1",
         "title": "Dummy thread title", "text": " Why I stopped playing this game ",
         "text_zh": "我为什么不再玩这款游戏", "community": "r/dummy",
         "published_at": "2026-11-10", "language": "en"},
        {"platform": "reddit", "url": REDDIT_URL, "kind": "comment", "ref": "c1", "thread": "t1",
         "text": " I got bored after building my second farm. ",
         "text_zh": "建好第二个农场之后我就觉得无聊了。", "language": "en"},
        {"platform": "reddit", "url": REDDIT_URL, "kind": "comment", "ref": "c2", "parent": "c1",
         "text": " For me, building is actually the best part. ",
         "text_zh": "对我来说，建造恰恰是最有意思的部分。", "language": "en"},
        {"platform": "tieba", "url": "https://tieba.baidu.com/p/1234567890", "kind": "thread", "ref": "b1",
         "title": "假帖子标题", "text": "假帖子正文：希望增加自动浇水，每天收菜太累了。",
         "language": "zh-CN", "published_at": "2026-11-12"},
    ]


def _collect(store, ids):
    steam = s.FakeFetch().route("GetAppReviews", s.steam_page([
        s.steam_review("r1", text=" 假评价：后期有点无聊。", voted_up=False),
        s.steam_review("r2", text=" 假评价：还是很爱玩。", lang="english")]))
    collect.collect_steam_reviews(store, ids["run"], ids["game"], fetch=steam, window_days=90)
    repo.add_query(store, ids["run"], language="zh-CN", text="假农场 为什么弃坑",
                   game_id=ids["game"], intent="youtube")
    video = (s.FakeFetch()
             .route("search", s.yt_search(["vid001"], total=40))
             .route("/videos", s.yt_videos(["vid001"]))
             .route("commentThreads", s.yt_threads_page([
                 s.yt_thread(s.yt_comment("t1", " Top comment ", like=5),
                             (s.yt_comment("r1", " Reply one ", parent="t1", channel="UCfake0002"),),
                             total=1),
                 s.yt_thread(s.yt_comment("t2", " Second top "), (), total=0)]))
             .route("comments", lambda url, kw: s.yt_comments_page([])))
    collect.collect_youtube(store, ids["run"], ids["game"], api_key=s.DUMMY_KEY, fetch=video, search_budget=5)
    manual.import_evidence(store, ids["run"], _manual_batch(), game_id=ids["game"])


def _evidence_ids(store):
    return {
        "reddit_comment": int(store.execute(
            "SELECT c.id FROM comments c JOIN threads t ON t.id = c.thread_id "
            "WHERE t.platform_key = 'reddit' ORDER BY c.id LIMIT 1").fetchone()["id"]),
        "reddit_reply": int(store.execute(
            "SELECT c.id FROM comments c JOIN threads t ON t.id = c.thread_id "
            "WHERE t.platform_key = 'reddit' ORDER BY c.id DESC LIMIT 1").fetchone()["id"]),
        "reddit_thread": int(store.execute(
            "SELECT id FROM threads WHERE platform_key = 'reddit'").fetchone()["id"]),
        "tieba_thread": int(store.execute(
            "SELECT id FROM threads WHERE platform_key = 'tieba'").fetchone()["id"]),
        "yt_top": int(store.execute("SELECT id FROM comments WHERE external_id = 't1'").fetchone()["id"]),
        "yt_top2": int(store.execute("SELECT id FROM comments WHERE external_id = 't2'").fetchone()["id"]),
        "steam_r1": int(store.execute("SELECT id FROM threads WHERE external_id = 'r1'").fetchone()["id"]),
        "steam_r2": int(store.execute("SELECT id FROM threads WHERE external_id = 'r2'").fetchone()["id"]),
    }


class TestManualEntry:
    def test_a_batch_builds_the_reply_tree_and_keeps_originals_intact(self, store):
        ids = s.seed(store)
        result = manual.import_evidence(store, ids["run"], _manual_batch(), game_id=ids["game"])
        assert result["imported"] == 4 and not result["warnings"]
        parent = store.execute("SELECT * FROM comments WHERE id = ?",
                               (result["items"]["c1"]["id"],)).fetchone()
        reply = store.execute("SELECT * FROM comments WHERE id = ?",
                              (result["items"]["c2"]["id"],)).fetchone()
        assert reply["parent_comment_id"] == parent["id"] and reply["depth"] == 1
        assert reply["root_comment_id"] == parent["id"] and parent["depth"] == 0
        assert parent["body_text"] == " I got bored after building my second farm. "
        assert store.execute("SELECT text FROM translations WHERE entity_kind = 'comment' AND entity_id = ?",
                             (parent["id"],)).fetchone()["text"] == "建好第二个农场之后我就觉得无聊了。"
        thread = store.execute("SELECT * FROM threads WHERE platform_key = 'reddit'").fetchone()
        assert thread["title"] == "Dummy thread title" and thread["language"] == "en"
        assert thread["game_id"] == ids["game"] and "人工录入" in thread["access_method"]
        assert store.execute("SELECT COUNT(*) AS n FROM threads").fetchone()["n"] == 2
        assert store.execute("SELECT COUNT(*) AS n FROM reply_relations").fetchone()["n"] == 1
        assert {row["platform_key"] for row in store.execute("SELECT platform_key FROM comments")} == {"reddit"}

    def test_invalid_entries_are_named_and_store_nothing(self, store):
        ids = s.seed(store)
        with pytest.raises(manual.EntryError, match="第 2 条"):
            manual.import_evidence(store, ids["run"], [
                {"platform": "reddit", "url": REDDIT_URL, "kind": "thread", "text": " ok "},
                {"platform": "reddit", "url": REDDIT_URL, "kind": "thread", "text": "   "}])
        with pytest.raises(manual.EntryError, match="parent"):
            manual.import_evidence(store, ids["run"], [
                {"platform": "reddit", "url": REDDIT_URL, "kind": "comment", "parent": "missing", "text": " x "}])
        with pytest.raises(manual.EntryError, match="kind"):
            manual.import_evidence(store, ids["run"], [
                {"platform": "reddit", "url": REDDIT_URL, "kind": "video", "text": " x "}])
        assert store.execute("SELECT COUNT(*) AS n FROM threads").fetchone()["n"] == 0

    def test_a_comment_without_a_thread_gets_a_link_only_shell(self, store):
        ids = s.seed(store)
        result = manual.import_evidence(store, ids["run"], [
            {"platform": "nga", "url": "https://bbs.nga.cn/read.php?tid=12345678", "kind": "comment",
             "thread_title": "假帖子标题", "text": "假评论：每天重复同样的事情。", "language": "zh-CN"}])
        assert len(result["warnings"]) == 1 and "只含链接" in result["warnings"][0]
        shell = store.execute("SELECT * FROM threads").fetchone()
        assert shell["title"] == "假帖子标题" and shell["body_text"] == "" and shell["kind"] == "thread"
        assert store.execute("SELECT COUNT(*) AS n FROM comments").fetchone()["n"] == 1

    def test_re_entering_the_same_evidence_updates_instead_of_duplicating(self, store):
        ids = s.seed(store)
        manual.import_evidence(store, ids["run"], _manual_batch())
        again = manual.import_evidence(store, ids["run"], _manual_batch())
        assert again["imported"] == 4 and sum("已存在" in w for w in again["warnings"]) == 4
        assert store.execute("SELECT COUNT(*) AS n FROM threads").fetchone()["n"] == 2
        assert store.execute("SELECT COUNT(*) AS n FROM comments").fetchone()["n"] == 2

    def test_translation_never_overwrites_the_original(self, store):
        ids = s.seed(store)
        result = manual.import_evidence(store, ids["run"], _manual_batch()[:2])
        comment_id = result["items"]["c1"]["id"]
        repo.add_translation(store, entity_kind="comment", entity_id=comment_id,
                             target_language="zh-CN", text="新的假翻译", model="dummy-model")
        repo.add_translation(store, entity_kind="comment", entity_id=comment_id,
                             target_language="zh-CN", text="更新的假翻译", model="dummy-model")
        row = store.execute("SELECT body_text FROM comments WHERE id = ?", (comment_id,)).fetchone()
        assert row["body_text"] == " I got bored after building my second farm. "
        assert store.execute("SELECT text FROM translations").fetchall()[-1]["text"] == "更新的假翻译"
        repo.mark_removed(store, "comment", comment_id)
        with pytest.raises(repo.RepositoryError):
            repo.add_translation(store, entity_kind="comment", entity_id=comment_id,
                                 target_language="zh-CN", text="x")


class TestFindings:
    def test_a_finding_needs_active_evidence_from_the_same_run(self, store):
        ids = s.seed(store)
        _collect(store, ids)
        evidence = _evidence_ids(store)
        with pytest.raises(repo.RepositoryError, match="至少需要一条证据"):
            repo.add_finding(store, ids["run"], dimension="churn", statement_zh="假发现", evidence=[])
        with pytest.raises(repo.RepositoryError, match="不存在"):
            repo.add_finding(store, ids["run"], dimension="churn", statement_zh="假发现",
                             evidence=[{"kind": "comment", "id": 999999}])
        with pytest.raises(repo.RepositoryError, match="角色"):
            repo.add_finding(store, ids["run"], dimension="churn", statement_zh="假发现",
                             evidence=[{"kind": "comment", "id": evidence["yt_top"], "role": "proves"}])
        other_run = repo.start_run(store, title="另一次研究", game_ids=[ids["game"]])
        with pytest.raises(repo.RepositoryError, match="不属于"):
            repo.add_finding(store, other_run, dimension="churn", statement_zh="假发现",
                             evidence=[{"kind": "comment", "id": evidence["yt_top"]}])
        finding_id = repo.add_finding(
            store, ids["run"], dimension="churn", statement_zh="玩家在第二年之后感到无事可做",
            game_id=ids["game"], evidence=[
                {"kind": "comment", "id": evidence["reddit_comment"], "role": "support"},
                {"kind": "comment", "id": evidence["yt_top"], "role": "support"},
                {"kind": "thread", "id": evidence["steam_r2"], "role": "oppose"},
                {"kind": "thread", "id": evidence["steam_r2"], "role": "support"},  # duplicate is ignored
            ])
        row = store.execute("SELECT * FROM findings WHERE id = ?", (finding_id,)).fetchone()
        assert (row["evidence_count"], row["pro_count"], row["con_count"]) == (3, 2, 1)
        assert json.loads(row["platforms_json"]) == ["reddit", "steam", "youtube"]
        assert json.loads(row["languages_json"]) == ["en", "zh-CN"]  # schinese and en are unified
        repo.mark_removed(store, "comment", evidence["yt_top"])
        with pytest.raises(repo.RepositoryError, match="已被删除"):
            repo.add_finding(store, ids["run"], dimension="churn", statement_zh="另一条假发现",
                             evidence=[{"kind": "comment", "id": evidence["yt_top"]}])

    def test_re_stating_a_finding_replaces_its_evidence_links(self, store):
        ids = s.seed(store)
        _collect(store, ids)
        evidence = _evidence_ids(store)
        finding_id = repo.add_finding(store, ids["run"], dimension="boredom", statement_zh="假发现",
                                      evidence=[{"kind": "comment", "id": evidence["reddit_comment"]}])
        again = repo.add_finding(store, ids["run"], dimension="boredom", statement_zh="假发现",
                                 evidence=[{"kind": "comment", "id": evidence["reddit_reply"]},
                                           {"kind": "thread", "id": evidence["tieba_thread"]}])
        assert again == finding_id
        links = store.execute("SELECT entity_kind, entity_id FROM finding_evidence WHERE finding_id = ?",
                              (finding_id,)).fetchall()
        assert sorted((link["entity_kind"], link["entity_id"]) for link in links) == sorted([
            ("comment", evidence["reddit_reply"]), ("thread", evidence["tieba_thread"])])


class TestReport:
    def test_report_has_every_section_and_every_quote_is_traceable(self, store):
        ids = s.seed(store)
        _collect(store, ids)
        evidence = _evidence_ids(store)
        repo.add_translation(store, entity_kind="thread", entity_id=evidence["steam_r1"],
                             target_language="zh-CN", text="假的中文翻译", model="dummy-model")
        repo.add_finding(store, ids["run"], dimension="churn", statement_zh="玩家在第二年之后感到无事可做",
                         game_id=ids["game"], evidence=[
                             {"kind": "comment", "id": evidence["reddit_comment"], "role": "support"},
                             {"kind": "thread", "id": evidence["steam_r2"], "role": "oppose"}],
                         confidence_basis="支持与反对证据各一条，来自两个平台", ai_reasoning="由两条评价归纳")
        repo.add_finding(store, ids["run"], dimension="gameplay_preference", statement_zh="建造是最享受的环节",
                         game_id=ids["game"], evidence=[{"kind": "comment", "id": evidence["reddit_reply"]}])
        repo.add_finding(store, ids["run"], dimension="improvement", statement_zh="希望增加自动浇水",
                         game_id=ids["game"], player_explicit=True,
                         evidence=[{"kind": "thread", "id": evidence["tieba_thread"]}])
        repo.add_finding(store, ids["run"], dimension="repetition", statement_zh="跨游戏：重复劳动是共同原因",
                         evidence=[{"kind": "comment", "id": evidence["yt_top2"]}])
        repo.finish_run(store, ids["run"])
        text = report.render_report(store, ids["run"])

        headings = [line for line in text.splitlines() if line.startswith("## ")]
        assert [h.split(". ")[1] for h in headings] == [report.SECTION_TITLES[n] for n in range(1, 13)]
        assert text.startswith("# 测试研究：玩家研究报告")
        assert "农场生活模拟" in text and "种植；季节" in text and "核心循环是种植与收获" in text
        assert "Dummy Farm Game" in text and "zh-CN：假农场" in text and "DummyFarm" in text
        assert "支持证据 1 条；反对证据 1 条" in text and "玩家明确提出的建议" in text
        assert "可信度依据：支持与反对证据各一条" in text and "AI 推断说明：由两条评价归纳" in text
        assert "Why I stopped playing this game" in text           # original
        assert "我为什么不再玩这款游戏" in text                     # translation
        assert "[原始链接](" + REDDIT_URL + ")" in text
        assert "上下文（所回复的评论）：「I got bored after building my second farm.」" in text
        assert "假的中文翻译" in text and "假的中文翻译" != store.execute(
            "SELECT body_text FROM threads WHERE id = ?", (evidence["steam_r1"],)).fetchone()["body_text"]
        assert "所属帖子：「Dummy thread title」" in text
        assert "采集时间" in text and "官方 Web API（匿名，无需 Key）" in text and "人工录入" in text
        assert "| Reddit |" in text and "| Steam |" in text and "| YouTube |" in text and "| 百度贴吧 |" in text
        assert "未覆盖的平台：其乐、Bilibili、NGA、小黑盒、3DM、机核、TapTap" in text
        assert "研究窗口为最近 90 天" in text and "未声称获取全部历史数据" in text
        assert "没有发现的研究维度：" in text and "偏差控制提醒" in text
        assert "## 10. 跨游戏比较" in text and "跨游戏：重复劳动是共同原因" in text
        assert "[图片]" not in text

    def test_sections_without_findings_say_so_instead_of_being_filled(self, store):
        ids = s.seed(store)
        text = report.render_report(store, ids["run"])
        assert text.count("本节暂无发现") == 6  # sections 4 to 9 and the cross-game section
        assert "（尚无证据）" in text and "尚未" not in text.split("## 2.")[1].split("## 3.")[0]
        assert "尚无有效证据" in text

    def test_deleted_evidence_is_flagged_and_its_text_is_gone(self, store):
        ids = s.seed(store)
        _collect(store, ids)
        evidence = _evidence_ids(store)
        finding_id = repo.add_finding(store, ids["run"], dimension="boredom", statement_zh="假发现",
                                      evidence=[{"kind": "comment", "id": evidence["reddit_comment"]}])
        repo.mark_removed(store, "comment", evidence["reddit_comment"])
        text = report.render_report(store, ids["run"])
        assert "1 条证据已在平台上删除" in text and "原文不可再提供" in text
        assert "I got bored after building my second farm." not in text
        assert "建好第二个农场之后我就觉得无聊了。" not in text
        stats = repo.run_stats(store, ids["run"])
        assert stats["removed_comments"] == 1
        assert [f for f in stats["findings"] if f["id"] == finding_id][0]["stale_evidence"] == 1

    def test_statistics_count_what_was_collected(self, store):
        ids = s.seed(store)
        _collect(store, ids)
        stats = repo.run_stats(store, ids["run"])
        assert stats["threads_by_platform"] == {"steam": 2, "youtube": 1, "reddit": 1, "tieba": 1}
        assert stats["comments_by_platform"] == {"youtube": 3, "reddit": 2}
        assert stats["reply_relations"] == 2  # one YouTube reply and one manually entered reply
        assert stats["distinct_authors_by_platform"]["youtube"] == 2   # the channel and one commenter
        assert stats["distinct_authors_by_platform"]["steam"] == 1     # both dummy reviews share an author
        assert stats["distinct_authors_by_platform"].get("reddit") is None  # manual entry keeps no author id
        assert stats["threads_by_language"] == {"zh-CN": 3, "en": 2}  # schinese, tchinese and english are unified
        assert stats["queries_by_language"] == {"zh-CN": 1} and stats["questions"] == 0
        assert len(stats["dimensions_without_findings"]) == 10
        assert stats["oldest_collected_at"] and stats["run"]["status"] == "active"


class TestCommandLine:
    def _cli(self, argv, capsys, monkeypatch, stdin=None):
        if stdin is not None:
            monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(stdin, ensure_ascii=False)))
        code = cli.main(argv)
        out = capsys.readouterr()
        return code, out.out, out.err

    def test_end_to_end_through_the_cli(self, isolated_env, tmp_path, capsys, monkeypatch):
        db = ["--db", str(tmp_path / "cli" / "evidence.db")]
        code, out, _ = self._cli(db + ["init"], capsys, monkeypatch)
        assert code == 0 and "未配置" in out and "证据库已就绪" in out
        code, out, _ = self._cli(db + ["category", "add", "--key", "farming_life_sim", "--name", "农场生活模拟",
                                       "--definition", "假定义", "--traits", "种植,季节", "--basis", "核心循环"],
                                 capsys, monkeypatch)
        assert code == 0 and "已登记游戏类型：farming_life_sim" in out
        code, out, _ = self._cli(db + ["game", "add", "--category", "farming_life_sim", "--name", "Dummy Farm Game",
                                       "--steam-appid", str(s.STEAM_APPID), "--aliases", "DummyFarm",
                                       "--localized", "zh-CN=假农场,zh-TW=假農場", "--reason", "假理由"],
                                 capsys, monkeypatch)
        assert code == 0 and "已登记游戏：Dummy Farm Game" in out
        code, out, _ = self._cli(db + ["run", "start", "--title", "命令行测试", "--category", "farming_life_sim",
                                       "--window-days", "90", "--game", "1"], capsys, monkeypatch)
        assert code == 0 and "研究任务 #1 已创建" in out
        code, out, _ = self._cli(db + ["question", "add", "1", "--json", "-"], capsys, monkeypatch,
                                 [{"dimension": "churn", "text_zh": "玩家为什么停止游玩？"}])
        assert code == 0 and json.loads(out) == {"question_ids": [1]}
        code, out, _ = self._cli(db + ["query", "suggest", "--subject", "假农场", "--dimension", "churn",
                                       "--language", "zh-TW"], capsys, monkeypatch)
        assert code == 0 and "假农场 為什麼棄坑" in json.loads(out)["suggestions"]
        code, out, _ = self._cli(db + ["query", "add", "1", "--language", "en", "--text", "Dummy Farm quit",
                                       "--game", "1", "--intent", "youtube"], capsys, monkeypatch)
        assert code == 0 and json.loads(out)[0]["created"] is True

        # The collector asks once per language; only schinese carries content,
        # the others get Steam's empty-cursor page.
        def fake_dispatch(url, headers, params, timeout, retries):
            payload = json.loads(params["input_json"]) if params and params.get("input_json") else {}
            if (payload.get("languages") or [""])[0] == "schinese":
                return s.steam_page([s.steam_review("r1", text=" 假评价 ")], cursor="")
            return s.steam_page([], cursor="")

        monkeypatch.setattr(transport, "_dispatch", fake_dispatch)
        code, out, _ = self._cli(db + ["collect", "steam", "1", "--game", "1"], capsys, monkeypatch)
        assert code == 0 and "steam：帖子 1（新增 1）" in out and "完整度 full" in out
        code, out, _ = self._cli(db + ["evidence", "add", "1", "--game", "1", "--json", "-"], capsys, monkeypatch,
                                 _manual_batch())
        assert code == 0 and json.loads(out)["imported"] == 4
        code, out, _ = self._cli(db + ["evidence", "list", "1", "--platform", "reddit"], capsys, monkeypatch)
        listed = json.loads(out)
        assert [item["kind"] for item in listed] == ["thread", "comment", "comment"]
        comment_id = listed[1]["id"]
        code, out, _ = self._cli(db + ["evidence", "show", "comment", str(comment_id)], capsys, monkeypatch)
        assert code == 0 and json.loads(out)["context"] == ""
        code, out, _ = self._cli(db + ["translate", "add", "--json", "-"], capsys, monkeypatch,
                                 [{"kind": "comment", "id": comment_id, "text": "假翻译", "model": "dummy"}])
        assert code == 0 and "已保存翻译 1 条" in out
        code, out, _ = self._cli(db + ["tag", "add", "1", "--name", "重复劳动", "--dimension", "repetition",
                                       "--polarity", "support", "--game", "1"], capsys, monkeypatch)
        assert code == 0 and "标签 #1 已创建" in out
        code, out, _ = self._cli(db + ["tag", "link", "1", "comment", str(comment_id)], capsys, monkeypatch)
        assert code == 0 and "已关联" in out
        code, out, _ = self._cli(db + ["finding", "add", "1", "--json", "-"], capsys, monkeypatch, [{
            "dimension": "churn", "statement_zh": "假发现：第二个农场之后感到无聊", "game_id": 1,
            "evidence": [{"kind": "comment", "id": comment_id, "role": "support"},
                         {"kind": "thread", "id": 1, "role": "context"}],
            "confidence_basis": "只有一条评论", "ai_reasoning": "由单条评论归纳，证据不足"}])
        assert code == 0 and json.loads(out) == {"finding_ids": [1]}
        code, out, _ = self._cli(db + ["stats", "1"], capsys, monkeypatch)
        assert code == 0 and json.loads(out)["findings"][0]["statement_zh"].startswith("假发现")
        code, out, _ = self._cli(db + ["sync", "status"], capsys, monkeypatch)
        assert code == 0 and json.loads(out)["overdue_youtube_comments"] == 0
        code, out, _ = self._cli(db + ["usage"], capsys, monkeypatch)
        assert code == 0 and json.loads(out)["youtube_search_used"] == 0
        code, out, _ = self._cli(db + ["report", "1"], capsys, monkeypatch)
        assert code == 0 and out.startswith("# 命令行测试：玩家研究报告") and "假发现：第二个农场之后感到无聊" in out
        code, out, _ = self._cli(db + ["run", "finish", "1"], capsys, monkeypatch)
        assert code == 0 and "已结束" in out

    def test_a_collector_defaults_to_the_run_window_and_an_explicit_flag_overrides_it(
            self, isolated_env, tmp_path, capsys, monkeypatch):
        db = ["--db", str(tmp_path / "win" / "evidence.db")]
        for argv in (["category", "add", "--key", "farming_life_sim", "--name", "假类型"],
                     ["game", "add", "--category", "farming_life_sim", "--name", "Dummy",
                      "--steam-appid", str(s.STEAM_APPID)],
                     ["run", "start", "--title", "一年窗口", "--window-days", "365", "--game", "1"]):
            assert self._cli(db + argv, capsys, monkeypatch)[0] == 0
        payloads: list[dict] = []

        def capture(url, headers, params, timeout, retries):
            payload = json.loads(params["input_json"]) if params and params.get("input_json") else {}
            payloads.append(payload)
            return s.steam_page([s.steam_review("r1")], cursor="")

        monkeypatch.setattr(transport, "_dispatch", capture)
        # No --window-days: the collector inherits the run's 365-day window.
        code, out, _ = self._cli(db + ["collect", "steam", "1", "--game", "1"], capsys, monkeypatch)
        assert code == 0
        span = payloads[0]["date_range_end"] - payloads[0]["date_range_start"]
        assert abs(span - 365 * 86400) < 600  # one year, within a few minutes
        # An explicit flag overrides the run.
        code, out, _ = self._cli(db + ["collect", "steam", "1", "--game", "1", "--window-days", "7"],
                                 capsys, monkeypatch)
        assert code == 0
        span = payloads[-1]["date_range_end"] - payloads[-1]["date_range_start"]
        assert abs(span - 7 * 86400) < 600

    def test_tags_are_counted_in_stats_and_shown_in_the_report(self, store):
        ids = s.seed(store)
        manual.import_evidence(store, ids["run"], _manual_batch())
        comment_id = store.execute(
            "SELECT id FROM comments WHERE external_id LIKE 'manual:%' ORDER BY id").fetchone()[0]
        tag_id = repo.add_tag(store, ids["run"], name="重复劳动", dimension="repetition",
                              polarity="support")
        assert repo.link_tag(store, tag_id, "comment", int(comment_id)) is True
        stats = repo.run_stats(store, ids["run"])
        assert len(stats["tags"]) == 1
        assert stats["tags"][0]["name"] == "重复劳动" and stats["tags"][0]["evidence_count"] == 1
        assert stats["tags"][0]["distinct_authors"] == 0  # manual entry keeps no author id
        # A removed comment no longer counts toward the tag.
        repo.mark_removed(store, "comment", int(comment_id))
        stats = repo.run_stats(store, ids["run"])
        assert stats["tags"][0]["evidence_count"] == 0 and stats["tags"][0]["distinct_authors"] == 0
        # The report shows the table with the tag's counts.
        report_text = report.render_report(store, ids["run"])
        assert "**证据标签**" in report_text and "重复劳动" in report_text

    def test_tags_count_distinct_authors_from_collected_evidence(self, store):
        ids = s.seed(store)
        from game_research import collect as collector
        fetch = s.FakeFetch().route("GetAppReviews", s.steam_pages_by_language(
            {"schinese": [s.steam_page([s.steam_review("r1"),
                                        s.steam_review("r2", steamid="76500000000000002")])]}))
        collector.collect_steam_reviews(store, ids["run"], ids["game"], fetch=fetch, window_days=90)
        rows = store.execute("SELECT id FROM threads ORDER BY id").fetchall()
        tag_id = repo.add_tag(store, ids["run"], name="高频标签")
        for row in rows:
            repo.link_tag(store, tag_id, "thread", int(row["id"]))
        stats = repo.run_stats(store, ids["run"])
        assert stats["tags"][0]["evidence_count"] == 2
        assert stats["tags"][0]["distinct_authors"] == 2  # hashed per review author

    def test_steam_info_reports_a_game_or_says_it_is_missing(self, isolated_env, tmp_path, capsys, monkeypatch):
        db = ["--db", str(tmp_path / "info.db")]
        details = {"413150": {"success": True, "data": {
            "name": "Dummy Farm Game", "type": "game", "developers": ["Dummy Dev"],
            "publishers": ["Dummy Pub"], "release_date": {"date": "1 Jan, 2026"},
            "genres": [{"description": "模拟"}], "recommendations": {"total": 900},
            "short_description": " Dummy description "}}}
        monkeypatch.setattr(transport, "_dispatch", lambda url, headers, params, timeout, retries:
                            details if str(params["appids"]) == "413150" else {})
        code, out, err = self._cli(db + ["steam", "info", "--appid", "413150"], capsys, monkeypatch)
        assert code == 0, f"steam info failed: {err!r}"
        info = json.loads(out)
        assert info["name"] == "Dummy Farm Game" and info["genres"] == ["模拟"]
        code, out, err = self._cli(db + ["steam", "info", "--appid", "7"], capsys, monkeypatch)
        assert code == 1 and out == "" and "不存在" in err

    def test_a_video_link_can_be_given_directly_without_spending_search_quota(
            self, isolated_env, tmp_path, capsys, monkeypatch):
        db = ["--db", str(tmp_path / "video.db")]
        monkeypatch.setenv("GAME_RESEARCH_YOUTUBE_API_KEY", s.DUMMY_KEY)
        routed = (s.FakeFetch().route("/videos", s.yt_videos(["abcdefghijk"]))
                  .route("commentThreads", s.yt_threads_page(
                      [s.yt_thread(s.yt_comment("c1", " Dummy comment "))])))
        monkeypatch.setattr(transport, "_dispatch", lambda url, headers, params, timeout, retries:
                            routed(url, params=params, headers=headers))
        for argv in (["category", "add", "--key", "k", "--name", "假类型"],
                     ["game", "add", "--category", "k", "--name", "Dummy", "--steam-appid", "1"],
                     ["run", "start", "--title", "假研究"],
                     ["run", "attach", "1", "--game", "1"]):
            assert self._cli(db + argv, capsys, monkeypatch)[0] == 0
        code, out, err = self._cli(db + ["collect", "youtube", "1", "--game", "1", "--video",
                                         "https://www.youtube.com/watch?v=abcdefghijk"], capsys, monkeypatch)
        assert code == 0 and "youtube：帖子 1（新增 1），评论 1（新增 1）" in out
        assert not any("youtube/v3/search" in url for url in routed.urls())
        code, out, _ = self._cli(db + ["usage"], capsys, monkeypatch)
        assert json.loads(out)["youtube_search_used"] == 0
        code, _, err = self._cli(db + ["collect", "youtube", "1", "--game", "1", "--video", "not a video"],
                                 capsys, monkeypatch)
        assert code == 2 and "无法识别的视频编号" in err

    def test_policy_violations_exit_with_2_and_name_the_rule(self, isolated_env, tmp_path, capsys, monkeypatch):
        db = ["--db", str(tmp_path / "policy.db")]
        self._cli(db + ["init"], capsys, monkeypatch)
        code, _, err = self._cli(db + ["collect", "keylol", "1", "--game", "1", "--board", "251"], capsys, monkeypatch)
        assert code == 2 and "GAME_RESEARCH_ENABLE_KEYLOL" in err
        code, _, err = self._cli(db + ["collect", "youtube", "1", "--game", "1"], capsys, monkeypatch)
        assert code == 2 and "GAME_RESEARCH_YOUTUBE_API_KEY" in err
        code, _, err = self._cli(db + ["evidence", "add", "1", "--json", "-"], capsys, monkeypatch, [
            {"platform": "reddit", "url": REDDIT_URL, "kind": "thread", "text": " x "}])
        assert code == 2 and "不存在" in err  # run 1 was never created in this database
        code, _, err = self._cli(db + ["collect", "steam", "9", "--game", "9"], capsys, monkeypatch)
        assert code == 2 and "不存在" in err

    def test_the_api_key_never_appears_in_cli_output(self, isolated_env, tmp_path, capsys, monkeypatch):
        monkeypatch.setenv("GAME_RESEARCH_YOUTUBE_API_KEY", s.DUMMY_KEY)
        db = ["--db", str(tmp_path / "key.db")]
        code, out, err = self._cli(db + ["init"], capsys, monkeypatch)
        assert code == 0 and s.DUMMY_KEY not in out + err and "已配置（来源：env）" in out
        body = json.dumps({"error": {"code": 400, "errors": [{"reason": "invalidKey"}]}})
        monkeypatch.setattr(transport, "_dispatch", s.raising(
            transport.FetchError("请求失败：" + s.DUMMY_KEY, 400, body)))
        self._cli(db + ["category", "add", "--key", "k", "--name", "假类型"], capsys, monkeypatch)
        self._cli(db + ["game", "add", "--category", "k", "--name", "Dummy", "--steam-appid", "1"], capsys, monkeypatch)
        self._cli(db + ["run", "start", "--title", "假研究", "--game", "1"], capsys, monkeypatch)
        self._cli(db + ["query", "add", "1", "--language", "en", "--text", "dummy", "--game", "1",
                        "--intent", "youtube"], capsys, monkeypatch)
        code, out, err = self._cli(db + ["collect", "youtube", "1", "--game", "1"], capsys, monkeypatch)
        assert code == 0 and "invalidKey" in out and s.DUMMY_KEY not in out + err
        assert s.DUMMY_KEY.encode() not in (tmp_path / "key.db").read_bytes()
