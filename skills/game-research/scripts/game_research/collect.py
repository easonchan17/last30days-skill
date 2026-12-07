"""Collection runs: fetch from an approved source and write originals to the store.

Each collector records where the data came from (``sources``), how it was
accessed, how complete it is and what limits apply, so the report can state
coverage honestly. Collectors never analyse: analysis happens later, against
what is stored here.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from . import repository as repo, transport
from .queries import normalize_content_language
from .sources import keylol, reddit_archive, steam, youtube
from .sources import require_automated, require_opt_in

JSONFetch = Callable[..., dict[str, Any]]

STEAM_ACCESS = "官方 Web API（匿名，无需 Key）"
STEAM_LIMIT = "匿名调用共享较低速率，超限返回 HTTP 429"
YOUTUBE_ACCESS = "官方 Data API v3（API Key）"
YOUTUBE_LIMIT = "搜索每天 100 次；非授权数据存储不超过 30 天"
KEYLOL_ACCESS = "匿名公开网页（不登录、不带 Cookie）"
ARCHIVE_ACCESS = "第三方公开存档 Arctic Shift（匿名 API；工具不直接请求 Reddit）"
ARCHIVE_LIMIT = "限速很紧：请求间隔 ≥10 秒，HTTP 422 退避一次后仍被拒即停止"


@dataclass
class CollectResult:
    """What one collection call did, for the log and the limitations section."""

    platform: str
    threads: int = 0
    comments: int = 0
    created_threads: int = 0
    created_comments: int = 0
    requests: int = 0
    stopped: str = ""  # why collection ended early, if it did
    limits: list[str] = field(default_factory=list)
    completeness: str = "full"  # full | partial | empty

    def summary(self) -> str:
        line = (f"{self.platform}：帖子 {self.threads}（新增 {self.created_threads}），"
                f"评论 {self.comments}（新增 {self.created_comments}），请求 {self.requests} 次，"
                f"完整度 {self.completeness}")
        return line + (f"；提前结束：{self.stopped}" if self.stopped else "")


def _window(window_days: int | None, as_of: str | None = None) -> tuple[int | None, int | None]:
    """The collection window as timestamps; ``as_of`` (YYYY-MM-DD) moves the
    end to that date so a historical window can be re-collected for
    comparison instead of always ending now."""
    if not window_days or int(window_days) <= 0:
        return None, None
    if as_of:
        end = datetime.fromisoformat(as_of).replace(tzinfo=timezone.utc, hour=23, minute=59, second=59)
    else:
        end = datetime.now(timezone.utc)
    return int((end - timedelta(days=int(window_days))).timestamp()), int(end.timestamp())


def _archive_window(window_days: int | None) -> tuple[str | None, str | None]:
    """The run window as ISO dates, the format the archive's search accepts."""
    if not window_days or int(window_days) <= 0:
        return None, None
    end = datetime.now(timezone.utc).date()
    return (end - timedelta(days=int(window_days))).isoformat(), end.isoformat()


def _resolve_run_window(conn: sqlite3.Connection, run_id: int,
                        window_days: int | None) -> int | None:
    """An explicit ``window_days`` argument wins; otherwise the run's own window.

    Called after a collector's cheap preflight checks, so a missing API key
    or an unknown game is reported before the run row is even read.
    """
    if window_days is not None:
        return window_days
    stored = repo.get_run(conn, run_id)["window_days"]
    return int(stored) if stored is not None else None


def _appid(conn: sqlite3.Connection, game_id: int) -> int:
    game = repo.get_game(conn, game_id)
    appid = int(game["steam_appid"] or 0)
    if not appid:
        raise repo.RepositoryError(f"游戏「{game['name_official']}」没有登记 Steam AppID")
    return appid


def _mark_sources(conn: sqlite3.Connection, run_id: int, platform: str, result: CollectResult) -> None:
    conn.execute(
        "UPDATE sources SET completeness = ?, notes = CASE WHEN notes = '' THEN ? ELSE notes END "
        "WHERE run_id = ? AND platform_key = ? AND completeness = 'unknown'",
        (result.completeness, result.stopped, run_id, platform),
    )
    conn.commit()


