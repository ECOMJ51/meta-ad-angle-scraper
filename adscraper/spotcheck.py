"""Step 7: OPTIONAL deep check against the live Ad Library.

Only run this when the user explicitly asks for it -- it costs extra
requests against Meta for no benefit on a normal run.
"""

from __future__ import annotations

import csv
import random

from meta_ads_collector import MetaAdsCollector
from meta_ads_collector.models import Ad

from adscraper.config import COUNTRY_ALL, OUTPUT_DIR
from adscraper.utils import normalize_for_comparison


def run_step7(slug: str, page_id: str, sample_size: int = 5) -> None:
    out_dir = OUTPUT_DIR / slug
    index_path = out_dir / "_index.csv"
    with open(index_path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    sample = random.sample(rows, min(sample_size, len(rows)))
    print(f"Steekproef van {len(sample)} ads terugvergelijken met de live Ad Library...")

    with MetaAdsCollector() as collector:
        for row in sample:
            library_id = row["library_id"]
            response, _ = collector.client.search_ads(
                query="",
                search_type="PAGE",
                page_ids=[page_id],
                active_status="ALL",
                country=COUNTRY_ALL,
                first=30,
            )
            found = None
            for raw in response.get("ads", []):
                candidate_id = str(raw.get("ad_archive_id") or raw.get("id") or "")
                if candidate_id == library_id or str(raw.get("adLibraryID") or raw.get("ad_library_id")) == library_id:
                    found = Ad.from_graphql_response(raw)
                    break

            if not found:
                print(f"  {row['ad']} ({library_id}): NIET meer gevonden in live Ad Library (mogelijk gepauzeerd).")
                continue

            local_copy_path = out_dir / row["copy_bestand"]
            local_text = local_copy_path.read_text(encoding="utf-8").split("-" * 40, 1)[-1].strip()
            live_text = (found.creatives[0].body if found.creatives else None) or ""

            match = normalize_for_comparison(local_text) == normalize_for_comparison(live_text)
            print(f"  {row['ad']} ({library_id}): copy {'OK' if match else 'AFWIJKEND'}")
            if not match:
                print(f"    lokaal: {local_text[:120]!r}")
                print(f"    live  : {live_text[:120]!r}")
