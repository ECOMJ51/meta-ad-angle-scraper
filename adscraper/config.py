"""Central configuration and paths for the ad scraper."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

REPO_ROOT = Path(__file__).resolve().parent.parent

# Raw, resumable scrape state. Never committed to git.
CACHE_DIR = REPO_ROOT / "cache"

# Final per-competitor deliverables (folders, txt files, creatives, index).
OUTPUT_DIR = REPO_ROOT / "output"

# --- Anthropic (angle discovery/classification, step 4 only) ---
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY")
ANTHROPIC_MODEL = "claude-sonnet-4-6"

# --- Meta Ad Library scraping ---
# The Ad Library website's "All countries" filter maps to country="ALL" on
# the internal GraphQL endpoint. meta-ads-collector's high-level API
# validates country as a 2-letter code, so we call the low-level client
# directly with "ALL" (see adscraper/client.py).
COUNTRY_ALL = "ALL"
TYPEAHEAD_COUNTRY = "US"  # only used to resolve a page name -> page ID

PAGE_SIZE = 30  # ads per GraphQL page (library's practical max)

# Optional: cookies from a logged-in facebook.com browser session, copied as
# the raw "k=v; k2=v2" string (e.g. the -b '...' value from a "Copy as
# cURL" DevTools export). The bulk search/reach report works fine without
# this (Meta serves the Ad Library publicly), but the single-ad "ad
# details" query used by enrich-reach/debug-ad-detail appears to require an
# authenticated session -- without this, that query returns an error.
# NEVER commit a real value for this; keep it in your local .env only.
FB_LOGIN_COOKIE = os.environ.get("FB_LOGIN_COOKIE") or None

# Rate-limit / retry behaviour for the resumable crawl (step 1 & 2).
RATE_LIMIT_BASE_DELAY = 30.0  # seconds, first backoff step
RATE_LIMIT_MAX_DELAY = 600.0  # seconds, cap per wait (10 min)
RATE_LIMIT_MAX_ATTEMPTS = 12  # per page, before giving up and saving state

# Perceptual-hash threshold (Hamming distance) below which two creatives
# are considered "the same image" for duplicate detection (step 3).
IMAGE_HASH_DUPLICATE_THRESHOLD = 6

# Text similarity ratio (difflib) above which two ad bodies are considered
# "practically the same copy" for hookvariant detection (step 3).
HOOKVARIANT_TEXT_SIMILARITY = 0.85

DEFAULT_TOP_N = 60
