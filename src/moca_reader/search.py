"""The Reader's search (Reader contract §9 and §10).

Pipeline: ingress hook -> backend -> resolve hits into citation records -> egress hook -> the gate. Backends and
hooks only propose candidates; the gate (digest allowlist, default retrieval policy, audience, locale, concepts and
scope) always runs last, so nothing either of them does can return content the policy excludes.
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

from ._js import js_string, timestamp, truthy
from .attestations import scope_covers
from .audience import record_allowed
from .availability import file_kept, file_summary, package_in_force, summary_passes
from .citation import CitationRecord, RelationIndex, citation_for, passes_default_policy, pick_representation
from .composition import Composer, CompositionIndex, composition_of
from .diagnostics import Diagnostic, Diagnostics
from .digest import utf8
from .editions import choose_edition
from .locale import MAX_LOCALE_ENTRIES, MAX_LOCALE_TAG, locale_matches, representation_tag, trimmed_locales
from .reading_order import ReadingOrder, passes_up_to
from .state import refresh_record, state_index, stored_node
from .terms import UNSET, gate_reasons, record_terms, resolve_export
from .terms_gate import TermsCount, TermsResolver, library_resolver, state_resolver

if TYPE_CHECKING:
    from .library import Library
    from .reader import PackageResult
    from .structure_ops import StructureIndex

SearchHit = dict[str, Any]  # search-hit.schema.json, plus "record" for store backends

FIRST_BOUND = 1000
"""Contract §9.2: the default bound on candidates for localeMode first."""


@runtime_checkable
class SearchBackend(Protocol):
    """A search backend the host chooses (Reader contract §9.1). A package never chooses one."""

    @property
    def features(self) -> Sequence[str]:
        """ "lexical" or "dense", plus "filterPushdown"."""
        ...

    def search(self, query: str, limit: int, filters: dict[str, Any]) -> list[SearchHit]: ...


@runtime_checkable
class Embedder(Protocol):
    """A host-supplied embedder (Reader interface §5.3). A Reader never chooses one, and never adds text to what it embeds.

    ``query_prefix`` and ``document_prefix`` are declared for comparison with an index; the embedder applies its
    model's convention for each ``role`` ("query" or "document") itself.
    """

    name: str
    version: str | None
    dimensions: int
    query_prefix: str | None
    document_prefix: str | None

    def embed(self, texts: list[str], role: str) -> list[list[float]]: ...


@dataclass(frozen=True)
class HookContext:
    """Read-only context for retrieval hooks (Reader interface §5.4)."""

    request: MappingProxyType[str, Any]
    library: Library | None
    structure: StructureIndex | None
    audiences: list[str] | None
    now: datetime


Ingress = Callable[[str, HookContext], Any]
Egress = Callable[[list[CitationRecord], HookContext], list[CitationRecord]]


@dataclass(frozen=True)
class SearchHooks:
    """Retrieval hooks: host code, never package content (moca-spec ADR-0010)."""

    ingress: Ingress | None = None
    egress: Egress | None = None


@dataclass(frozen=True)
class StoreScope:
    """For a store backend: the states of the packages the host has loaded (``package_state``), and a clock.

    Contract §9.4: every library- and trust-dependent field of a stored record is recomputed from these states.
    """

    packages: Sequence[dict[str, Any]]
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))
    allow_unsigned_relations: bool = False
    # Contract §9.4: the structure source, a library of packages the host has read (a show and its seasons) whose
    # structure the hooks see and scope follows. It adds no records.
    structure: Library | None = None
    # Contract §9.4: the digests the host has loaded, when it could not get the state of every one; None for the
    # states' digests. A digest with no state is missing: this Reader keeps no index of the store, so it cannot tell
    # which records a missing state composes or acts on, and withholds every record, reporting S011_STATE_MISSING.
    allow: Sequence[str] | None = None


@dataclass
class _Context:
    now: datetime
    index: RelationIndex | None
    request: dict[str, Any]
    caller: MappingProxyType[str, Any]
    loaded: dict[str, PackageResult]
    hook_context: HookContext
    # Package spec §5.6: what each loaded composing package binds its members to.
    composition: CompositionIndex
    findings: Diagnostics
    # Contract §15.3-15.4: each node's resolved terms, and which packages are closed or hidden for the request.
    resolver: TermsResolver | None = None
    # Contract §15.4: the terms gate's removals, in the latest round; None without a terms request.
    terms_excluded: TermsCount | None = None
    # Contract §9.2: the bound on the candidates this call examines (the host's, or localeMode first's); None for none.
    bound: int | None = None
    # Contract §9.4: records withheld in the latest round because a package state was missing.
    withheld: int = 0
    # Package spec §7.4: what each slot hid in the latest round, and the slots that did not hide because another hid
    # their choice; reported when the search finishes.
    slot_hid: dict[str, dict[str, Any]] = field(default_factory=dict)
    slots_disagree: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Caches for the search call: each slot's choice, whether a package can return a record, whether a composite is
    # live, and which representations of a node pass steps 5.2 and 5.3.
    choices: dict[str, str | None] = field(default_factory=dict)
    returns: dict[str, bool] = field(default_factory=dict)
    live: dict[str, bool] = field(default_factory=dict)
    eligible: dict[str, dict[int, bool]] = field(default_factory=dict)


class Search:
    """One entry point over a backend: ``search(query, limit=, include_all=, locale=, locale_mode=, editions=,
    concepts=, scope=, up_to=)``."""

    def __init__(
        self,
        source: Library | StoreScope,
        backend: SearchBackend,
        audiences: Sequence[str] | None = None,
        overfetch: int = 3,
        hooks: SearchHooks | None = None,
        allow_unlabelled: bool = False,
        max_candidates: int | None = None,
        terms_limits: dict[str, Any] | None = None,
    ) -> None:
        from .library import Library

        if backend is None or not callable(getattr(backend, "search", None)):
            raise TypeError("Search needs a backend")
        if max_candidates is not None and (
            isinstance(max_candidates, bool) or not isinstance(max_candidates, int) or max_candidates < 1
        ):
            raise ValueError("max_candidates must be an integer of at least 1")
        self.library: Library | None = source if isinstance(source, Library) else None
        self.states: dict[str, dict[str, Any]] | None = (
            None if isinstance(source, Library) else {s["digest"]: s for s in source.packages}
        )
        self.allowed: set[str] | None = (
            None
            if self.states is None or isinstance(source, Library)
            else set(source.allow)
            if isinstance(source.allow, (list, tuple))
            else set(self.states)
        )
        # Contract §9.4: loaded packages whose state the host could not get.
        self.missing: list[str] = (
            [] if self.allowed is None or self.states is None else [d for d in self.allowed if d not in self.states]
        )
        self.store_index = (
            None
            if self.states is None or isinstance(source, Library)
            else state_index(self.states, source.allow_unsigned_relations)
        )
        self.clock: Callable[[], datetime] = source.clock
        # Contract §9.4: the structure the hooks and scope see; a store search's comes from its structure source.
        self.structure: StructureIndex | None = (
            source.structure
            if isinstance(source, Library)
            else (source.structure.structure if source.structure else None)
        )
        # Contract §9, Members: with the host's opt-in for its own packages, unsigned composers limit their members too.
        self.allow_unsigned = (
            source.allow_unsigned_relations is True if isinstance(source, (Library, StoreScope)) else False
        )
        self.backend = backend
        self.audiences = list(audiences) if audiences is not None else None
        # Contract §8 (moca-spec ADR-0016): unlabelled content is outside an audience set unless the host allows it.
        self.allow_unlabelled = allow_unlabelled is True
        self.overfetch = overfetch
        # Contract §9.2: the host's bound on the candidates one search call examines; None for no bound.
        self.max_candidates = max_candidates
        self.hooks = hooks or SearchHooks()
        # Contract §15.3 step 4: the host's own `ai` values, floors that only tighten.
        self.terms_limits: Any = terms_limits if isinstance(terms_limits, (dict, list)) else UNSET
        # The findings of the latest search() call, such as S008 (Reader interface §5.1).
        self.diagnostics: list[Diagnostic] = []

    def search(
        self,
        query: str,
        *,
        limit: int = 5,
        include_all: bool = False,
        locale: str | Sequence[str] | None = None,
        locale_mode: str | None = None,
        editions: str | None = None,
        concepts: Sequence[str] | None = None,
        scope: str | None = None,
        up_to: str | None = None,
        terms: dict[str, Any] | None = None,
    ) -> list[CitationRecord]:
        """``locale`` is a language tag or a priority list (package spec §5.4). ``locale_mode`` says what it does
        (contract §9): ``"choose"`` (the default), ``"first"`` or ``"only"``; it has no effect without a locale.
        ``editions``: with a locale, ``"choose"`` keeps one edition per slot (the default), ``"all"`` every edition
        (package spec §7.4). ``terms`` is the host's terms request (contract §15.4): ``{"ai": {"destination",
        "conditions", "use"}, "rating": {...}}``. Without it, terms remove nothing."""
        ctx = self._context(limit, include_all, locale, concepts, scope, up_to, terms, locale_mode, editions)
        if self.hooks.ingress is not None:
            _apply_ingress(ctx, self.hooks.ingress(query, ctx.hook_context))
        size, filters = self._plan(ctx)
        effective = ctx.request.get("query")
        # Contract §9.2, "Filters come before the limit": ask again, for more each time, until limit records pass
        # the gate or the backend has no more.
        while True:
            hits = self.backend.search(effective if effective is not None else query, size, filters)
            candidates = self._narrow(self._resolve(hits, ctx), ctx)
            if self.hooks.egress is not None:
                candidates = self.hooks.egress(
                    [{**r, "retrieval": {"via": "search"}} for r in candidates], ctx.hook_context
                )
            passed = self._gate(candidates, ctx)
            if self._done(passed, hits, size, ctx):
                return self._finish(passed, ctx)
            # The next, larger request: double, up to the bound.
            size = size * 2 if ctx.bound is None else min(size * 2, ctx.bound)

    def _done(self, passed: list[CitationRecord], hits: Any, size: int, ctx: _Context) -> bool:
        """Whether to stop asking: enough records passed, the backend has no more, or the bound is reached, which is
        reported (S010)."""
        want = ctx.caller["limit"]
        locales = ctx.caller["locale"]
        # Contract §9.2, "Language first": with localeMode first, limit records of the first group, or no more hits.
        if locales and ctx.caller["localeMode"] == "first":
            if sum(1 for r in passed if _locale_group(r, locales) == 0) >= want:
                return True
        elif len(passed) >= want:
            return True
        if not isinstance(hits, list) or len(hits) < size:
            return True
        if ctx.bound is not None and size >= ctx.bound:
            ctx.findings.add(
                "S010_SEARCH_TRUNCATED",
                f"stopped at maxCandidates {self.max_candidates} with {len(passed)} of {want} records"
                if self.max_candidates is not None
                else f"localeMode first stopped at {ctx.bound} candidates with {len(passed)} of {want} records",
            )
            self.diagnostics = ctx.findings.items
            return True
        return False

    def _finish(self, passed: list[CitationRecord], ctx: _Context) -> list[CitationRecord]:
        """The records the caller keeps, and the terms gate's counts (U004, contract §15.4): by reason, and how many
        came from packages hidden for the request."""
        kept = passed[: ctx.caller["limit"]]
        if ctx.terms_excluded is not None and ctx.terms_excluded.report(ctx.findings, "records"):
            self.diagnostics = ctx.findings.items
        # Contract §9.4: records withheld because a state they depend on was missing, never returned as if unlimited.
        if ctx.withheld > 0:
            ctx.findings.add(
                "S011_STATE_MISSING",
                f"{ctx.withheld} records withheld: the state of {len(self.missing)} loaded packages was not given",
            )
            self.diagnostics = ctx.findings.items
        # Package spec §7.4: a slot that hid records while its chosen edition returned none, and slots that disagree,
        # are never silent.
        for tally in ctx.slot_hid.values():
            composer: Composer = tally["composer"]
            if any(tally["digest"] in composer.under(r["package"].get("digest")) for r in passed):
                continue
            ctx.findings.add(
                "S012_EDITION_SLOT_EMPTY",
                f"slot {tally['iri']} left out {tally['hid']} record(s) for {tally['chosen']}, which this search "
                "returned nothing from",
            )
            self.diagnostics = ctx.findings.items
        for disagree in ctx.slots_disagree.values():
            ctx.findings.add(
                "S013_EDITION_SLOTS_DISAGREE",
                f"slot {disagree['iri']} chose {disagree['chosen']}, which another slot leaves out, so it left nothing "
                "out",
            )
            self.diagnostics = ctx.findings.items
        return kept

    def _context(
        self,
        limit: int,
        include_all: bool,
        locale: str | Sequence[str] | None,
        concepts: Sequence[str] | None,
        scope: str | None,
        up_to: str | None,
        terms: Any = None,
        locale_mode: Any = None,
        editions: Any = None,
    ) -> _Context:
        now = self.clock()
        index = self.library.relation_index() if self.library else None
        # Package spec §5.4: a locale is a tag or a priority list; an empty list is no locale.
        locales, dropped = trimmed_locales(locale)
        # The caller's request binds the gate. Ingress may change the query and what the backend searches
        # (contract §9.2), never the limit, the opt-in, the locale or what the gate keeps.
        caller = MappingProxyType(
            {
                "limit": limit,
                "includeAll": include_all,
                "locale": tuple(locales) if locales else None,
                "localeMode": locale_mode if locale_mode in ("first", "only") else "choose",
                "editions": "all" if editions == "all" else "choose",
                "concepts": tuple(concepts) if concepts else None,
                "scope": scope,
                "upTo": up_to,
                # Contract §15.4: the terms request is the caller's; a hook can never widen it.
                "terms": copy.deepcopy(terms) if isinstance(terms, (dict, list)) else None,
            }
        )
        request = dict(caller)
        loaded = {p.result.digest: p.result for p in self.library.packages} if self.library else {}
        findings = Diagnostics()
        # Package spec §5.4: entries past the 16th, or longer than 35 characters, are dropped, never silently. Only
        # the count is reported: a list of languages is personal.
        if dropped > 0:
            findings.add(
                "S014_LOCALE_TRIMMED",
                f"{dropped} locale {'entry was' if dropped == 1 else 'entries were'} dropped (at most "
                f"{MAX_LOCALE_ENTRIES} entries of at most {MAX_LOCALE_TAG} characters)",
            )
        # Contract §9: an upTo that no loaded reading order places limits nothing, and never silently.
        if isinstance(up_to, str):
            digests = list(loaded) if self.library else list(self.states or {})
            if not any(
                (order := self._reading_order(d, loaded)) is not None and up_to in order.positions for d in digests
            ):
                findings.add(
                    "S008_UPTO_UNRESOLVED", f"upTo {up_to} is on no loaded package's reading order; it limits nothing"
                )
        self.diagnostics = findings.items
        hook_context = HookContext(
            MappingProxyType(request),
            self.library,
            self.structure,
            self.audiences,
            now,
        )
        composition = CompositionIndex(
            [(r.digest, composition_of(r)) for r in loaded.values()]
            if self.library
            else [(s.get("digest"), s.get("composition")) for s in (self.states or {}).values() if isinstance(s, dict)]
        )
        terms_request = caller["terms"]
        resolver = (
            None
            if terms_request is None
            else library_resolver(self.library, self.terms_limits, terms_request)
            if self.library
            else state_resolver(self.states or {}, composition, self.allow_unsigned, self.terms_limits, terms_request)
        )
        # Contract §9.2, "Language first": with localeMode first and no bound from the host, the Reader bounds the
        # candidates it examines (at least 1,000, or the limit), so a search for a rare language never reads the
        # backend to the end; reaching it is S010.
        bound = (
            self.max_candidates
            if self.max_candidates is not None
            else max(FIRST_BOUND, limit)
            if caller["locale"] and caller["localeMode"] == "first"
            else None
        )
        return _Context(
            now,
            index,
            request,
            caller,
            loaded,  # type: ignore[arg-type]
            hook_context,
            composition,
            findings,
            resolver,
            bound=bound,
        )

    def _plan(self, ctx: _Context) -> tuple[int, dict[str, Any]]:
        request = ctx.request
        exclude: list[dict[str, str]] = []
        if not request["includeAll"] and self.library:
            for p in self.library.packages:
                for node in p.result.nodes:
                    if all(
                        not passes_default_policy(citation_for(p.result, node, rep, ctx.now, ctx.index))
                        for rep in node.representations
                    ):
                        exclude.append(
                            {
                                "digest": p.result.digest or "",
                                "node": f"{js_string(p.result.manifest.get('id'))}#{node.path}",
                            }
                        )
        # Contract §9.2 step 5.4 and §9.5: the locale chooses among the representations steps 5.1 to 5.3 keep,
        # which a backend cannot see; so when a node's representations differ there, locale is applied only in the
        # gate.
        locale_held = (
            bool(request.get("locale"))
            and self.library is not None
            and any(
                len(node.representations) > 1
                and len({self._eligible_in(ctx, p.result, node)(r) for r in node.representations}) > 1
                for p in self.library.packages
                for node in p.result.nodes
            )
        )
        concepts = self._concepts(request)
        filters: dict[str, Any] = {
            "digests": [p.result.digest for p in self.library.packages] if self.library else list(self.allowed or []),
            "exclude": exclude,
        }
        if self.audiences is not None:
            filters["audiences"] = self.audiences
            filters["allowUnlabelled"] = self.allow_unlabelled
        if request.get("locale") and not locale_held:
            filters["locale"] = list(request["locale"])
        # Contract §9.5: a locale held back for the gate means the backend keeps every representation of a node, so
        # the one the gate chooses is never dropped for a better-scoring file the gate removes.
        if locale_held:
            filters["everyRepresentation"] = True
        # Contract §9.5: a record bound by composition carries none of those concepts itself, so the filter is left
        # to the gate when any loaded package binds members.
        if concepts and not ctx.composition.has_bindings:
            filters["concepts"] = concepts
        # The search's own candidate check for what has no pushdown filter: upTo, and concepts bound by composition.
        # Backends that know it (the Reader's own) apply it after scoring; the gate still checks every candidate.
        accept = self._accept(ctx, concepts)
        if accept is not None:
            filters["accept"] = accept
        # Ask for more than the limit when the gate may drop hits (no pushdown, or a filter with no pushdown), or
        # when an egress hook reorders them and needs candidates to choose from. Either way the search asks again
        # while too few pass (contract §9.2).
        pushdown = "filterPushdown" in (getattr(self.backend, "features", None) or [])
        locales = request.get("locale")
        first = (
            request["limit"]
            if pushdown
            and not locale_held
            and not (locales and request["localeMode"] != "choose")
            and not (locales and request["editions"] != "all" and ctx.composition.has_slots)
            and self.hooks.egress is None
            and not isinstance(request.get("upTo"), str)
            and request.get("terms") is None
            and not (concepts and ctx.composition.has_bindings)
            else request["limit"] * self.overfetch
        )
        if ctx.bound is not None:
            first = min(first, ctx.bound)
        return max(1, first), filters

    def _accept(self, ctx: _Context, concepts: list[str] | None) -> Callable[[dict[str, Any]], bool] | None:
        """The candidate check for upTo and for concepts bound by composition, on a hit before it is resolved: the
        gate's own tests (steps 5.5 and 5.6) on the node's package, path and concepts. Library searches only."""
        if not self.library:
            return None
        up_to = ctx.caller.get("upTo")
        up_to = up_to if isinstance(up_to, str) else None
        composed = frozenset(concepts) if concepts and ctx.composition.has_bindings else None
        if up_to is None and composed is None:
            return None
        late: dict[str, tuple[ReadingOrder, frozenset[str]] | None] = {}
        paths: dict[str, dict[str, Any]] = {}

        def accept(hit: dict[str, Any]) -> bool:
            result = ctx.loaded.get(str(hit.get("digest")))
            if result is None:
                return True
            by_path = paths.get(result.digest or "")
            if by_path is None:
                by_path = paths[result.digest or ""] = {n.path: n for n in result.nodes}
            node = by_path.get(str(hit.get("path")))
            rep = (
                next((r for r in node.representations if (r.locale or None) == (hit.get("locale") or None)), None)
                if node is not None
                else None
            )
            if rep is None:
                return True
            record: dict[str, Any] = {
                "package": {"digest": result.digest, "id": js_string(result.manifest.get("id"))},
                "node": {"path": hit.get("path")},
                "concepts": list(rep.concepts or []),
            }
            if composed is not None and not ctx.composition.bound_to(record, composed):
                return False
            return up_to is None or self._passes_up_to(record, up_to, ctx, late)

        return accept

    def _concepts(self, request: Any) -> list[str] | None:
        """The concepts a record must be bound to: the caller's, plus a scope and its descendants."""
        found = dict.fromkeys(request.get("concepts") or [])
        if request.get("scope"):
            found.setdefault(request["scope"])
            for c in self.structure.descendants(request["scope"]) if self.structure else []:
                found.setdefault(c)
        return list(found) if found else None

    def _narrow(self, candidates: list[CitationRecord], ctx: _Context) -> list[CitationRecord]:
        """Contract §9.2, "Ingress narrowing": concepts or a scope an ingress hook set keep only records bound to them,
        by their own concepts or by composition, after the backend and before the egress hook and the gate, on every
        round."""
        request, caller = ctx.request, ctx.caller
        if request.get("concepts") == caller["concepts"] and request.get("scope") == caller["scope"]:
            return candidates
        concepts = self._concepts(request)
        if not concepts:
            return candidates
        wanted = frozenset(concepts)
        return [r for r in candidates if ctx.composition.bound_to(r, wanted)]

    def _resolve(self, hits: Any, ctx: _Context) -> list[CitationRecord]:
        """Backend hits as citation records; hits that do not resolve are dropped."""
        # Counted afresh each round, as the terms gate's are: the last round's count is the one reported.
        ctx.withheld = 0
        out: list[CitationRecord] = []
        for hit in hits if isinstance(hits, list) else []:
            if isinstance(hit, dict) and truthy(hit.get("record")):
                # Contract §9.4: a record whose own package's state is missing is withheld, and counted.
                digest = hit.get("digest")
                if (
                    not self.library
                    and self.missing
                    and isinstance(digest, str)
                    and digest in (self.allowed or set())
                    and digest not in (self.states or {})
                ):
                    ctx.withheld += 1
                    continue
                refreshed = (
                    _refresh_clock(hit["record"], ctx.now)
                    if self.library
                    else refresh_record(hit["record"], ctx.now, self.states or {}, self.store_index or ({}, {}))
                )
                if refreshed is not None:
                    out.append({**refreshed, "score": hit.get("score")})
                continue
            result = ctx.loaded.get(str(hit.get("digest"))) if isinstance(hit, dict) else None
            if result is None or hit.get("node") != f"{js_string(result.manifest.get('id'))}#{hit.get('path')}":
                continue
            node = next((n for n in result.nodes if n.path == hit.get("path")), None)
            rep = (
                next((r for r in node.representations if (r.locale or None) == (hit.get("locale") or None)), None)
                if node
                else None
            )
            if node is None or rep is None:
                continue
            span = hit.get("span")
            text = _slice_body(rep, span) if span else rep.body
            if text is None:
                continue
            record = citation_for(result, node, rep, ctx.now, ctx.index, text)
            if span:
                record["span"] = {"start": span["start"], "end": span["end"]}
            out.append({**record, "score": hit.get("score")})
        return out

    def _gate(self, candidates: Any, ctx: _Context) -> list[CitationRecord]:
        """The gate: always last, whatever the backend and the hooks did. Every record that passes, best first; the
        caller keeps the limit."""
        request = ctx.caller
        # Counted afresh each round: the last round's count is the one reported.
        ctx.terms_excluded = TermsCount() if request.get("terms") is not None else None
        # Package spec §7.4: what each slot hid this round, and the slots that did not hide because another hid their
        # choice; reported when the search finishes.
        ctx.slot_hid = {}
        ctx.slots_disagree = {}
        locales = request["locale"]
        concepts = self._concepts(request)
        wanted = frozenset(concepts) if concepts else None
        late: dict[str, tuple[ReadingOrder, frozenset[str]] | None] = {}
        allowed = set(ctx.loaded) if self.library else (self.allowed or set())
        seen: set[str] = set()
        out: list[CitationRecord] = []
        for record in candidates if isinstance(candidates, list) else []:
            if not isinstance(record, dict) or not all(truthy(record.get(k)) for k in ("package", "node", "trust")):
                continue
            if record["package"].get("digest") not in allowed:
                continue
            # Contract §9.4: with a state missing, a record cannot be shown to be free of what that package composes
            # or relates; without an index of the store, every record is withheld rather than returned as if
            # unlimited.
            if not self.library and self.missing:
                ctx.withheld += 1
                continue
            if not request["includeAll"] and not passes_default_policy(record):
                continue
            if not record_allowed(record, self.audiences, self.allow_unlabelled):
                continue
            if locales and not self._locale_ok(record, locales, ctx):
                continue
            # Contract §9.2 step 5.4, package spec §7.4: one edition per slot, where the composite speaks for the
            # record.
            if (
                locales
                and request["editions"] != "all"
                and ctx.composition.has_slots
                and not self._keeps_edition(record, locales, ctx)
            ):
                continue
            # Contract §9: localeMode only keeps records whose language matches an entry of the locale list.
            if locales and request["localeMode"] == "only" and _locale_group(record, locales) == len(locales):
                continue
            if wanted is not None and not ctx.composition.bound_to(record, wanted):
                continue
            # Contract §9.2 step 6: upTo follows the caller; an ingress hook never changes it.
            up_to = request.get("upTo")
            if isinstance(up_to, str) and not self._passes_up_to(record, up_to, ctx, late):
                continue
            span = record.get("span")
            # Contract §9.2: one result per node representation and span, the whole span: start and end.
            locale = record["node"].get("locale") or ""
            start, end = (span.get("start", ""), span.get("end", "")) if isinstance(span, dict) else ("", "")
            key = f"{record['node'].get('ref')}\0{locale}\0{_key_part(start)}\0{_key_part(end)}"
            if key in seen:
                continue
            # Contract §9.2 step 5.7 and §15.4: with a terms request, the terms gate, after every other filter but one
            # per span, so U004 counts only records the search would otherwise return.
            kept = record
            if ctx.terms_excluded is not None:
                termed = self._terms(record, request["terms"], ctx)
                if termed is None:
                    continue
                kept = termed
            seen.add(key)
            out.append(kept)
        if self.hooks.egress is None:
            out.sort(key=lambda r: -(r.get("score") or 0))
        # Contract §9: localeMode first orders by the first locale entry each record matches, stably within a group.
        if locales and request["localeMode"] == "first":
            out.sort(key=lambda r: _locale_group(r, locales))
        return out

    def _terms(self, record: CitationRecord, request: Any, ctx: _Context) -> CitationRecord | None:
        """Contract §15.3-15.4: the record with its resolved terms, or None when the terms gate removes it (counted
        by reason, and as hidden when its package is hidden for the request). A package with no terms result (its
        manifest failed its schema) has every field at its strictest. A record that passes names no hidden package
        in supersededBy or contestedBy (§15.4, "Nothing names a hidden package")."""
        assert ctx.resolver is not None and ctx.terms_excluded is not None
        digest = record["package"].get("digest")
        path = record["node"].get("path")
        found = ctx.resolver.node_terms(digest, path if isinstance(path, str) else "")
        reasons = gate_reasons(request if isinstance(request, dict) else {}, found.ai, found.rating)
        if reasons:
            ctx.terms_excluded.add(reasons, ctx.resolver.closure(digest)["hidden"])
            return None
        terms = record_terms(
            found.pkg.get("authority"), found.ai, found.rating, resolve_export(found.pkg, found.composites)
        )
        return ctx.resolver.without_hidden({**record, "terms": terms})

    def _passes_up_to(
        self,
        record: dict[str, Any],
        up_to: str,
        ctx: _Context,
        late: dict[str, tuple[ReadingOrder, frozenset[str]] | None],
    ) -> bool:
        """Contract §9: the record's own package limits it by the node's own concepts; each loaded package that
        holds it as a member and whose reading order places upTo limits it by the node's own concepts and the
        concepts it binds it to: none of them, or their ancestors, may come after upTo."""
        if not passes_up_to(record, self._reading_order(record["package"].get("digest"), ctx.loaded), up_to):
            return False
        for composer in ctx.composition.composers_of(record["package"].get("digest")):
            # Contract §9, Members: a composer limits a member only when its signers speak for the member (as for
            # relations, R004), or the host allows unsigned packages to.
            if not self._covers(composer.digest, record["package"].get("id"), ctx.loaded):
                continue
            # Package spec §7.4, contract §9: a composer that is superseded or out of force limits nothing.
            if not self._live(composer.digest, ctx):
                continue
            if composer.digest not in late:
                order = self._reading_order(composer.digest, ctx.loaded)
                late[composer.digest] = (
                    (order, _late_concepts(order, up_to)) if order is not None and up_to in order.positions else None
                )
            entry = late[composer.digest]
            if entry is None:
                continue
            if not passes_up_to(record, entry[0], up_to) or composer.binds(record, entry[1]):
                return False
        return True

    def _relation_scopes(self, digest: str, loaded: dict[Any, PackageResult]) -> list[str]:
        if self.library:
            result = loaded.get(digest)
            scopes: Any = result.relation_scopes if result is not None else []
        else:
            scopes = ((self.states or {}).get(digest) or {}).get("relationScopes")
        return [s for s in scopes if isinstance(s, str)] if isinstance(scopes, list) else []

    def _reading_order(self, digest: Any, loaded: dict[Any, PackageResult]) -> ReadingOrder | None:
        if self.library:
            result = loaded.get(digest)
            return result._reading_order if result is not None else None
        state = (self.states or {}).get(digest)
        return ReadingOrder.from_state(state.get("readingOrder")) if state else None

    def _keeps_edition(self, record: CitationRecord, locale: Sequence[str], ctx: _Context) -> bool:
        """Package spec §7.4, "Search", and contract §9.2 step 5.4: whether the edition groups keep a record. Only
        slots of composites that are in force, not superseded and whose signers cover the record's package count.
        Each chooses among the editions this search can return; a slot whose chosen edition another such slot leaves
        out hides nothing."""
        digest = record["package"].get("digest")
        for composer in ctx.composition.composers_of(digest):
            if not composer.slots:
                continue
            if not self._covers(composer.digest, record["package"].get("id"), ctx.loaded) or not self._live(
                composer.digest, ctx
            ):
                continue
            for slot, holding in composer.slots_for(digest):
                chosen = self._choice(composer, slot, locale, ctx)
                if chosen is None or chosen in holding:
                    continue
                key = f"{composer.digest}\0{slot['iri']}"
                if self._hidden_elsewhere(composer, slot, chosen, locale, ctx):
                    ctx.slots_disagree[key] = {"iri": slot["iri"], "chosen": chosen}
                    continue
                tally = ctx.slot_hid.get(key)
                if tally is None:
                    tally = ctx.slot_hid[key] = {
                        "iri": slot["iri"],
                        "chosen": chosen,
                        "composer": composer,
                        "digest": slot["available"][chosen]["digest"],
                        "hid": 0,
                    }
                tally["hid"] += 1
                return False
        return True

    def _hidden_elsewhere(
        self, composer: Composer, slot: dict[str, Any], chosen: str, locale: Sequence[str], ctx: _Context
    ) -> bool:
        """Whether another counting slot that holds the edition ``chosen`` of ``slot`` chooses something else."""
        digest = slot["available"][chosen]["digest"]
        for other in ctx.composition.composers_of(digest):
            if not other.slots:
                continue
            if not self._covers(other.digest, chosen, ctx.loaded) or not self._live(other.digest, ctx):
                continue
            for s, holding in other.slots_for(digest):
                if other is composer and s is slot:
                    continue
                c = self._choice(other, s, locale, ctx)
                if c is not None and c not in holding:
                    return True
        return False

    def _choice(self, composer: Composer, slot: dict[str, Any], locale: Sequence[str], ctx: _Context) -> str | None:
        """Package spec §7.4, "Choosing": the slot's edition for the locale among those this search can return, once
        per search."""
        key = f"{composer.digest}\0{slot['iri']}"
        if key not in ctx.choices:
            available = {
                eid: e for eid, e in slot["available"].items() if self._edition_can_return(composer, e["digest"], ctx)
            }
            ctx.choices[key] = choose_edition(slot, available, locale, composer.language)
        return ctx.choices[key]

    def _edition_can_return(self, composer: Composer, digest: str, ctx: _Context) -> bool:
        """Whether an edition, or a member under it in this composition, can return a record to this search."""
        return any(self._can_return(d, ctx) for d in composer.members_under(digest))

    def _can_return(self, digest: str, ctx: _Context) -> bool:
        """Package spec §7.4, "Choosing": whether a package can return a record to this search: it is loaded (for a
        store, among the states), and one of its files passes steps 5.1 to 5.3 and, with a terms request, the terms
        gate."""
        if digest in ctx.returns:
            return ctx.returns[digest]
        can = False
        result = ctx.loaded.get(digest) if self.library else None
        state = None if self.library else (self.states or {}).get(digest)
        if result is not None or state is not None:
            files = file_summary(result) if result is not None else (state or {}).get("files")
            terms_request = ctx.caller["terms"]
            resolver = ctx.resolver
            terms: Callable[[str | None], bool] | None = None
            if terms_request is not None and resolver is not None:

                def terms(path: str | None) -> bool:
                    assert resolver is not None
                    # Without a path the package level applies: a summary has no path only when terms have no
                    # node-level entries, so the path is never looked up (JavaScript would write "null").
                    found = resolver.node_terms(digest, path if isinstance(path, str) else "null")
                    request = terms_request if isinstance(terms_request, dict) else {}
                    return len(gate_reasons(request, found.ai, found.rating)) == 0

            can = summary_passes(
                files,
                ctx.now,
                self._superseded(digest, ctx),
                ctx.caller["includeAll"],
                self.audiences,
                self.allow_unlabelled,
                terms,
            )
        ctx.returns[digest] = can
        return can

    def _package_identity(self, digest: Any, ctx: _Context) -> dict[str, Any] | None:
        """A loaded package's manifest, or a state, for the relation index and its window."""
        if self.library:
            result = ctx.loaded.get(digest)
            return result.manifest if result is not None and isinstance(result.manifest, dict) else None
        state = (self.states or {}).get(digest)
        return state if isinstance(state, dict) else None

    def _superseded(self, digest: Any, ctx: _Context) -> bool:
        """Whether a loaded package (or state) is superseded among the loaded packages."""
        p = self._package_identity(digest, ctx)
        if p is None:
            return False
        index = ctx.index if self.library else self.store_index
        key = f"{js_string(p.get('id'))}@{js_string(p.get('version'))}"
        return bool(index[0].get(key)) if index else False

    def _live(self, digest: str, ctx: _Context) -> bool:
        """Package spec §7.4: whether a composite folds and limits: in force and not superseded."""
        if digest not in ctx.live:
            p = self._package_identity(digest, ctx)
            ctx.live[digest] = (
                p is not None
                and package_in_force(p.get("validFrom"), p.get("validUntil"), ctx.now)
                and not self._superseded(digest, ctx)
            )
        return ctx.live[digest]

    def _covers(self, digest: str, package_id: Any, loaded: dict[Any, PackageResult]) -> bool:
        """Whether a composer's signers cover a package id (contract §9, Members), or the host allows unsigned ones."""
        return self.allow_unsigned or scope_covers(self._relation_scopes(digest, loaded), package_id)

    def _locale_ok(self, record: CitationRecord, locale: Sequence[str], ctx: _Context) -> bool:
        result = ctx.loaded.get(record["package"].get("digest"))
        node = next((n for n in result.nodes if n.path == record["node"].get("path")), None) if result else None
        if node is None or result is None:
            return self._stored_locale_ok(record, locale, ctx)
        # Contract §9.2 step 5.4: chosen among the representations that pass steps 5.1 to 5.3, so a retired
        # translation falls back as a missing one does.
        rep = pick_representation(node, locale, self._eligible_in(ctx, result, node))
        if rep is None:
            return False
        return bool(representation_tag(node, rep) == record["node"].get("locale"))

    def _stored_locale_ok(self, record: CitationRecord, locale: Sequence[str], ctx: _Context) -> bool:
        """Contract §9.4: a store record's node comes from its package state, which lists the files of each node with
        more than one, so a store search chooses one per node as a library does. A node the state does not list has
        one file, which the lookup chooses or falls back to. A state from before 0.8.0 lists none: a record then
        passes when its own language matches the request, as in 0.7.0."""
        state = (self.states or {}).get(record["package"].get("digest"))
        if not isinstance(state, dict) or not isinstance(state.get("representations"), dict):
            return locale_matches(record["node"].get("locale"), locale)
        node = stored_node(state, record["node"].get("path"))
        if node is None:
            return True
        # Contract §9.2 step 5.4: among the files that pass steps 5.1 to 5.3, as in a library search.
        superseded = record["trust"].get("superseded") is True
        rep = pick_representation(
            node,
            locale,
            lambda f: file_kept(
                f.entry, ctx.now, superseded, ctx.caller["includeAll"], self.audiences, self.allow_unlabelled
            ),
        )
        return rep is not None and representation_tag(node, rep) == record["node"].get("locale")

    def _eligible_in(self, ctx: _Context, result: PackageResult, node: Any) -> Callable[[Any], bool]:
        """Contract §9.2 steps 5.2 and 5.3, per representation: whether the default retrieval policy (unless the host
        opted in) and the audience set keep it. Cached for the search call. The terms gate is per node, so it never
        tells two representations apart."""
        key = f"{result.digest}\0{node.path}"
        by_rep = ctx.eligible.get(key)
        if by_rep is None:
            by_rep = {}
            for rep in node.representations:
                record = citation_for(result, node, rep, ctx.now, ctx.index)
                by_rep[id(rep)] = (ctx.caller["includeAll"] or passes_default_policy(record)) and record_allowed(
                    record, self.audiences, self.allow_unlabelled
                )
            ctx.eligible[key] = by_rep
        found = by_rep
        return lambda rep: found.get(id(rep)) is True


