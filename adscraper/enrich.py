"""Optional per-ad enrichment: fetch the *real* Reach number from Meta's
'ad details' GraphQL query (the one behind "See ad details" in the UI).

This is separate from the main pipeline (Step 1/2 use the cheap bulk
search, which usually can't tell top-ranked ads apart on reach) because it
costs one network request per ad AND -- unlike the bulk search -- appears
to require a logged-in facebook.com session (set FB_LOGIN_COOKIE in .env;
see README for how to grab that cookie string from your browser).

Two ways to use it:

- `debug_ad_detail(archive_id)`: fetch and inspect ONE ad, to confirm the
  query still works and to see the exact response shape. Always saves the
  raw JSON to disk so it can be inspected/shared for parser tuning.
- `run_enrich_reach(slug)`: enrich all (or the first N) ads already
  downloaded in Step 2, writing the results back into selected_ads.json.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any

from meta_ads_collector import MetaAdsCollector

from adscraper.client import extract_reach_from_detail, fetch_ad_reach_detail
from adscraper.config import CACHE_DIR, FB_LOGIN_COOKIE

logger = logging.getLogger(__name__)


def _new_collector() -> MetaAdsCollector:
    if not FB_LOGIN_COOKIE:
        print(
            "Let op: FB_LOGIN_COOKIE is niet gezet in .env. De ad-detail query "
            "lijkt een ingelogde sessie te vereisen; zonder cookie krijg je "
            "waarschijnlijk een server-error terug (zie README voor hoe je 'm ophaalt)."
        )
    return MetaAdsCollector(cookies=FB_LOGIN_COOKIE)


def debug_ad_detail(ad_archive_id: str, country: str = "ALL", out_path: Path | None = None) -> None:
    """Fetch one ad's detail response, print anything reach-like found in
    it, and save the full raw JSON so the response shape can be checked.
    """
    with _new_collector() as collector:
        detail = fetch_ad_reach_detail(collector, ad_archive_id, country=country)

    if detail is None:
        print("Geen data ontvangen (request mislukt -- zie warnings hierboven).")
        return

    out_path = out_path or Path(f"ad_detail_{ad_archive_id}.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(detail, f, ensure_ascii=False, indent=2)

    if detail.get("errors") and not _has_real_data(detail):
        print("Response bevat een error en geen bruikbare data:")
        for err in detail["errors"]:
            print(f"  - {err.get('summary')}: {err.get('description')} (code {err.get('code')})")
        print(f"\nVolledige raw response opgeslagen in: {out_path}")
        print(
            "Meest waarschijnlijke oorzaak: FB_LOGIN_COOKIE ontbreekt of is verlopen. "
            "Zie README voor hoe je een geldige cookie-string ophaalt."
        )
        return

    extracted = extract_reach_from_detail(detail)
    print("Gevonden 'reach'-achtige velden in de response:")
    if extracted["reach_values"]:
        for k, v in extracted["reach_values"]:
            print(f"  {k}: {v}")
    else:
        print("  (geen numerieke velden met 'reach' in de naam gevonden)")

    if extracted["breakdowns"]:
        print("Mogelijke breakdown-lijsten:")
        for k, v in extracted["breakdowns"]:
            first = v[0] if v else None
            print(f"  {k}: {len(v)} items -- eerste item: {first}")

    print(f"\nVolledige raw response opgeslagen in: {out_path}")
    print(
        "Als de gevonden velden hierboven niet de echte 'Reach' zijn die je in de "
        "browser ziet, stuur me de inhoud van dat bestand dan verfijn ik de parser."
    )


def _has_real_data(detail: dict) -> bool:
    node = (detail.get("data") or {}).get("ad_library_main", {}).get("ad_details", {})
    return bool(node.get("advertiser") or node.get("aaa_info"))


def run_enrich_reach(slug: str, limit: int | None = None, save_raw: bool = False) -> Path:
    """Enrich the ads in cache/<slug>/selected_ads.json with real reach
    data, one network request per ad. Resumable: ads already marked
    true_reach_status="ok" are skipped on rerun.
    """
    cache_dir = CACHE_DIR / slug
    selected_path = cache_dir / "selected_ads.json"
    if not selected_path.exists():
        raise FileNotFoundError(f"{selected_path} bestaat niet -- draai eerst 'fetch'.")

    with open(selected_path, encoding="utf-8") as f:
        data = json.load(f)
    ads: list[dict[str, Any]] = data.get("ads", [])
    by_library_id = {a["library_id"]: a for a in ads}

    todo = sorted(ads, key=lambda a: a.get("rank", 10**9))
    if limit:
        todo = todo[:limit]

    raw_dir = cache_dir / "reach_detail_raw"
    if save_raw:
        raw_dir.mkdir(parents=True, exist_ok=True)

    total = len(todo)
    print(f"Echte reach ophalen voor {total} ads via de ad-detail query (1 request per ad, dus dit duurt even)...")

    with _new_collector() as collector:
        for idx, ad in enumerate(todo, start=1):
            if ad.get("true_reach_status") == "ok":
                print(f"{idx}/{total} al gedaan, overslaan (ad{ad.get('rank')})", flush=True)
                continue

            archive_id = ad.get("ad_archive_id")
            if not archive_id:
                ad["true_reach_status"] = "no_archive_id"
                continue

            detail = fetch_ad_reach_detail(collector, archive_id)
            if detail is None or (detail.get("errors") and not _has_real_data(detail)):
                ad["true_reach_status"] = "failed"
                print(f"{idx}/{total} ad{ad.get('rank')} ({archive_id}): mislukt", flush=True)
            else:
                if save_raw:
                    with open(raw_dir / f"{archive_id}.json", "w", encoding="utf-8") as rf:
                        json.dump(detail, rf, ensure_ascii=False, indent=2)
                extracted = extract_reach_from_detail(detail)
                ad["true_reach_raw_fields"] = [
                    {"field": k, "value": v} for k, v in extracted.get("reach_values", [])
                ]
                ad["true_reach_status"] = "ok"
                if extracted["reach_values"]:
                    print(
                        f"{idx}/{total} ad{ad.get('rank')} ({archive_id}): "
                        f"{extracted['reach_values']}",
                        flush=True,
                    )
                else:
                    print(
                        f"{idx}/{total} ad{ad.get('rank')} ({archive_id}): "
                        "response ok, geen 'reach' veld herkend (mogelijk niet EU/UK-transparant)",
                        flush=True,
                    )

            by_library_id[ad["library_id"]] = ad
            with open(selected_path, "w", encoding="utf-8") as f:
                json.dump({**data, "ads": list(by_library_id.values())}, f, ensure_ascii=False, indent=2)

            time.sleep(1.5)

    print(f"\nKlaar. Resultaten opgeslagen in {selected_path}")
    if save_raw:
        print(f"Raw responses per ad in: {raw_dir}")
    return selected_path
