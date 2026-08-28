#!/usr/bin/env python3
"""CLI entrypoint for the local Meta Ad Library competitor scraper.

Typical flow for a new competitor:

    python main.py reach "Vera's Copper" --domain veras-copper.com
    # -> reports total actives + reach numbers, you confirm a count

    python main.py fetch "Vera's Copper" --domain veras-copper.com --count 60
    python main.py dedupe "Vera's Copper"
    python main.py angles "Vera's Copper"
    python main.py organize "Vera's Copper"
    python main.py verify "Vera's Copper"

    # only if you explicitly want it:
    python main.py spotcheck "Vera's Copper" --sample 5

Or run steps 2-6 in one go once you've confirmed a count:

    python main.py run "Vera's Copper" --domain veras-copper.com --count 60

Pass --domain whenever a name search could match more than one Facebook
page (a brand's main page, a fan page, an old page, ...): the tool then
checks each candidate's public "About" section for that domain (Website
field first, then any mention) before falling back to a plain name match.

Extra (optional, per-ad) reach enrichment:

    # test the ad-detail GraphQL query on one ad and inspect the raw response
    python main.py debug-ad-detail 1730644864639160

    # enrich the already-downloaded top-N with real per-ad reach numbers
    python main.py enrich-reach "Vera's Copper" --domain veras-copper.com
"""

from __future__ import annotations

import argparse
import logging
import sys

from adscraper.advertiser import resolve_advertiser
from adscraper.config import CACHE_DIR, DEFAULT_TOP_N
from adscraper.utils import slugify


def cmd_reach(args: argparse.Namespace) -> None:
    from adscraper.reach_report import print_report, run_step1

    result = run_step1(args.query, top_n=args.top, domain=args.domain)
    print_report(result)


def cmd_fetch(args: argparse.Namespace) -> None:
    from adscraper.fetch_ads import run_step2

    run_step2(args.query, count=args.count, domain=args.domain)


def cmd_dedupe(args: argparse.Namespace) -> None:
    from adscraper.dedupe import run_step3

    slug = _slug_for(args.query, args.domain)
    run_step3(slug)


def cmd_angles(args: argparse.Namespace) -> None:
    from adscraper.angles import run_step4

    advertiser = resolve_advertiser(args.query, domain=args.domain)
    slug = slugify(advertiser.page_name)
    run_step4(slug, advertiser.page_name)


def cmd_organize(args: argparse.Namespace) -> None:
    from adscraper.organize import run_step5

    advertiser = resolve_advertiser(args.query, domain=args.domain)
    slug = slugify(advertiser.page_name)
    run_step5(slug, advertiser.page_name)


def cmd_verify(args: argparse.Namespace) -> None:
    from adscraper.validate import validate_topn
    from adscraper.verify import run_step6

    slug = _slug_for(args.query, args.domain)
    ranking_ok = True
    try:
        ranking_ok = validate_topn(slug)
    except FileNotFoundError as exc:
        print(f"(Ranking-validatie overgeslagen: {exc})")
    ok = run_step6(slug, expected_count=args.count)
    sys.exit(0 if (ok and ranking_ok) else 1)


def cmd_validate_reach(args: argparse.Namespace) -> None:
    from adscraper.validate import validate_topn

    slug = _slug_for(args.query, args.domain)
    ok = validate_topn(slug)
    sys.exit(0 if ok else 1)


def cmd_debug_ad_detail(args: argparse.Namespace) -> None:
    from adscraper.enrich import debug_ad_detail

    debug_ad_detail(args.library_id, country=args.country)


def cmd_enrich_reach(args: argparse.Namespace) -> None:
    from adscraper.enrich import run_enrich_reach

    slug = _slug_for(args.query, args.domain)
    run_enrich_reach(slug, limit=args.limit, save_raw=args.save_raw)


def cmd_spotcheck(args: argparse.Namespace) -> None:
    from adscraper.spotcheck import run_step7

    advertiser = resolve_advertiser(args.query, domain=args.domain)
    slug = slugify(advertiser.page_name)
    run_step7(slug, advertiser.page_id, sample_size=args.sample)


def cmd_run(args: argparse.Namespace) -> None:
    from adscraper.angles import run_step4
    from adscraper.dedupe import run_step3
    from adscraper.fetch_ads import run_step2
    from adscraper.organize import run_step5
    from adscraper.verify import run_step6

    advertiser = resolve_advertiser(args.query, domain=args.domain)
    slug = slugify(advertiser.page_name)

    print("=== Stap 2: ads en copy ophalen ===")
    run_step2(args.query, count=args.count, domain=args.domain)
    print("\n=== Stap 3: duplicaten bepalen ===")
    run_step3(slug)
    print("\n=== Stap 4: angles afleiden en indelen ===")
    run_step4(slug, advertiser.page_name)
    print("\n=== Stap 5: mappen en bestanden schrijven ===")
    run_step5(slug, advertiser.page_name)
    print("\n=== Stap 6: interne controle ===")
    run_step6(slug, expected_count=args.count)


