"""Tests for the Sagashi browser frontend backend pieces.

Covers the deterministic domain-affinity boost, the Uruky image-search
provider adapter, rerank integration with URLs, and the JSON API helpers
backing the browser frontend's REST routes.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from pytest_httpx import HTTPXMock

from sagashi.config import Config
from sagashi.domain_boost import domain_labels, domain_matches
from sagashi.frontend_routes import (
    frontend_directory,
    image_search_json,
    web_search_json,
)
from sagashi.providers import SearchResult
from sagashi.providers.uruky import UrukyProvider
from sagashi.providers.uruky_images import UrukyImageProvider
from sagashi.rerank import rerank_results


class TestDomainLabels:
    """Tests for extracting matchable labels from result URLs."""

    def test_plain_domain(self) -> None:
        """The registrable label is extracted, the TLD dropped."""
        assert domain_labels("https://tagesschau.de/inland") == {"tagesschau"}

    def test_www_prefix_stripped(self) -> None:
        """www. and m. prefixes do not create extra labels."""
        assert domain_labels("https://www.tagesschau.de/x") == {"tagesschau"}
        assert domain_labels("https://m.tagesschau.de/x") == {"tagesschau"}

    def test_multi_label_domain_keeps_all(self) -> None:
        """Second-level labels stay available as match candidates."""
        assert domain_labels("https://news.bbc.co.uk/story") == {"news", "bbc", "co"}

    def test_invalid_url_is_empty(self) -> None:
        """An unparseable URL yields no labels instead of crashing."""
        assert domain_labels("not a url") == set()


class TestDomainMatches:
    """Tests for the query-vs-domain affinity check."""

    def test_exact_token_match(self) -> None:
        """A query token equal to the domain label matches."""
        assert domain_matches("tagesschau live", "https://www.tagesschau.de/x")

    def test_case_insensitive(self) -> None:
        """Matching ignores case on both sides."""
        assert domain_matches("TAGESSCHAU", "https://www.tagesschau.de/x")

    def test_substring_is_not_enough(self) -> None:
        """Only whole-token equality matches, not substrings."""
        assert not domain_matches("tag", "https://www.tagesschau.de/x")

    def test_no_match(self) -> None:
        """An unrelated query does not match."""
        assert not domain_matches("ard Brennan", "https://www.tagesschau.de/x")

    def test_tld_is_never_a_match(self) -> None:
        """A bare TLD label ('de') must not match a query token."""
        assert not domain_matches("de", "https://example.de/x")


class TestRerankWithDomainBoost:
    """Tests for rerank_results ordering with url_of provided."""

    @pytest.mark.asyncio
    async def test_domain_match_floats_to_top(self, httpx_mock: HTTPXMock) -> None:
        """A domain match outranks even better-scoring non-matches."""
        httpx_mock.add_response(
            url="http://reranker.test/v1/rerank",
            json={
                "results": [
                    {"index": 0, "relevance_score": 10.0},
                    {"index": 1, "relevance_score": 1.0},
                ]
            },
        )
        results = [
            SearchResult(url="https://example.de/a", title="Tagesschau", snippet=""),
            SearchResult(url="https://www.tagesschau.de/b", title="Other", snippet=""),
        ]
        ranked = await rerank_results(
            "tagesschau",
            results,
            title_of=lambda r: r.title,
            body_of=lambda r: r.snippet,
            reranker_url="http://reranker.test/v1/rerank",
            reranker_token=None,
            url_of=lambda r: r.url,
        )
        assert ranked[0].url == "https://www.tagesschau.de/b"

    @pytest.mark.asyncio
    async def test_no_url_of_keeps_plain_ordering(self, httpx_mock: HTTPXMock) -> None:
        """Without url_of, ordering is purely reranker-score based."""
        httpx_mock.add_response(
            url="http://reranker.test/v1/rerank",
            json={
                "results": [
                    {"index": 0, "relevance_score": 10.0},
                    {"index": 1, "relevance_score": 1.0},
                ]
            },
        )
        results = [
            SearchResult(url="https://example.de/a", title="Tagesschau", snippet=""),
            SearchResult(url="https://www.tagesschau.de/b", title="Other", snippet=""),
        ]
        ranked = await rerank_results(
            "tagesschau",
            results,
            title_of=lambda r: r.title,
            body_of=lambda r: r.snippet,
            reranker_url="http://reranker.test/v1/rerank",
            reranker_token=None,
        )
        assert ranked[0].url == "https://example.de/a"


def _config(frontend_dir: str | None) -> Config:
    """Build a minimal frontend-only Config."""
    return Config(
        search_provider="uruky",
        uruky_token=None,
        reddit_client_id=None,
        reddit_client_secret=None,
        reddit_user_agent=None,
        fetch_max_chars=40000,
        mcp_auth_token=None,
        reranker_url=None,
        reranker_token=None,
        supadata_api_key=None,
        frontend_dir=frontend_dir,
        frontend_pages=2,
        frontend_default_language=None,
        frontend_default_country=None,
        frontend_default_safe_search=False,
        uruky_slop_filter="label",
        uruky_malicious_filter="label",
    )


class TestFrontendDirectory:
    """Tests for resolving the built frontend's directory."""

    def test_explicit_env_path_wins(self) -> None:
        """FRONTEND_DIR overrides everything, even when it does not exist."""
        assert frontend_directory(_config("/custom/frontend/public")) == Path(
            "/custom/frontend/public"
        )

    def test_repo_default_when_present(self, tmp_path, monkeypatch) -> None:
        """Without FRONTEND_DIR, an existing repo frontend/public is used."""
        import sagashi.frontend_routes as frontend_module

        build_dir = tmp_path / "frontend" / "public"
        build_dir.mkdir(parents=True)
        monkeypatch.setattr(frontend_module, "_REPO_ROOT", tmp_path)
        assert frontend_directory(_config(None)) == build_dir

    def test_missing_directory_means_no_frontend(self, tmp_path, monkeypatch) -> None:
        """Without FRONTEND_DIR and without repo frontend/public: None."""
        import sagashi.frontend_routes as frontend_module

        monkeypatch.setattr(frontend_module, "_REPO_ROOT", tmp_path)
        assert frontend_directory(_config(None)) is None


