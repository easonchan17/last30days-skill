"""其乐 (keylol.com): anonymous reading of public Discuz! pages.

Opt-in only (``GAME_RESEARCH_ENABLE_KEYLOL=1``). The client never logs in and
never sends a cookie; it identifies itself honestly, checks robots.txt before
each path, spaces requests seconds apart, caps requests per run, and stops at
the first sign of a challenge, a verification page or a block. Threads that the
site gates behind a login are recorded as unavailable and left alone.

Requests are explicitly direct (``ProxyHandler({})``): the tool never hands a
page read to an ambient, environment or system proxy. Certificate validation
stays on, as urllib's default. On a machine whose proxy runs in TUN/fake-IP
mode the operating system may still route the packets, but that is the
machine's routing, not a setting of this tool.

What a guest page contains (verified against a live page, 2026-12-07): the
opening post, with floor, author, time and text. The theme loads the other
floors with page JavaScript from endpoints under paths robots.txt disallows,
so replies are simply absent from the static HTML; the collector records the
opening post only and says so. Sticky board rows carry no date, which is why
a sticky thread's ``published_at`` can be empty.
"""

from __future__ import annotations

import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from .. import config
from ..textutil import html_to_text, strip_tags

BASE = "https://keylol.com"
ROBOTS_PATH = "/robots.txt"
POST_URL = BASE + "/forum.php?mod=redirect&goto=findpost&ptid={tid}&pid={pid}"
SITE_TZ = timezone(timedelta(hours=8))  # the forum's clocks run on China time

AGENT_TOKEN = config.TOOL_NAME

_Page = Callable[..., tuple[int, str]]


class KeylolError(RuntimeError):
    """The page could not be read."""

