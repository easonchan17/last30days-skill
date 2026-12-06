"""Safety invariants: what the tool may never send, store or print."""

from __future__ import annotations

import ipaddress
import json
import shutil
import socket
import ssl
import subprocess
import threading
from types import SimpleNamespace
from typing import Any

import pytest

from game_research import collect, config, transport
from game_research import evidence as manual
from game_research import repository as repo
from game_research.sources import PlatformNotAllowed, steam, youtube
from tests.game_research import support as s

STEAM_URL = "https://api.steampowered.com/IUserReviewsService/GetAppReviews/v1/"


def test_transport_refuses_unsafe_urls_before_anything_is_sent(monkeypatch):
    sent: list[tuple] = []
    monkeypatch.setattr(transport, "_dispatch", lambda *args, **kwargs: sent.append(args) or {})
    for url in (
        "http://api.steampowered.com/x",
        "https://www.reddit.com/r/dummy/",
        "https://api.bilibili.com/x/v2/reply",
        "https://api.steampowered.com.evil.example/x",
        "https://user:pw@api.steampowered.com/x",
        "file:///etc/passwd",
    ):
        with pytest.raises(transport.BlockedRequest):
            transport.fetch_json(url)
    assert sent == []


def test_headers_identify_the_tool_honestly_and_carry_no_login_state(monkeypatch):
    seen: dict[str, str] = {}

    def dispatch(url, headers, params, timeout, retries):
        seen.update(headers)
        return {"ok": True}

    monkeypatch.setattr(transport, "_dispatch", dispatch)
    transport.fetch_json(STEAM_URL, params={"json": 1})
    assert seen["User-Agent"] == config.USER_AGENT
    assert config.TOOL_NAME in seen["User-Agent"] and "Mozilla" not in seen["User-Agent"]
    assert not {"cookie", "authorization", "proxy-authorization"} & {name.lower() for name in seen}

    host = "api.steampowered.com"
    for unsafe in ({"Cookie": "a=b"}, {"cookie": "a=b"}, {"Authorization": "Bearer x"},
                   {"User-Agent": "Mozilla/5.0"}, {"x-goog-api-key": "k"}):
        with pytest.raises(transport.BlockedRequest):
            transport.build_headers(host, unsafe)
    assert transport.build_headers("www.googleapis.com", {"X-goog-api-key": "k"})["X-goog-api-key"] == "k"
    with pytest.raises(transport.BlockedRequest):
        transport.build_headers("www.googleapis.com", {"X-goog-api-key": ""})


def test_unusable_answers_and_rate_limits_are_reported_as_errors(monkeypatch):
    monkeypatch.setattr(transport, "_dispatch", lambda *args, **kwargs: "not json")
    with pytest.raises(transport.FetchError):
        transport.fetch_json(STEAM_URL)

    http = transport.engine_module("http")

    def limited(url, headers, params, timeout, retries):
        raise http.HTTPError("HTTP 429", status_code=429, body="")

    monkeypatch.setattr(transport, "_dispatch", limited)
    with pytest.raises(transport.RateLimited):
        transport.fetch_json(STEAM_URL)


def test_request_spacing_stays_conservative_for_every_host():
    assert set(transport.HOST_RATE_PER_SEC) == set(transport.JSON_API_HOSTS)
    assert transport.limiter_for("api.steampowered.com").rate <= 0.5
    assert transport.limiter_for("www.googleapis.com").rate <= 2.0


def test_secrets_are_redacted_and_youtube_errors_do_not_echo_the_key():
    assert config.redact("key=abc123 x", ("abc123",)) == "key=*** x"
    body = json.dumps({"error": {"code": 403, "errors": [{"reason": "quotaExceeded"}]}})
    exc = transport.FetchError("YouTube 接口调用失败（HTTP 403）", 403, body + s.DUMMY_KEY)
    mapped = youtube._map_error(exc, (s.DUMMY_KEY,))
    assert isinstance(mapped, youtube.QuotaExceeded)
    assert s.DUMMY_KEY not in str(mapped)
    disabled = transport.FetchError("x", 403, json.dumps({"error": {"errors": [{"reason": "commentsDisabled"}]}}))
    assert isinstance(youtube._map_error(disabled, ()), youtube.CommentsDisabled)


