"""Render the Chinese research report from the evidence store.

The report is assembled only from what is stored: findings and the evidence
they link to, the research design, and coverage numbers. Every claim carries
its quotes, translations, links and collection metadata, so a reader can trace
it back. Sections without findings say so instead of being filled.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from . import repository as repo
from .queries import DIMENSIONS
from .sources import PLATFORMS

SECTION_FOR_DIMENSION = {
    "purchase_motivation": 4, "gameplay_preference": 5,
    "engagement": 6, "retention": 6, "replayability": 6,
    "boredom": 7, "repetition": 7, "frustration": 7,
    "churn": 8, "improvement": 9,
}
SECTION_TITLES = {
    1: "研究概述", 2: "游戏类型界定", 3: "代表游戏选择", 4: "玩家购买动机",
    5: "玩家最喜欢的玩法", 6: "玩家持续游玩的原因", 7: "玩家不喜欢的体验",
    8: "玩家停止游玩的原因", 9: "玩家改进建议", 10: "跨游戏比较",
    11: "研究局限", 12: "原始证据附录",
}
DIMENSION_GROUPS = {
    4: ("purchase_motivation",), 5: ("gameplay_preference",),
    6: ("engagement", "retention", "replayability"),
    7: ("boredom", "repetition", "frustration"),
    8: ("churn",), 9: ("improvement",),
}
MAX_QUOTES_PER_FINDING = 12
BIAS_REMINDERS = (
    "高互动帖子不代表全部玩家：热门帖和热评更容易被采集到。",
    "单一平台不代表全球玩家：各平台的用户构成不同。",
    "英文社区不代表所有语言玩家：语言覆盖见上表。",
    "新游戏与长期运营游戏的讨论不能混为一谈：注意每条证据的发布时间。",
    "搜索词决定了能看到什么：检索到的帖子数量不等于讨论总量。",
    "帖子数量不等于玩家人数，单条评论不等于群体共识。",
)


def _excerpt(text: str, limit: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _quote(text: str) -> str:
    lines = (text or "").strip().splitlines() or [" "]
    return "\n".join("> " + line.rstrip() for line in lines)


def _cell(text: Any) -> str:
    return str(text if text not in (None, "") else "—").replace("|", "\\|").replace("\n", " ")


def render_report(conn: sqlite3.Connection, run_id: int, *,
                  max_quotes: int = MAX_QUOTES_PER_FINDING, appendix_chars: int = 400) -> str:
    stats = repo.run_stats(conn, run_id)
    run = stats["run"]
    games = {int(game["id"]): game for game in stats["games"]}
    out: list[str] = [f"# {run['title']}：玩家研究报告", ""]
    out.append(_overview_line(run, stats))
    out += ["", f"## 1. {SECTION_TITLES[1]}", ""]
    out += _overview(conn, run_id, stats, games)
    out += ["", f"## 2. {SECTION_TITLES[2]}", "", _category(conn, run)]
    out += ["", f"## 3. {SECTION_TITLES[3]}", "", _games(games)]
    for section in range(4, 10):
        out += ["", f"## {section}. {SECTION_TITLES[section]}", ""]
        out += _findings_section(conn, stats, games, section, max_quotes)
    out += ["", f"## 10. {SECTION_TITLES[10]}", ""]
    cross = [f for f in stats["findings"] if f["game_id"] is None]
    if not cross:
        out.append("本节暂无发现。各款游戏需先独立研究，再比较共性与差异；没有证据时不写结论。")
    for finding in cross:
        out += _finding_block(conn, finding, None, max_quotes)
    out += ["", f"## 11. {SECTION_TITLES[11]}", ""] + _limitations(conn, run_id, stats, games)
    out += ["", f"## 12. {SECTION_TITLES[12]}", ""]
    out.append("以下为本次研究保存的全部有效证据（原文较长时截断，完整原文在证据库中）。")
    out += _appendix(conn, run_id, appendix_chars)
    return "\n".join(out).rstrip() + "\n"


def _overview_line(run: dict[str, Any], stats: dict[str, Any]) -> str:
    window = f"最近 {run['window_days']} 天" if run.get("window_days") else "不限时间"
    status = "已完成" if run["status"] == "finished" else "进行中"
    return (f"> 研究任务 #{run['id']} · {status} · 开始于 {run['started_at']} · "
            f"研究窗口：{window} · 生成时间：{repo.utcnow()}")


def _overview(conn: sqlite3.Connection, run_id: int, stats: dict[str, Any], games: dict[int, Any]) -> list[str]:
    lines = [f"研究主题：{stats['run']['title']}。"]
    if stats["run"].get("notes"):
        lines.append(f"备注：{stats['run']['notes']}")
    lines += ["", "**采集概况**", "", "| 平台 | 帖子 / 视频 / 评价 | 评论与回复 | 独立作者数 | 访问方式 |",
              "|---|---|---|---|---|"]
    platforms = sorted(set(stats["threads_by_platform"]) | set(stats["comments_by_platform"]))
    for key in platforms:
        lines.append(
            f"| {PLATFORMS[key].name} | {stats['threads_by_platform'].get(key, 0)} | "
            f"{stats['comments_by_platform'].get(key, 0)} | "
            f"{_cell(stats['distinct_authors_by_platform'].get(key))} | "
            f"{_cell(_access_methods(conn, run_id, key))} |")
    if not platforms:
        lines.append("| （尚无证据） | 0 | 0 | — | — |")
    lines += ["", f"研究问题 {stats['questions']} 条，搜索词 {stats['queries_total']} 条，"
              f"研究发现 {len(stats['findings'])} 条。"]
    tags = stats.get("tags") or []
    if tags:
        lines += ["", "**证据标签**", "",
                  "| 标签 | 维度 | 倾向 | 关联证据 | 独立作者 |", "|---|---|---|---|---|"]
        for tag in tags:
            polarity = {"support": "支持", "oppose": "反对", "neutral": "中性"}.get(tag["polarity"], "—")
            dimension = DIMENSIONS[tag["dimension"]][0] if tag["dimension"] else "—"
            lines.append(
                f"| {tag['name']} | {dimension} | {polarity} | {tag['evidence_count']} | "
                f"{tag['distinct_authors'] if tag['distinct_authors'] else '—'} |")
        lines.append("")
        lines.append("标签统计只计入仍然在线的证据；「独立作者」按作者哈希计数，帖子数量不等于玩家人数。")
    return lines


def _access_methods(conn: sqlite3.Connection, run_id: int, platform_key: str) -> str:
    rows = conn.execute(
        "SELECT DISTINCT t.access_method AS m FROM threads t WHERE t.run_id = ? AND t.platform_key = ? "
        "AND t.status = 'active'", (run_id, platform_key)).fetchall()
    return "；".join(sorted({str(r["m"]) for r in rows}))


def _category(conn: sqlite3.Connection, run: dict[str, Any]) -> str:
    if not run.get("category_id"):
        return "尚未界定游戏类型。请先用 `category add` 登记类型的定义、核心特征、边界和分类依据。"
    row = conn.execute("SELECT * FROM game_categories WHERE id = ?", (run["category_id"],)).fetchone()
    if not row:
        return "游戏类型记录不存在。"
    traits = repo.loads(row["core_traits_json"], [])
    lines = [f"**类型**：{row['name_zh']}（`{row['key']}`）", ""]
    if row["definition"]:
        lines += [f"- **类型定义**：{row['definition']}"]
    if traits:
        lines.append("- **核心特征**：" + "；".join(traits))
    if row["boundaries"]:
        lines.append(f"- **类型边界**：{row['boundaries']}")
    for label, column in (("相邻类型", "adjacent_genres_json"), ("交叉类型", "cross_genres_json")):
        values = repo.loads(row[column], [])
        if values:
            lines.append(f"- **{label}**：" + "；".join(values))
    if row["classification_basis"]:
        lines.append(f"- **分类依据**：{row['classification_basis']}")
    return "\n".join(lines)


def _games(games: dict[int, Any]) -> str:
    if not games:
        return "尚未选择代表游戏。"
    lines: list[str] = []
    for game in games.values():
        names = repo.loads(game["names_json"], {})
        other = [v for v in names.get("aliases", []) if v] + [v for v in names.get("abbreviations", []) if v]
        localized = [f"{k}：{v}" for k, v in (names.get("localized") or {}).items() if v]
        lines.append(f"**{game['name_official']}**（游戏 #{game['id']}）")
        if localized:
            lines.append(f"- 当地语言名称：{'；'.join(localized)}")
        if other:
            lines.append(f"- 别名与缩写：{'；'.join(other)}")
        if game["steam_appid"]:
            lines.append(f"- Steam AppID：{game['steam_appid']}")
        if game["selection_reason"]:
            lines.append(f"- 入选理由：{game['selection_reason']}")
        lines.append("")
    return "\n".join(lines).rstrip()


def _findings_section(conn: sqlite3.Connection, stats: dict[str, Any], games: dict[int, Any],
                      section: int, max_quotes: int) -> list[str]:
    dimensions = DIMENSION_GROUPS[section]
    lines: list[str] = []
    if section == 9:
        lines.append("本节区分两类内容：**玩家明确提出的建议**，以及**由证据推导出的建议**（已标注）。")
        lines.append("")
    for game_id, game in ((gid, games.get(gid)) for gid in sorted(games)):
        mine = [f for f in stats["findings"] if f["game_id"] == game_id and f["dimension"] in dimensions]
        if not mine:
            continue
        lines += [f"### {game['name_official']}", ""]
        for finding in mine:
            lines += _finding_block(conn, finding, game_id, max_quotes)
    if not lines:
        names = "、".join(DIMENSIONS[d][0] for d in dimensions)
        return [f"本节暂无发现（{names}）。证据不足时不强行得出结论；可补充搜索词、增加语言或改用人工录入。", ""]
    return lines


def _finding_block(conn: sqlite3.Connection, finding: dict[str, Any], game_id: int | None,
                   max_quotes: int) -> list[str]:
    label = DIMENSIONS[finding["dimension"]][0]
    lines = [f"#### {label}：{finding['statement_zh']}", ""]
    notes = [f"支持证据 {finding['pro_count']} 条", f"反对证据 {finding['con_count']} 条"]
    if finding["languages"]:
        notes.append("语言：" + "、".join(finding["languages"]))
    if finding["period_start"] or finding["period_end"]:
        notes.append(f"证据时间：{finding['period_start'] or '…'} 至 {finding['period_end'] or '…'}")
    if finding["player_explicit"]:
        notes.append("玩家明确提出的建议")
    if finding["stale_evidence"]:
        notes.append(f"⚠ {finding['stale_evidence']} 条证据已在平台上删除，无法复核")
    lines.append("（" + "；".join(notes) + "）")
    lines.append("")
    if finding["confidence_basis"]:
        lines.append(f"可信度依据：{finding['confidence_basis']}")
    if finding["ai_reasoning"]:
        lines.append(f"AI 推断说明：{finding['ai_reasoning']}")
    lines.append("")
    links = conn.execute(
        "SELECT fe.*, CASE WHEN fe.entity_kind = 'thread' THEN (SELECT status FROM threads WHERE id = fe.entity_id) "
        "ELSE (SELECT status FROM comments WHERE id = fe.entity_id) END AS status "
        "FROM finding_evidence fe WHERE fe.finding_id = ? "
        "ORDER BY CASE fe.role WHEN 'oppose' THEN 0 WHEN 'support' THEN 1 ELSE 2 END, fe.rowid",
        (finding["id"],)).fetchall()
    shown = 0
    for link in links:
        if link["status"] != "active":
            lines.append(f"- （已删除的{('帖子' if link['entity_kind'] == 'thread' else '评论')}，"
                         f"编号 {link['entity_kind']}/{link['entity_id']}，原文不可再提供）")
            continue
        if shown >= max_quotes:
            continue
        shown += 1
        lines += _evidence_block(conn, link["entity_kind"], int(link["entity_id"]), str(link["role"]),
                                 str(link["note"] or ""))
    hidden = sum(1 for link in links if link["status"] == "active") - shown
    if hidden > 0:
        lines.append(f"- 另有 {hidden} 条证据未在此展开，见原始证据附录。")
    lines.append("")
    return lines


def _evidence_block(conn: sqlite3.Connection, kind: str, entity_id: int, role: str, note: str) -> list[str]:
    view = repo.evidence_view(conn, kind, entity_id)
    role_label = {"support": "支持", "oppose": "反对", "context": "背景"}.get(role, role)
    platform = PLATFORMS[view["platform"]].name
    meta = [role_label, platform]
    if view.get("thread_kind") == "video" and kind == "comment":
        meta.append("视频评论" + (f"（第 {view['depth']} 层回复）" if view["depth"] else ""))
    if view["published_at"]:
        meta.append(view["published_at"])
    if view.get("author_display"):
        meta.append(view["author_display"])
    head = f"- **{' · '.join(meta)}**"
    if view["url"]:
        head += f" · [原始链接]({view['url']})"
    lines = [head]
    if note:
        lines.append(f"  - 引用说明：{note}")
    body = view["text"] if kind == "comment" else "\n".join(x for x in (view["title"], view["text"]) if x)
    if body:
        lines.append(_quote(body))
    if view["translation"]:
        lines.append(f"  - 中文翻译：{view['translation']}")
    if view["context"]:
        lines.append(f"  - 上下文（所回复的评论）：「{_excerpt(view['context'], 160)}」")
    if kind == "comment" and view["thread_title"]:
        lines.append(f"  - 所属帖子：「{view['thread_title']}」")
    lines.append(f"  - 采集时间 {view['collected_at']} · 访问方式：{view['access_method']}")
    return lines


def _limitations(conn: sqlite3.Connection, run_id: int, stats: dict[str, Any],
                 games: dict[int, Any]) -> list[str]:
    lines = ["**采集与证据统计**", "",
             "| 平台 | 平台报告的结果数 | 实际获取的帖子 | 实际获取的评论 | 独立作者数 |",
             "|---|---|---|---|---|"]
    reported: dict[str, int] = {}
    for row in conn.execute(
            "SELECT platform_key, SUM(COALESCE(result_count, 0)) AS n FROM sources "
            "WHERE run_id = ? AND result_count IS NOT NULL GROUP BY platform_key", (run_id,)):
        reported[row["platform_key"]] = int(row["n"])
    platforms = sorted(set(stats["threads_by_platform"]) | set(stats["comments_by_platform"]) | set(reported))
    for key in platforms:
        authors = stats["distinct_authors_by_platform"].get(key)
        lines.append(
            f"| {PLATFORMS[key].name} | {_cell(reported.get(key))} | {stats['threads_by_platform'].get(key, 0)} | "
            f"{stats['comments_by_platform'].get(key, 0)} | "
            f"{_cell(authors if authors else '无法可靠识别')} |")
    if not platforms:
        lines.append("| （尚无数据） | — | — | — | — |")
    total_threads = sum(stats["threads_by_platform"].values())
    total_comments = sum(stats["comments_by_platform"].values())
    lines += ["", f"- 独立讨论主题（帖子、视频、评价合计）：{total_threads}；评论与回复：{total_comments}；"
              f"结构化回复关系：{stats['reply_relations']} 条。",
              f"- 平台覆盖：{'、'.join(PLATFORMS[k].name for k in platforms) if platforms else '无'}。"]
    not_covered = [p.name for key, p in PLATFORMS.items() if key not in platforms]
    if not_covered:
        lines.append("- 未覆盖的平台：" + "、".join(not_covered) + "。")
    by_language = stats["threads_by_language"]
    if by_language:
        lines.append("- 证据语言覆盖：" + "、".join(f"{k}（{v}）" for k, v in sorted(by_language.items())) + "。"
                     + ("其中有证据未标注语言。" if "unknown" in by_language or "" in by_language else ""))
    if stats["queries_by_language"]:
        lines.append("- 搜索词语言覆盖：" + "、".join(f"{k}（{v}）" for k, v in sorted(stats["queries_by_language"].items())) + "。")
    span = conn.execute(
        "SELECT MIN(published_at) AS lo, MAX(published_at) AS hi FROM threads "
        "WHERE run_id = ? AND status = 'active' AND published_at IS NOT NULL", (run_id,)).fetchone()
    window = f"最近 {stats['run']['window_days']} 天" if stats["run"].get("window_days") else "不限时间"
    if span and span["lo"]:
        lines.append(f"- 时间覆盖：研究窗口为{window}；实际证据的发布时间从 {span['lo'][:10]} 到 {span['hi'][:10]}。"
                     "未声称获取全部历史数据。")
    else:
        lines.append(f"- 时间覆盖：研究窗口为{window}；实际证据的发布时间无法确定。")
    lines.append(f"- 采集时间范围：{stats['oldest_collected_at'] or '—'} 至 {stats['newest_collected_at'] or '—'}。")

    gaps = conn.execute(
        "SELECT platform_key, kind, completeness, access_limit, notes FROM sources "
        "WHERE run_id = ? AND (completeness NOT IN ('full', 'manual') OR access_limit <> '' OR notes <> '') "
        "ORDER BY id", (run_id,)).fetchall()
    if gaps:
        lines += ["", "**各来源的完整度与访问限制**"]
        for gap in gaps:
            label = {"partial": "部分", "empty": "无结果", "unknown": "未知"}.get(str(gap["completeness"]), str(gap["completeness"]))
            parts = [f"{PLATFORMS[gap['platform_key']].name}（{gap['kind']}）：完整度 {label}"]
            if gap["notes"] and gap["completeness"] != "manual":
                parts.append(f"备注：{gap['notes']}")
            if gap["access_limit"]:
                parts.append(f"访问限制：{gap['access_limit']}")
            if len(parts) > 1:
                lines.append("- " + "；".join(parts))
    lines += ["", "**结论的证据状况**"]
    thin = [f for f in stats["findings"] if f["evidence_count"] < 3]
    one_sided = [f for f in stats["findings"] if f["con_count"] == 0]
    stale = [f for f in stats["findings"] if f["stale_evidence"]]
    lines.append(f"- 证据少于 3 条的发现：{len(thin)} 条；没有任何反对证据的发现：{len(one_sided)} 条；"
                 f"引用了已删除证据的发现：{len(stale)} 条。")
    if thin:
        lines.append("  - 证据较少：" + "；".join(f"{DIMENSIONS[f['dimension']][0]}「{_excerpt(f['statement_zh'], 40)}」" for f in thin))
    if stats["dimensions_without_findings"]:
        lines.append("- 没有发现的研究维度：" + "、".join(DIMENSIONS[d][0] for d in stats["dimensions_without_findings"]) + "。")
    lines.append(f"- 已在平台上删除并清除原文的证据：帖子 {stats['removed_threads']} 条，评论 {stats['removed_comments']} 条。")
    lines += ["", "**偏差控制提醒**", ""] + [f"{index}. {text}" for index, text in enumerate(BIAS_REMINDERS, 1)]
    return lines


def _appendix(conn: sqlite3.Connection, run_id: int, chars: int) -> list[str]:
    lines: list[str] = []
    rows = conn.execute(
        "SELECT c.*, t.url AS thread_url, t.title AS thread_title, t.kind AS thread_kind "
        "FROM comments c JOIN threads t ON t.id = c.thread_id "
        "WHERE t.run_id = ? AND c.status = 'active' ORDER BY t.platform_key, t.id, c.id", (run_id,))
    comments_by_thread: dict[int, list[sqlite3.Row]] = {}
    for row in rows:
        comments_by_thread.setdefault(int(row["thread_id"]), []).append(row)
    def _translations(kind: str) -> dict[int, str]:
        return {int(r["entity_id"]): r["text"] for r in conn.execute(
            "SELECT entity_id, text FROM translations WHERE entity_kind = ?", (kind,))}

    comment_translations, thread_translations = _translations("comment"), _translations("thread")
    for platform_key in sorted(PLATFORMS):
        threads = conn.execute(
            "SELECT * FROM threads WHERE run_id = ? AND platform_key = ? AND status = 'active' ORDER BY id",
            (run_id, platform_key)).fetchall()
        if not threads:
            continue
        lines += [f"### {PLATFORMS[platform_key].name}", ""]
        for thread in threads:
            when = thread["published_at"][:10] if thread["published_at"] else "时间未知"
            head = f"- **{thread['kind']} · {thread['title'] or '（无标题）'}** · {when} · {thread['language'] or '语言未知'}"
            lines.append(head + (f" · [原始链接]({thread['url']})" if thread["url"] else ""))
            if thread["body_text"]:
                lines.append(_quote(_excerpt(thread["body_text"], chars)))
            if int(thread["id"]) in thread_translations:
                lines.append(f"    中文翻译：{thread_translations[int(thread['id'])]}")
            for comment in comments_by_thread.get(int(thread["id"]), []):
                depth = f"（第 {comment['depth']} 层回复）" if comment["depth"] else ""
                lines.append(f"  - 评论{depth} · {comment['published_at'][:10] if comment['published_at'] else '时间未知'} · "
                             + (f"[原始链接]({comment['url']})" if comment["url"] else "无单独链接"))
                lines.append(_quote(_excerpt(comment["body_text"], chars)))
                if int(comment["id"]) in comment_translations:
                    lines.append(f"    中文翻译：{comment_translations[int(comment['id'])]}")
            lines.append(f"  - 采集时间 {thread['collected_at']} · 访问方式：{thread['access_method']}")
    if not lines:
        lines.append("尚无有效证据。")
    return lines
