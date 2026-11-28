# Changelog

All notable changes to `moca-reader`. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## Unreleased: 0.8.0

For moca-spec 0.8.0: content in more than one language, and store states. `MOCA_VERSION` is `0.8`.

### Added

- **A locale list** (package spec §5.4): `search(locale=...)` takes a tag or a priority list. Each entry, then each
  truncation of it, finds an exact tag, else the lowest tag that starts with it; an entry that names a script never
  matches another script. At most 16 entries of at most 35 characters are kept; the rest are dropped and counted in
  `S014_LOCALE_TRIMMED` (info), which never names them. New module `moca_reader.locale`.
- **`locale_mode`** (contract §9): `"choose"` (the default), `"first"` (records in the first matching entry's
  language first, then the next, stably; the search reads at most 1,000 candidates unless the host sets
  `max_candidates`, and reaching the bound is `S010`) or `"only"` (records in a listed language only).
- **Edition groups** (package spec §7.4): a composite's `structure.ttl` can group its members as editions of one
  slot (`schema:workExample`, `moca:defaultEdition`). With a locale, a search keeps one edition per slot, chosen
  among the editions it can return; `editions="all"` keeps every one. `library.structure.editions(iri)` and
  `choose_edition(iri, locale)` (contract §10). New codes `O006`, `O007`, `S012`, `S013`. New modules
  `moca_reader.editions` and `moca_reader.availability`.
- **Store states** (contract §9.4): a package state carries the package's window, a summary of what its files can
  return, each node's representations and node languages, so a store search chooses languages and editions as a
  library search does. `StoreScope(allow=...)` names loaded packages; one with no state withholds every record and
  reports `S011_STATE_MISSING`.
- **Caption tracks** (package spec §5.7): `moca.tracks` lists WebVTT tracks for a node's media, each with its
  language, kind and label. Citation records carry the tracks that stand; the others are reported (`C005`, `C006`).
- **A node's own language** (package spec §5.3): a default file's `moca.language` tags its node. A translation with
  the node's own tag is ignored (`C012_TRANSLATION_SAME_TAG`).
- **Coverage** (Reader interface §4): `PackageResult.locale_coverage`, for each language how many nodes come in it,
  and of how many.
- Relation types `translationOf` and `editionOf`, which only report. `A011_SIGNER_SCOPE_WIDE` for a trust-root
  `ids` entry that names no host or path.

### Changed

- A translation inherits its default file's `moca.concepts`, `status`, `stale_after`, `moca.valid_from`,
  `moca.valid_until` and `moca.contested_by` when it writes none, each key on its own, as it already did
  `moca.audience` (package spec §5.4). New module `moca_reader.inherit`.
- A retired translation falls back as a missing one does (contract §9.2 step 5.4).
- The vendored schemas follow moca-spec 0.8.0.

## [0.7.0] - 2026-11-15

