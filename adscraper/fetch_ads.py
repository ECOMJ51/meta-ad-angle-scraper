"""Step 2: download creatives + copy for the confirmed top-N ads.

Resumable: creative files are cached by Library ID under
cache/<slug>/media/, and the per-ad record is written incrementally to
cache/<slug>/selected_ads.json, so re-running with the same (or a larger)
count skips everything already downloaded.
"""

from __future__ import annotations

import json
import logging
import mimetypes
import time
from pathlib import Path
from typing import Any

from curl_cffi import requests as curl_requests

from adscraper.advertiser import resolve_advertiser
from adscraper.client import crawl_ads, crawl_ads_by_domain
from adscraper.config import CACHE_DIR, DEFAULT_TOP_N
from adscraper.ranking import effective_reach, rank_ads
from adscraper.utils import slugify

logger = logging.getLogger(__name__)

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
    ),
    "Referer": "https://www.facebook.com/ads/library/",
}


def _ext_from_url_or_type(url: str, content_type: str | None) -> str:
    guess = None
    if content_type:
        guess = mimetypes.guess_extension(content_type.split(";")[0].strip())
    if not guess:
        path = url.split("?")[0]
        if "." in path.rsplit("/", 1)[-1]:
            guess = "." + path.rsplit(".", 1)[-1]
    return (guess or ".bin").lower().replace(".jpe", ".jpg")


def _download(url: str, dest_no_ext: Path, session: curl_requests.Session) -> Path | None:
    """Download `url` to `dest_no_ext` + the detected extension, unless a
    matching cached file already exists. Returns the local path, or None on
    failure.
    """
    for existing in dest_no_ext.parent.glob(dest_no_ext.name + ".*"):
        return existing

    try:
        resp = session.get(url, headers=_HEADERS, timeout=30, impersonate="chrome")
        resp.raise_for_status()
    except Exception as exc:
        logger.warning("Download mislukt voor %s: %s", url, exc)
        return None

    ext = _ext_from_url_or_type(url, resp.headers.get("content-type"))
    dest = dest_no_ext.with_name(dest_no_ext.name + ext)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with open(dest, "wb") as f:
        f.write(resp.content)
    return dest


def _ad_format(ad: dict[str, Any]) -> str:
    creatives = ad.get("creatives") or []
    if len(creatives) > 1:
        return "carousel"
    if creatives and creatives[0].get("video_url"):
        return "video"
    if creatives and creatives[0].get("image_url"):
        return "image"
    return "unknown"


def run_step2(query: str, count: int = DEFAULT_TOP_N, domain: str | None = None) -> Path:
    advertiser = resolve_advertiser(query, domain=domain)
    slug = slugify(advertiser.page_name)
    cache_dir = CACHE_DIR / slug
    cache_dir.mkdir(parents=True, exist_ok=True)
    media_dir = cache_dir / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    state_path = cache_dir / "all_active_ads.json"
    selected_path = cache_dir / "selected_ads.json"

    def progress(n: int) -> None:
        print(f"  ...{n} actieve ads opgehaald (metadata)", flush=True)

    if domain:
        ads = crawl_ads_by_domain(domain, state_path, active_status="ACTIVE", progress_cb=progress)
    else:
        ads = crawl_ads(
            state_path,
            page_ids=[advertiser.page_id],
            search_type="PAGE",
            active_status="ACTIVE",
            progress_cb=progress,
        )
    ranked = rank_ads(ads)[:count]

    selected: list[dict[str, Any]] = []
    if selected_path.exists():
        with open(selected_path, encoding="utf-8") as f:
            selected = json.load(f).get("ads", [])
    done_by_id = {a["library_id"]: a for a in selected}

    session = curl_requests.Session()
    total = len(ranked)
    for idx, ad in enumerate(ranked, start=1):
        library_id = ad.get("ad_library_id") or ad["id"]
        rank = idx  # ad1 = highest reach

        record = done_by_id.get(library_id)
        if record and record.get("download_status") == "ok":
            print(f"{idx}/{total} al gecached, overslaan (ad{rank}, {library_id})", flush=True)
            record["rank"] = rank
            continue

        creatives = ad.get("creatives") or []
        body = creatives[0].get("body") if creatives else None
        fmt = _ad_format(ad)
        video_manual_required = False
        creative_local_path = None
        hash_source_path = None

        primary_creative = creatives[0] if creatives else {}
        video_url = primary_creative.get("video_url")
        image_url = primary_creative.get("image_url")
        thumb_url = primary_creative.get("thumbnail_url")

        dest_base = media_dir / f"ad_{library_id}"
        thumb_base = media_dir / f"ad_{library_id}_thumb"
        if video_url:
            path = _download(video_url, dest_base, session)
            if path is None and thumb_url:
                path = _download(thumb_url, dest_base, session)
                video_manual_required = True
                hash_source_path = path
            else:
                if path is None:
                    video_manual_required = True
                if thumb_url:
                    hash_source_path = _download(thumb_url, thumb_base, session)
        elif image_url:
            path = _download(image_url, dest_base, session)
            hash_source_path = path
        else:
            path = None

        creative_local_path = str(path) if path else None

        val, source, display = effective_reach(ad)
        record = {
            "rank": rank,
            "library_id": library_id,
            "ad_archive_id": ad["id"],
            "page_name": (ad.get("page") or {}).get("name"),
            "start_date": ad.get("delivery_start_time"),
            "reach_value": val,
            "reach_source": source,
            "reach_display": display,
            "format": fmt,
            "primary_text": body,
            "link_url": primary_creative.get("link_url"),
            "creative_local_path": creative_local_path,
            "hash_source_path": str(hash_source_path) if hash_source_path else None,
            "video_manual_required": video_manual_required,
            "download_status": "ok" if (creative_local_path or fmt == "unknown") else "failed",
        }
        done_by_id[library_id] = record

        status_note = " [video handmatig ophalen]" if video_manual_required else ""
        print(f"{idx}/{total} gedownload (ad{rank}, {library_id}){status_note}", flush=True)

        with open(selected_path, "w", encoding="utf-8") as f:
            json.dump(
                {"page_id": advertiser.page_id, "page_name": advertiser.page_name, "ads": list(done_by_id.values())},
                f,
                ensure_ascii=False,
                indent=2,
            )

        time.sleep(0.5)

    with open(selected_path, "w", encoding="utf-8") as f:
        ordered = sorted(done_by_id.values(), key=lambda r: r["rank"])
        json.dump(
            {"page_id": advertiser.page_id, "page_name": advertiser.page_name, "ads": ordered},
            f,
            ensure_ascii=False,
            indent=2,
        )

    print(f"\nKlaar: {len(ranked)} ads opgehaald en gecached in {selected_path}")
    return selected_path
