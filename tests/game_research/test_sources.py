"""Steam, YouTube and 其乐 clients against dummy responses with the recorded shape."""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from game_research import collect, transport
from game_research import repository as repo
from game_research.sources import PlatformNotAllowed, keylol, reddit_archive, steam, youtube
from game_research.textutil import html_to_text
from tests.game_research import support as s


def _payload(call: dict) -> dict:
    return json.loads(call["params"]["input_json"])


def _collect_youtube(store, ids, fetch, **overrides):
    options = {"api_key": s.DUMMY_KEY, "fetch": fetch, "search_budget": 5, "window_days": 30}
    options.update(overrides)
    return collect.collect_youtube(store, ids["run"], ids["game"], **options)


def _youtube_fetch() -> s.FakeFetch:
    """Two videos from one search; only vid001 has comments (three in total)."""
    return (s.FakeFetch()
            .route("search", s.yt_search(["vid001", "vid002", "vid001"], total=40))
            .route("/videos", s.yt_videos(["vid001", "vid002"]))
            .route("commentThreads", s.yt_threads_for_first_video)
            .route("comments", lambda url, kw: s.yt_comments_page(
                [s.yt_comment("r2", " Reply two ", parent="t1")])))


class TestSteam:
    def test_reviews_follow_the_cursor_and_stop_when_a_page_is_empty(self, store):
        ids = s.seed(store)
        fetch = s.FakeFetch().route("GetAppReviews", s.steam_pages_by_language({
            "schinese": [s.steam_page([s.steam_review("r1"), s.steam_review("r2", lang="tchinese")],
                                      cursor="c2"),
                         s.steam_page([s.steam_review("r3")], cursor="c3"),
                         s.steam_page([], cursor="")],
            # A quiet language pages once, finds nothing, and stops on its own
            # instead of being crowded out by whichever language is busier.
            "tchinese": [],
        }))
        result = collect.collect_steam_reviews(store, ids["run"], ids["game"], fetch=fetch,
                                               window_days=90, languages=("schinese", "tchinese"))
        assert (result.threads, result.created_threads, result.completeness) == (3, 3, "full")
        assert result.requests == 4  # three schinese pages, one empty tchinese page
        first = _payload(fetch.calls[0])
        assert first["appid"] == s.STEAM_APPID and first["languages"] == ["schinese"]
        assert first["cursor"] == "*" and first["num_per_page"] == 100 and first["filter"] == "recent"
        assert first["date_range_start"] < first["date_range_end"]
        assert _payload(fetch.calls[1])["cursor"] == "c2" and _payload(fetch.calls[2])["cursor"] == "c3"
        assert _payload(fetch.calls[3])["languages"] == ["tchinese"] and _payload(fetch.calls[3])["cursor"] == "*"
        assert fetch.calls[0]["url"] == steam.REVIEWS_URL
        row = store.execute("SELECT * FROM threads WHERE external_id = 'r2'").fetchone()
        assert row["kind"] == "review" and row["language"] == "zh-TW" and row["status"] == "active"
        assert row["game_id"] == ids["game"] and row["published_at"] == repo.iso_from_ts(1796000000)
        stats = json.loads(row["stats_json"])
        assert stats["voted_up"] is True and stats["playtime_at_review"] == 240
        sources = store.execute("SELECT notes, result_count, completeness FROM sources "
                                "WHERE kind = 'app_reviews' ORDER BY id").fetchall()
        assert [int(src["result_count"]) for src in sources] == [3, 0]
        assert all(src["completeness"] == "full" for src in sources)
        assert "schinese 3" in result.limits[0] and "tchinese 0" in result.limits[0]
        # The API's filter-total lands in the source notes: the exact window
        # volume even when the run only pages through part of it.
        assert "total_in_window=900" in sources[0]["notes"]

    def test_rate_limit_keeps_what_was_collected_and_reports_partial(self, store):
        ids = s.seed(store)
        pages = [s.steam_page([s.steam_review("r1")])]

        def handler(url, kwargs):
            if pages:
                return pages.pop(0)
            raise transport.RateLimited("HTTP 429", 429, "")

        result = collect.collect_steam_reviews(store, ids["run"], ids["game"],
                                               fetch=s.FakeFetch().route("GetAppReviews", handler))
        assert result.threads == 1 and result.completeness == "partial" and "429" in result.stopped

    def test_bad_arguments_are_refused_before_any_request(self, store):
        ids = s.seed(store)
        fetch = s.FakeFetch()
        with pytest.raises(ValueError):
            collect.collect_steam_reviews(store, ids["run"], ids["game"], fetch=fetch, order="newest")
        with pytest.raises(ValueError):
            list(steam.iter_reviews(fetch, s.STEAM_APPID, page_size=500))
        with pytest.raises(ValueError):
            list(steam.iter_reviews(fetch, s.STEAM_APPID, order="oldest"))
        assert fetch.calls == []

    def test_a_game_without_an_appid_cannot_be_collected(self, store):
        ids = s.seed(store)
        game = repo.add_game(store, category_key="farming_life_sim", name_official="No Appid Game")
        with pytest.raises(repo.RepositoryError):
            collect.collect_steam_reviews(store, ids["run"], game, fetch=s.FakeFetch())

    def test_recollecting_updates_in_place_instead_of_duplicating(self, store):
        ids = s.seed(store)
        first = s.FakeFetch().route("GetAppReviews", s.steam_pages_by_language(
            {"schinese": [s.steam_page([s.steam_review("r1", text=" Old text ")])]}))
        second = s.FakeFetch().route("GetAppReviews", s.steam_pages_by_language(
            {"schinese": [s.steam_page([s.steam_review("r1", text=" New text ")])]}))
        collect.collect_steam_reviews(store, ids["run"], ids["game"], fetch=first, window_days=None)
        result = collect.collect_steam_reviews(store, ids["run"], ids["game"], fetch=second, window_days=None)
        assert result.threads == 1 and result.created_threads == 0
        assert store.execute("SELECT COUNT(*) AS n FROM threads").fetchone()["n"] == 1
        assert store.execute("SELECT body_text FROM threads").fetchone()["body_text"] == " New text "

    def test_news_and_app_details(self, store):
        ids = s.seed(store)
        news = {"appnews": {"appid": s.STEAM_APPID, "count": 1, "newsitems": [{
            "gid": "n1", "title": "Dummy update", "contents": " Patch notes ",
            "url": f"https://store.steampowered.com/news/app/{s.STEAM_APPID}/view/n1",
            "date": 1796000000, "feedlabel": "steam_community_announcements"}]}}
        result = collect.collect_steam_news(store, ids["run"], ids["game"],
                                            fetch=s.FakeFetch().route("GetNewsForApp", news))
        assert result.threads == 1
        assert store.execute("SELECT kind, title FROM threads").fetchone()["kind"] == "news"
        details = s.FakeFetch().route("appdetails", {"413150": {"success": True, "data": {
            "name": "Dummy Farm Game", "type": "game", "developers": ["Dummy Dev"],
            "genres": [{"description": "Indie"}], "recommendations": {"total": 900}}}})
        info = steam.fetch_app_details(details, s.STEAM_APPID)
        assert info["name"] == "Dummy Farm Game" and info["recommendations_total"] == 900
        assert info["genres"] == ["Indie"]
        assert details.calls[0]["url"].startswith("https://store.steampowered.com/api/appdetails")
        missing = s.FakeFetch().route("appdetails", {"1": {"success": False}})
        assert steam.fetch_app_details(missing, 1) is None


