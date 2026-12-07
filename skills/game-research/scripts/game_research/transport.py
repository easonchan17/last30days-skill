"""Policy-checked JSON transport for the two official APIs the tool uses.

Every request, a redirected one included, passes the same gates before anything
leaves the machine:

- the URL must be ``https`` and its host must be in the JSON-API allowlist;
- the ``User-Agent`` is the tool's honest identifier and cannot be overridden;
- no ``Cookie`` or ``Authorization`` header can ever be sent (the YouTube key
  travels in ``X-goog-api-key``, which is refused for every host but Google);
- responses are size-capped and must be JSON;
- every address a connection may go to must pass :func:`address_policy`.

Dispatch goes through the last30days engine's hardened ``http.request``: a
connection is pinned to the addresses its host resolves to at that moment, and
each of them is checked. The engine's own rule accepts a public address and
refuses any other. That also refuses the answers a TUN-mode proxy gives for
every hostname (a "fake IP" that the proxy forwards by name), which leaves the
tool unable to reach its own three hosts. :func:`address_policy` keeps the rule
and adds one way for a non-public address to be accepted, decided at run time
from what the address can prove rather than from a configured list:

- an address on the user's own machine or local link is never contacted;
- any other non-public address is contacted once for a TLS handshake and
  accepted only if it presents a certificate the system trusts for the
  allowlisted host that was asked for.

Only the holder of such a certificate can pass, so an internal service is
refused whatever address it is given. No range, proxy or setting is configured
anywhere.
"""

from __future__ import annotations

import ipaddress
import socket
import ssl
import sys
import threading
import time
from typing import Any, Callable
from urllib.parse import urlsplit

from . import config
from .engine import engine_module

Address = ipaddress.IPv4Address | ipaddress.IPv6Address
_Confirm = Callable[[Address, str, int], bool]

JSON_API_HOSTS = frozenset({
    "api.steampowered.com",        # Steam Web API (documented, keyless methods)
    "store.steampowered.com",      # app details (official host; endpoint itself is undocumented)
    "www.googleapis.com",          # YouTube Data API v3
    "arctic-shift.photon-reddit.com",  # Arctic Shift, a public Reddit archive (opt-in source)
})
GOOGLE_API_HOST = "www.googleapis.com"
MAX_RESPONSE_BYTES = 8 * 1024 * 1024

# Minimum spacing between requests per host, in seconds. Steam publishes no
# number for anonymous callers (only that they share a "lower rate limit"), so
# this stays conservative. The community-run archive answers 422 "slow down"
# when asked too fast (observed 2026-12-07), so its spacing is generous.
HOST_RATE_PER_SEC = {
    "api.steampowered.com": 0.5,
    "store.steampowered.com": 0.5,
    GOOGLE_API_HOST: 2.0,
    "arctic-shift.photon-reddit.com": 0.1,  # one request every 10 seconds
}

_BANNED_HEADERS = frozenset({"cookie", "authorization", "proxy-authorization"})
_PROTECTED_HEADERS = frozenset({"user-agent"})


# ---------------------------------------------------------------- address policy

# Longest a single identity check may take, in seconds.
PROBE_TIMEOUT = 10.0
# A confirmed identity is not checked again within this time. The connection
# made afterwards verifies the certificate again on its own, so a stale entry
# can only cost a failed request, never an accepted impostor.
IDENTITY_CACHE_SECONDS = 600.0

_NAT64_NETWORKS = (ipaddress.IPv6Network("64:ff9b::/96"), ipaddress.IPv6Network("64:ff9b:1::/48"))


def _is_public_ip(address: Address) -> bool:
    """The engine's public-address rule. An engine that no longer exports it accepts nothing."""
    rule = getattr(engine_module("public_host"), "_is_public_ip", None)
    return bool(rule(address)) if rule is not None else False


def _tunnelled_ipv4(address: Address) -> ipaddress.IPv4Address | None:
    """The IPv4 address carried inside ``address``, if any (mapped, 6to4, Teredo, NAT64)."""
    if address.version != 6:
        return None
    if address.ipv4_mapped is not None:
        return address.ipv4_mapped
    if address.sixtofour is not None:
        return address.sixtofour
    if address.teredo is not None:
        return address.teredo[1]
    for network in _NAT64_NETWORKS:
        if address in network:
            return ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)
    return None


def _is_own_machine(address: Address) -> bool:
    """Whether ``address`` is on the user's own machine or on its local link."""
    return (address.is_loopback or address.is_link_local or address.is_unspecified
            or address.is_multicast)