def test_missing_api_key_stops_before_any_request():
    with pytest.raises(youtube.MissingApiKey):
        youtube.make_call(lambda *args, **kwargs: None, "   ")


def test_keys_file_must_be_readable_by_the_owner_only(tmp_path):
    path = tmp_path / "keys.env"
    path.write_text(f"GAME_RESEARCH_YOUTUBE_API_KEY={s.DUMMY_KEY}\n", encoding="utf-8")
    path.chmod(0o600)
    settings = config.load_settings({"GAME_RESEARCH_KEYS_FILE": str(path)})
    assert settings.youtube_api_key == s.DUMMY_KEY and settings.keys_source == "file"
    path.chmod(0o644)
    with pytest.raises(PermissionError):
        config.load_settings({"GAME_RESEARCH_KEYS_FILE": str(path)})


def test_only_the_declared_settings_exist_and_the_search_budget_is_capped(tmp_path):
    keys = tmp_path / "keys.env"
    keys.write_text("GAME_RESEARCH_ENABLE_KEYLOL=0\n", encoding="utf-8")
    keys.chmod(0o600)
    settings = config.load_settings({
        "GAME_RESEARCH_YOUTUBE_API_KEY": "k", "GAME_RESEARCH_KEYS_FILE": str(keys),
        "GAME_RESEARCH_YOUTUBE_SEARCH_BUDGET": "5000",
    })
    assert settings.youtube_api_key == "k" and settings.keys_source == "env"
    assert settings.youtube_search_budget == 100  # never above the platform's daily quota
    assert settings.keylol_enabled is False
    assert config.load_settings({"GAME_RESEARCH_ENABLE_KEYLOL": "1"}).keylol_enabled is True
    assert config.load_settings({}).keylol_enabled is False


def test_api_key_travels_only_in_a_header_and_never_reaches_the_database(store, tmp_path):
    ids = s.seed(store)
    fetch = (s.FakeFetch()
             .route("search", s.yt_search(["vid001"]))
             .route("/videos", s.yt_videos(["vid001"]))
             .route("commentThreads", s.yt_threads_page([s.yt_thread(s.yt_comment("c1", " Dummy comment "))])))
    result = collect.collect_youtube(store, ids["run"], ids["game"], api_key=s.DUMMY_KEY,
                                     fetch=fetch, search_budget=5, video_ids=["https://youtu.be/vid001"])
    assert result.comments == 1 and fetch.calls
    assert all(call["headers"] == {"X-goog-api-key": s.DUMMY_KEY} for call in fetch.calls)
    assert all(s.DUMMY_KEY not in call["url"] for call in fetch.calls)
    assert s.DUMMY_KEY not in "\n".join(store.iterdump())
    assert s.DUMMY_KEY.encode() not in (tmp_path / "evidence.db").read_bytes()


def test_steam_author_identifier_is_hashed_and_only_the_link_keeps_it(store):
    ids = s.seed(store)
    steam_id = "76500000000009999"
    fetch = s.FakeFetch().route("GetAppReviews", s.steam_page([s.steam_review("r1", steamid=steam_id)]))
    collect.collect_steam_reviews(store, ids["run"], ids["game"], fetch=fetch, window_days=None)
    row = store.execute("SELECT * FROM threads WHERE external_id = 'r1'").fetchone()
    assert len(row["author_key"]) == 16 and steam_id not in row["author_key"]
    assert steam_id not in row["stats_json"] and not row["author_display"]
    assert row["url"] == f"https://steamcommunity.com/profiles/{steam_id}/recommended/{s.STEAM_APPID}/"


def test_author_keys_differ_between_databases_and_across_platforms(store, tmp_path):
    first = repo.author_key(store, "youtube", "UC1")
    assert first == repo.author_key(store, "youtube", "UC1")
    assert first != repo.author_key(store, "steam", "UC1")
    other = repo.open_store(tmp_path / "other.db")
    try:
        assert first != repo.author_key(other, "youtube", "UC1")
    finally:
        other.close()