class TestYouTube:
    def test_search_threads_and_replies_form_a_linked_tree(self, store):
        ids = s.seed(store)
        repo.add_query(store, ids["run"], language="zh-CN", text="假农场 为什么弃坑",
                       game_id=ids["game"], intent="youtube")
        fetch = _youtube_fetch()
        result = _collect_youtube(store, ids, fetch)
        assert (result.threads, result.comments, result.completeness) == (2, 3, "full")
        search = fetch.calls[0]
        assert search["url"] == "https://www.googleapis.com/youtube/v3/search"
        assert search["params"]["q"] == "假农场 为什么弃坑"
        assert search["params"]["relevanceLanguage"] == "zh" and search["params"]["regionCode"] == "CN"
        assert search["params"]["type"] == "video" and search["params"]["publishedAfter"]
        assert repo.api_usage_today(store, "youtube.search") == 1

        def comment(external_id):
            return store.execute("SELECT * FROM comments WHERE external_id = ?", (external_id,)).fetchone()

        top, reply, second = comment("t1"), comment("r1"), comment("t2")
        assert top["depth"] == 0 and second["depth"] == 0
        assert reply["parent_comment_id"] == top["id"] and reply["root_comment_id"] == top["id"] and reply["depth"] == 1
        assert reply["body_text"] == " Reply one " and "lc=r1" in reply["url"]
        assert store.execute("SELECT COUNT(*) AS n FROM reply_relations").fetchone()["n"] == 1
        video = store.execute("SELECT * FROM threads WHERE external_id = 'vid001'").fetchone()
        assert video["kind"] == "video" and video["language"] == "zh-CN"
        assert json.loads(video["stats_json"])["comment_count"] == 3
        assert video["community"] == "Dummy Channel"
        assert store.execute("SELECT COUNT(*) AS n FROM threads").fetchone()["n"] == 2  # duplicate search hit collapsed

    def test_the_daily_search_budget_stops_the_search_loop_only(self, store):
        ids = s.seed(store)
        for text in ("假农场 弃坑", "Dummy Farm quit"):
            repo.add_query(store, ids["run"], language="zh-CN" if "农场" in text else "en", text=text,
                           game_id=ids["game"], intent="youtube")
        fetch = _youtube_fetch()
        result = _collect_youtube(store, ids, fetch, search_budget=1)
        assert result.threads == 2 and result.comments == 3
        assert "预算" in result.stopped and result.completeness == "partial"
        assert sum(1 for call in fetch.urls() if "youtube/v3/search" in call) == 1

    def test_nothing_is_searched_without_a_budget(self, store):
        ids = s.seed(store)
        fetch = _youtube_fetch()
        result = _collect_youtube(store, ids, fetch, search_budget=0)
        assert fetch.calls == [] and result.threads == 0 and result.completeness == "empty"

    def test_spent_quota_and_disabled_comments_are_reported_not_fatal(self, store):
        ids = s.seed(store)
        repo.add_query(store, ids["run"], language="en", text="Dummy Farm quit", game_id=ids["game"], intent="youtube")
        exhausted = _youtube_fetch().route("search", s.raising(youtube.QuotaExceeded("配额已用完")))
        result = _collect_youtube(store, ids, exhausted)
        assert "配额" in result.stopped and result.threads == 0
        disabled = (_youtube_fetch().route("/videos", s.yt_videos(["vid001"]))
                    .route("commentThreads", s.raising(youtube.CommentsDisabled("关闭了评论"))))
        result = _collect_youtube(store, ids, disabled)
        assert result.threads == 2 and result.comments == 0  # the second video has no details
        assert any("关闭了评论" in note for note in result.limits)

    def test_replies_can_be_skipped_and_do_not_cost_requests(self, store):
        ids = s.seed(store)
        fetch = _youtube_fetch()
        result = _collect_youtube(store, ids, fetch, fetch_replies=False, video_ids=["vid001"])
        assert result.comments == 3  # two top-level comments and the one inline reply
        assert not any("youtube/v3/comments" in url for url in fetch.urls())

    def test_through_the_real_transport_every_request_is_honest(self, store, monkeypatch):
        ids = s.seed(store)
        routed = _youtube_fetch()
        seen: list[dict] = []

        def dispatch(url, headers, params, timeout, retries):
            seen.append({"url": url, "headers": dict(headers), "params": dict(params or {})})
            return routed(url, params=params, headers=headers)

        monkeypatch.setattr(transport, "_dispatch", dispatch)
        result = _collect_youtube(store, ids, transport.fetch_json, video_ids=["vid001"])
        assert result.comments == 3 and seen
        for call in seen:
            assert call["headers"]["User-Agent"] == transport.config.USER_AGENT
            assert set(call["headers"]) == {"User-Agent", "Accept", "X-goog-api-key"}
            assert call["url"].startswith("https://www.googleapis.com/youtube/v3/")