class _Counter:
    """Wraps the transport so a collector can report how many requests it made."""

    def __init__(self, fetch: JSONFetch, result: CollectResult) -> None:
        self.fetch, self.result = fetch, result

    def __call__(self, url: str, **kwargs: Any) -> dict[str, Any]:
        self.result.requests += 1
        return self.fetch(url, **kwargs)


# ---------------------------------------------------------------- Steam

def collect_steam_reviews(conn: sqlite3.Connection, run_id: int, game_id: int, *,
                          languages: tuple[str, ...] = ("schinese", "tchinese", "english"),
                          window_days: int | None = None, max_pages: int = 10,
                          order: str = "recent", as_of: str | None = None,
                          fetch: JSONFetch | None = None) -> CollectResult:
    """User reviews of the game's Steam app, collected one language at a time.

    ``window_days`` defaults to the run's registered window (``None`` on the
    run means no date filter); ``as_of`` moves the window's end to that date
    for historical comparisons. A single mixed request returns whichever
    language dominates recent reviews (on this game's first run: 181 of 200
    were English), so each language pages on its own with its own
    ``max_pages``; a quiet language stops at its own empty cursor instead of
    being crowded out.
    """
    require_automated("steam")
    appid = _appid(conn, game_id)
    window_days = _resolve_run_window(conn, run_id, window_days)
    start_ts, end_ts = _window(window_days, as_of)
    result = CollectResult(platform="steam", limits=[
        "Steam 评价是扁平列表，每条评价下方的评论没有官方读取途径。",
        "评价的原始链接是 Valve 的固定格式，含作者的公开档案编号。",
    ])
    per_language: dict[str, int] = {}
    for language in languages:
        if result.stopped:
            result.limits.append(f"语言 {language} 未采集：上一语言提前结束。")
            continue
        language_count = 0
        totals: dict[str, int] = {}

        def counting_fetch(url: str, **kwargs: Any) -> dict[str, Any]:
            """The per-language fetch: counts requests and captures the API's
            ``query_summary`` counter, which reports how many reviews match
            the whole filter (the exact window volume, not just the pages
            this run fetched)."""
            data = counted(url, **kwargs)
            response = data.get("response") if isinstance(data, dict) else None
            summary = response.get("query_summary") if isinstance(response, dict) else None
            total = summary.get("total_reviews") if isinstance(summary, dict) else None
            if isinstance(total, int) and total >= 0:
                totals[language] = total
            return data

        counted = _Counter(fetch or transport.fetch_json, result)
        source_id = repo.add_source(
            conn, run_id, "steam", "app_reviews", game_id=game_id, external_ref=str(appid),
            url=f"https://store.steampowered.com/app/{appid}/reviews/",
            access_method=f"{STEAM_ACCESS} IUserReviewsService/GetAppReviews",
            access_limit=STEAM_LIMIT,
            notes=f"language={language}; order={order}; window_days={window_days or 'all'}")
        try:
            for review in steam.iter_reviews(counting_fetch, appid, languages=(language,),
                                             start_ts=start_ts, end_ts=end_ts, order=order,
                                             max_pages=max_pages):
                item = steam.normalize_review(review, appid)
                if not item["external_id"] or not item["body_text"]:
                    continue
                # The request uses Steam's codes (schinese, tchinese); the
                # store uses one label per written language.
                item["language"] = normalize_content_language(item["language"])
                _thread_id, created = repo.upsert_thread(
                    conn, run_id=run_id, source_id=source_id, platform_key="steam",
                    kind="review", community="Steam 用户评价", access_method=STEAM_ACCESS, **item)
                result.threads += 1
                result.created_threads += int(created)
                language_count += 1
        except transport.RateLimited:
            result.stopped = "Steam 返回 HTTP 429（匿名调用限速），本轮提前结束。"
        except (transport.FetchError, steam.SteamError) as exc:
            result.stopped = f"Steam 请求失败：{exc}"
        per_language[language] = language_count
        if totals:
            conn.execute("UPDATE sources SET notes = notes || ? WHERE id = ?",
                         (f"; total_in_window={totals[language]}", source_id))
        conn.execute("UPDATE sources SET result_count = ? WHERE id = ?", (language_count, source_id))
    if per_language:
        result.limits.insert(0, "各语言获取数：" +
                             "，".join(f"{language} {count}" for language, count in per_language.items()) +
                             "。")
    result.completeness = "full" if not result.stopped else "partial"
    if result.threads == 0:
        result.completeness = "partial" if result.stopped else "empty"
    _mark_sources(conn, run_id, "steam", result)
    return result


