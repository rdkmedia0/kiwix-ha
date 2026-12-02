# Outage packs: English content for a long network and services outage

**Status: suggestions only.** These lists were put together by the project's maintainer (with an AI
assistant) from titles and descriptions in the public Kiwix catalog. They are **not reviewed or
endorsed** by Kiwix, any medical or emergency-services organisation, or the publishers of the books.
Nobody is authorised to call them "the key" or "essential" data sets, and this project does not.
Please check anything you rely on, and see the pictures note below.

Candidate lists for the scenario "no internet, hospitals and shops are not available". Sizes are
the file sizes in the Kiwix catalog on **2026-12-02** and change with each release. Names were chosen
from the catalog's titles and descriptions; **the content has not been reviewed for quality or
accuracy**, and several items are written for the US or UK. Medical material is reference only and
is not a substitute for a clinician.

How to read a name: `mini` keeps only the start of each article, `nopic` is the full text, and `maxi`
is complete. **Pictures: only `maxi` has them.** `mini` and `nopic` contain no photographs or
diagrams (checked in the WikiMed mini file: its tags say `_pictures:no` and it holds no photos), so an
article's picture box appears blank. For medicine, where diagrams matter, the picture edition is
`wikipedia_en_medicine_maxi` (about 1.9 GB, against 1.0 GB for `nopic` and 174 MB for `mini`).
Start with the smallest tier and add to it.

## How packs avoid downloading things twice

Packs overlap, so the panel plans before it downloads and says why each book is or is not fetched:

- a book you already have is skipped (an older date still counts; it only notes a newer one exists);
- a bigger edition contains a smaller one: if you have the WikiMed *with pictures* edition, the *mini* and
  *no pictures* editions are not downloaded;
- a collection you already have covers the books inside it: all of Wikipedia covers the "best 50,000" and WikiMed;
- inside one selection the same applies: choosing Extended on top of Small downloads the full WikiMed text
  once, not the mini as well;
- a smaller edition you hold is offered as an optional upgrade, never downloaded unless you tick it;
- "Download anyway" is there if you want a covered book regardless.

Books tied to a country (for example Ready.gov for the US, Be Ready and the NHS for the UK) depend on the
region you pick. The catalog had official preparedness guides only for the US and the UK when this was written.
The lists live in `custom_components/kiwix/packs.json`.

## Tier 1: Core (1.3 GB)

Fits on any USB stick. Practical first aid, water, food, shelter and repair.

| Size | File | What it is |
| ---: | --- | --- |
| 70 MB | `zimgit-medicine_en_2024-08` | Field and emergency medicine books |
| 174 MB | `wikipedia_en_medicine_mini_2026-10` | WikiMed: the opening of ~73,000 medical articles |
| 15 MB | `nhs.uk_en_medicines_2026-09b` | How medicines work, doses and warnings (UK) |
| 21 MB | `zimgit-water_en_2024-08` | Collecting and purifying water |
| 98 MB | `zimgit-food-preparation_en_2025-04` | Preparing and preserving food |
| 20 MB | `usda-2015_en_2025-04` | USDA guide to home canning |
| 645 MB | `zimgit-post-disaster_en_2024-05` | Post-disaster resource library |
| 28 MB | `zimgit-knots_en_2024-08` | Knots, ladders, sutures |
| 5 MB | `wikiciv_en_all_maxi_2025-11` | Rebuilding technology from scratch |
| 17 MB | `restarters_en_all_maxi_2026-10` | How things work and how to fix them |
| 77 MB | `ham.stackexchange.com_en_all_2026-10` | Amateur radio Q&A (communications) |
| 57 MB | `wikivet.net_en_all_maxi_2026-07a` | Veterinary medicine |
| 65 MB | `irp.fas.org_en_military-medicine_2026-10` | Military medicine manuals |
| **1,292 MB** | | |

## Tier 2: Extended (about 16.7 GB in total with Tier 1)

Adds depth. Replaces WikiMed mini with the full text.

