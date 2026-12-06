"""Manual evidence entry and the JSON importers behind the CLI.

Manual entry is the only route by which evidence from ``manual`` platforms
(Reddit, Bilibili, NGA, 贴吧, 小黑盒, 3DM, 机核, TapTap) enters the store: the
researcher reads the page and supplies the text. Nothing here performs a
network request.
"""

from __future__ import annotations

import hashlib
import sqlite3
from typing import Any

from . import repository as repo
from .queries import normalize_language
from .sources import check_manual_url

MANUAL_ACCESS = "人工录入（研究者在浏览器中阅读后抄录）"
KINDS = ("thread", "comment")


class EntryError(ValueError):
    """A batch item is invalid; the message names the item."""


def _item(raw: Any, index: int) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise EntryError(f"第 {index + 1} 条不是对象")
    return raw


def _digest(*parts: str) -> str:
    return hashlib.sha1("\x00".join(parts).encode("utf-8")).hexdigest()[:20]


def _validated(entries: list[Any]) -> list[dict[str, Any]]:
    """Check a whole batch before anything is written; returns the normalised entries.

    Validation covers every entry and every cross-entry reference, so a bad
    item anywhere in the batch leaves the store untouched.
    """
    batch: list[dict[str, Any]] = []
    refs: set[str] = set()
    for index, raw in enumerate(entries):
        item = _item(raw, index)
        where = f"第 {index + 1} 条"
        platform_key = str(item.get("platform") or "").strip()
        url = str(item.get("url") or "").strip()
        kind = str(item.get("kind") or "thread").strip().lower()
        text = str(item.get("text") or "")  # stored exactly as supplied
        if not url:
            raise EntryError(f"{where} 缺少 url")
        check_manual_url(platform_key, url)  # unknown platform or foreign host
        if kind not in KINDS:
            raise EntryError(f"{where} 的 kind 只能是 thread 或 comment")
        if not text.strip():
            raise EntryError(f"{where} 缺少原文 text")
        language = normalize_language(str(item["language"])) if item.get("language") else ""
        ref = str(item.get("ref") or f"{kind}-{index}")
        parent_ref = str(item.get("parent") or "")
        if ref in refs:
            raise EntryError(f"{where} 的 ref「{ref}」与本批前面的条目重复")
        refs.add(ref)
        if parent_ref and not any(entry["ref"] == parent_ref for entry in batch):
            raise EntryError(f"{where} 引用的 parent「{parent_ref}」在它之前不存在")
        if parent_ref and kind != "comment":
            raise EntryError(f"{where}：只有评论才能指定 parent")
        batch.append({
            "platform": platform_key, "url": url, "kind": kind, "text": text, "language": language,
            "ref": ref, "parent_ref": parent_ref, "thread_ref": str(item.get("thread") or ""),
            "title": str(item.get("title") or ""), "thread_title": str(item.get("thread_title") or ""),
            "text_zh": str(item.get("text_zh") or ""), "model": str(item.get("model") or "manual"),
            "author": str(item.get("author") or ""), "community": str(item.get("community") or ""),
            "published_at": item.get("published_at"), "note": str(item.get("note") or ""),
        })
    for entry in batch:
        if entry["thread_ref"] and entry["thread_ref"] not in refs:
            raise EntryError(f"条目「{entry['ref']}」引用的 thread「{entry['thread_ref']}」不存在")
    return batch


