"""The pack planner: overlap between packs and with what is already installed."""

from __future__ import annotations

import pytest

from custom_components.kiwix.packs import (
    COVERED, DOWNLOAD, DOWNLOADING, INSTALLED, NOT_FOUND, SUPERSEDED, UPGRADE,
    Installed, Offer, Wanted, expand, language_for, language_ids, load_packs, parse_stem, plan, region_for_country, satisfies, summarise,
)

DEFS = load_packs()


def offer(series: str, flavour: str = "", date: str = "2026-10", mb: int = 100) -> Offer:
    stem = f"{series}{'_' + flavour if flavour else ''}_{date}"
    return Offer(file=stem + ".zim", url=f"https://dl.example/zim/{stem}.zim", size_bytes=mb * 1_000_000, date=date)


def have(series: str, flavour: str = "", date: str = "2026-10-10", title: str = "") -> Installed:
    return Installed(series, flavour, date, title or series, f"{series}.zim")


def offers_for(wanted: list[Wanted], mb: int = 100) -> dict:
    return {(w.series, w.flavour): offer(w.series, w.flavour, mb=mb) for w in wanted}


def by_series(rows, series: str, flavour: str = ""):
    return next(r for r in rows if r.series == series and r.flavour == flavour)


def statuses(rows) -> dict[str, str]:
    return {f"{r.series}:{r.flavour}": r.status for r in rows}


# ---------- identity ----------

@pytest.mark.parametrize(
    ("stem", "expected"),
    [
        ("wikipedia_en_medicine_mini_2026-10", ("wikipedia_en_medicine", "mini", "2026-10")),
        ("zimgit-water_en_2024-08", ("zimgit-water_en", "", "2024-08")),
        ("nhs.uk_en_medicines_2026-09b", ("nhs.uk_en_medicines", "", "2026-09b")),
        ("wikipedia_en_all_maxi_2026-08", ("wikipedia_en_all", "maxi", "2026-08")),
        ("mystery-file", ("mystery-file", "", "")),
    ],
)
def test_parse_stem(stem, expected) -> None:
    assert parse_stem(stem) == expected


def test_a_bigger_edition_contains_a_smaller_one() -> None:
    assert satisfies("maxi", "mini") and satisfies("maxi", "nopic") and satisfies("nopic", "mini")
    assert not satisfies("mini", "nopic") and not satisfies("nopic", "maxi") and not satisfies("", "maxi")
    assert satisfies("", "") and satisfies("maxi", "")  # a series without editions
    assert satisfies("novid", "novid") and not satisfies("nodet", "novid")  # unranked editions only match themselves


# ---------- expanding packs ----------

def test_packs_include_the_packs_they_build_on() -> None:
    core = {(w.series, w.flavour) for w in expand(["core"], DEFS)}
    ext = {(w.series, w.flavour) for w in expand(["extended"], DEFS)}
    comp = {(w.series, w.flavour) for w in expand(["comprehensive"], DEFS)}
    assert core < ext < comp


def test_a_book_in_two_selected_packs_appears_once_and_remembers_both() -> None:
    wanted = expand(["core", "extended"], DEFS)
    keys = [(w.series, w.flavour) for w in wanted]
    assert len(keys) == len(set(keys))
    water = next(w for w in wanted if w.series == "zimgit-water_en")
    assert water.packs == ("core",)  # selecting two packs does not duplicate it
    again = expand(["core", "core"], DEFS)
    assert len(again) == len(expand(["core"], DEFS))


def test_regional_books_only_appear_for_their_region() -> None:
    def series(region):
        return {w.series for w in expand(["extended"], DEFS, region)}

    assert "ready.gov_en_all" in series("us") and "ready.gov_en_all" not in series("uk")
    assert "beready.campaign.gov.uk_en_all" in series("uk") and "beready.campaign.gov.uk_en_all" not in series("us")
    assert not {"ready.gov_en_all", "beready.campaign.gov.uk_en_all", "nhs.uk_en_medicines"} & series("other")


def test_region_comes_from_the_homes_country() -> None:
    assert region_for_country("US", DEFS) == "us" and region_for_country("gb", DEFS) == "uk"
    assert region_for_country("FR", DEFS) == "other" and region_for_country(None, DEFS) == "other"


def test_pack_definitions_are_well_formed() -> None:
    ids = {p["id"] for p in DEFS["packs"]}
    regions = {r["id"] for r in DEFS["regions"]}
    assert "other" in regions
    for pack in DEFS["packs"]:
        assert set(pack["includes"]) <= ids and pack["id"] not in pack["includes"]
        assert set(pack.get("regional", {})) <= regions
        for item in [*pack["items"], *(i for r in pack.get("regional", {}).values() for i in r)]:
            assert item["series"] and item["title"]
            assert item.get("flavour", "") in ("", "mini", "nopic", "maxi")


