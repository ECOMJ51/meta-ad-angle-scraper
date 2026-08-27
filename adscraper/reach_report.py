"""Step 1: metadata-only reach report (no downloads)."""

from __future__ import annotations

import json
import logging
from collections import Counter
from dataclasses import dataclass

from adscraper.advertiser import AdvertiserMatch, resolve_advertiser
from adscraper.client import CrawlIncomplete, crawl_ads, crawl_ads_by_domain
from adscraper.config import CACHE_DIR, DEFAULT_TOP_N
from adscraper.ranking import effective_reach, rank_ads
from adscraper.utils import slugify

logger = logging.getLogger(__name__)


@dataclass
class Step1Result:
    advertiser: AdvertiserMatch
    slug: str
    domain: str | None
    total_active: int
    top_n: int
    ranked: list[dict]
    with_reach_data: int
    pages_found: list[tuple[str, str, int]]  # (page_id, page_name, count)


def run_step1(query: str, top_n: int = DEFAULT_TOP_N, domain: str | None = None) -> Step1Result:
    advertiser = resolve_advertiser(query, domain=domain)
    slug = slugify(advertiser.page_name)
    cache_dir = CACHE_DIR / slug
    cache_dir.mkdir(parents=True, exist_ok=True)
    state_path = cache_dir / "all_active_ads.json"

    def progress(n: int) -> None:
        print(f"  ...{n} actieve ads opgehaald (metadata)", flush=True)

    try:
        if domain:
            # Some advertisers run ads for the same site from several
            # Facebook pages. A single page ID would silently miss those,
            # so search by the (brand-unique) domain instead of any one
            # page -- this is the one case where a "keyword" is safe,
            # because a domain isn't a generic word other brands share.
            ads = crawl_ads_by_domain(domain, state_path, active_status="ACTIVE", progress_cb=progress)
        else:
            ads = crawl_ads(
                state_path,
                page_ids=[advertiser.page_id],
                search_type="PAGE",
                active_status="ACTIVE",
                progress_cb=progress,
            )
    except CrawlIncomplete as exc:
        print(f"\n[gepauzeerd] {exc}")
        raise

    page_counts = Counter((a.get("page") or {}).get("id", "onbekend") for a in ads)
    page_names = {(a.get("page") or {}).get("id"): (a.get("page") or {}).get("name") for a in ads}
    pages_found = sorted(
        ((pid, page_names.get(pid, "onbekend"), count) for pid, count in page_counts.items()),
        key=lambda t: t[2],
        reverse=True,
    )

    ranked = rank_ads(ads)
    with_reach = sum(1 for a in ranked if effective_reach(a)[0] is not None)
    top = ranked[:top_n]

    top60_path = cache_dir / "step1_top_ranked.json"
    with open(top60_path, "w", encoding="utf-8") as f:
        json.dump(
            {
                "page_id": advertiser.page_id,
                "page_name": advertiser.page_name,
                "domain": domain,
                "pages_found": pages_found,
                "total_active": len(ranked),
                "requested_top_n": top_n,
                "ads": top,
            },
            f,
            ensure_ascii=False,
            indent=2,
        )

    return Step1Result(
        advertiser=advertiser,
        slug=slug,
        domain=domain,
        total_active=len(ranked),
        top_n=len(top),
        ranked=top,
        with_reach_data=with_reach,
        pages_found=pages_found,
    )


def print_report(result: Step1Result) -> None:
    adv = result.advertiser
    print()
    print(f"Adverteerder herkend als: {adv.page_name}  (page ID: {adv.page_id})")
    if adv.category:
        print(f"  categorie: {adv.category}, {adv.like_count or 0} likes")
    if adv.domain_check:
        print(f"  bevestigd via domein-check: {adv.domain_check}")
    if adv.alternates:
        print("  Let op, er waren andere gelijkende pagina's. Alternatieven:")
        for alt in adv.alternates:
            print(f"    - {alt['page_name']} (page ID: {alt['page_id']}, {alt['category']})")

    print()
    if result.domain:
        print(f"Gezocht op domein '{result.domain}' (alle pagina's die hiervoor adverteren, niet slechts één page ID).")
        if len(result.pages_found) > 1:
            print(f"  Gevonden bij {len(result.pages_found)} verschillende pagina's:")
            for page_id, page_name, count in result.pages_found:
                print(f"    - {page_name} (page ID: {page_id}): {count} ads")
        elif len(result.pages_found) == 1:
            page_id, page_name, count = result.pages_found[0]
            print(f"  Alle {count} ads komen van één pagina: {page_name} (page ID: {page_id}).")
    print()

    print(f"Totaal actieve ads voor {result.domain or adv.page_name}: {result.total_active}")
    if result.total_active == 0:
        print("Geen actieve ads gevonden. Controleer het domein/de paginanaam of probeer het later opnieuw.")
        return

    n_shown = min(result.top_n, len(result.ranked))
    print(f"Ads met een reach/impressie-cijfer van Meta: {result.with_reach_data}/{result.total_active}")
    if result.with_reach_data == 0:
        print(
            "Meta publiceert GEEN reach/impressie-cijfer voor deze ads (dat gebeurt alleen voor "
            "politieke ads of ads die onder de EU-transparantieregels vallen). De sortering hieronder "
            "valt daarom terug op startdatum (nieuwste eerst)."
        )

    top1 = result.ranked[0]
    topN = result.ranked[n_shown - 1]
    val1, src1, disp1 = effective_reach(top1)
    valN, srcN, dispN = effective_reach(topN)

    print()
    print(f"Top {n_shown} van {result.total_active}, gesorteerd op reach (hoog naar laag):")
    print(f"  Ad 1  (hoogste reach): {disp1}  (bron: {src1}, Library ID {top1['id']})")
    print(f"  Ad {n_shown} (laagste in top {n_shown}): {dispN}  (bron: {srcN}, Library ID {topN['id']})")
    print()
    print(f'60 pakken, of een ander aantal? (huidige keuze: top {n_shown})')
