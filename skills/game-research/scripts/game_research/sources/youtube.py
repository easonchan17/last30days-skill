"""YouTube Data API v3: search, video details, comment threads and replies.

The API key travels only in the ``X-goog-api-key`` header to Google and is
never put in a URL, a log line or the database. ``search.list`` is metered
against a daily budget because the default quota is 100 calls a day. Captions
are out of scope: downloading them needs edit rights on the video.
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable

from .. import config, transport

API_BASE = "https://www.googleapis.com/youtube/v3"
DAILY_SEARCH_QUOTA = 100  # "default daily limit of 100 per day" (quota cost page)

Call = Callable[..., dict[str, Any]]


class YouTubeError(RuntimeError):
    """The API refused or returned something unusable."""


class MissingApiKey(YouTubeError):
    """No API key is configured."""


class QuotaExceeded(YouTubeError):
    """The daily quota (or today's search budget) is spent."""


class CommentsDisabled(YouTubeError):
    """The video has its comments turned off."""


def _error_reason(body: str) -> str:
    """The API's ``error.errors[0].reason``, or "" when the body has no such object."""
    start = (body or "").find("{")
    if start < 0:
        return ""
    try:
        payload, _end = json.JSONDecoder().raw_decode(body[start:])
    except ValueError:
        return ""
    if not isinstance(payload, dict):
        return ""
    errors = (payload.get("error") or {}).get("errors") or []
    return str(errors[0].get("reason") or "") if errors and isinstance(errors[0], dict) else ""


def _map_error(exc: transport.FetchError, secrets: tuple[str, ...]) -> YouTubeError:
    reason = _error_reason(exc.body)
    message = config.redact(
        f"YouTube 接口调用失败（HTTP {exc.status}，reason={reason or '未知'}）", secrets)
    if reason == "quotaExceeded" or exc.status == 429:
        return QuotaExceeded(message + "：今日配额已用完，明天太平洋时间午夜重置。")
    if reason == "commentsDisabled":
        return CommentsDisabled(message + "：该视频关闭了评论。")
    return YouTubeError(message)


def make_call(fetch: Callable[..., dict[str, Any]], api_key: str) -> Call:
    """Bind an API key to the transport; returns ``call(resource, **params)``.

    The URL is ``{API_BASE}/{resource}`` — the Data API v3 paths are
    ``…/search``, ``…/videos``, ``…/commentThreads`` and ``…/comments``;
    ``/list`` is not part of the path (verified live 2026-12-07: ``/search/list``
    answered HTTP 404 while the parameter form works).
    """
    api_key = (api_key or "").strip()
    if not api_key:
        raise MissingApiKey(
            "缺少 YouTube API Key。请设置环境变量 GAME_RESEARCH_YOUTUBE_API_KEY，"
            "或把它写进 ~/.config/game-research/keys.env（权限 600）。"
        )

    def call(resource: str, **params: Any) -> dict[str, Any]:
        clean = {k: v for k, v in params.items() if v is not None and v != ""}
        try:
            return fetch(f"{API_BASE}/{resource}", params=clean,
                         headers={"X-goog-api-key": api_key})
        except transport.FetchError as exc:
            raise _map_error(exc, (api_key,)) from exc

    return call


def _int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def search_videos(call: Call, query: str, *, published_after: str | None = None,
                  published_before: str | None = None, order: str = "relevance",
                  relevance_language: str | None = None, region_code: str | None = None,
                  max_results: int = 50, page_token: str | None = None) -> dict[str, Any]:
    """Search public videos. Each call (including each extra page) costs one search."""
    if order not in ("date", "rating", "relevance", "title", "viewCount"):
        raise ValueError("order 只能是 date、rating、relevance、title 或 viewCount")
    data = call("search", part="snippet", type="video", q=query,
                maxResults=max(1, min(int(max_results), 50)), order=order,
                publishedAfter=published_after, publishedBefore=published_before,
                relevanceLanguage=relevance_language, regionCode=region_code,
                pageToken=page_token)
    videos = []
    for item in data.get("items") or []:
        video_id = str((item.get("id") or {}).get("videoId") or "")
        snippet = item.get("snippet") or {}
        if video_id:
            videos.append({
                "video_id": video_id,
                "title": str(snippet.get("title") or ""),
                "description": str(snippet.get("description") or ""),
                "published_at": snippet.get("publishedAt"),
                "channel_id": str(snippet.get("channelId") or ""),
                "channel_title": str(snippet.get("channelTitle") or ""),
            })
    page_info = data.get("pageInfo") or {}
    return {
        "videos": videos,
        "next_page_token": str(data.get("nextPageToken") or ""),
        "total_results": int(_int(page_info.get("totalResults")) or 0),
    }


def video_details(call: Call, video_ids: list[str]) -> dict[str, dict[str, Any]]:
    """Metadata and statistics for up to any number of videos (50 per request)."""
    ids = [v for v in dict.fromkeys(video_ids) if v]
    out: dict[str, dict[str, Any]] = {}
    for start in range(0, len(ids), 50):
        data = call("videos", part="snippet,statistics,contentDetails",
                    id=",".join(ids[start:start + 50]))
        for item in data.get("items") or []:
            video_id = str(item.get("id") or "")
            snippet = item.get("snippet") or {}
            statistics = item.get("statistics") or {}
            if not video_id:
                continue
            out[video_id] = {
                "video_id": video_id,
                "title": str(snippet.get("title") or ""),
                "description": str(snippet.get("description") or ""),
                "published_at": snippet.get("publishedAt"),
                "channel_id": str(snippet.get("channelId") or ""),
                "channel_title": str(snippet.get("channelTitle") or ""),
                "language": str(snippet.get("defaultAudioLanguage") or snippet.get("defaultLanguage") or ""),
                "stats": {
                    "view_count": _int(statistics.get("viewCount")),
                    "like_count": _int(statistics.get("likeCount")),
                    "comment_count": _int(statistics.get("commentCount")),
                    "favorite_count": _int(statistics.get("favoriteCount")),
                    "duration": str((item.get("contentDetails") or {}).get("duration") or ""),
                },
            }
    return out


def _comment(item: dict[str, Any]) -> dict[str, Any]:
    snippet = item.get("snippet") or {}
    channel = snippet.get("authorChannelId") or {}
    return {
        "comment_id": str(item.get("id") or ""),
        "text": str(snippet.get("textOriginal") or snippet.get("textDisplay") or ""),
        "author_id": str(channel.get("value") or ""),
        "author_display": str(snippet.get("authorDisplayName") or ""),
        "published_at": snippet.get("publishedAt"),
        "updated_at": snippet.get("updatedAt"),
        "like_count": _int(snippet.get("likeCount")),
    }


def comment_threads(call: Call, video_id: str, *, order: str = "relevance",
                    max_results: int = 100, page_token: str | None = None) -> dict[str, Any]:
    """Top-level comment threads of a video; each carries up to a few replies."""
    if order not in ("time", "relevance"):
        raise ValueError("order 只能是 time 或 relevance")
    data = call("commentThreads", part="snippet,replies", videoId=video_id,
                order=order, maxResults=max(1, min(int(max_results), 100)),
                textFormat="plainText", pageToken=page_token)
    threads = []
    for item in data.get("items") or []:
        snippet = item.get("snippet") or {}
        top = _comment(snippet.get("topLevelComment") or {})
        if not top["comment_id"]:
            continue
        replies = [_comment(reply) for reply in ((item.get("replies") or {}).get("comments") or [])]
        threads.append({
            "top": top,
            "replies": [r for r in replies if r["comment_id"]],
            "total_reply_count": int(_int(snippet.get("totalReplyCount")) or 0),
        })
    return {"threads": threads, "next_page_token": str(data.get("nextPageToken") or "")}


def comment_replies(call: Call, parent_id: str, *, max_results: int = 100,
                    page_token: str | None = None) -> dict[str, Any]:
    """All replies under one top-level comment."""
    data = call("comments", part="snippet", parentId=parent_id,
                maxResults=max(1, min(int(max_results), 100)), textFormat="plainText",
                pageToken=page_token)
    replies = [_comment(item) for item in data.get("items") or []]
    return {"replies": [r for r in replies if r["comment_id"]],
            "next_page_token": str(data.get("nextPageToken") or "")}


_VIDEO_URL = re.compile(
    r"(?:youtu\.be/|youtube\.com/(?:watch\?(?:[^#&]*&)*v=|shorts/|live/))([A-Za-z0-9_-]{5,64})")


def parse_video_id(value: str) -> str:
    """Accept a video id or a youtube.com / youtu.be URL; refuse anything else.

    Real ids are 11 characters; the wider range only keeps the check from
    depending on that detail.
    """
    text = str(value or "").strip()
    if re.fullmatch(r"[A-Za-z0-9_-]{5,64}", text):
        return text
    match = _VIDEO_URL.search(text)
    if match:
        return match.group(1)
    raise ValueError(f"无法识别的视频编号或链接：{value!r}")


def video_url(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"


def comment_url(video_id: str, comment_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}&lc={comment_id}"