class TestKeylol:
    def _client(self, routes, sleeps):
        fetch = s.FakeFetch()
        for marker, response in routes:
            fetch.route(marker, response)
        return keylol.KeylolClient(fetch=fetch, sleep=sleeps.append), fetch

    def test_pages_are_read_directly_never_through_an_ambient_proxy(self, monkeypatch):
        """The opener must not pick up environment or system proxy settings.

        An empty ``ProxyHandler`` registers no per-protocol methods, so urllib's
        ``add_handler`` drops it from the opener entirely — which is the desired
        outcome: no handler, no proxy hop. The assertion is against the fact,
        not the marker: no handler in the opener knows any proxy, while a
        default opener built under the same environment does.
        """
        import urllib.request

        monkeypatch.setenv("http_proxy", "http://127.0.0.1:9999")
        monkeypatch.setenv("https_proxy", "http://127.0.0.1:9999")

        def proxy_handlers(opener):
            return [(h, h.proxies) for h in opener.handlers
                    if isinstance(h, urllib.request.ProxyHandler)]

        # A default opener would carry the ambient proxy set above (and on this
        # development machine, the OS-level one as well)…
        assert proxy_handlers(urllib.request.build_opener()), "assumption: default opener proxies"
        # …while the keylol opener contains no proxy handler at all.
        assert proxy_handlers(keylol.build_opener()) == []

    def test_opt_in_is_required_and_nothing_is_requested_without_it(self, store):
        ids = s.seed(store)
        sleeps: list[float] = []
        client, fetch = self._client([("/robots.txt", (200, s.KEYLOL_ROBOTS))], sleeps)
        with pytest.raises(PlatformNotAllowed):
            collect.collect_keylol(store, ids["run"], ids["game"], board_ids=[251], enabled=False, client=client)
        assert fetch.calls == []

    def test_board_and_thread_pages_are_parsed_and_linked(self, store):
        ids = s.seed(store)
        sleeps: list[float] = []
        client, fetch = self._client([
            ("/robots.txt", (200, s.KEYLOL_ROBOTS)),
            ("/f251-1", (200, s.keylol_board_html([(101, "星露谷物语讨论帖"), (102, "另一个游戏的帖子")]))),
            ("/t101-1-1", (200, s.keylol_thread_html())),
        ], sleeps)
        result = collect.collect_keylol(store, ids["run"], ids["game"], board_ids=[251], enabled=True,
                                        title_filter=["星露"], client=client)
        assert (result.threads, result.comments, result.completeness) == (1, 1, "full")
        assert [call["url"] for call in fetch.calls] == [
            "https://keylol.com/robots.txt", "https://keylol.com/f251-1", "https://keylol.com/t101-1-1"]
        thread = store.execute("SELECT * FROM threads").fetchone()
        assert thread["title"] == "假帖子标题" and thread["body_text"] == "假帖子第一行\n第二行 & 转义字符"
        assert thread["community"] == "其乐版块 251" and thread["published_at"].startswith("2026-11-20")
        assert thread["url"] == "https://keylol.com/t101-1-1" and thread["game_id"] == ids["game"]
        assert thread["language"] == "zh-CN"  # the forum's language, per the audit
        post = store.execute("SELECT * FROM comments").fetchone()
        assert post["body_text"].startswith("[引用]假帖子第一行") and "我也觉得好玩" in post["body_text"]
        assert "var a" not in post["body_text"] and "[图片]" in post["body_text"]
        assert post["published_at"] == "2026-11-20T01:00:00Z" and post["author_display"] == "Dummy Replier"
        assert post["url"] == "https://keylol.com/forum.php?mod=redirect&goto=findpost&ptid=101&pid=502"
        assert sleeps and all(0 < wait <= 5.0 for wait in sleeps) and len(sleeps) == len(fetch.calls) - 1

    def test_a_disallowed_path_is_never_requested(self, store):
        ids = s.seed(store)
        sleeps: list[float] = []
        client, fetch = self._client([("/robots.txt", (200, "User-agent: *\nDisallow: /f251\n"))], sleeps)
        result = collect.collect_keylol(store, ids["run"], ids["game"], board_ids=[251], enabled=True, client=client)
        assert "robots.txt" in result.stopped and [c["url"] for c in fetch.calls] == ["https://keylol.com/robots.txt"]
        assert result.completeness == "partial" and result.threads == 0

    def test_a_challenge_page_stops_the_run(self, store):
        ids = s.seed(store)
        sleeps: list[float] = []
        challenge = '<html><head><title>访问验证</title></head><body>请完成下方验证</body></html>'
        client, fetch = self._client([("/robots.txt", (200, s.KEYLOL_ROBOTS)), ("/f251-1", (403, challenge))], sleeps)
        result = collect.collect_keylol(store, ids["run"], ids["game"], board_ids=[251], enabled=True, client=client)
        assert "停止" in result.stopped and len(fetch.calls) == 2

    def test_gated_missing_and_filtered_threads(self, store):
        ids = s.seed(store)
        sleeps: list[float] = []
        gated_board = s.keylol_board_html([(201, "星露谷物语旧帖"), (202, "星露谷物语已删帖"), (203, "别的游戏")])
        pages = {"/t201-1-1": s.keylol_thread_html(gated=True), "/t202-1-1": s.keylol_thread_html()}

        def thread_page(url, kwargs):
            if url.endswith("/t202-1-1"):
                return (200, '<html><head><title>提示 - 其乐</title></head><body>抱歉，指定的主题不存在</body></html>')
            return (200, pages[url[len("https://keylol.com"):]])

        client, fetch = self._client([
            ("/robots.txt", (200, s.KEYLOL_ROBOTS)), ("/f251-1", (200, gated_board)),
            ("/t201-1-1", thread_page), ("/t202-1-1", thread_page)], sleeps)
        result = collect.collect_keylol(store, ids["run"], ids["game"], board_ids=[251], enabled=True,
                                        title_filter=["星露"], client=client)
        assert result.threads == 1 and result.completeness == "partial"
        assert any("要求登录" in note for note in result.limits) and any("未收录" in note for note in result.limits)
        thread = store.execute("SELECT title, body_text, language FROM threads").fetchone()
        assert thread["title"] == "假帖子标题" and thread["body_text"] == ""  # subject visible, body gated
        assert thread["language"] == "zh-CN"
        # The gated page's post rows carry the gate's placeholder, not content:
        # no comment may enter the evidence store from a gated thread.
        assert store.execute("SELECT COUNT(*) AS n FROM comments").fetchone()["n"] == 0

    def test_request_cap_and_blocked_status(self, store):
        sleeps: list[float] = []
        client, fetch = self._client([("/robots.txt", (200, s.KEYLOL_ROBOTS)),
                                      ("/f251-1", (200, s.keylol_board_html([(101, "假帖子标题")]))),
                                      ("/t101-1-1", (302, ""))], sleeps)
        with pytest.raises(keylol.KeylolBlocked):
            client.thread_posts(101)  # a 302 is a login or verification wall
        assert [call["url"] for call in fetch.calls] == [
            "https://keylol.com/robots.txt", "https://keylol.com/t101-1-1"]
        client.requests = client.max_requests
        with pytest.raises(keylol.KeylolError):
            client.board_threads(251)
        assert len(fetch.calls) == 2  # the cap stops the request before it is sent

    def test_parse_thread_reads_the_subject_anchor_and_only_static_floors(self):
        """Observed on a live page (2026-12-07): the subject anchor is an ``<a>``,
        and the theme loads reply floors with JavaScript — the static HTML holds
        the opening post only."""
        page = ('<html><head/><body><h1 class="ts">'
                '<a id="thread_subject" href="t1-1-1" title="帖子标题">帖子标题</a></h1>'
                '<table><tr><td class="pls"><div class="authi">'
                '<a href="suid-1">Dummy Author</a></div></td>'
                '<td class="plc"><strong><em id="postnum9"><em>1</em></em></strong>'
                '<em id="authorposton9">发表于 <span title="2026-12-07 08:55:00">今天 08:55</span></em>'
                '<div class="t_fsz"><table><tr><td class="t_f" id="postmessage_9">楼主正文</td>'
                '</tr></table></div><div id="postlistreply"></div></body></html>')
        parsed = keylol.parse_thread(page)
        assert parsed["title"] == "帖子标题" and parsed["gated"] is False
        assert len(parsed["posts"]) == 1
        post = parsed["posts"][0]
        assert (post["pid"], post["floor"], post["author"]) == (9, "1", "Dummy Author")
        assert post["published_at"] == "2026-12-07T00:55:00Z"  # 北京时间 08:55 → UTC
        assert post["text"] == "楼主正文"

    def test_failed_attempts_spend_the_request_budget(self):
        """A request that never answers still counts: only successful responses
        used to increment the counter, so a run of dead links could exceed the
        agreed request cap without the client noticing."""
        sleeps: list[float] = []
        attempts: list[str] = []

        def failing_fetch(url, **kwargs):
            attempts.append(url)
            raise keylol.KeylolError("模拟连接失败")

        client = keylol.KeylolClient(fetch=failing_fetch, sleep=sleeps.append, max_requests=2)
        with pytest.raises(keylol.KeylolError):
            client.board_threads(251)  # the robots request fails
        with pytest.raises(keylol.KeylolError):
            client.board_threads(251)  # the second attempt fails too
        assert client.requests == 2 and len(attempts) == 2
        with pytest.raises(keylol.KeylolError):
            client.board_threads(251)  # the cap now refuses before any request goes out
        assert len(attempts) == 2

    def test_robots_rules(self):
        rules = ("User-agent: *\nDisallow: /api/\nDisallow: /api.php\n\n"
                 "User-agent: game-research\nDisallow: /private$\nAllow: /private/ok\n\n"
                 "User-agent: otherbot\nDisallow: /\n")
        assert keylol.robots_allows(rules, "/f251-1")
        assert keylol.robots_allows(rules, "/t101-1-1")
        assert not keylol.robots_allows(rules, "/api.php")
        assert keylol.robots_allows(rules.replace("Disallow: /api.php\n", ""), "/api.php")  # "/api/" is not its prefix
        assert not keylol.robots_allows(rules, "/private")
        assert keylol.robots_allows(rules, "/private/x")  # "/private$" matches the exact path only
        assert keylol.robots_allows(rules, "/private/ok")  # the longer allow rule wins
        assert keylol.robots_allows(rules, "/anything")  # another agent's rules do not apply
        assert keylol.robots_allows("", "/f251-1")

    def test_page_fetch_refuses_other_hosts_and_sends_no_cookie(self, monkeypatch):
        with pytest.raises(keylol.KeylolBlocked):
            keylol.fetch_page("https://evil.example/f251-1")
        requested: dict[str, object] = {}

        class _Response:
            status = 200
            headers = _Headers()

            def read(self, limit):
                return "<html></html>".encode("utf-8")

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        installed: list[object] = []

        def open_(request, timeout):
            requested["ua"] = request.get_header("User-agent")
            requested["cookie"] = request.get_header("Cookie")
            return _Response()

        def build_opener(*handlers):
            installed.extend(handlers)
            return type("Opener", (), {"open": staticmethod(open_)})()

        monkeypatch.setattr(keylol.urllib.request, "build_opener", build_opener)
        assert keylol.fetch_page(f"{keylol.BASE}/robots.txt") == (200, "<html></html>")
        assert requested["ua"] == transport.config.USER_AGENT and requested["cookie"] is None
        # The opener goes straight to the site: a no-redirect handler and a
        # deliberately empty proxy list (no ambient or system proxy).
        assert [type(handler).__name__ for handler in installed] == ["_NoRedirect", "ProxyHandler"]
        assert installed[1].proxies == {}

    def test_html_to_text(self):
        assert html_to_text("a<br />b &amp; c") == "a\nb & c"
        assert html_to_text("x<script>bad()</script>y") == "xy"
        assert html_to_text("<div class=\"quote\"><blockquote>q</blockquote></div>z").startswith("[引用]q")