def _slug_for(query: str, domain: str | None) -> str:
    """Resolve to a slug without re-hitting the network when a cache for
    this advertiser name already exists."""
    guess = slugify(query)
    if (CACHE_DIR / guess).exists():
        return guess
    advertiser = resolve_advertiser(query, domain=domain)
    return slugify(advertiser.page_name)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description="Lokale Meta Ad Library concurrent-scraper")
    sub = parser.add_subparsers(dest="command", required=True)

    domain_help = "Merkdomein (bv. veras-copper.com) om de juiste pagina te bevestigen als de naam meerdere kandidaten oplevert"

    p_reach = sub.add_parser("reach", help="Stap 1: alleen metadata + reach-rapport")
    p_reach.add_argument("query", help="Naam of Ad Library-URL van de concurrent")
    p_reach.add_argument("--domain", default=None, help=domain_help)
    p_reach.add_argument("--top", type=int, default=DEFAULT_TOP_N)
    p_reach.set_defaults(func=cmd_reach)

    p_fetch = sub.add_parser("fetch", help="Stap 2: ads/copy/creatives downloaden")
    p_fetch.add_argument("query")
    p_fetch.add_argument("--domain", default=None, help=domain_help)
    p_fetch.add_argument("--count", type=int, default=DEFAULT_TOP_N)
    p_fetch.set_defaults(func=cmd_fetch)

    p_dedupe = sub.add_parser("dedupe", help="Stap 3: origineel/duplicate/hookvariant bepalen")
    p_dedupe.add_argument("query")
    p_dedupe.add_argument("--domain", default=None, help=domain_help)
    p_dedupe.set_defaults(func=cmd_dedupe)

    p_angles = sub.add_parser("angles", help="Stap 4: angles ontdekken + indelen (Anthropic API)")
    p_angles.add_argument("query")
    p_angles.add_argument("--domain", default=None, help=domain_help)
    p_angles.set_defaults(func=cmd_angles)

    p_organize = sub.add_parser("organize", help="Stap 5: mappen/bestanden/_index.csv schrijven")
    p_organize.add_argument("query")
    p_organize.add_argument("--domain", default=None, help=domain_help)
    p_organize.set_defaults(func=cmd_organize)

    p_verify = sub.add_parser("verify", help="Stap 6: interne controle (incl. ranking-validatie)")
    p_verify.add_argument("query")
    p_verify.add_argument("--domain", default=None, help=domain_help)
    p_verify.add_argument("--count", type=int, default=None)
    p_verify.set_defaults(func=cmd_verify)

    p_validate = sub.add_parser(
        "validate-reach",
        help="Los: controleer dat de top-N selectie echt de hoogste reach/impressies heeft (gratis, geen netwerk)",
    )
    p_validate.add_argument("query")
    p_validate.add_argument("--domain", default=None, help=domain_help)
    p_validate.set_defaults(func=cmd_validate_reach)

    p_debug_detail = sub.add_parser(
        "debug-ad-detail",
        help="Test/debug: haal de 'ad details' GraphQL-response op voor 1 ad en bekijk de ruwe data",
    )
    p_debug_detail.add_argument("library_id", help="Ad Library ID (het lange getal, bv. 1730644864639160)")
    p_debug_detail.add_argument("--country", default="ALL")
    p_debug_detail.set_defaults(func=cmd_debug_ad_detail)

    p_enrich = sub.add_parser(
        "enrich-reach",
        help="Los (na 'fetch'): haal de echte per-ad Reach op via de ad-detail query (1 request per ad)",
    )
    p_enrich.add_argument("query")
    p_enrich.add_argument("--domain", default=None, help=domain_help)
    p_enrich.add_argument("--limit", type=int, default=None, help="Alleen de eerste N (op rank) verrijken")
    p_enrich.add_argument("--save-raw", action="store_true", help="Bewaar ook de volledige raw response per ad")
    p_enrich.set_defaults(func=cmd_enrich_reach)

    p_spot = sub.add_parser("spotcheck", help="Stap 7 (optioneel): steekproef terugvergelijken met live Ad Library")
    p_spot.add_argument("query")
    p_spot.add_argument("--domain", default=None, help=domain_help)
    p_spot.add_argument("--sample", type=int, default=5)
    p_spot.set_defaults(func=cmd_spotcheck)

    p_run = sub.add_parser("run", help="Stap 2 t/m 6 in één keer, na bevestigd aantal uit 'reach'")
    p_run.add_argument("query")
    p_run.add_argument("--domain", default=None, help=domain_help)
    p_run.add_argument("--count", type=int, default=DEFAULT_TOP_N)
    p_run.set_defaults(func=cmd_run)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
