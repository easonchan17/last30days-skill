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
                  *, language: str = "", period: str = "", caveat: str = "") -> None:
    """Upsert one metric row; the newest capture wins, caveats ride along.

    ``period`` distinguishes the same metric across time buckets (e.g.
    ``reviews_month`` for ``2026-06``); empty for timeless metrics.
    """
    repo.get_game(conn, game_id)
    conn.execute(
        "INSERT INTO game_metrics (game_id, metric, language, period, value, captured_at, caveat) "
        "VALUES (?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT (game_id, metric, language, period) DO UPDATE SET "
        "value = excluded.value, captured_at = excluded.captured_at, caveat = excluded.caveat",
        (game_id, metric, language, period, str(value), repo.utcnow(), caveat),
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


# ---------------------------------------------------------------- monthly timeline

def month_windows(months: int, as_of: str | None = None) -> list[tuple[str, str, str]]:
    """The last ``months`` calendar months as ``(period, start_iso, end_exclusive_iso)``.

    Windows are month boundaries, not rolling 30-day spans, so consecutive
    buckets never overlap and sum to the whole range. The final month is
    capped at ``as_of`` (or today) so it never counts beyond the study date.
    """
    from datetime import date

    anchor = date.fromisoformat(as_of) if as_of else datetime.now(timezone.utc).date()
    first_of_anchor = anchor.replace(day=1)
    out: list[tuple[str, str, str]] = []
    for offset in range(int(months) - 1, -1, -1):
        year, month = first_of_anchor.year, first_of_anchor.month
        total = month - 1 - offset
        year += total // 12
        month = total % 12 + 1
        start = date(year, month, 1)
        next_year, next_month = (year + 1, 1) if month == 12 else (year, month + 1)
        end = date(next_year, next_month, 1)
        cap = min(end, anchor + timedelta(days=1))  # never count past the anchor date
        out.append((start.isoformat()[:7], start.isoformat(), cap.isoformat()))
    return out


def _month_start_ts(iso_date: str) -> int:
    moment = datetime.fromisoformat(iso_date).replace(tzinfo=timezone.utc)
    return int(moment.timestamp())


def capture_steam_monthly(conn: sqlite3.Connection, game_id: int, *,
                          languages: tuple[str, ...] = DEFAULT_LANGUAGES,
                          months: int = 12, as_of: str | None = None,
                          fetch: JSONFetch | None = None) -> dict[str, Any]:
    """One probe per language per month: the exact review volume of each month.

    The API's ``query_summary`` counter answers on any page, so a single
    one-row request per (month, language) yields the full month's count.
    Rows land as ``reviews_month`` with ``period = YYYY-MM``; months are
    calendar months so consecutive series can be summed and compared.
    """
    appid = int(repo.get_game(conn, game_id)["steam_appid"] or 0)
    if not appid:
        raise repo.RepositoryError(f"游戏 {game_id} 没有登记 Steam AppID")
    counted = {"n": 0}
    real_fetch = fetch or transport.fetch_json

    def fetch_counting(url: str, **kwargs: Any) -> dict[str, Any]:
        counted["n"] += 1
        return real_fetch(url, **kwargs)

    windows = month_windows(months, as_of)
    recorded: dict[str, dict[str, int]] = {}
    caveat = f"仅统计语言：{','.join(languages)}；自然月，锚点 {windows[-1][2]}"
    for period, start_iso, end_iso in windows:
        start_ts = _month_start_ts(start_iso)
        end_ts = _month_start_ts(end_iso)
        for language in languages:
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
                                    start_ts=start_ts, end_ts=end_ts,
                                    page_size=1, max_pages=1))
            total = captured.get("total")
            if total is not None:
                record_metric(conn, game_id, "reviews_month", str(total),
                              language=language, period=period, caveat=caveat)
                recorded.setdefault(period, {})[language] = total
    conn.commit()
    return {"game_id": game_id, "appid": appid, "requests": counted["n"],
            "months": [w[0] for w in windows], "recorded": recorded}


def render_timeline(conn: sqlite3.Connection, game_id: int, *,
                    languages: tuple[str, ...] = DEFAULT_LANGUAGES) -> str:
    """The stored monthly series as a compact Markdown table, oldest first."""
    game = repo.get_game(conn, game_id)
    label = {"schinese": "简中", "tchinese": "繁中", "english": "英文"}
    rows = conn.execute(
        "SELECT period, language, value, captured_at, caveat FROM game_metrics "
        "WHERE game_id = ? AND metric = 'reviews_month' ORDER BY period", (game_id,)).fetchall()
    out = [f"# 逐月评价量 · {game['name_official']}", ""]
    if not rows:
        out.append("暂无逐月数据。先运行 `metrics timeline --game <编号> --months 12`。")
        return "\n".join(out) + "\n"
    periods = sorted({r["period"] for r in rows})
    per: dict[tuple[str, str], int] = {(r["period"], r["language"]): int(r["value"]) for r in rows}
    header = "| 月份 | " + " | ".join(label.get(l, l) for l in languages) + " | 合计 |"
    out += [header, "|---" * (len(languages) + 2) + "|"]
    for period in periods:
        values = [per.get((period, lang)) for lang in languages]
        cells = " | ".join(str(v) if v is not None else "—" for v in values)
        known = [v for v in values if v is not None]
        total = f"{sum(known):,}" if known else "—"
        out.append(f"| {period} | {cells} | {total} |")
    sample = rows[0]
    out += ["", f"统计口径：{sample['caveat'] or '三语合计'}；采集于 {sample['captured_at'][:16]}。"]
    return "\n".join(out) + "\n"
