"""Diagnostic codes. This table mirrors Reader contract §11, which is normative: codes are the contract,
message prose is not. A change here without the matching spec change is a bug."""

from __future__ import annotations

ERROR = "error"
WARNING = "warning"
INFO = "info"

CODES: dict[str, tuple[str, str]] = {
    "T001_TARGET_NOT_FOUND": (ERROR, "The target does not exist."),
    "T002_MANIFEST_NOT_FOUND": (ERROR, "The target exists but has no moca.json at its root."),
    "T003_ARCHIVE_REJECTED": (ERROR, "An archive or host source broke a safety rule or limit."),
    "P001_UNSUPPORTED_ENTRY": (ERROR, "The package contains a symbolic link or other non-regular file."),
    "P002_UNREADABLE_ENTRY": (ERROR, "A package entry could not be read."),
    "P003_PATH_COLLISION": (ERROR, "Two package paths are equal after Unicode NFC normalisation or case folding."),
    "M001_MANIFEST_INVALID_JSON": (ERROR, "moca.json is not valid UTF-8 JSON."),
    "M002_MANIFEST_SCHEMA": (ERROR, "moca.json does not validate against the manifest schema."),
    "M003_NO_CONTENT": (ERROR, "The package has neither a content node nor a member."),
    "M004_UNKNOWN_KEY": (
        INFO,
        "A top-level manifest key is neither defined by the spec nor a vendor x-<vendor>-<key> key.",
    ),
    "M005_DUPLICATE_MEMBER": (ERROR, "The same member id appears more than once."),
    "M006_VALIDITY_WINDOW_INVALID": (WARNING, "validUntil is not later than validFrom."),
    "M007_UNREGISTERED_URN": (INFO, "The package id uses a URN namespace that is not registered with IANA."),
    "M008_DIGEST_V1_PACKAGE": (
        INFO,
        "The package was written for a mocaVersion before 0.4; digests, pins and attestations made then will not match moca-digest-v2.",
    ),
    "M009_MOCA_VERSION_NEWER": (
        WARNING,
        "The package was written for a newer mocaVersion than this Reader implements; it is read on a best-effort basis.",
    ),
    "M010_IMAGE_INVALID": (
        WARNING,
        "A manifest image is missing, over maxImageBytes, or does not start with the signature of its type. It is left out of the result.",
    ),
    "M011_TRANSLATION_LOCALE_UNDECLARED": (ERROR, "A key of translations is not a tag in locales."),
    "M012_TAG_DUPLICATE": (
        WARNING,
        "Two tags in one list are equal, compared case-insensitively. The repeat is dropped.",
    ),
    "M013_ALT_IMAGE_UNKNOWN": (WARNING, "A translated alt text names no image in images. It is dropped."),
    "M014_READING_ORDER_UNRESOLVED": (
        WARNING,
        "readingOrder does not name an ordered collection with a member list in the package's own structure.ttl. "
        "It is ignored.",
    ),
    "C001_FRONTMATTER_MISSING": (ERROR, "A concept document has no YAML frontmatter (OKF MUST)."),
    "C002_FRONTMATTER_INVALID": (
        ERROR,
        "Frontmatter is not parseable YAML, is not a mapping, repeats a key, uses an alias, or lists two sources with one `id`.",
    ),
    "C003_TYPE_MISSING": (ERROR, "Frontmatter has no non-empty type (OKF MUST)."),
    "C004_RESERVED_FILE_INVALID": (ERROR, "index.md or log.md breaks the OKF reserved-file rules."),
    "C005_FIELD_INVALID": (WARNING, "A frontmatter field does not match the node schema."),
    "C006_EVIDENCE_SOURCE_UNKNOWN": (WARNING, "moca.evidence names a source id that sources[] does not declare."),
    "C007_LINK_UNRESOLVED": (WARNING, "An internal Markdown link does not resolve."),
    "C008_UNSAFE_PATH": (ERROR, "A package-relative path is absolute or escapes the package root."),
    "C009_LOCALE_ORPHAN": (WARNING, "A locale variant has no default-language file."),
    "C010_VALIDITY_WINDOW_INVALID": (WARNING, "moca.valid_until is not later than moca.valid_from."),
    "C011_EVIDENCE_SELECTOR_UNMATCHED": (
        WARNING,
        "An evidence selector does not match the text source file it cites inside the package.",
    ),
    "C012_TRANSLATION_SAME_TAG": (
        WARNING,
        "A translation is tagged with its node's own language; it is ignored, and the default file answers for that "
        "language.",
    ),
    # Encrypted packages (moca-encrypted-package.md)
    "E001_ENCRYPTED_NO_KEY": (
        ERROR,
        "An envelope was not opened: no key provider, no key or a kind of key no stanza uses, or no encryption feature.",
    ),
    "E002_DECRYPTION_FAILED": (ERROR, "A key was supplied for an envelope, but unwrapping or the header MAC failed."),
    "E003_PAYLOAD_CORRUPT": (ERROR, "An envelope's encrypted payload failed authentication or was truncated."),
    "E004_OUTLINE_MISMATCH": (ERROR, "An envelope's outline differs from the decrypted manifest or structure."),
    "E005_ENVELOPE_INVALID": (
        ERROR,
        "An envelope has a missing, repeated or unexpected entry, an encrypted entry that is not stored, or an invalid moca-enc.json.",
    ),
    "E006_AGE_HEADER_INVALID": (
        ERROR,
        "An envelope's age header is malformed or unsupported, over 64 KiB, or breaks the scrypt rules or limit.",
    ),
    "A001_ATTESTATION_MALFORMED": (ERROR, "An attestation file is not a parseable envelope and statement."),
    "A002_ATTESTATION_INVALID": (ERROR, "An attestation failed verification or does not match the package."),
    "A003_ATTESTATION_UNVERIFIABLE": (
        WARNING,
        "An attestation could not be checked because no trust root was supplied.",
    ),
    "A004_ATTESTATION_INDETERMINATE": (WARNING, "Online verification was requested but could not complete."),
    "A006_REVIEW_OUTDATED": (
        WARNING,
        "A review attestation covers a file whose bytes have since changed or been removed.",
    ),
    "A007_REVIEW_DATE_FUTURE": (WARNING, "A review is dated later than the host clock, so it does not count."),
    "A008_PACKAGE_DIGEST_MISMATCH": (
        ERROR,
        "A package attestation names this id and version with a different digest: the content changed after it was signed.",
    ),
    "A009_SIGNATURE_REQUIRED": (ERROR, "The host requires a valid package attestation and the package has none."),
    "A010_SIGNER_NOT_FOR_PACKAGE": (
        ERROR,
        "A package attestation verifies, but its signer has `ids` in the trust root that do not cover this package id.",
    ),
    "A011_SIGNER_SCOPE_WIDE": (
        WARNING,
        "A signer's ids entry in the trust root names no host or path, so it covers every package under a scheme.",
    ),
    "R001_MEMBER_UNRESOLVED": (WARNING, "A member could not be resolved by the host resolver."),
    "R002_MEMBER_DIGEST_MISMATCH": (ERROR, "A resolved member does not match its pinned digest."),
    "R003_MEMBER_CYCLE": (ERROR, "Members form a cycle."),
    "L001_IDENTITY_CONFLICT": (
        ERROR,
        "A library was given a second package with the same id and version but a different digest; the second is refused.",
    ),
    "L002_ISSUED_COPY_DUPLICATE": (
        INFO,
        "A library was given a second issued copy of the same original. The second is not loaded.",
    ),
    "R004_RELATION_UNAUTHORISED": (
        INFO,
        "A supersedes or conflictsWith relation is not authorised by a signer of the package, so it has no effect.",
    ),
    "R005_RELATION_TYPE_UNKNOWN": (
        INFO,
        "A relation type is not a core type, and no profile the package declares defines it. "
        "It is preserved and has no effect.",
    ),
    "F001_PROFILE_UNRECOGNISED": (INFO, "A declared profile is not recognised by this reader."),
    "O001_ONTOLOGY_UNPARSEABLE": (
        WARNING,
        "A structure or overlay file is over the size or triple limit, or is not parseable Turtle.",
    ),
    "O002_CONCEPT_UNDECLARED": (
        WARNING,
        "A concept is used in a relation or node binding but not declared as a skos:Concept.",
    ),
    "O003_REMOTE_REFERENCE": (
        WARNING,
        "An ontology file or concept binding relies on something a Reader would have to fetch or resolve.",
    ),
    "O005_STRUCTURE_CYCLE": (WARNING, "requires, broader or hasPart forms a cycle."),
    "O006_EDITION_GROUP_INVALID": (
        WARNING,
        "An edition group names no member, no edition of its slot as default, or two defaults; the statement is "
        "ignored.",
    ),
    "O007_EDITION_NOT_COVERED": (
        INFO,
        "A slot lists an edition that no signer of its composite covers, so the slot groups it and hides none of its "
        "records.",
    ),
    "S001_SIDECAR_INVALID": (ERROR, "index.json does not validate against the sidecar schema."),
    "S002_SIDECAR_TARGET_MISMATCH": (ERROR, "The sidecar is bound to a different package id or version."),
    "S003_SIDECAR_STALE": (WARNING, "The sidecar digest does not match the package; the sidecar is ignored."),
    "S004_SIDECAR_ITEM_INVALID": (ERROR, "A payload item breaks the addressing rules."),
    "S005_SIDECAR_FORMAT_UNKNOWN": (INFO, "The payload format is not recognised; the sidecar is ignored."),
    "S006_MODEL_MISMATCH": (WARNING, "The host's embedder does not match the index's model; dense search is refused."),
    "S007_NO_VECTORS": (
        WARNING,
        "A loaded package has no vectors a dense backend can search; that package is not searched.",
    ),
    "S008_UPTO_UNRESOLVED": (
        WARNING,
        "A search's upTo is on no loaded package's reading order, neither a member nor a descendant of one. "
        "It limits nothing.",
    ),
    "S009_SIDECAR_ITEMS_REPLACED": (
        INFO,
        "A sidecar built from the publisher's package is bound to an issued copy; the items of the files the issuer "
        "changed were replaced by each file's whole body, without a vector.",
    ),
    "S010_SEARCH_TRUNCATED": (
        WARNING,
        "A search stopped at a bound the host set before limit records passed the gate; better-matching records that "
        "pass may exist.",
    ),
    "S011_STATE_MISSING": (
        WARNING,
        "A store search withheld records because a package state each depends on (its own package's, a composing "
        "package's, or one whose relations act on it) was asked for and not given.",
    ),
    "S012_EDITION_SLOT_EMPTY": (
        INFO,
        "An edition group left out records for its chosen edition, and the search returned nothing from that edition.",
    ),
    "S013_EDITION_SLOTS_DISAGREE": (
        WARNING,
        "Two edition groups that may leave out records chose different editions, so one of them left nothing out.",
    ),
    "S014_LOCALE_TRIMMED": (
        INFO,
        "Locale entries past the 16th, or longer than 35 characters, were dropped from a search.",
    ),
    # Creators' terms (contract §15)
    "U001_TERMS_INVALID": (
        WARNING,
        "A field of terms is malformed. The package stays valid; the field counts as its strictest value when terms "
        "are applied.",
    ),
    "U002_TERMS_LOOSENED": (
        WARNING,
        "A terms.nodes entry, or a composing package, is looser than the package for a permission; the stricter value "
        "stands.",
    ),
    "U003_TERMS_UNKNOWN_VALUE": (
        WARNING,
        "A terms field has a value this version does not know. It is exposed, and counts as its strictest value when "
        "terms are applied.",
    ),
    "U004_TERMS_EXCLUDED": (INFO, "A search's terms request removed records; the finding counts them by reason."),
}

# Codes that are no longer emitted. Codes are never reused.
RETIRED_CODES = ("A005_SKILLS_WITHHELD", "K001_SKILL_INVALID", "O004_STRUCTURE_VIEW_MISMATCH")


def default_severity(code: str) -> str:
    if code not in CODES:
        raise KeyError(f"unknown diagnostic code {code}")
    return CODES[code][0]
