"""JSON API routes backing the Sagashi browser frontend.

The browser never talks to Uruky directly: the frontend JS calls these
routes and Sagashi forwards to Uruky server-side, so the incognito token
never reaches a browser. Image traffic is streamed through
``/api/image-proxy`` for the same reason (Uruky's image URLs embed the
token in its proxy paths).
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

import httpx
from fastmcp import FastMCP
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response

from sagashi.config import Config
from sagashi.providers.uruky import UrukyProvider
from sagashi.providers.uruky_images import UrukyImageProvider
from sagashi.rerank import RerankerClientError, rerank_results

# Upper bound for pages fetched per /api/search call: keeps each request
# within Uruky's rate limits (15/min, 120/hour) even under rapid clicking.
MAX_PAGES = 5

# Query params forwarded from /search into the web tab.
_FORWARDED_PARAMS = ("q", "language", "country", "safe")

# Repo root derived from this file: src/sagashi/frontend_routes.py.
_REPO_ROOT = Path(__file__).resolve().parents[2]


def frontend_directory(config: Config) -> Path | None:
    """Resolve the directory of the built Zola frontend, or None.

    ``FRONTEND_DIR`` wins when set. Otherwise the repo-relative
    ``frontend/public`` (the Zola build output) is used when it exists, so
    a plain ``uv run sagashi`` serves the frontend with zero configuration.
    A missing directory means "no frontend": the MCP server runs as before
    and unknown paths 404.
    """
    if config.frontend_dir:
        return Path(config.frontend_dir)
    default = _REPO_ROOT / "frontend" / "public"
    return default if default.is_dir() else None


@dataclass
class _SearchParams:
    """Validated parameters shared by the web and image JSON routes."""

    query: str
    language: str | None
    country: str | None
    safe_search: bool


def _parse_search_params(
    request: Request, config: Config
) -> _SearchParams | JSONResponse:
    """Read and validate the common query parameters, or return a 400.

    Missing params fall back to the configured chip defaults; a present
    ``safe`` value maps anything but ``0``/``false``/empty to enabled.
    """
    query = request.query_params.get("q", "").strip()
    if not query:
        return JSONResponse({"error": "Missing required parameter: q"}, status_code=400)

    language = request.query_params.get("language") or config.frontend_default_language
    country = request.query_params.get("country") or config.frontend_default_country
    safe_raw = request.query_params.get("safe")
    if safe_raw is None:
        safe_search = config.frontend_default_safe_search
    else:
        safe_search = safe_raw not in ("0", "false", "")
    return _SearchParams(
        query=query, language=language, country=country, safe_search=safe_search
    )


async def web_search_json(
    provider: UrukyProvider,
    query: str,
    language: str | None,
    country: str | None,
    safe_search: bool,
    pages: int,
    *,
    reranker_url: str | None = None,
    reranker_token: str | None = None,
) -> dict[str, Any]:
    """Fetch ``pages`` pages of web results, rerank them, build the payload.

    Pages are fetched concurrently (one Uruky request per page) and the
    combined result list is reranked with the domain boost active, so
    ``tagesschau`` pulls ``tagesschau.de`` to the top. The meta block
    carries Uruky's stats for the "Found N results in Xs" row.

    Raises:
        httpx.HTTPError: Propagated from the provider on Uruky failures.
        RerankerClientError: Propagated when the reranker endpoint fails.
    """
    page_numbers = range(1, min(pages, MAX_PAGES) + 1)
    page_responses = await asyncio.gather(
        *(
            provider.search_page(
                query,
                language=language,
                country=country,
                safe_search=safe_search,
                page=page,
            )
            for page in page_numbers
        )
    )
    results = [result for page in page_responses for result in page.results]

    ranked = await rerank_results(
        query,
        results,
        title_of=lambda r: r.title,
        body_of=lambda r: r.snippet,
        reranker_url=reranker_url,
        reranker_token=reranker_token,
        url_of=(lambda r: r.url) if results else None,
    )

    elapsed_values = [
        page.elapsed_ms for page in page_responses if page.elapsed_ms is not None
    ]
    providers_used: list[str] = []
    for page in page_responses:
        for name in page.providers_used:
            if name not in providers_used:
                providers_used.append(name)
    first_page = page_responses[0] if page_responses else None
    return {
        "query": query,
        "results": [
            {
                "title": result.title,
                "url": result.url,
                "snippet": result.snippet,
                "date": result.date,
            }
            for result in ranked
        ],
        "meta": {
            "totalResults": first_page.total_results if first_page else None,
            "pageCount": first_page.page_count if first_page else None,
            "elapsedMs": max(elapsed_values) if elapsed_values else None,
            "providers": sorted(providers_used),
        },
    }


async def image_search_json(
    image_provider: UrukyImageProvider,
    query: str,
    language: str | None,
    country: str | None,
    safe_search: bool,
    *,
    proxy_prefix: str = "/api/image-proxy",
) -> dict[str, Any]:
    """Fetch image results and rewrite image URLs through Sagashi's proxy.

    Uruky returns proxy paths embedding the incognito token; the adapter
    decodes the original URLs and this helper re-encodes them as Sagashi
    proxy URLs, so no token ever reaches the browser.
    """
    page = await image_provider.search_page(
        query,
        language=language,
        country=country,
        safe_search=safe_search,
    )
    return {
        "query": query,
        "results": [
            {
                "image_url": f"{proxy_prefix}?url={quote(result.image_url)}",
                "thumbnail_url": f"{proxy_prefix}?url={quote(result.thumbnail_url)}",
                "source_url": result.source_url,
                "title": result.title,
                "width": result.width,
                "height": result.height,
                "credit": result.credit,
                "provider": result.provider,
            }
            for result in page.results
        ],
        "meta": {
            "totalResults": page.total_results,
            "pageCount": page.page_count,
            "elapsedMs": page.elapsed_ms,
        },
    }


def register_frontend_routes(
    mcp: FastMCP,
    config: Config,
    search_provider: UrukyProvider,
    image_provider: UrukyImageProvider,
) -> None:
    """Register the frontend JSON routes on the MCP server's HTTP app."""

    @mcp.custom_route("/api/search", methods=["GET"])
    async def api_search(request: Request) -> Response:
        params = _parse_search_params(request, config)
        if isinstance(params, JSONResponse):
            return params
        pages_raw = request.query_params.get("pages")
        try:
            pages = max(1, int(pages_raw)) if pages_raw else config.frontend_pages
        except ValueError:
            return JSONResponse({"error": "pages must be an integer"}, status_code=400)
        try:
            payload = await web_search_json(
                provider=search_provider,
                query=params.query,
                language=params.language,
                country=params.country,
                safe_search=params.safe_search,
                pages=pages,
                reranker_url=config.reranker_url,
                reranker_token=config.reranker_token,
            )
        except (httpx.HTTPError, RerankerClientError) as error:
            return JSONResponse({"error": str(error)}, status_code=502)
        return JSONResponse(payload)

    @mcp.custom_route("/api/image-search", methods=["GET"])
    async def api_image_search(request: Request) -> Response:
        params = _parse_search_params(request, config)
        if isinstance(params, JSONResponse):
            return params
        try:
            payload = await image_search_json(
                image_provider=image_provider,
                query=params.query,
                language=params.language,
                country=params.country,
                safe_search=params.safe_search,
            )
        except httpx.HTTPError as error:
            return JSONResponse({"error": str(error)}, status_code=502)
        return JSONResponse(payload)

    @mcp.custom_route("/api/image-proxy", methods=["GET"])
    async def api_image_proxy(request: Request) -> Response:
        url = request.query_params.get("url", "")
        if not url.startswith(("http://", "https://")):
            return JSONResponse({"error": "Invalid url"}, status_code=400)
        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
            try:
                upstream = await client.get(url)
            except httpx.HTTPError as error:
                return JSONResponse({"error": str(error)}, status_code=502)
        content_type = upstream.headers.get("content-type", "")
        if not content_type.startswith("image/"):
            return JSONResponse(
                {"error": f"Not an image (content-type: {content_type})"},
                status_code=502,
            )
        return Response(content=upstream.content, media_type=content_type)

    @mcp.custom_route("/search", methods=["GET"])
    async def search_redirect(request: Request) -> Response:
        """Redirect address-bar searches into the web tab.

        Filter params are preserved so browser default-search traffic keeps
        the configured chips.
        """
        forwarded = {
            name: value
            for name in _FORWARDED_PARAMS
            if (value := request.query_params.get(name))
        }
        return RedirectResponse(f"/web/?{urlencode(forwarded)}", status_code=302)

    @mcp.custom_route("/opensearch.xml", methods=["GET"])
    async def opensearch(request: Request) -> Response:
        """OpenSearch description so Sagashi can be a browser search engine."""
        base = str(request.base_url).rstrip("/")
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<OpenSearchDescription xmlns="http://a9.com/-/spec/opensearch/1.1/">\n'
            "  <ShortName>Sagashi</ShortName>\n"
            "  <Description>Sagashi — reranked web search</Description>\n"
            '  <Url type="text/html" '
            f'template="{base}/search?q={{searchTerms}}"/>\n'
            "</OpenSearchDescription>\n"
        )
        return Response(content=xml, media_type="application/opensearchdescription+xml")
