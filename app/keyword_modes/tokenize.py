"""Chinese tokenization shared by the layered keyword modes.

Jieba is the segmenter when it is installed. The current environment does not
ship it, so the fallback keeps short phrases and overlapping bigrams. Both
modes call this module, so a query and its index use the same tokens.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Iterable


_CHUNK_RE = re.compile(r"[\u4e00-\u9fff]+|[A-Za-z0-9]+")
_TOKEN_RE = re.compile(r"[\u4e00-\u9fffA-Za-z0-9.+%-]+")
_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?%?")
_SPACE_RE = re.compile(r"\s+")

STOPWORDS = frozenset(
    {
        "怎么",
        "如何",
        "怎样",
        "什么",
        "什么是",
        "哪些",
        "哪个",
        "请问",
        "一下",
        "能不能",
        "是否",
        "可以",
        "这个",
        "那个",
    }
)

Cutter = Callable[[str], Iterable[str]]
_cutter: Cutter | None = None


def bigram_tokens(text: str) -> list[str]:
    """Segment without a dictionary: keep short chunks and their bigrams."""

    tokens: list[str] = []
    for chunk in _CHUNK_RE.findall(text):
        if len(chunk) < 2:
            continue
        if chunk.isascii() or len(chunk) <= 6:
            tokens.append(chunk)
        if not chunk.isascii() and len(chunk) > 2:
            tokens.extend(chunk[index : index + 2] for index in range(len(chunk) - 1))
    return tokens


def _jieba_cut(text: str) -> list[str]:
    import jieba

    jieba.setLogLevel(logging.ERROR)
    return list(jieba.cut(text, cut_all=False))


def default_cut(text: str) -> list[str]:
    global _cutter
    if _cutter is None:
        try:
            import jieba  # noqa: F401
        except ImportError:
            _cutter = bigram_tokens
        else:
            _cutter = _jieba_cut
    return list(_cutter(text))


def active_cutter() -> Cutter:
    """Return the segmenter the modes will use, resolving it once."""

    default_cut("")
    return _cutter or bigram_tokens


def active_cutter_name() -> str:
    """Name the active segmenter so an index build can report what it used."""

    return "jieba" if active_cutter() is _jieba_cut else "bigram"


def content_tokens(text: str, *, cut: Cutter | None = None) -> list[str]:
    """Return indexable tokens. Single characters and question words are omitted."""

    if not text or not text.strip():
        return []
    tokens: list[str] = []
    for piece in (cut or default_cut)(text):
        token = piece.strip().lower()
        if not token or token in STOPWORDS or len(token) < 2 or _NUMBER_RE.fullmatch(token):
            continue
        if _TOKEN_RE.fullmatch(token):
            tokens.append(token)
    return tokens


def unique_tokens(tokens: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for token in tokens:
        if token in seen:
            continue
        seen.add(token)
        ordered.append(token)
    return ordered


def locator_token(locator: str | None) -> str | None:
    """Keep a clause locator whole, including the full-width parentheses."""

    if not locator:
        return None
    compact = _SPACE_RE.sub("", locator).strip().lower()
    if len(compact) < 2:
        return None
    return compact