class TestRedditArchive:
    """The Arctic Shift client and its collector, against simulated responses."""

    def _client(self, fetch, sleeps=None, **kwargs):
        sleeps = sleeps if sleeps is not None else []
        kwargs.setdefault("min_interval", 0)  # cold-start spacing is tested separately
        return reddit_archive.ArchiveClient(fetch=fetch, sleep=sleeps.append, **kwargs)

    @staticmethod
    def _post(pid="abc123", *, title=" Why I stopped playing ", score=42):
        return {"id": pid, "subreddit": "StardewValley", "title": title, "selftext": " 帖子正文 ",
                "score": score, "num_comments": 2, "created_utc": 1796000000, "author": "dummy_user"}

    @staticmethod
    def _comment(cid="d1", *, parent="t3_abc123", body=" 第一条评论 "):
        return {"id": cid, "parent_id": parent, "link_id": "t3_abc123", "body": body,
                "score": 5, "created_utc": 1796000100, "author": "other_user"}

    @staticmethod
    def _tree(rows):
        """A Reddit-shaped nested comment tree built from flat rows."""
        tops, children = [], {}
        for row in rows:
            parent = row.get("parent_id") or ""
            (tops if parent.startswith("t3_") else children.setdefault(parent[3:], [])).append(row)

        def node(row):
            data = dict(row)
            kids = children.get(row["id"])
            if kids:
                data["replies"] = {"data": {"children": [node(kid) for kid in kids]}}
            return {"kind": "t1", "data": data}

        return {"data": [node(top) for top in tops]}

    def test_search_sends_the_window_and_normalizes_the_post(self, store):
        ids = s.seed(store)
        fetch = s.FakeFetch().route("posts/search", {"data": [self._post()]})
        client = self._client(fetch)
        rows = client.search_posts(subreddit="StardewValley", after="2025-12-07", before="2026-12-06")
        assert len(rows) == 1 and rows[0]["id"] == "abc123"
        call = fetch.calls[0]
        assert call["url"] == reddit_archive.SEARCH_URL
        assert call["params"]["subreddit"] == "StardewValley"
        assert call["params"]["after"] == "2025-12-07" and call["params"]["before"] == "2026-12-06"
        assert call["params"]["sort"] == "desc" and call["params"]["limit"] == 100
        post = reddit_archive.normalize_post(rows[0])
        assert post["external_id"] == "abc123"
        assert post["url"] == "https://www.reddit.com/comments/abc123/"
        assert post["author_display"] == "dummy_user" and post["stats"]["score"] == 42
        assert post["published_at"] == repo.iso_from_ts(1796000000)

    def test_a_before_of_today_is_dropped_not_sent(self):
        fetch = s.FakeFetch().route("posts/search", {"data": []})
        today = __import__("datetime").datetime.now(__import__("datetime").timezone.utc).date().isoformat()
        self._client(fetch).search_posts(subreddit="Sub", after="2025-12-07", before=today)
        assert "before" not in fetch.calls[0]["params"]

    def test_a_throttle_costs_one_pause_and_one_retry_then_succeeds(self):
        sleeps: list[float] = []
        attempts = {"n": 0}

        def handler(url, kw):
            attempts["n"] += 1
            if attempts["n"] == 1:
                raise transport.FetchError("422", 422, "")
            return {"data": [self._post()]}

        fetch = s.FakeFetch().route("posts/search", handler)
        rows = self._client(fetch, sleeps).search_posts(subreddit="Sub", after="2025-12-07")
        assert len(rows) == 1 and sleeps == [reddit_archive.BACKOFF_SECONDS] and attempts["n"] == 2

    def test_a_second_throttle_ends_the_run_and_keeps_what_was_stored(self, store):
        ids = s.seed(store)
        # The search succeeds; the comment tree refuses twice.
        tree_attempts = {"n": 0}

        def throttled_tree(url, kw):
            tree_attempts["n"] += 1
            raise transport.FetchError("422", 422, "")

        fetch = (s.FakeFetch().route("posts/search", {"data": [self._post()]})
                 .route("comments/tree", throttled_tree))
        client = self._client(fetch)
        result = collect.collect_reddit_archive(store, ids["run"], ids["game"],
                                                subreddits=["StardewValley"], enabled=True,
                                                window_days=90, client=client)
        assert tree_attempts["n"] == 2  # one backoff, one retry, then the run stops
        assert result.threads == 1 and result.comments == 0  # the post stays, its comments do not
        assert result.completeness == "partial" and "限速" in result.stopped

    def test_the_tree_request_sends_the_reddit_shaped_id_without_fields(self):
        fetch = s.FakeFetch().route("comments/tree", self._tree([self._comment("d1")]))
        self._client(fetch).comment_tree("abc123")
        call = fetch.calls[0]
        assert call["url"] == reddit_archive.TREE_URL
        assert call["params"]["link_id"] == "t3_abc123"  # the endpoint refuses the bare id
        assert "fields" not in call["params"] and call["params"]["limit"] == 100

    def test_the_nested_tree_flattens_parents_before_replies(self):
        comments = [self._comment("d1"),
                    self._comment("d2", parent="t1_d1", body=" 楼中楼 "),
                    self._comment("d3", parent="t1_d2", body=" 再嵌一层 ")]
        fetch = s.FakeFetch().route("comments/tree", self._tree(comments))
        rows = self._client(fetch).comment_tree("abc123")
        assert [row["id"] for row in rows] == ["d1", "d2", "d3"]

    def test_the_request_cap_counts_every_attempt_including_failed_ones(self, store):
        ids = s.seed(store)
        fetch = s.FakeFetch().route("posts/search", {"data": [self._post()]})
        client = self._client(fetch, max_requests=1)
        result = collect.collect_reddit_archive(store, ids["run"], ids["game"],
                                                subreddits=["StardewValley"], enabled=True,
                                                window_days=90, client=client)
        assert client.requests == 1
        assert result.threads == 1 and "请求上限" in result.stopped

    def test_the_first_request_waits_the_cold_start_interval(self):
        sleeps: list[float] = []
        fetch = s.FakeFetch().route("posts/search", {"data": []})
        client = reddit_archive.ArchiveClient(fetch=fetch, sleep=sleeps.append, min_interval=7)
        client.search_posts(subreddit="Sub", after="2025-12-07")
        assert sleeps == [7.0]  # one cold start, nothing between requests (transport paces those)

    def test_the_collector_stores_threads_comments_and_reply_relations(self, store):
        ids = s.seed(store)
        comments = [self._comment("d1"), self._comment("d2", parent="t1_d1", body=" 楼中楼 ")]
        fetch = (s.FakeFetch().route("posts/search", {"data": [self._post()]})
                 .route("comments/tree", self._tree(comments)))
        client = self._client(fetch)
        result = collect.collect_reddit_archive(store, ids["run"], ids["game"],
                                                subreddits=["StardewValley"], enabled=True,
                                                window_days=90, client=client)
        assert (result.threads, result.comments, result.completeness) == (1, 2, "full")
        thread = store.execute("SELECT * FROM threads WHERE platform_key='reddit'").fetchone()
        assert thread["community"] == "r/StardewValley" and thread["kind"] == "thread"
        assert "Arctic Shift" in thread["access_method"]
        assert thread["author_display"] == "dummy_user"
        assert thread["author_key"] and thread["author_key"] != "dummy_user"  # hashed, never raw
        rows = store.execute("SELECT external_id, parent_comment_id, url FROM comments "
                             "ORDER BY external_id").fetchall()
        by_id = {row["external_id"]: row for row in rows}
        assert by_id["d2"]["parent_comment_id"] == store.execute(
            "SELECT id FROM comments WHERE external_id='d1'").fetchone()[0]
        assert by_id["d1"]["url"] == "https://www.reddit.com/comments/abc123/_/d1/"
        assert store.execute("SELECT COUNT(*) AS n FROM reply_relations").fetchone()["n"] == 1

    def test_title_filter_and_opt_in_gate(self, store):
        ids = s.seed(store)
        with pytest.raises(PlatformNotAllowed):
            collect.collect_reddit_archive(store, ids["run"], ids["game"],
                                           subreddits=["StardewValley"], enabled=False)
        posts = [self._post(), self._post("zzz999", title=" 无关的帖子 ")]
        fetch = (s.FakeFetch().route("posts/search", {"data": posts})
                 .route("comments/tree", self._tree([])))
        client = self._client(fetch)
        result = collect.collect_reddit_archive(store, ids["run"], ids["game"],
                                                subreddits=["StardewValley"], enabled=True,
                                                title_filter=["stopped"], window_days=90,
                                                client=client)
        assert result.threads == 1
        assert store.execute("SELECT external_id FROM threads").fetchone()["external_id"] == "abc123"

    def test_explicit_after_and_before_slice_a_historical_window(self, store):
        ids = s.seed(store)
        fetch = (s.FakeFetch().route("posts/search", {"data": [self._post()]})
                 .route("comments/tree", self._tree([])))
        client = self._client(fetch)
        result = collect.collect_reddit_archive(store, ids["run"], ids["game"],
                                                subreddits=["StardewValley"], enabled=True,
                                                window_days=365,  # explicit dates win
                                                after="2026-01-01", before="2026-04-01",
                                                client=client)
        assert result.threads == 1
        call = fetch.calls[0]
        assert call["params"]["after"] == "2026-01-01" and call["params"]["before"] == "2026-04-01"
        source = store.execute("SELECT notes FROM sources WHERE platform_key='reddit'").fetchone()
        assert "window=2026-01-01..2026-04-01" in source["notes"]


