"""moca-spec's runner protocol (conformance/README.md): one JSON object ``{root, case}`` on stdin, one JSON result
on stdout. What this Reader concludes for one case of conformance/cases.json. It ships with the package, so the
corpus runs against the Reader you installed. From a moca-spec checkout:

    node scripts/run-conformance.mjs --reader "python -m moca_reader.conformance"
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable
from datetime import datetime
from typing import Any

from . import (
    DenseBackend,
    HybridBackend,
    LexicalBackend,
    Library,
    MemoryStoreBackend,
    Overlay,
    Search,
    SearchHooks,
    StoreScope,
    bind_sidecar,
    directory_resolver,
    map_time,
    ontology_guided,
    read_package,
)
from .age import AGE_DECRYPTOR
from .envelope import bind_envelope_sidecar
from .state import package_state


def _read_text(path: str) -> str:
    with open(path, encoding="utf-8") as f:
        return f.read()


def _key_provider(root: str, o: dict[str, Any]) -> Callable[[dict[str, Any]], dict[str, Any]] | None:
    """The conformance key provider (encrypted packages §5.1): the identities in the case's identity files, its
    passphrase, or its file key (hex). No key options means no key provider."""
    if o.get("identities"):
        identities = [
            line.strip()
            for f in o["identities"]
            for line in _read_text(os.path.join(root, f)).splitlines()
            if line.strip().startswith("AGE-SECRET-KEY-1")
        ]
        return lambda _request: {"identities": identities}
    if "passphrase" in o:
        passphrase = o["passphrase"]
        return lambda _request: {"passphrase": passphrase}
    if "fileKey" in o:
        file_key = bytes.fromhex(o["fileKey"])
        return lambda _request: {"file_key": file_key}
    return None


UNLOADED = "sha256:" + "0" * 64


class ConformanceEmbedder:
    """The identity a case names, and [1, 0, 0, ...] for every text, whatever the role."""

    def __init__(self, spec: dict[str, Any]) -> None:
        self.name = spec["name"]
        self.version = spec.get("version")
        self.dimensions = spec["dimensions"]
        self.query_prefix = spec.get("queryPrefix")
        self.document_prefix = spec.get("documentPrefix")

    def embed(self, texts: list[str], role: str) -> list[list[float]]:
        return [[1.0 if i == 0 else 0.0 for i in range(self.dimensions)] for _ in texts]


class EveryHitBackend:
    """Ignores every filter, declares no features, and returns every representation plus one unknown digest."""

    features: tuple[str, ...] = ()

    def __init__(self, library: Library) -> None:
        self.library = library

    def search(self, query: str, limit: int, filters: dict[str, Any]) -> list[dict[str, Any]]:
        hits: list[dict[str, Any]] = []
        for p in self.library.packages:
            for node in p.result.nodes:
                for rep in node.representations:
                    hit = {
                        "digest": p.result.digest,
                        "node": f"{p.result.manifest['id']}#{node.path}",
                        "path": node.path,
                    }
                    if rep.locale:
                        hit["locale"] = rep.locale
                    hits.append({**hit, "score": 1})
        hits.append({"digest": UNLOADED, "node": "https://example.com/not-loaded#x.md", "path": "x.md", "score": 2})
        return hits


def hostile_hooks() -> SearchHooks:
    """An egress hook that tries to return everything, plus a record from a package that is not loaded."""

    def egress(candidates: list[dict[str, Any]], ctx: Any) -> list[dict[str, Any]]:
        everything = ctx.library.citations(include_text=True)
        fake = [{**everything[0], "package": {**everything[0]["package"], "digest": UNLOADED}}] if everything else []
        return [*candidates, *everything, *fake]

    return SearchHooks(egress=egress)


def hostile_ingress_hooks() -> SearchHooks:
    """An ingress hook that asks for more than the caller did: the gate must follow the caller."""
    return SearchHooks(ingress=lambda query, ctx: {"includeAll": True, "limit": 1000, "locale": "fr", "upTo": None})


def concept_item(x: dict[str, Any] | None) -> dict[str, Any] | None:
    if x is None:
        return None
    out = {"iri": x["iri"]}
    if "label" in x:
        out["label"] = x["label"]
    out["layer"] = x["layer"]
    return out


def terms_excluded_of(diagnostics: list[Any]) -> dict[str, Any] | None:
    """Contract §15.4: the search's U004 counts, ``{"excluded", "hidden"}``, or None when it has none."""
    u = next((d for d in diagnostics if d.code == "U004_TERMS_EXCLUDED"), None)
    return None if u is None else {"excluded": u.excluded or {}, "hidden": u.hidden or 0}


