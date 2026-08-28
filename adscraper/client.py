"""Thin, resumable wrapper around meta-ads-collector's low-level client.

We bypass MetaAdsCollector.search()'s high-level country validation
(it requires a 2-letter code) and call client.search_ads() directly with
country="ALL", which is what the Ad Library website itself sends when you
pick "All countries". We also add our own persistent cursor/partial-result
cache so a run that gets rate-limited midway can be resumed later without
refetching pages we already have.

Two crawl modes:
- by page ID(s): the safest default when one Facebook page clearly owns
  all the ads (search_type="PAGE").
- by domain (exact phrase): some advertisers run ads for the same website
  from SEVERAL different Facebook pages (agencies, backup ad accounts,
  rebrands, ...). Filtering by a single page ID then silently misses ads.
  Since a website domain is effectively unique to one business (unlike a
  generic brand-name keyword), an EXACT PHRASE search for the domain is a
  safe stand-in for "every ad promoting this specific site", without the
  "other brands' ads leak in" problem a generic keyword search would have.
"""

from __future__ import annotations

import json
import logging
import random
import time
from pathlib import Path
from typing import Callable

from meta_ads_collector import MetaAdsCollector
from meta_ads_collector.models import Ad

from adscraper.config import (
    COUNTRY_ALL,
    PAGE_SIZE,
    RATE_LIMIT_BASE_DELAY,
    RATE_LIMIT_MAX_ATTEMPTS,
    RATE_LIMIT_MAX_DELAY,
)

logger = logging.getLogger(__name__)


class CrawlIncomplete(Exception):
    """Raised when we had to give up (still rate-limited) before finishing.

    The partial-result cache file has already been saved; rerunning the
    same command will resume from the saved cursor instead of starting over.
    """


def _state_key(page_ids: list[str] | None, query: str) -> dict:
    return {"page_ids": page_ids, "query": query}


def _load_state(state_path: Path) -> dict:
    if state_path.exists():
        with open(state_path, encoding="utf-8") as f:
            return json.load(f)
    return {"key": None, "cursor": None, "complete": False, "ads": []}


def _save_state(state_path: Path, state: dict) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = state_path.with_suffix(".tmp")
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    tmp_path.replace(state_path)


def crawl_ads(
    state_path: Path,
    *,
    page_ids: list[str] | None = None,
    query: str = "",
    search_type: str = "PAGE",
    active_status: str = "ACTIVE",
    progress_cb: Callable[[int], None] | None = None,
) -> list[dict]:
    """Fetch every ad matching the given filter, across all countries,
    resuming from `state_path` if a previous run left it incomplete.
    Returns a list of plain dicts (Ad.to_dict()).

    Either pass `page_ids` (search_type="PAGE") to restrict to one or more
    known Facebook pages, or `query` + search_type="KEYWORD_EXACT_PHRASE"
    to find every ad mentioning an exact phrase (e.g. a domain) regardless
    of which page runs it.

    Raises CrawlIncomplete if Meta keeps rate-limiting us after
    RATE_LIMIT_MAX_ATTEMPTS backoff rounds on a single page; state is saved
    so a later rerun continues where this left off.
    """
    key = _state_key(page_ids, query)
    state = _load_state(state_path)
    if state.get("key") != key:
        state = {"key": key, "cursor": None, "complete": False, "ads": []}

    if state.get("complete"):
        logger.info("Cache is al compleet (%d ads).", len(state["ads"]))
        return state["ads"]

    seen_ids = {a["id"] for a in state["ads"]}
    cursor = state.get("cursor")

    with MetaAdsCollector() as collector:
        session_id = None
        collation_token = None
        while True:
            attempt = 0
            delay = RATE_LIMIT_BASE_DELAY
            while True:
                response, next_cursor = collector.client.search_ads(
                    query=query,
                    search_type=search_type,
                    page_ids=page_ids,
                    active_status=active_status,
                    country=COUNTRY_ALL,
                    cursor=cursor,
                    first=PAGE_SIZE,
                    sort_mode="SORT_BY_TOTAL_IMPRESSIONS",
                    session_id=session_id,
                    collation_token=collation_token,
                )
                if response.get("rate_limited") or response.get("session_expired"):
                    attempt += 1
                    if attempt > RATE_LIMIT_MAX_ATTEMPTS:
                        _save_state(state_path, state)
                        raise CrawlIncomplete(
                            f"Meta blijft rate-limiten na {RATE_LIMIT_MAX_ATTEMPTS} pogingen. "
                            f"Tussenstand ({len(state['ads'])} ads) is opgeslagen in {state_path}. "
                            "Draai het commando later opnieuw om te hervatten."
                        )
                    wait = min(delay, RATE_LIMIT_MAX_DELAY) + random.uniform(0, 5)
                    logger.warning(
                        "Rate limited (poging %d/%d). Wachten %.0fs...",
                        attempt,
                        RATE_LIMIT_MAX_ATTEMPTS,
                        wait,
                    )
                    time.sleep(wait)
                    delay *= 2
                    continue
                break

            ads_data = response.get("ads", [])
            for raw in ads_data:
                ad = Ad.from_graphql_response(raw)
                if ad.id in seen_ids:
                    continue
                seen_ids.add(ad.id)
                state["ads"].append(ad.to_dict())

            if progress_cb:
                progress_cb(len(state["ads"]))

            state["cursor"] = next_cursor
            _save_state(state_path, state)

            if not next_cursor or not ads_data:
                state["complete"] = True
                _save_state(state_path, state)
                break

            cursor = next_cursor
            time.sleep(2.5 + random.uniform(0, 1.5))

    return state["ads"]