| Size | File | What it is |
| ---: | --- | --- |
| 1,048 MB | `wikipedia_en_medicine_nopic_2026-10` | WikiMed, full articles without pictures |
| 1,945 MB | `medlineplus.gov_en_all_2025-01` | MedlinePlus patient information (US) |
| 3,571 MB | `ifixit_en_all_2025-12` | iFixit repair guides |
| 582 MB | `appropedia_en_all_maxi_2026-02` | Sustainable building, water, energy, sanitation |
| 573 MB | `cd3wdproject.org_en_all_2026-11` | 900+ technical documents on appropriate technology |
| 933 MB | `gardening.stackexchange.com_en_all_2026-10` | Growing food Q&A |
| 107 MB | `woodworking.stackexchange.com_en_all_2026-10` | Woodworking Q&A |
| 499 MB | `bicycles.stackexchange.com_en_all_2026-10` | Bicycle repair |
| 61 MB | `medicalsciences.stackexchange.com_en_all_2026-10` | Medical Q&A |
| 3,545 MB | `wikibooks_en_all_nopic_2026-10` | Open textbooks and manuals |
| 2,746 MB | `wikipedia_en_top_nopic_2026-09` | Best 50,000 Wikipedia articles, no pictures |
| **15,610 MB** | | added to Tier 1 (minus the 174 MB WikiMed mini it replaces) = **16,728 MB** |

## Tier 3: Comprehensive (about 76 GB in total)

| Size | File | What it is |
| ---: | --- | --- |
| 52,691 MB | `wikipedia_en_all_nopic_2026-06` | All of English Wikipedia, no pictures (makes `top_nopic` unnecessary) |
| 4,261 MB | `electronics.stackexchange.com_en_all_2026-10` | Electronics Q&A (power, repair) |
| 3,422 MB | `gutenberg_en_lcc-s_2026-11a` | Project Gutenberg: agriculture books |
| 1,533 MB | `gutenberg_en_lcc-r_2026-11a` | Project Gutenberg: medicine books |

Tier 1 + 2 + 3 = about 78.6 GB, or about 75.9 GB once the redundant `top_nopic` is left out.

## Also in the catalog, not in the tiers

- `survivorlibrary.com_en_all_2026-09`: **220 GB**. "How to survive when the technology does not."
  Not reviewed; far larger than everything above combined.
- Country-specific: `ready.gov_en_all_2026-10` (2.1 GB, US), `beready.campaign.gov.uk_en_all_2026-11a`
  (166 MB, UK). Pick the one for where you live.
- Large "prepper" collections (`urban-prepper`, `canadian-prepper`, `trueprepper`, 1-3 GB each) and
  YouTube-derived libraries (`lrnselfreliance`, 4 GB). Not reviewed.
- Video collections (`ted_*`) are large and mostly not practical when power is short.
- Not found when searched: Hesperian's *Where There Is No Doctor* and WikEM. They may exist under other
  names or may not be in the Kiwix library.

## Limits to keep in mind

- The reader and lookup work offline, but **Tier 0 lookup finds topics, not answers**: "aspirin" works,
  "what do I do for a burn" does not. Reading the right book is how this works without a model.
- Keep a printed copy of the most important pages (water, first aid) as well. A dead server or a flat
  battery makes all of this unreachable.
- Content licences differ per book. See [NOTICE](../NOTICE).

## Other languages and pictures

The tiers above describe the English packs. The panel offers the same three tiers in 13 languages (English, German, French, Spanish, Italian, Portuguese, Dutch, Polish, Swedish, Russian, Czech, Romanian, Greek). They are built only from books the Kiwix catalog actually has in that language, so they are thinner: WikiMed exists for German, French, Spanish, Italian, Portuguese and Russian; iFixit repair guides for German, French, Spanish, Italian, Portuguese, Dutch and Russian; the practical survival libraries (water, food, field medicine, repair, radio) exist only in English. Ticking "Also add the English books" adds them. Non-English lists and titles are unreviewed by native speakers.

**Include pictures** swaps each text-only edition (mini, no pictures) for the edition with pictures, or keeps the text-only one if the catalog has no picture edition. Sizes grow a lot: English Core 1.3 GB becomes about 3 GB, Extended 15 GB becomes about 21 GB, and Comprehensive (all of English Wikipedia and more) about 77 GB becomes about 158 GB. The panel shows the exact figure before anything downloads.
