"""Resolve a competitor name or Ad Library URL to a single Meta page ID.

We deliberately filter ads by page ID, never by keyword: keyword search in
the Ad Library also returns other brands whose ads happen to mention the
same words, which would poison everything downstream (dedupe, angles,
counts).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from meta_ads_collector import MetaAdsCollector

from adscraper.config import TYPEAHEAD_COUNTRY

_PAGE_ID_URL_RE = re.compile(r"view_all_page_id=(\d+)")
_BARE_ID_RE = re.compile(r"^\d{5,}$")


@dataclass
class AdvertiserMatch:
    page_id: str
    page_name: str
    like_count: int | None
    category: str | None
    alternates: list[dict]  # other candidates found, for transparency


def resolve_advertiser(query: str, country: str = TYPEAHEAD_COUNTRY) -> AdvertiserMatch:
    """Resolve `query` (a name, a numeric page ID, or an Ad Library URL) to
    exactly one page ID + name, using the Ad Library's own page typeahead
    (never a keyword ad search).
    """
    query = query.strip()

    url_match = _PAGE_ID_URL_RE.search(query)
    if url_match:
        page_id = url_match.group(1)
        with MetaAdsCollector() as collector:
            pages = collector.search_pages(page_id, country=country)
        name = next((p.page_name for p in pages if p.page_id == page_id), page_id)
        return AdvertiserMatch(page_id=page_id, page_name=name, like_count=None, category=None, alternates=[])

    if _BARE_ID_RE.match(query):
        page_id = query
        with MetaAdsCollector() as collector:
            pages = collector.search_pages(page_id, country=country)
        match = next((p for p in pages if p.page_id == page_id), None)
        if match:
            return AdvertiserMatch(
                page_id=match.page_id,
                page_name=match.page_name,
                like_count=match.page_like_count,
                category=match.category,
                alternates=[],
            )
        return AdvertiserMatch(page_id=page_id, page_name=page_id, like_count=None, category=None, alternates=[])

    with MetaAdsCollector() as collector:
        pages = collector.search_pages(query, country=country)

    if not pages:
        raise ValueError(
            f"Geen Facebook/Meta-pagina gevonden voor '{query}'. "
            "Probeer de exacte paginanaam of een Ad Library-URL "
            "(...view_all_page_id=...)."
        )

    def normalize(name: str) -> str:
        return re.sub(r"[^\w\s]", "", name).strip().lower()

    query_norm = normalize(query)
    exact = [p for p in pages if normalize(p.page_name) == query_norm]
    chosen = exact[0] if exact else pages[0]
    alternates = [
        {"page_id": p.page_id, "page_name": p.page_name, "category": p.category, "likes": p.page_like_count}
        for p in pages
        if p.page_id != chosen.page_id
    ]

    return AdvertiserMatch(
        page_id=chosen.page_id,
        page_name=chosen.page_name,
        like_count=chosen.page_like_count,
        category=chosen.category,
        alternates=alternates,
    )