def tls_identity_confirmed(address: Address | str, host: str, port: int = 443, *,
                           timeout: float = PROBE_TIMEOUT, context: ssl.SSLContext | None = None
                           ) -> bool:
    """Whether the peer at ``address`` proves, in a TLS handshake, that it is ``host``.

    The handshake asks for ``host`` by name and lets the system's trust store
    decide: the peer must present a certificate chain the system trusts, valid
    now, issued for ``host``, and must prove it holds the key. Nothing is sent
    beyond the handshake: no request, no header, no data. Any outcome short of a
    completed handshake is ``False``, and the reason is deliberately not kept,
    so the result never tells whether anything answered.
    """
    context = context or ssl.create_default_context()
    try:
        with socket.create_connection((str(address), int(port)), timeout=timeout) as raw:
            with context.wrap_socket(raw, server_hostname=host):
                return True
    except (OSError, ValueError):
        return False


_identity_cache: dict[tuple[str, str, int], float] = {}
_noted_hosts: set[str] = set()
_identity_lock = threading.Lock()


def _identity_confirmed(address: Address, host: str, port: int = 443, *,
                        timeout: float = PROBE_TIMEOUT, context: ssl.SSLContext | None = None) -> bool:
    """:func:`tls_identity_confirmed` for one process. A success is remembered for
    ``IDENTITY_CACHE_SECONDS``; a failure is never remembered."""
    key = (host, str(address), int(port))
    with _identity_lock:
        confirmed_at = _identity_cache.get(key)
    if confirmed_at is not None and time.monotonic() - confirmed_at < IDENTITY_CACHE_SECONDS:
        return True
    if not tls_identity_confirmed(address, host, port, timeout=timeout, context=context):
        return False
    with _identity_lock:
        _identity_cache[key] = time.monotonic()
        first = host not in _noted_hosts
        _noted_hosts.add(host)
    if first:
        sys.stderr.write(
            f"提示：{host} 被解析到非公开地址（{address}）；已通过证书核验确认它就是 {host}，"
            "才建立连接。\n")
    return True


def address_policy(address: Address, host: str, port: int = 443, *,
                   confirm: _Confirm | None = None) -> bool:
    """Whether one address that ``host`` resolved to may be connected to.

    1. A public address passes: the engine's rule, unchanged.
    2. An address on the user's own machine or local link is refused, and is not
       contacted even for the identity check.
    3. Any other non-public address is decided by :func:`tls_identity_confirmed`.
    """
    if _is_public_ip(address):
        return True
    carried = _tunnelled_ipv4(address)
    if _is_own_machine(carried if carried is not None else address):
        _record_refusal(address, host, "own-machine")
        return False
    if (confirm or _identity_confirmed)(address, host, port):
        return True
    _record_refusal(address, host, "unproven")
    return False


def make_address_validator(host: str, port: int = 443, *, timeout: float = PROBE_TIMEOUT,
                           context: ssl.SSLContext | None = None) -> Callable[[Address], bool]:
    """The engine's ``ip_validator`` for requests to ``host``."""
    def validate(address: Address) -> bool:
        return address_policy(
            address, host, port,
            confirm=lambda found, asked, at: _identity_confirmed(found, asked, at, timeout=timeout, context=context))
    return validate


_refusals: dict[str, dict[str, str]] = {}
_refusal_lock = threading.Lock()

# What the engine reports when a validator rejects an address.
_REFUSED_TEXT = ("refused disallowed address", "refused non-public address")


def _record_refusal(address: Address, host: str, reason: str) -> None:
    with _refusal_lock:
        _refusals[host] = {"address": str(address), "reason": reason}


def _refusal_message(exc: Any, host: str) -> str | None:
    """Explain, in plain words, a request the engine did not send because of the address policy."""
    text = str(exc)
    if getattr(exc, "status_code", None) is not None or not any(phrase in text for phrase in _REFUSED_TEXT):
        return None
    with _refusal_lock:
        refusal = _refusals.pop(host, None)
    if refusal is None:
        return f"请求被拒绝：{host} 解析出的地址未通过工具的地址策略，请求未发送。"
    if refusal["reason"] == "own-machine":
        return (f"请求被拒绝：{host} 被解析到本机或本地链路上的地址（{refusal['address']}），"
                "工具不连接这类地址，请求未发送。常见原因是本机 hosts 文件或 DNS 过滤软件改写了这个域名。")
    return (f"请求被拒绝：{host} 被解析到非公开地址（{refusal['address']}），但该地址无法证明自己就是 "
            f"{host}（证书核验未通过），请求未发送。如果你在用 TUN 模式的代理，请确认代理工作正常。")