# ---------- the planner ----------

def test_nothing_installed_downloads_everything_that_exists() -> None:
    wanted = expand(["core"], DEFS)
    offers = offers_for(wanted)
    offers[("zimgit-knots_en", "")] = None  # gone from the catalog
    rows = plan(wanted, [], offers)
    assert by_series(rows, "zimgit-knots_en").status == NOT_FOUND
    assert not by_series(rows, "zimgit-knots_en").selected
    assert sum(r.selected for r in rows) == len(wanted) - 1


def test_an_installed_book_is_not_downloaded_again() -> None:
    wanted = expand(["core"], DEFS)
    rows = plan(wanted, [have("zimgit-water_en", "", "2024-08-01")], offers_for(wanted))
    row = by_series(rows, "zimgit-water_en")
    assert row.status == INSTALLED and not row.selected and "Already in your library" in row.reason


def test_an_older_copy_counts_as_installed_and_says_a_newer_one_exists() -> None:
    wanted = [Wanted("zimgit-water_en", "", "Water", ("core",))]
    rows = plan(wanted, [have("zimgit-water_en", "", "2023-01-05")], {("zimgit-water_en", ""): offer("zimgit-water_en", date="2024-08")})
    assert rows[0].status == INSTALLED and not rows[0].selected and "newer version, 2024-08" in rows[0].reason


def test_the_same_month_is_not_called_newer() -> None:
    wanted = [Wanted("a_en", "", "A", ("core",))]
    rows = plan(wanted, [have("a_en", "", "2026-10-10")], {("a_en", ""): offer("a_en", date="2026-10")})
    assert "newer" not in rows[0].reason


def test_a_bigger_installed_edition_satisfies_a_smaller_wanted_one() -> None:
    wanted = [Wanted("wikipedia_en_medicine", "mini", "WikiMed mini", ("core",))]
    rows = plan(wanted, [have("wikipedia_en_medicine", "maxi")], offers_for(wanted))
    assert rows[0].status == INSTALLED and not rows[0].selected and "with pictures" in rows[0].reason


def test_a_smaller_installed_edition_offers_an_upgrade_but_does_not_download_it() -> None:
    wanted = [Wanted("wikipedia_en_medicine", "maxi", "WikiMed", ("core",))]
    rows = plan(wanted, [have("wikipedia_en_medicine", "mini")], offers_for(wanted))
    assert rows[0].status == UPGRADE and not rows[0].selected
    forced = plan(wanted, [have("wikipedia_en_medicine", "mini")], offers_for(wanted), include={"wikipedia_en_medicine"})
    assert forced[0].status == UPGRADE and forced[0].selected


def test_a_collection_already_installed_covers_the_books_inside_it() -> None:
    wanted = expand(["extended"], DEFS)
    rows = plan(wanted, [have("wikipedia_en_all", "nopic", title="Wikipedia (no pictures)")], offers_for(wanted))
    for series in ("wikipedia_en_top", "wikipedia_en_medicine"):
        row = next(r for r in rows if r.series == series and r.flavour == "nopic")
        assert row.status == COVERED and not row.selected and "Wikipedia (no pictures)" in row.reason


def test_a_covering_collection_must_be_at_least_as_complete() -> None:
    wanted = [Wanted("wikipedia_en_top", "nopic", "Top", ("extended",), ("wikipedia_en_all",))]
    rows = plan(wanted, [have("wikipedia_en_all", "mini")], offers_for(wanted))
    assert rows[0].status == DOWNLOAD  # the mini edition of all Wikipedia lacks the full text
    rows = plan(wanted, [have("wikipedia_en_all", "maxi")], offers_for(wanted))
    assert rows[0].status == COVERED


def test_selecting_two_packs_downloads_the_bigger_edition_only() -> None:
    wanted = expand(["core", "extended"], DEFS)
    rows = plan(wanted, [], offers_for(wanted))
    mini = by_series(rows, "wikipedia_en_medicine", "mini")
    nopic = by_series(rows, "wikipedia_en_medicine", "nopic")
    assert mini.status == SUPERSEDED and not mini.selected and "WikiMed: full medical articles" in mini.reason
    assert nopic.status == DOWNLOAD and nopic.selected


