"""Structure operations (Reader contract §10): lookups over the merged structure of every loaded package plus the
host's overlays. They are facts, so every Reader answers them identically; each result says which layer stated it."""

from __future__ import annotations

from functools import cmp_to_key
from typing import TYPE_CHECKING, Any

from ._js import js_sorted, js_string, utf16_key
from .availability import file_summary, package_in_force, summary_passes
from .citation import CitationRecord, citation_for, passes_default_policy, pick_representation
from .composition import CompositionIndex, composition_of
from .editions import choose_edition, compare_semver
from .structure import Fact, StructureGraph, preferred

if TYPE_CHECKING:
    from collections.abc import Iterator

    from .library import Library, LoadedPackage
    from .reader import PackageResult


class StructureIndex:
    """``packages`` are the loaded packages whose structure is merged: every one, or, under a terms request, those
    not closed for it (contract §10, "Under a terms request")."""

    def __init__(
        self,
        library: Library,
        overlay_facts: list[Fact] | None = None,
        packages: list[LoadedPackage] | None = None,
    ) -> None:
        self.library = library
        self.packages = library.packages if packages is None else packages
        facts = [f for p in self.packages if p.result.structure is not None for f in p.result.structure.facts]
        self.graph = StructureGraph([*facts, *(overlay_facts or [])])

    def _item(self, iri: str, at: dict[str, Any]) -> dict[str, Any]:
        c = self.graph.concepts.get(iri)
        label = preferred(c.labels) if c else None
        item: dict[str, Any] = {"iri": iri}
        if label is not None:
            item["label"] = label
        item["layer"] = at["layer"]
        return item

    def concept(self, iri: str) -> dict[str, Any] | None:
        """A concept, or None when no layer declares it."""
        c = self.graph.concepts.get(iri)
        if c is None or not c.declared:
            return None
        label, definition = preferred(c.labels), preferred(c.definitions)
        out: dict[str, Any] = {"iri": iri}
        if label is not None:
            out["label"] = label
        out["labels"] = dict(c.labels)
        out["altLabels"] = {lang: list(values) for lang, values in c.alt_labels.items()}
        if definition is not None:
            out["definition"] = definition
        out.update(
            {
                "deprecated": c.deprecated,
                "replacedBy": [e["iri"] for e in self.graph.in_("replaces", iri)],
                "replaces": [e["iri"] for e in self.graph.out("replaces", iri)],
                "layer": c.declared["layer"],
            }
        )
        return out

    def requires(self, iri: str, transitive: bool = False) -> list[dict[str, Any]]:
        """What ``iri`` requires. Transitively, in dependency order: every concept after what it requires; ties by IRI."""
        if not transitive:
            return [self._item(e["iri"], e) for e in self.graph.out("requires", iri)]
        # Depth first and iterative, so a long chain cannot exhaust the recursion limit:
        # each concept is emitted after the concepts it requires.
        out: list[dict[str, Any]] = []
        done = {iri}
        frames: list[tuple[dict[str, Any] | None, Iterator[dict[str, Any]]]] = [
            (None, iter(self.graph.out("requires", iri)))
        ]
        while frames:
            edge, pending = frames[-1]
            e = next(pending, None)
            if e is None:
                frames.pop()
                if edge is not None:
                    out.append(self._item(edge["iri"], edge))
                continue
            if e["iri"] in done:
                continue
            done.add(e["iri"])
            frames.append((e, iter(self.graph.out("requires", e["iri"]))))
        return out

    def required_by(self, iri: str) -> list[dict[str, Any]]:
        return [self._item(e["iri"], e) for e in self.graph.in_("requires", iri)]

    def parts(self, iri: str) -> list[dict[str, Any]]:
        return [self._item(e["iri"], e) for e in self.graph.out("hasPart", iri)]

    def narrower(self, iri: str, transitive: bool = False) -> list[dict[str, Any]]:
        """Narrower concepts; transitively, breadth first (by depth, then IRI)."""
        out: list[dict[str, Any]] = []
        seen = {iri}
        level = [iri]
        while level:
            nxt: list[dict[str, Any]] = []
            for n in level:
                for e in self.graph.in_("broader", n):
                    if e["iri"] in seen:
                        continue
                    seen.add(e["iri"])
                    nxt.append(self._item(e["iri"], e))
            nxt.sort(key=lambda x: utf16_key(x["iri"]))
            out.extend(nxt)
            if not transitive:
                break
            level = [x["iri"] for x in nxt]
        return out

    def broader(self, iri: str) -> list[dict[str, Any]]:
        return [self._item(e["iri"], e) for e in self.graph.out("broader", iri)]

    def related(self, iri: str) -> list[dict[str, Any]]:
        """Related concepts, in both directions."""
        seen: dict[str, dict[str, Any]] = {}
        for e in [*self.graph.out("related", iri), *self.graph.in_("related", iri)]:
            seen.setdefault(e["iri"], e)
        return [self._item(e["iri"], e) for e in js_sorted(seen.values(), key=lambda e: e["iri"])]

    def sequence(self, iri: str) -> list[dict[str, Any]] | None:
        """The members of an ordered collection, in order, or None."""
        c = self.graph.collections.get(iri)
        if c is None:
            return None
        return [self._item(m, c) for m in c["members"]]

    def _slot(self, iri: str) -> dict[str, Any] | None:
        """Package spec §7.4, "Display": the composite that answers for the slot ``iri``, with its editions. Only a
        composite whose ``id`` the IRI starts with declares it; of several loaded versions, the one in force and not
        superseded, then the highest version, then the lowest digest."""
        index = self.library.relation_index()
        now = self.library.clock()

        def live(r: PackageResult) -> bool:
            key = f"{js_string(r.manifest.get('id'))}@{js_string(r.manifest.get('version'))}"
            return package_in_force(r.manifest.get("validFrom"), r.manifest.get("validUntil"), now) and not index[
                0
            ].get(key)

        declaring = [
            p.result
            for p in self.packages
            if p.result.structure is not None and any(sl["iri"] == iri for sl in p.result.structure.slots)
        ]
        if not declaring:
            return None

        def order(a: PackageResult, b: PackageResult) -> int:
            by_live = int(live(b)) - int(live(a))
            if by_live:
                return by_live
            by_version = compare_semver(b.manifest.get("version"), a.manifest.get("version"))
            if by_version:
                return by_version
            da, db = utf16_key(a.digest or ""), utf16_key(b.digest or "")
            return -1 if da < db else 1 if da > db else 0

        result = sorted(declaring, key=cmp_to_key(order))[0]
        assert result.structure is not None
        slot = next(sl for sl in result.structure.slots if sl["iri"] == iri)
        available: dict[str, dict[str, Any]] = {}
        for m in result.members:
            child = m.result
            if m.status != "resolved" or child is None or not child.valid:
                continue
            cid = child.manifest.get("id")
            if cid not in slot["editions"] or cid in available:
                continue
            language = child.manifest.get("language")
            locales = child.manifest.get("locales")
            available[cid] = {
                "language": language if isinstance(language, str) and language != "" else None,
                "locales": [x for x in locales if isinstance(x, str)] if isinstance(locales, list) else [],
                "result": child,
            }
        language = result.manifest.get("language")
        return {
            "slot": slot,
            "available": available,
            "index": index,
            "now": now,
            "language": language if isinstance(language, str) else None,
        }

    def editions(self, iri: str) -> list[dict[str, Any]]:
        """Contract §10: the editions of a slot that can be chosen, ordered by id."""
        found = self._slot(iri)
        if found is None:
            return []
        slot, available = found["slot"], found["available"]
        out: list[dict[str, Any]] = []
        for eid in js_sorted(available):
            e = available[eid]
            manifest = e["result"].manifest
            item: dict[str, Any] = {"id": eid, "version": manifest.get("version")}
            if e["language"]:
                item["language"] = e["language"]
            if isinstance(manifest.get("title"), str):
                item["title"] = manifest["title"]
            item["default"] = slot.get("default") == eid
            out.append(item)
        return out

    def choose_edition(self, iri: str, locale: Any = None) -> str | None:
        """Contract §10: the id of the edition a search with this locale keeps, or None."""
        found = self._slot(iri)
        if found is None:
            return None
        # Package spec §7.4, "Choosing": as a search with no audience set, only editions with a record that passes the
        # default retrieval policy.
        index, now = found["index"], found["now"]
        loaded = {p.result.digest for p in self.library.packages}

        def returns(r: PackageResult) -> bool:
            key = f"{js_string(r.manifest.get('id'))}@{js_string(r.manifest.get('version'))}"
            return r.digest in loaded and summary_passes(
                file_summary(r), now, superseded=bool(index[0].get(key)), include_all=False
            )

        available = {k: e for k, e in found["available"].items() if returns(e["result"])}
        return choose_edition(found["slot"], available, locale, found["language"])

    def descendants(self, iri: str) -> list[str]:
        """Every concept below ``iri`` by hierarchy or parts, transitively."""
        out: set[str] = set()
        stack = [iri]
        while stack:
            n = stack.pop()
            for e in [*self.graph.in_("broader", n), *self.graph.out("hasPart", n), *self.graph.out("workExample", n)]:
                if e["iri"] not in out and e["iri"] != iri:
                    out.add(e["iri"])
                    stack.append(e["iri"])
        return js_sorted(out)

    def nodes(
        self, iri: str, include: str = "none", locale: str | None = None, include_all: bool = False
    ) -> list[CitationRecord]:
        """Citation records of the nodes bound to ``iri`` (and to its narrower concepts or parts, by ``include``).

        A node is bound by its own concepts or by composition (package spec §5.6).

        The default retrieval policy applies unless ``include_all`` is set. Sorted by node reference.
        """
        wanted = {iri}
        if include != "none":
            stack = [iri]
            while stack:
                n = stack.pop()
                nxt = [
                    *(self.graph.in_("broader", n) if include in ("narrower", "both") else []),
                    *(
                        [*self.graph.out("hasPart", n), *self.graph.out("workExample", n)]
                        if include in ("parts", "both")
                        else []
                    ),
                ]
                for e in nxt:
                    if e["iri"] not in wanted:
                        wanted.add(e["iri"])
                        stack.append(e["iri"])
        # Package spec §5.6: a record is bound by its node's own concepts and by composition, as for search.
        composition = CompositionIndex([(p.result.digest, composition_of(p.result)) for p in self.packages])
        wanted_set = frozenset(wanted)
        records = [
            r
            for r in self._citations(locale)
            if composition.bound_to(r, wanted_set) and (include_all or passes_default_policy(r))
        ]
        return sorted(records, key=lambda r: utf16_key(r["node"]["ref"]))

    def _citations(self, locale: str | None) -> list[CitationRecord]:
        """Every node's citation record from this structure's packages, with its text, as Library.citations gives
        it."""
        if self.packages is self.library.packages:
            return self.library.citations(locale, include_text=True)
        index = self.library.relation_index()
        now = self.library.clock()
        out = []
        for p in self.packages:
            for node in p.result.nodes:
                rep = pick_representation(node, locale)
                out.append(citation_for(p.result, node, rep, now, index, rep.body))
        return out
