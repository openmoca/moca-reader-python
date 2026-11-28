"""Citation records and the default retrieval policy (Reader contract §7 and §8).

A citation record is a dict valid against citation-record.schema.json: the same JSON in every Reader.
"""

from __future__ import annotations

import copy
import math
from collections.abc import Callable
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, overload

from ._js import effective_window, get, js_string, timestamp, truthy, utf16_key
from .audience import audience_of
from .content import ContentNode, Representation, sources_by_id
from .digest import utf8
from .inherit import inherited, source_of
from .locale import locale_list, lookup, representation_tag
from .reviews import review_status_of
from .terms import UNSET, rights_of

if TYPE_CHECKING:
    from .reader import PackageResult

CitationRecord = dict[str, Any]
RelationIndex = tuple[dict[str, list[str]], dict[str, list[str]]]  # superseded, contested


def passes_default_policy(record: CitationRecord) -> bool:
    """In force, not superseded, not deprecated (Reader contract §8)."""
    trust = record["trust"]
    return bool(trust.get("inForce")) and not trust.get("superseded") and trust.get("status") != "deprecated"


@overload
def pick_representation(node: ContentNode, locale: Any) -> Representation: ...


@overload
def pick_representation(node: Any, locale: Any, eligible: Callable[[Any], bool]) -> Any: ...


def pick_representation(node: Any, locale: Any, eligible: Callable[[Any], bool] | None = None) -> Any:
    """Package spec §5.4: the representation of a node chosen for a locale (a tag or a priority list).

    Each representation is tagged (the default one with the node's language), and the default is the fallback; when
    the default is not a candidate, the candidate with the lowest tag is (contract §9.2 step 5.4). With ``eligible``,
    only the representations it keeps are candidates, and None is returned when it keeps none.
    """
    reps = [r for r in node.representations if eligible(r)] if eligible is not None else list(node.representations)
    fallback = next((r for r in reps if r.locale is None), None)
    if fallback is None:
        fallback = _lowest_tag(node, reps)
    if not locale_list(locale):
        return fallback
    found = lookup([(representation_tag(node, r), r) for r in reps], locale)
    return found if found is not None else fallback


def _lowest_tag(node: Any, reps: list[Any]) -> Any:
    """The representation with the lowest tag, compared lower-cased by code unit; None for none."""
    best: Any = None
    best_tag = b""
    for rep in reps:
        tag = utf16_key((representation_tag(node, rep) or "").lower())
        if best is None or tag < best_tag:
            best, best_tag = rep, tag
    return best


def _declared(value: Any) -> dict[str, str]:
    out = {"by": js_string(value.get("by"), "by" in value) if isinstance(value, dict) else "undefined"}
    at = get(value, "at")
    if truthy(at):
        out["at"] = js_string(at)
    return out


def _date_or_none(value: Any) -> Any:
    """A frontmatter or manifest date that parses, or None."""
    if value is None or value == "":
        return None
    return None if math.isnan(timestamp(value)) else value


def _generated(value: Any) -> dict[str, str]:
    """Reader contract §7: ``generated``, with ``model`` kept when it is a non-empty string."""
    out = _declared(value)
    model = value.get("model")
    if isinstance(model, str) and model != "":
        out["model"] = model
    return out


def _has_actor(entry: Any) -> bool:
    """An OKF ``generated`` or ``verified`` entry that names its actor."""
    return isinstance(entry, dict) and entry.get("by") is not None and js_string(entry["by"]) != ""


