"""Retention: refresh what is still online, erase what has disappeared, flag stale findings."""

from __future__ import annotations

import pytest

from game_research import collect, retention, transport
from game_research import repository as repo
from game_research.sources import PlatformNotAllowed
from tests.game_research import support as s

OLD = "2020-01-01T00:00:00Z"


def _youtube_evidence(store):
    ids = s.seed(store)
    repo.add_query(store, ids["run"], language="en", text="Dummy Farm quit", game_id=ids["game"], intent="youtube")
    fetch = (s.FakeFetch()
             .route("search", s.yt_search(["vid001", "vid002"]))
             .route("/videos", s.yt_videos(["vid001", "vid002"]))
             .route("commentThreads", s.yt_threads_page([
                 s.yt_thread(s.yt_comment("t1", " Top ", video="vid001"),
                             (s.yt_comment("r1", " Reply ", parent="t1", video="vid001"),), total=1),
                 s.yt_thread(s.yt_comment("t2", " Other video top ", video="vid002"), (), total=0)])))
    collect.collect_youtube(store, ids["run"], ids["game"], api_key=s.DUMMY_KEY, fetch=fetch, search_budget=5)
    store.execute("UPDATE comments SET last_verified_at = ?", (OLD,))
    store.execute("UPDATE threads SET last_verified_at = ?", (OLD,))
    store.commit()
    return ids


def _ids(store, table):
    return {row["external_id"]: int(row["id"]) for row in store.execute(f"SELECT id, external_id FROM {table}")}


def test_sync_refreshes_what_is_online_and_erases_what_is_gone(store):
    ids = _youtube_evidence(store)
    comments, threads = _ids(store, "comments"), _ids(store, "threads")
    repo.add_translation(store, entity_kind="comment", entity_id=comments["r1"], target_language="zh-CN", text="假翻译")
    finding_id = repo.add_finding(store, ids["run"], dimension="frustration", statement_zh="假发现",
                                  evidence=[{"kind": "comment", "id": comments["r1"]},
                                            {"kind": "comment", "id": comments["t1"]}])
    updated = s.yt_comment("t1", " Top ", video="vid001")
    updated["snippet"]["likeCount"] = 9
    fetch = (s.FakeFetch()
             .route("comments/list", s.yt_comments_page([updated]))
             .route("videos/list", s.yt_videos(["vid001"])))
    outcome = retention.sync_youtube(store, s.DUMMY_KEY, fetch=fetch)
    # r1 and t2 are gone from the comment listing; vid002 is gone from the video listing
    assert outcome["checked"] == 5 and outcome["removed"] == 3 and outcome["errors"] == []
    gone = store.execute("SELECT * FROM comments WHERE id = ?", (comments["r1"],)).fetchone()
    assert gone["status"] == "removed" and gone["body_text"] == "" and gone["removed_at"]
    assert store.execute("SELECT COUNT(*) AS n FROM translations").fetchone()["n"] == 0
    kept = store.execute("SELECT * FROM comments WHERE id = ?", (comments["t1"],)).fetchone()
    assert kept["status"] == "active" and kept["like_count"] == 9 and kept["last_verified_at"] != OLD
    video = store.execute("SELECT status FROM threads WHERE id = ?", (threads["vid002"],)).fetchone()
    assert video["status"] == "removed"  # a vanished video takes its comments with it
    assert store.execute("SELECT status FROM comments WHERE id = ?", (comments["t2"],)).fetchone()["status"] == "removed"
    finding = [f for f in repo.run_stats(store, ids["run"])["findings"] if f["id"] == finding_id][0]
    assert finding["stale_evidence"] == 1 and finding["evidence_count"] == 2
    log = store.execute("SELECT * FROM sync_log").fetchone()
    assert (log["platform_key"], log["checked"], log["removed"]) == ("youtube", 5, 3)


