"""Shared logic to decide "reach" for an ad and to rank ads by it.

Meta only publishes an actual reach/impression range for political & issue
ads, and an "estimated audience size" for ads covered by the EU's DSA
transparency rules. Regular commercial ads outside those categories often
carry none of these fields. To stay useful for any advertiser, we compute
one "effective reach" number per ad by falling back through whatever the
API did give us, and we always record which source was used so reports
never silently claim a number Meta didn't actually publish.
"""

from __future__ import annotations

from typing import Any

from adscraper.utils import human_range, midpoint

REACH_SOURCE_REACH = "reach"
REACH_SOURCE_AUDIENCE = "estimated_audience_size"
REACH_SOURCE_IMPRESSIONS = "impressions"
REACH_SOURCE_NONE = "none"


def effective_reach(ad: dict[str, Any]) -> tuple[float | None, str, str]:
    """Return (sort_value, source, display_string) for an ad dict.

    ad dict is the JSON produced by meta_ads_collector's Ad.to_dict().
    """
    reach = ad.get("reach")
    if reach and (reach.get("lower_bound") is not None or reach.get("upper_bound") is not None):
        val = midpoint(reach.get("lower_bound"), reach.get("upper_bound"))
        return val, REACH_SOURCE_REACH, human_range(reach.get("lower_bound"), reach.get("upper_bound"))

    aud = ad.get("estimated_audience_size")
    if aud and (aud.get("lower_bound") is not None or aud.get("upper_bound") is not None):
        val = midpoint(aud.get("lower_bound"), aud.get("upper_bound"))
        return val, REACH_SOURCE_AUDIENCE, human_range(aud.get("lower_bound"), aud.get("upper_bound"))

    imp = ad.get("impressions")
    if imp and (imp.get("lower_bound") is not None or imp.get("upper_bound") is not None):
        val = midpoint(imp.get("lower_bound"), imp.get("upper_bound"))
        return val, REACH_SOURCE_IMPRESSIONS, human_range(imp.get("lower_bound"), imp.get("upper_bound"))

    return None, REACH_SOURCE_NONE, "onbekend"


def rank_ads(ads: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sort ads by effective reach, descending. Ads without any reach data
    sort last, ordered by start date (newest first) as a stable tiebreaker.
    """

    def sort_key(ad: dict[str, Any]):
        val, _source, _display = effective_reach(ad)
        has_value = val is not None
        start = ad.get("delivery_start_time") or ""
        return (has_value, val if has_value else 0.0, start)

    return sorted(ads, key=sort_key, reverse=True)
