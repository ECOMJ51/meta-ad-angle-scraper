"""Validate that a top-N selection really holds the highest-reach ads.

Pure math over already-cached data (all_active_ads.json + selected_ads.json
or step1_top_ranked.json) -- no new network calls, so it's free and fast to
re-run any time you're unsure.

Because Meta often reports reach/impressions as coarse buckets (e.g. every
low-traffic ad shows the same ">100" range), many ads can legitimately tie
on "effective reach". A tie at the cutoff isn't a bug in the tool -- it
just means Meta's own data can't distinguish those ads any further -- but
we report it explicitly so that's never mistaken for silent data loss.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from adscraper.config import CACHE_DIR
from adscraper.ranking import effective_reach, rank_ads


def _ad_key(ad: dict[str, Any]) -> str:
    return str(ad.get("ad_library_id") or ad.get("id"))


def _load_full_pool(cache_dir: Path) -> list[dict[str, Any]]:
    state_path = cache_dir / "all_active_ads.json"
    if not state_path.exists():
        raise FileNotFoundError(f"{state_path} bestaat niet -- draai eerst 'reach' of 'fetch'.")
    with open(state_path, encoding="utf-8") as f:
        state = json.load(f)
    return state.get("ads", [])


def _load_selection(cache_dir: Path) -> tuple[list[str], int]:
    """Return (ordered selected ad keys, N), from selected_ads.json
    (post-fetch, preferred) or step1_top_ranked.json (post-reach-only)."""
    selected_path = cache_dir / "selected_ads.json"
    if selected_path.exists():
        with open(selected_path, encoding="utf-8") as f:
            data = json.load(f)
        ads = sorted(data["ads"], key=lambda r: r["rank"])
        return [str(r["library_id"]) for r in ads], len(ads)

    top_path = cache_dir / "step1_top_ranked.json"
    if top_path.exists():
        with open(top_path, encoding="utf-8") as f:
            data = json.load(f)
        return [_ad_key(a) for a in data["ads"]], len(data["ads"])

    raise FileNotFoundError(
        "Geen selected_ads.json of step1_top_ranked.json gevonden -- draai eerst 'reach' (of 'fetch')."
    )


def validate_topn(slug: str) -> bool:
    """Print a validation report and return True iff the selection exactly
    equals the canonical top-N ranking of the full crawled pool."""
    cache_dir = CACHE_DIR / slug
    pool = _load_full_pool(cache_dir)
    selected_keys, n = _load_selection(cache_dir)
    selected_set = set(selected_keys)

    canonical = rank_ads(pool)
    canonical_keys = [_ad_key(a) for a in canonical]
    canonical_top_n = set(canonical_keys[:n])
    values = {_ad_key(a): effective_reach(a)[0] for a in pool}

    print()
    print(f"Validatie ranking: {len(pool)} ads in de volledige pool, {n} geselecteerd/gerapporteerd.")

    if canonical and n > 0:
        top_ad = canonical[0]
        bottom_ad = canonical[min(n, len(canonical)) - 1]
        _val1, src1, disp1 = effective_reach(top_ad)
        _valn, srcn, dispn = effective_reach(bottom_ad)
        top_id = top_ad.get("ad_library_id") or top_ad.get("id")
        bottom_id = bottom_ad.get("ad_library_id") or bottom_ad.get("id")
        print()
        print(f"  Ad 1  (hoogste van alle {len(canonical)} actieve ads): {disp1}  (bron: {src1}, Library ID {top_id})")
        print(f"  Ad {n} (laagste binnen de top {n}):                    {dispn}  (bron: {srcn}, Library ID {bottom_id})")
        print()

    ok = True
    missing = canonical_top_n - selected_set
    extra = selected_set - canonical_top_n
    if missing or extra:
        ok = False
        print(f"FOUT: de selectie komt niet overeen met de echte top {n} op reach.")
        if missing:
            print(f"  Hoort er wel bij (hogere reach) maar zit NIET in de selectie: {sorted(missing)}")
        if extra:
            print(f"  Zit in de selectie maar hoort NIET in de top {n}: {sorted(extra)}")
    else:
        print(f"OK: de {n} geselecteerde ads zijn exact de {n} ads met de hoogste reach/impressie-waarde.")

    if 0 < n < len(canonical):
        cutoff_value = values.get(canonical_keys[n - 1])
        higher_outside = [
            k
            for k in canonical_keys[n:]
            if values.get(k) is not None and cutoff_value is not None and values[k] > cutoff_value
        ]
        if higher_outside:
            ok = False
            print(
                f"FOUT: {len(higher_outside)} niet-geselecteerde ad(s) hebben een HOGERE reach dan "
                f"ad{n} (de laagst geselecteerde). Library IDs: {higher_outside[:10]}"
                + (" ..." if len(higher_outside) > 10 else "")
            )

        tied_outside = [
            k
            for k in canonical_keys[n:]
            if values.get(k) is not None and cutoff_value is not None and values[k] == cutoff_value
        ]
        n_at_boundary_inside = sum(1 for k in canonical_keys[:n] if values.get(k) == cutoff_value)
        if tied_outside:
            print(
                f"Let op (geen fout): {len(tied_outside)} niet-gekozen ad(s) hebben EXACT dezelfde "
                f"reach-waarde als ad{n} ({cutoff_value}). Meta rapporteert reach vaak als grove bucket "
                f"(bv. '>100' voor elke lage ad) en maakt dan zelf geen onderscheid meer tussen deze ads. "
                f"De tool breekt zo'n gelijke stand consistent op basis van startdatum (nieuwste eerst), "
                f"zodat de uitkomst reproduceerbaar is -- geen bug, wel een grens van Meta's eigen data."
            )
        if n_at_boundary_inside > 1:
            print(
                f"Let op: {n_at_boundary_inside} van de {n} geselecteerde ads delen dezelfde reach-waarde "
                f"als de laagste ({cutoff_value}) -- bucket-effect van Meta, geen fout."
            )

    n_no_data = sum(1 for a in pool if effective_reach(a)[0] is None)
    if n_no_data:
        print(f"Ter info: {n_no_data}/{len(pool)} ads in de volledige pool hebben helemaal geen reach-cijfer van Meta.")

    return ok