class _Headers:
    def get_content_charset(self):
        return "utf-8"


class TestSteamMetrics:
    """The category-metrics capture and the offline heat ranking."""

    @staticmethod
    def _metrics_fetch(totals, players=4321, release="Aug 5, 2026"):
        def handler(url, params=None, **kwargs):
            if "GetNumberOfCurrentPlayers" in url:
                return {"response": {"player_count": players, "result": 1}}
            if "appdetails" in url:
                return {"413150": {"success": True, "data": {
                    "name": "Dummy Farm Game", "type": "game",
                    "release_date": {"date": release},
                    "recommendations": {"total": 900}}}}
            payload = json.loads((params or {}).get("input_json", "{}"))
            lang = (payload.get("languages") or [""])[0]
            return {"response": {"reviews": [], "cursor": "",
                                 "query_summary": {"num_reviews": 0,
                                                   "total_reviews": totals.get(lang, 0)}}}
        return handler

    def test_capture_stores_lifetime_window_players_and_release(self, store):
        ids = s.seed(store)
        from game_research import metrics
        result = metrics.capture_steam_metrics(
            store, ids["game"], languages=("schinese", "english"), window_days=365,
            fetch=self._metrics_fetch({"schinese": 36554, "english": 33128}))
        assert result["requests"] == 6  # 2 lifetime + 2 window probes + 1 players + 1 appdetails
        rows = {(r["metric"], r["language"]): r["value"] for r in store.execute(
            "SELECT metric, language, value FROM game_metrics")}
        assert rows[("reviews_lifetime", "schinese")] == "36554"
        assert rows[("reviews_window", "english")] == "33128"
        assert rows[("concurrent_players", "")] == "4321"
        assert rows[("release_date", "")] == "2026-08-05"

    def test_capture_is_refreshed_in_place_not_duplicated(self, store):
        ids = s.seed(store)
        from game_research import metrics
        for _ in range(2):
            metrics.capture_steam_metrics(
                store, ids["game"], languages=("schinese", "english"), window_days=365,
                fetch=self._metrics_fetch({"schinese": 100, "english": 200}))
        assert store.execute("SELECT COUNT(*) AS n FROM game_metrics").fetchone()["n"] == 6

    def test_heat_ranks_by_window_volume_and_estimates_users(self, store):
        from game_research import heat, metrics
        ids = s.seed(store)
        other = repo.add_game(store, category_key="farming_life_sim",
                              name_official="Second Dummy", steam_appid=999999)
        metrics.record_metric(store, ids["game"], "reviews_lifetime", "500000", language="en")
        metrics.record_metric(store, ids["game"], "reviews_window", "70000", language="en")
        metrics.record_metric(store, ids["game"], "concurrent_players", "36000", caveat="瞬时值")
        metrics.record_metric(store, other, "reviews_lifetime", "8000", language="en")
        metrics.record_metric(store, other, "reviews_window", "300", language="en")
        text = heat.render(store)
        assert "类目热度榜" in text
        lines = [line for line in text.splitlines() if line.startswith("| ")][1:]
        assert "Dummy Farm Game" in lines[0] and "Second Dummy" in lines[1]  # ranked by window volume
        assert "标杆级 / 高热" in lines[0] and "长尾级 / 温" in lines[1]
        assert "10,000,000 ~ 25,000,000" in lines[0]  # 500k × [20, 50]

    def test_a_game_without_an_appid_is_refused_before_requests(self, store):
        ids = s.seed(store)
        from game_research import metrics
        game = repo.add_game(store, category_key="farming_life_sim", name_official="No Appid 2")
        with pytest.raises(repo.RepositoryError):
            metrics.capture_steam_metrics(store, game, languages=("schinese",), window_days=365,
                                          fetch=s.FakeFetch())


