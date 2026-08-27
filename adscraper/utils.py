"""Small, dependency-free helpers used across the pipeline."""

from __future__ import annotations

import re
import unicodedata


def slugify(text: str, max_words: int | None = None) -> str:
    """Turn arbitrary text into a filesystem/URL-safe slug.

    "Vera's Copper" -> "veras-copper"
    "Being left out and proving them wrong" -> "being-left-out-and-proving-them-wrong"
    """
    if not text:
        return "untitled"
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = text.lower()
    text = re.sub(r"[^a-z0-9\s-]", "", text)
    words = text.split()
    if max_words:
        words = words[:max_words]
    slug = "-".join(words).strip("-")
    slug = re.sub(r"-{2,}", "-", slug)
    return slug or "untitled"


def first_n_words(text: str, n: int) -> str:
    if not text:
        return ""
    return " ".join(text.split()[:n])


def normalize_for_comparison(text: str) -> str:
    """Normalize copy text for exact-duplicate comparison.

    Lowercases, collapses whitespace, and strips punctuation so that
    formatting differences (extra spaces, capitalisation, emoji spacing)
    don't cause false negatives.
    """
    if not text:
        return ""
    text = unicodedata.normalize("NFKC", text)
    text = text.lower()
    text = re.sub(r"[^\w\s]", "", text, flags=re.UNICODE)
    text = re.sub(r"\s+", " ", text).strip()
    return text


_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?\n])\s+")


def split_sentences(text: str) -> list[str]:
    if not text:
        return []
    text = text.strip()
    if not text:
        return []
    parts = _SENTENCE_SPLIT_RE.split(text)
    return [p.strip() for p in parts if p.strip()]


def first_sentence(text: str) -> str:
    sentences = split_sentences(text)
    return sentences[0] if sentences else ""


def human_range(lower: int | None, upper: int | None) -> str:
    """Format an (lower, upper) range like Meta shows it, e.g. '10K - 49K'."""

    def fmt(n: int) -> str:
        if n >= 1_000_000:
            return f"{n / 1_000_000:.1f}M".replace(".0M", "M")
        if n >= 1_000:
            return f"{n / 1_000:.1f}K".replace(".0K", "K")
        return str(n)

    if lower is None and upper is None:
        return "onbekend"
    if lower is not None and upper is not None:
        return f"{fmt(lower)} - {fmt(upper)}"
    val = lower if lower is not None else upper
    return f"~{fmt(val)}"


def midpoint(lower: int | None, upper: int | None) -> float | None:
    if lower is None and upper is None:
        return None
    if lower is not None and upper is not None:
        return (lower + upper) / 2
    return float(lower if lower is not None else upper)