class TestSlopAndMaliciousFilterConfig:
    """Tests for the explicit AI-slop / malicious-domain filter params.

    Uruky's API defaults behaved as "remove" for AI-slop results (unlike
    the web UI), hiding e.g. huggingface.co entirely. Sagashi therefore
    sends sr/mr explicitly so results don't depend on account defaults.
    """

    def _config(self, slop: str, malicious: str) -> Config:
        """Build a config with the given filter modes."""
        return Config(
            search_provider="uruky",
            uruky_token="test-token",
            reddit_client_id=None,
            reddit_client_secret=None,
            reddit_user_agent=None,
            fetch_max_chars=40000,
            mcp_auth_token=None,
            reranker_url=None,
            reranker_token=None,
            supadata_api_key=None,
            frontend_dir=None,
            frontend_pages=5,
            frontend_default_language=None,
            frontend_default_country=None,
            frontend_default_safe_search=False,
            uruky_slop_filter=slop,
            uruky_malicious_filter=malicious,
        )

    def test_invalid_slop_mode_rejected(self) -> None:
        """An unknown AI-slop filter mode fails config validation."""
        from sagashi.config import ConfigError

        with pytest.raises(ConfigError, match="URUKY_AI_SLOP_FILTER"):
            self._config("delete", "highlight").validate()

    def test_malicious_label_is_invalid(self) -> None:
        """mr has no "label" value (Bruno, 2026-12-09) — reject it."""
        from sagashi.config import ConfigError

        with pytest.raises(ConfigError, match="URUKY_MALICIOUS_FILTER"):
            self._config("label", "label").validate()

    @pytest.mark.asyncio
    async def test_provider_sends_configured_modes(self, httpx_mock: HTTPXMock) -> None:
        """The provider forwards the configured sr/mr modes."""
        httpx_mock.add_response(
            url="https://uruky.com/search?q=t&f=json&i=test-token&mr=show&sr=show",
            json={"results": []},
        )
        provider = UrukyProvider(
            token="test-token", slop_filter="show", malicious_filter="show"
        )
        assert await provider.search("t") == []