def collect_steam_news(conn: sqlite3.Connection, run_id: int, game_id: int, *,
                       count: int = 10, fetch: JSONFetch | None = None) -> CollectResult:
    """Official news and update notes: the developer's voice, kept as context."""
    require_automated("steam")
    appid = _appid(conn, game_id)
    result = CollectResult(platform="steam")
    source_id = repo.add_source(
        conn, run_id, "steam", "app_news", game_id=game_id, external_ref=str(appid),
        url=f"https://store.steampowered.com/news/app/{appid}",
        access_method=f"{STEAM_ACCESS} ISteamNews/GetNewsForApp")
    try:
        items = steam.fetch_news(_Counter(fetch or transport.fetch_json, result), appid, count=count)
    except transport.FetchError as exc:
        result.stopped = f"Steam 请求失败：{exc}"
        items = []
    for item in items:
        gid = str(item.get("gid") or "")
        if not gid:
            continue
        _thread_id, created = repo.upsert_thread(
            conn, run_id=run_id, source_id=source_id, platform_key="steam", kind="news",
            external_id=gid, url=str(item.get("url") or ""), title=str(item.get("title") or ""),
            body_text=str(item.get("contents") or ""), community=str(item.get("feedlabel") or ""),
            author_id=str(item.get("author") or ""), published_at=item.get("date"),
            access_method=STEAM_ACCESS)
        result.threads += 1
        result.created_threads += int(created)
    result.completeness = "partial" if result.stopped else ("full" if result.threads else "empty")
    conn.execute("UPDATE sources SET result_count = ? WHERE id = ?", (result.threads, source_id))
    _mark_sources(conn, run_id, "steam", result)
    return result


# ---------------------------------------------------------------- YouTube

_YOUTUBE_REGION = {"en": ("en", "US"), "zh-CN": ("zh", "CN"), "zh-TW": ("zh", "TW")}


def collect_youtube(conn: sqlite3.Connection, run_id: int, game_id: int, *, api_key: str,
                    query_ids: list[int] | None = None, window_days: int | None = None,
                    max_videos: int = 10, max_threads_per_video: int = 50,
                    max_replies_per_thread: int = 100, fetch_replies: bool = True,
                    search_budget: int = 0, as_of: str | None = None,
                    fetch: JSONFetch | None = None,
                    video_ids: list[str] | None = None) -> CollectResult:
    """Collect comment threads and replies for videos found in two ways.

    ``window_days`` defaults to the run's registered window; ``as_of`` moves
    the window's end to that date for historical comparisons. ``video_ids``
    names the videos directly (found, for example, with the host's own web
    search) and costs no search quota. Otherwise stored queries are searched,
    and every ``search.list`` call is counted against the daily budget before
    it is sent; a spent budget stops the search loop, not the comment
    collection.
    """
    require_automated("youtube")
    result = CollectResult(platform="youtube", limits=[
        "YouTube 只取评论与回复，不取视频内容或字幕。",
        "评论没有语言字段，语言按视频的语言归类。",
    ])
    call = youtube.make_call(fetch or transport.fetch_json, api_key)
    window_days = _resolve_run_window(conn, run_id, window_days)
    start_ts, end_ts = _window(window_days, as_of)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    published_after = datetime.fromtimestamp(start_ts, timezone.utc).strftime(fmt) if start_ts else None
    published_before = datetime.fromtimestamp(end_ts, timezone.utc).strftime(fmt) if end_ts else None

    videos: list[dict[str, Any]] = []
    seen: set[str] = set()
    if video_ids:
        for value in video_ids:
            video_id = youtube.parse_video_id(value)
            if video_id not in seen and len(videos) < max_videos:
                seen.add(video_id)
                videos.append({"video_id": video_id})
    else:
        videos, stopped = _search_videos(
            conn, call, run_id, game_id, query_ids or [], published_after, published_before,
            max_videos, search_budget, result)
        result.stopped = stopped
    if videos:
        source_id = repo.add_source(
            conn, run_id, "youtube", "video", game_id=game_id,
            external_ref=",".join(v["video_id"] for v in videos),
            access_method=f"{YOUTUBE_ACCESS} videos.list + commentThreads.list + comments.list",
            access_limit=YOUTUBE_LIMIT)
        _collect_video_comments(conn, call, result, run_id, source_id, videos,
                                max_threads_per_video, max_replies_per_thread, fetch_replies)
        conn.execute("UPDATE sources SET result_count = ? WHERE id = ?", (result.threads, source_id))
    if result.stopped:
        result.completeness = "partial"
    elif result.comments == 0:
        result.completeness = "empty" if not result.threads else "partial"
    _mark_sources(conn, run_id, "youtube", result)
    return result


