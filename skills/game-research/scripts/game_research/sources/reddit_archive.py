"""Reddit discussions through the Arctic Shift public archive.

Opt-in only (``GAME_RESEARCH_ENABLE_REDDIT_ARCHIVE=1``). The tool never
contacts Reddit itself: posts and comment trees are read from the volunteer
archive at arctic-shift.photon-reddit.com, whose search accepts an ISO-date
window and whose index trails Reddit by roughly nothing (newest post observed
indexed the same day, 2026-12-07).

What the archive cannot do shapes this client:

- There are no sort lanes (only ``asc``/``desc`` by time), so "top posts of
  the window" is approximated by fetching the window slice and ranking
  client-side.
- Scores are frozen at ingest time: posts from the last ~2-3 days read as
  1-point stubs (upstream engine's observation, kept here as a caveat that is
  reported, not worked around).
- Rate limiting is aggressive: a second request within seconds answers HTTP
  422 with body ``{"error": "Timeout. Maybe slow down a bit"}``. Requests are
  therefore spaced ten seconds apart, one 422 costs a 30-second pause and a
  single retry, and a second 422 ends the run.
- Comment full-text search exists but its parameters are unverified; v1
  searches posts and reads each post's comment tree instead.

Each stored item keeps the permalink to the original Reddit page, so the
evidence still points at the real discussion; the access method on every
record says the text came through the archive.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable

from .. import transport

API_BASE = "https://arctic-shift.photon-reddit.com/api"
SEARCH_URL = f"{API_BASE}/posts/search"
TREE_URL = f"{API_BASE}/comments/tree"

POST_FIELDS = "id,subreddit,title,selftext,score,num_comments,created_utc,author"

REQUEST_SPACING_SECONDS = 10.0
BACKOFF_SECONDS = 30.0
MAX_REQUESTS_PER_RUN = 25
SEARCH_PAGE = 100

JSONFetch = Callable[..., dict[str, Any]]
Sleep = Callable[[float], None]


class ArchiveError(RuntimeError):
    """The archive answered something the client does not use."""


class ArchiveThrottled(ArchiveError):
    """The archive's rate limit was met twice; collection stops."""


