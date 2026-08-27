"""Resolve a competitor name or Ad Library URL to a single Meta page ID.

We deliberately filter ads by page ID, never by keyword: keyword search in
the Ad Library also returns other brands whose ads happen to mention the
same words, which would poison everything downstream (dedupe, angles,
counts).

When a brand's own domain is known (e.g. "veras-copper.com"), it's the most
reliable disambiguator: a plain name search can return several similarly
named pages (a brand's "main" page, a fan page, an old page, ...), and only
one of them is actually configured with that domain as its Website/contact
info. We check each candidate's public About section for that domain and
prefer an exact Website-field match over a weaker mention (e.g. an email
address on that domain).
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from meta_ads_collector import MetaAdsCollector

from adscraper.config import TYPEAHEAD_COUNTRY

logger = logging.getLogger(__name__)

_PAGE_ID_URL_RE = re.compile(r"view_all_page_id=(\d+)")
_BARE_ID_RE = re.compile(r"^\d{5,}$")
_DOMAIN_RE = re.compile(r"^(?:https?://)?(?:www\.)?([a-z0-9-]+(?:\.[a-z0-9-]+)+)(?:/.*)?$", re.IGNORECASE)


@dataclass
class AdvertiserMatch:
    page_id: str
    page_name: str
    like_count: int | None
    category: str | None
    alternates: list[dict]  # other candidates found, for transparency
    domain_check: str | None = None  # how the domain confirmed this pick, if at all


def _extract_domain(text: str) -> str | None:
    match = _DOMAIN_RE.match(text.strip())
    return match.group(1).lower() if match else None


def _fetch_about_html(collector: MetaAdsCollector, page_id: str) -> str:
    """Best-effort fetch of a page's public About section, reusing the same
    browser-fingerprinted session meta-ads-collector already established.
    Uses library internals (session/fingerprint) defensively: any failure
    just means we skip domain verification, never a crash.
    """
    try:
        client = collector.client
        client.initialize()
        headers = dict(client._fingerprint.get_default_headers())
        resp = client.session.get(
            f"https://www.facebook.com/profile.php?id={page_id}&sk=about",
            headers=headers,
            impersonate="chrome",
            timeout=20,
        )
        return resp.text if resp.status_code == 200 else ""
    except Exception as exc:
        logger.debug("Kon About-sectie niet ophalen voor page %s: %s", page_id, exc)
        return ""


def _domain_match_score(html: str, domain: str) -> tuple[int, str | None]:
    """2 = domain is literally the page's Website field, 1 = domain shows
    up elsewhere (e.g. an @domain email address), 0 = no match."""
    if not html or not domain:
        return 0, None
    domain_re = re.escape(domain)
    if re.search(rf'"text":"https?:\\?/\\?/(www\.)?{domain_re}', html, re.IGNORECASE):
        return 2, f"Website-veld op de pagina is {domain}"
    if domain in html.lower():
        return 1, f"{domain} komt voor in de About-sectie (bv. e-mailadres)"
    return 0, None


def resolve_advertiser(
    query: str, country: str = TYPEAHEAD_COUNTRY, domain: str | None = None
) -> AdvertiserMatch:
    """Resolve `query` (a name, a numeric page ID, or an Ad Library URL) to
    exactly one page ID + name, using the Ad Library's own page typeahead
    (never a keyword ad search). If `domain` is given and the name search
    returns multiple candidates, verify each candidate's public About
    section for that domain and prefer the strongest match.
    """
    query = query.strip()
    if domain:
        domain = _extract_domain(domain) or domain.lower()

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
                "Probeer de exacte paginanaam, het domein (--domain) of een "
                "Ad Library-URL (...view_all_page_id=...)."
            )

        def normalize(name: str) -> str:
            return re.sub(r"[^\w\s]", "", name).strip().lower()

        domain_check = None
        if domain and len(pages) > 1:
            scored = [(p, *_domain_match_score(_fetch_about_html(collector, p.page_id), domain)) for p in pages]
            best = max(scored, key=lambda t: t[1])
            if best[1] > 0:
                chosen, _score, domain_check = best
            else:
                query_norm = normalize(query)
                exact = [p for p in pages if normalize(p.page_name) == query_norm]
                chosen = exact[0] if exact else pages[0]
        else:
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
        domain_check=domain_check,
    )