class TestUrukyImageProvider:
    """Tests for the Uruky image-search provider adapter."""

    @pytest.mark.asyncio
    async def test_parses_fields_and_decodes_proxy_urls(
        self, httpx_mock: HTTPXMock
    ) -> None:
        """Proxy paths are decoded to the original image URLs; token dropped."""
        httpx_mock.add_response(
            url="https://uruky.com/image-search?q=cats&f=json&i=test-token&s=0&p=1&mr=highlight&sr=label",
            json={
                "results": [
                    {
                        "imageUrl": (
                            "/image-proxy?src=https%3A%2F%2Fimg.example.com%2Fcat.jpg"
                            "&i=secret-token"
                        ),
                        "thumbnailUrl": (
                            "/image-proxy?src=https%3A%2F%2Fthumb.example.com%2Ft.jpg"
                            "&i=secret-token"
                        ),
                        "sourceUrl": "https://example.com/page",
                        "title": "A cat",
                        "width": 800,
                        "height": 600,
                        "credit": "Example",
                        "provider": "serper",
                    }
                ]
            },
        )
        provider = UrukyImageProvider(token="test-token")
        results = await provider.search("cats")

        assert len(results) == 1
        result = results[0]
        assert result.image_url == "https://img.example.com/cat.jpg"
        assert result.thumbnail_url == "https://thumb.example.com/t.jpg"
        assert result.source_url == "https://example.com/page"
        assert result.title == "A cat"
        assert result.width == 800
        assert result.height == 600
        assert result.credit == "Example"
        assert result.provider == "serper"

    @pytest.mark.asyncio
    async def test_filter_params_forwarded(self, httpx_mock: HTTPXMock) -> None:
        """Language, country and safe-search map to Uruky's l/c/s params."""
        httpx_mock.add_response(
            url=(
                "https://uruky.com/image-search?q=test&f=json&i=test-token"
                "&l=DE&c=DE&s=0&p=1&mr=highlight&sr=label"
            ),
            json={"results": []},
        )
        provider = UrukyImageProvider(token="test-token")
        results = await provider.search(
            "test", language="de", country="de", safe_search=False
        )
        assert results == []

    @pytest.mark.asyncio
    async def test_page_param_forwarded(self, httpx_mock: HTTPXMock) -> None:
        """Page numbers map to Uruky's p parameter."""
        httpx_mock.add_response(
            url="https://uruky.com/image-search?q=test&f=json&i=test-token&s=0&p=2&mr=highlight&sr=label",
            json={"results": []},
        )
        provider = UrukyImageProvider(token="test-token")
        results = await provider.search("test", page=2)
        assert results == []

    @pytest.mark.asyncio
    async def test_empty_and_malformed(self, httpx_mock: HTTPXMock) -> None:
        """Empty results and malformed JSON both yield an empty list."""
        httpx_mock.add_response(
            url="https://uruky.com/image-search?q=a&f=json&i=test-token&s=0&p=1&mr=highlight&sr=label",
            json={"results": []},
        )
        provider = UrukyImageProvider(token="test-token")
        assert await provider.search("a") == []

        httpx_mock.add_response(
            url="https://uruky.com/image-search?q=b&f=json&i=test-token&s=0&p=1&mr=highlight&sr=label",
            text="not json",
        )
        assert await provider.search("b") == []