class KeylolBlocked(KeylolError):
    """A challenge, verification page or block was met; collection stops."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        return None


def build_opener() -> urllib.request.OpenerDirector:
    """An opener that goes straight to keylol.com: no redirects, no proxy.

    ``ProxyHandler({})`` overrides the ambient proxies (environment variables,
    the OS proxy settings) that ``build_opener`` would otherwise pick up, so a
    page read never rides a proxy the user did not ask for.
    """
    return urllib.request.build_opener(_NoRedirect(), urllib.request.ProxyHandler({}))


def fetch_page(url: str, *, timeout: float = 20.0, max_bytes: int = 2_000_000) -> tuple[int, str]:
    """GET one page from keylol.com directly, without cookies, redirects or retries."""
    if not url.startswith(BASE + "/"):
        raise KeylolBlocked(f"只允许访问 {BASE} 下的页面：{url}")
    request = urllib.request.Request(url, headers={
        "User-Agent": config.USER_AGENT,
        "Accept": "text/html,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9",
    })
    opener = build_opener()
    try:
        with opener.open(request, timeout=timeout) as response:
            raw = response.read(max_bytes + 1)
            if len(raw) > max_bytes:
                raise KeylolError("页面超过大小上限")
            charset = response.headers.get_content_charset() or "utf-8"
            return int(response.status), raw.decode(charset, errors="replace")
    except urllib.error.HTTPError as exc:
        if exc.code in (301, 302, 303, 307, 308, 401, 403, 412, 429):
            raise KeylolBlocked(f"其乐返回 HTTP {exc.code}，已停止采集") from exc
        raise KeylolError(f"其乐返回 HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise KeylolError(f"无法连接其乐：{exc}") from exc


# ---------------------------------------------------------------- robots.txt

def parse_robots(text: str) -> list[tuple[set[str], list[tuple[str, str]]]]:
    """Group records: ``[(user agents, [(kind, path), ...]), ...]``."""
    groups: list[tuple[set[str], list[tuple[str, str]]]] = []
    agents: set[str] = set()
    rules: list[tuple[str, str]] = []
    for raw in (text or "").splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        field, _, value = line.partition(":")
        field, value = field.strip().lower(), value.strip()
        if field == "user-agent":
            if rules:
                groups.append((agents, rules))
                agents, rules = set(), []
            agents.add(value.lower())
        elif field in ("allow", "disallow") and agents:
            rules.append((field, value))
    if agents:
        groups.append((agents, rules))
    return groups


def _rule_matches(pattern: str, path: str) -> bool:
    """Match one robots.txt pattern; a pattern without a leading slash may sit anywhere."""
    if not pattern:
        return False
    regex = "".join(".*" if ch == "*" else re.escape(ch) for ch in pattern.replace("$", "\x00"))
    regex = regex.replace("\x00", "$")
    if pattern.startswith("/"):
        return re.match(regex, path) is not None
    return re.search(regex, path) is not None


def robots_allows(text: str, path: str, agent_token: str = AGENT_TOKEN) -> bool:
    """Longest-match rule wins; an allow rule wins a tie, as the standard says."""
    rules: list[tuple[str, str]] = []
    for agents, group in parse_robots(text):
        if "*" in agents or any(agent_token.lower() in agent for agent in agents):
            rules.extend(group)
    matching = [(kind, pattern) for kind, pattern in rules if _rule_matches(pattern, path)]
    if not matching:
        return True
    longest = max(len(pattern) for _kind, pattern in matching)
    return any(kind == "allow" for kind, pattern in matching if len(pattern) == longest)


# ---------------------------------------------------------------- client

_BLOCKED_TITLE = re.compile(r"访问验证|验证码|安全验证|禁止访问|just a moment|attention required", re.I)
_BLOCKED_MARKERS = ('id="seccode"', "geetest", "请完成下方验证", "cdn-cgi/challenge-platform")
GATED_MARKER = "浏览此历史内容请先登录"

_ROW = re.compile(r'<tbody id="(?:normal|stick)thread_(\d+)">(.*?)</tbody>', re.S)
_ROW_TITLE = re.compile(r'<a[^>]*href="t\d+-\d+-\d+"[^>]*class="s xst"[^>]*>(.*?)</a>', re.S)
_ROW_TYPE = re.compile(r"<em>\[<a[^>]*>(.*?)</a>\]</em>", re.S)
_ROW_NUM = re.compile(r'<td class="num">\s*<a[^>]*>(\d+)</a>\s*<em>(\d+)</em>', re.S)
_ROW_AUTHOR = re.compile(r'<td class="by by-author">\s*<cite[^>]*>\s*<a[^>]*>(.*?)</a>', re.S)
_ROW_DATE = re.compile(r'<td class="by by-author">.*?<span[^>]*title="([^"]+)"', re.S)
_ROW_LAST = re.compile(r'<td class="by">.*?(?:<span[^>]*title="([^"]+)"|<a[^>]*>([^<]+)</a>)', re.S)

_POST = re.compile(
    r'<td class="pls"[^>]*>(.*?)</td>\s*<td class="plc"[^>]*>(.*?)(?=<td class="pls"|<div id="postlistreply"|$)',
    re.S,
)
_POST_BODY = re.compile(r'id="postmessage_(\d+)"[^>]*>(.*?)</td>', re.S)
_POST_FLOOR = re.compile(r'id="postnum(\d+)"[^>]*>\s*<em>(.*?)</em>', re.S)
_POST_TIME = re.compile(
    r'id="authorposton(\d+)"[^>]*>(?:发表于)?\s*(?:<span[^>]*title="([^"]+)"[^>]*>)?([^<]*)', re.S)
_POST_AUTHOR = re.compile(r'<div class="authi">\s*<a[^>]*>(.*?)</a>', re.S)
_POST_AUTHOR_FALLBACK = re.compile(r'<a[^>]*href="home\.php\?mod=space[^"]*"[^>]*>(.*?)</a>', re.S)
# The subject anchor: `<span id="thread_subject">…` on some pages, an
# `<a id="thread_subject" …>…` on others (observed 2026-12-07).
_SUBJECT = re.compile(r'id="thread_subject"[^>]*>([^<]*)<', re.S)


def _iso(value: str | None, with_time: bool) -> str | None:
    text = strip_tags(value or "")
    if not text:
        return None
    for fmt in (("%Y-%m-%d %H:%M:%S", True), ("%Y-%m-%d %H:%M", True), ("%Y-%m-%d", False)):
        try:
            parsed = datetime.strptime(text, fmt[0])
        except ValueError:
            continue
        if fmt[1] and with_time:
            return parsed.replace(tzinfo=SITE_TZ).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return parsed.strftime("%Y-%m-%d")
    return None


class KeylolClient:
    """Rate-limited reader; one instance per collection run."""

    def __init__(self, *, fetch: _Page = fetch_page, sleep: Callable[[float], None] = time.sleep,
                 min_interval: float = 5.0, max_requests: int = 12) -> None:
        self.fetch = fetch
        self.sleep = sleep
        self.min_interval = float(min_interval)
        self.max_requests = int(max_requests)
        self.requests = 0
        self._last_request = 0.0
        self._robots: str | None = None

    def _throttle(self) -> None:
        if self._last_request:
            wait = self._last_request + self.min_interval - time.monotonic()
            if wait > 0:
                self.sleep(wait)
        self._last_request = time.monotonic()

    def _get(self, path: str) -> str:
        # Count the request before it is made, so a refused, throttled or
        # erroring attempt also spends the run's budget instead of silently
        # raising the true number of requests sent.
        if self.requests >= self.max_requests:
            raise KeylolError(f"已达到本次运行的请求上限（{self.max_requests} 次），已停止。")
        self.requests += 1
        self._throttle()
        status, text = self.fetch(BASE + path)
        if status != 200:
            # A redirect, a refusal or a throttle means a login wall, a
            # verification page or a block; none of them is retried.
            raise KeylolBlocked(f"其乐返回 HTTP {status}，已停止采集")
        title_match = re.search(r"<title>(.*?)</title>", text, re.S)
        title = title_match.group(1) if title_match else ""
        if _BLOCKED_TITLE.search(title) or any(marker in text for marker in _BLOCKED_MARKERS):
            raise KeylolBlocked("其乐返回了验证页或拦截页，已停止采集；请稍后在浏览器中确认后再试。")
        return text

    def ensure_allowed(self, path: str) -> None:
        """Fetch robots.txt once and refuse any path it disallows."""
        if self._robots is None:
            self._robots = self._get(ROBOTS_PATH)
        if not robots_allows(self._robots, path):
            raise KeylolBlocked(f"其乐的 robots.txt 不允许访问 {path}，该页面未被请求。")

    def board_threads(self, fid: int, page: int = 1) -> list[dict[str, Any]]:
        """Threads listed on one page of a board."""
        path = f"/f{int(fid)}-{max(1, int(page))}"
        self.ensure_allowed(path)
        return parse_board(self._get(path), fid=int(fid))

    def thread_posts(self, tid: int, page: int = 1) -> dict[str, Any]:
        """Title and posts of one thread page; ``gated`` marks a login-only thread."""
        path = f"/t{int(tid)}-{max(1, int(page))}-1"
        self.ensure_allowed(path)
        return parse_thread(self._get(path))


def parse_board(html: str, fid: int = 0) -> list[dict[str, Any]]:
    threads: list[dict[str, Any]] = []
    for match in _ROW.finditer(html or ""):
        tid, block = int(match.group(1)), match.group(2)
        title_match = _ROW_TITLE.search(block)
        if not title_match:
            continue
        title = strip_tags(title_match.group(1))
        if not title:
            continue
        replies = views = None
        num_match = _ROW_NUM.search(block)
        if num_match:
            replies, views = int(num_match.group(1)), int(num_match.group(2))
        author_match = _ROW_AUTHOR.search(block)
        date_match = _ROW_DATE.search(block)
        type_match = _ROW_TYPE.search(block)
        threads.append({
            "tid": tid,
            "fid": fid,
            "title": title,
            "type_label": strip_tags(type_match.group(1)) if type_match else "",
            "author": strip_tags(author_match.group(1)) if author_match else "",
            "published_at": _iso(date_match.group(1) if date_match else None, with_time=False),
            "replies": replies,
            "views": views,
            "url": f"{BASE}/t{tid}-1-1",
        })
    return threads


def parse_thread(html: str) -> dict[str, Any]:
    subject = _SUBJECT.search(html or "")
    title = strip_tags(subject.group(1)) if subject else ""
    gated = GATED_MARKER in (html or "")
    posts: list[dict[str, Any]] = []
    if not gated:
        # On a gated page every "post" the layout still contains is the gate's
        # placeholder text, not player content; extract nothing.
        for match in _POST.finditer(html or ""):
            author_cell, body_cell = match.group(1), match.group(2)
            body_match = _POST_BODY.search(body_cell)
            if not body_match:
                continue
            pid = int(body_match.group(1))
            text = html_to_text(body_match.group(2))
            floor_match = _POST_FLOOR.search(body_cell)
            time_match = _POST_TIME.search(body_cell)
            author_match = _POST_AUTHOR.search(author_cell) or _POST_AUTHOR_FALLBACK.search(author_cell)
            posts.append({
                "pid": pid,
                "floor": strip_tags(floor_match.group(2)) if floor_match else "",
                "author": strip_tags(author_match.group(1)) if author_match else "",
                "published_at": _iso(time_match.group(2) or time_match.group(3) if time_match else None,
                                     with_time=True),
                "text": text,
            })
    return {"title": title, "posts": posts, "gated": gated}