class TestMonthlyTimeline:
    """The period column, the monthly capture and historical windows."""

    def test_v2_metrics_table_is_rebuilt_with_the_period_column(self, tmp_path):
        import sqlite3
        from game_research import db
        path = tmp_path / "old.db"
        old = sqlite3.connect(path)
        old.executescript("""
            CREATE TABLE games (id INTEGER PRIMARY KEY, name_official TEXT);
            CREATE TABLE game_metrics (
                id INTEGER PRIMARY KEY, game_id INTEGER NOT NULL, metric TEXT,
                language TEXT NOT NULL DEFAULT '', value TEXT, captured_at TEXT,
                caveat TEXT NOT NULL DEFAULT '', UNIQUE (game_id, metric, language));
        """)
        old.execute("INSERT INTO games VALUES (1, 'Dummy')")
        old.execute("INSERT INTO game_metrics VALUES (1, 1, 'concurrent_players', '', '42', 't', '')")
        old.execute("PRAGMA user_version = 2")
        old.commit()
        old.close()
        conn = db.connect(path)
        columns = {row[1] for row in conn.execute("PRAGMA table_info(game_metrics)")}
        assert "period" in columns
        row = conn.execute("SELECT game_id, metric, period, value FROM game_metrics").fetchone()
        assert (row["game_id"], row["metric"], row["period"], row["value"]) == (1, "concurrent_players", "", "42")
        conn.close()

    def test_month_windows_are_calendar_months_with_a_capped_anchor(self):
        from game_research.metrics import month_windows
        windows = month_windows(4, as_of="2026-12-07")
        assert [w[0] for w in windows] == ["2026-09", "2026-10", "2026-11", "2026-12"]
        assert windows[0][1] == "2026-09-01" and windows[0][2] == "2026-10-01"
        assert windows[-1][2] == "2026-12-08"  # the anchor month never counts past its study date
        # Consecutive buckets tile the range with no gaps and no overlap.
        for (_p1, _s1, e1), (_p2, s2, _e2) in zip(windows, windows[1:]):
            assert e1 == s2

    def test_monthly_capture_stores_one_row_per_month_and_language(self, store):
        ids = s.seed(store)
        from game_research import metrics

        def handler(url, params=None, **kwargs):
            payload = json.loads((params or {}).get("input_json", "{}"))
            lang = (payload.get("languages") or [""])[0]
            start = payload.get("date_range_start")
            month = datetime.fromtimestamp(start, tz=timezone.utc).strftime("%Y-%m")
            return {"response": {"reviews": [], "cursor": "",
                                 "query_summary": {"num_reviews": 0,
                                                   "total_reviews": {"2026-11": 111, "2026-12": 222}[month]}}}

        result = metrics.capture_steam_monthly(store, ids["game"], languages=("schinese",),
                                               months=2, as_of="2026-12-07", fetch=handler)
        assert result["requests"] == 2
        rows = {(r["period"], r["language"]): int(r["value"]) for r in store.execute(
            "SELECT period, language, value FROM game_metrics WHERE metric='reviews_month'")}
        assert rows == {("2026-11", "schinese"): 111, ("2026-12", "schinese"): 222}

    def test_collect_steam_as_of_moves_the_window_end(self, store):
        ids = s.seed(store)
        payloads: list[dict] = []
        fetch = s.FakeFetch().route("GetAppReviews", s.steam_pages_by_language(
            {"schinese": [s.steam_page([], cursor="")]}))

        def capture(url, **kwargs):
            payloads.append(json.loads(kwargs["params"]["input_json"]))
            return fetch(url, **kwargs)

        collect.collect_steam_reviews(store, ids["run"], ids["game"], languages=("schinese",),
                                      window_days=90, as_of="2026-06-30", fetch=capture)
        end = datetime.fromtimestamp(payloads[0]["date_range_end"], tz=timezone.utc)
        assert (end.year, end.month, end.day) == (2026, 6, 30)