def actual_for(root: str, c: dict[str, Any]) -> dict[str, Any]:
    o = c.get("options") or {}
    read_options: dict[str, Any] = {
        "trust_root": os.path.join(root, o["trustRoot"]) if o.get("trustRoot") else None,
        "resolve_member": directory_resolver([os.path.join(root, m) for m in o["members"]])
        if o.get("members")
        else None,
        "limits": o.get("limits"),
        # The host clock applies to reading too: keys expire (attestations §6).
        "clock": (lambda: datetime.fromisoformat(o["now"])) if o.get("now") else None,
        "require_signature": o.get("requireSignature") is True,
        "strict": o.get("strict") is True,
        # This Reader implements the optional feature `encryption` through moca_reader.age.
        "decryptor": AGE_DECRYPTOR,
        "key_provider": _key_provider(root, o),
    }
    overlays = [Overlay(v["id"], v["layer"], path=os.path.join(root, v["path"])) for v in o.get("overlays") or []]

    # Reader interface §4: map_time on the node's default-language citation record, once per call.
    if c.get("kind") == "map-time":
        result = read_package(os.path.join(root, c["target"]), **read_options)
        single = Library()
        if result.valid:
            single.add(result)
        record = next((r for r in single.citations() if r["node"]["path"] == c["node"]), None)
        return {
            "codes": [d.code for d in result.diagnostics],
            "result": [
                map_time(record, call["from"], call["to"], call["t"]) if record is not None else None
                for call in c["calls"]
            ],
        }

    if c.get("kind") == "structure":
        clock = (lambda: datetime.fromisoformat(o["now"])) if o.get("now") else None
        library = Library(clock=clock, overlays=overlays)
        for target in c["packages"]:
            result = read_package(os.path.join(root, target), **read_options)
            if result.valid:
                library.add(result)
        # Contract §10, "Under a terms request": the structure of the packages not closed for the request.
        s = library.structure_for(o["terms"], o.get("termsLimits")) if o.get("terms") else library.structure
        a = c.get("args") or {}
        iri = c["iri"]
        ops: dict[str, Callable[[], Any]] = {
            "concept": lambda: s.concept(iri),
            "requires": lambda: [concept_item(x) for x in s.requires(iri, transitive=a.get("transitive", False))],
            "requiredBy": lambda: [concept_item(x) for x in s.required_by(iri)],
            "parts": lambda: [concept_item(x) for x in s.parts(iri)],
            "narrower": lambda: [concept_item(x) for x in s.narrower(iri, transitive=a.get("transitive", False))],
            "broader": lambda: [concept_item(x) for x in s.broader(iri)],
            "related": lambda: [concept_item(x) for x in s.related(iri)],
            "sequence": lambda: None if (seq := s.sequence(iri)) is None else [concept_item(x) for x in seq],
            "nodes": lambda: [r["node"]["ref"] for r in s.nodes(iri, include=a.get("include", "none"))],
            # Package spec §7.4, contract §10: a slot's editions, and the one a locale chooses.
            "editions": lambda: s.editions(iri),
            "chooseEdition": lambda: s.choose_edition(iri, a.get("locale")),
        }
        return {"codes": [d.code for d in library.diagnostics.items], "result": ops[c["op"]]()}

    # Contract §15.4, "The catalogue rule": what a model may be told about the loaded packages.
    if c.get("kind") == "catalogue":
        now = datetime.fromisoformat(o["now"])
        library = Library(clock=lambda: now, allow_unsigned_relations=o.get("allowUnsignedRelations") is True)
        for target in c["packages"]:
            result = read_package(os.path.join(root, target), **read_options)
            if result.valid:
                library.add(result)
        entries = library.catalogue(
            c.get("terms"),
            audiences=o.get("audiences"),
            allow_unlabelled=o.get("allowUnlabelled") is True,
            include_all=o.get("includeAll") is True,
            terms_limits=o.get("termsLimits"),
        )
        return {"codes": [d.code for d in library.diagnostics.items], "result": entries}

    if c.get("kind") == "search":
        now = datetime.fromisoformat(o["now"])
        library = Library(
            clock=lambda: now, overlays=overlays, allow_unsigned_relations=o.get("allowUnsignedRelations") is True
        )
        codes: list[str] = []
        for target in c["packages"]:
            result = read_package(os.path.join(root, target), **read_options)
            if not result.valid:
                continue
            chunks, index = None, None
            if o.get("sidecar"):
                bound = bind_sidecar(os.path.join(root, o["sidecar"]), result)
                codes.extend(d.code for d in bound.diagnostics)
                if bound.usable:
                    chunks, index = bound.chunks, bound.index
            library.add(result, chunks, index)
        hooks = (
            hostile_hooks()
            if o.get("hooks") == "hostile"
            else hostile_ingress_hooks()
            if o.get("hooks") == "hostile-ingress"
            else ontology_guided()
            if o.get("hooks") == "ontology-guided"
            else None
        )
        s = c["search"]
        options = {
            "limit": s.get("limit", 50),
            "include_all": s.get("includeAll", False),
            "locale": s.get("locale"),
            "locale_mode": s.get("localeMode"),
            "editions": s.get("editions"),
            "concepts": s.get("concepts"),
            "scope": s.get("scope"),
            "up_to": s.get("upTo"),
            "terms": s.get("terms"),
        }
        if o.get("backend") == "store":
            # Everything listed is ingested (each package on its own with `ingestSeparately`); only the packages
            # in `allow` are "loaded", and the search gets their package states (contract §9.4).
            store = MemoryStoreBackend(filter_pushdown=False)
            # Contract §9.4: ingest with the host's terms request for the embedder's destination, when the case
            # gives one.
            ingest_terms, ingest_limits = (
                (o["ingestTerms"], o.get("termsLimits")) if o.get("ingestTerms") else (None, None)
            )
            if o.get("ingestSeparately"):
                for p in library.packages:
                    single = Library(clock=lambda: now)
                    single.add(p.result)
                    store.ingest(single, ingest_terms, ingest_limits)
                    codes.extend(d.code for d in store.ingest_diagnostics)
            else:
                store.ingest(library, ingest_terms, ingest_limits)
                codes.extend(d.code for d in store.ingest_diagnostics)

            # Members' locations come from the member resolver, so compare normalised paths (separators on Windows).
            def located(targets: Any) -> set[str]:
                return {os.path.normcase(os.path.normpath(os.path.join(root, t))) for t in targets or []}

            def at(result: Any, places: set[str]) -> bool:
                return bool(
                    result.source
                    and result.source.location
                    and os.path.normcase(os.path.normpath(result.source.location)) in places
                )

            allow_at, withhold_at = located(o.get("allow")), located(o.get("withhold"))
            loaded = [p.result for p in library.packages if at(p.result, allow_at)]
            # Contract §9.4: `withhold` names loaded packages whose states the host cannot give when the search asks.
            allowed = [package_state(r) for r in loaded if not at(r, withhold_at)]
            allow_digests = [r.digest for r in loaded if r.digest] if o.get("withhold") else None
            # Contract §9.4: the structure source, packages read into a small library whose structure the hooks see.
            structure = None
            if o.get("structure"):
                structure = Library(clock=lambda: now, overlays=overlays)
                for t in o["structure"]:
                    source_result = read_package(os.path.join(root, t), **read_options)
                    if source_result.valid:
                        structure.add(source_result)
            store_search = Search(
                StoreScope(allowed, lambda: now, o.get("allowUnsignedRelations") is True, structure, allow_digests),
                store,
                audiences=o.get("audiences"),
                allow_unlabelled=o.get("allowUnlabelled") is True,
                hooks=hooks,
                terms_limits=o.get("termsLimits"),
            )
            records = store_search.search(s["query"], **options)
            codes.extend(d.code for d in store_search.diagnostics)
            return {"codes": codes, "records": records, "termsExcluded": terms_excluded_of(store_search.diagnostics)}

        def dense() -> DenseBackend:
            return DenseBackend(library, ConformanceEmbedder(o["embedder"]))

        backend: Any
        if o.get("backend") == "all":
            backend = EveryHitBackend(library)
        elif o.get("backend") == "dense":
            backend = dense()
        elif o.get("backend") == "hybrid":
            h = o.get("hybrid") or {}
            backend = HybridBackend(LexicalBackend(library), dense(), k=h.get("k", 60), weights=h.get("weights"))
        else:
            backend = LexicalBackend(library)
        codes.extend(d.code for d in getattr(backend, "diagnostics", None) or [])
        # Library diagnostics (L): for example two digests for one id@version.
        codes.extend(d.code for d in library.diagnostics.items if d.code.startswith("L"))
        search = Search(
            library,
            backend,
            audiences=o.get("audiences"),
            hooks=hooks,
            allow_unlabelled=o.get("allowUnlabelled") is True,
            terms_limits=o.get("termsLimits"),
        )
        records = search.search(s["query"], **options)
        # Contract §9: the search's own findings, such as S008.
        codes.extend(d.code for d in search.diagnostics)
        return {"codes": codes, "records": records, "termsExcluded": terms_excluded_of(search.diagnostics)}

    result = read_package(os.path.join(root, c["target"]), **read_options)
    codes = [d.code for d in result.diagnostics]
    sidecar_usable = None
    # Encrypted packages §6: the envelope's own index.age, through the same key provider.
    if o.get("envelopeSidecar"):
        env_bound = bind_envelope_sidecar(
            os.path.join(root, c["target"]),
            result,
            decryptor=read_options["decryptor"],
            key_provider=read_options["key_provider"],
            limits=read_options["limits"],
        )
        codes.extend(d.code for d in env_bound.diagnostics)
        sidecar_usable = env_bound.usable
    if o.get("sidecar"):
        bound = bind_sidecar(os.path.join(root, o["sidecar"]), result)
        codes.extend(d.code for d in bound.diagnostics)
        sidecar_usable = bound.usable
    evidence_matched: dict[str, list[Any]] = {}
    evidence_located: dict[str, list[Any]] = {}
    if result.valid:
        for r in Library().add(result).citations():
            if r["evidence"]:
                evidence_matched[r["node"]["path"]] = [e.get("matched") for e in r["evidence"]]
                evidence_located[r["node"]["path"]] = [e.get("located") for e in r["evidence"]]
    out: dict[str, Any] = {
        "valid": result.valid,
        "codes": codes,
        "capabilities": result.capabilities,
        "digest": result.digest,
        "distribution": result.distribution,
        "images": result.images,
        "translations": result.translations,
        "tags": result.tags,
        "apps": result.apps,
        "readingOrder": result.reading_order,
        "datePublished": result.date_published,
        "datePackaged": result.date_packaged,
        "publisher": result.publisher,
        "url": result.url,
        "contributors": result.contributors,
        "localeCoverage": result.locale_coverage,
        "terms": result.terms,
        "issuedCopy": result.issued_copy,
        "evidenceMatched": evidence_matched,
        "evidenceLocated": evidence_located,
        "envelope": result.envelope,
    }
    if sidecar_usable is not None:
        out["sidecarUsable"] = sidecar_usable
    return out


if __name__ == "__main__":
    request = json.loads(sys.stdin.read())
    sys.stdout.write(json.dumps(actual_for(request["root"], request["case"]), ensure_ascii=False))