def test_manual_entry_performs_no_request_and_checks_the_host(store):
    ids = s.seed(store)
    with pytest.raises(PlatformNotAllowed):
        manual.import_evidence(store, ids["run"], [
            {"platform": "bilibili", "url": "https://www.reddit.com/r/dummy/", "text": "x"}])
    with pytest.raises(PlatformNotAllowed):
        manual.import_evidence(store, ids["run"], [
            {"platform": "reddit", "url": "https://evil.example/redirect?u=reddit.com", "text": "x"}])
    with pytest.raises(PlatformNotAllowed):
        manual.import_evidence(store, ids["run"], [
            {"platform": "scrapecreators", "url": "https://api.scrapecreators.com/v1/reddit/search", "text": "x"}])
    assert store.execute("SELECT COUNT(*) AS n FROM threads").fetchone()["n"] == 0


def test_removed_evidence_is_never_brought_back_by_a_recollect(store):
    ids = s.seed(store)
    review = s.steam_review("r1")
    fetch = s.FakeFetch().route("GetAppReviews", s.steam_page([review]))
    collect.collect_steam_reviews(store, ids["run"], ids["game"], fetch=fetch, window_days=None)
    thread_id = store.execute("SELECT id FROM threads WHERE external_id = 'r1'").fetchone()["id"]
    repo.mark_removed(store, "thread", thread_id)
    collect.collect_steam_reviews(store, ids["run"], ids["game"], fetch=fetch, window_days=None)
    row = store.execute("SELECT status, body_text FROM threads WHERE id = ?", (thread_id,)).fetchone()
    assert row["status"] == "removed" and row["body_text"] == ""


class _NoLimiter:
    def acquire(self, deadline_monotonic=None, cancel=None):
        return None


def test_dispatch_sends_every_request_through_the_hardened_engine_transport(monkeypatch):
    """The real ``_dispatch`` (not a stand-in): engine options and error mapping."""
    http = transport.engine_module("http")
    seen: dict[str, Any] = {}

    def request(method, url, **kwargs):
        seen.update(method=method, url=url, **kwargs)
        return {"ok": True}

    monkeypatch.setattr(http, "request", request)
    monkeypatch.setattr(transport, "limiter_for", lambda host: _NoLimiter())
    transport.fetch_json(STEAM_URL, params={"json": 1, "input_json": "{}"})
    assert seen["method"] == "GET" and seen["url"] == STEAM_URL
    assert seen["params"] == {"json": 1, "input_json": "{}"}
    assert seen["sensitive_url"] is True
    assert seen["max_429_retries"] == 0 and seen["retries"] == 1
    assert seen["max_bytes"] == transport.MAX_RESPONSE_BYTES
    # The address policy rides the engine's caller-validator hook: connections
    # stay pinned to the individually validated addresses, without the engine's
    # ``public_only`` preset (which cannot accept a non-public address at all).
    assert seen.get("public_only") in (None, False)
    validator = seen["ip_validator"]
    assert callable(validator)
    assert validator(ipaddress.ip_address("8.8.8.8"))
    assert not validator(ipaddress.ip_address("127.0.0.1"))
    # A redirect gets the same gates as the first request.
    assert seen["redirect_guard"] is transport._allowlisted_redirect

    def refused(method, url, **kwargs):
        raise http.HTTPError("HTTP 403", status_code=403, body="denied")

    monkeypatch.setattr(http, "request", refused)
    with pytest.raises(transport.FetchError) as caught:
        transport.fetch_json(STEAM_URL)
    assert caught.value.status == 403 and not isinstance(caught.value, transport.RateLimited)
    assert "HTTP 403" in str(caught.value)


def test_a_redirect_may_only_stay_on_https_and_on_the_allowlist():
    """The first request is checked by ``check_url``; a redirect must pass the same check."""
    assert transport._allowlisted_redirect("https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/")
    for target in (
        "http://api.steampowered.com/x",                 # TLS downgrade
        "https://steamcommunity.com/x",                  # not an API host
        "https://www.reddit.com/r/dummy/",
        "https://user:pw@api.steampowered.com/x",
        "https://api.steampowered.com.evil.example/x",
        "file:///etc/passwd",
    ):
        assert not transport._allowlisted_redirect(target), target


