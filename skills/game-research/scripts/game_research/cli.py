"""Command-line interface: ``python -m game_research <command> …``.

Mutating commands print one confirmation line; data commands print JSON; only
``report`` prints Markdown. Secrets are redacted from every error message
before it is written, and nothing is ever written to a log file.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

from . import __version__, catalog, collect, config, heat, lexicon, metrics, report, repository as repo, retention
from . import evidence as manual, transport
from .engine import EngineUnavailable
from .queries import DIMENSIONS, InvalidQuery
from .sources import PLATFORMS, PlatformNotAllowed, keylol, steam, youtube
from .transport import FetchError

PROGRAM = "python -m game_research"


# ---------------------------------------------------------------- helpers

def command_names() -> list[str]:
    """Every command name, two-word ones as ``group action``; the docs are checked against it."""
    names: list[str] = []
    for action in build_parser()._actions:
        if not isinstance(action, argparse._SubParsersAction):
            continue
        for group, child in action.choices.items():
            nested = [a for a in child._actions if isinstance(a, argparse._SubParsersAction)]
            names.extend(f"{group} {leaf}" for leaf in nested[0].choices) if nested else names.append(group)
    return names


_GROUP_HELP = {
    "category": "登记游戏类型", "game": "登记代表游戏", "run": "研究任务", "question": "研究问题",
    "query": "多语言搜索词", "collect": "采集", "steam": "查询", "evidence": "证据",
    "translate": "翻译", "tag": "证据标签", "finding": "研究发现", "sync": "复核与留存",
    "metrics": "类目指标", "catalog": "类目成员",
}


def _load_json(path: str) -> Any:
    raw = sys.stdin.read() if path == "-" else Path(path).expanduser().read_text(encoding="utf-8")
    try:
        return json.loads(raw)
    except ValueError as exc:
        raise manual.EntryError(f"{path} 不是合法的 JSON：{exc}") from exc


def _batch(path: str | None, fallback: list[dict[str, Any]]) -> list[Any]:
    if not path:
        return fallback
    data = _load_json(path)
    return data if isinstance(data, list) else [data]


def _emit(obj: Any) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2, default=str))


def _csv(value: str | None) -> list[str]:
    return [part.strip() for part in (value or "").split(",") if part.strip()]


def _pairs(value: str | None) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in _csv(value):
        language, _, name = part.partition("=")
        if name.strip():
            out[language.strip()] = name.strip()
    return out


def _none_if_empty(value: Any) -> Any:
    return None if value in (None, "") else value


def _json_arg(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--json", metavar="FILE", help="从文件读取 JSON；- 表示标准输入")


def _batch_only(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--json", metavar="FILE", required=True, help="JSON 数组；- 表示标准输入")


def _collector(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("run_id", type=int)
    parser.add_argument("--game", type=int, required=True)
    parser.add_argument("--window-days", type=int, default=None,
                        help="覆盖研究任务的窗口；不给时按任务登记的窗口采集")


# ---------------------------------------------------------------- parser

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=PROGRAM, description="游戏玩家研究工具：从已确认的公开来源采集证据，生成可追溯的中文报告。")
    parser.add_argument("--db", metavar="PATH", help="证据库路径（默认见 init 的输出）")
    parser.add_argument("--version", action="version", version=f"game-research {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    # Two-word commands ("collect steam") are a group with nested subcommands:
    # argparse matches one argv token per choice, so the words need two levels.
    groups: dict[str, argparse._SubParsersAction] = {}

    def action(group: str, name: str, *, help: str | None = None) -> argparse.ArgumentParser:
        holder = groups.get(group)
        if holder is None:
            holder = sub.add_parser(group, help=f"{_GROUP_HELP[group]}，用 --help 查看子命令") \
                .add_subparsers(dest="subcommand", required=True, metavar="子命令")
            groups[group] = holder
        return holder.add_parser(name, help=help)

    sub.add_parser("init", help="创建证据库并列出平台与研究维度")
    sub.add_parser("platforms", help="列出平台、接入方式与风险提示")
    sub.add_parser("usage", help="显示今天的 API 用量")

    category = action("category", "add", help="登记游戏类型")
    _json_arg(category)
    category.add_argument("--key")
    category.add_argument("--name", help="类型名称（中文）")
    category.add_argument("--definition")
    category.add_argument("--traits", help="核心特征，逗号分隔")
    category.add_argument("--boundaries")
    category.add_argument("--adjacent", help="相邻类型，逗号分隔")
    category.add_argument("--cross", help="交叉类型，逗号分隔")
    category.add_argument("--basis", help="分类依据")

    game = action("game", "add", help="登记代表游戏")
    _json_arg(game)
    game.add_argument("--category")
    game.add_argument("--name")
    game.add_argument("--steam-appid", type=int)
    game.add_argument("--reason", help="入选理由")
    game.add_argument("--aliases", help="别名，逗号分隔")
    game.add_argument("--abbreviations", help="缩写，逗号分隔")
    game.add_argument("--slang", help="玩家常用叫法，逗号分隔")
    game.add_argument("--localized", help="当地语言名称，逗号分隔，每项写成 语言=名称")

    run = action("run", "start", help="开始一次研究任务")
    run.add_argument("--title", required=True)
    run.add_argument("--category")
    run.add_argument("--window-days", type=int)
    run.add_argument("--game", type=int, action="append", default=[], help="游戏编号，可重复")
    run.add_argument("--notes")
    finish = action("run", "finish", help="结束一次研究任务")
    finish.add_argument("run_id", type=int)
    attach = action("run", "attach", help="把一款游戏加入进行中的研究任务")
    attach.add_argument("run_id", type=int)
    attach.add_argument("--game", type=int, action="append", required=True, help="游戏编号，可重复")

    question = action("question", "add", help="登记研究问题")
    question.add_argument("run_id", type=int)
    _batch_only(question)

    query = action("query", "add", help="登记多语言搜索词")
    query.add_argument("run_id", type=int)
    _json_arg(query)
    query.add_argument("--language")
    query.add_argument("--text")
    query.add_argument("--intent", choices=("discovery", "youtube", "web"))
    query.add_argument("--origin", choices=("model", "user"))
    query.add_argument("--game", type=int)
    query.add_argument("--question", type=int)
    suggest = action("query", "suggest", help="按维度列出候选搜索词")
    for flag in ("subject", "dimension", "language"):
        suggest.add_argument(f"--{flag}", required=True)

    steam = action("collect", "steam", help="采集 Steam 用户评价")
    _collector(steam)
    steam.add_argument("--languages", default="schinese,tchinese,english")
    steam.add_argument("--max-pages", type=int, default=10)
    steam.add_argument("--order", default="recent", choices=("recent", "updated", "helpful", "funny"))
    steam.add_argument("--as-of", help="历史对比用：窗口终点 YYYY-MM-DD（默认到今天）")
    news = action("collect", "steam-news", help="采集 Steam 官方新闻与更新说明")
    _collector(news)
    news.add_argument("--count", type=int, default=10)
    info = action("steam", "info", help="查询一个 Steam AppID 的名称等信息（官方主机上的未文档化接口）")
    info.add_argument("--appid", type=int, required=True)
    info.add_argument("--language", default="schinese")

    video = action("collect", "youtube", help="按已登记的搜索词采集 YouTube 评论")
    _collector(video)
    video.add_argument("--query", type=int, action="append", help="只执行这些搜索词编号")
    video.add_argument("--video", action="append",
                       help="直接指定视频（链接或视频编号）；给出时不执行搜索，不消耗搜索额度")
    video.add_argument("--max-videos", type=int, default=10)
    video.add_argument("--max-threads", type=int, default=50)
    video.add_argument("--no-replies", action="store_true")
    video.add_argument("--as-of", help="历史对比用：窗口终点 YYYY-MM-DD（默认到今天）")

    reddit_cmd = action("collect", "reddit", help="经 Arctic Shift 存档采集 Reddit 讨论（需显式开启）")
    _collector(reddit_cmd)
    reddit_cmd.add_argument("--subreddit", action="append", required=True,
                            help="版块名（不含 r/），可重复")
    reddit_cmd.add_argument("--title-filter", action="append", default=[],
                            help="标题须包含的词，可重复")
    reddit_cmd.add_argument("--max-posts", type=int, default=25)
    reddit_cmd.add_argument("--comments-per-post", type=int, default=100)
    reddit_cmd.add_argument("--after", help="历史分片用：窗口起点 YYYY-MM-DD（默认取任务窗口）")
    reddit_cmd.add_argument("--before", help="历史分片用：窗口终点 YYYY-MM-DD（默认取今天）")

    forum = action("collect", "keylol", help="采集其乐帖子（需显式开启）")
    _collector(forum)
    forum.add_argument("--board", type=int, action="append", required=True, help="版块编号，可重复")
    forum.add_argument("--title-filter", action="append", default=[], help="标题须包含的词，可重复")
    forum.add_argument("--pages", type=int, default=1)
    forum.add_argument("--max-threads", type=int, default=5)

    add = action("evidence", "add", help="人工录入证据")
    add.add_argument("run_id", type=int)
    add.add_argument("--game", type=int)
    _batch_only(add)
    listing = action("evidence", "list", help="列出证据摘要")
    listing.add_argument("run_id", type=int)
    listing.add_argument("--platform")
    listing.add_argument("--kind", choices=("thread", "comment"))
    listing.add_argument("--limit", type=int, default=200)
    show = action("evidence", "show", help="显示一条证据及其上下文")
    show.add_argument("kind", choices=("thread", "comment"))
    show.add_argument("entity_id", type=int)

    translate = action("translate", "add", help="保存中文翻译")
    _batch_only(translate)

    tag = action("tag", "add", help="新建证据标签")
    tag.add_argument("run_id", type=int)
    tag.add_argument("--name", required=True)
    tag.add_argument("--dimension")
    tag.add_argument("--polarity", choices=("support", "oppose", "neutral"))
    tag.add_argument("--note")
    tag.add_argument("--game", type=int)
    link = action("tag", "link", help="把标签贴到证据上")
    link.add_argument("tag_id", type=int)
    link.add_argument("kind", choices=("thread", "comment"))
    link.add_argument("entity_id", type=int)

    finding = action("finding", "add", help="登记研究发现及其证据")
    finding.add_argument("run_id", type=int)
    _batch_only(finding)

    stats = sub.add_parser("stats", help="输出覆盖率统计")
    stats.add_argument("run_id", type=int)

    msteam = action("metrics", "steam", help="采集一款游戏的类目指标（评价总量/窗口量/在线人数/上线日期）")
    msteam.add_argument("--game", type=int, required=True)
    msteam.add_argument("--languages", default="schinese,tchinese,english")
    msteam.add_argument("--window-days", type=int, default=365)
    msteam.add_argument("--no-players", action="store_true", help="跳过同时在线人数")

    timeline = action("metrics", "timeline", help="逐月评价量：按自然月探测每个语言的评价总数")
    timeline.add_argument("--game", type=int, required=True)
    timeline.add_argument("--languages", default="schinese,tchinese,english")
    timeline.add_argument("--months", type=int, default=12)
    timeline.add_argument("--as-of", help="历史锚点 YYYY-MM-DD（默认今天；最后一个月截至该日）")
    timeline.add_argument("--render-only", action="store_true",
                          help="不发起请求，只渲染已存的逐月数据")

    ytheat = action("metrics", "youtube", help="YouTube 播放量采样：窗口内高播放视频的原始数据")
    ytheat.add_argument("--game", type=int, required=True)
    ytheat.add_argument("--terms", required=True, help="搜索词，逗号分隔（用 order=viewCount 搜索）")
    ytheat.add_argument("--lang", choices=("en", "zh-CN", "zh-TW"), help="限定语言/地区")
    ytheat.add_argument("--window-days", type=int, default=365)
    ytheat.add_argument("--as-of", help="历史锚点 YYYY-MM-DD")
    ytheat.add_argument("--videos-per-query", type=int, default=10)
    ytheat.add_argument("--search-budget", type=int, default=None, help="今日搜索预算（默认取全局配置）")
    ytheat.add_argument("--render-only", action="store_true", help="不发起请求，只渲染已存采样")

    heat_cmd = sub.add_parser("heat", help="输出类目热度榜（离线，读取已采集的指标）")
    heat_cmd.add_argument("run_id", type=int, nargs="?", default=None,
                          help="研究任务编号；给了就只排该任务附带的游戏")
    heat_cmd.add_argument("--window-days", type=int, default=365)
    heat_cmd.add_argument("--game", type=int, action="append", default=[], help="只排这些游戏编号，可重复")

    csearch = action("catalog", "search", help="商店关键词搜索，枚举类目候选（结果含 DLC 等噪音，人工过滤）")
    csearch.add_argument("--terms", required=True, help="关键词，逗号分隔（中英文都可以给）")
    csearch.add_argument("--cc", default="US", help="商店区域代码，默认 US")
    csearch.add_argument("--limit", type=int, default=25, help="每个关键词最多取几条")

    cimport = action("catalog", "import", help="批量登记候选（自动核实商店名称与上线日期）")
    cimport.add_argument("--category", required=True, help="类目标识")
    _json_arg(cimport)

    cpromote = action("catalog", "promote", help="把候选升格为研究对象")
    cpromote.add_argument("--game", type=int, required=True)
    cpromote.add_argument("--reason", help="入选理由")
    cdrop = action("catalog", "drop", help="把候选或研究对象标记为排除")
    cdrop.add_argument("--game", type=int, required=True)
    cdrop.add_argument("--reason", help="排除理由")
    clist = action("catalog", "list", help="类目成员清单（状态/上线/累计评价）")
    clist.add_argument("--category", help="只看这个类目")

    for name, help_text in (("youtube", "复核 YouTube 证据并清除已删除内容"),
                            ("keylol", "复核其乐帖子并清除已删除内容")):
        sync = action("sync", name, help=help_text)
        sync.add_argument("--older-than-days", type=int, default=retention.REFRESH_INTERVAL_DAYS)
        sync.add_argument("--limit", type=int, default=300)
    action("sync", "status", help="显示待复核数量与同步日志")

    markdown = sub.add_parser("report", help="生成中文研究报告（Markdown）")
    markdown.add_argument("run_id", type=int)
    markdown.add_argument("--max-quotes", type=int, default=report.MAX_QUOTES_PER_FINDING)
    return parser


# ---------------------------------------------------------------- entry point

def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        settings = config.load_settings()
    except (PermissionError, OSError, EngineUnavailable, ValueError) as exc:
        sys.stderr.write(f"错误：{exc}\n")
        return 2
    if args.db:
        settings = dataclasses.replace(settings, db_path=Path(args.db).expanduser())
    try:
        return _dispatch(args, settings)
    except (PlatformNotAllowed, InvalidQuery, manual.EntryError, repo.RepositoryError, ValueError,
            FetchError, youtube.YouTubeError, keylol.KeylolError, steam.SteamError,
            EngineUnavailable, PermissionError, OSError, sqlite3.Error) as exc:
        sys.stderr.write(f"错误：{config.redact(str(exc), settings.secrets)}\n")
        return 2


def _dispatch(args: argparse.Namespace, settings: config.Settings) -> int:
    # ``collect steam`` arrives as command="collect", subcommand="steam".
    if getattr(args, "subcommand", None):
        args.command = f"{args.command} {args.subcommand}"
    if args.command == "platforms":
        _print_platforms()
        return 0
    conn = repo.open_store(settings.db_path)
    try:
        return _run_command(args, settings, conn)
    finally:
        conn.close()


def _print_result(result: collect.CollectResult) -> None:
    """One summary line, then every access limit the collector met."""
    print(result.summary())
    for note in result.limits:
        print(f"  - 限制：{note}")


def _resolve_window(conn: sqlite3.Connection, args: argparse.Namespace) -> int | None:
    """The explicit flag if given; ``None`` lets the collector use the run's window."""
    return getattr(args, "window_days", None)


