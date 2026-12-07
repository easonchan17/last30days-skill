"""Heat ranking: turn stored metrics into a ranked category table, offline.

Reads ``game_metrics`` (populated by ``metrics steam``) plus the evidence
store's own per-game positivity, and renders one ranked Markdown table.
No network at render time.

The rules are written here on purpose, so a reader can challenge them:

- 排序：近一年（窗口）评价总量降序，其次当前在线人数；
- 规模档：按累计评价（三语合计）分四档；
- 势头档：按窗口评价量分四档；
- 口碑档：按证据库内带正负标记的评价占比（样本 <30 条不出档）；
- 用户量区间：累计评价 × [20, 50]——行业经验系数，只作量级参考。
"""

from __future__ import annotations

import sqlite3
from typing import Any

ESTIMATE_LOW, ESTIMATE_HIGH = 20, 50


def _scale_tier(total: int) -> str:
    if total >= 300_000:
        return "标杆级"
    if total >= 50_000:
        return "成熟级"
    if total >= 10_000:
        return "站稳级"
    return "长尾级"


def _momentum_tier(window_total: int) -> str:
    if window_total >= 5_000:
        return "高热"
    if window_total >= 1_000:
        return "活跃"
    if window_total >= 200:
        return "温"
    return "冷"


def _positivity_tier(rated: int, ratio: float | None) -> str:
    if rated < 30 or ratio is None:
        return "样本不足"
    if ratio >= 0.95:
        return "优秀"
    if ratio >= 0.85:
        return "健康"
    if ratio >= 0.75:
        return "警示"
    return "危险"


def heat_rows(conn: sqlite3.Connection, *, window_days: int = 365,
              game_ids: list[int] | None = None) -> list[dict[str, Any]]:
    """One row per game that has metrics, ranked by window volume."""
    ids = game_ids
    if ids is None:
        ids = [int(r["id"]) for r in conn.execute("SELECT id FROM games ORDER BY id")]
    rows: list[dict[str, Any]] = []
    for game_id in ids:
        game = conn.execute("SELECT * FROM games WHERE id = ?", (game_id,)).fetchone()
        if not game:
            continue
        metrics: dict[tuple[str, str], dict[str, str]] = {}
        for r in conn.execute("SELECT * FROM game_metrics WHERE game_id = ?", (game_id,)):
            metrics[(r["metric"], r["language"])] = dict(r)
        lifetime = sum(int(v["value"]) for (m, _l), v in metrics.items() if m == "reviews_lifetime")
        window = sum(int(v["value"]) for (m, _l), v in metrics.items() if m == "reviews_window")
        players = metrics.get(("concurrent_players", ""))
        release = metrics.get(("release_date", ""))
        rated = conn.execute(
            "SELECT COUNT(*) AS n, "
            "SUM(CASE WHEN json_extract(stats_json,'$.voted_up')=1 THEN 1 ELSE 0 END) AS pos "
            "FROM threads WHERE game_id = ? AND platform_key = 'steam' "
            "AND json_extract(stats_json,'$.voted_up') IS NOT NULL AND status = 'active'",
            (game_id,)).fetchone()
        ratio = (float(rated["pos"]) / int(rated["n"])) if rated["n"] else None
        rows.append({
            "game_id": game_id,
            "name": game["name_official"],
            "status": str(game["status"]) if "status" in game.keys() else "adopted",
            "release_date": release["value"] if release else "未采集",
            "lifetime": lifetime,
            "window": window,
            "players": int(players["value"]) if players else None,
            "players_at": players["captured_at"][:16] if players else "",
            "rated": int(rated["n"]),
            "positivity": round(ratio, 4) if ratio is not None else None,
            "captured": max((v["captured_at"][:16] for v in metrics.values()), default=""),
        })
    rows.sort(key=lambda r: (r["window"], r["players"] or 0), reverse=True)
    return rows


def render(conn: sqlite3.Connection, *, window_days: int = 365,
           game_ids: list[int] | None = None) -> str:
    rows = heat_rows(conn, window_days=window_days, game_ids=game_ids)
    out = ["# 类目热度榜", "",
           f"排序：近一年（{window_days} 天）评价总量，其次当前在线。"
           "用户量区间 = 累计评价 × [20, 50]，行业经验系数，只作量级参考。"
           "口碑档基于证据库内带正负标记的 Steam 评价（样本 <30 条不出档）。", ""]
    if not rows:
        out.append("暂无指标。先运行 `metrics steam --game <编号>` 采集。")
        return "\n".join(out) + "\n"
    out += ["| 排名 | 游戏 | 状态 | 上线 | 累计评价 | 近一年评价 | 此刻在线 | 用户量估算 | 规模/势头 | 口碑 |",
            "|---|---|---|---|---|---|---|---|---|---|"]
    status_label = {"adopted": "研究对象", "candidate": "候选", "excluded": "已排除"}
    for rank, r in enumerate(rows, 1):
        estimate = (f"{r['lifetime'] * ESTIMATE_LOW:,} ~ {r['lifetime'] * ESTIMATE_HIGH:,}"
                    if r["lifetime"] else "—")
        out.append(
            f"| {rank} | {r['name']} | {status_label.get(r['status'], r['status'])} | "
            f"{r['release_date']} | {r['lifetime']:,} | "
            f"{r['window']:,} | {r['players'] or '—'} | {estimate} | "
            f"{_scale_tier(r['lifetime'])} / {_momentum_tier(r['window'])} | "
            f"{_positivity_tier(r['rated'], r['positivity'])}"
            + (f"（{r['positivity'] * 100:.1f}%/{r['rated']} 条）" if r["positivity"] is not None else "")
            + " |")
    out += ["", f"指标采集时间：{rows[0]['captured'] or '—'}（每行的在线数为各自采集时刻的瞬时值）。"]
    return "\n".join(out) + "\n"