# ---------------------------------------------------------------- address policy

def _ip(text: str):
    return ipaddress.ip_address(text)


def _recording(result: bool):
    """An identity check that records what it was asked and answers ``result``."""
    asked: list[tuple[str, str, int]] = []

    def confirm(address, host, port):
        asked.append((str(address), host, port))
        return result
    return asked, confirm


def test_public_addresses_pass_the_engine_rule_unchanged_and_are_never_probed():
    asked, confirm = _recording(True)
    for public in ("8.8.8.8", "151.101.1.140", "2606:4700::1111"):
        address = _ip(public)
        assert transport._is_public_ip(address), public
        assert transport.address_policy(address, "api.steampowered.com", 443, confirm=confirm), public
    assert asked == []


def test_addresses_on_the_own_machine_are_refused_without_being_contacted():
    """Whatever they could prove, loopback and link-local addresses are never reached,
    not even by the identity check. 169.254.169.254 is the cloud metadata service."""
    asked, confirm = _recording(True)
    for own_machine in ("127.0.0.1", "127.8.8.8", "::1", "::ffff:127.0.0.1", "169.254.169.254",
                        "fe80::1", "::ffff:169.254.169.254", "0.0.0.0", "::", "224.0.0.1", "ff02::1"):
        address = _ip(own_machine)
        assert not transport._is_public_ip(address), own_machine
        assert not transport.address_policy(address, "api.steampowered.com", 443, confirm=confirm), own_machine
    assert asked == []


def test_any_other_non_public_address_is_decided_by_the_identity_check():
    """No address range is trusted or excluded by name: a proxy's fake IP, a LAN
    address and an IPv6 ULA are all judged the same way, by what they can prove."""
    for non_public in ("198.18.0.46", "198.19.255.255", "10.1.2.3", "192.168.1.1", "172.16.0.9",
                       "100.64.0.1", "240.0.0.1", "fd00::1", "::ffff:198.18.0.46"):
        address = _ip(non_public)
        assert not transport._is_public_ip(address), non_public
        asked, proven = _recording(True)
        assert transport.address_policy(address, "api.steampowered.com", 443, confirm=proven), non_public
        assert asked == [(non_public, "api.steampowered.com", 443)]
        asked, unproven = _recording(False)
        assert not transport.address_policy(address, "api.steampowered.com", 443, confirm=unproven), non_public


def test_an_address_is_judged_by_the_address_tunnelled_inside_it():
    """6to4, Teredo and NAT64 each carry an IPv4 address; that is the address judged."""
    carrying = ("2002:c612:2e::",                      # 6to4
                "2001:0:4136:e378:8000:0:39ed:ffd1",    # Teredo
                "64:ff9b::c612:2e", "64:ff9b:1::c612:2e")  # NAT64
    for text in carrying:
        address = _ip(text)
        assert transport._tunnelled_ipv4(address) == _ip("198.18.0.46"), text
        assert not transport._is_public_ip(address), text
        asked, proven = _recording(True)
        assert transport.address_policy(address, "api.steampowered.com", 443, confirm=proven), text
        assert asked == [(text, "api.steampowered.com", 443)]
    # An address carrying one on the user's own machine is refused without contact.
    for text in ("2002:7f00:1::", "::ffff:127.0.0.1"):
        asked, confirm = _recording(True)
        assert not transport.address_policy(_ip(text), "api.steampowered.com", 443, confirm=confirm), text
        assert asked == []


def test_the_validator_bound_for_one_request_judges_that_requests_host(monkeypatch):
    asked: list[tuple] = []

    def confirm(address, host, port, **kwargs):
        asked.append((str(address), host, port, kwargs["timeout"]))
        return True

    monkeypatch.setattr(transport, "_identity_confirmed", confirm)
    validate = transport.make_address_validator("www.googleapis.com", 443, timeout=3)
    assert validate(_ip("8.8.8.8"))
    assert not validate(_ip("127.0.0.1"))
    assert asked == []  # neither is put to the identity check
    assert validate(_ip("198.18.0.46"))
    assert asked == [("198.18.0.46", "www.googleapis.com", 443, 3)]