def _run_command(args: argparse.Namespace, settings: config.Settings,
                 conn: sqlite3.Connection) -> int:
    command = args.command
    if command == "init":
        print(f"证据库已就绪：{settings.db_path}")
        print(f"YouTube API Key：{'已配置（来源：' + settings.keys_source + '）' if settings.youtube_api_key else '未配置'}；"
              f"其乐：{'已开启' if settings.keylol_enabled else '默认关闭'}；"
              f"Reddit 存档：{'已开启' if settings.reddit_archive_enabled else '默认关闭'}")
        _print_platforms()
    elif command == "usage":
        _emit({"day": repo.utcnow()[:10],
               "youtube_search_used": repo.api_usage_today(conn, "youtube.search"),
               "youtube_search_budget": settings.youtube_search_budget})
    elif command == "category add":
        items = _batch(args.json, [{
            "key": args.key, "name_zh": args.name, "definition": args.definition,
            "core_traits": _csv(args.traits), "boundaries": args.boundaries,
            "adjacent_genres": _csv(args.adjacent), "cross_genres": _csv(args.cross),
            "classification_basis": args.basis}])
        for item in items:
            repo.add_category(conn, **item)
            print(f"已登记游戏类型：{item.get('key')}")
    elif command == "game add":
        items = _batch(args.json, [{
            "category_key": args.category, "name_official": args.name,
            "aliases": _csv(args.aliases), "abbreviations": _csv(args.abbreviations),
            "localized": _pairs(args.localized), "slang": _csv(args.slang),
            "steam_appid": args.steam_appid, "selection_reason": args.reason}])
        for item in items:
            repo.add_game(conn, **item)
            print(f"已登记游戏：{item.get('name_official')}（Steam AppID {item.get('steam_appid') or '未填'}）")
    elif command == "run start":
        run_id = repo.start_run(conn, title=args.title, category_key=args.category,
                                window_days=args.window_days, game_ids=args.game,
                                notes=args.notes or "")
        print(f"研究任务 #{run_id} 已创建。")
    elif command == "run finish":
        repo.finish_run(conn, args.run_id)
        print(f"研究任务 #{args.run_id} 已结束。")
    elif command == "run attach":
        for game_id in args.game:
            repo.attach_game(conn, args.run_id, game_id)
        print(f"已把 {len(args.game)} 款游戏加入研究任务 #{args.run_id}。")
    elif command == "question add":
        _emit({"question_ids": manual.import_questions(conn, args.run_id, _batch(args.json, []))})
    elif command == "query add":
        items = _batch(args.json, [{
            "language": args.language, "text": args.text, "game_id": args.game,
            "question_id": args.question, "intent": args.intent or "discovery",
            "origin": args.origin or "model"}])
        _emit(manual.import_queries(conn, args.run_id, items))
    elif command == "query suggest":
        _emit({"suggestions": lexicon.suggest(args.subject, args.dimension, args.language),
               "note": "候选词只是起点，请按这款游戏自己的机制、昵称和社区用语改写后再搜索。"})
    elif command == "collect steam":
        _print_result(collect.collect_steam_reviews(
            conn, args.run_id, args.game, window_days=_resolve_window(conn, args),
            languages=tuple(_csv(args.languages)), max_pages=args.max_pages,
            order=args.order, as_of=getattr(args, "as_of", None)))
    elif command == "collect steam-news":
        _print_result(collect.collect_steam_news(conn, args.run_id, args.game, count=args.count))
    elif command == "steam info":
        info = steam.fetch_app_details(transport.fetch_json, args.appid, args.language)
        if info is None:
            sys.stderr.write(f"AppID {args.appid} 不存在或没有公开信息。\n")
            return 1
        _emit(info)
    elif command == "collect youtube":
        _print_result(collect.collect_youtube(
            conn, args.run_id, args.game, api_key=settings.youtube_api_key,
            query_ids=args.query or None, window_days=_resolve_window(conn, args),
            max_videos=args.max_videos, max_threads_per_video=args.max_threads,
            fetch_replies=not args.no_replies, search_budget=settings.youtube_search_budget,
            as_of=getattr(args, "as_of", None), video_ids=args.video or None))
    elif command == "collect reddit":
        _print_result(collect.collect_reddit_archive(
            conn, args.run_id, args.game, subreddits=args.subreddit,
            enabled=settings.reddit_archive_enabled, title_filter=args.title_filter or None,
            max_posts=args.max_posts, window_days=_resolve_window(conn, args),
            comments_per_post=args.comments_per_post,
            after=args.after, before=args.before))
    elif command == "collect keylol":
        _print_result(collect.collect_keylol(
            conn, args.run_id, args.game, board_ids=args.board, enabled=settings.keylol_enabled,
            title_filter=args.title_filter or None, pages_per_board=args.pages,
            max_threads=args.max_threads))
    elif command == "evidence add":
        result = manual.import_evidence(conn, args.run_id, _batch(args.json, []),
                                        game_id=args.game)
        for warning in result["warnings"]:
            sys.stderr.write(f"提示：{warning}\n")
        _emit({"imported": result["imported"], "items": result["items"]})
    elif command == "evidence list":
        _emit(_list_evidence(conn, args))
    elif command == "evidence show":
        _emit(repo.evidence_view(conn, args.kind, args.entity_id))
    elif command == "translate add":
        print(f"已保存翻译 {manual.import_translations(conn, _batch(args.json, []))} 条。")
    elif command == "tag add":
        tag_id = repo.add_tag(conn, args.run_id, name=args.name, game_id=args.game,
                              dimension=args.dimension, polarity=args.polarity, note=args.note or "")
        print(f"标签 #{tag_id} 已创建。")
    elif command == "tag link":
        repo.link_tag(conn, args.tag_id, args.kind, args.entity_id)
        print("已关联。")
    elif command == "finding add":
        _emit({"finding_ids": manual.import_findings(conn, args.run_id, _batch(args.json, []))})
    elif command == "stats":
        _emit(repo.run_stats(conn, args.run_id))
    elif command == "metrics steam":
        result = metrics.capture_steam_metrics(
            conn, args.game, languages=tuple(_csv(args.languages)),
            window_days=args.window_days, with_players=not args.no_players)
        _emit(result)
    elif command == "metrics timeline":
        if not args.render_only:
            result = metrics.capture_steam_monthly(
                conn, args.game, languages=tuple(_csv(args.languages)),
                months=args.months, as_of=args.as_of)
        sys.stdout.write(metrics.render_timeline(conn, args.game,
                                                 languages=tuple(_csv(args.languages))))
    elif command == "metrics youtube":
        if not args.render_only:
            result = metrics.capture_youtube_heat(
                conn, args.game, terms=_csv(args.terms), api_key=settings.youtube_api_key,
                window_days=args.window_days, as_of=args.as_of, lang=args.lang,
                videos_per_query=args.videos_per_query,
                search_budget=args.search_budget if args.search_budget is not None
                else settings.youtube_search_budget)
            _emit(result)
        sys.stdout.write(metrics.render_youtube_heat(conn, game_ids=[args.game]))
    elif command == "heat":
        game_ids = args.game or None
        if args.run_id is not None and not args.game:
            game_ids = [int(r["game_id"]) for r in conn.execute(
                "SELECT game_id FROM run_games WHERE run_id = ?", (args.run_id,))]
        sys.stdout.write(heat.render(conn, window_days=args.window_days, game_ids=game_ids))
    elif command == "catalog search":
        sys.stdout.write(catalog.render_search(catalog.search(
            terms=_csv(args.terms), cc=args.cc, limit_per_term=args.limit)))
    elif command == "catalog import":
        _emit(catalog.import_candidates(conn, args.category,
                                        _batch(args.json, []), fetch=transport.fetch_json))
    elif command == "catalog promote":
        catalog.set_status(conn, args.game, "adopted", reason=args.reason or "")
        print(f"游戏 #{args.game} 已升格为研究对象。")
    elif command == "catalog drop":
        catalog.set_status(conn, args.game, "excluded", reason=args.reason or "")
        print(f"游戏 #{args.game} 已标记为排除。")
    elif command == "catalog list":
        sys.stdout.write(catalog.render_list(conn, category_key=args.category))
    elif command == "sync youtube":
        _emit(retention.sync_youtube(conn, settings.youtube_api_key,
                                     older_than_days=args.older_than_days, limit=args.limit))
    elif command == "sync keylol":
        _emit(retention.sync_keylol(conn, enabled=settings.keylol_enabled,
                                    older_than_days=args.older_than_days, limit=args.limit))
    elif command == "sync status":
        _emit(retention.retention_status(conn))
    elif command == "report":
        sys.stdout.write(report.render_report(conn, args.run_id, max_quotes=args.max_quotes))
    return 0


