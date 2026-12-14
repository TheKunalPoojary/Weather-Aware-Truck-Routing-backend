"""Place search for the origin/destination inputs.

Uses Photon (OpenStreetMap data, no key). Results are cached per query.
"""

import httpx
from django.conf import settings
from django.core.cache import cache

from .errors import ExternalServiceError

RESULT_LIMIT = 6
CACHE_SECONDS = 24 * 3600


def _label(props: dict) -> str:
    parts = [props.get("name"), props.get("city"), props.get("state"), props.get("countrycode")]
    seen: list[str] = []
    for part in parts:
        if part and part not in seen:
            seen.append(part)
    return ", ".join(seen)


async def autosuggest(client: httpx.AsyncClient, query: str) -> list[dict]:
    query = query.strip()
    cache_key = f"geo:{query.lower()}"
    if (hit := await cache.aget(cache_key)) is not None:
        return hit

    try:
        response = await client.get(
            settings.PHOTON_URL, params={"q": query, "limit": RESULT_LIMIT, "lang": "en"}
        )
    except httpx.HTTPError as exc:
        raise ExternalServiceError("Photon", f"request failed: {exc}") from exc
    if response.status_code >= 400:
        raise ExternalServiceError("Photon", f"HTTP {response.status_code}")

    results = []
    seen_labels = set()
    for feature in response.json().get("features", []):
        label = _label(feature["properties"])
        if label in seen_labels:
            continue  # OSM often has several objects for one place (city, boundary, node)
        seen_labels.add(label)
        lon, lat = feature["geometry"]["coordinates"]
        results.append({"label": label, "lat": lat, "lon": lon})

    await cache.aset(cache_key, results, timeout=CACHE_SECONDS)
    return results