def crawl_all_active_ads(
    page_id: str,
    state_path: Path,
    active_status: str = "ACTIVE",
    progress_cb: Callable[[int], None] | None = None,
) -> list[dict]:
    """Back-compat wrapper: crawl a single Facebook page by ID."""
    return crawl_ads(
        state_path,
        page_ids=[page_id],
        search_type="PAGE",
        active_status=active_status,
        progress_cb=progress_cb,
    )


def crawl_ads_by_domain(
    domain: str,
    state_path: Path,
    active_status: str = "ACTIVE",
    progress_cb: Callable[[int], None] | None = None,
) -> list[dict]:
    """Crawl every ad that exact-phrase-matches `domain`, regardless of
    which Facebook page runs it. Use this when one advertiser's ads are
    known to be spread across multiple pages.
    """
    return crawl_ads(
        state_path,
        query=domain,
        search_type="KEYWORD_EXACT_PHRASE",
        active_status=active_status,
        progress_cb=progress_cb,
    )


# The "See ad details" panel in the Ad Library UI calls a DIFFERENT GraphQL
# query than the bulk search results, and only THAT query returns a real
# "Reach" number (+ age/gender/location breakdown) for ads covered by the
# EU/UK/Brazil transparency rules -- the bulk search response never
# includes it. This doc_id was captured from a real logged-in browser
# request (DevTools -> Network -> filter "graphql" -> open an ad's "See ad
# details" -> right click the request -> Copy as cURL). Meta rotates
# doc_ids every few weeks; if this stops returning data, recapture a fresh
# one the same way and update this constant.
AD_DETAIL_DOC_ID = "25068828942793558"


