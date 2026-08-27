"""Step 4: derive this advertiser's own angles from its ads (Anthropic API).

No fixed angle list: everything is inferred from the advertiser's own
unique copy, in two passes.

Pass 1 (discovery): all unique ad bodies (duplicates collapsed to one) go
into a single API call. The model returns 4-9 angles, each a way the ad
speaks to the customer emotionally, with a short code + title + one-line
explanation. Written to _angles.md.

Pass 2 (classification): every ORIGINAL ad (duplicates/hookvariants are
never classified on their own -- they inherit their original's angle) is
assigned exactly one angle code from the pass-1 list.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

import anthropic

from adscraper.config import ANTHROPIC_API_KEY, ANTHROPIC_MODEL, CACHE_DIR
from adscraper.utils import first_n_words

logger = logging.getLogger(__name__)

WORDS_PER_AD_FOR_DISCOVERY = 400
CLASSIFY_BATCH_SIZE = 40


def _client() -> anthropic.Anthropic:
    if not ANTHROPIC_API_KEY:
        raise RuntimeError(
            "ANTHROPIC_API_KEY staat niet in de omgeving. Zet 'm in .env "
            "(zie .env.example) en probeer opnieuw."
        )
    return anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)


def _extract_json(text: str) -> Any:
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL)
    if fence:
        text = fence.group(1).strip()
    start_candidates = [i for i in (text.find("["), text.find("{")) if i != -1]
    if start_candidates:
        text = text[min(start_candidates):]
    return json.loads(text)


def discover_angles(unique_ads: list[dict[str, Any]], advertiser_name: str) -> list[dict[str, str]]:
    """Pass 1: send all unique ad bodies in ONE call, get back 4-9 angles."""
    blocks = []
    for ad in unique_ads:
        text = first_n_words(ad.get("primary_text") or "", WORDS_PER_AD_FOR_DISCOVERY)
        if not text:
            continue
        blocks.append(f"--- ad {ad['rank']} ---\n{text}")

    prompt = f"""Je analyseert Facebook/Instagram-advertenties van de adverteerder "{advertiser_name}".
Hieronder staat de (verkorte) primary text van elke UNIEKE advertentie (duplicaten zijn al samengevoegd).

Vraag: welke terugkerende "angles" gebruikt deze adverteerder? Een angle is de manier waarop de
advertentie de klant EMOTIONEEL aanspreekt (bijvoorbeeld: "buitengesloten worden en het bewijzen",
"geloof", "verzwegen geschiedenis"). Baseer je ANGLES puur op wat je in DEZE ads ziet -- gebruik geen
vaste/generieke lijst en verzin niets dat niet in de teksten voorkomt.

Geef 4 tot 9 angles terug. Antwoord ALLEEN met een JSON-array, geen andere tekst, in dit formaat:
[
  {{"code": "kort-codewoord", "title": "Korte titel", "explanation": "Eén zin uitleg."}},
  ...
]
De code moet een korte, lowercase, slug-achtige identifier zijn (a-z, cijfers, koppeltekens).
Titel en uitleg zijn in het Nederlands, ook al is de ad copy in een andere taal.

Advertenties:
{chr(10).join(blocks)}
"""

    client = _client()
    response = client.messages.create(
        model=ANTHROPIC_MODEL,
        max_tokens=2000,
        messages=[{"role": "user", "content": prompt}],
    )
    text = "".join(block.text for block in response.content if block.type == "text")
    angles = _extract_json(text)
    if not isinstance(angles, list) or not (4 <= len(angles) <= 9):
        logger.warning("Model gaf %d angles terug (verwacht 4-9); gebruik ze toch.", len(angles) if isinstance(angles, list) else -1)
    return angles


def classify_ads(originals: list[dict[str, Any]], angles: list[dict[str, str]], advertiser_name: str) -> dict[int, str]:
    """Pass 2: assign exactly one angle code to every ORIGINAL ad."""
    angle_list_text = "\n".join(f"- {a['code']}: {a['title']} — {a['explanation']}" for a in angles)
    valid_codes = {a["code"] for a in angles}

    client = _client()
    result: dict[int, str] = {}

    for start in range(0, len(originals), CLASSIFY_BATCH_SIZE):
        batch = originals[start : start + CLASSIFY_BATCH_SIZE]
        blocks = []
        for ad in batch:
            text = first_n_words(ad.get("primary_text") or "", WORDS_PER_AD_FOR_DISCOVERY)
            blocks.append(f"--- ad {ad['rank']} ---\n{text}")

        prompt = f"""Je deelt advertenties van "{advertiser_name}" in bij de onderstaande angles.

Angles:
{angle_list_text}

Wijs elke advertentie hieronder precies ÉÉN angle-code toe. Twijfel je tussen twee angles, kies dan
op basis van de EERSTE zin van de ad. Antwoord ALLEEN met JSON, geen andere tekst:
{{"<ad-nummer>": "<angle-code>", ...}}

Advertenties:
{chr(10).join(blocks)}
"""
        response = client.messages.create(
            model=ANTHROPIC_MODEL,
            max_tokens=1500,
            messages=[{"role": "user", "content": prompt}],
        )
        text = "".join(block.text for block in response.content if block.type == "text")
        parsed = _extract_json(text)
        for k, v in parsed.items():
            rank = int(k)
            code = v if v in valid_codes else angles[0]["code"]
            result[rank] = code

    return result


def write_angles_md(angles: list[dict[str, str]], advertiser_name: str, path: Path) -> None:
    lines = [f"# Angles — {advertiser_name}", ""]
    for i, angle in enumerate(angles, start=1):
        lines.append(f"## {i:02d} — {angle['title']} (`{angle['code']}`)")
        lines.append("")
        lines.append(angle["explanation"])
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def run_step4(slug: str, advertiser_name: str) -> tuple[list[dict[str, str]], dict[int, str]]:
    cache_dir = CACHE_DIR / slug
    dedupe_path = cache_dir / "dedupe_result.json"
    with open(dedupe_path, encoding="utf-8") as f:
        data = json.load(f)
    ads = data["ads"]
    originals = [a for a in ads if a["status"] == "origineel"]

    print(f"Angles ontdekken uit {len(originals)} unieke ads...")
    angles = discover_angles(originals, advertiser_name)
    print(f"  -> {len(angles)} angles gevonden: {', '.join(a['code'] for a in angles)}")

    print("Elke ad indelen bij een angle...")
    assignment = classify_ads(originals, angles, advertiser_name)

    angles_cache_path = cache_dir / "angles.json"
    with open(angles_cache_path, "w", encoding="utf-8") as f:
        json.dump({"angles": angles, "assignment": assignment}, f, ensure_ascii=False, indent=2)

    return angles, assignment