def _search_videos(conn: sqlite3.Connection, call: youtube.Call, run_id: int, game_id: int,
                   query_ids: list[int], published_after: str | None, published_before: str | None,
                   max_videos: int, search_budget: int,
                   result: CollectResult) -> tuple[list[dict[str, Any]], str]:
    """Run the stored search queries within the daily budget; returns videos and a stop reason."""
    if not query_ids:
        query_ids = [int(r["id"]) for r in conn.execute(
            "SELECT id FROM search_queries WHERE run_id = ? AND game_id = ? AND intent = 'youtube' "
            "ORDER BY id", (run_id, game_id))]
    videos: list[dict[str, Any]] = []
    seen: set[str] = set()
    for query_id in query_ids:
        if len(videos) >= max_videos:
            break
        query = conn.execute("SELECT * FROM search_queries WHERE id = ?", (query_id,)).fetchone()
        if not query or int(query["run_id"]) != run_id:
            raise repo.RepositoryError(f"搜索词 {query_id} 不属于本次研究任务")
        if repo.api_usage_today(conn, "youtube.search") >= search_budget:
            return videos, "今天的 YouTube 搜索预算已用完，剩余搜索词未执行。"
        relevance_language, region_code = _YOUTUBE_REGION.get(query["language"], (None, None))
        repo.record_api_usage(conn, "youtube.search")
        result.requests += 1
        try:
            page = youtube.search_videos(
                call, query["text"], published_after=published_after,
                published_before=published_before, relevance_language=relevance_language,
                region_code=region_code)
        except youtube.QuotaExceeded as exc:
            return videos, str(exc)
        except youtube.YouTubeError as exc:
            result.limits.append(f"搜索词 {query_id} 执行失败：{exc}")
            continue
        repo.add_source(
            conn, run_id, "youtube", "search", game_id=game_id, query_id=query_id,
            access_method=f"{YOUTUBE_ACCESS} search.list", access_limit=YOUTUBE_LIMIT,
            result_count=page["total_results"], completeness="full", notes=query["text"])
        for video in page["videos"]:
            if video["video_id"] not in seen and len(videos) < max_videos:
                seen.add(video["video_id"])
                videos.append(video)
    return videos, ""