def _iso(ts: Any) -> str | None:
    """Unix seconds -> ``YYYY-MM-DDTHH:MM:SSZ``; None for anything unusable."""
    try:
        return datetime.fromtimestamp(float(ts), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def post_permalink(post_id: str) -> str:
    return f"https://www.reddit.com/comments/{post_id}/"


def comment_permalink(link_id: str, comment_id: str) -> str:
    return f"https://www.reddit.com/comments/{link_id}/_/{comment_id}/"


class ArchiveClient:
    """Paced reader; one instance per collection run.

    Every attempt — refused, throttled or failed — spends the run's request
    budget, like the 其乐 client. The first request waits ``min_interval``
    before it is sent (a cold start: a previous process's last request may
    still be inside the archive's rate window; in-process spacing is the
    transport limiter's job). A 422 (or an ``error`` body saying the archive
    is busy) costs one 30-second pause and one retry; the second refusal ends
    the run instead of hammering a volunteer service.
    """

    def __init__(self, *, fetch: JSONFetch | None = None,
                 sleep: Sleep | None = None,
                 min_interval: float = REQUEST_SPACING_SECONDS,
                 max_requests: int = MAX_REQUESTS_PER_RUN) -> None:
        self.fetch = fetch or transport.fetch_json
        self.sleep = sleep or _default_sleep
        self.min_interval = float(min_interval)
        self.max_requests = int(max_requests)
        self.requests = 0
        self._first_request = True

    def _get(self, url: str, params: dict[str, Any]) -> dict[str, Any]:
        if self.requests >= self.max_requests:
            raise ArchiveError(f"已达到本次运行的请求上限（{self.max_requests} 次），已停止。")
        if self._first_request and self.min_interval > 0:
            self.sleep(self.min_interval)
        self._first_request = False
        self.requests += 1
        for attempt in (1, 2):
            if attempt == 2:
                self.sleep(BACKOFF_SECONDS)
                if self.requests >= self.max_requests:
                    raise ArchiveError(
                        f"已达到本次运行的请求上限（{self.max_requests} 次），已停止。")
                self.requests += 1
            try:
                data = self.fetch(url, params=params)
            except transport.FetchError as exc:
                if getattr(exc, "status", None) == 422:
                    continue  # back off once, then ask again
                raise ArchiveError(f"存档请求失败：{exc}") from exc
            if isinstance(data, dict) and data.get("error"):
                text = str(data["error"])
                if "slow down" in text.lower() or "timeout" in text.lower():
                    continue  # same deal: one pause, one retry
                raise ArchiveError(f"存档返回错误：{text}")
            return data
        raise ArchiveThrottled(
            "Arctic Shift 限速（HTTP 422 / Timeout），退避重试后仍被拒，本轮已停止。")

    def search_posts(self, *, subreddit: str, after: str | None = None,
                     before: str | None = None, limit: int = SEARCH_PAGE) -> list[dict[str, Any]]:
        """Posts of one subreddit inside an ISO-date window, newest first.

        A ``before`` of today is dropped: the archive's ingest makes the
        newest days read as stubs and an open-ended ``before`` can return
        nothing at all (upstream engine's observation). Trimming to the
        window happens client-side.
        """
        params: dict[str, Any] = {
            "subreddit": subreddit, "limit": max(1, min(int(limit), SEARCH_PAGE)),
            "sort": "desc", "fields": POST_FIELDS,
        }
        if after:
            params["after"] = after
        if before and before != datetime.now(timezone.utc).date().isoformat():
            params["before"] = before
        data = self._get(SEARCH_URL, params)
        rows = data.get("data") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            raise ArchiveError("存档搜索返回了无法识别的结构")
        return [row for row in rows if isinstance(row, dict) and row.get("id")]

    def comment_tree(self, link_id: str, *, limit: int = 100) -> list[dict[str, Any]]:
        """The comment rows of one post, flattened; the store rebuilds the tree.

        The endpoint wants the Reddit-shaped id (``t3_`` prefix) and answers
        with a nested tree (each comment under ``kind: "t1"`` with replies
        nested below); flattening keeps parents before their replies so the
        store can link every reply to a parent it has already seen.
        """
        params = {"link_id": f"t3_{str(link_id).removeprefix('t3_')}",
                  "limit": max(1, min(int(limit), 500))}
        data = self._get(TREE_URL, params)
        nodes = data.get("data") if isinstance(data, dict) else None
        if not isinstance(nodes, list):
            raise ArchiveError("存档评论树返回了无法识别的结构")
        return _flatten_tree(nodes)


def _flatten_tree(nodes: Any) -> list[dict[str, Any]]:
    """Every comment of a Reddit-shaped nested tree, parents before replies."""
    rows: list[dict[str, Any]] = []
    stack = list(reversed(nodes)) if isinstance(nodes, list) else []
    while stack:
        node = stack.pop()
        if not isinstance(node, dict) or node.get("kind") != "t1":
            continue
        data = node.get("data")
        if not isinstance(data, dict) or not data.get("id"):
            continue
        rows.append(data)
        replies = data.get("replies")
        children = (replies.get("data") or {}).get("children") if isinstance(replies, dict) else None
        if isinstance(children, list) and children:
            stack.extend(reversed(children))
    return rows


def _default_sleep(seconds: float) -> None:
    import time
    time.sleep(seconds)


def normalize_post(row: dict[str, Any]) -> dict[str, Any]:
    """Map one archive post onto the keyword arguments of ``repository.upsert_thread``.

    The username is the author's public display name, stored like YouTube's
    ``authorDisplayName``; the stable identifier is hashed into ``author_key``
    by the store, never kept raw.
    """
    post_id = str(row.get("id") or "").removeprefix("t3_")
    stats = {key: row[key] for key in ("score", "num_comments") if row.get(key) is not None}
    author = str(row.get("author") or "")
    return {
        "external_id": post_id,
        "url": post_permalink(post_id),
        "title": str(row.get("title") or ""),
        "body_text": str(row.get("selftext") or ""),
        "author_id": author or None,
        "author_display": "" if author in ("", "[deleted]") else author,
        "published_at": _iso(row.get("created_utc")),
        "stats": stats,
    }


def normalize_comment(row: dict[str, Any]) -> dict[str, Any]:
    """Map one archive comment onto the keyword arguments of ``repository.upsert_comment``."""
    comment_id = str(row.get("id") or "").removeprefix("t1_")
    link_id = str(row.get("link_id") or "").removeprefix("t3_")
    parent = str(row.get("parent_id") or "")
    parent = parent.removeprefix("t1_") if parent.startswith("t1_") else ""
    author = str(row.get("author") or "")
    return {
        "external_id": comment_id,
        "parent_external_id": parent,
        "url": comment_permalink(link_id, comment_id),
        "body_text": str(row.get("body") or ""),
        "author_id": author or None,
        "author_display": "" if author in ("", "[deleted]") else author,
        "published_at": _iso(row.get("created_utc")),
        "like_count": row.get("score") if isinstance(row.get("score"), int) else None,
    }