def _list_evidence(conn: sqlite3.Connection, args: argparse.Namespace) -> list[dict[str, Any]]:
    kind = _none_if_empty(args.kind)
    platform = _none_if_empty(args.platform)
    rows: list[sqlite3.Row] = []
    if kind in (None, "thread"):
        rows += conn.execute(
            "SELECT id, 'thread' AS kind, platform_key AS platform, 0 AS depth, published_at, "
            "language, title AS thread_title, substr(body_text, 1, 160) AS excerpt "
            "FROM threads WHERE run_id = ? AND status = 'active' AND (? IS NULL OR platform_key = ?) "
            "ORDER BY platform_key, id LIMIT ?",
            (args.run_id, platform, platform, args.limit)).fetchall()
    if kind in (None, "comment"):
        rows += conn.execute(
            "SELECT c.id, 'comment' AS kind, c.platform_key AS platform, c.depth AS depth, "
            "c.published_at, c.language, t.title AS thread_title, substr(c.body_text, 1, 160) AS excerpt "
            "FROM comments c JOIN threads t ON t.id = c.thread_id "
            "WHERE t.run_id = ? AND c.status = 'active' AND (? IS NULL OR c.platform_key = ?) "
            "ORDER BY c.platform_key, c.thread_id, c.id LIMIT ?",
            (args.run_id, platform, platform, args.limit)).fetchall()
    return [dict(row) for row in rows]


def _print_platforms() -> None:
    print(f"{'平台':<10}{'模式':<14}接入方式")
    for record in PLATFORMS.values():
        mode = {"auto": "自动采集", "opt-in": "可选（默认关）", "manual": "仅人工录入"}[record.mode]
        print(f"{record.name:<10}{mode:<14}{record.access_method}")
    print(f"研究维度：{'、'.join(zh for zh, _en in DIMENSIONS.values())}")
