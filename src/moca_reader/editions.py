"""Edition groups: package spec §7.4 and Reader contract §9.2 step 5.4, §10.

A slot is a concept in a composite package's own structure.ttl with schema:workExample values, each the id of one of
the composite's own members (an edition), and at most one moca:defaultEdition.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

from ._js import js_sorted, utf16_key
from .locale import lookup

if TYPE_CHECKING:
    from .diagnostics import Diagnostics
    from .structure import StructureGraph

SCHEMA_WORK_EXAMPLE = "https://schema.org/workExample"
MOCA_DEFAULT_EDITION = "https://w3id.org/moca/ns#defaultEdition"

Slot = dict[str, Any]  # {"iri", "editions", "default"?}


def owns_slot(own_id: Any, iri: Any) -> bool:
    """Package spec §7.4, "A slot": a slot belongs to the composite that declares it, so its IRI is in the composite's
    own namespace: its ``id`` followed by ``#`` or ``/``."""
    return (
        isinstance(own_id, str)
        and own_id != ""
        and isinstance(iri, str)
        and (iri.startswith(f"{own_id}#") or iri.startswith(f"{own_id}/"))
    )


def read_slots(
    graph: StructureGraph, member_ids: Sequence[str], diagnostics: Diagnostics, file: str, own_id: str | None
) -> list[Slot]:
    """The valid slots of a composite's own structure, ordered by IRI, with O006 for each ignored statement.
    ``member_ids`` are the ids in the manifest's own ``members``; a slot outside ``own_id``'s namespace is not read."""
    members = set(member_ids)
    slots: dict[str, Slot] = {}
    foreign: set[str] = set()
    for s in js_sorted(graph.edges["workExample"]):
        if not owns_slot(own_id, s):
            foreign.add(s)
            diagnostics.add(
                "O006_EDITION_GROUP_INVALID",
                f"{s} is not in this package's own namespace ({own_id}# or {own_id}/), so it is not read as a slot",
                file,
            )
            continue
        editions: list[str] = []
        for e in graph.out("workExample", s):
            if e["iri"] in members:
                editions.append(e["iri"])
            else:
                diagnostics.add(
                    "O006_EDITION_GROUP_INVALID",
                    f"{s} has schema:workExample {e['iri']}, which is not the id of one of this package's members; "
                    "it is ignored",
                    file,
                )
        if editions:
            slots[s] = {"iri": s, "editions": editions}
    for s in js_sorted(graph.edges["defaultEdition"]):
        if s in foreign:
            continue
        named = [e["iri"] for e in graph.out("defaultEdition", s)]
        slot = slots.get(s)
        if len(named) > 1:
            diagnostics.add(
                "O006_EDITION_GROUP_INVALID", f"{s} names {len(named)} default editions; none is used", file
            )
            continue
        if slot is None or named[0] not in slot["editions"]:
            diagnostics.add(
                "O006_EDITION_GROUP_INVALID",
                f"{s} has moca:defaultEdition {named[0]}, which is not one of its editions; it is ignored",
                file,
            )
            continue
        slot["default"] = named[0]
    return list(slots.values())


def choose_edition(
    slot: Mapping[str, Any], available: Mapping[str, Mapping[str, Any]], locale: Any, composite_language: Any = None
) -> str | None:
    """Package spec §7.4, "Choosing": the edition a slot chooses for a locale, among the editions that can be chosen
    (``available``: edition id -> what is known of it, ``language`` and ``locales``). Each edition is tagged with its
    manifest ``language`` and each of its ``locales``. With no match: the default edition; else the edition the
    composite's own language finds by the same lookup; else the lowest id."""
    ids = js_sorted(i for i in slot.get("editions") or [] if i in available)
    if not ids:
        return None
    tagged: list[tuple[Any, str]] = []
    for i in ids:
        e = available[i]
        locales = e.get("locales")
        for tag in [e.get("language"), *(locales if isinstance(locales, list) else [])]:
            if isinstance(tag, str) and tag != "":
                tagged.append((tag, i))
    by_language = lookup(tagged, locale)
    if by_language is not None:
        return by_language
    default = slot.get("default")
    if isinstance(default, str) and default in available:
        return default
    by_composite = (
        lookup(tagged, composite_language) if isinstance(composite_language, str) and composite_language != "" else None
    )
    return by_composite if by_composite is not None else ids[0]


_DIGITS = re.compile(r"[0-9]+\Z")


def _num(x: str, y: str) -> int:
    """Two numeric identifiers compared as numbers, by length then digits, so no size overflows."""
    if len(x) != len(y):
        return len(x) - len(y)
    return -1 if utf16_key(x) < utf16_key(y) else 1 if utf16_key(x) > utf16_key(y) else 0


def _sign(n: int) -> int:
    return (n > 0) - (n < 0)


def compare_semver(a: Any, b: Any) -> int:
    """SemVer 2.0.0 precedence (§11) of two versions as package spec §4.3 writes them; build metadata is ignored."""

    def split(v: Any) -> tuple[list[str], list[str] | None]:
        core, *pre = str(v).split("+")[0].split("-")
        return core.split("."), "-".join(pre).split(".") if pre else None

    x_core, x_pre = split(a)
    y_core, y_pre = split(b)
    for i in range(3):
        c = _num(x_core[i] if i < len(x_core) else "0", y_core[i] if i < len(y_core) else "0")
        if c != 0:
            return _sign(c)
    if x_pre is None or y_pre is None:
        return -1 if x_pre is not None else 1 if y_pre is not None else 0
    for i in range(max(len(x_pre), len(y_pre))):
        if i >= len(x_pre):
            return -1
        if i >= len(y_pre):
            return 1
        xp, yp = x_pre[i], y_pre[i]
        xn, yn = bool(_DIGITS.match(xp)), bool(_DIGITS.match(yp))
        if xn and yn:
            c = _num(xp, yp)
        elif xn:
            c = -1
        elif yn:
            c = 1
        else:
            c = -1 if utf16_key(xp) < utf16_key(yp) else 1 if utf16_key(xp) > utf16_key(yp) else 0
        if c != 0:
            return _sign(c)
    return 0