def fetch_ad_reach_detail(
    collector: MetaAdsCollector,
    ad_archive_id: str,
    page_id: str = "",
    country: str = "ALL",
) -> dict | None:
    """Fetch the raw 'ad details' GraphQL response for one ad -- the only
    place Meta exposes a real Reach number for EU/UK/Brazil-covered ads.

    Returns the parsed JSON dict, or None on failure. This is a per-ad
    network call: fine for a handful of ads (e.g. the selected top N),
    far too slow/rate-limit-prone to run over an entire pool of
    hundreds or thousands of ads.
    """
    client = collector.client
    if not client._initialized:
        client.initialize()

    variables = {
        "adArchiveID": str(ad_archive_id),
        "pageID": page_id,
        "country": country,
        "sessionID": "",
        "source": None,
        "isAdNonPolitical": True,
        # Must be True -- False makes Meta reject the request outright
        # (confirmed against a real captured request).
        "isAdNotAAAEligible": True,
    }

    # This query is picky: a real browser sends a much LEANER payload for it
    # than for the bulk search query (no __hs/__rev/__spin_*/jazoest/etc
    # telemetry fields at all -- just identity + tokens + the query itself,
    # matching a real captured "Copy as cURL" byte-for-byte):
    #   av=<uid>&__user=<uid>&__csr=&fb_dtsg=...&lsd=...&variables=...
    #   &server_timestamps=true&doc_id=...
    # Sending extra fields (like the __hs/__rev/jazoest/__a telemetry that
    # _build_graphql_payload() adds for the search query) makes Meta reject
    # this one, so we build the payload by hand here instead.
    user_id = "0"
    try:
        cookie_user = client.session.cookies.get("c_user")
        if cookie_user:
            user_id = cookie_user
    except Exception:  # noqa: BLE001 - fall back to "0" (anonymous) on any lookup issue
        pass

    payload: dict[str, str] = {
        "av": user_id,
        "__user": user_id,
        "__csr": client._tokens.get("__csr", ""),
        "fb_dtsg": client._tokens.get("fb_dtsg", ""),
        "lsd": client._tokens.get("lsd", ""),
        "variables": json.dumps(variables, separators=(",", ":")),
        "server_timestamps": "true",
        "doc_id": AD_DETAIL_DOC_ID,
    }

    headers = dict(client._fingerprint.get_graphql_headers())
    headers["x-fb-friendly-name"] = "AdLibraryAdDetailsQuery"
    headers["x-fb-lsd"] = client._tokens.get("lsd", "")
    if "x-asbd-id" in client._tokens:
        headers["x-asbd-id"] = client._tokens["x-asbd-id"]
    headers["referer"] = f"{client.AD_LIBRARY_URL}?id={ad_archive_id}"

    try:
        response = client._make_graphql_request(payload, headers)
    except Exception as exc:  # noqa: BLE001 - best-effort enrichment, never fatal
        logger.warning("Ad-detail request mislukt voor %s: %s", ad_archive_id, exc)
        return None

    if response.status_code != 200:
        logger.warning(
            "Ad-detail request gaf status %s voor %s", response.status_code, ad_archive_id
        )
        return None

    text = response.text
    if text.startswith("for (;;);"):
        text = text[9:]

    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        logger.warning("Kon ad-detail response niet parsen voor %s", ad_archive_id)
        return None

    if "errors" in data and not data.get("data"):
        logger.warning("Ad-detail errors voor %s: %s", ad_archive_id, data.get("errors"))
        return None

    return data


def extract_reach_from_detail(data: dict) -> dict:
    """Extract the real Reach number from an ad-detail response.

    The confirmed location is:
        data.ad_library_main.ad_details.transparency_by_location
            .{uk,eu,br}_transparency.total_reach
    Ads only carry a number here if they're covered by the EU/UK/Brazil
    transparency rules; otherwise all three blocks are empty and there is
    genuinely no reach figure to show (never fabricate one in that case).
    We return the first of uk/eu/br that has a number, plus a best-effort
    generic scan as a fallback in case Meta changes this shape again.
    """
    found: dict = {"reach_values": [], "breakdowns": [], "source": None}

    try:
        ad_details = data["data"]["ad_library_main"]["ad_details"]
        transparency = ad_details.get("transparency_by_location") or {}
        for region in ("uk", "eu", "br"):
            block = transparency.get(f"{region}_transparency") or {}
            total_reach = block.get("total_reach")
            if isinstance(total_reach, (int, float)) and total_reach:
                found["reach_values"].append((f"{region}_transparency.total_reach", total_reach))
                found["source"] = region
                break
    except (KeyError, TypeError, AttributeError):
        pass

    def walk(node):
        if isinstance(node, dict):
            for k, v in node.items():
                lk = k.lower()
                if isinstance(v, (int, float)) and "reach" in lk:
                    found["reach_values"].append((k, v))
                if isinstance(v, list) and ("reach" in lk or "breakdown" in lk):
                    found["breakdowns"].append((k, v))
                walk(v)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    if not found["reach_values"]:
        walk(data)

    return found