def _collect_video_comments(conn: sqlite3.Connection, call: youtube.Call, result: CollectResult,
                            run_id: int, source_id: int, videos: list[dict[str, Any]],
                            max_threads: int, max_replies: int, fetch_replies: bool) -> None:
    stop = ""  # a comment-collection failure; kept apart from a search stop
    result.requests += 1
    try:
        details = youtube.video_details(call, [v["video_id"] for v in videos])
    except youtube.YouTubeError as exc:
        result.stopped = _join(result.stopped, f"读取视频信息失败：{exc}")
        return
    for video in videos:
        video_id = video["video_id"]
        info = details.get(video_id) or video
        counted: set[str] = set()  # one count per distinct comment on this video
        thread_id, created = repo.upsert_thread(
            conn, run_id=run_id, source_id=source_id, platform_key="youtube", kind="video",
            external_id=video_id, url=youtube.video_url(video_id),
            title=info.get("title") or video.get("title", ""),
            body_text=info.get("description", ""), community=info.get("channel_title") or video.get("channel_title", ""),
            author_id=info.get("channel_id") or video.get("channel_id"),
            published_at=info.get("published_at") or video.get("published_at"),
            language=normalize_content_language(info.get("language", "")),
            stats=info.get("stats") or {}, access_method=YOUTUBE_ACCESS)
        result.threads += 1
        result.created_threads += int(created)
        collected = 0
        page_token: str | None = None
        while collected < max_threads and not stop:
            result.requests += 1
            try:
                page = youtube.comment_threads(call, video_id, page_token=page_token)
            except youtube.CommentsDisabled:
                result.limits.append(f"视频 {video_id} 关闭了评论。")
                break
            except youtube.YouTubeError as exc:
                stop = f"读取评论中断：{exc}"
                break
            for entry in page["threads"]:
                if collected >= max_threads:
                    break
                collected += 1
                top = entry["top"]
                _store_comment(conn, result, thread_id, video_id, top, parent="", counted=counted)
                replies = list(entry["replies"])
                if fetch_replies and entry["total_reply_count"] > len(replies):
                    token: str | None = None
                    while len(replies) < min(entry["total_reply_count"], max_replies):
                        result.requests += 1
                        try:
                            more = youtube.comment_replies(call, top["comment_id"], page_token=token)
                        except youtube.YouTubeError as exc:
                            result.limits.append(f"读取回复中断：{exc}")
                            break
                        replies.extend(more["replies"])
                        if not more["next_page_token"]:
                            break
                        token = more["next_page_token"]
                for reply in replies:
                    _store_comment(conn, result, thread_id, video_id, reply,
                                   parent=top["comment_id"], counted=counted)
            repo.link_replies(conn, thread_id)
            if stop or not page["next_page_token"]:
                break
            page_token = page["next_page_token"]
        if stop:
            break
    result.stopped = _join(result.stopped, stop)


def _join(*reasons: str) -> str:
    """Join the reasons collection ended early, without duplicates."""
    seen: list[str] = []
    for reason in reasons:
        if reason and reason not in seen:
            seen.append(reason)
    return "；".join(seen)


def _store_comment(conn: sqlite3.Connection, result: CollectResult, thread_id: int, video_id: str,
                   comment: dict[str, Any], *, parent: str, counted: set[str]) -> None:
    if not comment["comment_id"]:
        return
    stats = {"updated_at": comment["updated_at"]} if comment.get("updated_at") else {}
    _id, created = repo.upsert_comment(
        conn, thread_id=thread_id, platform_key="youtube", external_id=comment["comment_id"],
        body_text=comment["text"], parent_external_id=parent,
        url=youtube.comment_url(video_id, comment["comment_id"]),
        author_id=comment.get("author_id") or None, published_at=comment.get("published_at"),
        like_count=comment.get("like_count"), stats=stats)
    if comment["comment_id"] not in counted:
        counted.add(comment["comment_id"])
        result.comments += 1
    result.created_comments += int(created)


# ---------------------------------------------------------------- 其乐

