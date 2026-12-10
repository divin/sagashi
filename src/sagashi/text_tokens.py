"""Shared tokenization for lexical scoring and the domain boost.

One tokenizer, two consumers: the lexical reranker and the deterministic
domain-affinity boost. Keeping it here avoids a circular import between
those two modules and guarantees both normalize text the same way.
"""

from __future__ import annotations

import re

_TOKEN_RE = re.compile(r"[a-z0-9]+")

# Contiguous CJK runs: hiragana, katakana (incl. halfwidth), CJK ideographs
# (incl. Extension A and compatibility). Matched as substring terms because
# CJK text is not whitespace-segmented.
_CJK_RE = re.compile(
    r"[\u3040-\u30ff\u31f0-\u31ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff66-\uff9f]+"
)

# Common Japanese particles and punctuation, stripped from run edges so
# e.g. "日本の" still matches documents containing only "日本".
_CJK_PARTICLES = "のはをにでとがもへやかね・、。"


def tokenize(text: str) -> set[str]:
    """Lowercase, split on non-alphanumerics, drop single characters.

    Applies light plural stemming (strip trailing "s"). Both query and
    document tokens pass through the same normalization, so matching is
    symmetric (e.g. "keyboards" matches the query "keyboard").
    """
    tokens = {t for t in _TOKEN_RE.findall(text.lower()) if len(t) > 1}
    return {t[:-1] if len(t) > 3 and t.endswith("s") else t for t in tokens}


def cjk_terms(text: str) -> list[str]:
    """Extract CJK substring terms from text.

    Contiguous CJK runs with edge particles stripped; empty runs dropped.
    """
    terms = []
    for run in _CJK_RE.findall(text):
        stripped = run.strip(_CJK_PARTICLES)
        if stripped:
            terms.append(stripped)
    return terms


__all__ = ["cjk_terms", "tokenize"]
