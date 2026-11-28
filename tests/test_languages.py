"""Choosing by language (package spec §5.4), edition groups (§7.4) and the search's locale options (contract §9)."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from spec_paths import MOCA_SPEC

from moca_reader import LexicalBackend, Library, Search, read_package
from moca_reader.editions import choose_edition, compare_semver, owns_slot
from moca_reader.inherit import inherited, source_of
from moca_reader.locale import (
    MAX_LOCALE_ENTRIES,
    MAX_LOCALE_TAG,
    locale_list,
    locale_matches,
    lookup,
    trimmed_locales,
)
from moca_reader.search import FIRST_BOUND

LANGUAGES = MOCA_SPEC / "conformance" / "fixtures" / "languages"
NOW = datetime(2026, 11, 28, tzinfo=UTC)


def test_a_tag_is_a_list_of_one_and_anything_else_is_no_request() -> None:
    assert locale_list("fr") == ["fr"]
    assert locale_list(["fr", "", 3, "pt"]) == ["fr", "pt"]
    assert locale_list([]) == []
    assert locale_list(None) == []
    assert locale_list({"fr": True}) == []


def test_the_list_keeps_sixteen_entries() -> None:
    entries = [f"x{chr(97 + i)}" for i in range(20)]
    kept, dropped = trimmed_locales(entries)
    assert MAX_LOCALE_ENTRIES == 16
    assert kept == entries[:16]
    assert dropped == 4


def test_an_entry_longer_than_35_characters_is_dropped_before_the_cap() -> None:
    assert MAX_LOCALE_TAG == 35
    fits = "pt-" + "x" * 32  # 35 characters
    too_long = "pt-" + "x" * 33  # 36 characters
    kept, dropped = trimmed_locales([too_long, fits, *[f"a{chr(97 + i)}" for i in range(16)]])
    assert kept[0] == fits
    assert len(kept) == 16
    assert dropped == 2  # the long one, and the 17th that fits


def test_lengths_are_counted_as_javascript_counts_them() -> None:
    # Package spec §5.4 counts characters as the reference Reader does: UTF-16 code units.
    astral = "\U0001f600" * 18  # 36 code units, 18 code points
    assert trimmed_locales([astral]) == ([], 1)


def test_lookup_truncates_and_then_takes_the_lowest_longer_tag() -> None:
    candidates = [("pt-PT", "PT"), ("pt-BR", "BR"), ("en-GB", "GB"), (None, "default")]
    assert lookup(candidates, "pt-PT") == "PT"
    assert lookup(candidates, "pt-AO") == "BR"  # truncated to pt, then the lowest pt-*
    assert lookup(candidates, ["de", "en-US"]) == "GB"
    assert lookup(candidates, ["de", "it"]) is None


def test_a_single_character_subtag_goes_with_the_one_after_it() -> None:
    # RFC 4647 §3.4: de-ch-x-private truncates to de-ch, not de-ch-x.
    assert lookup([("de-ch-x", "x"), ("de-ch", "ch")], "de-ch-x-private") == "ch"


def test_a_named_script_never_matches_another_script() -> None:
    candidates = [("zh-Hans", "hans"), ("sr-Cyrl", "cyrl")]
    assert lookup(candidates, "zh-Hant-TW") is None
    assert lookup(candidates, "sr-Latn") is None
    assert lookup(candidates, "zh") == "hans"


def test_locale_matches() -> None:
    assert locale_matches("pt-BR", "pt")
    assert locale_matches("pt", "pt-BR")
    assert not locale_matches("pt-BR", "fr")
    assert not locale_matches(None, "fr")


def _rep(locale: str | None, fm: dict[str, Any]) -> Any:
    return SimpleNamespace(locale=locale, frontmatter=fm)


def test_a_translation_inherits_what_it_does_not_write() -> None:
    default = _rep(None, {"status": "draft", "moca": {"audience": "staff", "valid_until": "2026-01-01"}})
    own = _rep("fr", {"status": "stable", "moca": {"audience": None}})
    bare = _rep("de", {})
    node = SimpleNamespace(representations=[default, own, bare])
    assert inherited(node, bare, "status") == "draft"
    assert inherited(node, bare, "audience") == "staff"
    assert inherited(node, bare, "valid_until") == "2026-01-01"
    # A key the translation writes is its own, even when its value is invalid.
    assert inherited(node, own, "status") == "stable"
    assert source_of(node, own, "audience") is own
    assert inherited(node, own, "audience") is None


def test_an_orphan_translation_inherits_nothing() -> None:
    orphan = _rep("fr", {})
    node = SimpleNamespace(representations=[orphan])
    assert source_of(node, orphan, "status") is orphan


def test_owns_slot() -> None:
    assert owns_slot("https://example.com/c", "https://example.com/c#slot")
    assert owns_slot("https://example.com/c", "https://example.com/c/slot")
    assert not owns_slot("https://example.com/c", "https://example.com/course#slot")
    assert not owns_slot("", "#slot")


def test_choose_edition_falls_back_to_the_default_then_the_composite_then_the_lowest_id() -> None:
    available = {"b": {"language": "fr"}, "a": {"language": "en", "locales": ["en-GB"]}}
    slot = {"editions": ["a", "b"], "default": "b"}
    assert choose_edition(slot, available, "en-GB") == "a"
    assert choose_edition(slot, available, "de") == "b"
    assert choose_edition({"editions": ["a", "b"]}, available, "de", "fr") == "b"
    assert choose_edition({"editions": ["a", "b"]}, available, "de") == "a"
    assert choose_edition({"editions": ["c"]}, available, "fr") is None


@pytest.mark.parametrize(
    ("a", "b", "order"),
    [
        ("1.0.0", "1.0.0", 0),
        ("1.10.0", "1.9.0", 1),
        ("1.0.0-alpha", "1.0.0", -1),
        ("1.0.0-alpha.1", "1.0.0-alpha", 1),
        ("1.0.0-alpha.beta", "1.0.0-alpha.1", 1),
        ("1.0.0-2", "1.0.0-10", -1),
        ("1.0.0+build.2", "1.0.0+build.1", 0),
        ("12345678901234567890.0.0", "9.0.0", 1),
    ],
)
def test_compare_semver(a: str, b: str, order: int) -> None:
    assert compare_semver(a, b) == order
    assert compare_semver(b, a) == -order


def _lookup_library() -> Library:
    return Library(clock=lambda: NOW).add(read_package(LANGUAGES / "lookup"))


def test_s014_reports_the_count_of_dropped_entries_only() -> None:
    library = _lookup_library()
    search = Search(library, LexicalBackend(library))
    entries = [f"x{chr(97 + i)}" for i in range(16)]
    search.search("introduction", locale=[*entries, "pt-PT", "y" * 36])
    trimmed = [d for d in search.diagnostics if d.code == "S014_LOCALE_TRIMMED"]
    assert len(trimmed) == 1
    assert trimmed[0].message.startswith("2 locale entries were dropped")
    # A list of languages is personal: the finding never names them.
    assert "pt-PT" not in trimmed[0].message


def test_no_s014_within_the_caps() -> None:
    library = _lookup_library()
    search = Search(library, LexicalBackend(library))
    records = search.search("introduction", locale=["de", "pt-PT", "en"])
    assert [r["node"]["locale"] for r in records] == ["pt-PT"]
    assert not [d for d in search.diagnostics if d.code == "S014_LOCALE_TRIMMED"]


class _Endless:
    """A backend that always has more hits, none in the requested language."""

    features = ("lexical",)

    def __init__(self, library: Library) -> None:
        self.diagnostics: list[Any] = []
        self.lexical = LexicalBackend(library)
        self.asked: list[int] = []

    def search(self, query: str, limit: int, filters: dict[str, Any]) -> list[dict[str, Any]]:
        self.asked.append(limit)
        hits = self.lexical.search(query, limit, {"digests": filters["digests"], "exclude": []})
        return (hits * limit)[:limit]


def test_locale_mode_first_bounds_the_candidates_without_a_host_bound() -> None:
    library = _lookup_library()
    backend = _Endless(library)
    search = Search(library, backend)
    search.search("introduction", locale="ja", locale_mode="first", limit=2)
    assert max(backend.asked) == FIRST_BOUND
    assert any(d.code == "S010_SEARCH_TRUNCATED" for d in search.diagnostics)


def test_locale_coverage_counts_nodes_per_language() -> None:
    result = read_package(LANGUAGES / "lookup")
    assert result.locale_coverage is not None
    assert result.locale_coverage["pt-PT"] == {"nodes": 1, "of": 1}