# ---------------------------------------------------------------- TLS identity check

@pytest.fixture
def tls_peer(tmp_path):
    """A TLS server on 127.0.0.1 holding a certificate, issued by a test-only CA,
    for ``api.steampowered.com``. Its key material is made for the test and thrown away."""
    openssl = shutil.which("openssl")
    if openssl is None:
        pytest.skip("需要 openssl 命令来生成测试证书")

    def run(*args: str) -> None:
        subprocess.run([openssl, *args], cwd=tmp_path, check=True, capture_output=True, timeout=60)

    run("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "ca.key", "-out", "ca.pem", "-days", "2",
        "-subj", "/CN=game-research test-only CA", "-addext", "basicConstraints=critical,CA:TRUE",
        "-addext", "subjectKeyIdentifier=hash", "-addext", "keyUsage=critical,keyCertSign,cRLSign")
    run("req", "-newkey", "rsa:2048", "-nodes", "-keyout", "leaf.key", "-out", "leaf.csr",
        "-subj", "/CN=api.steampowered.com")
    (tmp_path / "ext.cnf").write_text(
        "subjectAltName=DNS:api.steampowered.com\n"
        "subjectKeyIdentifier=hash\n"
        "authorityKeyIdentifier=keyid,issuer\n"
        "basicConstraints=CA:FALSE\n"
        "keyUsage=critical,digitalSignature,keyEncipherment\n"
        "extendedKeyUsage=serverAuth\n", encoding="utf-8")
    run("x509", "-req", "-in", "leaf.csr", "-CA", "ca.pem", "-CAkey", "ca.key", "-CAcreateserial",
        "-out", "leaf.pem", "-days", "2", "-extfile", "ext.cnf")

    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(tmp_path / "leaf.pem", tmp_path / "leaf.key")
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(8)
    listener.settimeout(0.2)
    peer = SimpleNamespace(port=listener.getsockname()[1], accepted=[], received=[],
                           trusting=ssl.create_default_context(cafile=str(tmp_path / "ca.pem")))
    stop = threading.Event()

    def serve() -> None:
        while not stop.is_set():
            try:
                connection, _ = listener.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            peer.accepted.append(connection.getpeername())
            try:
                connection.settimeout(5)
                with server.wrap_socket(connection, server_side=True) as channel:
                    data = channel.recv(4096)
                    if data:
                        peer.received.append(data)
            except (ssl.SSLError, OSError):
                pass

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        yield peer
    finally:
        stop.set()
        listener.close()
        thread.join(timeout=10)


def test_identity_is_proven_only_by_a_certificate_the_system_trusts_for_that_host(tls_peer):
    check = transport.tls_identity_confirmed
    # The peer holds a certificate for api.steampowered.com, issued by a CA the check was told to trust.
    assert check("127.0.0.1", "api.steampowered.com", tls_peer.port, timeout=5, context=tls_peer.trusting)
    # The same peer with the same certificate is no proof of being another allowlisted host.
    assert not check("127.0.0.1", "store.steampowered.com", tls_peer.port, timeout=5, context=tls_peer.trusting)
    # The same peer proves nothing to a client that uses the system's trust store, which never heard of the CA.
    assert not check("127.0.0.1", "api.steampowered.com", tls_peer.port, timeout=5)


def test_the_identity_check_sends_a_handshake_and_nothing_else(tls_peer):
    transport.tls_identity_confirmed("127.0.0.1", "api.steampowered.com", tls_peer.port,
                                     timeout=5, context=tls_peer.trusting)
    assert len(tls_peer.accepted) == 1
    assert tls_peer.received == []  # no request line, no header, no data