def collect_keylol(conn: sqlite3.Connection, run_id: int, game_id: int, *, board_ids: list[int],
                   enabled: bool, title_filter: list[str] | None = None, pages_per_board: int = 1,
                   max_threads: int = 5, client: keylol.KeylolClient | None = None) -> CollectResult:
    """Read public board pages, keep threads whose title matches, read each thread.

    Reading stops at the first challenge, verification page or block. A thread
    the site gates behind a login is stored with its title only.
    """
    require_opt_in("keylol", enabled)
    client = client or keylol.KeylolClient()
    result = CollectResult(platform="keylol", limits=[
        "只读取游客可见的版块页与帖子页，要求登录的历史帖不采集。",
        "其乐当前主题的楼层回复由页面脚本加载，游客的静态页面只有楼主层；"
        "robots.txt 禁止其加载接口，回复不采集。",
    ])
    needles = [n.strip().lower() for n in (title_filter or []) if n.strip()]
    source_id = repo.add_source(
        conn, run_id, "keylol", "board", game_id=game_id,
        external_ref=",".join(str(board) for board in board_ids),
        access_method=KEYLOL_ACCESS, access_limit="低频请求；遵守 robots.txt；遇到验证或封锁即停",
        notes="title_filter=" + ",".join(needles))
    picked: list[dict[str, Any]] = []
    try:
        for board in board_ids:
            for page in range(1, max(1, int(pages_per_board)) + 1):
                for thread in client.board_threads(board, page):
                    if needles and not any(needle in thread["title"].lower() for needle in needles):
                        continue
                    if all(kept["tid"] != thread["tid"] for kept in picked):
                        picked.append(thread)
    except keylol.KeylolError as exc:
        result.stopped = str(exc)
    gated = 0
    missing = 0
    for thread in picked[:max(0, int(max_threads))]:
        if result.stopped:
            break
        try:
            detail = client.thread_posts(thread["tid"])
        except keylol.KeylolError as exc:
            result.stopped = str(exc)
            break
        if not detail["posts"] and not detail["gated"]:
            missing += 1  # deleted, or not readable by a guest: nothing to keep
            continue
        first_post = detail["posts"][0]["text"] if detail["posts"] else ""
        gated += int(detail["gated"])
        thread_id, created = repo.upsert_thread(
            conn, run_id=run_id, source_id=source_id, platform_key="keylol", kind="thread",
            external_id=str(thread["tid"]), url=thread["url"],
            title=detail["title"] or thread["title"], body_text=first_post,
            community=f"其乐版块 {thread['fid']}", author_id=None,
            published_at=thread.get("published_at"), access_method=KEYLOL_ACCESS,
            language="zh-CN")  # the forum's content language, per the phase-1 audit
        result.threads += 1
        result.created_threads += int(created)
        for post in detail["posts"][1:]:
            _id, made = repo.upsert_comment(
                conn, thread_id=thread_id, platform_key="keylol", external_id=str(post["pid"]),
                body_text=post["text"],
                url=keylol.POST_URL.format(tid=thread["tid"], pid=post["pid"]),
                author_display=post["author"], published_at=post.get("published_at"),
                language="zh-CN")
            result.comments += 1
            result.created_comments += int(made)
    result.requests = client.requests
    if gated:
        result.limits.append(f"{gated} 个帖子要求登录后才能阅读，只保留了标题。")
    if missing:
        result.limits.append(f"{missing} 个帖子已不存在或游客无法阅读，未收录。")
    if result.stopped or gated or missing:
        result.completeness = "partial"
    elif not result.threads:
        result.completeness = "empty"
    conn.execute("UPDATE sources SET result_count = ?, completeness = ? WHERE id = ?",
                 (result.threads, result.completeness, source_id))
    conn.commit()
    return result


# ---------------------------------------------------------------- Reddit 存档

