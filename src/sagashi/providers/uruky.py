"""Uruky search provider adapter."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import override

import httpx

from sagashi.providers import SearchPage, SearchProvider, SearchResult

# Uruky's `w` parameter takes single-letter codes (d/w/m/y), a YYYY-MM-DD
# date, or "a" for anytime — not the spelled-out values exposed by the tool.
_RECENCY_CODES = {"day": "d", "week": "w", "month": "m", "year": "y"}


@dataclass
class UrukySearchPage(SearchPage):
    """One page of Uruky web results plus the response's metadata.

    ``providers_used`` aggregates the per-result ``providers`` lists into a
    single de-duplicated, order-preserving list ("Providers used: …").
    """

    providers_used: list[str] = field(default_factory=list)


class UrukyProvider(SearchProvider):
    """Uruky search provider adapter."""

    def __init__(
        self,
        token: str,
        *,
        slop_filter: str = "label",
        malicious_filter: str = "highlight",
    ) -> None:
        self._token = token
        self._base_url = "https://uruky.com/search"
        # Sent explicitly on every request so result sets don't depend on
        # account defaults — the API's implicit AI-slop behavior removed
        # results (e.g. huggingface.co) that the web UI only highlights.
        self._slop_filter = slop_filter
        self._malicious_filter = malicious_filter

    @override
    async def search(
        self,
        query: str,
        recency: str | None = None,
        language: str | None = None,
        country: str | None = None,
        safe_search: bool | None = None,
        page: int | None = None,
    ) -> list[SearchResult]:
        """Search via Uruky."""
        return (
            await self.search_page(
                query,
                recency=recency,
                language=language,
                country=country,
                safe_search=safe_search,
                page=page,
            )
        ).results

    async def search_page(
        self,
        query: str,
        recency: str | None = None,
        language: str | None = None,
        country: str | None = None,
        safe_search: bool | None = None,
        page: int | None = None,
    ) -> UrukySearchPage:
        """Search via Uruky, returning results plus the response metadata.

        Beyond the protocol's recency/language, this page-level call also
        supports Uruky's country (`c`), safe-search (`s`) and page (`p`)
        parameters. ``None`` omits the parameter entirely, preserving the
        MCP tool's original request shape.
        """
        params: dict[str, str] = {"q": query, "f": "json", "i": self._token}
        if recency:
            code = _RECENCY_CODES.get(recency, recency)
            params["w"] = code
        if language:
            params["l"] = language.upper()
        if country:
            params["c"] = country.upper()
        if safe_search is not None:
            params["s"] = "1" if safe_search else "0"
        if page is not None:
            params["p"] = str(page)
        params["mr"] = self._malicious_filter
        params["sr"] = self._slop_filter

        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
            resp = await client.get(self._base_url, params=params)
            resp.raise_for_status()
            try:
                data = resp.json()
            except ValueError:
                return UrukySearchPage(results=[])

        results: list[SearchResult] = []
        providers_used: list[str] = []
        for item in data.get("results", []):
            results.append(
                SearchResult(
                    url=str(item.get("url", "")),
                    title=str(item.get("title", "")),
                    snippet=str(item.get("description", "")),
                    date=item.get("date")
                    if isinstance(item.get("date"), str)
                    else None,
                )
            )
            item_providers = item.get("providers")
            if isinstance(item_providers, list):
                for name in item_providers:
                    if isinstance(name, str) and name not in providers_used:
                        providers_used.append(name)

        total_results = data.get("totalResults")
        page_count = data.get("pageCount")
        elapsed_ms = data.get("elapsedMs")
        response_page = data.get("page")
        return UrukySearchPage(
            results=results,
            total_results=total_results if isinstance(total_results, int) else None,
            page=response_page if isinstance(response_page, int) else None,
            page_count=page_count if isinstance(page_count, int) else None,
            elapsed_ms=elapsed_ms if isinstance(elapsed_ms, int) else None,
            providers_used=providers_used,
        )
