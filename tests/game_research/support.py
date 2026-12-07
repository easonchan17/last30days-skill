"""Dummy platform payloads and a fake transport for the game-research tests.

Every value here is invented: no real post, comment, user name or identifier
appears anywhere in the test suite.
"""

from __future__ import annotations

import json
from typing import Any, Callable

STEAM_APPID = 413150  # any number would do; the tests never contact Steam
DUMMY_KEY = "dummy-youtube-key-0000000000000000000000"


class FakeFetch:
    """Stands in for ``transport.fetch_json``: routes by URL and records every call."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self._routes: list[tuple[str, Callable[..., Any]]] = []

    def route(self, marker: str, handler: Callable[..., Any] | dict[str, Any]) -> "FakeFetch":
        self._routes.append((marker, handler if callable(handler) else _returns(handler)))
        return self

    def __call__(self, url: str, **kwargs: Any) -> dict[str, Any]:
        self.calls.append({"url": url, "params": dict(kwargs.get("params") or {}),
                           "headers": dict(kwargs.get("headers") or {})})
        # The most recently registered matching route wins, so a test can
        # override one endpoint of a shared setup.
        for marker, handler in reversed(self._routes):
            if marker in url:
                return handler(url, kwargs)
        raise AssertionError(f"unexpected request: {url}")

    def urls(self) -> list[str]:
        return [call["url"] for call in self.calls]

    def header_names(self) -> set[str]:
        return {name.lower() for call in self.calls for name in call["headers"]}


def _returns(value: dict[str, Any]) -> Callable[..., dict[str, Any]]:
    def handler(_url: str, _kwargs: dict[str, Any]) -> dict[str, Any]:
        return json.loads(json.dumps(value))

    return handler


def raising(exc: BaseException) -> Callable[..., dict[str, Any]]:
    """A route handler that raises; also usable where any signature is expected."""
    def handler(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        raise exc

    return handler


def _params(kwargs: dict[str, Any]) -> dict[str, Any]:
    return dict(kwargs.get("params") or {})


# ---------------------------------------------------------------- Steam

def steam_review(rid: str = "100", *, steamid: str = "76500000000000001",
                 lang: str = "schinese", ts: int = 1796000000,
                 text: str = " 这是一条用于测试的假评价。", voted_up: bool = True,
                 likes: int = 3) -> dict[str, Any]:
    return {
        "recommendationid": rid,
        "author": {"steamid": steamid, "num_reviews": 2, "playtime_forever": 600,
                   "playtime_at_review": 240, "last_played": ts},
        "language": lang, "review": text, "timestamp_created": ts, "timestamp_updated": ts,
        "voted_up": voted_up, "votes_up": likes, "votes_funny": 0, "weighted_vote_score": "0.5",
        "comment_count": 0, "steam_purchase": True, "received_for_free": False,
        "written_during_early_access": False, "primarily_steam_deck": False, "refunded": False,
    }


def steam_page(reviews: list[dict[str, Any]], *, cursor: str = "cur-next",
               total: int | None = None) -> dict[str, Any]:
    return {"response": {
        "reviews": reviews, "cursor": cursor, "total_matching": total if total is not None else len(reviews),
        "day_range_used": 30, "query_summary": {"num_reviews": len(reviews), "total_reviews": 900}}}


def steam_input_json(url: str, kwargs: dict[str, Any]) -> dict[str, Any]:
    """The decoded ``input_json`` payload the Steam client sent."""
    return json.loads(_params(kwargs)["input_json"])


def steam_pages_by_language(pages_by_language: dict[str, list[dict[str, Any]]]) -> Callable[..., dict[str, Any]]:
    """A GetAppReviews handler that serves a separate page queue per language.

    The collector requests one language at a time; the language list travels
    inside the ``input_json`` parameter, and the handler reads it back out so
    each language pages through its own queue (an exhausted queue answers
    with an empty page, like Steam's exhausted cursor does).
    """
    queues = {language: list(pages) for language, pages in pages_by_language.items()}

    def handler(url: str, kwargs: dict[str, Any]) -> dict[str, Any]:
        requested = steam_input_json(url, kwargs).get("languages") or [""]
        queue = queues.get(requested[0], [])
        return queue.pop(0) if queue else steam_page([], cursor="")

    return handler


# ---------------------------------------------------------------- YouTube

def yt_comment(cid: str, text: str, *, parent: str | None = None, like: int = 0,
               channel: str = "UCfake0001", video: str = "vid001") -> dict[str, Any]:
    snippet: dict[str, Any] = {
        "textDisplay": text, "textOriginal": text, "authorDisplayName": "Dummy Name",
        "authorChannelId": {"value": channel}, "likeCount": like,
        "publishedAt": "2026-11-02T10:00:00Z", "updatedAt": "2026-11-03T10:00:00Z", "videoId": video,
    }
    if parent:
        snippet["parentId"] = parent
    return {"kind": "youtube#comment", "id": cid, "snippet": snippet}


def yt_thread(top: dict[str, Any], replies: tuple[dict[str, Any], ...] = (),
              total: int | None = None) -> dict[str, Any]:
    return {"kind": "youtube#commentThread", "id": top["id"], "snippet": {
        "topLevelComment": top, "totalReplyCount": len(replies) if total is None else total,
        "isPublic": True}, "replies": {"comments": list(replies)}}


def yt_search(video_ids: list[str], *, total: int = 25, next_token: str | None = None) -> dict[str, Any]:
    data: dict[str, Any] = {
        "kind": "youtube#searchListResponse",
        "items": [{"kind": "youtube#searchResult", "id": {"kind": "youtube#video", "videoId": vid},
                   "snippet": {"title": f"Dummy video {vid}", "description": " Dummy description ",
                               "publishedAt": "2026-11-01T00:00:00Z", "channelId": "UCfake0001",
                               "channelTitle": "Dummy Channel"}} for vid in video_ids],
        "pageInfo": {"totalResults": total, "resultsPerPage": 50},
    }
    if next_token:
        data["nextPageToken"] = next_token
    return data


def yt_videos(video_ids: list[str], *, language: str = "zh-Hans") -> dict[str, Any]:
    return {"kind": "youtube#videoListResponse", "items": [
        {"kind": "youtube#video", "id": vid,
         "snippet": {"title": f"Dummy video {vid}", "description": " Dummy description ",
                     "publishedAt": "2026-11-01T00:00:00Z", "channelId": "UCfake0001",
                     "channelTitle": "Dummy Channel", "defaultAudioLanguage": language},
         "statistics": {"viewCount": "1000", "likeCount": "10", "commentCount": "3", "favoriteCount": "0"},
         "contentDetails": {"duration": "PT10M"}}
        for vid in video_ids]}


def yt_threads_page(threads: list[dict[str, Any]], *, next_token: str | None = None) -> dict[str, Any]:
    data: dict[str, Any] = {"kind": "youtube#commentThreadListResponse", "items": threads}
    if next_token:
        data["nextPageToken"] = next_token
    return data


def yt_comments_page(comments: list[dict[str, Any]]) -> dict[str, Any]:
    return {"kind": "youtube#commentListResponse", "items": comments}


def yt_threads_for_first_video(url: str, kwargs: dict[str, Any]) -> dict[str, Any]:
    """A commentThreads page: ``vid001`` carries the threads, any other video has none.

    One top-level comment with a single inline reply (so no extra reply request),
    and a second top-level comment without replies.
    """
    if (kwargs.get("params") or {}).get("videoId") == "vid001":
        return yt_threads_page([
            yt_thread(yt_comment("t1", " Top comment ", like=5),
                      (yt_comment("r1", " Reply one ", parent="t1", channel="UCfake0002"),), total=1),
            yt_thread(yt_comment("t2", " Second top "), (), total=0)])
    return yt_threads_page([])


# ---------------------------------------------------------------- 其乐

KEYLOL_ROBOTS = (
    "# for all robots\n"
    "User-agent: *\n"
    "Disallow: /api/\n"
    "Disallow: /search.php\n"
    "Disallow: /api.php\n"
    "Disallow: mod=redirect\n"
    "\n"
    "Sitemap: https://keylol.com/sitemap.xml\n"
)

KEYLOL_BOARD_PATH = "/f251-1"
KEYLOL_THREAD_PATH = "/t101-1-1"


def keylol_board_html(rows: list[tuple[int, str]]) -> str:
    """A board page listing ``(tid, title)`` rows in Discuz! layout."""
    body = []
    for tid, title in rows:
        body.append(
            f'<tbody id="normalthread_{tid}"><tr>'
            f'<td class="icn"><a href="t{tid}-1-1"><img src="static/image/common/folder_new.gif" /></a></td>'
            f'<th class="new"><em>[<a href="forum.php?mod=forumdisplay&amp;fid=251&amp;filter=typeid&amp;'
            f'typeid=303">综合讨论</a>]</em><a href="t{tid}-1-1" onclick="atarget(this)" class="s xst">'
            f'{title}</a></th>'
            f'<td class="num"><a href="t{tid}-1-1" class="xi2">{tid % 50}</a><em>{tid * 10}</em></td>'
            f'<td class="by by-author"><cite class="threadlist-reply-username">'
            f'<a class="threadlist-blue-text" href="home.php?mod=space&amp;uid={tid % 7}" c="1">Dummy Author</a>'
            f'</cite><em><span title="2026-11-20">3 天前</span></em></td>'
            f'<td class="by"><cite><a href="#">Dummy Replier</a></cite>'
            f'<em><a href="forum.php?mod=redirect&amp;tid={tid}&amp;goto=lastpost#lastpost">昨天&nbsp;12:00</a></em></td>'
            f'</tr></tbody>')
    return ('<html><head><meta charset="utf-8" /><title>Dummy board - 其乐</title></head><body>'
            '<table id="threadlisttableid">' + "".join(body) + '</table></body></html>')


def keylol_thread_html(*, gated: bool = False) -> str:
    posts = ""
    if not gated:
        posts = (
            '<tr><td class="pls" valign="top"><div class="authi">'
            '<a href="home.php?mod=space&amp;uid=1" class="xw1">Dummy Author</a></div></td>'
            '<td class="plc"><div class="pi"><strong><a href="t101-1-1" id="postnum501" onclick="x()">'
            '<em>楼主</em></a></strong><div class="pti"><div class="authi">'
            '<em id="authorposton501">发表于 <span title="2026-11-20 08:30:00">3&nbsp;天前</span></em>'
            '</div></div></div><div class="pct"><div class="pcb"><div class="t_fsz"><table><tr>'
            '<td class="t_f" id="postmessage_501">假帖子第一行<br />第二行 &amp; 转义字符</td>'
            '</tr></table></div></div></div></td></tr>'
            '<tr><td class="pls" valign="top"><div class="authi">'
            '<a href="home.php?mod=space&amp;uid=2" class="xw1">Dummy Replier</a></div></td>'
            '<td class="plc"><div class="pi"><strong><a href="t101-1-1" id="postnum502" onclick="x()">'
            '<em>沙发</em></a></strong><div class="pti"><div class="authi">'
            '<em id="authorposton502">发表于 <span title="2026-11-20 09:00:00">3&nbsp;天前</span></em>'
            '</div></div></div><div class="pct"><div class="pcb"><div class="t_fsz"><table><tr>'
            '<td class="t_f" id="postmessage_502"><div class="quote"><blockquote>假帖子第一行</blockquote></div>'
            '我也觉得好玩<script type="text/javascript">var a = 1;</script>'
            '<img src="static/image/smiley/dummy.gif" smilieid="1" /><img src="https://blob.example.invalid/a.jpg" />'
            '</td></tr></table></div></div></div></td></tr>')
    elif gated:
        # Observed on a real gated page (2026-12-07): the layout still carries
        # the post rows, but every body is the gate's placeholder, not content.
        posts = (
            '<tr><td class="pls" valign="top"><div class="authi">'
            '<a href="home.php?mod=space&amp;uid=1" class="xw1">Dummy Author</a></div></td>'
            '<td class="plc"><div class="pi"><strong><a href="t101-1-1" id="postnum900" onclick="x()">'
            '<em>楼主</em></a></strong><div class="pti"><div class="authi">'
            '<em id="authorposton900">发表于 <span title="2024-01-05 10:00:00">很久以前</span></em>'
            '</div></div></div><div class="pct"><div class="pcb"><div class="t_fsz"><table><tr>'
            '<td class="t_f" id="postmessage_900">[图片]<br /><br />浏览此历史内容请先登录和绑定Steam账号</td>'
            '</tr></table></div></div></div></td></tr>')
    marker = "浏览此历史内容请先登录和绑定Steam账号" if gated else ""
    # The subject anchor as observed on a live page (2026-12-07): an <a>, not a <span>.
    return ('<html><head><meta charset="utf-8" /><title>假帖子标题 - 其乐</title></head><body>'
            '<h1 class="ts"><a id="thread_subject" href="t101-1-1" title="假帖子标题">假帖子标题</a></h1>'
            f'<div class="alert_info">{marker}</div><table>' + posts + '</table>'
            '<div id="postlistreply"></div></body></html>')


# ---------------------------------------------------------------- research design

def seed(conn) -> dict[str, int]:
    """A category, one game with a Steam AppID, and a 90-day research run."""
    from game_research import repository as repo

    category = repo.add_category(conn, key="farming_life_sim", name_zh="农场生活模拟",
                                 definition="测试用的类型定义", core_traits=["种植", "季节"],
                                 boundaries="不含纯战斗", adjacent_genres=["生存建造"],
                                 cross_genres=["社区经营"], classification_basis="核心循环是种植与收获")
    game = repo.add_game(conn, category_key="farming_life_sim", name_official="Dummy Farm Game",
                         aliases=["DummyFarm"], abbreviations=["DFG"],
                         localized={"zh-CN": "假农场", "zh-TW": "假農場"}, slang=["种田游戏"],
                         steam_appid=STEAM_APPID, selection_reason="测试用的入选理由")
    run = repo.start_run(conn, title="测试研究", category_key="farming_life_sim",
                         window_days=90, game_ids=[game])
    return {"category": category, "game": game, "run": run}
