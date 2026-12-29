# Catholic Open Source CLEDR Project

The home of the **Common Liturgical Events Data Repository** curated by the Catholic Open Source organization.

## What is CLEDR?

The Catholic Open Source Common Liturgical Events Data Repository (CLEDR) provides a canonicalized list of identifiers for liturgical celebrations (or events)
that are defined by the Roman Missal Editio Typica, in both the [Temporale](https://en.wikipedia.org/wiki/Temporale) and the [Sanctorale](https://en.wikipedia.org/wiki/Sanctorale).

The [Editio Typica](https://en.wikipedia.org/wiki/Editio_typica) of the Roman Missal is the official source for the celebrations of the liturgical year,
and all language editions of the Roman Missal are based off of the Latin Editio Typica published by the [Dicastery for
Divine Worship and the Discipline of the Sacraments](https://www.cultodivino.va/en.html).
In addition to the Roman Missal, liturgical celebrations (and therefore their canonical IDs) can also be established by
Decrees of the Dicastery for Divine Worship and the Discipline of the Sacraments, before being eventually incorporated
into a subsequent edition of the Roman Missal.

The Roman Missal is a living source, inasmuch as it can be revised and new editions can be published.
Liturgical celebrations from the Temporale and the Sanctorale cycles can be added or removed from one edition to the next.
Consequently, the CLEDR will need to be revised with each new edition of the Latin Roman Missal.
The year in which any given Editio Typica or revised edition of an Editio Typica was published shall be a sub-property of all canonicalized ids in the CLEDR,
and shall be referred to via its canonicalized id as set in the [Common Liturgical Books Data
Repository](https://github.com/CatholicOS/clbdr) (which absorbed the former CRMETDR; the edition keys are unchanged).

## Work in Progress

The [liturgical_events.md](liturgical_events.md) document contains the current state of the work in progress for
defining a standardized list of canonical IDs for liturgical celebrations in the Catholic liturgy. This document maps
IDs from multiple existing sources:

- **LitCal API** (`litcal_key`): IDs from the [Liturgical Calendar API](https://github.com/Liturgical-Calendar/LiturgicalCalendarAPI)
- **RomCal API** (`romcal_key`): IDs from the [RomCal](https://github.com/romcal/romcal) liturgical calendar library
- **ePrex app** (`eprex_key`): IDs from the [ePrex](https://www.eprex.org/) app (partial coverage, some celebrations marked as missing)

The [calendarium-romanum](https://github.com/igneus/calendarium-romanum) Ruby gem was considered but is not currently
included, as its HTTP API does not expose celebration identifiers.

The goal is to establish a unified, canonical identifier system that can serve as a reference for interoperability between different liturgical calendar implementations.

The scripts used to generate the mappings and documentation are available in the [liturgical-calendar-ids](https://github.com/JohnRDOrazio/liturgical-calendar-ids) repository.

## Celebration ID registry

[`data/celebration_ids.json`](data/celebration_ids.json) holds the canonical ID of every celebration the
[Liturgical Calendar API](https://github.com/Liturgical-Calendar/LiturgicalCalendarAPI) defines, with the API's current
event keys mapped onto it. Its entries are drafts for review by the Catholic Engineering Task Force. The rules are those
of the API's design ([LiturgicalCalendarAPI#1300](https://github.com/Liturgical-Calendar/LiturgicalCalendarAPI/issues/1300),
`docs/superpowers/specs/2026-12-29-celebration-ids-design.md`). In short:

- an ID names a **celebration**, not a person: where one subject has several celebrations in a calendar (the Nativity
  and the Passion of Saint John the Baptist), each takes its own lemma;
- an ID is `slug`, or `owner:slug` for a celebration particular to one nation, wider region or diocese; a slug is
  lowercase ASCII words joined by `-`, and an owner is a nation code (`pl`), a wider region id (`europe`) or a
  [CECDR](https://github.com/CatholicOS/cecdr) id without `circ:` (`it-agrigento`);
- a saint's ID is the slug of the [crmedr](https://github.com/CatholicOS/crmedr) eulogy (`mr:0815-stanislaus-kostka` →
  `stanislaus-kostka`); a saint with no eulogy yet (beatified or canonized after 2004) gets a **provisional** ID;
- the temporale uses short Latin lemmas (`pascha`, `nativitas-domini`), and the engine's generated weekdays follow
  patterns (`data/weekday_patterns.json`);
- identity is settled by the [Cathopedia](https://data.cathopedia.org) item (QID); rank and rite are data, never part
  of an ID; the ID carries no namespace.

Each entry has these fields:

| Field         | Meaning                                                                                 |
|---------------|-----------------------------------------------------------------------------------------|
| `id`          | the canonical ID                                                                        |
| `rite`        | the rites that keep it (`roman`, `ambrosian`)                                           |
| `owner`       | for a `particular` celebration, its nation, wider region or diocese; otherwise `null`   |
| `kind`        | `temporale`, `sanctorale`, `generic` (as a cathedral's dedication) or `particular`      |
| `cathopedia`  | the Cathopedia QID, or `null`                                                           |
| `martyrology` | the crmedr eulogy IDs of its subjects                                                   |
| `title_la`    | its Latin title, where the sources give one                                             |
| `source`      | the layer that first defines it (a missal, a decree, a calendar)                        |
| `litcal_keys` | the API's current event keys that become this ID                                        |
| `status`      | `draft`, `reviewed` or `provisional`                                                    |
| `match`       | how the draft was made: `curated`, `pattern`, `same-day`, `other-day` or `minted`       |
| `note`        | what a reviewer should know                                                             |

The scripts are standard-library Python, run from the repository root in this order (crmedr and cecdr checked out
beside it):

1. `python3 scripts/litcal_inventory.py ../LiturgicalCalendarAPI` writes `data/litcal_keys.json`, every key the API's
   source data defines;
2. `python3 scripts/mint_temporale.py` adds the temporale and the generated weekdays;
3. `python3 scripts/mint_sanctorale.py ../crmedr ../cecdr` adds the saints and particular celebrations, and writes
   [`docs/mint-report.md`](docs/mint-report.md), the list of drafts to check;
4. `python3 scripts/cathopedia.py suggest ../crmedr` writes candidate QIDs to `data/cathopedia_review.json`;
5. `python3 scripts/lint_registry.py ../crmedr ../cecdr` checks the registry, and `python3 scripts/cathopedia.py check
   ../crmedr` its QIDs.

The minting scripts only add entries: they never change one already in the registry. To review an entry, edit it (its
`id`, its QID from the candidates, its eulogies), set `"status": "reviewed"`, and run the linter; a reviewed entry is
never touched again by a script. The tests run with `python3 -m unittest discover -s tests`.

## License

The data and documentation in this repository are licensed under the [Creative Commons
Attribution-NonCommercial-NoDerivatives 4.0 International License](https://creativecommons.org/licenses/by-nc-nd/4.0/)
(CC BY-NC-ND 4.0). See [`LICENSE`](LICENSE) for the full legal code.
