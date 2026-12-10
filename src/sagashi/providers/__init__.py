"""Search provider protocol and adapter seam."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass
class SearchResult:
    """Single search result."""

    url: str
    title: str
    snippet: str
    date: str | None = None


@dataclass
class SearchPage[T]:
    """One page of search results plus the provider's response metadata.

    Optional fields carry whatever the provider reports (Uruky: total
    count, page position, elapsed time); adapters for simpler providers
    leave them unset. Generic over the result type so image adapters can
    carry :class:`ImageResult` items.
    """

    results: list[T]
    total_results: int | None = None
    page: int | None = None
    page_count: int | None = None
    elapsed_ms: int | None = None


__all__ = ["SearchPage", "SearchProvider", "SearchResult"]


class SearchProvider(Protocol):
    """Protocol for search provider adapters."""

    async def search(
        self,
        query: str,
        recency: str | None = None,
        language: str | None = None,
    ) -> list[SearchResult]:
        """Search the web and return results."""
        ...
