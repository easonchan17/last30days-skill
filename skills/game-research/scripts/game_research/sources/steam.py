"""Steam official Web API: user reviews, news and app details.

Only documented, keyless methods are called. A review's author identifier is
hashed for distinct-author counting and then dropped. The review's original
link is Valve's fixed permalink format, which embeds the author's public
profile id; that is the only place the identifier appears.
"""

from __future__ import annotations

import json
from typing import Any, Callable, Iterator

REVIEWS_URL = "https://api.steampowered.com/IUserReviewsService/GetAppReviews/v1/"
NEWS_URL = "https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/"
# Official host, but the endpoint is not in Valve's documentation; it is only
# used by the optional ``steam info`` command and may stop working without notice.
APP_DETAILS_URL = "https://store.steampowered.com/api/appdetails"
# The store's keyword search: also on the official host and undocumented like
# appdetails; used by ``catalog search`` to enumerate category candidates.
STORE_SEARCH_URL = "https://store.steampowered.com/api/storesearch/"


def store_search(fetch: Fetch, term: str, *, cc: str = "US", language: str = "english",
                 limit: int = 25) -> list[dict[str, Any]]:
    """Keyword search over the store: ``[{appid, name, price_final}]``.

    A discovery aid only: the results include DLC, soundtracks and unrelated
    name matches, and the analyst decides what belongs to the category. The
    endpoint is the same undocumented-but-official one as appdetails.
    """
    data = fetch(STORE_SEARCH_URL, params={"term": term, "cc": cc.upper(), "l": language})
    items = data.get("items") if isinstance(data, dict) else None
    out: list[dict[str, Any]] = []
    for item in (items or [])[: max(0, int(limit))]:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        price = item.get("price") if isinstance(item.get("price"), dict) else {}
        out.append({
            "appid": int(item["id"]),
            "name": str(item.get("name") or ""),
            "price_final": price.get("final"),
            "currency": price.get("currency"),
        })
    return out

# Documented: "num_per_page ... Defaults to 20, max 100."
MAX_PAGE_SIZE = 100

Fetch = Callable[..., dict[str, Any]]


class SteamError(RuntimeError):
    """Steam answered with something the client does not recognise."""


def _reviews_response(data: dict[str, Any]) -> dict[str, Any]:
    response = data.get("response") if isinstance(data, dict) else None
    if not isinstance(response, dict):
        raise SteamError(f"Steam 评价接口返回了无法识别的结构（顶层字段：{sorted(data)[:6] if isinstance(data, dict) else type(data).__name__}）")
    # With a date filter and zero matches Steam answers {"response": {}} —
    # an empty page, not an error.
    return response


def iter_reviews(fetch: Fetch, appid: int, *, languages: tuple[str, ...] = ("schinese",),
                 start_ts: int | None = None, end_ts: int | None = None,
                 review_type: str = "all", purchase_type: str = "all",
                 order: str = "recent", page_size: int = MAX_PAGE_SIZE,
                 max_pages: int = 20) -> Iterator[dict[str, Any]]:
    """Yield reviews page by page.

    ``order`` is the documented sort: ``recent``, ``updated``, ``helpful`` or
    ``funny``. Only Recent and Updated reach an empty list when the cursor runs
    out, so they are the only orders that can page through everything.
    """
    if order not in ("recent", "updated", "helpful", "funny"):
        raise ValueError("order 只能是 recent、updated、helpful 或 funny")
    if not 1 <= int(page_size) <= MAX_PAGE_SIZE:
        raise ValueError(f"page_size 必须在 1 到 {MAX_PAGE_SIZE} 之间")
    cursor = "*"
    seen: set[str] = set()
    for _page in range(max(0, int(max_pages))):
        payload: dict[str, Any] = {
            "appid": int(appid), "filter": order, "num_per_page": int(page_size),
            "review_type": review_type, "purchase_type": purchase_type, "cursor": cursor,
        }
        if languages:
            payload["languages"] = list(languages)
        if start_ts and end_ts:
            payload["date_range_start"] = int(start_ts)
            payload["date_range_end"] = int(end_ts)
        response = _reviews_response(fetch(
            REVIEWS_URL,
            params={"json": 1, "input_json": json.dumps(payload, separators=(",", ":"))},
        ))
        reviews = response.get("reviews") or []
        fresh = 0
        for review in reviews:
            review_id = str(review.get("recommendationid") or "")
            if not review_id or review_id in seen:
                continue
            seen.add(review_id)
            fresh += 1
            yield review
        next_cursor = response.get("cursor")
        if not reviews or not fresh or not next_cursor or next_cursor == cursor:
            break
        cursor = next_cursor


def fetch_news(fetch: Fetch, appid: int, *, count: int = 10, maxlength: int = 0) -> list[dict[str, Any]]:
    """Official news items for an app (developer announcements and update notes)."""
    data = fetch(NEWS_URL, params={"appid": int(appid), "count": max(1, min(int(count), 100)),
                                   "maxlength": int(maxlength)})
    items = (data.get("appnews") or {}).get("newsitems") or []
    return [item for item in items if isinstance(item, dict)]


def fetch_app_details(fetch: Fetch, appid: int, language: str = "schinese") -> dict[str, Any] | None:
    """Store metadata for one app, or None when the app does not exist."""
    data = fetch(APP_DETAILS_URL, params={"appids": int(appid), "l": language})
    entry = data.get(str(appid)) if isinstance(data, dict) else None
    if not isinstance(entry, dict) or not entry.get("success"):
        return None
    body = entry.get("data") or {}
    return {
        "appid": int(appid),
        "name": str(body.get("name") or ""),
        "type": str(body.get("type") or ""),
        "developers": list(body.get("developers") or []),
        "publishers": list(body.get("publishers") or []),
        "release_date": str((body.get("release_date") or {}).get("date") or ""),
        "genres": [str(g.get("description")) for g in body.get("genres") or [] if isinstance(g, dict)],
        "recommendations_total": int((body.get("recommendations") or {}).get("total") or 0),
        "short_description": str(body.get("short_description") or ""),
    }


def review_permalink(steamid: Any, appid: int) -> str:
    return f"https://steamcommunity.com/profiles/{steamid}/recommended/{int(appid)}/"


def normalize_review(review: dict[str, Any], appid: int) -> dict[str, Any]:
    """Map one API review onto the keyword arguments of ``repository.upsert_thread``."""
    author = review.get("author") or {}
    stats = {
        key: review.get(key)
        for key in (
            "voted_up", "votes_up", "votes_funny", "weighted_vote_score", "comment_count",
            "steam_purchase", "received_for_free", "written_during_early_access",
            "primarily_steam_deck", "refunded", "timestamp_updated", "developer_response",
        )
        if review.get(key) is not None
    }
    for key in ("playtime_at_review", "playtime_forever", "num_reviews"):
        if author.get(key) is not None:
            stats[key] = author.get(key)
    return {
        "external_id": str(review.get("recommendationid") or ""),
        "url": review_permalink(author.get("steamid"), appid),
        "title": "",
        "body_text": str(review.get("review") or ""),
        "author_id": author.get("steamid"),
        "published_at": review.get("timestamp_created"),
        "language": str(review.get("language") or ""),
        "stats": stats,
    }
