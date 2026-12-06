"""Retention: re-verify stored evidence and erase what has disappeared.

YouTube's developer policies cap storage of non-authorized data at 30 days
unless it is refreshed, and every platform expects deleted content to
disappear from derived work. Re-verification therefore refreshes what is still
online and erases the text of what is not, leaving a tombstone so findings that
relied on it can be flagged. Steam publishes no per-review lookup, so Steam
evidence is not re-verified (its terms set no storage limit).
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

from . import repository as repo, transport
from .sources import keylol, youtube
from .sources import require_opt_in

# YouTube: "not longer than 30 calendar days"; refresh with a margin.
REFRESH_INTERVAL_DAYS = 25


def _cutoff(days: int) -> str:
    moment = datetime.now(timezone.utc) - timedelta(days=int(days))
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def sync_youtube(conn: sqlite3.Connection, api_key: str, *, older_than_days: int = REFRESH_INTERVAL_DAYS,
                 limit: int = 300, fetch=None) -> dict[str, Any]:
    """Refresh YouTube comments and videos that are due; erase the missing ones."""
    call = youtube.make_call(fetch or transport.fetch_json, api_key)
    outcome: dict[str, Any] = {"platform": "youtube", "checked": 0, "removed": 0,
                               "requests": 0, "errors": []}
    cutoff = _cutoff(older_than_days)
    comments = conn.execute(
        "SELECT c.id, c.external_id, c.like_count FROM comments c JOIN threads t ON t.id = c.thread_id "
        "WHERE c.platform_key = 'youtube' AND c.status = 'active' "
        "AND COALESCE(c.last_verified_at, '') < ? ORDER BY c.last_verified_at LIMIT ?",
        (cutoff, int(limit))).fetchall()
    ids = [int(c["id"]) for c in comments]
    external_ids = [str(c["external_id"]) for c in comments]
    for start in range(0, len(external_ids), 100):
        outcome["requests"] += 1
        try:
            page = call("comments", "list", part="snippet", id=",".join(external_ids[start:start + 100]))
        except youtube.YouTubeError as exc:
            outcome["errors"].append(str(exc))
            continue
        found = {str(item.get("id") or ""): item for item in page.get("items") or []}
        for offset, external_id in enumerate(external_ids[start:start + 100]):
            comment_id = ids[start + offset]
            outcome["checked"] += 1
            item = found.get(external_id)
            if item is None:
                repo.mark_removed(conn, "comment", comment_id)
                outcome["removed"] += 1
                continue
            snippet = item.get("snippet") or {}
            conn.execute(
                "UPDATE comments SET last_verified_at = ?, like_count = COALESCE(?, like_count), "
                "body_text = CASE WHEN ? <> '' THEN ? ELSE body_text END WHERE id = ?",
                (repo.utcnow(), youtube._int(snippet.get("likeCount")),
                 str(snippet.get("textOriginal") or ""), str(snippet.get("textOriginal") or ""),
                 comment_id))
        conn.commit()
    videos = conn.execute(
        "SELECT id, external_id FROM threads WHERE platform_key = 'youtube' AND status = 'active' "
        "AND COALESCE(last_verified_at, '') < ? ORDER BY last_verified_at LIMIT ?",
        (cutoff, int(limit))).fetchall()
    for start in range(0, len(videos), 50):
        outcome["requests"] += 1
        try:
            page = call("videos", "list", part="statistics", id=",".join(v["external_id"] for v in videos[start:start + 50]))
        except youtube.YouTubeError as exc:
            outcome["errors"].append(str(exc))
            continue
        found = {str(item.get("id") or "") for item in page.get("items") or []}
        for thread in videos[start:start + 50]:
            outcome["checked"] += 1
            if thread["external_id"] in found:
                conn.execute("UPDATE threads SET last_verified_at = ? WHERE id = ?",
                             (repo.utcnow(), thread["id"]))
            else:
                repo.mark_removed(conn, "thread", int(thread["id"]))
                outcome["removed"] += 1
        conn.commit()
    repo.log_sync(conn, "youtube", checked=outcome["checked"], removed=outcome["removed"],
                  failed=len(outcome["errors"]), detail="; ".join(outcome["errors"]))
    return outcome


def sync_keylol(conn: sqlite3.Connection, *, enabled: bool, older_than_days: int = REFRESH_INTERVAL_DAYS,
                limit: int = 20, client: keylol.KeylolClient | None = None) -> dict[str, Any]:
    """Re-read due 其乐 threads; a thread that no longer exists is erased."""
    require_opt_in("keylol", enabled)
    client = client or keylol.KeylolClient()
    outcome: dict[str, Any] = {"platform": "keylol", "checked": 0, "removed": 0,
                               "requests": 0, "errors": []}
    cutoff = _cutoff(older_than_days)
    threads = conn.execute(
        "SELECT id, external_id FROM threads WHERE platform_key = 'keylol' AND status = 'active' "
        "AND COALESCE(last_verified_at, '') < ? ORDER BY last_verified_at LIMIT ?",
        (cutoff, int(limit))).fetchall()
    for thread in threads:
        try:
            detail = client.thread_posts(int(thread["external_id"]))
        except keylol.KeylolError as exc:
            outcome["errors"].append(str(exc))
            break  # a block or the request cap ends the run
        outcome["checked"] += 1
        outcome["requests"] = client.requests
        if not detail["posts"] and detail["gated"]:
            conn.execute("UPDATE threads SET last_verified_at = ? WHERE id = ?",
                         (repo.utcnow(), thread["id"]))
        elif not detail["posts"]:
            repo.mark_removed(conn, "thread", int(thread["id"]))
            outcome["removed"] += 1
        else:
            conn.execute("UPDATE threads SET last_verified_at = ? WHERE id = ?",
                         (repo.utcnow(), thread["id"]))
        conn.commit()
    repo.log_sync(conn, "keylol", checked=outcome["checked"], removed=outcome["removed"],
                  failed=len(outcome["errors"]), detail="; ".join(outcome["errors"]))
    return outcome


def retention_status(conn: sqlite3.Connection, run_id: int | None = None) -> dict[str, Any]:
    """How much stored evidence is past its refresh interval, per platform."""
    cutoff = _cutoff(30)
    args: tuple = (cutoff,)
    run_clause = ""
    if run_id is not None:
        run_clause = " AND t.run_id = ?"
        args = (cutoff, run_id)
    rows = conn.execute(
        "SELECT c.platform_key AS platform_key, COUNT(*) AS n FROM comments c "
        "JOIN threads t ON t.id = c.thread_id "
        "WHERE c.status = 'active' AND c.platform_key = 'youtube' "
        "AND COALESCE(c.last_verified_at, '') < ?" + run_clause + " GROUP BY c.platform_key", args)
    overdue_comments = {r["platform_key"]: int(r["n"]) for r in rows}
    rows = conn.execute(
        "SELECT platform_key, COUNT(*) AS n FROM threads WHERE status = 'active' "
        "AND platform_key IN ('youtube', 'keylol') AND COALESCE(last_verified_at, '') < ?"
        + run_clause.replace("t.run_id", "run_id") + " GROUP BY platform_key", args)
    overdue_threads = {r["platform_key"]: int(r["n"]) for r in rows}
    return {
        "cutoff": cutoff,
        "overdue_youtube_comments": overdue_comments.get("youtube", 0),
        "overdue_threads": overdue_threads,
        "last_syncs": [dict(r) for r in conn.execute(
            "SELECT * FROM sync_log ORDER BY id DESC LIMIT 10")],
        "note": "Steam 条款没有留存期限，且没有按编号复核评价的接口，因此 Steam 证据不参与同步。",
    }
