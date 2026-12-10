"""Deterministic domain-affinity boost for search results.

Layered on top of reranking: when a query token equals a label of the
result's domain name (minus TLD and ``www.``/``m.`` prefixes), the result is
pulled above all non-matching results regardless of its reranker score.

This makes e.g. the query ``tagesschau`` rank ``tagesschau.de`` first even
when the cross-encoder prefers a news article merely *mentioning*
Tagesschau. The reranker still orders results *within* each group.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from sagashi.text_tokens import tokenize

# Hostname prefixes that carry no site identity.
_STRIP_PREFIXES = ("www.", "m.")


def domain_labels(url: str) -> set[str]:
    """Return the matchable hostname labels of a URL.

    Lowercased, ``www.``/``m.`` prefixes stripped, split on ``.``. The last
    label (the TLD, e.g. ``de``) is dropped so a query token never matches
    the TLD alone. An unparseable URL yields an empty set.
    """
    try:
        hostname = urlsplit(url).hostname
    except ValueError:
        return set()
    if not hostname:
        return set()
    hostname = hostname.lower()
    for prefix in _STRIP_PREFIXES:
        hostname = hostname.removeprefix(prefix)
    labels = hostname.split(".")
    if len(labels) > 1:
        labels = labels[:-1]  # drop the TLD
    return {label for label in labels if label}


def domain_matches(query: str, url: str) -> bool:
    """Return True when a query token equals one of the URL's domain labels.

    Query tokens go through the same normalization as lexical reranking
    (lowercase, split on non-alphanumerics, light plural stemming), so
    matching is whole-token and case-insensitive: ``tagesschau`` matches
    ``www.tagesschau.de``, ``tag`` does not, and ``de`` never matches a TLD.
    """
    if not query or not url:
        return False
    labels = domain_labels(url)
    return any(token in labels for token in tokenize(query))


__all__ = ["domain_labels", "domain_matches"]
