"""Category metrics: hard numbers per game, from keyless official Steam endpoints.

Four kinds of numbers land in ``game_metrics`` (one row per game/metric/
language, refreshed in place):

- ``reviews_lifetime`` — reviews matching the language filter, all time
  (the API's own ``query_summary`` counter);
- ``reviews_window`` — the same counter under the window's date filter
  (the exact window volume, even though a run only pages a sample);
- ``concurrent_players`` — ``ISteamUserStats/GetNumberOfCurrentPlayers``,
  instantaneous at capture time;
- ``release_date`` — from the store app details, normalized to ISO when
  parseable.

Every request goes through the same transport as the collectors: official
host, honest UA, no cookies. The caveats travel with the numbers into the
heat ranking so a reader never mistakes an instantaneous count for an
average, or a three-language total for a worldwide one.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from . import repository as repo, transport
from .sources import steam

JSONFetch = Callable[..., dict[str, Any]]

DEFAULT_LANGUAGES = ("schinese", "tchinese", "english")


def record_metric(conn: sqlite3.Connection, game_id: int, metric: str, value: str,
                  *, language: str = "", caveat: str = "") -> None:
    """Upsert one metric row; the newest capture wins, caveats ride along."""
    repo.get_game(conn, game_id)
    conn.execute(
        "INSERT INTO game_metrics (game_id, metric, language, value, captured_at, caveat) "
        "VALUES (?, ?, ?, ?, ?, ?) "
        "ON CONFLICT (game_id, metric, language) DO UPDATE SET "
        "value = excluded.value, captured_at = excluded.captured_at, caveat = excluded.caveat",
        (game_id, metric, language, str(value), repo.utcnow(), caveat),
    )


def _iso_release(text: str) -> str:
    """Normalize the store's localized release text to an ISO date; keep the raw text if unparseable."""
    text = (text or "").strip()
    for fmt, pattern in (
        ("%b %d, %Y", "english"),   # "Aug 5, 2026"
        ("%d %b, %Y", "english"),   # "5 Aug, 2026"
        ("%Y年%m月%d日", "schinese"),  # "2026年8月5日"
        ("%Y-%m-%d", "iso"),
    ):
        try:
            normalized = text.replace(" 年 ", "年").replace(" 月 ", "月").replace(" 日", "日")
            parsed = datetime.strptime(normalized.replace(" ", "") if pattern == "schinese" else text, fmt)
            return parsed.date().isoformat()
        except ValueError:
            continue
    return text


def capture_steam_metrics(conn: sqlite3.Connection, game_id: int, *,
                          languages: tuple[str, ...] = DEFAULT_LANGUAGES,
                          window_days: int | None = 365, with_players: bool = True,
                          fetch: JSONFetch | None = None) -> dict[str, Any]:
    """Capture every metric for one game; returns what was recorded.

    The totals come from a one-row probe per language: the API's
    ``query_summary`` reports the whole filter's match count on any page, so
    one request per language covers both lifetime and window numbers.
    """
    counted = {"n": 0}
    real_fetch = fetch or transport.fetch_json

    def fetch_counting(url: str, **kwargs: Any) -> dict[str, Any]:
        counted["n"] += 1
        return real_fetch(url, **kwargs)

    def probe_totals(appid: int, language: str, *, windowed: bool) -> int | None:
        start_ts = end_ts = None
        if windowed:
            end = datetime.now(timezone.utc)
            start = end - timedelta(days=int(window_days or 365))
            start_ts, end_ts = int(start.timestamp()), int(end.timestamp())
        captured: dict[str, int] = {}

        def fetch_capture(url: str, **kwargs: Any) -> dict[str, Any]:
            data = fetch_counting(url, **kwargs)
            response = data.get("response") if isinstance(data, dict) else None
            summary = response.get("query_summary") if isinstance(response, dict) else None
            total = summary.get("total_reviews") if isinstance(summary, dict) else None
            if isinstance(total, int) and total >= 0:
                captured["total"] = total
            return data

        list(steam.iter_reviews(fetch_capture, appid, languages=(language,),
                                start_ts=start_ts, end_ts=end_ts, page_size=1, max_pages=1))
        return captured.get("total")

    appid = int(repo.get_game(conn, game_id)["steam_appid"] or 0)
    if not appid:
        raise repo.RepositoryError(f"游戏 {game_id} 没有登记 Steam AppID")
    recorded: list[dict[str, str]] = []
    caveat = f"仅统计语言：{','.join(languages)}"

    for language in languages:
        lifetime = probe_totals(appid, language, windowed=False)
        if lifetime is not None:
            record_metric(conn, game_id, "reviews_lifetime", str(lifetime), language=language,
                          caveat=caveat)
            recorded.append({"metric": "reviews_lifetime", "language": language,
                             "value": str(lifetime)})
        if window_days:
            windowed = probe_totals(appid, language, windowed=True)
            if windowed is not None:
                record_metric(conn, game_id, "reviews_window", str(windowed), language=language,
                              caveat=f"{caveat}；窗口 {int(window_days)} 天")
                recorded.append({"metric": "reviews_window", "language": language,
                                 "value": str(windowed)})

    if with_players:
        data = fetch_counting(
            "https://api.steampowered.com/ISteamUserStats/GetNumberOfCurrentPlayers/v1/",
            params={"appid": appid})
        count = (data.get("response") or {}).get("player_count")
        if isinstance(count, int):
            record_metric(conn, game_id, "concurrent_players", str(count),
                          caveat="瞬时值：采集那一刻的在线人数，不是日均")
            recorded.append({"metric": "concurrent_players", "language": "", "value": str(count)})

    details = steam.fetch_app_details(fetch_counting, appid, language="schinese")
    if details:
        release = _iso_release(str(details.get("release_date") or ""))
        record_metric(conn, game_id, "release_date", release)
        recorded.append({"metric": "release_date", "language": "", "value": release})

    conn.commit()
    return {"game_id": game_id, "appid": appid, "requests": counted["n"], "recorded": recorded}
