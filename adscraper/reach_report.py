"""Step 1: metadata-only reach report (no downloads)."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass

from adscraper.advertiser import AdvertiserMatch, resolve_advertiser
from adscraper.client import CrawlIncomplete, crawl_all_active_ads
from adscraper.config import CACHE_DIR, DEFAULT_TOP_N
from adscraper.ranking import effective_reach, rank_ads
from adscraper.utils import slugify

logger = logging.getLogger(__name__)


@dataclass
class Step1Result:
    advertiser: AdvertiserMatch
    slug: str
    total_active: int
    top_n: int
    ranked: list[dict]
    with_reach_data: int


def run_step1(query: str, top_n: int = DEFAULT_TOP_N, domain: str | None = None) -> Step1Result:
    advertiser = resolve_advertiser(query, domain=domain)
    slug = slugify(advertiser.page_name)
    cache_dir = CACHE_DIR / slug
    cache_dir.mkdir(parents=True, exist_ok=True)
    state_path = cache_dir / "all_active_ads.json"

    def progress(n: int) -> None:
        print(f"  ...{n} actieve ads opgehaald (metadata)", flush=True)

    try:
        ads = crawl_all_active_ads(advertiser.page_id, state_path, active_status="ACTIVE", progress_cb=progress)
    except CrawlIncomplete as exc:
        print(f"\n[gepauzeerd] {exc}")
        raise

    ranked = rank_ads(ads)
    with_reach = sum(1 for a in ranked if effective_reach(a)[0] is not None)
    top = ranked[:top_n]

    top60_path = cache_dir / "step1_top_ranked.json"
    with open(top60_path, "w", encoding="utf-8") as f:
        json.dump(
            {
                "page_id": advertiser.page_id,
                "page_name": advertiser.page_name,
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
        total_active=len(ranked),
        top_n=len(top),
        ranked=top,
        with_reach_data=with_reach,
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
        print("  Let op, er waren andere gelijkende pagina's; ik koos bovenstaande. Alternatieven:")
        for alt in adv.alternates:
            print(f"    - {alt['page_name']} (page ID: {alt['page_id']}, {alt['category']})")

    print()
    print(f"Totaal actieve ads voor {adv.page_name}: {result.total_active}")
    if result.total_active == 0:
        print("Geen actieve ads gevonden. Controleer de paginanaam/ID of probeer het later opnieuw.")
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
