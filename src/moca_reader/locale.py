"""Choosing by language: package spec §5.4 (RFC 4647 §3.4 Lookup, with MOCA's two additions)."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any, TypeVar

from ._js import utf16_key

T = TypeVar("T")

MAX_LOCALE_ENTRIES = 16
"""Package spec §5.4: a priority list keeps at most this many entries."""
MAX_LOCALE_TAG = 35
"""Package spec §5.4: a longer entry is dropped (RFC 5646 §4.4.1 suggests 35 characters)."""

_SCRIPT = re.compile(r"[a-z]{4}\Z")


def _js_length(text: str) -> int:
    """``text.length`` in JavaScript: UTF-16 code units."""
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def trimmed_locales(locale: Any) -> tuple[list[str], int]:
    """A request for a locale as a priority list, and how many entries were dropped (for S014).

    One tag is the list of that tag, a list keeps its string entries in order, and anything else (an empty list
    included) is no request. Package spec §5.4: an entry longer than 35 characters is dropped, and only the first 16
    entries are kept.
    """
    every = [locale] if isinstance(locale, str) else list(locale) if isinstance(locale, (list, tuple)) else []
    strings = [x for x in every if isinstance(x, str) and x != ""]
    fitting = [x for x in strings if _js_length(x) <= MAX_LOCALE_TAG]
    kept = fitting[:MAX_LOCALE_ENTRIES]
    return kept, len(strings) - len(kept)


def locale_list(locale: Any) -> list[str]:
    """Package spec §5.4: the priority list a request stands for (see :func:`trimmed_locales`)."""
    return trimmed_locales(locale)[0]


def _script_of(tag: str) -> str | None:
    """The script subtag of a tag (its second subtag when it is four letters), lower-cased, or None."""
    parts = tag.lower().split("-")
    return parts[1] if len(parts) > 1 and _SCRIPT.match(parts[1]) else None


def _truncations(range_: str) -> list[str]:
    """The range, then each RFC 4647 §3.4 truncation of it: a trailing single-character subtag goes with the one
    after it."""
    out: list[str] = []
    parts = range_.lower().split("-")
    while parts:
        out.append("-".join(parts))
        parts.pop()
        if len(parts) > 1 and len(parts[-1]) == 1:
            parts.pop()
    return out


def lookup(candidates: Sequence[tuple[Any, T]], locale: Any) -> T | None:
    """Package spec §5.4: for each entry of the priority list, and each truncation of it, the candidate whose tag
    equals it, else the lowest candidate whose tag starts with it and ``-`` (MOCA's addition to RFC 4647 Lookup; when
    the entry names a script, a candidate that names another script is not such a match). Candidates are
    ``(tag, value)``; one with no tag is never matched."""
    tagged = [(tag.lower(), value) for tag, value in candidates if isinstance(tag, str) and tag != ""]
    for range_ in locale_list(locale):
        script = _script_of(range_)
        for prefix in _truncations(range_):
            exact = next((c for c in tagged if c[0] == prefix), None)
            if exact is not None:
                return exact[1]
            longer = [
                c
                for c in tagged
                if c[0].startswith(f"{prefix}-")
                and (script is None or _script_of(c[0]) is None or _script_of(c[0]) == script)
            ]
            if longer:
                # The lowest tag, in code-unit order; the first of equal tags.
                return min(enumerate(longer), key=lambda ic: (utf16_key(ic[1][0]), ic[0]))[1][1]
    return None


def locale_matches(tag: Any, locale: Any) -> bool:
    """Whether a language tag matches a request: the lookup over that one tag selects it."""
    return lookup([(tag, True)], locale) is True


def representation_tag(node: Any, rep: Any) -> str | None:
    """A representation's tag: a translation's own, or, for the default representation, the node's language."""
    if rep.locale is not None:
        return str(rep.locale)
    language = getattr(node, "language", None)
    return language if isinstance(language, str) else None