For moca-spec 0.7.0 ([moca-spec#5](https://github.com/openmoca/moca-spec/issues/5) and
[moca-spec#7](https://github.com/openmoca/moca-spec/issues/7) and
[moca-spec#8](https://github.com/openmoca/moca-spec/issues/8) and
[moca-spec#9](https://github.com/openmoca/moca-spec/issues/9)).

### Added (creators' terms: package spec §4.14, Reader contract §15)

- `PackageResult.terms`: the manifest's `terms` exactly as written (`declared`), their problems with each field's path
  (`problems`), and `authority`: `packager` when a package attestation verifies, otherwise `unverified`, never from
  fields the signer writes. Defaults are never filled in. Terms problems are warnings and the package stays valid:
  `U001_TERMS_INVALID`, `U003_TERMS_UNKNOWN_VALUE`, and `U002_TERMS_LOOSENED` for a `nodes` entry looser than the
  package.
- Resolving: platform, package, node, composite, host; a level applies only when it is as strict or stricter, and
  each resolved field records the level that decided it (`decidedBy`). A malformed or unknown value, and a malformed
  container (`ai`, `ai.allowed`, `rights`, `rights.export`, `nodes` or one of its entries), count as the strictest.
  A composing package's terms apply to a member only when its signers' ids cover the member id, as for `upTo`, or
  the host allows unsigned relations.
- The terms gate: `Search(terms_limits=...)` (the host's floors) and `search(terms=...)` (the host's request:
  `ai` with `destination`, `conditions` and `use`; `rating` with `explicit`, `schemes`, `allowUnrated` and
  `acceptFeedRatings`). Without a request, terms remove nothing. With one, records the terms do not allow are
  removed and counted by reason in `U004_TERMS_EXCLUDED` (info), and kept records carry `terms`: the authority,
  the resolved `ai` fields, the rating, and `rights.export`. A rating request with a member this version does not
  know removes every record. Package states carry `terms`, so a store search applies them too.
- Rights: `rights.export.allowed` resolves from the package and its composites (platform default true);
  citation records carry `node.license` and `node.copyright` from the node's `terms.nodes` entry, else the
  package's (`license`, `terms.rights.copyright`), skipping a value with a terms problem. A copyright year range
  must not end before it starts (`U001`).
- `PackageResult.date_packaged` and `package.datePackaged` on records (package spec §4.12, informative).
- `trust.generated.model` on records, when the node's `generated.model` is a string.
- `terms_request(destination, conditions, terms)`: a terms request for an app that hands records to a model, `ai`
  at `provider` unless the app declares `device` or `host`.
- The LangChain and LlamaIndex retrievers apply a terms request to every search by default: destination `provider`,
  unless the app declares `destination="device"` or `"host"`; `conditions` and `terms` (a rating request, say) add
  to it.

### Added (what the terms gate covers: Reader contract §9.4, §10, §15.3–15.4; moca-spec ADR-0041)

Everything a Reader hands to a model now goes through the creator's terms: records, structure labels and
definitions, text sent for embedding, and what is said about packages.

- `ai.allowed.mention`: whether a model that may not receive a work may be told it exists. Platform default
  `true`; it resolves like every `allowed.*` field, so the stricter value applies whatever its authority. Package
  level only: in a `nodes` entry it is `U003` and has no effect. A malformed value or container fails closed.
- Closed and hidden: a package is closed for a request when its package-level resolved terms fail the `ai` test
  for the request's destination and conditions (`closedBy` names the reason); it is hidden when it is closed and its
  `mention` is `false`. A use never closes a package. `moca_reader.terms.closure_of`; `moca_reader.terms_gate`
  holds the view that search, ingest, the structure operations and the catalogue share.
- `Library.catalogue(terms, audiences=, allow_unlabelled=, include_all=, terms_limits=)`: what a model may be told
  about the loaded packages. An open package's entry has its id, version, title, description, publisher's name,
  `signed`, tags and the members that have their own entry; a closed one's has exactly `id`, `version`, `title`,
  `publisher`, `signed` and `closedBy`. A hidden package, one outside the audience set or the default retrieval
  policy, and one whose own rating the request's rating gate removes have no entry.
- `Library.structure_for(terms, terms_limits)`: the structure operations over the packages not closed for the
  request, and the overlays.
- `MemoryStoreBackend.ingest(library, terms=, terms_limits=)`: with a terms request (`{"destination",
  "conditions"}`, the use `embed`), units the gate removes are never sent to the embedder or stored, and
  `ingest_diagnostics` holds `U004`. Without one, every unit is ingested, as before. `ingest_terms(destination,
  conditions)` builds the request.
- `U004_TERMS_EXCLUDED` carries `excluded` (removed records by reason) and `hidden` (how many came from hidden
  packages). In a record from a search with a terms request, `trust.supersededBy` and `trust.contestedBy` leave out
  ids of hidden packages.
- `Library.search` takes `terms` and `terms_limits`, as `Search` does.
- The LangChain and LlamaIndex packages: `ingest(store, library, destination=, conditions=, terms_limits=)` always
  passes a terms request, `provider` unless the app declares `device` or `host`. `terms_request` refuses an `ai`
  part that is not an object, so a retriever never searches without one.
- Vendored `terms.schema.json`, `citation-record.schema.json` and the new `catalogue-entry.schema.json`.
- The conformance adapter supports `options.ingestTerms`, `options.terms` on structure cases, `termsExcluded` and the
  `catalogue` case kind.
- Content embedded before this version may include text a creator closed to your embedder's destination. Re-ingest
  with a terms request, or remove those packages' records (`MemoryStoreBackend.remove(digest)`).

### Changed (moca-spec 0.7.0)

- Search de-duplication is keyed on the node, the locale and the whole span, start and end (contract §9.2).
- `datePackaged` and `terms` are known manifest members (no `M004`); a manifest that is JSON but not an object is
  `M002`, and nothing more is read.
- Vendored schemas match moca-spec 0.7.0, including the new `terms.schema.json`.

### Security (moca-spec 0.7.0 hardening, Reader contract §3, attestations §6–§7)

- Zip archives: exactly one end-of-central-directory record ending the file; no Zip64 or multi-disk archives; a
  central directory that holds what it declares; local headers where the directory says, with the same name and
  method. Otherwise `T003`. Names come from the central directory; the Info-ZIP Unicode path extra field is ignored.
  An entry `zipfile` cannot read, such as an encrypted one, is `P002`. An archive read by path is read into memory
  once and its file closed.
- Signer binding: a trust-root entry with `ids` signs only the packages those ids cover; otherwise
  `A010_SIGNER_NOT_FOR_PACKAGE` and the package is not signed by it.
- At most 256 attestation files of at most 1 MiB each (`maxAttestations`, `maxAttestationBytes`) and 16 signature
  entries per envelope; over either, `A001`.
- `structure.ttl`: each member list is walked once, and the cells reached from every `skos:memberList` count toward
  `maxTriples` (`O001`).
- Malformed input is reported, never raised: JSON (`moca.json`, attestations and their statements, `moca-enc.json`,
  a sidecar's `index.json` and payload lines) and frontmatter nested more than 64 levels deep, counting the outermost
  object or mapping, are malformed with the code each file has for text that does not parse (contract §3);
  numeric character references of any length are read; dates within a day of year 1 or 9999 are read; an envelope
  entry that cannot be read is `P002`, a sidecar entry `S001`.
- Linear scans of package text: Markdown link targets, the Markdown and HTML evidence normalisers and WebVTT cue
  tags no longer take time growing with the square of a line's or a source's length.
- Directory sources never follow a symbolic link at any step of a path, including one swapped in after listing.
- Frontmatter tags outside the YAML 1.2 core schema are refused (`C002`).
- Front matter: every parser error is a diagnostic. Any error from the YAML library is `C002`. As a backstop, an
  error no check foresaw while reading a member leaves that member unresolved with one `R001`, and one while
  reading the package ends the read with one `P002`; `read_package` returns a result in both cases.
- JSON nesting check: one pass. The check before each JSON parse looks at each character once.
- Structure: nesting is limited to 64 levels, fixed. Each blank-node property list or collection in `structure.ttl`
  (and a host overlay) is one level, counted by the Turtle parser itself as it reads, so a bracket in an IRI, a
  string, a comment or a name never counts. Past the limit the file is `O001`. The parse runs on a thread of its
  own, so whether 64 levels are read never depends on the caller's stack.
- Structure: prefix declarations are found in one pass. `structure.ttl` and host overlays are read a line at a time,
  and white space across several lines is read once.

### Added (credits: package spec §4.13)

- `PackageResult.publisher`, `url` and `contributors`, as written, when the package is valid; citation records carry
  `node.contributors` from a node's `moca.contributors`. A credit's image is checked as a manifest image (`M010`)
  and left out when it fails. Credits are labels, not proof. Vendored manifest, node and citation-record schemas
  updated; `publisher` as a string now fails the schema (`M002`).

### Changed (alternative labels and ingress narrowing: package spec §5.6, Reader contract §9.2, §9.4)

- `skos:altLabel` is read: concepts carry `altLabels` by language, in the order read, each once; the default
  ontology-guided ingress matches a preferred or an alternative label, as written.
- Concepts or a scope an ingress hook sets now narrow the search under composition and with backends that have no
  pushdown: resolved hits are narrowed after the backend, before the egress hook and the gate, on every round.
- A store search takes a structure source (`StoreScope.structure`): a library whose structure the hooks see and `scope` follows.

### Changed (filters come before the limit: Reader contract §9.2)

- `Search.search` returns the best `limit` records that pass the gate, however far down the unfiltered ranking they
  are. The fixed cap of 200 candidates is gone: it asks the backend again, doubling the request, until `limit` records
  pass or the backend returns fewer hits than asked. An egress hook runs again on each larger candidate list.
- New argument `max_candidates` on `Search`: the host's bound on one call. A call it stops reports
  `S010_SEARCH_TRUNCATED` (warning) in `search.diagnostics`. None by default.
- `LexicalBackend` and `MemoryStoreBackend` score over every representation of the loaded packages, then apply the
  filters, so a pushed-down filter never changes a score. The lexical and dense backends also apply the search's own
  check for `upTo` and for concepts bound by composition (`filters["accept"]`), so such a search usually needs one
  request.
- `HybridBackend` fuses each backend's whole ranking before filters, and keeps it for the rest of one search call;
  `DenseBackend` embeds a query once however often it is asked again.

### Added (podcast and video series content: package spec §4.12, §5.6, §5.7, §7.1–§7.3; sidecar spec §5)

- Media descriptions (`moca.media`): validated (`C005`, `C006`), exposed as `node.media`, never fetched. A time range
  that cites hosted media is checked against its `transcript` and counts toward `self-contained-evidence`.
- Time ranges must also end within the media: at or before the latest cue end, or the declared duration when later.
- `datePublished` on the result and `package.datePublished` on records; the node's own `node.datePublished`.
- Binding by composition: a composing package's structure binds its resolved members' records for `concepts`,
  `scope`, `upTo` and the structure operation `nodes()`; `upTo` limits the members of a package whose reading
  order places it. Package states carry `composition`, so store searches agree. With bindings loaded, the `concepts` filter is applied in the gate only.
- `isPartOf` is a core relation type; `R005_RELATION_TYPE_UNKNOWN` (info) for other undefined types.
- An issued copy matches a member pin, and binds the publisher's sidecar, through its verified original digest. Items of
  changed files are replaced by whole-body chunks without vectors (`S009_SIDECAR_ITEMS_REPLACED`).
- Alternate media (package spec §5.7): `alternateOf` and `sync` in `moca.media`, validated (`C005` for an
  invalid alternate) and carried in `node.media`. A time range on an alternate with no transcript is checked through its
  reference's transcript. `map_time(record, from_source, to_source, t)` maps a moment between alternates.
- `maxMembers` defaults to 4,096 (was 256).
- A refined quote is located in linear time (one Knuth-Morris-Pratt pass, constant-time spans); `located` runs from
  the earliest start to the latest end of the touched cues; white space means the five ASCII characters.
- An open-ended range on an alternate runs to the end of its stretch, and a range must end within the alternate's own
  duration. A repeat of a member id (M005) is not resolved. `.inf`, `.nan` and numbers too large to be finite are
  neither numbers nor strings.
- A media time range may carry a `TextQuoteSelector` as its `refinedBy` (contract §7): it matches when the range does
  and the quote is in the cues the range covers, white space collapsed. `evidence[].located` gives the cue-precise
  span, the shortest of several occurrences, also through alternates.
- A composer's reading order limits a member only when the composer's signers' `ids` cover the member's `id`, or the
  host sets `allowUnsignedRelations` (contract §9).
- Contract §3: a member met more than once in one read is resolved and read once, and shared; it counts once.
  New limit `maxMemberBytes` (1 GiB) on the bytes of all the members one read reads. A reading order is walked once,
  and bindings by composition keep only direct bindings and the links above them, so both take linear work. Package
  states carry that form.
- `upTo` limits a member's records by their own concepts on every composer's reading order, bound by composition
  or not.
- A source whose `id` is not a string has no `id` in every lookup.
- `Library.search` takes `up_to`.
- Frontmatter whose `sources` has two entries with the same `id` is `C002_FRONTMATTER_INVALID` (package spec
  §5.1), so the node is not read. Before, this Reader used the last entry.
- Contract §3: the evidence budgets (`maxEvidenceChecksPerPackage`, `maxEvidenceBytesPerPackage`) cover the whole
  read, so a package and its members share them. Each transcript's cues are parsed once per package, not once per
  time range checked.
- An integer too large for a finite double, in decimal, octal or hex, is read as `.inf` is (package spec §5.1);
  reading it never raises.

### Changed (encrypted packages: hardening)

- Opening an envelope never raises to the caller (only `BaseException`s such
  as cancellation do): an unexpected failure is `E006` while parsing the
  header and `E002` after.
- `limits["maxScryptWorkFactor"]` must be an integer from 1 to 22
  (`ValueError` otherwise, when `read_package` or `bind_envelope_sidecar`
  starts); `parse_header` refuses any other value too. A custom decryptor's
  error is mapped by its `kind` only when that is a string.
- The key provider's result is checked (`moca_reader.age.check_key`): not a
  mapping is `E001`; a member of the wrong type (`identities: None` among
  them) or a file key that is not 16 bytes is `E002`. The spec's `fileKey` is accepted as well as `file_key`.
  The provider is synchronous, as `read_package` is: an awaitable result is
  refused (`E001`). A result with several kinds is tried identities,
  passphrase, then file key (`find_file_key`).
- The plaintext length is computed from the payload length before any
  decryption (`plaintext_length`: `T003` over `maxBytes`, `E003` when
  impossible), and the payload is decrypted into one preallocated
  `bytearray`, returned without a copy. The header is parsed from its first
  64 KiB only. Archive bytes given as a target (a `bytearray` or
  `memoryview` too) are read in place, so the host must not change them
  during the read. The decrypted archive is zeroed once its entries have been
  read, and an opened envelope's `result.source` is `None`.
- A key provider's error message never appears in a diagnostic; only its type.
- Key material and partial plaintext held in `bytearray`s are zeroed after
  use (immutable `bytes` cannot be).
- At most 256 recipient stanzas (`E006`).
- Tests: the hybrid CCTV vectors run parse-only; provider results, including
  an awaitable and `fileKey`; limits with a spy on scrypt; the header size;
  the no-disk test also patches `os.open`; CI installs the Go age CLI and
  requires it on Linux.

### Added (attestations §3a and §7.1: issued copies)

- Issued-copy attestations (`PREDICATE_ISSUED_COPY`, `issued_copy_statement`)
  are verified first, with the trust-root role `issued-copy` (which needs
  `ids`) and the publisher's consent in `issuedCopies`
  (`moca_reader.issued_copy`). The Reader rebuilds the original digest
  (`rebuilt_digest`), and package attestations are then checked against it.
  Every failure is `A002`.
- `PackageResult.issued_copy`: `{originalDigest, issuers, changedFiles}`.
  Citation records carry `package.issuedCopy` and `node.issuedChange`;
  reviews of changed files are listed with `fileChanged: true` and never
  count, and such a copy is not `reviewed`.
- `Library.add`: a second issued copy of the same original is
  `L002_ISSUED_COPY_DUPLICATE` (info), not `L001`.
- `package_state` carries `issuedCopy`, so a store search recomputes it.
- `ed25519_key_bytes` compares keys as bytes. The manifest, trust-root and
  citation-record schemas are copied from moca-spec.

### Added (package spec §4.10, Reader contract §9)

- `PackageResult.reading_order` when the manifest's `readingOrder` names an
  ordered collection with a member list in the package's own
  `structure.ttl`; otherwise `M014_READING_ORDER_UNRESOLVED` (warning) and
  it is ignored.
- `Search.search(..., up_to=)`: in a package whose reading order places it
  (a member, or a descendant placed at the first member that contains it),
  records bound to a concept placed after it are left out. Records off the
  reading order, and other packages, are not limited. It runs in the gate
  and follows the caller only. When no loaded reading order places it,
  `Search.diagnostics` holds `S008_UPTO_UNRESOLVED` (warning).
- `package_state` carries the reading order, so a store search applies
  `up_to` too.

### Added (package spec §4.9)

- `PackageResult.apps`, as declared, when the manifest passes its schema.
  Advice only: the Reader never fetches, resolves or opens an app URI.
  `apps` may be an outline property of an envelope.

### Added (package spec §4.6–4.8)

- `PackageResult.images`, `translations` and `tags`, set when the package
  is valid. Each image is checked for presence, `limits["maxImageBytes"]`
  (default 1 MiB) and the PNG, JPEG or WebP signature of its type, never
  decoded (`M010`). Translation keys must be declared locales (`M011`);
  repeated tags are dropped (`M012`); translated alt text for an unknown
  image is dropped (`M013`).
- Envelopes: the opt-in cover copy (`outline/cover.png`, `.jpg` or
  `.webp`), at most one and within `maxImageBytes` (`E005`), checked
  against the inner manifest's first cover (`E004`). `translations` and
  `tags` may be outline properties.
- The manifest and moca-enc schemas are copied from moca-spec; the
  conformance adapter reports the three fields.

### Added (encrypted packages §2–§6)

- Envelopes: recognised by content in a Zip path or bytes (a `.moca.enc`
  path is read as a Zip by its signature); the entry and marker checks; the
  opening order of encrypted packages §5.2 through `read_package(...,
  decryptor=, key_provider=)`; the outline check; `PackageResult.envelope`.
  `E001`–`E006` in `codes.py`, and the `E` family makes a package invalid.
- `limits["maxScryptWorkFactor"]` (default 20).
- `bind_envelope_sidecar()`: `index.age` through the same key provider; a
  failure makes the sidecar unusable and never changes validity.

### Added (encrypted packages §4)

- `moca_reader.age`: decrypt-only age v1 on `cryptography`, already a
  dependency (not pyrage, which has no file-key hook). X25519 and scrypt
  recipients, no plugins, no armor. Strict header parsing (64 KiB cap,
  canonical base64, scrypt alone, work-factor limit checked before scrypt
  runs, low-order shares refused), constant-time compares, and no plaintext
  before the whole payload authenticates. The core never imports it.
  Tested against every applicable C2SP age test vector and against the Go
  age CLI on moca-spec's envelope fixtures.

### Added (package spec §4.1)

- `PackageResult.distribution`: the manifest's `distribution`, or `open`
  when it has none; `None` when the manifest fails its schema. A label only.

## [0.6.0] - 2026-11-11

### Added (Sigstore, offline)

- With the `sigstore` extra, Sigstore bundles are verified offline against the
  host's `sigstore.trustedRoot`, through sigstore-python 4.x. Without the extra
  or a trusted root they stay A003; identities listed but none for the role is
  A002, as in the reference Reader. There is no online mode. The corpus's
  `sigstore-*` cases pass.

### Fixed (attestations §5)

- Strict Ed25519 checks before verifying: A and R are canonical points of
  prime order, S < L. Before, a trusted small-order key verified a signature
  of any message.

### Fixed (frontmatter line ends)

- Only LF or CRLF ends a line in the frontmatter block, in every Reader. The
  reference Reader also ended lines at a lone CR, U+2028 and U+2029.

### Fixed (edge cases)

- Regular expressions and trimming follow package spec §2: ASCII digits,
  ECMAScript white space, and an absolute end of string. Before, a date in
  non-ASCII digits parsed, and a trailing newline passed several checks.
- An archive entry with a bad CRC-32 raised `BadZipFile`; it is now P002, as
  is a stored entry whose size does not match its header.
- M007 knows every IANA formal URN namespace and informal ones.
- A leading byte order mark is not part of an evidence source.

### Changed (conformance adapter)

- The adapter passes the corpus option `strict`.

### Added (versioning, package spec §14)

- `M009_MOCA_VERSION_NEWER` (warning) for a package written for a newer
  `mocaVersion` than `MOCA_VERSION` (`0.6`). Versions compare numerically, without
  overflow. The `mocaVersion` check uses a full match, so a trailing newline no longer counts. The vendored schemas have portable patterns.

### Added (composition limits, package spec §7.1.1)

- Member resolution is bounded: `limits={"maxMemberDepth": …, "maxMembers": …}` (defaults 8 and 256, across every
  depth of one read). A member past either limit is not resolved, and
  `R001_MEMBER_UNRESOLVED` says why.

### Removed (structure.json, moca-spec ADR-0019)

- The Reader no longer reads or checks `structure.json`, and
  `O004_STRUCTURE_VIEW_MISMATCH` is retired. A package that ships the file
  stays valid and gets `structured` from `structure.ttl` alone. `structure_view` stays.

### Changed (sidecars and search)

- A sidecar item's `text` must equal the package's bytes at its span, which
  must lie in the body (`S004`); lexical search reads the package's bytes, never
  the sidecar's text, so a sidecar cannot stuff keywords into a node.
- A prefix declared by only the index or only the embedder is `S006`.
- The gate keeps one result per node representation and span: the English and
  French pages of one node are no longer merged.

### Changed (determinism)

- `moca.json` and attestation statements that repeat a member name are `M001`
  and `A001` (they were read with the last value).
- Locale fallback: exact, then the longest tag the request starts with, then the
  lowest tag starting with the request, all case-insensitive.
- Evidence: Markdown and HTML quotes are normalised like their sources, and a
  `TextPositionSelector` on its own is no longer checked (`matched` absent).

### Changed (limits and archives, review B9 and M6)

- Evidence work is bounded per package (`maxEvidenceChecksPerPackage`, 10,000;
  `maxEvidenceBytesPerPackage`, 256 MiB scanned), each source is normalised once,
  and a quote is matched in one pass. A package of 200 nodes with 256 quotes each
  against an 8 MiB source now reads in well under a second.
- Directories have the entry and byte limits, and a file replaced by a link
  after listing is unreadable.
- Archives: names must be UTF-8 (flag set) with no NUL, empty or `.` segments;
  duplicate entries are `P003`; only stored and deflated entries are read
  (others `P002`), and an unreadable entry stops the read.

### Changed (identity and tampering, review M2 and M3)

- A library refuses a second package with the same `id@version` and a different
  digest, and reports `L001_IDENTITY_CONFLICT` (it was dropped silently).
- A package attestation naming this `id@version` with another digest is
  `A008_PACKAGE_DIGEST_MISMATCH`, not `A002`.
- A resolved member whose `id` or `version` differs from its pin is `R002`.
- `read_package(target, require_signature=True)` makes a package without a valid package attestation invalid
  (`A009_SIGNATURE_REQUIRED`).

### Changed (store search, review B2)

- A store search takes the loaded packages' states (`package_state(result)`; `StoreScope(states, clock)`) instead of bare
  digests, and recomputes `superseded`, `contested`, `signed`, `signers`,
  `attestedReviews` and `reviewStatus` at query time (contract §9.4). A package
  superseded after ingest, or a key removed from the trust root, is reflected
  at once.

### Changed (reviews, moca-spec ADR-0017)

- `reviewed` needs a signed package with every reviewed file approved.
  Citation records gain `trust.reviewStatus` (`approved`, `disputed`,
  `unverified`, `none`) and each review's `packageVerified`. The latest review
  from each signer counts; a review dated after the clock is ignored
  (`A007_REVIEW_DATE_FUTURE`); a trust-root entry's `reviewers` list limits whom
  its key may sign as.

### Changed (audience, moca-spec ADR-0016)

- Under a host audience set, content with no audience label is left out unless
  the host allows it (`Search(..., allow_unlabelled=True)`, off by default), and a malformed label never
  matches; citation records mark it `audienceInvalid`. A translation with no
  label has its default representation's. The gate, the backends and the store
  backend apply the same rule.

### Changed (relations, moca-spec ADR-0015)

- `supersedes` and `conflictsWith` take effect only when the declaring package
  has a valid package attestation from a key or Sigstore identity whose new
  trust-root `ids` cover the target's id (package spec §7.2). Otherwise the
  Reader reports `R004_RELATION_UNAUTHORISED` (info) and the relation has no
  effect. `Library(allow_unsigned_relations=True)` (off by default) applies unsigned relations, for a library
  of the host's own packages.

### Changed

Dates follow package spec §4.4:

- A full date means 00:00Z; a date-time needs an offset, and one without is
  ignored (it already has a diagnostic) rather than read as UTC.
- A node's validity window is the intersection with its package's: a node can
  no longer stay in force after the package's `validUntil`. An inverted window
  is ignored.
- A trust-root key is not trusted from the instant of `expires`, checked
  against the host clock, which `read_package` now takes (`clock`, a callable returning a `datetime`). A key whose `expires`
  does not parse is not trusted.

Attestation verification follows the numbered algorithm now in attestations §7
(0.6.0):

- DSSE payloads and signatures are decoded strictly: base64 or base64url, with
  or without padding. Anything else makes the payload malformed (`A001`) or the
  signature not verify.
- A trust root is refused if it repeats a `keyid` or has a key or identity
  without `roles`. An empty `roles` list trusts the entry for nothing.

### Fixed

Fixes from the 10 November 2026 specification review, each with a new case
in the moca-spec 0.6.0 conformance corpus:

- A malformed percent-encoding in a source `resource` or a link is reported as
  `C008_UNSAFE_PATH` instead of being silently skipped.
- An absolute reference (a leading `/` or `\`, or a drive prefix such as `C:/`)
  is `C008_UNSAFE_PATH`, as the Reader contract says. It was resolved under
  `content/`.
- Structure traversal is iterative: a 30,000-concept `requires` chain no longer
  risks the recursion limit.
- A validity bound or `stale_after` that does not parse as a date is treated as
  absent; it no longer takes a node out of force.
- A `generated` or `verified` entry with no `by` is dropped; it was reported
  with the actor `"undefined"`.
- `log.md` and `index.md` frontmatter gets the frontmatter size limit, and a
  level-two heading (`##`) inside a fenced code block in `log.md` is no longer a C004 error.
- `moca.json` that is not valid UTF-8 is `M001`; it was read with replacement
  characters.
- Only entries under `attestations/` are left out of the digest; a top-level
  file named `attestations` is digested.
- Member cycles are detected by `id@version`, so a package can compose another
  version of itself.
- A host source's byte limit is also enforced on the bytes it returns, and a
  limit broken while reading is one `T003`, not a `P002` per file. An existing
  file that is not a directory or a `.moca`/`.zip` archive is `T002`.
- Archive bytes are accepted as a target.
- A trust-root key or identity with an empty `roles` list is trusted for
  nothing. It was trusted for both roles: a key a host disabled by emptying its
  roles stayed live.

## [0.5.0] - Not published

The first release. It implements moca-spec 0.5 (0.5.0), passes all 93
cases of the 0.5.0 conformance corpus, both as pytest cases and
through the runner protocol, and returns the same ranked results as the
reference Reader in all 87 parity queries.


### Performance

- **Lexical search keeps each document's term counts** after its first search,
  per package digest, and drops them when the package leaves the library.
  Later searches only score: at 5,000 pages, about 21 ms a search after the
  first. Scores and order are unchanged (the corpus and the parity check
  against the reference Reader pass).

### Added

- `moca_reader.embedders`, with the `onnx` extra: MOCA's four standard embedding
  models (`bge-small-en-v1.5`, `nomic-embed-text-v1.5`, `all-MiniLM-L6-v2`,
  `multilingual-e5-small`) run locally, pinned by commit and SHA-256, checked
  before loading. Vectors match `moca-index --model`, the .NET Reader's ONNX
  binding and the MCP server exactly.
### Added

- `read_package`: directories, `.moca` archives and host sources; the
  moca-digest-v2 digest; DSSE package and review attestations against a host
  trust root, with Ed25519 keys only (attestations §5); members through a host resolver; content, evidence checks,
  structure and capabilities. Sigstore bundles are reported as unverifiable
  (`A003`).
- `Library`, `Search` and the gate; `LexicalBackend` (BM25 with the shared
  tokeniser), `DenseBackend` over sidecar vectors (`S006`, `S007`,
  `model.distance`, compared embedder prefixes), `MemoryStoreBackend`,
  `HybridBackend` (Reciprocal Rank Fusion); `ontology_guided` and `diversify`
  hooks; structure operations.
- `bind_sidecar` for `moca-jsonl-v1` sidecars, with float32 vectors.
- `python -m moca_reader.conformance`: the runner protocol adapter, shipped
  with the package.
- `flat_metadata(record)` and `FLAT_FIELDS`: the consuming guide's flat
  `moca_*` fields for a citation record.
- `moca-reader-langchain` and `moca-reader-llamaindex`: `MocaRetriever` for
  each framework, over a host-built `Search`, carrying the whole citation
  record and the flat fields in each result's metadata (ADR-0002).
