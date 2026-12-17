"""Place search: Photon (komoot) with Nominatim as fallback. Both are free, no key."""
from __future__ import annotations

import hashlib
import re

from django.conf import settings
from django.core.cache import cache

from .http import UpstreamError, get_json

LATLON_RE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")


def _photon(q: str, limit: int) -> list[dict]:
    data = get_json("geocoding", settings.PHOTON_URL, params={"q": q, "limit": limit, "lang": "en"}, timeout=10)
    out = []
    for f in data.get("features", []):
        p = f.get("properties", {})
        lon, lat = f["geometry"]["coordinates"]
        parts = [p.get("name"), p.get("city") if p.get("city") != p.get("name") else None,
                 p.get("state"), p.get("countrycode", "").upper() or p.get("country")]
        label = ", ".join(x for x in parts if x)
        out.append({"label": label or q, "lat": float(lat), "lon": float(lon)})
    return out


def _nominatim(q: str, limit: int) -> list[dict]:
    data = get_json("geocoding", settings.NOMINATIM_URL,
                    params={"q": q, "format": "jsonv2", "limit": limit}, timeout=10)
    return [{"label": d["display_name"], "lat": float(d["lat"]), "lon": float(d["lon"])} for d in data]


def search(q: str, limit: int = 6) -> list[dict]:
    q = q.strip()
    m = LATLON_RE.match(q)
    if m:
        lat, lon = float(m.group(1)), float(m.group(2))
        return [{"label": f"{lat:.4f}, {lon:.4f}", "lat": lat, "lon": lon}]
    key = "geo:" + hashlib.sha1(f"{q.lower()}:{limit}".encode()).hexdigest()
    hit = cache.get(key)
    if hit is not None:
        return hit
    try:
        results = _photon(q, limit)
    except UpstreamError:
        results = []
    if not results:
        results = _nominatim(q, limit)
    # De-duplicate identical labels (Photon often returns the same city twice).
    seen, unique = set(), []
    for r in results:
        if r["label"] not in seen:
            seen.add(r["label"])
            unique.append(r)
    cache.set(key, unique, timeout=86400)
    return unique