def citation_for(
    result: PackageResult,
    node: ContentNode,
    rep: Representation,
    now: datetime | None = None,
    index: RelationIndex | None = None,
    text: str | None = None,
) -> CitationRecord:
    """Builds one citation record."""
    manifest = result.manifest
    fm = rep.frontmatter
    moca = fm["moca"] if isinstance(fm.get("moca"), (dict, list)) else {}
    moca = moca if isinstance(moca, dict) else {}
    key = f"{js_string(manifest.get('id'))}@{js_string(manifest.get('version'))}"
    # Package spec §4.4: the node's window is the intersection of the package's and its own. A bound that does not
    # parse, or a window whose end is not after its start, is ignored: it never takes a node out of force.
    # Package spec §5.4: a translation takes the bounds and status it does not write from its default file. A window
    # made of one bound of its own and one inherited fails closed when it is empty, so an inherited end that has
    # passed retires the translation whatever its own start.
    mixed = (source_of(node, rep, "valid_from") is rep) != (source_of(node, rep, "valid_until") is rep)
    valid_from, valid_until, from_at, until_at = effective_window(
        manifest.get("validFrom"),
        manifest.get("validUntil"),
        inherited(node, rep, "valid_from"),
        inherited(node, rep, "valid_until"),
        closed=mixed,
    )
    status = inherited(node, rep, "status")
    t = (now or datetime.now(UTC)).timestamp() * 1000
    superseded_by = list(index[0].get(key, [])) if index else []
    # Package spec §5.4: a translation takes stale_after and moca.contested_by from its default file unless it
    # writes them.
    contests = inherited(node, rep, "contested_by")
    contested_by = [
        *(contests if isinstance(contests, list) else []),
        *(index[1].get(key, []) if index else []),
    ]
    sources: dict[Any, Any] = sources_by_id(fm)

    package: dict[str, Any] = {
        "id": manifest.get("id"),
        "version": manifest.get("version"),
        "digest": result.digest,
        "signed": len(result.signers) > 0,
    }
    if result.signers:
        package["signers"] = list(result.signers)
    # Attestations §7.1: an issued copy names its original digest and issuers.
    if result.issued_copy is not None:
        package["issuedCopy"] = {
            "originalDigest": result.issued_copy["originalDigest"],
            "issuers": list(result.issued_copy["issuers"]),
        }
    # Package spec §4.12: informative, as written.
    if result.date_published is not None:
        package["datePublished"] = result.date_published
    if result.date_packaged is not None:
        package["datePackaged"] = result.date_packaged

    node_part: dict[str, Any] = {
        "id": f"{js_string(manifest.get('id'))}#{node.path}",
        "ref": f"{key}#{node.path}",
        "path": node.path,
    }
    # Package spec §5.4: a translation's own tag, or the node's language for the default file.
    tag = representation_tag(node, rep)
    if truthy(tag):
        node_part["locale"] = tag
    node_part["type"] = fm.get("type")
    if isinstance(fm.get("title"), str):
        node_part["title"] = fm["title"]
    if isinstance(fm.get("description"), str):
        node_part["description"] = fm["description"]
    if isinstance(fm.get("tags"), list):
        node_part["tags"] = [x for x in fm["tags"] if isinstance(x, str)]
    if rep.sha256:
        node_part["digest"] = f"sha256:{rep.sha256}"
    if result.issued_copy is not None and rep.file in result.issued_copy["changedFiles"]:
        node_part["issuedChange"] = True
    # Package spec §4.12: the node's own date, never the package's; absent when it does not parse.
    date_published = moca.get("date_published")
    if isinstance(date_published, str) and _date_or_none(date_published) is not None:
        node_part["datePublished"] = date_published
    # Package spec §4.13: the node's own credits, never the package's.
    if rep.contributors is not None:
        node_part["contributors"] = copy.deepcopy(rep.contributors)
    # Contract §7: the node's licence and copyright, from its terms.nodes entry or the package's.
    terms = result.terms or {}
    node_part.update(
        rights_of(
            terms.get("declared", UNSET),
            terms.get("problems"),
            manifest.get("license") if result.distribution is not None else None,
            node.path,
        )
    )
    # Package spec §5.7: the valid media descriptions, in order.
    if rep.media:
        node_part["media"] = [d.to_json() for d in rep.media]
    # Package spec §5.7: the timed text tracks that stand.
    if rep.tracks:
        node_part["tracks"] = [dict(t) for t in rep.tracks]

    verified = fm.get("verified")
    verified_list = verified if isinstance(verified, list) else [verified] if truthy(verified) else []
    generated = fm.get("generated")
    trust: dict[str, Any] = {
        "status": status if status in ("draft", "stable", "deprecated") else "stable",
        # An entry with no actor (`by`) is dropped rather than reported as "undefined".
        "generated": _generated(generated) if _has_actor(generated) else None,
        "declaredVerified": [_declared(v) for v in verified_list if _has_actor(v)],
        "attestedReviews": [
            {**_review_json(r), "packageVerified": bool(result.signers)}
            for r in result.reviews_by_file.get(rep.file, [])
        ],
        "reviewStatus": review_status_of(result.reviews_by_file.get(rep.file), bool(result.signers)),
    }
    stale_after = _date_or_none(inherited(node, rep, "stale_after"))
    if truthy(stale_after):
        trust["staleAfter"] = js_string(stale_after)
    if truthy(valid_from):
        trust["validFrom"] = js_string(valid_from)
    if truthy(valid_until):
        trust["validUntil"] = js_string(valid_until)
    trust["stale"] = t >= timestamp(stale_after) if truthy(stale_after) else False
    trust["inForce"] = (from_at is None or t >= from_at.timestamp() * 1000) and (
        until_at is None or t < until_at.timestamp() * 1000
    )
    trust["superseded"] = len(superseded_by) > 0
    if superseded_by:
        trust["supersededBy"] = superseded_by
    trust["contested"] = len(contested_by) > 0
    if contested_by:
        trust["contestedBy"] = contested_by

    evidence: list[dict[str, Any]] = []
    for i, e in enumerate(moca["evidence"] if isinstance(moca.get("evidence"), list) else []):
        if not truthy(e) or not isinstance(e, (dict, list)):
            continue
        source_key = get(e, "source")
        hashable = isinstance(source_key, (str, int, float, bool))
        if hashable and source_key in sources:
            source = sources[source_key]
        else:
            source = {"id": source_key} if isinstance(e, dict) and "source" in e else {}
        entry: dict[str, Any] = {"source": source}
        if truthy(get(e, "selector")):
            entry["selector"] = get(e, "selector")
        if truthy(get(e, "note")):
            entry["note"] = get(e, "note")
        check = rep.evidence_checks[i] if i < len(rep.evidence_checks) else None
        matched = check.matched if check is not None else None
        if matched is not None:
            entry["matched"] = matched
        # Contract §7: where a refined quote is spoken, cue-precise.
        if check is not None and check.located is not None:
            entry["located"] = dict(check.located)
        evidence.append(entry)

    record: CitationRecord = {
        "package": package,
        "node": node_part,
        "span": {"start": rep.body_offset, "end": rep.body_offset + len(utf8(rep.body))},
        "trust": trust,
        "evidence": evidence,
    }
    if rep.concepts:
        record["concepts"] = list(rep.concepts)
    label, invalid = audience_of(node, rep)
    if label is not None:
        record["audience"] = label
    if invalid:
        record["audienceInvalid"] = True
    if result.profiles:
        record["profiles"] = list(result.profiles)
    if text is not None:
        record["text"] = text
    return record


def _review_json(review: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"reviewer": review.reviewer, "reviewedAt": review.reviewed_at, "outcome": review.outcome}
    if review.signer is not None:
        out["signer"] = review.signer
    if review.scope is not None:
        out["scope"] = review.scope
    if getattr(review, "file_changed", False):
        out["fileChanged"] = True
    return out