def test_an_installed_book_is_reported_as_installed_not_as_replaced() -> None:
    """Seen in a real run: WikiMed mini was on the shelf, and the bigger pack also wanted the nopic
    edition. The mini must read "you have it", not "part of another book in this selection"."""
    wanted = expand(["core", "extended"], DEFS)
    rows = plan(wanted, [have("wikipedia_en_medicine", "mini")], offers_for(wanted))
    mini = by_series(rows, "wikipedia_en_medicine", "mini")
    nopic = by_series(rows, "wikipedia_en_medicine", "nopic")
    assert mini.status == INSTALLED and not mini.selected
    assert nopic.status == UPGRADE and not nopic.selected  # optional, never downloaded by default
    assert summarise(rows)["already_have"] >= 1


def test_a_collection_you_have_wins_over_replacement_inside_the_selection() -> None:
    wanted = expand(["comprehensive"], DEFS)
    rows = plan(wanted, [have("wikipedia_en_all", "nopic", title="All Wikipedia")], offers_for(wanted))
    top = by_series(rows, "wikipedia_en_top", "nopic")
    assert top.status == COVERED and "All Wikipedia" in top.reason
    assert by_series(rows, "wikipedia_en_all", "nopic").status == INSTALLED


def test_the_whole_of_wikipedia_replaces_the_collections_inside_it() -> None:
    wanted = expand(["comprehensive"], DEFS)
    rows = plan(wanted, [], offers_for(wanted))
    st = statuses(rows)
    assert st["wikipedia_en_all:nopic"] == DOWNLOAD
    assert st["wikipedia_en_top:nopic"] == SUPERSEDED and st["wikipedia_en_medicine:nopic"] == SUPERSEDED
    assert st["wikipedia_en_medicine:mini"] == SUPERSEDED  # replaced by nopic, which is itself replaced
    # the Gutenberg volumes are only covered by Gutenberg-as-a-whole, which is not in the pack
    assert st["gutenberg_en_lcc-s:"] == DOWNLOAD and st["gutenberg_en_lcc-r:"] == DOWNLOAD


def test_replaced_books_never_eliminate_each_other() -> None:
    a = Wanted("x_en", "", "A", ("p",), ("y_en",))
    b = Wanted("y_en", "", "B", ("p",), ("x_en",))  # each says the other contains it
    rows = plan([a, b], [], offers_for([a, b]))
    assert sum(r.status == DOWNLOAD for r in rows) == 1 and sum(r.status == SUPERSEDED for r in rows) == 1


def test_a_book_being_downloaded_now_is_not_started_twice() -> None:
    wanted = [Wanted("zimgit-water_en", "", "Water", ("core",))]
    o = offers_for(wanted)
    rows = plan(wanted, [], o, downloading={o[("zimgit-water_en", "")].file})
    assert rows[0].status == DOWNLOADING and not rows[0].selected


def test_forcing_a_covered_book_downloads_it_anyway() -> None:
    wanted = [Wanted("wikipedia_en_top", "nopic", "Top", ("extended",), ("wikipedia_en_all",))]
    rows = plan(wanted, [have("wikipedia_en_all", "nopic")], offers_for(wanted), include={"wikipedia_en_top:nopic"})
    assert rows[0].status == COVERED and rows[0].selected


def test_forcing_cannot_redownload_an_installed_book() -> None:
    wanted = [Wanted("zimgit-water_en", "", "Water", ("core",))]
    rows = plan(wanted, [have("zimgit-water_en")], offers_for(wanted), include={"zimgit-water_en"})
    assert rows[0].status == INSTALLED and not rows[0].selected


def test_the_summary_counts_only_what_will_be_downloaded() -> None:
    wanted = expand(["core"], DEFS)
    installed = [have("zimgit-water_en"), have("zimgit-knots_en"), have("wikipedia_en_medicine", "maxi")]
    rows = plan(wanted, installed, offers_for(wanted, mb=10))
    s = summarise(rows)
    assert s["books"] == len(wanted) and s["already_have"] == 3
    assert s["to_download"] == len(wanted) - 3 and s["bytes"] == (len(wanted) - 3) * 10_000_000


def test_rows_list_what_needs_doing_first() -> None:
    wanted = expand(["core"], DEFS)
    rows = plan(wanted, [have("zimgit-water_en")], offers_for(wanted))
    first_done = next(i for i, r in enumerate(rows) if r.status == INSTALLED)
    assert all(r.status != DOWNLOAD for r in rows[first_done:])


# ---------- languages and pictures ----------

def series_of(wanted) -> set[str]:
    return {w.series for w in wanted}