def collect_reddit_archive(conn: sqlite3.Connection, run_id: int, game_id: int, *,
                           subreddits: list[str], enabled: bool,
                           title_filter: list[str] | None = None, max_posts: int = 25,
                           window_days: int | None = None, comments_per_post: int = 100,
                           after: str | None = None, before: str | None = None,
                           client: reddit_archive.ArchiveClient | None = None) -> CollectResult:
    """Reddit discussions read through the Arctic Shift archive (opt-in).

    Posts are searched per subreddit inside the window — the run's window by
    default, or explicit ``after``/``before`` ISO dates for historical
    slices — ranked by ingest-time score client-side (the archive has no
    hot/top lanes and freezes scores, so the last few days read as 1-point
    stubs), and each kept post's comment tree is read. Every attempt spends
    the run's request budget; a second rate-limit refusal ends the
    collection, keeping what is already stored.
    """
    require_opt_in("reddit", enabled)
    subreddits = [s.strip() for s in subreddits if s.strip()]
    if not subreddits:
        raise repo.RepositoryError("至少需要一个版块名（例如 StardewValley）")
    window_days = _resolve_run_window(conn, run_id, window_days)
    cli = client or reddit_archive.ArchiveClient()
    result = CollectResult(platform="reddit", limits=[
        "分数是存档入库时的快照：最近 2-3 天的帖子会显示为 1 分占位值，排序因此偏向较早的高分帖。",
        "评论树的读取上限为每帖 100 条；超过部分不入库。",
        "原文以英文等社区语言保存，Reddit 不标注语言，证据的语言字段为空。",
    ])
    if after or before:
        window_after, window_before = (after or None), (before or None)
    else:
        window_after, window_before = _archive_window(window_days)
    needles = [n.strip().lower() for n in (title_filter or []) if n.strip()]
    source_id = repo.add_source(
        conn, run_id, "reddit", "archive_search", game_id=game_id,
        external_ref=",".join(subreddits),
        url=f"https://www.reddit.com/r/{subreddits[0]}/",
        access_method=f"{ARCHIVE_ACCESS} posts/search + comments/tree",
        access_limit=ARCHIVE_LIMIT,
        notes=(f"subreddits={','.join(subreddits)}; window={window_after or '不限'}..{window_before or '今天'}; "
               f"title_filter={','.join(needles) if needles else '无'}"))
    picked: list[dict[str, Any]] = []
    try:
        for subreddit in subreddits:
            if len(picked) >= max(0, int(max_posts)):
                break
            for row in cli.search_posts(subreddit=subreddit, after=window_after,
                                        before=window_before,
                                        limit=reddit_archive.SEARCH_PAGE):
                if len(picked) >= int(max_posts):
                    break
                post = reddit_archive.normalize_post(row)
                if not post["external_id"]:
                    continue
                if needles and not any(needle in post["title"].lower() for needle in needles):
                    continue
                if all(p["post"]["external_id"] != post["external_id"] for p in picked):
                    picked.append({"post": post,
                                   "subreddit": str(row.get("subreddit") or subreddit)})
    except reddit_archive.ArchiveThrottled as exc:
        result.stopped = str(exc)
    except reddit_archive.ArchiveError as exc:
        result.stopped = str(exc)
    picked.sort(key=lambda p: int(p["post"]["stats"].get("score") or 0), reverse=True)
    for entry in picked:
        if result.stopped:
            result.limits.append(f"帖子「{entry['post']['title'][:40]}」未采集：提前结束。")
            continue
        post = entry["post"]
        # The post is stored before its comments are read: if the archive
        # throttles mid-run, the posts already found stay in the store.
        thread_id, created = repo.upsert_thread(
            conn, run_id=run_id, source_id=source_id, platform_key="reddit", kind="thread",
            community=f"r/{entry['subreddit']}", access_method=ARCHIVE_ACCESS, **post)
        result.threads += 1
        result.created_threads += int(created)
        try:
            rows = cli.comment_tree(post["external_id"], limit=comments_per_post)
        except (reddit_archive.ArchiveThrottled, reddit_archive.ArchiveError) as exc:
            result.stopped = str(exc)
            result.limits.append(f"帖子「{post['title'][:40]}」的评论未采集。")
            break
        for row in rows:
            comment = reddit_archive.normalize_comment(row)
            if not comment["external_id"] or not comment["body_text"]:
                continue
            _id, made = repo.upsert_comment(
                conn, thread_id=thread_id, platform_key="reddit", **comment)
            result.comments += 1
            result.created_comments += int(made)
        repo.link_replies(conn, thread_id)
    result.requests = cli.requests
    if result.stopped:
        result.completeness = "partial"
    elif not result.threads:
        result.completeness = "empty"
    conn.execute("UPDATE sources SET result_count = ?, completeness = ? WHERE id = ?",
                 (result.threads, result.completeness, source_id))
    conn.commit()
    return result