class TestCatalog:
    """Category inventory: search, staging imports and status flips."""

    @staticmethod
    def _search_fetch(by_term):
        def handler(url, params=None, **kwargs):
            term = (params or {}).get("term", "")
            items = by_term.get(term, [])
            return {"items": [{"id": i["appid"], "name": i["name"],
                               "price": {"final": 1999, "currency": "USD"}} for i in items]}
        return handler

    def test_search_dedupes_across_terms_and_flags_dlc_shaped_names(self):
        from game_research import catalog
        fetch = self._search_fetch({
            "farm": [{"appid": 1, "name": "Dummy Farm"}, {"appid": 2, "name": "Dummy Farm OST"}],
            "farming": [{"appid": 1, "name": "Dummy Farm"}, {"appid": 3, "name": "Another"}]})
        result = catalog.search(terms=["farm", "farming"], fetch=fetch)
        assert result["count"] == 3
        by_id = {item["appid"]: item for item in result["items"]}
        assert by_id[1]["matched"] == ["farm", "farming"]  # matched both terms, ranked first
        assert by_id[2]["suspect"] is True and by_id[1]["suspect"] is False

    def test_import_stages_candidates_and_never_demotes_adopted(self, store):
        ids = s.seed(store)
        from game_research import catalog

        def fetch(url, params=None, **kwargs):
            appid = (params or {}).get("appids")
            if str(appid) == "777":
                return {"777": {"success": True, "data": {"name": "New Candidate", "type": "game",
                                                          "release_date": {"date": "2026 年 3 月 1 日"},
                                                          "recommendations": {"total": 10}}}}
            if str(appid) == "888":
                return {"888": {"success": True, "data": {"name": "Some OST", "type": "music",
                                                          "release_date": {"date": "2026"},
                                                          "recommendations": {"total": 0}}}}
            if str(appid) == str(s.STEAM_APPID):
                return {"413150": {"success": True, "data": {"name": "Dummy Farm Game", "type": "game",
                                                             "release_date": {"date": "2016"},
                                                             "recommendations": {"total": 900}}}}
            return {str(appid): {"success": False}}

        result = catalog.import_candidates(store, "farming_life_sim",
                                           [{"appid": 777}, {"appid": 888},
                                            {"appid": s.STEAM_APPID}], fetch=fetch)
        by_appid = {item["appid"]: item for item in result["imported"]}
        assert by_appid[777]["status"] == "candidate"
        assert by_appid[888]["status"] == "skipped"  # music, not a game
        assert by_appid[s.STEAM_APPID]["status"] == "adopted"  # existing adopted stays adopted
        row = store.execute("SELECT status FROM games WHERE steam_appid = 777").fetchone()
        assert row["status"] == "candidate"
        release = store.execute("SELECT value FROM game_metrics WHERE metric='release_date' "
                                "AND game_id = ?", (by_appid[777]["game_id"],)).fetchone()
        assert release["value"] == "2026-03-01"

    def test_promote_and_drop_flip_the_status(self, store):
        ids = s.seed(store)
        from game_research import catalog
        assert catalog.set_status(store, ids["game"], "excluded", reason="不在窗口内") == "excluded"
        assert store.execute("SELECT status, selection_reason FROM games WHERE id=?",
                             (ids["game"],)).fetchone()["status"] == "excluded"
        assert catalog.set_status(store, ids["game"], "adopted") == "adopted"

    def test_list_renders_status_and_lifetime_totals(self, store):
        ids = s.seed(store)
        from game_research import catalog, metrics
        metrics.record_metric(store, ids["game"], "reviews_lifetime", "12345", language="en")
        text = catalog.render_list(store, category_key="farming_life_sim")
        assert "研究对象" in text and "Dummy Farm Game" in text and "12,345" in text


