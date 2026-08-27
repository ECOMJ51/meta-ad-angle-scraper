"""Step 5: write the final <concurrent>/ folder tree, files and _index.csv."""

from __future__ import annotations

import csv
import json
import shutil
from pathlib import Path
from typing import Any

from adscraper.angles import write_angles_md
from adscraper.config import CACHE_DIR, OUTPUT_DIR
from adscraper.utils import first_n_words, slugify

INDEX_COLUMNS = [
    "ad",
    "library_id",
    "pagina",
    "datum",
    "reach",
    "format",
    "angle",
    "status",
    "duplicate_van",
    "copy_bestand",
    "creative_bestand",
]


def _suffix_for_status(status: str) -> str:
    if status == "duplicate":
        return "_duplicate"
    if status == "hookvariant":
        return "_hookvariant"
    return ""


def _copy_slug(text: str) -> str:
    slug = slugify(first_n_words(text or "", 2))
    return slug.replace("-", "_")


def run_step5(slug: str, advertiser_name: str) -> Path:
    cache_dir = CACHE_DIR / slug
    with open(cache_dir / "dedupe_result.json", encoding="utf-8") as f:
        dedupe_data = json.load(f)
    with open(cache_dir / "angles.json", encoding="utf-8") as f:
        angle_data = json.load(f)

    ads: list[dict[str, Any]] = sorted(dedupe_data["ads"], key=lambda a: a["rank"])
    angles: list[dict[str, str]] = angle_data["angles"]
    assignment: dict[str, str] = {str(k): v for k, v in angle_data["assignment"].items()}

    angle_order = {a["code"]: i + 1 for i, a in enumerate(angles)}
    angle_titles = {a["code"]: a["title"] for a in angles}

    out_dir = OUTPUT_DIR / slug
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    write_angles_md(angles, advertiser_name, out_dir / "_angles.md")

    for ad in ads:
        rank = ad["rank"]
        origin_rank = ad["duplicate_van"] if ad["status"] != "origineel" else rank
        angle_code = assignment.get(str(origin_rank))
        ad["_angle_code"] = angle_code
        ad["_angle_title"] = angle_titles.get(angle_code, "onbekend")

    index_rows = []
    for ad in ads:
        rank = ad["rank"]
        angle_code = ad["_angle_code"]
        angle_num = angle_order.get(angle_code, 99)
        folder_name = f"{angle_num:02d}-{slugify(angle_code or 'onbekend')}"
        angle_dir = out_dir / folder_name
        angle_dir.mkdir(parents=True, exist_ok=True)

        suffix = _suffix_for_status(ad["status"])
        base = f"ad{rank}{suffix}"

        creative_filename = None
        creative_src = ad.get("creative_local_path")
        if creative_src:
            src = Path(creative_src)
            ext = src.suffix or ".bin"
            creative_filename = f"{base}_{ad['library_id']}{ext}"
            shutil.copyfile(src, angle_dir / creative_filename)

        copy_word_slug = _copy_slug(ad.get("primary_text") or "geen_tekst")
        copy_filename = f"{base}_{copy_word_slug}.txt"

        status_line = ad["status"]
        if ad["status"] != "origineel" and ad.get("duplicate_van"):
            status_line = f"{ad['status']} (van ad{ad['duplicate_van']})"

        header = (
            f"ad-nummer   : ad{rank}\n"
            f"angle       : {angle_num:02d} - {ad['_angle_title']} ({angle_code})\n"
            f"library id  : {ad['library_id']}\n"
            f"pagina      : {ad.get('page_name') or 'onbekend'}\n"
            f"datum       : {ad.get('start_date') or 'onbekend'}\n"
            f"reach       : {ad.get('reach_display') or 'onbekend'} (bron: {ad.get('reach_source')})\n"
            f"format      : {ad.get('format')}\n"
            f"status      : {status_line}\n"
            f"creative    : {creative_filename or '(download mislukt)'}\n"
            f"{'-' * 40}\n\n"
        )
        body = ad.get("primary_text") or "(geen primary text opgehaald)"
        if ad.get("video_manual_required"):
            body += "\n\n[LET OP: dit is de video-thumbnail; de video zelf kon niet als .mp4 gedownload worden en moet handmatig opgehaald worden uit de Ad Library.]"
        (angle_dir / copy_filename).write_text(header + body, encoding="utf-8")

        index_rows.append(
            {
                "ad": f"ad{rank}",
                "library_id": ad["library_id"],
                "pagina": ad.get("page_name") or "",
                "datum": ad.get("start_date") or "",
                "reach": ad.get("reach_display") or "",
                "format": ad.get("format") or "",
                "angle": f"{angle_num:02d}-{angle_code}",
                "status": ad["status"],
                "duplicate_van": f"ad{ad['duplicate_van']}" if ad.get("duplicate_van") else "",
                "copy_bestand": f"{folder_name}/{copy_filename}",
                "creative_bestand": f"{folder_name}/{creative_filename}" if creative_filename else "",
            }
        )

    index_path = out_dir / "_index.csv"
    with open(index_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=INDEX_COLUMNS)
        writer.writeheader()
        writer.writerows(index_rows)

    print(f"Structuur weggeschreven naar {out_dir}")
    return out_dir