class TestWebSearchJson:
    """Tests for the /api/search JSON helper."""

    @pytest.mark.asyncio
    async def test_returns_results_and_meta(self, httpx_mock: HTTPXMock) -> None:
        """Results, reranked meta stats and providers reach the payload."""
        httpx_mock.add_response(
            url="https://uruky.com/search?q=test&f=json&i=test-token&s=0&p=1&mr=highlight&sr=label",
            json={
                "results": [
                    {
                        "url": "https://www.tagesschau.de",
                        "title": "Tagesschau",
                        "description": "Nachrichten",
                        "providers": ["SpecStream", "EUSP"],
                    }
                ],
                "totalResults": 20,
                "page": 1,
                "pageCount": 2,
                "elapsedMs": 740,
            },
        )
        payload = await web_search_json(
            provider=UrukyProvider(token="test-token"),
            query="test",
            language=None,
            country=None,
            safe_search=False,
            pages=1,
        )
        assert payload["results"][0]["url"] == "https://www.tagesschau.de"
        assert payload["meta"]["totalResults"] == 20
        assert payload["meta"]["elapsedMs"] == 740
        assert payload["meta"]["providers"] == ["EUSP", "SpecStream"]

    @pytest.mark.asyncio
    async def test_multi_page_gathered(self, httpx_mock: HTTPXMock) -> None:
        """pages=2 fetches p=1 and p=2 and concatenates the results."""
        httpx_mock.add_response(
            url="https://uruky.com/search?q=test&f=json&i=test-token&s=0&p=1&mr=highlight&sr=label",
            json={
                "results": [
                    {
                        "url": "https://a.example",
                        "title": "A",
                        "description": "",
                        "providers": ["Serper"],
                    }
                ],
                "totalResults": 20,
                "page": 1,
                "pageCount": 2,
                "elapsedMs": 700,
            },
        )
        httpx_mock.add_response(
            url="https://uruky.com/search?q=test&f=json&i=test-token&s=0&p=2&mr=highlight&sr=label",
            json={
                "results": [
                    {
                        "url": "https://b.example",
                        "title": "B",
                        "description": "",
                        "providers": ["Mojeek"],
                    }
                ],
                "totalResults": 20,
                "page": 2,
                "pageCount": 2,
                "elapsedMs": 800,
            },
        )
        payload = await web_search_json(
            provider=UrukyProvider(token="test-token"),
            query="test",
            language=None,
            country=None,
            safe_search=False,
            pages=2,
        )
        assert [r["url"] for r in payload["results"]] == [
            "https://a.example",
            "https://b.example",
        ]
        assert payload["meta"]["providers"] == ["Mojeek", "Serper"]

    @pytest.mark.asyncio
    async def test_filters_forwarded(self, httpx_mock: HTTPXMock) -> None:
        """Language, country and safe-search params reach Uruky."""
        httpx_mock.add_response(
            url=(
                "https://uruky.com/search?q=test&f=json&i=test-token&l=DE&c=DE&s=1&p=1&mr=highlight&sr=label"
            ),
            json={"results": [], "elapsedMs": 10},
        )
        payload = await web_search_json(
            provider=UrukyProvider(token="test-token"),
            query="test",
            language="de",
            country="de",
            safe_search=True,
            pages=1,
        )
        assert payload["results"] == []


class TestImageSearchJson:
    """Tests for the /api/image-search JSON helper."""

    @pytest.mark.asyncio
    async def test_results_go_through_image_proxy(self, httpx_mock: HTTPXMock) -> None:
        """Image URLs point at Sagashi's proxy, not at Uruky or the origin."""
        httpx_mock.add_response(
            url="https://uruky.com/image-search?q=cats&f=json&i=test-token&s=0&p=1&mr=highlight&sr=label",
            json={
                "results": [
                    {
                        "imageUrl": (
                            "/image-proxy?src=https%3A%2F%2Fimg.example.com%2Fcat.jpg"
                            "&i=secret-token"
                        ),
                        "thumbnailUrl": (
                            "/image-proxy?src=https%3A%2F%2Fthumb.example.com%2Ft.jpg"
                            "&i=secret-token"
                        ),
                        "sourceUrl": "https://example.com/page",
                        "title": "A cat",
                        "width": 800,
                        "height": 600,
                        "credit": "Example",
                        "provider": "serper",
                    }
                ],
                "totalResults": 1,
                "elapsedMs": 500,
            },
        )
        payload = await image_search_json(
            image_provider=UrukyImageProvider(token="test-token"),
            query="cats",
            language=None,
            country=None,
            safe_search=False,
            proxy_prefix="/api/image-proxy",
        )
        first = payload["results"][0]
        assert first["image_url"].startswith("/api/image-proxy?url=")
        assert "secret-token" not in first["image_url"]
        assert "secret-token" not in first["thumbnail_url"]
        assert first["source_url"] == "https://example.com/page"
        assert payload["meta"]["elapsedMs"] == 500
