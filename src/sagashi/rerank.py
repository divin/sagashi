"""Reranking of search results.

Two strategies behind one helper:

- **Endpoint rerank** (when ``RERANKER_URL`` is configured): documents are
  scored by a llama-server ``/v1/rerank`` cross-encoder against the search
  query. Raw logits are only used for ordering, never exposed.
- **Lexical rerank** (fallback, no dependencies, no models): pure-Python
  term-overlap scoring; query terms are matched against each result's title
  and body, with title matches weighted higher. ASCII terms match as whole
  tokens; CJK (Japanese/Chinese) terms match as substrings, so unsegmented
  CJK queries still rank correctly.

Both sort by score descending; ties keep their original (provider) order
thanks to Python's stable sort.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from sagashi.domain_boost import domain_matches
from sagashi.reranker_client import RerankerClient, RerankerClientError
from sagashi.text_tokens import cjk_terms as _cjk_terms
from sagashi.text_tokens import tokenize as _tokenize


def lexical_score(query: str, title: str, body: str) -> float:
    """Score how well a result matches a query.

    ASCII query tokens score 2.0 if they appear as whole tokens in the title,
    1.0 if they appear anywhere in the body. CJK query terms score 2.0 if they
    appear as substrings of the title, 1.0 if of the body. The total is
    normalized to [0.0, 1.0].
    """
    q = _tokenize(query)
    cjk = _cjk_terms(query)
    total = 2.0 * (len(q) + len(cjk))
    if total == 0:
        return 0.0
    title_tokens = _tokenize(title)
    body_tokens = _tokenize(body) | title_tokens
    score = sum(
        2.0 if t in title_tokens else 1.0 if t in body_tokens else 0.0 for t in q
    )
    score += sum(2.0 if t in title else 1.0 if t in body else 0.0 for t in cjk)
    return score / total


def rerank[T](
    query: str,
    results: Sequence[T],
    title_of: Callable[[T], str],
    body_of: Callable[[T], str],
) -> list[T]:
    """Return results sorted by lexical relevance to the query.

    Stable: results with equal scores keep their original order, so a
    provider's own ranking is preserved among lexical ties.
    """
    return sorted(
        results,
        key=lambda r: lexical_score(query, title_of(r), body_of(r)),
        reverse=True,
    )


def _order_with_domain_boost[T](
    query: str,
    results: Sequence[T],
    scores: Sequence[float],
    url_of: Callable[[T], str],
) -> list[T]:
    """Order results with the deterministic domain boost layered on top.

    Primary key: domain match (a query token equal to a domain label) before
    non-match. Secondary key: reranker/lexical score descending. Ties keep
    provider order via the stable sort.
    """
    boosted = [domain_matches(query, url_of(r)) for r in results]
    order = sorted(range(len(results)), key=lambda i: (not boosted[i], -scores[i]))
    return [results[i] for i in order]


async def rerank_results[T](
    query: str,
    results: Sequence[T],
    title_of: Callable[[T], str],
    body_of: Callable[[T], str],
    *,
    reranker_url: str | None,
    reranker_token: str | None = None,
    url_of: Callable[[T], str] | None = None,
) -> list[T]:
    """Return results ranked against the query, endpoint rerank when available.

    With ``reranker_url`` set, each result's title and body are sent as one
    document to the ``/v1/rerank`` endpoint and results are ordered by
    relevance score descending (ties keep provider order via stable sort).
    Without it, falls back to :func:`rerank` (lexical scoring).

    With ``url_of`` also provided, the deterministic domain boost is layered
    on top in both strategies: results whose domain matches a query token
    are pulled above all non-matching results (see :mod:`sagashi.domain_boost`).

    Raises:
        RerankerClientError: On transport failure or a malformed/incomplete
            rerank response (propagated — a reranker outage is never silently
            swallowed into a degraded ranking).
    """
    if reranker_url is None:
        scores = [lexical_score(query, title_of(r), body_of(r)) for r in results]
    else:
        documents = [f"{title_of(r)}\n\n{body_of(r)}" for r in results]
        client = RerankerClient(reranker_url, reranker_token)
        scored = await client.rerank(query, documents)
        score_map = {result.index: result.score for result in scored}
        scores = [score_map[i] for i in range(len(results))]

    if url_of is None:
        order = sorted(range(len(results)), key=lambda i: -scores[i])
        return [results[i] for i in order]
    return _order_with_domain_boost(query, results, scores, url_of)


__all__ = ["RerankerClientError", "lexical_score", "rerank", "rerank_results"]