class TestYoutubeHeat:
    """The view-count sampling lane: raw per-video facts, budgeted searches."""

    @staticmethod
    def _yt_fetch(videos):
        """videos: {video_id: (title, views)}; one search page, then details."""
        def handler(url, params=None, **kwargs):
            if url.endswith("/search"):
                ids = list(videos)[: (params or {}).get("maxResults", 10)]
                return {"items": [{"id": {"videoId": vid},
                                   "snippet": {"title": videos[vid][0], "description": "",
                                               "publishedAt": "2026-05-01T00:00:00Z",
                                               "channelId": "ch1",
                                               "channelTitle": f"channel-{vid}"}}
                                  for vid in ids],
                        "pageInfo": {"totalResults": len(ids)}}
            if url.endswith("/videos"):
                wanted = (params or {}).get("id", "").split(",")
                return {"items": [{"id": vid,
                                   "snippet": {"title": videos[vid][0], "description": "",
                                               "publishedAt": "2026-05-01T00:00:00Z",
                                               "channelId": "ch1", "channelTitle": f"channel-{vid}"},
                                   "statistics": {"viewCount": str(videos[vid][1]),
                                                  "likeCount": "10", "commentCount": "2"}}
                                  for vid in wanted if vid in videos]}
            raise AssertionError(f"unexpected url {url}")
        return handler

    def test_capture_stores_raw_per_video_rows_and_counts_budget(self, store, isolated_env):
        ids = s.seed(store)
        from game_research import metrics, repository as repo
        store.execute("INSERT INTO api_usage (day, resource, count) VALUES (date('now'), 'youtube.search', 0)")
        result = metrics.capture_youtube_heat(
            store, ids["game"], terms=["dummy gameplay"], api_key=s.DUMMY_KEY,
            window_days=365, lang="en", videos_per_query=10, search_budget=80,
            fetch=self._yt_fetch({"vidA": ("Big video", 1_500_000), "vidB": ("Small", 200)}))
        assert result["searches"] == 1 and result["videos"] == 2
        rows = {r["video_id"]: dict(r) for r in store.execute("SELECT * FROM yt_videos")}
        assert rows["vidA"]["view_count"] == 1_500_000
        assert rows["vidA"]["query_term"] == "dummy gameplay"
        assert repo.api_usage_today(store, "youtube.search") == 1

    def test_a_spent_budget_stops_searching_before_it_starts(self, store, isolated_env):
        ids = s.seed(store)
        from game_research import metrics, repository as repo
        store.execute("INSERT INTO api_usage (day, resource, count) VALUES (date('now'), 'youtube.search', 80)")
        result = metrics.capture_youtube_heat(
            store, ids["game"], terms=["a", "b"], api_key=s.DUMMY_KEY,
            window_days=365, search_budget=80, fetch=self._yt_fetch({}))
        assert result["searches"] == 0 and result["videos"] == 0

    def test_render_shows_sampled_sum_with_the_caveat_and_never_stores_it(self, store, isolated_env):
        ids = s.seed(store)
        from game_research import metrics
        metrics.capture_youtube_heat(
            store, ids["game"], terms=["dummy gameplay"], api_key=s.DUMMY_KEY,
            window_days=365, fetch=self._yt_fetch({"vidA": ("Big video", 1_500_000),
                                                   "vidB": ("Small", 200)}))
        text = metrics.render_youtube_heat(store)
        assert "1,500,000" in text and "1,500,200" in text  # sampled sum rendered
        assert "派生指标" in text
        stored = store.execute("SELECT COUNT(*) AS n FROM game_metrics "
                               "WHERE metric LIKE 'yt%'").fetchone()["n"]
        assert stored == 0  # aggregates are computed at render time, never persisted
