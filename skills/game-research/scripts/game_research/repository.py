"""Create, read and link records in the evidence store.

Originals (threads, comments) are only ever written by collectors and manual
entry. AI output (translations, findings) lives in its own tables and can only
reference originals by id, so a translation can never overwrite an original.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets as _secrets
import sqlite3
from datetime import datetime, timezone
from typing import Any, Iterable

from . import db
from .queries import DIMENSIONS, QUERY_INTENTS, check_dimension, normalize_content_language
from .sources import PLATFORMS, platform

ENTITY_KINDS = ("thread", "comment")


class RepositoryError(ValueError):
    """Invalid input, or a reference to a record that does not exist."""


def utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def iso_from_ts(value: Any) -> str | None:
    """Unix seconds, an ISO-8601 string, or None -> ISO-8601 UTC string."""
    if value in (None, "", 0, "0"):
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(int(value), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def loads(text: str | None, default: Any) -> Any:
    try:
        return json.loads(text) if text else default
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------- store

def open_store(path: Any) -> sqlite3.Connection:
    """Open the evidence database and make sure the platform table is seeded."""
    conn = db.connect(path)
    seed_platforms(conn)
    return conn


def seed_platforms(conn: sqlite3.Connection) -> None:
    """Write the platform registry into the database (it is the audit trail)."""
    for key, record in PLATFORMS.items():
        conn.execute(
            """
            INSERT INTO platforms (key, name, mode, hosts_json, access_method, auth_kind,
                                   risk_note, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                name = excluded.name, mode = excluded.mode, hosts_json = excluded.hosts_json,
                access_method = excluded.access_method, auth_kind = excluded.auth_kind,
                risk_note = excluded.risk_note, notes = excluded.notes
            """,
            (key, record.name, record.mode, dumps(list(record.hosts)), record.access_method,
             record.auth_kind, record.risk_note, record.notes),
        )
    conn.commit()


def get_state(conn: sqlite3.Connection, key: str, default: Any = None) -> Any:
    row = conn.execute("SELECT value FROM tool_state WHERE key = ?", (key,)).fetchone()
    return loads(row["value"], default) if row else default


def set_state(conn: sqlite3.Connection, key: str, value: Any) -> None:
    conn.execute(
        "INSERT INTO tool_state (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, dumps(value)),
    )
    conn.commit()


def author_key(conn: sqlite3.Connection, platform_key: str, author_id: Any) -> str:
    """Pseudonymous key for counting distinct authors.

    The platform's author identifier is hashed with a random secret that never
    leaves this database, so the identifier itself is not stored and cannot be
    recovered from the stored key.
    """
    if not author_id:
        return ""
    secret = get_state(conn, "author_key_secret")
    if not secret:
        secret = _secrets.token_hex(32)
        set_state(conn, "author_key_secret", secret)
    message = f"{platform_key}\0{author_id}".encode("utf-8")
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()[:16]


def record_api_usage(conn: sqlite3.Connection, resource: str, count: int = 1) -> int:
    """Count API calls against today's budget and return the new total."""
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    conn.execute(
        "INSERT INTO api_usage (day, resource, count) VALUES (?, ?, ?) "
        "ON CONFLICT(day, resource) DO UPDATE SET count = count + excluded.count",
        (day, resource, count),
    )
    conn.commit()
    return int(conn.execute(
        "SELECT count FROM api_usage WHERE day = ? AND resource = ?", (day, resource)
    ).fetchone()[0])


def api_usage_today(conn: sqlite3.Connection, resource: str) -> int:
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    row = conn.execute(
        "SELECT count FROM api_usage WHERE day = ? AND resource = ?", (day, resource)
    ).fetchone()
    return int(row["count"]) if row else 0


# ---------------------------------------------------------------- research design

def _text(value: Any, name: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise RepositoryError(f"{name} 不能为空")
    return text


def _str_list(values: Iterable[str] | None) -> list[str]:
    return [str(v).strip() for v in (values or ()) if str(v).strip()]


def add_category(conn: sqlite3.Connection, *, key: str, name_zh: str, definition: str = "",
                 core_traits: Iterable[str] = (), boundaries: str = "",
                 adjacent_genres: Iterable[str] = (), cross_genres: Iterable[str] = (),
                 classification_basis: str = "") -> int:
    """Create or update a game category definition."""
    conn.execute(
        """
        INSERT INTO game_categories (key, name_zh, definition, core_traits_json, boundaries,
                                     adjacent_genres_json, cross_genres_json,
                                     classification_basis, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(key) DO UPDATE SET
            name_zh = excluded.name_zh, definition = excluded.definition,
            core_traits_json = excluded.core_traits_json, boundaries = excluded.boundaries,
            adjacent_genres_json = excluded.adjacent_genres_json,
            cross_genres_json = excluded.cross_genres_json,
            classification_basis = excluded.classification_basis
        """,
        (_text(key, "类型标识"), _text(name_zh, "类型名称"), str(definition or ""),
         dumps(_str_list(core_traits)), str(boundaries or ""), dumps(_str_list(adjacent_genres)),
         dumps(_str_list(cross_genres)), str(classification_basis or ""), utcnow()),
    )
    conn.commit()
    return _id(conn, "game_categories", "key", key)


def add_game(conn: sqlite3.Connection, *, category_key: str, name_official: str,
             aliases: Iterable[str] = (), abbreviations: Iterable[str] = (),
             localized: dict[str, str] | None = None, slang: Iterable[str] = (),
             steam_appid: int | None = None, selection_reason: str = "") -> int:
    """Create or update a representative game and its names."""
    category_id = _id(conn, "game_categories", "key", category_key, "游戏类型")
    name_official = _text(name_official, "游戏名称")
    names = {
        "aliases": _str_list(aliases),
        "abbreviations": _str_list(abbreviations),
        "localized": {k: v for k, v in (localized or {}).items() if str(v).strip()},
        "community_slang": _str_list(slang),
    }
    conn.execute(
        """
        INSERT INTO games (category_id, name_official, names_json, steam_appid,
                           selection_reason, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(category_id, name_official) DO UPDATE SET
            names_json = excluded.names_json,
            steam_appid = COALESCE(excluded.steam_appid, games.steam_appid),
            selection_reason = excluded.selection_reason
        """,
        (category_id, name_official, dumps(names),
         int(steam_appid) if steam_appid else None, str(selection_reason or ""), utcnow()),
    )
    conn.commit()
    return _id2(conn, "games", "category_id = ? AND name_official = ?", (category_id, name_official))


def get_game(conn: sqlite3.Connection, game_id: int) -> sqlite3.Row:
    return _row(conn, "games", game_id, "游戏")


def get_run(conn: sqlite3.Connection, run_id: int) -> sqlite3.Row:
    """A research run row; the public form of ``_run`` for callers that need its window."""
    return _run(conn, run_id)


def start_run(conn: sqlite3.Connection, *, title: str, category_key: str | None = None,
              window_days: int | None = None, game_ids: Iterable[int] = (),
              notes: str = "") -> int:
    """Open a research run and attach its games."""
    category_id = _id(conn, "game_categories", "key", category_key, "游戏类型") if category_key else None
    cur = conn.execute(
        "INSERT INTO research_runs (title, category_id, window_days, started_at, notes) "
        "VALUES (?, ?, ?, ?, ?)",
        (_text(title, "研究主题"), category_id,
         int(window_days) if window_days else None, utcnow(), str(notes or "")),
    )
    run_id = int(cur.lastrowid)
    for game_id in game_ids:
        _row(conn, "games", game_id, "游戏")
        conn.execute("INSERT OR IGNORE INTO run_games (run_id, game_id) VALUES (?, ?)", (run_id, game_id))
    conn.commit()
    return run_id


def finish_run(conn: sqlite3.Connection, run_id: int) -> None:
    _run(conn, run_id)
    conn.execute("UPDATE research_runs SET status = 'finished', finished_at = ? WHERE id = ?",
                 (utcnow(), run_id))
    conn.commit()


def attach_game(conn: sqlite3.Connection, run_id: int, game_id: int) -> bool:
    """Add a game to an open run; returns False if it was already attached."""
    if _run(conn, run_id)["status"] != "active":
        raise RepositoryError("研究任务已结束，不能再添加游戏")
    _row(conn, "games", game_id, "游戏")
    cur = conn.execute("INSERT OR IGNORE INTO run_games (run_id, game_id) VALUES (?, ?)",
                       (run_id, game_id))
    conn.commit()
    return cur.rowcount > 0


def add_question(conn: sqlite3.Connection, run_id: int, *, dimension: str, text_zh: str,
                 text_en: str = "", game_id: int | None = None) -> int:
    """Attach a research question to a run (idempotent on identical text)."""
    _run(conn, run_id)
    check_dimension(dimension)
    text_zh = _text(text_zh, "研究问题")
    if game_id is not None:
        _row(conn, "games", game_id, "游戏")
    existing = conn.execute(
        "SELECT id FROM research_questions WHERE run_id = ? AND dimension = ? AND text_zh = ? "
        "AND game_id IS ?", (run_id, dimension, text_zh, game_id),
    ).fetchone()
    if existing:
        return int(existing["id"])
    order = conn.execute(
        "SELECT COALESCE(MAX(sort_order), 0) + 1 FROM research_questions WHERE run_id = ?",
        (run_id,),
    ).fetchone()[0]
    cur = conn.execute(
        "INSERT INTO research_questions (run_id, game_id, dimension, text_zh, text_en, "
        "sort_order, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (run_id, game_id, dimension, text_zh, str(text_en or ""), order, utcnow()),
    )
    conn.commit()
    return int(cur.lastrowid)


def add_query(conn: sqlite3.Connection, run_id: int, *, language: str, text: str,
              game_id: int | None = None, question_id: int | None = None,
              intent: str = "discovery", origin: str = "model") -> tuple[int, bool, list[str]]:
    """Store a multilingual search term; returns ``(id, created, warnings)``."""
    from .queries import normalize_language, validate_query

    _run(conn, run_id)
    language = normalize_language(language)
    text = _text(text, "搜索词")
    if intent not in QUERY_INTENTS:
        raise RepositoryError(f"未知搜索意图 {intent!r}。可用：{', '.join(QUERY_INTENTS)}")
    if origin not in ("model", "user"):
        raise RepositoryError("搜索词来源只能是 model 或 user")
    if game_id is not None:
        _row(conn, "games", game_id, "游戏")
    if question_id is not None:
        question = _row(conn, "research_questions", question_id, "研究问题")
        if int(question["run_id"]) != run_id:
            raise RepositoryError("研究问题不属于本次研究任务")
    warnings = validate_query(text, language)
    existing = conn.execute(
        "SELECT id FROM search_queries WHERE run_id = ? AND language = ? AND text = ?",
        (run_id, language, text),
    ).fetchone()
    if existing:
        return int(existing["id"]), False, warnings
    cur = conn.execute(
        "INSERT INTO search_queries (run_id, game_id, question_id, language, text, intent, "
        "origin, warnings_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (run_id, game_id, question_id, language, text, intent, origin, dumps(warnings), utcnow()),
    )
    conn.commit()
    return int(cur.lastrowid), True, warnings


# ---------------------------------------------------------------- evidence

def add_source(conn: sqlite3.Connection, run_id: int, platform_key: str, kind: str, *,
               game_id: int | None = None, external_ref: str = "", url: str = "",
               query_id: int | None = None, access_method: str = "", completeness: str = "unknown",
               access_limit: str = "", result_count: int | None = None, notes: str = "") -> int:
    """Record where the following threads and comments came from."""
    _run(conn, run_id)
    platform(platform_key)
    if game_id is not None:
        _row(conn, "games", game_id, "游戏")
    cur = conn.execute(
        "INSERT INTO sources (run_id, game_id, platform_key, kind, external_ref, url, query_id, "
        "access_method, completeness, access_limit, result_count, collected_at, notes) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (run_id, game_id, platform_key, kind, str(external_ref or ""), str(url or ""), query_id,
         access_method or platform(platform_key).access_method, completeness, access_limit,
         result_count, utcnow(), notes),
    )
    conn.commit()
    return int(cur.lastrowid)


def upsert_thread(conn: sqlite3.Connection, *, run_id: int, source_id: int, platform_key: str,
                  kind: str, external_id: str, url: str, title: str = "", body_text: str = "",
                  community: str = "", author_id: Any = None, author_display: str = "",
                  published_at: Any = None, language: str = "", stats: dict | None = None,
                  access_method: str = "") -> tuple[int, bool]:
    """Write a thread, video, review or post. Returns ``(id, created)``.

    An existing removed record is never revived: the platform said the content
    is gone, so the tombstone stays.
    """
    _run(conn, run_id)
    platform(platform_key)
    external_id = _text(external_id, "外部编号")
    now = utcnow()
    stats_json = dumps(stats or {})
    published = iso_from_ts(published_at)
    existing = conn.execute(
        "SELECT id, status FROM threads WHERE platform_key = ? AND external_id = ?",
        (platform_key, external_id),
    ).fetchone()
    if existing:
        thread_id = int(existing["id"])
        if existing["status"] == "active":
            conn.execute(
                "UPDATE threads SET title = ?, body_text = ?, community = ?, published_at = "
                "COALESCE(?, published_at), language = COALESCE(NULLIF(?, ''), language), "
                "stats_json = ?, last_verified_at = ? WHERE id = ?",
                (str(title or ""), str(body_text or ""), str(community or ""), published,
                 str(language or ""), stats_json, now, thread_id),
            )
            conn.commit()
        return thread_id, False
    cur = conn.execute(
        "INSERT INTO threads (source_id, run_id, game_id, platform_key, kind, external_id, url, "
        "title, body_text, community, author_key, author_display, published_at, collected_at, "
        "language, stats_json, access_method, status, last_verified_at) "
        "VALUES (?, ?, (SELECT game_id FROM sources WHERE id = ?), ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, "
        "?, ?, ?, ?, 'active', ?)",
        (source_id, run_id, source_id, platform_key, kind, external_id, str(url or ""),
         str(title or ""), str(body_text or ""), str(community or ""),
         author_key(conn, platform_key, author_id), str(author_display or ""), published, now,
         str(language or ""), stats_json, access_method or platform(platform_key).access_method, now),
    )
    conn.commit()
    return int(cur.lastrowid), True


def upsert_comment(conn: sqlite3.Connection, *, thread_id: int, platform_key: str,
                   external_id: str, body_text: str, parent_external_id: str = "",
                   url: str = "", author_id: Any = None, author_display: str = "",
                   published_at: Any = None, language: str = "", like_count: int | None = None,
                   stats: dict | None = None) -> tuple[int, bool]:
    """Write a comment or reply; returns ``(id, created)``. Call ``link_replies`` afterwards."""
    thread = conn.execute("SELECT id FROM threads WHERE id = ?", (thread_id,)).fetchone()
    if not thread:
        raise RepositoryError(f"帖子 {thread_id} 不存在")
    external_id = _text(external_id, "评论编号")
    now = utcnow()
    stats_json = dumps(stats or {})
    published = iso_from_ts(published_at)
    existing = conn.execute(
        "SELECT id, status FROM comments WHERE platform_key = ? AND external_id = ?",
        (platform_key, external_id),
    ).fetchone()
    if existing:
        comment_id = int(existing["id"])
        if existing["status"] == "active":
            conn.execute(
                "UPDATE comments SET body_text = ?, url = COALESCE(NULLIF(?, ''), url), "
                "published_at = COALESCE(?, published_at), "
                "language = COALESCE(NULLIF(?, ''), language), like_count = ?, stats_json = ?, "
                "last_verified_at = ? WHERE id = ?",
                (str(body_text or ""), str(url or ""), published, str(language or ""), like_count,
                 stats_json, now, comment_id),
            )
            conn.commit()
        return comment_id, False
    cur = conn.execute(
        "INSERT INTO comments (thread_id, platform_key, external_id, parent_external_id, url, "
        "body_text, author_key, author_display, published_at, collected_at, language, "
        "like_count, stats_json, status, last_verified_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?)",
        (thread_id, platform_key, external_id, str(parent_external_id or ""), str(url or ""),
         str(body_text or ""), author_key(conn, platform_key, author_id),
         str(author_display or ""), published, now, str(language or ""), like_count, stats_json, now),
    )
    conn.commit()
    return int(cur.lastrowid), True


def link_replies(conn: sqlite3.Connection, thread_id: int) -> int:
    """Resolve ``parent_external_id`` references into reply relations.

    Replies may be stored before their parents (manual batches arrive in any
    order), so each pass links only replies whose parent is already a resolved
    comment, and passes repeat until nothing more can be linked. A reply whose
    parent is not in this thread stays unresolved. Returns the number of
    relations created.
    """
    created = 0
    while True:
        rows = conn.execute(
            "SELECT id, external_id, parent_external_id, parent_comment_id, depth, root_comment_id "
            "FROM comments WHERE thread_id = ?", (thread_id,),
        ).fetchall()
        by_external = {r["external_id"]: r for r in rows}
        ready = [
            r for r in rows
            if r["parent_external_id"] and r["parent_comment_id"] is None
            and r["parent_external_id"] in by_external
            and (
                not by_external[r["parent_external_id"]]["parent_external_id"]
                or by_external[r["parent_external_id"]]["parent_comment_id"] is not None
            )
        ]
        if not ready:
            break
        for row in ready:
            parent = by_external[row["parent_external_id"]]
            parent_id = int(parent["id"])
            if parent["depth"] == 0:
                root_id, depth = parent_id, 1
            else:
                root_id, depth = int(parent["root_comment_id"]), int(parent["depth"]) + 1
            conn.execute(
                "UPDATE comments SET parent_comment_id = ?, root_comment_id = ?, depth = ? "
                "WHERE id = ?", (parent_id, root_id, depth, row["id"]),
            )
            conn.execute(
                "INSERT OR IGNORE INTO reply_relations (thread_id, parent_comment_id, "
                "child_comment_id, relation_kind) VALUES (?, ?, ?, 'reply')",
                (thread_id, parent_id, row["id"]),
            )
            created += 1
        conn.commit()
    conn.commit()
    return created


def entity(conn: sqlite3.Connection, kind: str, entity_id: int) -> sqlite3.Row:
    """Return an original-evidence row with its thread context."""
    if kind not in ENTITY_KINDS:
        raise RepositoryError("证据类型只能是 thread 或 comment")
    table = "threads" if kind == "thread" else "comments"
    row = conn.execute(f"SELECT * FROM {table} WHERE id = ?", (entity_id,)).fetchone()
    if not row:
        raise RepositoryError(f"{kind} {entity_id} 不存在")
    return row


def evidence_view(conn: sqlite3.Connection, kind: str, entity_id: int) -> dict[str, Any]:
    """Flat evidence record used by reports: the item plus its context."""
    row = entity(conn, kind, entity_id)
    if kind == "comment":
        thread = conn.execute("SELECT * FROM threads WHERE id = ?", (row["thread_id"],)).fetchone()
    else:
        thread = row
    item = dict(row)
    translation = conn.execute(
        "SELECT text FROM translations WHERE entity_kind = ? AND entity_id = ? "
        "AND target_language = 'zh-CN'", (kind, entity_id),
    ).fetchone()
    context = ""
    if kind == "comment" and row["parent_comment_id"]:
        parent = conn.execute("SELECT body_text FROM comments WHERE id = ?",
                              (row["parent_comment_id"],)).fetchone()
        if parent and parent["body_text"]:
            context = parent["body_text"]
    return {
        "kind": kind, "id": entity_id, "text": item.get("body_text", "") or "",
        "title": thread["title"] if thread else "", "url": item.get("url") or (thread["url"] if thread else ""),
        "platform": item["platform_key"], "published_at": item.get("published_at"),
        "collected_at": item.get("collected_at"), "language": item.get("language") or "",
        "status": item["status"], "access_method": thread["access_method"] if thread else "",
        "thread_url": thread["url"] if thread else "", "thread_title": thread["title"] if thread else "",
        "thread_kind": thread["kind"] if thread else "", "depth": item.get("depth", 0) or 0,
        "context": context, "translation": translation["text"] if translation else "",
        "like_count": item.get("like_count"), "author_display": item.get("author_display") or "",
    }


# ---------------------------------------------------------------- AI output

def add_translation(conn: sqlite3.Connection, *, entity_kind: str, entity_id: int,
                    target_language: str, text: str, model: str = "") -> int:
    """Store a Chinese translation next to an original; the original is untouched."""
    from .queries import normalize_language

    row = entity(conn, entity_kind, entity_id)
    if row["status"] != "active":
        raise RepositoryError("不能为已删除的证据添加翻译")
    language = normalize_language(target_language)
    text = _text(text, "翻译")
    conn.execute(
        "INSERT INTO translations (entity_kind, entity_id, target_language, text, model, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(entity_kind, entity_id, target_language) DO UPDATE SET "
        "text = excluded.text, model = excluded.model, created_at = excluded.created_at",
        (entity_kind, entity_id, language, text, str(model or ""), utcnow()),
    )
    conn.commit()
    return _id2(conn, "translations",
                "entity_kind = ? AND entity_id = ? AND target_language = ?",
                (entity_kind, entity_id, language))


def add_tag(conn: sqlite3.Connection, run_id: int, *, name: str, game_id: int | None = None,
            dimension: str | None = None, polarity: str | None = None, note: str = "") -> int:
    """Create an evidence tag (a code used to label quotes)."""
    _run(conn, run_id)
    if dimension:
        check_dimension(dimension)
    if polarity not in (None, "support", "oppose", "neutral"):
        raise RepositoryError("标签倾向只能是 support、oppose 或 neutral")
    existing = conn.execute(
        "SELECT id FROM evidence_tags WHERE run_id = ? AND name = ? AND game_id IS ?",
        (run_id, _text(name, "标签名称"), game_id),
    ).fetchone()
    if existing:
        return int(existing["id"])
    cur = conn.execute(
        "INSERT INTO evidence_tags (run_id, game_id, name, dimension, polarity, note, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (run_id, game_id, name.strip(), dimension, polarity, str(note or ""), utcnow()),
    )
    conn.commit()
    return int(cur.lastrowid)


def link_tag(conn: sqlite3.Connection, tag_id: int, entity_kind: str, entity_id: int) -> bool:
    """Attach a tag to evidence; returns True if the link is new."""
    if not conn.execute("SELECT 1 FROM evidence_tags WHERE id = ?", (tag_id,)).fetchone():
        raise RepositoryError(f"标签 {tag_id} 不存在")
    row = entity(conn, entity_kind, entity_id)
    if row["status"] != "active":
        raise RepositoryError("不能给已删除的证据加标签")
    cur = conn.execute(
        "INSERT OR IGNORE INTO evidence_tag_links (tag_id, entity_kind, entity_id) VALUES (?, ?, ?)",
        (tag_id, entity_kind, entity_id),
    )
    conn.commit()
    return cur.rowcount > 0


def add_finding(conn: sqlite3.Connection, run_id: int, *, dimension: str, statement_zh: str,
                evidence: Iterable[dict[str, Any]], game_id: int | None = None,
                period_start: Any = None, period_end: Any = None,
                confidence_basis: str = "", ai_reasoning: str = "",
                player_explicit: bool = False) -> int:
    """Store a finding with its supporting and opposing evidence.

    Every linked item must be active evidence of the same run, so each claim in
    the report can be traced back to a real collected discussion.
    """
    _run(conn, run_id)
    check_dimension(dimension)
    statement_zh = _text(statement_zh, "发现内容")
    if game_id is not None:
        _row(conn, "games", game_id, "游戏")
    links: list[tuple[str, int, str, str]] = []
    seen: set[tuple[str, int]] = set()
    for item in evidence:
        kind = str(item.get("kind") or item.get("entity_kind") or "")
        try:
            entity_id = int(item.get("id", item.get("entity_id")))
        except (TypeError, ValueError):
            raise RepositoryError("证据引用需要 kind 与 id") from None
        role = str(item.get("role") or "support")
        if role not in ("support", "oppose", "context"):
            raise RepositoryError("证据角色只能是 support、oppose 或 context")
        row = entity(conn, kind, entity_id)
        owner_run = row["run_id"] if kind == "thread" else conn.execute(
            "SELECT run_id FROM threads WHERE id = ?", (row["thread_id"],)).fetchone()[0]
        if int(owner_run) != run_id:
            raise RepositoryError(f"{kind} {entity_id} 不属于本次研究任务")
        if row["status"] != "active":
            raise RepositoryError(f"{kind} {entity_id} 已被删除，不能再作为证据")
        if (kind, entity_id) in seen:
            continue
        seen.add((kind, entity_id))
        links.append((kind, entity_id, role, str(item.get("note") or "")))
    if not links:
        raise RepositoryError("一条发现至少需要一条证据；证据不足时请在研究局限中说明，而不是写成结论")

    platforms: set[str] = set()
    languages: set[str] = set()
    for kind, entity_id, _role, _note in links:
        row = entity(conn, kind, entity_id)
        platforms.add(row["platform_key"])
        language = row["language"] if kind == "thread" else conn.execute(
            "SELECT COALESCE(NULLIF(comments.language, ''), threads.language, '') FROM comments "
            "JOIN threads ON threads.id = comments.thread_id WHERE comments.id = ?",
            (entity_id,)).fetchone()[0]
        if language:
            # Platforms label the same written language differently (english,
            # schinese, zh-Hans); the report needs one label per language.
            languages.add(normalize_content_language(language) or language)
    pro = sum(1 for link in links if link[2] == "support")
    con = sum(1 for link in links if link[2] == "oppose")
    now = utcnow()

    existing = conn.execute(
        "SELECT id FROM findings WHERE run_id = ? AND game_id IS ? AND dimension = ? "
        "AND statement_zh = ?", (run_id, game_id, dimension, statement_zh),
    ).fetchone()
    finding_id = int(existing["id"]) if existing else 0
    values = (
        len(links), pro, con, dumps(sorted(platforms)),
        dumps(sorted(languages or {"unknown"})), iso_from_ts(period_start), iso_from_ts(period_end),
        str(confidence_basis or ""), str(ai_reasoning or ""), 1 if player_explicit else 0, now,
    )
    if existing:
        conn.execute(
            "UPDATE findings SET evidence_count = ?, pro_count = ?, con_count = ?, platforms_json = ?, "
            "languages_json = ?, period_start = ?, period_end = ?, confidence_basis = ?, "
            "ai_reasoning = ?, player_explicit = ?, updated_at = ? WHERE id = ?",
            (*values, finding_id),
        )
        conn.execute("DELETE FROM finding_evidence WHERE finding_id = ?", (finding_id,))
    else:
        cur = conn.execute(
            "INSERT INTO findings (run_id, game_id, dimension, statement_zh, evidence_count, "
            "pro_count, con_count, platforms_json, languages_json, period_start, period_end, "
            "confidence_basis, ai_reasoning, player_explicit, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (run_id, game_id, dimension, statement_zh, *values, now),
        )
        finding_id = int(cur.lastrowid)
    conn.executemany(
        "INSERT INTO finding_evidence (finding_id, entity_kind, entity_id, role, note) "
        "VALUES (?, ?, ?, ?, ?)",
        [(finding_id, kind, entity_id, role, note) for kind, entity_id, role, note in links],
    )
    conn.commit()
    return finding_id


# ---------------------------------------------------------------- retention

def mark_removed(conn: sqlite3.Connection, kind: str, entity_id: int, at: str | None = None) -> None:
    """Erase the text of evidence that disappeared and keep a tombstone."""
    table = "threads" if kind == "thread" else "comments"
    now = at or utcnow()
    if kind == "thread":
        conn.execute(
            "UPDATE threads SET body_text = '', title = '', author_key = '', author_display = '', "
            "stats_json = '{}', status = 'removed', removed_at = ? WHERE id = ?", (now, entity_id))
        for child in conn.execute("SELECT id FROM comments WHERE thread_id = ?", (entity_id,)):
            mark_removed(conn, "comment", int(child["id"]), now)
    else:
        conn.execute(
            "UPDATE comments SET body_text = '', author_key = '', author_display = '', "
            "stats_json = '{}', status = 'removed', removed_at = ? WHERE id = ?", (now, entity_id))
    conn.execute("DELETE FROM translations WHERE entity_kind = ? AND entity_id = ?", (kind, entity_id))
    conn.execute("DELETE FROM evidence_tag_links WHERE entity_kind = ? AND entity_id = ?", (kind, entity_id))
    conn.commit()


def log_sync(conn: sqlite3.Connection, platform_key: str, *, checked: int, removed: int,
             failed: int, detail: str = "") -> None:
    conn.execute(
        "INSERT INTO sync_log (ran_at, platform_key, checked, removed, failed, detail) "
        "VALUES (?, ?, ?, ?, ?, ?)", (utcnow(), platform_key, checked, removed, failed, detail),
    )
    conn.commit()


# ---------------------------------------------------------------- statistics

def run_stats(conn: sqlite3.Connection, run_id: int) -> dict[str, Any]:
    """Coverage numbers for the limitations section (research.md §5.7)."""

    def scalar(sql: str, args: tuple = ()) -> Any:
        return conn.execute(sql, args).fetchone()[0]

    def rows(sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        return conn.execute(sql, args).fetchall()

    run = _run(conn, run_id)
    stats: dict[str, Any] = {
        "run": dict(run),
        "games": [dict(r) for r in rows(
            "SELECT g.* FROM games g JOIN run_games rg ON rg.game_id = g.id "
            "WHERE rg.run_id = ? ORDER BY g.id", (run_id,))],
        "questions": int(scalar("SELECT COUNT(*) FROM research_questions WHERE run_id = ?", (run_id,))),
        "queries_total": int(scalar("SELECT COUNT(*) FROM search_queries WHERE run_id = ?", (run_id,))),
        "queries_by_language": {
            r["language"]: int(r["n"]) for r in rows(
                "SELECT language, COUNT(*) AS n FROM search_queries WHERE run_id = ? GROUP BY language",
                (run_id,))},
        "sources": int(scalar("SELECT COUNT(*) FROM sources WHERE run_id = ?", (run_id,))),
        "threads_by_platform": {
            r["platform_key"]: int(r["n"]) for r in rows(
                "SELECT platform_key, COUNT(*) AS n FROM threads WHERE run_id = ? AND status = 'active' "
                "GROUP BY platform_key", (run_id,))},
        "comments_by_platform": {
            r["platform_key"]: int(r["n"]) for r in rows(
                "SELECT c.platform_key AS platform_key, COUNT(*) AS n FROM comments c "
                "JOIN threads t ON t.id = c.thread_id WHERE t.run_id = ? AND c.status = 'active' "
                "GROUP BY c.platform_key", (run_id,))},
        "threads_by_language": {
            (r["language"] or "unknown"): int(r["n"]) for r in rows(
                "SELECT language, COUNT(*) AS n FROM threads WHERE run_id = ? AND status = 'active' "
                "GROUP BY language", (run_id,))},
        "reply_relations": int(scalar(
            "SELECT COUNT(*) FROM reply_relations rr JOIN threads t ON t.id = rr.thread_id "
            "WHERE t.run_id = ?", (run_id,))),
        "distinct_authors_by_platform": {
            r["platform_key"]: int(r["n"]) for r in rows(
                "SELECT platform_key, COUNT(DISTINCT author_key) AS n FROM ("
                "  SELECT platform_key, author_key FROM threads WHERE run_id = ? AND status = 'active' "
                "  AND author_key <> '' "
                "  UNION ALL "
                "  SELECT c.platform_key, c.author_key FROM comments c JOIN threads t ON t.id = c.thread_id "
                "  WHERE t.run_id = ? AND c.status = 'active' AND c.author_key <> ''"
                ") GROUP BY platform_key", (run_id, run_id))},
        "removed_threads": int(scalar(
            "SELECT COUNT(*) FROM threads WHERE run_id = ? AND status = 'removed'", (run_id,))),
        "removed_comments": int(scalar(
            "SELECT COUNT(*) FROM comments c JOIN threads t ON t.id = c.thread_id "
            "WHERE t.run_id = ? AND c.status = 'removed'", (run_id,))),
        "translations": int(scalar(
            "SELECT COUNT(*) FROM translations tr WHERE (tr.entity_kind = 'thread' AND tr.entity_id IN "
            "(SELECT id FROM threads WHERE run_id = ?)) OR (tr.entity_kind = 'comment' AND "
            "tr.entity_id IN (SELECT c.id FROM comments c JOIN threads t ON t.id = c.thread_id "
            "WHERE t.run_id = ?))", (run_id, run_id))),
        "findings": [dict(r) for r in rows(
            "SELECT * FROM findings WHERE run_id = ? ORDER BY game_id IS NULL, game_id, id", (run_id,))],
        "oldest_collected_at": scalar(
            "SELECT MIN(collected_at) FROM threads WHERE run_id = ? AND status = 'active'", (run_id,)),
        "newest_collected_at": scalar(
            "SELECT MAX(collected_at) FROM threads WHERE run_id = ? AND status = 'active'", (run_id,)),
    }
    # Tags become readable here: how much active evidence each label covers,
    # and how many distinct authors wrote it — the count a theme ranking needs.
    tags: list[dict[str, Any]] = []
    for tag in rows("SELECT * FROM evidence_tags WHERE run_id = ? ORDER BY id", (run_id,)):
        links = rows(
            "SELECT l.entity_kind, l.entity_id, "
            "CASE WHEN l.entity_kind = 'thread' THEN "
            "  (SELECT status FROM threads WHERE id = l.entity_id) "
            "ELSE (SELECT status FROM comments WHERE id = l.entity_id) END AS status "
            "FROM evidence_tag_links l WHERE l.tag_id = ?", (tag["id"],))
        active = [(r["entity_kind"], int(r["entity_id"])) for r in links if r["status"] == "active"]
        authors: set[tuple[str, str]] = set()
        thread_ids = [eid for kind, eid in active if kind == "thread"]
        comment_ids = [eid for kind, eid in active if kind == "comment"]
        if thread_ids:
            marks = ",".join("?" * len(thread_ids))
            for r in rows(f"SELECT platform_key, author_key FROM threads WHERE id IN ({marks}) "
                          "AND author_key <> ''", tuple(thread_ids)):
                authors.add((r["platform_key"], r["author_key"]))
        if comment_ids:
            marks = ",".join("?" * len(comment_ids))
            for r in rows(f"SELECT platform_key, author_key FROM comments WHERE id IN ({marks}) "
                          "AND author_key <> ''", tuple(comment_ids)):
                authors.add((r["platform_key"], r["author_key"]))
        item = dict(tag)
        item["evidence_count"] = len(active)
        item["distinct_authors"] = len(authors)
        tags.append(item)
    stats["tags"] = tags
    for finding in stats["findings"]:
        links = rows(
            "SELECT fe.entity_kind, fe.entity_id, fe.role, "
            "CASE WHEN fe.entity_kind = 'thread' THEN (SELECT status FROM threads WHERE id = fe.entity_id) "
            "ELSE (SELECT status FROM comments WHERE id = fe.entity_id) END AS status "
            "FROM finding_evidence fe WHERE fe.finding_id = ?", (finding["id"],))
        finding["stale_evidence"] = sum(1 for link in links if link["status"] != "active")
        finding["platforms"] = loads(finding["platforms_json"], [])
        finding["languages"] = loads(finding["languages_json"], [])
        del finding["platforms_json"], finding["languages_json"]
    covered = {f["dimension"] for f in stats["findings"]}
    stats["dimensions_without_findings"] = [d for d in DIMENSIONS if d not in covered]
    return stats


# ---------------------------------------------------------------- helpers

def _row(conn: sqlite3.Connection, table: str, row_id: int, label: str) -> sqlite3.Row:
    row = conn.execute(f"SELECT * FROM {table} WHERE id = ?", (int(row_id),)).fetchone()
    if not row:
        raise RepositoryError(f"{label} {row_id} 不存在")
    return row


def _run(conn: sqlite3.Connection, run_id: int) -> sqlite3.Row:
    return _row(conn, "research_runs", run_id, "研究任务")


def _id(conn: sqlite3.Connection, table: str, column: str, value: Any,
        label: str = "记录") -> int:
    row = conn.execute(f"SELECT id FROM {table} WHERE {column} = ?", (value,)).fetchone()
    if not row:
        raise RepositoryError(f"{label} {value!r} 不存在")
    return int(row["id"])


def _id2(conn: sqlite3.Connection, table: str, where: str, args: tuple) -> int:
    return int(conn.execute(f"SELECT id FROM {table} WHERE {where}", args).fetchone()[0])
