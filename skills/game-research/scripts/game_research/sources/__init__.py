"""Platform registry: the single place that decides what may be collected, and how.

Three modes exist:

``auto``
    Collected through an official API. Only Steam and YouTube qualify.
``opt-in``
    Anonymous non-official channels, off until the user sets the matching
    ``GAME_RESEARCH_ENABLE_*`` variable: 其乐's public pages, and Reddit
    discussions read through the Arctic Shift public archive (Reddit itself
    is never contacted).
``manual``
    No automated collection of any kind. Evidence arrives only through
    ``evidence add``: the researcher reads the page and pastes the text.
    Manual entry stays available for every platform regardless of mode.

This registry is a decision record, not configuration: nothing outside it can
turn a ``manual`` platform into an automated source.
"""

from __future__ import annotations

from dataclasses import dataclass


class PlatformNotAllowed(ValueError):
    """An operation was requested that the platform's mode forbids."""


@dataclass(frozen=True)
class Platform:
    key: str
    name: str
    mode: str  # auto | opt-in | manual
    hosts: tuple[str, ...]
    access_method: str
    auth_kind: str
    risk_note: str
    notes: str = ""

    def owns_host(self, host: str) -> bool:
        host = (host or "").lower()
        return any(host == allowed or host.endswith("." + allowed) for allowed in self.hosts)


PLATFORMS: dict[str, Platform] = {
    p.key: p
    for p in (
        Platform(
            "steam", "Steam", "auto",
            ("steampowered.com", "steamcommunity.com"),
            "官方 Web API：IUserReviewsService/GetAppReviews、ISteamNews/GetNewsForApp、应用详情",
            "无需 Key（匿名调用）",
            "匿名调用共享较低速率，超限返回 HTTP 429。评价的原始链接是 Valve 的固定格式，含作者公开档案编号；工具不单独保存作者编号。",
            "社区讨论帖没有官方读取接口，不在采集范围。",
        ),
        Platform(
            "youtube", "YouTube", "auto",
            ("youtube.com", "youtu.be", "googleapis.com"),
            "官方 Data API v3：search.list、videos.list、commentThreads.list、comments.list",
            "API Key（经 X-goog-api-key 请求头，只发送给 www.googleapis.com）",
            "搜索每天 100 次。非授权数据存储不超过 30 天，须刷新或删除。不得与任何抓取途径混用。",
            "字幕下载需要视频编辑权限，工具不取字幕。",
        ),
        Platform(
            "keylol", "其乐", "opt-in",
            ("keylol.com",),
            "匿名公开网页，明确直连（不使用环境或系统代理）：Discuz! 版块页与帖子页（不登录、不带 Cookie）",
            "无",
            "需低频、遵守 robots.txt 并注明出处；遇到验证或封锁即停止；要求登录的历史帖不采集。",
            "设置 GAME_RESEARCH_ENABLE_KEYLOL=1 开启（默认关闭）。",
        ),
        Platform(
            "reddit", "Reddit", "opt-in",
            ("reddit.com", "redd.it"),
            "可选自动采集：第三方公开存档 Arctic Shift（arctic-shift.photon-reddit.com，匿名 API，"
            "不接触 Reddit 本身）；人工录入入口不受影响，仍然可用",
            "无",
            "Reddit 政策规定：研究用途只能通过 Reddit for Researchers 计划；用未经授权的第三方工具做研究属于违规。"
            "经用户 2026-12-07 决定接受该政策风险，改为经 Arctic Shift 存档读取（工具从不直接请求 Reddit）；"
            "存档更新延迟接近零，但限速很紧，须低频调用、遇 422 退避、遇封锁即停。默认关闭。",
            "设置 GAME_RESEARCH_ENABLE_REDDIT_ARCHIVE=1 开启（默认关闭）。",
        ),
        Platform(
            "bilibili", "Bilibili", "manual",
            ("bilibili.com", "b23.tv"),
            "仅人工录入",
            "无",
            "匿名评论请求被风控拦截；没有面向第三方的官方读取接口。",
        ),
        Platform(
            "nga", "NGA", "manual",
            ("bbs.nga.cn", "ngabbs.com", "nga.178.com", "nga.cn"),
            "仅人工录入",
            "无",
            "匿名请求返回 403；没有面向第三方的官方接口。",
        ),
        Platform(
            "tieba", "百度贴吧", "manual",
            ("tieba.baidu.com",),
            "仅人工录入",
            "无",
            "匿名请求返回验证码页；百度的知识产权声明禁止用软件程序自动获取百度数据。",
        ),
        Platform(
            "xiaoheihe", "小黑盒", "manual",
            ("xiaoheihe.cn",),
            "仅人工录入",
            "无",
            "网页端匿名读不到内容；没有面向第三方的官方接口。",
        ),
        Platform(
            "3dm", "3DM", "manual",
            ("3dmgame.com",),
            "仅人工录入",
            "无",
            "论坛对脚本访问返回 JS Cookie 挑战；账号协议禁止用机器人或蜘蛛程序复制内容。",
        ),
        Platform(
            "gcores", "机核", "manual",
            ("gcores.com",),
            "仅人工录入",
            "无",
            "社区讨论与评论依赖无文档的客户端接口。",
        ),
        Platform(
            "taptap", "TapTap", "manual",
            ("taptap.cn",),
            "仅人工录入",
            "无",
            "社区帖被 robots.txt 禁止；评价的翻页方式与使用条款尚未确认。",
        ),
    )
}

AUTOMATED_KEYS = frozenset(k for k, p in PLATFORMS.items() if p.mode == "auto")
OPT_IN_KEYS = frozenset(k for k, p in PLATFORMS.items() if p.mode == "opt-in")
MANUAL_KEYS = frozenset(k for k, p in PLATFORMS.items() if p.mode == "manual")


def platform(key: str) -> Platform:
    """Return a platform by key; unknown keys are refused."""
    try:
        return PLATFORMS[key]
    except KeyError as exc:
        raise PlatformNotAllowed(
            f"未知平台 {key!r}。可用平台：{', '.join(sorted(PLATFORMS))}"
        ) from exc


def require_automated(key: str) -> Platform:
    """Allow an automated collection only for ``auto`` platforms."""
    record = platform(key)
    if record.mode != "auto":
        raise PlatformNotAllowed(
            f"{record.name} 不允许自动化采集（{record.risk_note}）请改用 evidence add 人工录入。"
        )
    return record


def require_opt_in(key: str, enabled: bool) -> Platform:
    """Allow an automated collection only for an ``opt-in`` platform that is on."""
    record = platform(key)
    if record.mode != "opt-in":
        raise PlatformNotAllowed(f"{record.name} 不是可选自动采集平台。")
    if not enabled:
        raise PlatformNotAllowed(f"{record.name} 默认关闭。{record.notes or '请先阅读其风险提示。'}")
    return record


def check_manual_url(key: str, url: str) -> str:
    """Validate a manually entered evidence URL against its platform's hosts."""
    from urllib.parse import urlsplit

    record = platform(key)
    parts = urlsplit(url)
    if parts.scheme not in ("https", "http"):
        raise PlatformNotAllowed(f"证据链接必须是 http(s) 地址：{url}")
    if not record.owns_host(parts.hostname or ""):
        raise PlatformNotAllowed(
            f"链接主机与平台不符：{parts.hostname} 不属于 {record.name}（{', '.join(record.hosts)}）"
        )
    return url
