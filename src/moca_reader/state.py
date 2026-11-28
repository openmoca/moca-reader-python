"""Package states (Reader contract §9.4): what a store search needs, per package, to recompute every field of a
stored citation record that depends on the library or the trust root, without loading the package."""

from __future__ import annotations

import math
import re
from datetime import datetime
from typing import TYPE_CHECKING, Any

from ._js import get, timestamp
from .availability import file_summary
from .composition import composition_of
from .inherit import inherited
from .locale import representation_tag
from .relations import relation_index_of
from .reviews import review_status_of

if TYPE_CHECKING:
    from .reader import PackageResult


class _Review:
    def __init__(self, outcome: str, file_changed: bool = False) -> None:
        self.outcome = outcome
        self.file_changed = file_changed


def package_state(result: PackageResult) -> dict[str, Any]:
    """A package's state, as plain JSON a host can keep beside its store."""
    from .reader import terms_source_of

    contests: dict[str, list[Any]] = {}
    for node in result.nodes:
        for rep in node.representations:
            # Package spec §5.4: a translation's contests are its default file's unless it writes its own.
            listed = inherited(node, rep, "contested_by")
            if isinstance(listed, list) and listed:
                contests[rep.file] = list(listed)
    reviews = {
        path: [
            {
                "reviewer": r.reviewer,
                "reviewedAt": r.reviewed_at,
                "outcome": r.outcome,
                **({"signer": r.signer} if r.signer is not None else {}),
                **({"scope": r.scope} if r.scope is not None else {}),
                **({"fileChanged": True} if r.file_changed else {}),
            }
            for r in entries
        ]
        for path, entries in result.reviews_by_file.items()
    }
    manifest = result.manifest
    state: dict[str, Any] = {"digest": result.digest, "id": manifest.get("id"), "version": manifest.get("version")}
    if isinstance(manifest.get("language"), str):
        state["language"] = manifest["language"]
    # Package spec §4.4 and §7.4: the package's own window, so a store search knows whether a composite folds.
    if isinstance(manifest.get("validFrom"), str):
        state["validFrom"] = manifest["validFrom"]
    if isinstance(manifest.get("validUntil"), str):
        state["validUntil"] = manifest["validUntil"]
    # Package spec §7.4: what its files can return, so a store search chooses only among editions it can return.
    state["files"] = file_summary(result)
    # Contract §9.4: the files of each node with more than one, so a store search chooses one per node as a library
    # does.
    state["representations"] = _representations_of(result)
    # Package spec §5.3: the nodes whose default file gives its own language, so a stored record's file is known.
    languages = _node_languages(result)
    if languages:
        state["nodeLanguages"] = languages
    state.update(
        {
            "relations": manifest.get("relations") if isinstance(manifest.get("relations"), list) else [],
            "relationScopes": list(result.relation_scopes),
            "signers": list(result.signers),
            "reviews": reviews,
            "contests": contests,
        }
    )
    if result.issued_copy is not None:
        state["issuedCopy"] = {
            "originalDigest": result.issued_copy["originalDigest"],
            "issuers": list(result.issued_copy["issuers"]),
            "changedFiles": list(result.issued_copy["changedFiles"]),
        }
    if result._reading_order is not None:
        state["readingOrder"] = result._reading_order.to_state()
    # Contract §9.4: the bindings by composition, so a store search filters and limits members as a library does.
    composition = composition_of(result)
    if composition:
        state["composition"] = composition
    # Contract §15.3: what resolving the package's terms needs, so a store search applies a terms request too.
    terms = terms_source_of(result)
    if terms is not None:
        state["terms"] = terms
    return state


def _representations_of(result: PackageResult) -> dict[str, list[dict[str, Any]]]:
    """Contract §9.4: path -> the node's representations, the default first, for each node with more than one.

    Each is ``{tag, default}``, ``tag`` absent when the file has none, with what steps 5.2 and 5.3 of the gate read:
    ``status``, ``validFrom`` and ``validUntil`` (the window the file ends up with) and ``audience`` (or
    ``audienceInvalid``), as its citation record carries them.
    """
    from .citation import citation_for

    out: dict[str, list[dict[str, Any]]] = {}
    for node in result.nodes:
        if len(node.representations) < 2:
            continue
        listed: list[dict[str, Any]] = []
        for rep in node.representations:
            record = citation_for(result, node, rep)
            trust = record["trust"]
            entry: dict[str, Any] = {}
            tag = representation_tag(node, rep)
            if tag:
                entry["tag"] = tag
            if rep.locale is None:
                entry["default"] = True
            entry["status"] = trust["status"]
            if trust.get("validFrom"):
                entry["validFrom"] = trust["validFrom"]
            if trust.get("validUntil"):
                entry["validUntil"] = trust["validUntil"]
            if "audience" in record:
                entry["audience"] = record["audience"]
            if record.get("audienceInvalid"):
                entry["audienceInvalid"] = True
            listed.append(entry)
        out[node.path] = listed
    return out


