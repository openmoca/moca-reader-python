"""What a package can return to a search: package spec §7.4 ("Choosing") and Reader contract §9.2 step 5.4, §9.4.

A slot chooses only among editions the search can return, so it never leaves a reader who could see one of its
editions with none. Whether a package can return anything depends on steps 5.1 to 5.3 of the gate (and the terms
gate, with a request), applied to each of its files. A package's file summary holds what those steps read, each
distinct combination once, so a library search and a store search (from the package state) decide alike.
"""

from __future__ import annotations

import contextlib
import math
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Any
from weakref import WeakKeyDictionary

from ._js import stringify, timestamp, utf16_key
from .audience import audience_allowed

if TYPE_CHECKING:
    from .reader import PackageResult

_summaries: WeakKeyDictionary[Any, list[dict[str, Any]]] = WeakKeyDictionary()


def file_summary(result: PackageResult) -> list[dict[str, Any]]:
    """Contract §9.4: the distinct combinations of what steps 5.2 and 5.3 read over every file of a package:
    ``status``, ``validFrom`` and ``validUntil`` (the window the file ends up with) and ``audience`` (or
    ``audienceInvalid``); with ``path`` too when the package's terms have node-level entries, so the terms gate can be
    applied to it. Ordered."""
    from .citation import citation_for
    from .reader import terms_source_of

    with contextlib.suppress(KeyError, TypeError):
        return _summaries[result]
    source = terms_source_of(result)
    terms = source.get("terms") if isinstance(source, dict) else None
    by_path = isinstance(terms, dict) and "nodes" in terms
    seen: dict[str, dict[str, Any]] = {}
    for node in result.nodes:
        for rep in node.representations:
            record = citation_for(result, node, rep)
            trust = record["trust"]
            entry: dict[str, Any] = {"status": trust["status"]}
            if trust.get("validFrom"):
                entry["validFrom"] = trust["validFrom"]
            if trust.get("validUntil"):
                entry["validUntil"] = trust["validUntil"]
            if "audience" in record:
                entry["audience"] = record["audience"]
            if record.get("audienceInvalid"):
                entry["audienceInvalid"] = True
            if by_path:
                entry["path"] = node.path
            seen.setdefault(stringify(entry), entry)
    out = [seen[k] for k in sorted(seen, key=utf16_key)]
    with contextlib.suppress(TypeError):  # a result that cannot be weakly referenced is not cached
        _summaries[result] = out
    return out


def _instant(value: Any) -> float:
    return timestamp(value) if isinstance(value, str) else math.nan


def file_kept(
    file: Any,
    now: datetime,
    superseded: bool,
    include_all: bool,
    audiences: Sequence[str] | None,
    allow_unlabelled: bool,
) -> bool:
    """Contract §9.2 steps 5.2 and 5.3 for one entry of a file summary or one file a state lists: whether the default
    retrieval policy (unless the host opted in) and the audience set keep it now. ``superseded`` is the package's."""
    if not isinstance(file, dict):
        return False
    if not include_all:
        t = now.timestamp() * 1000
        start, until = _instant(file.get("validFrom")), _instant(file.get("validUntil"))
        in_force = (math.isnan(start) or t >= start) and (math.isnan(until) or t < until)
        if not in_force or superseded or file.get("status") == "deprecated":
            return False
    label = file.get("audience")
    return audience_allowed(
        label if isinstance(label, str) else None, file.get("audienceInvalid") is True, audiences, allow_unlabelled
    )


def summary_passes(
    files: Any,
    now: datetime,
    superseded: bool,
    include_all: bool,
    audiences: Sequence[str] | None = None,
    allow_unlabelled: bool = False,
    terms: Callable[[str | None], bool] | None = None,
) -> bool:
    """Whether any file of a summary passes steps 5.2 and 5.3 and, when ``terms`` is given, the terms gate (a function
    of the entry's ``path``, or None for the package level)."""
    if not isinstance(files, list):
        return True
    return any(
        file_kept(f, now, superseded, include_all, audiences, allow_unlabelled)
        and (terms is None or terms(f.get("path") if isinstance(f.get("path"), str) else None))
        for f in files
    )


def package_in_force(valid_from: Any, valid_until: Any, now: datetime) -> bool:
    """Package spec §4.4: whether a package's own window holds now (a bound that does not parse is ignored)."""
    t = now.timestamp() * 1000
    start, until = _instant(valid_from), _instant(valid_until)
    if not math.isnan(start) and not math.isnan(until) and until <= start:
        return True
    return (math.isnan(start) or t >= start) and (math.isnan(until) or t < until)