def test_a_peer_that_never_completes_the_handshake_proves_nothing():
    """A listener that accepts the connection and then stays silent."""
    silent = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    silent.bind(("127.0.0.1", 0))
    silent.listen(4)
    silent.settimeout(0.2)
    stop = threading.Event()

    def stall() -> None:
        while not stop.is_set():
            try:
                connection, _ = silent.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            try:
                connection.settimeout(5)
                connection.recv(4096)  # the ClientHello is read; nothing is ever answered
            except OSError:
                pass

    thread = threading.Thread(target=stall, daemon=True)
    thread.start()
    try:
        assert not transport.tls_identity_confirmed("127.0.0.1", "api.steampowered.com",
                                                    silent.getsockname()[1], timeout=1)
    finally:
        stop.set()
        silent.close()
        thread.join(timeout=10)


def test_a_confirmed_identity_is_checked_once_per_process_and_a_failure_is_never_kept(monkeypatch, tls_peer, capsys):
    monkeypatch.setattr(transport, "_identity_cache", {})
    monkeypatch.setattr(transport, "_noted_hosts", set())
    handshakes: list[str] = []
    real = transport.tls_identity_confirmed

    def counting(address, host, port, **kwargs):
        handshakes.append(host)
        return real(address, host, port, **kwargs)

    monkeypatch.setattr(transport, "tls_identity_confirmed", counting)

    def confirm(host: str) -> bool:
        return transport._identity_confirmed("127.0.0.1", host, tls_peer.port,
                                             timeout=5, context=tls_peer.trusting)

    assert confirm("api.steampowered.com") and confirm("api.steampowered.com")
    assert handshakes == ["api.steampowered.com"]
    notice = capsys.readouterr().err
    assert notice.count("api.steampowered.com") >= 1
    assert not confirm("store.steampowered.com") and not confirm("store.steampowered.com")
    assert handshakes == ["api.steampowered.com", "store.steampowered.com", "store.steampowered.com"]
    # The user is told once per host that a non-public address was accepted.
    assert "store.steampowered.com" not in capsys.readouterr().err


def test_the_real_engine_never_contacts_an_address_on_the_own_machine(tls_peer):
    """The real ``http.request`` with this module's validator. The peer here could pass the
    identity check (its certificate is trusted for the hostname), but it sits on 127.0.0.1,
    so the engine refuses before opening a connection."""
    http = transport.engine_module("http")
    url = f"https://127.0.0.1:{tls_peer.port}/ISteamNews/GetNewsForApp/v2/"
    validator = transport.make_address_validator("api.steampowered.com", tls_peer.port,
                                                 timeout=5, context=tls_peer.trusting)
    with pytest.raises(http.HTTPError) as caught:
        http.request("GET", url, headers={"User-Agent": "game-research-test"},
                     ip_validator=validator, retries=0, timeout=5)
    assert "refused" in str(caught.value) and "address" in str(caught.value)
    assert tls_peer.accepted == []


# ---------------------------------------------------------------- what the user is told

def test_a_refused_address_is_explained_in_plain_language(monkeypatch):
    """The engine's refusal reaches the user as guidance, never as jargon."""
    http = transport.engine_module("http")

    def refused(method, url, **kwargs):
        raise http.HTTPError("URL Error: refused disallowed address")

    monkeypatch.setattr(http, "request", refused)
    monkeypatch.setattr(transport, "limiter_for", lambda host: _NoLimiter())

    def refuses(address: str, confirm):
        transport._refusals.clear()
        assert not transport.address_policy(_ip(address), "api.steampowered.com", 443, confirm=confirm)
        with pytest.raises(transport.FetchError) as caught:
            transport.fetch_json(STEAM_URL)
        return str(caught.value)

    unproven = refuses("198.18.0.46", _recording(False)[1])
    assert "非公开地址（198.18.0.46）" in unproven and "无法证明自己就是 api.steampowered.com" in unproven
    own_machine = refuses("127.0.0.1", _recording(True)[1])
    assert "本机或本地链路上的地址（127.0.0.1）" in own_machine
    for message in (unproven, own_machine):
        assert "请求未发送" in message and "refused" not in message
    transport._refusals.clear()
    with pytest.raises(transport.FetchError) as caught:
        transport.fetch_json(STEAM_URL)
    assert "未通过工具的地址策略" in str(caught.value)
