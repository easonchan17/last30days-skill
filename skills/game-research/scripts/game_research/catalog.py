"""Category inventory: discover, stage and adopt candidate games.

The workflow this supports is inventory-first: enumerate widely, measure
cheaply, rank, and only then pick the games worth a deep read.

- ``search`` asks the store's keyword search across several seed terms and
  dedupes the results — a discovery aid whose output includes DLC and
  unrelated name matches that the analyst filters;
- ``import`` stages verified rows into ``games`` with ``status =
  'candidate'`` (release date checked through the app-details endpoint);
- ``promote`` / ``drop`` flip the status; only the analyst's judgement
  moves a game in or out of the study, never an automatic rule.
"""

from __future__ import annotations

import sqlite3
from typing import Any, Callable

from . import repository as repo, transport
from .metrics import _iso_release
from .sources import steam

JSONFetch = Callable[..., dict[str, Any]]

SUSPECT_MARKERS = ("pack", "soundtrack", "ost", "demo", "dlc", "edition", "bundle", "skin",
                   "art book", "guide", "beta", "test", "playtest", "expansion", "extension",
                   "升级包", "资料片", "原声", "试玩", "扩展")


def search(fetch: JSONFetch | None = None, *, terms: list[str], cc: str = "US",
           limit_per_term: int = 25) -> dict[str, Any]:
    """Cross-term store search, deduped by appid; suspicious names are flagged."""
    real_fetch = fetch or transport.fetch_json
    seen: dict[int, dict[str, Any]] = {}
    for term in terms:
        for item in steam.store_search(real_fetch, term, cc=cc, limit=limit_per_term):
            existing = seen.setdefault(item["appid"], dict(item))
            existing.setdefault("matched", []).append(term)
    results = sorted(seen.values(), key=lambda r: (-len(r.get("matched", [])), r["name"]))
    for row in results:
        haystack = row["name"].lower()
        row["suspect"] = any(marker in haystack for marker in SUSPECT_MARKERS)
    return {"terms": terms, "count": len(results), "items": results}


def render_search(result: dict[str, Any]) -> str:
    out = [f"# 商店关键词搜索：{'、'.join(result['terms'])}", "",
           f"去重后 {result['count']} 个结果。标 ⚠ 的是名字疑似资料片/原声/试玩等，不是完整游戏；"
           "是否属于类目由你判断，工具不自动过滤。", ""]
    out += ["| AppID | 名称 | 匹配词 | 定价 |", "|---|---|---|---|"]
    for row in result["items"]:
        flag = "⚠ " if row["suspect"] else ""
        price = (f"{row['price_final'] / 100:.2f} {row['currency']}"
                 if row.get("price_final") is not None else "免费/未知")
        out.append(f"| {row['appid']} | {flag}{row['name']} | "
                   f"{'、'.join(row.get('matched', []))} | {price} |")
    return "\n".join(out) + "\n"


def import_candidates(conn: sqlite3.Connection, category_key: str, entries: list[dict[str, Any]],
                      *, fetch: JSONFetch | None = None) -> dict[str, Any]:
    """Stage candidate rows from ``[{appid, reason?}]``; the store's own name and
    release date are fetched and recorded, so an import never trusts the
    caller's spelling of a game's name. A game that already exists keeps its
    current status — an import never demotes an adopted study subject."""
    real_fetch = fetch or transport.fetch_json
    category_id = repo._id(conn, "game_categories", "key", category_key, "游戏类型")
    imported: list[dict[str, Any]] = []
    for entry in entries:
        appid = int(entry.get("appid") or 0)
        if not appid:
            raise repo.RepositoryError("每条候选都需要 appid")
        details = steam.fetch_app_details(real_fetch, appid, language="schinese")
        if not details or details.get("type") != "game":
            imported.append({"appid": appid, "status": "skipped",
                             "note": "商店无此 AppID 或不是游戏本体（可能是 DLC/硬件）"})
            continue
        name = str(details["name"])
        existing = conn.execute(
            "SELECT id, status FROM games WHERE category_id = ? AND name_official = ?",
            (category_id, name)).fetchone()
        if existing:
            imported.append({"appid": appid, "game_id": int(existing["id"]), "name": name,
                             "status": str(existing["status"]), "note": "已存在，状态保持不变"})
            continue
        reason = str(entry.get("reason") or "")
        game_id = repo.add_game(conn, category_key=category_key, name_official=name,
                                steam_appid=appid, selection_reason=reason)
        conn.execute("UPDATE games SET status = 'candidate' WHERE id = ?", (game_id,))
        conn.execute(
            "INSERT INTO game_metrics (game_id, metric, language, period, value, captured_at, caveat) "
            "VALUES (?, 'release_date', '', '', ?, ?, 'catalog import 时核实的商店信息') "
            "ON CONFLICT (game_id, metric, language, period) DO NOTHING",
            (game_id, _iso_release(str(details.get("release_date") or "")), repo.utcnow()))
        imported.append({"appid": appid, "game_id": int(game_id), "name": name,
                         "status": "candidate", "release_date": str(details.get("release_date") or "")})
    conn.commit()
    return {"imported": imported}


def set_status(conn: sqlite3.Connection, game_id: int, status: str, *, reason: str = "") -> str:
    """Flip a game between ``adopted`` / ``candidate`` / ``excluded``."""
    if status not in ("adopted", "candidate", "excluded"):
        raise repo.RepositoryError("状态只能是 adopted、candidate 或 excluded")
    repo.get_game(conn, game_id)
    conn.execute("UPDATE games SET status = ? WHERE id = ?", (status, game_id))
    if reason:
        conn.execute("UPDATE games SET selection_reason = ? WHERE id = ?", (reason, game_id))
    conn.commit()
    return status


def render_list(conn: sqlite3.Connection, *, category_key: str | None = None) -> str:
    """The inventory: every game with its status and whatever metrics exist."""
    if category_key:
        rows = conn.execute(
            "SELECT g.*, c.name_zh AS category FROM games g "
            "JOIN game_categories c ON c.id = g.category_id WHERE c.key = ? "
            "ORDER BY g.status, g.id", (category_key,)).fetchall()
    else:
        rows = conn.execute(
            "SELECT g.*, c.name_zh AS category FROM games g "
            "JOIN game_categories c ON c.id = g.category_id ORDER BY g.status, g.id").fetchall()
    label = {"adopted": "研究对象", "candidate": "候选", "excluded": "已排除"}
    out = ["# 类目成员清单", "",
           "| 编号 | 状态 | 游戏 | 类别 | AppID | 上线 | 累计评价 |", "|---|---|---|---|---|---|---|"]
    for row in rows:
        metrics_row = conn.execute(
            "SELECT SUM(CAST(value AS INTEGER)) AS total FROM game_metrics "
            "WHERE game_id = ? AND metric = 'reviews_lifetime'", (row["id"],)).fetchone()
        release = conn.execute(
            "SELECT value FROM game_metrics WHERE game_id = ? AND metric = 'release_date'",
            (row["id"],)).fetchone()
        total = metrics_row["total"] if metrics_row and metrics_row["total"] is not None else None
        out.append(f"| {row['id']} | {label.get(row['status'], row['status'])} | "
                   f"{row['name_official']} | {row['category']} | {row['steam_appid'] or '—'} | "
                   f"{release['value'] if release else '—'} | {f'{total:,}' if total else '—'} |")
    return "\n".join(out) + "\n"