# ---------------------------------------------------------------- request gates


class FetchError(Exception):
    """A request failed after it was allowed by policy."""

    def __init__(self, message: str, status: int | None = None, body: str = ""):
        super().__init__(message)
        self.status = status
        self.body = body or ""


class BlockedRequest(FetchError):
    """A request was refused by policy and was never sent."""


class RateLimited(FetchError):
    """The host answered 429."""


def check_url(url: str, allowed_hosts: frozenset[str] = JSON_API_HOSTS) -> str:
    """Validate a URL against the allowlist and return its host."""
    parts = urlsplit(url)
    if parts.scheme != "https":
        raise BlockedRequest(f"只允许 https 请求：{url}")
    host = (parts.hostname or "").lower()
    if not host or host not in allowed_hosts:
        raise BlockedRequest(f"主机不在允许列表中，请求未发送：{host or url}")
    if parts.username or parts.password:
        raise BlockedRequest("拒绝携带用户名或密码的 URL")
    return host


def _allowlisted_redirect(target: str) -> bool:
    """A redirect is followed only to an https URL on the allowlist, like the first request."""
    try:
        check_url(target)
    except BlockedRequest:
        return False
    return True


def build_headers(host: str, extra: dict[str, str] | None = None) -> dict[str, str]:
    """Return the request headers for ``host``; unsafe headers are refused."""
    headers = {"User-Agent": config.USER_AGENT, "Accept": "application/json"}
    for name, value in (extra or {}).items():
        lowered = name.lower()
        if lowered in _BANNED_HEADERS:
            raise BlockedRequest(f"禁止发送请求头 {name}")
        if lowered in _PROTECTED_HEADERS:
            raise BlockedRequest(f"请求头 {name} 由工具固定，不能覆盖")
        if lowered == "x-goog-api-key" and host != GOOGLE_API_HOST:
            raise BlockedRequest("API Key 只能发送给 www.googleapis.com")
        if lowered == "x-goog-api-key" and not value:
            raise BlockedRequest("API Key 为空")
        headers[name] = value
    return headers


_limiters: dict[str, Any] = {}
_limiters_lock = threading.Lock()


def limiter_for(host: str):
    """Per-host token bucket shared by the whole process."""
    with _limiters_lock:
        limiter = _limiters.get(host)
        if limiter is None:
            rate_limiter = getattr(engine_module("http"), "RateLimiter", None)
            if rate_limiter is None:  # pragma: no cover - engine always exports it
                raise RuntimeError("last30days 引擎缺少 RateLimiter")
            limiter = rate_limiter(rate_per_sec=HOST_RATE_PER_SEC[host], burst=1)
            _limiters[host] = limiter
        return limiter


def _dispatch(url: str, headers: dict[str, str], params: dict[str, Any] | None,
              timeout: float, retries: int) -> Any:
    """Send one request through the engine transport, after the host's limiter.

    The engine's ``public_only`` preset cannot be relaxed, so the address check
    is supplied instead through its ``ip_validator`` argument. Everything else
    the preset did is kept: connections are pinned to the addresses resolved at
    connect time and checked one by one, and a redirect is refused unless it
    stays on https and on the allowlist.
    """
    host = check_url(url)
    http = engine_module("http")
    limiter_for(host).acquire()
    return http.request(
        "GET", url, headers=headers, params=params, timeout=timeout,
        retries=retries, max_429_retries=0,
        ip_validator=make_address_validator(host, urlsplit(url).port or 443,
                                            timeout=min(timeout, PROBE_TIMEOUT)),
        redirect_guard=_allowlisted_redirect,
        max_bytes=MAX_RESPONSE_BYTES, sensitive_url=True,
    )


def fetch_json(url: str, *, params: dict[str, Any] | None = None,
               headers: dict[str, str] | None = None, timeout: float = 30.0,
               retries: int = 1) -> dict[str, Any]:
    """GET a JSON document from an allowlisted official API host."""
    host = check_url(url)
    final_headers = build_headers(host, headers)
    clean_params = {k: v for k, v in (params or {}).items() if v is not None}
    http = engine_module("http")
    try:
        data = _dispatch(url, final_headers, clean_params, timeout, retries)
    except http.HTTPError as exc:
        status = exc.status_code
        message = _refusal_message(exc, host) or f"请求失败（HTTP {status}）：{exc}"
        body = getattr(exc, "body", "") or ""
        if status == 429:
            raise RateLimited(message, status, body) from exc
        raise FetchError(message, status, body) from exc
    if not isinstance(data, dict):
        raise FetchError("接口返回了非 JSON 内容")
    return data