def _locale_group(record: Any, locales: Sequence[str]) -> int:
    """Contract §9: the index of the first locale entry a record's language matches, or the list's length for
    none."""
    tag = (record.get("node") or {}).get("locale") if isinstance(record, dict) else None
    return next((i for i, entry in enumerate(locales) if locale_matches(tag, entry)), len(locales))


def _key_part(value: Any) -> str:
    """A span offset as JavaScript writes it into a string key."""
    return value if isinstance(value, str) else js_string(value)


def _late_concepts(order: ReadingOrder, up_to: str) -> frozenset[str]:
    """The concepts a reading order places after upTo (contract §9)."""
    limit = order.positions[up_to]
    return frozenset(c for c, n in order.positions.items() if n > limit)


def _apply_ingress(ctx: _Context, result: Any) -> None:
    """What an ingress hook may change: the query, and the concepts or scope the backend searches."""
    if not isinstance(result, dict):
        return
    if isinstance(result.get("query"), str):
        ctx.request["query"] = result["query"]
    if isinstance(result.get("concepts"), list):
        ctx.request["concepts"] = list(result["concepts"])
    if isinstance(result.get("scope"), str):
        ctx.request["scope"] = result["scope"]


def _refresh_clock(record: CitationRecord, now: datetime) -> CitationRecord:
    """A stored citation record with its clock-dependent fields recomputed for now."""
    t = now.timestamp() * 1000
    trust = dict(record["trust"])
    trust["stale"] = t >= timestamp(trust["staleAfter"]) if truthy(trust.get("staleAfter")) else False
    trust["inForce"] = (not truthy(trust.get("validFrom")) or t >= timestamp(trust["validFrom"])) and (
        not truthy(trust.get("validUntil")) or t < timestamp(trust["validUntil"])
    )
    return {**record, "trust": trust}


def _slice_body(rep: Any, span: dict[str, Any]) -> str | None:
    """The text of a byte span inside a representation's body, or None."""
    body = utf8(rep.body)
    start: Any = span.get("start")
    end: Any = span.get("end")
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and float(v).is_integer() for v in (start, end)):
        return None
    lo, hi = int(start) - rep.body_offset, int(end) - rep.body_offset
    if lo < 0 or hi < lo or hi > len(body):
        return None
    return body[lo:hi].decode("utf-8", errors="replace")