def import_evidence(conn: sqlite3.Connection, run_id: int, entries: list[Any], *,
                    game_id: int | None = None) -> dict[str, Any]:
    """Store a batch of manually collected evidence.

    Entry fields: ``platform``, ``url``, ``kind`` (thread | comment), ``text``,
    and optionally ``ref`` / ``parent`` (to link a reply to an earlier entry of
    the same batch), ``thread`` (the ``ref`` of the thread a comment belongs
    to), ``thread_title``, ``title``, ``text_zh``, ``author``, ``published_at``,
    ``language``, ``community``, ``note``. Returns the ids keyed by ``ref``.

    The batch is validated as a whole first: one invalid entry, or a broken
    ``parent`` / ``thread`` reference, rejects the batch and nothing is stored.
    """
    repo._run(conn, run_id)
    if game_id is not None:
        repo.get_game(conn, game_id)
    batch = _validated(entries)
    created: dict[str, dict[str, Any]] = {}
    warnings: list[str] = []
    for entry in batch:
        kind, platform_key, url = entry["kind"], entry["platform"], entry["url"]
        source_id = repo.add_source(
            conn, run_id, platform_key, "manual", game_id=game_id, url=url,
            access_method=MANUAL_ACCESS, completeness="manual", notes=entry["note"])

        # A comment must hang off a thread: the one it names, the one its
        # parent belongs to, the last thread entered for the same URL, or a
        # shell holding the link only.
        thread_id: int | None = None
        if kind == "comment":
            if entry["thread_ref"] and entry["thread_ref"] in created:
                thread_id = created[entry["thread_ref"]]["thread"]
            elif entry["parent_ref"] and entry["parent_ref"] in created:
                thread_id = created[entry["parent_ref"]]["thread"]
            if thread_id is None:
                shell = conn.execute(
                    "SELECT id FROM threads WHERE run_id = ? AND url = ? ORDER BY id DESC LIMIT 1",
                    (run_id, url)).fetchone()
                thread_id = int(shell["id"]) if shell else None
            if thread_id is None:
                thread_id, _ = repo.upsert_thread(
                    conn, run_id=run_id, source_id=source_id, platform_key=platform_key,
                    kind="thread", external_id=f"manual:{_digest(platform_key, url, 'shell')}",
                    url=url, title=entry["thread_title"], body_text="",
                    community=entry["community"], access_method=MANUAL_ACCESS)
                warnings.append(f"条目「{entry['ref']}」没有对应的帖子，已建立只含链接的帖子记录")
        # A reply points at an earlier comment; naming the thread itself means
        # "a comment on this thread", i.e. a top-level comment.
        parent_external_id = ""
        if entry["parent_ref"] and created[entry["parent_ref"]]["kind"] == "comment":
            parent_external_id = created[entry["parent_ref"]]["external_id"]
        external_id = f"manual:{_digest(platform_key, url, entry['ref'], kind)}"
        if kind == "thread":
            entity_id, made = repo.upsert_thread(
                conn, run_id=run_id, source_id=source_id, platform_key=platform_key,
                kind="thread", external_id=external_id, url=url, title=entry["title"],
                body_text=entry["text"], community=entry["community"], author_id=None,
                author_display=entry["author"], published_at=entry["published_at"],
                language=entry["language"], access_method=MANUAL_ACCESS)
            thread_id = entity_id
        else:
            entity_id, made = repo.upsert_comment(
                conn, thread_id=thread_id, platform_key=platform_key, external_id=external_id,
                body_text=entry["text"], parent_external_id=parent_external_id, url=url,
                author_id=None, author_display=entry["author"],
                published_at=entry["published_at"], language=entry["language"])
        created[entry["ref"]] = {"kind": kind, "id": entity_id, "thread": thread_id,
                                 "external_id": external_id}
        if not made:
            warnings.append(f"条目「{entry['ref']}」内容已存在，已按本次录入更新")
        if entry["text_zh"]:
            repo.add_translation(conn, entity_kind=kind, entity_id=entity_id,
                                 target_language="zh-CN", text=entry["text_zh"],
                                 model=entry["model"])
        repo.link_replies(conn, thread_id)
    return {"imported": len(created), "items": created, "warnings": warnings}


def import_questions(conn: sqlite3.Connection, run_id: int, items: list[Any]) -> list[int]:
    ids: list[int] = []
    for index, raw in enumerate(items):
        item = _item(raw, index)
        try:
            ids.append(repo.add_question(
                conn, run_id, dimension=str(item.get("dimension") or ""),
                text_zh=str(item.get("text_zh") or ""), text_en=str(item.get("text_en") or ""),
                game_id=item.get("game_id")))
        except (repo.RepositoryError, ValueError) as exc:
            raise EntryError(f"第 {index + 1} 条研究问题：{exc}") from exc
    return ids


def import_queries(conn: sqlite3.Connection, run_id: int, items: list[Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for index, raw in enumerate(items):
        item = _item(raw, index)
        try:
            query_id, created, warnings = repo.add_query(
                conn, run_id, language=str(item.get("language") or ""),
                text=str(item.get("text") or ""), game_id=item.get("game_id"),
                question_id=item.get("question_id"), intent=str(item.get("intent") or "discovery"),
                origin=str(item.get("origin") or "model"))
        except (repo.RepositoryError, ValueError) as exc:
            raise EntryError(f"第 {index + 1} 条搜索词：{exc}") from exc
        out.append({"id": query_id, "created": created, "warnings": warnings})
    return out


def import_translations(conn: sqlite3.Connection, items: list[Any]) -> int:
    for index, raw in enumerate(items):
        item = _item(raw, index)
        try:
            repo.add_translation(
                conn, entity_kind=str(item.get("kind") or "comment"), entity_id=int(item["id"]),
                target_language="zh-CN", text=str(item.get("text") or ""),
                model=str(item.get("model") or ""))
        except (repo.RepositoryError, ValueError, KeyError, TypeError) as exc:
            raise EntryError(f"第 {index + 1} 条翻译：{exc}") from exc
    return len(items)


def import_findings(conn: sqlite3.Connection, run_id: int, items: list[Any]) -> list[int]:
    ids: list[int] = []
    for index, raw in enumerate(items):
        item = _item(raw, index)
        evidence = []
        for link in item.get("evidence") or []:
            if not isinstance(link, dict):
                raise EntryError(f"第 {index + 1} 条发现的证据引用必须是对象")
            evidence.append({
                "kind": link.get("kind") or link.get("entity_kind"),
                "id": link.get("id", link.get("entity_id")),
                "role": link.get("role") or "support",
                "note": link.get("note") or "",
            })
        try:
            ids.append(repo.add_finding(
                conn, run_id, dimension=str(item.get("dimension") or ""),
                statement_zh=str(item.get("statement_zh") or ""), evidence=evidence,
                game_id=item.get("game_id"), period_start=item.get("period_start"),
                period_end=item.get("period_end"),
                confidence_basis=str(item.get("confidence_basis") or ""),
                ai_reasoning=str(item.get("ai_reasoning") or ""),
                player_explicit=bool(item.get("player_explicit"))))
        except (repo.RepositoryError, ValueError) as exc:
            raise EntryError(f"第 {index + 1} 条发现：{exc}") from exc
    return ids
