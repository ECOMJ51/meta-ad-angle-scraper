"""Thin, resumable wrapper around meta-ads-collector's low-level client.

We bypass MetaAdsCollector.search()'s high-level country validation
(it requires a 2-letter code) and call client.search_ads() directly with
country="ALL", which is what the Ad Library website itself sends when you
pick "All countries". We also add our own persistent cursor/partial-result
cache so a run that gets rate-limited midway can be resumed later without
refetching pages we already have.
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


def _load_state(state_path: Path) -> dict:
    if state_path.exists():
        with open(state_path, encoding="utf-8") as f:
            return json.load(f)
    return {"page_id": None, "cursor": None, "complete": False, "ads": []}


def _save_state(state_path: Path, state: dict) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = state_path.with_suffix(".tmp")
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    tmp_path.replace(state_path)


def crawl_all_active_ads(
    page_id: str,
    state_path: Path,
    active_status: str = "ACTIVE",
    progress_cb: Callable[[int], None] | None = None,
) -> list[dict]:
    """Fetch every ad for `page_id` matching `active_status`, across all
    countries, resuming from `state_path` if a previous run left it
    incomplete. Returns a list of plain dicts (Ad.to_dict()).

    Raises CrawlIncomplete if Meta keeps rate-limiting us after
    RATE_LIMIT_MAX_ATTEMPTS backoff rounds on a single page; state is saved
    so a later rerun continues where this left off.
    """
    state = _load_state(state_path)
    if state.get("page_id") != page_id:
        state = {"page_id": page_id, "cursor": None, "complete": False, "ads": []}

    if state.get("complete"):
        logger.info("Cache is already complete for page %s (%d ads).", page_id, len(state["ads"]))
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
                    query="",
                    search_type="PAGE",
                    page_ids=[page_id],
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
            new_count = 0
            for raw in ads_data:
                ad = Ad.from_graphql_response(raw)
                if ad.id in seen_ids:
                    continue
                seen_ids.add(ad.id)
                state["ads"].append(ad.to_dict())
                new_count += 1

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
