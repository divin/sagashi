"""Uruky image-search provider adapter."""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import parse_qs, unquote, urlsplit

import httpx

from sagashi.providers import SearchPage, SearchResult

# Uruky's language (`l`) and country (`c`) filters want uppercase codes.
# Safe search (`s`) is 0/1, defaulting to 1 server-side.


@dataclass
class ImageResult:
    """Single image-search result.

    ``image_url`` and ``thumbnail_url`` are the *original* image URLs —
    Uruky serves them through its own ``/image-proxy`` paths, which embed
    the incognito token. Those paths must never reach a browser, so the
    adapter decodes ``src`` out of them and the frontend streams images
    through Sagashi's own proxy route instead.
    """

    image_url: str
    thumbnail_url: str
    source_url: str
    title: str
    width: int | None = None
    height: int | None = None
    credit: str | None = None
    provider: str | None = None


def decode_proxy_url(value: str) -> str:
    """Decode a Uruky ``/image-proxy`` path back to the original image URL.

    Uruky's proxy paths look like
    ``/image-proxy?src=<urlencoded-url>&i=<incognito-token>``. The ``src``
    parameter is returned; anything that is not such a path (e.g. an
    absolute image URL) is returned unchanged.
    """
    parts = urlsplit(value)
    if "image-proxy" not in parts.path:
        return value
    params = parse_qs(parts.query)
    src_values = params.get("src")
    if not src_values:
        return value
    return unquote(src_values[0])


class UrukyImagePage(SearchPage):
    """One page of Uruky image results plus the response's metadata."""


class UrukyImageProvider:
    """Uruky image-search provider adapter."""

    def __init__(
        self,
        token: str,
        *,
        slop_filter: str = "label",
        malicious_filter: str = "highlight",
    ) -> None:
        self._token = token
        self._base_url = "https://uruky.com/image-search"
        # Same rationale as the web adapter: explicit sr/mr so results
        # don't depend on account defaults.
        self._slop_filter = slop_filter
        self._malicious_filter = malicious_filter

    async def search(
        self,
        query: str,
        language: str | None = None,
        country: str | None = None,
        safe_search: bool = False,
        page: int = 1,
    ) -> list[ImageResult]:
        """Search images via Uruky's /image-search JSON API."""
        return (
            await self.search_page(
                query,
                language=language,
                country=country,
                safe_search=safe_search,
                page=page,
            )
        ).results

    async def search_page(
        self,
        query: str,
        language: str | None = None,
        country: str | None = None,
        safe_search: bool = False,
        page: int = 1,
    ) -> UrukyImagePage:
        """Search images via Uruky, returning results plus metadata."""
        params: dict[str, str] = {
            "q": query,
            "f": "json",
            "i": self._token,
            "l": language.upper() if language else "",
            "c": country.upper() if country else "",
            "s": "1" if safe_search else "0",
            "p": str(page),
        }
        # Uruky treats an empty l/c as absent.
        params = {key: value for key, value in params.items() if value}
        params["mr"] = self._malicious_filter
        params["sr"] = self._slop_filter

        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
            resp = await client.get(self._base_url, params=params)
            resp.raise_for_status()
            try:
                data = resp.json()
            except ValueError:
                return UrukyImagePage(results=[])

        results: list[ImageResult] = []
        for item in data.get("results", []):
            width = item.get("width")
            height = item.get("height")
            credit = item.get("credit")
            provider_name = item.get("provider")
            results.append(
                ImageResult(
                    image_url=decode_proxy_url(str(item.get("imageUrl", ""))),
                    thumbnail_url=decode_proxy_url(str(item.get("thumbnailUrl", ""))),
                    source_url=str(item.get("sourceUrl", "")),
                    title=str(item.get("title", "")),
                    width=width if isinstance(width, int) else None,
                    height=height if isinstance(height, int) else None,
                    credit=credit if isinstance(credit, str) else None,
                    provider=provider_name if isinstance(provider_name, str) else None,
                )
            )

        total_results = data.get("totalResults")
        page_count = data.get("pageCount")
        elapsed_ms = data.get("elapsedMs")
        response_page = data.get("page")
        return UrukyImagePage(
            results=results,
            total_results=total_results if isinstance(total_results, int) else None,
            page=response_page if isinstance(response_page, int) else None,
            page_count=page_count if isinstance(page_count, int) else None,
            elapsed_ms=elapsed_ms if isinstance(elapsed_ms, int) else None,
        )


# Re-exported so callers can treat both adapters uniformly.
__all__ = [
    "ImageResult",
    "SearchResult",
    "UrukyImagePage",
    "UrukyImageProvider",
    "decode_proxy_url",
]
