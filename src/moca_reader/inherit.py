"""What a translation takes from its default file: package spec §5.4.

A translation that does not write ``moca.audience``, ``moca.concepts``, OKF ``status``, OKF ``stale_after``,
``moca.valid_from``, ``moca.valid_until`` or ``moca.contested_by`` has its default representation's value for each, on
its own. A key the translation writes is its own, even when its value is invalid. Every rule that reads one of these
keys goes through :func:`inherited` (or :func:`source_of`), so they all find the default file the same way.
"""

from __future__ import annotations

from typing import Any

# OKF keys at the top level of the front matter; every other inherited key is under ``moca``.
_TOP_LEVEL = frozenset({"status", "stale_after"})


def default_representation(node: Any) -> Any:
    """The node's default-language representation, or None for an orphan translation (C009)."""
    return next((r for r in getattr(node, "representations", None) or [] if r.locale is None), None)


def _writes(fm: Any, key: str) -> bool:
    """Whether a frontmatter writes a key: ``status`` and ``stale_after`` at the top level, any other under ``moca``."""
    if key in _TOP_LEVEL:
        return isinstance(fm, dict) and key in fm
    moca = fm.get("moca") if isinstance(fm, dict) else None
    return isinstance(moca, dict) and key in moca


def _value_in(fm: Any, key: str) -> Any:
    if key in _TOP_LEVEL:
        return fm.get(key) if isinstance(fm, dict) else None
    moca = fm.get("moca") if isinstance(fm, dict) else None
    return moca.get(key) if isinstance(moca, dict) else None


def source_of(node: Any, rep: Any, key: str) -> Any:
    """The representation whose value of ``key`` applies to ``rep``: its own when it writes the key, else, for a
    translation, its default representation's (package spec §5.4)."""
    if rep.locale is None or _writes(rep.frontmatter, key):
        return rep
    found = default_representation(node)
    return found if found is not None else rep


def inherited(node: Any, rep: Any, key: str) -> Any:
    """The value of ``key`` that applies to ``rep`` (package spec §5.4)."""
    return _value_in(source_of(node, rep, key).frontmatter, key)
