"""Step 3: determine original / duplicate / hookvariant status in pure code.

No AI involved here on purpose:
- same creative  -> perceptual hash (imagehash.phash) of the image
  (or the video's thumbnail, since we can't phash an .mp4 directly).
- same copy      -> normalized text (whitespace/case/punctuation stripped)
  compared for exact equality.
- hookvariant    -> body text is highly similar overall (difflib ratio)
  but the first sentence differs from the candidate original's first
  sentence.

Ads are grouped with a union-find over these pairwise relations; within
each group, the ad with the highest reach keeps status "origineel", and
every other member's specific relation (duplicate vs hookvariant) is
re-evaluated directly against that original for an accurate label.
"""

from __future__ import annotations

import difflib
import json
import logging
from pathlib import Path
from typing import Any

import imagehash
from PIL import Image

from adscraper.config import CACHE_DIR, HOOKVARIANT_TEXT_SIMILARITY, IMAGE_HASH_DUPLICATE_THRESHOLD
from adscraper.utils import first_sentence, normalize_for_comparison

logger = logging.getLogger(__name__)


def _compute_phash(path: str | None) -> imagehash.ImageHash | None:
    if not path:
        return None
    p = Path(path)
    if not p.exists() or p.suffix.lower() not in (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"):
        return None
    try:
        with Image.open(p) as img:
            return imagehash.phash(img.convert("RGB"))
    except Exception as exc:
        logger.warning("Kon geen phash berekenen voor %s: %s", path, exc)
        return None


class _UnionFind:
    def __init__(self, n: int):
        self.parent = list(range(n))

    def find(self, x: int) -> int:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[ra] = rb


def _same_creative(hash_a, hash_b) -> bool:
    if hash_a is None or hash_b is None:
        return False
    return (hash_a - hash_b) <= IMAGE_HASH_DUPLICATE_THRESHOLD


def _classify_pair(a: dict[str, Any], b: dict[str, Any], hash_a, hash_b) -> str | None:
    """Return 'duplicate', 'hookvariant', or None for the relation from
    ad b -> candidate-original a."""
    text_a = normalize_for_comparison(a.get("primary_text") or "")
    text_b = normalize_for_comparison(b.get("primary_text") or "")

    if _same_creative(hash_a, hash_b):
        return "duplicate"
    if text_a and text_b and text_a == text_b:
        return "duplicate"

    raw_a = (a.get("primary_text") or "").strip()
    raw_b = (b.get("primary_text") or "").strip()
    if raw_a and raw_b:
        # autojunk=False: difflib's default autojunk heuristic treats any
        # character appearing in >1% of a long sequence as "popular" and
        # skips it during matching, which wrongly tanks the ratio to near
        # zero for genuinely near-identical prose over ~200 chars.
        # Comparing word lists (not raw characters) also makes the ratio
        # more meaningful for "same copy, different hook" detection.
        ratio = difflib.SequenceMatcher(None, text_a.split(), text_b.split(), autojunk=False).ratio()
        if ratio >= HOOKVARIANT_TEXT_SIMILARITY:
            fs_a = normalize_for_comparison(first_sentence(raw_a))
            fs_b = normalize_for_comparison(first_sentence(raw_b))
            if fs_a != fs_b:
                return "hookvariant"
            return "duplicate"

    return None


def run_step3(slug: str) -> Path:
    cache_dir = CACHE_DIR / slug
    selected_path = cache_dir / "selected_ads.json"
    with open(selected_path, encoding="utf-8") as f:
        data = json.load(f)
    ads = sorted(data["ads"], key=lambda r: r["rank"])

    hashes = [_compute_phash(a.get("hash_source_path") or a.get("creative_local_path")) for a in ads]

    n = len(ads)
    uf = _UnionFind(n)
    for i in range(n):
        for j in range(i + 1, n):
            if _classify_pair(ads[i], ads[j], hashes[i], hashes[j]) is not None:
                uf.union(i, j)

    groups: dict[int, list[int]] = {}
    for i in range(n):
        groups.setdefault(uf.find(i), []).append(i)

    def reach_value(idx: int) -> float:
        v = ads[idx].get("reach_value")
        return v if v is not None else -1.0

    for members in groups.values():
        if len(members) == 1:
            idx = members[0]
            ads[idx]["status"] = "origineel"
            ads[idx]["duplicate_van"] = None
            continue

        original_idx = max(members, key=reach_value)
        ads[original_idx]["status"] = "origineel"
        ads[original_idx]["duplicate_van"] = None

        for idx in members:
            if idx == original_idx:
                continue
            relation = _classify_pair(ads[original_idx], ads[idx], hashes[original_idx], hashes[idx])
            if relation is None:
                # Connected only transitively through another member;
                # default to duplicate (still "the same ad again").
                relation = "duplicate"
            ads[idx]["status"] = relation
            ads[idx]["duplicate_van"] = ads[original_idx]["rank"]

    dedupe_path = cache_dir / "dedupe_result.json"
    with open(dedupe_path, "w", encoding="utf-8") as f:
        json.dump({"page_id": data["page_id"], "page_name": data["page_name"], "ads": ads}, f, ensure_ascii=False, indent=2)

    n_orig = sum(1 for a in ads if a["status"] == "origineel")
    n_dup = sum(1 for a in ads if a["status"] == "duplicate")
    n_hook = sum(1 for a in ads if a["status"] == "hookvariant")
    print(f"Dedupe klaar: {n} ads -> {n_orig} origineel, {n_dup} duplicate, {n_hook} hookvariant.")
    return dedupe_path
