"""Step 6: internal, free, automatic QA of the generated output folder."""

from __future__ import annotations

import csv
from pathlib import Path

from adscraper.config import OUTPUT_DIR


def run_step6(slug: str, expected_count: int | None = None) -> bool:
    out_dir = OUTPUT_DIR / slug
    index_path = out_dir / "_index.csv"
    issues: list[str] = []

    if not index_path.exists():
        print(f"FOUT: {index_path} bestaat niet. Draai eerst stap 5 (organize).")
        return False

    with open(index_path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    library_ids = [r["library_id"] for r in rows]
    if len(library_ids) != len(set(library_ids)):
        seen = set()
        dupes = set()
        for lid in library_ids:
            if lid in seen:
                dupes.add(lid)
            seen.add(lid)
        issues.append(f"Dubbele Library IDs in de index: {sorted(dupes)}")

    if expected_count is not None and len(rows) != expected_count:
        issues.append(f"Verwacht {expected_count} ads, index bevat er {len(rows)}.")

    n_orig = sum(1 for r in rows if r["status"] == "origineel")
    n_dup = sum(1 for r in rows if r["status"] == "duplicate")
    n_hook = sum(1 for r in rows if r["status"] == "hookvariant")

    for r in rows:
        ad = r["ad"]
        if not r["angle"]:
            issues.append(f"{ad}: geen angle toegekend.")
        if not r["reach"]:
            issues.append(f"{ad}: geen reach-waarde.")

        copy_rel = r["copy_bestand"]
        creative_rel = r["creative_bestand"]

        if not copy_rel:
            issues.append(f"{ad}: geen copy-bestand geregistreerd.")
        else:
            copy_path = out_dir / copy_rel
            if not copy_path.exists():
                issues.append(f"{ad}: copy-bestand ontbreekt op schijf ({copy_rel}).")
            else:
                text = copy_path.read_text(encoding="utf-8")
                body = text.split("-" * 40, 1)[-1].strip()
                if not body or body == "(geen primary text opgehaald)":
                    issues.append(f"{ad}: copy-bestand is leeg.")

        if not creative_rel:
            issues.append(f"{ad}: geen creative gedownload/gekoppeld.")
        else:
            creative_path = out_dir / creative_rel
            if not creative_path.exists():
                issues.append(f"{ad}: creative-bestand ontbreekt op schijf ({creative_rel}).")

        if copy_rel and creative_rel:
            copy_dir = Path(copy_rel).parent
            creative_dir = Path(creative_rel).parent
            if copy_dir != creative_dir:
                issues.append(f"{ad}: copy en creative staan niet in dezelfde map.")

    all_files = [p for p in out_dir.rglob("*") if p.is_file() and p.name not in ("_angles.md", "_index.csv")]
    expected_files = 0
    for r in rows:
        expected_files += 1 if r["copy_bestand"] else 0
        expected_files += 1 if r["creative_bestand"] else 0
    if len(all_files) != expected_files:
        issues.append(f"Bestandsaantal klopt niet: {len(all_files)} bestanden op schijf, {expected_files} verwacht.")

    print()
    if issues:
        print(f"Interne controle: {len(issues)} punt(en) gevonden:")
        for issue in issues:
            print(f"  - {issue}")
        return False

    print(f"{len(rows)} ads, {n_orig} originelen, {n_dup} duplicaten, {n_hook} hookvarianten, alles gekoppeld.")
    return True