def _node_languages(result: PackageResult) -> dict[str, str] | None:
    """Package spec §5.3: path -> language for each node whose default file sets moca.language; None for none."""
    language = get(result.manifest, "language")
    out = {n.path: n.language for n in result.nodes if isinstance(n.language, str) and n.language != language}
    return out or None


class StoredRepresentation:
    """A file a state lists for a node (contract §9.4), as the lookup sees it."""

    def __init__(self, entry: dict[str, Any]) -> None:
        self.entry = entry
        tag = entry.get("tag")
        self.locale: str | None = None if entry.get("default") is True else tag if isinstance(tag, str) else None


class StoredNode:
    """A node as the lookup sees it, from a state's list of its representations (contract §9.4)."""

    def __init__(self, language: str | None, representations: list[StoredRepresentation]) -> None:
        self.language = language
        self.representations = representations


def stored_node(state: Any, path: Any) -> StoredNode | None:
    """A node from a state's list of its representations; None when the state lists none for the path (one
    representation, or a state from before 0.8.0)."""
    files = state.get("representations") if isinstance(state, dict) else None
    if not isinstance(files, dict) or not isinstance(path, str) or not isinstance(files.get(path), list):
        return None
    listed = [f for f in files[path] if isinstance(f, dict)]
    language = next((f.get("tag") for f in listed if f.get("default") is True), None)
    return StoredNode(language if isinstance(language, str) else None, [StoredRepresentation(f) for f in listed])


def _file_of(record: dict[str, Any], state: dict[str, Any]) -> str:
    """The node file a record cites, from its path and locale: the default file when the locale is its node's
    language."""
    path, locale = record["node"]["path"], record["node"].get("locale")
    languages = state.get("nodeLanguages")
    own = languages[path] if isinstance(languages, dict) and path in languages else state.get("language")
    if not locale or locale == own:
        return f"content/{path}"
    stem = re.sub(r"(?ai)\.md\Z", "", path)
    return f"content/{stem}.{locale}.md"


def state_index(
    states: dict[str, dict[str, Any]], allow_unsigned_relations: bool = False
) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """The relation index over a set of package states."""
    return relation_index_of(list(states.values()), allow_unsigned_relations)


def refresh_record(
    record: dict[str, Any],
    now: datetime,
    states: dict[str, dict[str, Any]],
    index: tuple[dict[str, list[str]], dict[str, list[str]]],
) -> dict[str, Any] | None:
    """A stored record with every library- and trust-dependent field recomputed; None when its package is not
    among the states."""
    state = states.get(record.get("package", {}).get("digest"))
    if state is None:
        return None
    t = now.timestamp() * 1000
    trust = dict(record["trust"])

    def at(value: Any) -> float:
        v = timestamp(value)
        return v if not math.isnan(v) else math.nan

    trust["stale"] = t >= at(trust["staleAfter"]) if trust.get("staleAfter") else False
    trust["inForce"] = (not trust.get("validFrom") or t >= at(trust["validFrom"])) and (
        not trust.get("validUntil") or t < at(trust["validUntil"])
    )
    key = f"{state['id']}@{state['version']}"
    file = _file_of(record, state)
    superseded_by = index[0].get(key, [])
    contested_by = [*(state.get("contests") or {}).get(file, []), *index[1].get(key, [])]
    trust["superseded"] = bool(superseded_by)
    trust.pop("supersededBy", None)
    if superseded_by:
        trust["supersededBy"] = list(superseded_by)
    trust["contested"] = bool(contested_by)
    trust.pop("contestedBy", None)
    if contested_by:
        trust["contestedBy"] = contested_by
    signed = bool(state.get("signers"))
    reviews = (state.get("reviews") or {}).get(file, [])
    trust["attestedReviews"] = [{**r, "packageVerified": signed} for r in reviews]
    trust["reviewStatus"] = review_status_of(
        [_Review(r["outcome"], r.get("fileChanged") is True) for r in reviews], signed
    )
    package = {**record["package"], "signed": signed}
    package.pop("signers", None)
    if signed:
        package["signers"] = list(state["signers"])
    # Attestations §7.1: whether the copy is bound to its publisher depends on the trust root, so it comes from the state.
    issued = state.get("issuedCopy")
    package.pop("issuedCopy", None)
    node = {**record["node"]}
    node.pop("issuedChange", None)
    if isinstance(issued, dict):
        package["issuedCopy"] = {"originalDigest": issued["originalDigest"], "issuers": list(issued["issuers"])}
        if file in (issued.get("changedFiles") or []):
            node["issuedChange"] = True
    return {**record, "package": package, "node": node, "trust": trust}