def test_every_language_is_described_and_has_books_for_every_pack() -> None:
    langs = DEFS["languages"]
    assert langs[0]["id"] == "en" and len({l["id"] for l in langs}) == len(langs)
    assert all(len(l["code"]) == 3 and l["title"] for l in langs)  # the catalog filters by three-letter codes
    ids = set(language_ids(DEFS))
    for pack in DEFS["packs"]:
        assert set(pack["localized"]) == ids - {"en"}, f"{pack['id']}: every language needs a list, even if short"
        for lang, items in pack["localized"].items():
            assert items, f"{pack['id']}/{lang} is empty"
            for item in items:
                assert f"_{lang}_" in item["series"] or "_mul_" in item["series"] or item["series"].endswith(f"_{lang}_all"), (lang, item["series"])


def test_a_language_gets_its_own_books_and_not_the_english_ones() -> None:
    de = series_of(expand(["core"], DEFS, language="de"))
    assert de == {"wikipedia_de_medicine", "wikipedia_de_top", "kochwiki.org_de_all"}
    fr = series_of(expand(["core"], DEFS, language="fr"))
    assert {"cuisinelibre.org_fr_all", "ekopedia_fr_all", "wikipedia_fr_medicine"} <= fr
    assert "wikipedia_nl_medicine" not in series_of(expand(["extended"], DEFS, language="nl"))  # no Dutch WikiMed exists
    assert "ifixit_pl_all" not in series_of(expand(["extended"], DEFS, language="pl"))          # nor Polish iFixit


def test_english_books_can_be_added_to_another_language_and_bring_the_regions_guides() -> None:
    plain = series_of(expand(["core"], DEFS, "uk", "de"))
    both = series_of(expand(["core"], DEFS, "uk", "de", also_english=True))
    assert plain < both and {"zimgit-water_en", "nhs.uk_en_medicines", "beready.campaign.gov.uk_en_all"} <= both
    assert "nhs.uk_en_medicines" not in series_of(expand(["core"], DEFS, "uk", "de"))  # the region only matters with English books


def test_packs_still_build_on_each_other_in_every_language() -> None:
    for lang in language_ids(DEFS)[1:]:
        core, ext, comp = (series_of(expand([p], DEFS, language=lang)) for p in ("core", "extended", "comprehensive"))
        assert core < ext < comp, lang


def test_bigger_editions_still_replace_smaller_ones_in_a_language() -> None:
    wanted = expand(["extended"], DEFS, language="de")
    rows = plan(wanted, [], offers_for(wanted))
    assert by_series(rows, "wikipedia_de_top", "mini").status == SUPERSEDED
    assert by_series(rows, "wikipedia_de_top", "nopic").status == DOWNLOAD


@pytest.mark.parametrize(("home", "pack_language"), [("de", "de"), ("pt-BR", "pt"), ("ru", "ru"), ("en-GB", "en"), ("ja", "en"), (None, "en")])
def test_the_homes_language_picks_the_pack_language(home, pack_language) -> None:
    assert language_for(home, DEFS) == pack_language


def test_pictures_swaps_mini_and_no_pictures_editions_for_the_picture_edition() -> None:
    wanted = {(w.series, w.flavour): w for w in expand(["extended"], DEFS, pictures=True)}
    assert ("wikipedia_en_medicine", "maxi") in wanted and ("wikipedia_en_medicine", "mini") not in wanted
    top = wanted[("wikipedia_en_top", "maxi")]
    assert top.fallback == "nopic"  # the bigger of the editions it replaced, if the catalog lacks a picture edition
    assert wanted[("wikipedia_en_medicine", "maxi")].fallback == "nopic"  # mini (core) and nopic (extended) became one book
    assert ("zimgit-water_en", "") in wanted and wanted[("zimgit-water_en", "")].fallback == ""   # one edition: untouched
    assert ("wikiciv_en_all", "maxi") in wanted and wanted[("wikiciv_en_all", "maxi")].fallback == ""  # already complete


def test_a_picture_edition_is_not_titled_no_pictures() -> None:
    w = {(w.series, w.flavour): w for w in expand(["core"], DEFS, pictures=True)}[("wikipedia_en_medicine", "maxi")]
    assert "no pictures" not in w.title and "start of each" not in w.title and w.title.endswith("with pictures")
    assert "no pictures" in w.plain_title  # shown instead if the catalog has no picture edition


def test_without_pictures_nothing_changes() -> None:
    assert expand(["extended"], DEFS, pictures=False) == expand(["extended"], DEFS)
    assert all(w.fallback == "" for w in expand(["comprehensive"], DEFS, language="de"))