def test_fresh_evidence_is_left_alone_and_costs_no_request(store):
    ids = _youtube_evidence(store)
    store.execute("UPDATE comments SET last_verified_at = ?", (repo.utcnow(),))
    store.execute("UPDATE threads SET last_verified_at = ?", (repo.utcnow(),))
    store.commit()
    fetch = s.FakeFetch()
    outcome = retention.sync_youtube(store, s.DUMMY_KEY, fetch=fetch)
    assert outcome["checked"] == 0 and outcome["removed"] == 0 and fetch.calls == []
    status = retention.retention_status(store, ids["run"])
    assert status["overdue_youtube_comments"] == 0 and status["overdue_threads"] == {}
    assert status["last_syncs"][0]["checked"] == 0


def test_an_api_error_during_sync_erases_nothing(store):
    _youtube_evidence(store)
    fetch = (s.FakeFetch()
             .route("comments/list", s.raising(
                 transport.FetchError("YouTube 接口调用失败（HTTP 403）", 403, "")))
             .route("videos/list", s.raising(
                 transport.FetchError("YouTube 接口调用失败（HTTP 403）", 403, ""))))
    outcome = retention.sync_youtube(store, s.DUMMY_KEY, fetch=fetch)
    assert outcome["removed"] == 0 and outcome["errors"]
    assert store.execute("SELECT COUNT(*) AS n FROM comments WHERE status = 'active'").fetchone()["n"] == 3


def test_retention_status_counts_what_is_overdue(store):
    ids = _youtube_evidence(store)
    status = retention.retention_status(store, ids["run"])
    assert status["overdue_youtube_comments"] == 3
    assert status["overdue_threads"] == {"youtube": 2}
    assert "Steam" in status["note"]


def test_keylol_sync_needs_opt_in_and_reads_only_due_threads(store):
    from game_research.sources import keylol

    ids = s.seed(store)
    with pytest.raises(PlatformNotAllowed):
        retention.sync_keylol(store, enabled=False)
    sleeps: list[float] = []
    thread_pages = {"/t101-1-1": s.keylol_thread_html()}
    fetch = (s.FakeFetch()
             .route("/robots.txt", (200, s.KEYLOL_ROBOTS))
             .route("/f251-1", (200, s.keylol_board_html([(101, "假帖子标题")])))
             .route("/t101-1-1", lambda url, kw: (200, thread_pages[url[len("https://keylol.com"):]])))
    client = keylol.KeylolClient(fetch=fetch, sleep=sleeps.append)
    collect.collect_keylol(store, ids["run"], ids["game"], board_ids=[251], enabled=True, client=client)
    thread = store.execute("SELECT id FROM threads").fetchone()["id"]
    assert store.execute("SELECT body_text FROM threads").fetchone()["body_text"]
    store.execute("UPDATE threads SET last_verified_at = ?", (OLD,))
    store.commit()

    thread_pages["/t101-1-1"] = ('<html><head><title>提示</title></head><body>'
                                 '抱歉，指定的主题不存在</body></html>')
    outcome = retention.sync_keylol(store, enabled=True, client=client)
    assert outcome["checked"] == 1 and outcome["removed"] == 1
    gone = store.execute("SELECT status, body_text FROM threads WHERE id = ?", (thread,)).fetchone()
    assert gone["status"] == "removed" and gone["body_text"] == ""

    # A tombstone is not looked at again, so a second sync sends no request.
    before = len(fetch.calls)
    fresh = retention.sync_keylol(store, enabled=True, client=client)
    assert fresh["checked"] == 0 and len(fetch.calls) == before


def test_steam_evidence_is_not_part_of_sync(store):
    ids = s.seed(store)
    collect.collect_steam_reviews(store, ids["run"], ids["game"],
                                  fetch=s.FakeFetch().route("GetAppReviews", s.steam_page([s.steam_review("r1")])))
    fetch = s.FakeFetch()
    retention.sync_youtube(store, s.DUMMY_KEY, fetch=fetch)
    assert fetch.calls == []
    row = store.execute("SELECT status, last_verified_at FROM threads").fetchone()
    assert row["status"] == "active" and row["last_verified_at"]
