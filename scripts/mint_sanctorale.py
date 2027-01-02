#!/usr/bin/env python3
"""Add draft sanctorale entries to the registry, matched to crmedr's eulogies, and write the review report.

    python3 scripts/mint_sanctorale.py /path/to/crmedr /path/to/cecdr

For every non-temporale key of data/litcal_keys.json that no entry holds yet:

1. data/sanctorale_curated.json, when it names the key, decides its ID (and kind, owner, eulogies);
2. otherwise a eulogy on one of the key's days whose subject shares a name with it gives its crmedr slug (same-day);
3. otherwise a single crmedr slug whose subject's whole name the key's names contain (other-day);
4. otherwise the ID is minted: `owner:slug` for a particular celebration, from its Latin title (else its vernacular
   one); a bare, provisional slug for a celebration of the general calendar (a saint with no eulogy yet).

It only adds: an entry already in the registry keeps every field. docs/mint-report.md lists what a reviewer must
check: the other-day matches, the weak same-day ones, the minted and provisional IDs, the merged keys, the IDs that
adopt an ambiguous crmedr slug (crmedr#324) and the linter's merge collisions.
"""
import json
from datetime import date, timedelta
import re
import sys
from collections import Counter, namedtuple
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from lint_registry import (INVENTORY, REGISTRY, _collision, ambiguous_slugs, chains, lint, load_registry,  # noqa: E402
                           save_registry)
from slugs import COMMON_NAMES, STOP, fold, head, propose_slug, stems, tokens, words  # noqa: E402

CURATED = ROOT / "data" / "sanctorale_curated.json"
REPORT = ROOT / "docs" / "mint-report.md"
NATIONAL_MISSAL = re.compile(r"missal:propriumdesanctis_([A-Z]{2})_\d{4}")
AUTO = ("same-day", "other-day", "minted")

Match = namedtuple("Match", "tier eulogy_ids slug")


def _read(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _slug(mrid):
    return mrid.split("-", 1)[1]


class Crmedr:
    """crmedr's current eulogies, by day, with the stems of each subject's names."""

    def __init__(self, root):
        root = Path(root)
        self.italian = {}
        self.entries = [e for e in _read(root / "data" / "martyrology_ids.json")["entries"] if not e.get("deprecated")]
        names = {}
        for lang in ("la", "it", "en"):
            path = root / "i18n" / f"{lang}.json"
            if path.is_file():
                for k, v in _read(path).items():
                    if v:
                        names.setdefault(k, []).append(v)
                        if lang == "it":
                            self.italian[k] = v
        self.by_day = {}
        self.name_stems = {}
        self.name_tokens = {}
        self.place_stems = {}
        self.heads = {}
        for e in self.entries:
            self.by_day.setdefault((e["month"], e["day"]), []).append(e["id"])
            sets = [stems(tokens(n)) for n in names.get(e["id"], [])] + [stems(tokens(_slug(e["id"]).replace("-", " ")))]
            self.name_stems[e["id"]] = [s for s in sets if s]
            self.name_tokens[e["id"]] = set().union(tokens(_slug(e["id"]).replace("-", " ")),
                                                    *(tokens(n) for n in names.get(e["id"], [])))
            places = [p.get(f) for p in e.get("places", []) for f in ("la", "it", "label") if p.get(f)]
            self.place_stems[e["id"]] = set().union(set(), *(stems(tokens(p)) for p in places))
            heads = {head(n) for n in names.get(e["id"], [])} | {_slug(e["id"]).split("-")[0]}
            self.heads[e["id"]] = stems({h for h in heads if h}) - COMMON_NAMES

    def of_slug(self, slug):
        return sorted(e["id"] for e in self.entries if _slug(e["id"]) == slug)


class Cecdr:
    """CECDR circumscriptions by the API's diocese id."""

    def __init__(self, root):
        data = _read(Path(root) / "data" / "circumscriptions.json")
        self.by_litcal = {e["litcal_id"]: e["id"].removeprefix("circ:") for e in data["entries"] if e.get("litcal_id")}

    def owner(self, diocese_id):
        return self.by_litcal.get(diocese_id)


def _camel(key):
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", key)


def _key_stems(key, info):
    return stems(set().union(tokens(_camel(key)), *(tokens(n) for n in info["names"].values())))


def _name_stems(key, info):
    sets = [stems(tokens(n)) for n in [_camel(key), *info["names"].values()]]
    return [s for s in sets if s]


CONJUNCTIONS = {"e", "et", "and", "en", "i", "und", "y", "es", "ed"}


def _joined_names(name):
    """Whether a name joins two subjects: a conjunction before a capitalised word (Felicis et Abundii), not a rank
    (püspök és vértanú)."""
    ws = name.replace(",", " ").split()
    return any(fold(a) in CONJUNCTIONS and b[:1].isupper() and not set(words(b)) <= STOP for a, b in zip(ws, ws[1:]))


def _crmedr_language_names(info):
    """A key's Latin, Italian and English names: the languages crmedr names its subjects in."""
    return [n for lang, n in info["names"].items() if lang.split("_")[0] in ("la", "it", "en")]


def _several_subjects(info):
    return any(_joined_names(n) for n in _crmedr_language_names(info))


def _days(info):
    return {(l["month"], l["day"]) for l in info["layers"] if l["action"] == "createNew" and l["month"]}


def _near(day, reach=3):
    """The days within `reach` of a (month, day), the day itself left out (a leap year, so 29 February is one)."""
    d = date(2024, *day)
    return {((d + timedelta(n)).month, (d + timedelta(n)).day) for n in range(-reach, reach + 1) if n}


def match(info, crmedr, key=""):
    have = _key_stems(key, info)
    days = _days(info)
    best, best_score = None, 0
    for day in sorted(days):
        for mrid in crmedr.by_day.get(day, []):
            # the eulogy's whole name, at least two of its words, or its subject's own name if not a common one
            score = max((len(have & s) for s in crmedr.name_stems[mrid] if len(have & s) >= min(2, len(s))), default=0)
            if not score and have & crmedr.heads[mrid]:
                score = 1
            if score > best_score:
                best, best_score = mrid, score
    if not best:
        # one surname or other distinctive word (not a given name, not a place) shared with one eulogy of the day only
        found = {m for d in days for m in crmedr.by_day.get(d, [])
                 if {s for s in have & set().union(*crmedr.name_stems[m])
                     if len(s) >= 5 and s not in COMMON_NAMES and s not in crmedr.place_stems[m]}}
        if len({_slug(m) for m in found}) == 1:
            best = found.pop()
    if best:
        same = sorted(m for d in days for m in crmedr.by_day.get(d, []) if _slug(m) == _slug(best))
        return Match("same-day", same, _slug(best))
    names = _name_stems(key, info)
    slugs = {_slug(mrid) for mrid, sets in crmedr.name_stems.items() if any(len(s) >= 2 and s in names for s in sets)}
    if len(slugs) == 1:
        slug = slugs.pop()
        return Match("other-day", crmedr.of_slug(slug), slug)
    # a few days off (a diocese keeping the saint on a free day nearby), by the subject's own name only
    heads = stems({h for h in (head(n) for n in info["names"].values()) if h}) - COMMON_NAMES
    near = set().union(set(), *(_near(d) for d in days)) - days
    several = _several_subjects(info)
    found = {m for d in near for m in crmedr.by_day.get(d, []) if heads & crmedr.heads[m]
             and (not several or have & set().union(*crmedr.name_stems[m]) - heads - crmedr.heads[m])}
    if len({_slug(m) for m in found}) == 1:
        slug = _slug(found.pop())
        return Match("near-day", sorted(m for d in near for m in crmedr.by_day.get(d, []) if _slug(m) == slug), slug)
    return Match("none", [], None)


def _created(info):
    return [l for l in info["layers"] if l["action"] == "createNew"] or info["layers"]


def _owner(layer, cecdr):
    """(owner, general): the owner of a celebration minted on this layer, and whether it is the general calendar's."""
    name = layer["layer"]
    m = NATIONAL_MISSAL.fullmatch(name)
    if m:
        return m.group(1).lower(), False
    kind, _, ident = name.partition(":")
    if kind in ("missal", "decree"):
        return None, True
    if kind == "nation":
        return ident.lower(), False
    if kind == "wider_region":
        return ident, False
    return cecdr.owner(ident) or ident, False


def _source(layer):
    kind, _, ident = layer["layer"].partition(":")
    if kind == "missal":
        return ident
    return layer.get("url") or layer["layer"]


def _entry(id_, info, kind, owner, martyrology, match_tier, status, source, note=None, cathopedia=None):
    return {"id": id_, "rite": list(info["rite"]), "owner": owner, "kind": kind, "cathopedia": cathopedia,
            "martyrology": list(martyrology), "title_la": info["names"].get("la"), "source": source,
            "litcal_keys": [], "status": status, "match": match_tier, "note": note}


def _place(registry, by_id, key, new, frozen=(), refused=None):
    """Put key in the entry with new's ID, or add new; return 1 when an entry was added.

    An entry reviewed before this run (its ID in `frozen`) takes no new key: (key, ID) goes to `refused`."""
    old = by_id.get(new["id"])
    if old is None:
        new["litcal_keys"] = [key]
        registry["entries"].append(new)
        by_id[new["id"]] = new
        return 1
    if key in old["litcal_keys"]:
        return 0
    if old["status"] == "reviewed" and old["id"] in frozen:
        if refused is not None:
            refused.append((key, old["id"]))
        return 0
    old["litcal_keys"].append(key)
    old["rite"] = sorted(set(old["rite"]) | set(new["rite"]))
    return 0


def _namesets(info):
    """The stem sets of a key's names that can identify it: two stems or more, or one that is not a given name."""
    sets = {frozenset(stems(tokens(n))) for n in info["names"].values()}
    return {x for x in sets if len(x) >= 2 or (x and not x <= COMMON_NAMES)}


def add_sanctorale(registry, inventory, crmedr, cecdr, curated=None, refused=None):
    """Add entries for the keys no entry holds; return how many. A key whose entry was reviewed before this run is
    not added to it: (key, ID) goes to `refused`, for the report."""
    curated = _read(CURATED) if curated is None else curated
    keys = inventory["keys"]
    held = {k for e in registry["entries"] for k in e["litcal_keys"]}
    by_id = {e["id"]: e for e in registry["entries"]}
    decided, unmatched = [], []
    for key, info in keys.items():
        if key in held or info["kind_hint"] == "temporale":
            continue
        first = _created(info)[0]
        owner, general = _owner(first, cecdr)
        source = _source(first)
        if key in curated:
            c = curated[key]
            kind = c.get("kind", "sanctorale")
            decided.append((key, _entry(c["id"], info, kind, c.get("owner") if kind == "particular" else None,
                                        c.get("martyrology", ()), "curated", c.get("status", "draft"), source,
                                        c.get("note"))))
            continue
        m = match(info, crmedr, key)
        if m.slug:
            weak = None
            if m.tier == "same-day" and max((len(_key_stems(key, info) & s) for i in m.eulogy_ids
                                             for s in crmedr.name_stems[i]), default=0) < 2:
                weak = "same day, one shared word"
            decided.append((key, _entry(m.slug, info, "sanctorale", None, m.eulogy_ids, m.tier, "draft", source, weak)))
        else:
            unmatched.append((key, info, owner, general, source))

    # a key with no eulogy joins the one entry whose keys bear the same name (another rite, a beatus later a saint):
    # a one-word name only within a few days of theirs, and never where one calendar would then keep both keys
    index, members = {}, {}
    all_chains = chains(inventory)

    def learn(id_, key):
        members.setdefault(id_, []).append(key)
        for ns in _namesets(keys.get(key, {"names": {}})):
            index.setdefault(ns, set()).add(id_)

    def may_join(key, info, id_, ns):
        theirs = [k for k in members[id_] if k in keys]
        if len(ns) < 2:
            near = set().union(*(_days(info) | _near(d) for d in _days(info))) if _days(info) else set()
            if not near & set().union(set(), *(_days(keys[k]) for k in theirs)):
                return False
        merged = theirs + [key]
        created = {k: [l for l in keys[k]["layers"] if l["action"] == "createNew"] for k in merged}
        return _collision(merged, created, all_chains) is None

    for e in registry["entries"]:
        for k in e["litcal_keys"]:
            learn(e["id"], k)
    for key, new in decided:
        learn(new["id"], key)

    group_owner = {}
    decided_owner = {n["id"]: n["owner"] for _, n in decided}

    def owner_of(id_):
        if id_.startswith("~"):
            return group_owner[id_]
        return by_id[id_]["owner"] if id_ in by_id else decided_owner.get(id_)

    def may_own(id_, owner):
        # a group of keys still to mint ("~n") is joined only by a key of its own owner, an owned entry by none
        # of another owner; an ownerless entry is joined by any key
        if id_.startswith("~"):
            return group_owner[id_] == owner
        return owner is None or owner_of(id_) in (None, owner)

    def joined(key, info, owner=None):
        ids = {i for ns in _namesets(info) for i in index.get(ns, set())
               if may_own(i, owner) and may_join(key, info, i, ns)}
        return ids.pop() if len(ids) == 1 else None

    to_mint = []
    taken = set(by_id) | {n["id"] for _, n in decided}
    for key, info, owner, general, source in sorted(unmatched, key=lambda u: not u[3]):
        id_ = joined(key, info, None if general else owner)
        if id_ and id_.startswith("~"):
            learn(id_, key)
            to_mint.append((key, info, owner, source, id_))
        elif id_:
            learn(id_, key)
            decided.append((key, dict(next((n for k, n in decided if n["id"] == id_), None) or by_id[id_], id=id_)))
        elif general:
            id_, note = _free(propose_slug(_title(info)), taken)
            new = _entry(id_, info, "sanctorale", None, (), "minted", "provisional", source, note)
            decided.append((key, new))
            learn(new["id"], key)
        else:
            group = f"~{len(group_owner)}"
            group_owner[group] = owner
            learn(group, key)
            to_mint.append((key, info, owner, source, group))
    # one ID per group of keys to mint: its first key's title decides it
    firsts = {}
    for key, info, owner, _, group in to_mint:
        firsts.setdefault(group, (key, owner, _title(info)))
    ids = _minted_ids(list(firsts.values()), by_id)
    group_id = {}
    for group, (key, _, _) in firsts.items():
        group_id[group] = _free(ids[key], taken)
    for key, info, owner, source, group in to_mint:
        id_, note = group_id[group]
        decided.append((key, _entry(id_, info, "particular", owner, (), "minted", "draft", source, note)))
    added = 0
    frozen = {i for i, e in by_id.items() if e["status"] == "reviewed"}
    # a curated decision makes its entry, so that an automatic key of the same new ID only joins it
    for key, new in sorted(decided, key=lambda kn: kn[1]["match"] != "curated"):
        added += _place(registry, by_id, key, dict(new, rite=sorted(set(new["rite"]) | set(keys[key]["rite"]))), frozen, refused)
    return added


TAKEN = "placeholder taken by another celebration with this title, kept apart: give it its own ID"


def _free(id_, taken):
    """(id, note): `id_` if no other celebration has it, else `id_-2`, `id_-3`, … with a note; the result is taken."""
    free, note, n = id_, None, 2
    while free in taken:
        free, note, n = f"{id_}-{n}", TAKEN, n + 1
    taken.add(free)
    return free, note


def _minted_ids(candidates, by_id):
    """{key: owner:slug} for keys to mint, each taking as much of its title as tells it from the others of its owner.

    Titles of one owner with the same opening (Najswietsza Maryja Panna, ...) all keep their next comma-separated part,
    whatever order the keys come in; an ID already minted in the registry counts as taken.
    """
    parts = {key: 1 for key, _, _ in candidates}
    while True:
        seen = {}
        for key, owner, title in candidates:
            seen.setdefault(f"{owner}:{propose_slug(title, parts[key])}", []).append((key, title))
        grow = [k for id_, keys in seen.items()
                if len({t for _, t in keys}) > 1 or by_id.get(id_, {}).get("match") == "minted"
                for k, t in keys if parts[k] <= t.count(",")]
        if not grow:
            return {key: f"{owner}:{propose_slug(title, parts[key])}" for key, owner, title in candidates}
        for k in grow:
            parts[k] += 1


def _title(info):
    names = info["names"]
    return names.get("la") or next(iter(names.values()), "") or "untitled"


def _table(rows, header):
    """A Markdown table with its columns padded to one width (markdownlint MD060, aligned)."""
    cells = [list(header)] + [[str(c).replace("|", "\\|") for c in r] for r in rows]
    widths = [max(len(r[i]) for r in cells) for i in range(len(header))]

    def line(r):
        return "| " + " | ".join(c.ljust(w) for c, w in zip(r, widths)) + " |"

    return [line(cells[0]), "|" + "|".join("-" * (w + 2) for w in widths) + "|"] + [line(r) for r in cells[1:]]


def _key_sections(entries, inventory, crmedr):
    """The report's per-key sections: keys kept on several days, and same-day matches a reviewer could misread."""
    keys = inventory["keys"]
    several_days, different, subjects = [], [], []
    for e in sorted(entries, key=lambda e: e["id"]):
        for k in e["litcal_keys"]:
            info = keys.get(k)
            if not info:
                continue
            days = sorted(_days(info))
            if len(days) > 1:
                several_days.append((f"`{e['id']}`", k, ", ".join(f"{m}/{d}" for m, d in days),
                                     ", ".join(e["martyrology"])))
            if crmedr is None or e["match"] != "same-day" or not e["martyrology"]:
                continue
            title = _title(info)
            theirs = set().union(set(), *(crmedr.name_tokens.get(m, set()) for m in e["martyrology"]))
            mine = set().union(set(), *(tokens(n) for n in info["names"].values()))
            if mine and not mine & theirs:
                different.append((f"`{e['id']}`", k, title, ", ".join(e["martyrology"])))
            if _several_subjects(info):
                for n in _crmedr_language_names(info):
                    # four-letter prefixes: a Latin genitive (Nerei, Petri) meets its nominative (Nereus, Petrus)
                    if _joined_names(n) and {t[:4] for t in tokens(n)} - {t[:4] for t in theirs}:
                        subjects.append((f"`{e['id']}`", k, n, ", ".join(e["martyrology"])))
                        break
    header = ["ID", "LitCal key", "Days", "Eulogies"]
    out = ["", "## Several days", "",
           "A key the API creates on more than one day: one celebration moved, or two saints sharing a key (as",
           f"`StIsidore` before #939). Check that the eulogy is that of every day's celebration. ({len(several_days)})", ""]
    out += _table(several_days, header)
    if crmedr is not None:
        out += ["", "## Different name", "",
                f"A same-day match whose names share no whole word with the eulogy's (a stem only). ({len(different)})", ""]
        out += _table(different, ["ID", "LitCal key", "Name", "Eulogies"])
        out += ["", "## Several subjects", "",
                "A key naming several subjects, some of them in none of its eulogies: add theirs, or curate the key.",
                f"({len(subjects)})", ""]
        out += _table(subjects, ["ID", "LitCal key", "Name", "Eulogies"])
    return out


def write_report(registry, inventory, path=REPORT, findings=(), crmedr=None, refused=()):
    entries = [e for e in registry["entries"] if e["kind"] != "temporale"]
    counts = Counter(e["match"] for e in entries)

    def name(e):
        k = e["litcal_keys"][0] if e["litcal_keys"] else None
        names = inventory["keys"].get(k, {}).get("names", {}) if k else {}
        return e["title_la"] or next(iter(names.values()), "")

    def rows(sel, extra=lambda e: ""):
        return [(f"`{e['id']}`", ", ".join(e["litcal_keys"]), name(e), ", ".join(e["martyrology"]), extra(e))
                for e in sorted(sel, key=lambda e: e["id"])]

    header = ["ID", "LitCal keys", "Name", "Eulogies", "Note"]
    ambiguous = ambiguous_slugs()
    lines = ["# Mint report", "",
             "Generated by `scripts/mint_sanctorale.py`; do not edit. Every entry here is a draft for the Catholic",
             "Engineering Task Force: confirm or correct it in `data/celebration_ids.json` (or, before it is minted, in",
             "`data/sanctorale_curated.json`), then set `status` to `reviewed`; a provisional entry stays `provisional`",
             "until crmedr has its eulogy.", ""]
    lines += _table(sorted(counts.items()), ["Match", "Entries"])
    sections = [
        ("Other day", "A crmedr subject whose whole name the key's names contain, kept on another day.",
         [e for e in entries if e["match"] == "other-day"]),
        ("Same day, one shared word", "A eulogy of the key's day sharing a single word with it.",
         [e for e in entries if e["note"] == "same day, one shared word"]),
        ("Ambiguous crmedr slugs", "The slug names more than one subject without its day (crmedr#324).",
         [e for e in entries if e["id"].split(":")[-1] in ambiguous]),
        ("Merged keys", "Several LitCal keys become one ID.", [e for e in entries if len(e["litcal_keys"]) > 1]),
        ("Near day", "A eulogy a few days from the key's own, by the subject's own name (a diocese's free day).",
         [e for e in entries if e["match"] == "near-day"]),
        ("Minted", "No eulogy matched: the slug is a placeholder from the title, to put in crmedr's form.",
         [e for e in entries if e["match"] == "minted" and e["status"] != "provisional"]),
        ("Provisional", "No eulogy yet, in any calendar (spec rule 7): keep `provisional` until crmedr has one.",
         [e for e in entries if e["status"] == "provisional"]),
    ]
    for title, blurb, sel in sections:
        lines += ["", f"## {title}", "", f"{blurb} ({len(sel)})", ""] + _table(rows(sel, lambda e: e["note"] or ""), header)
    lines += _key_sections(entries, inventory, crmedr)
    collisions = [f for f in findings if f.code == "merge-collision"]
    lines += ["", "## Merge collisions", "",
              "One calendar would define two keys of one ID. Where the keys are one celebration, the API holds a",
              "duplicate to fix before the swap; where they are two celebrations of one subject, give each an event",
              f"lemma in `data/sanctorale_curated.json`. ({len(collisions)})", ""]
    lines += _table([(f"`{f.id}`", f.message) for f in collisions], ["ID", "Collision"])
    lines += ["", "## Refused by a reviewed entry", "",
              "A key matched an entry already reviewed, which takes no key unreviewed: add it there by hand, or curate",
              f"it in `data/sanctorale_curated.json`. Until then it belongs to no entry. ({len(refused)})", ""]
    lines += _table([(f"`{i}`", k) for k, i in sorted(refused, key=lambda r: (r[1], r[0]))], ["ID", "LitCal key"])
    Path(path).parent.mkdir(exist_ok=True)
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return dict(counts)


def main(argv):
    if len(argv) != 3:
        print("usage: mint_sanctorale.py /path/to/crmedr /path/to/cecdr", file=sys.stderr)
        return 2
    registry = load_registry(REGISTRY)
    inventory = _read(INVENTORY)
    refused = []
    added = add_sanctorale(registry, inventory, Crmedr(argv[1]), Cecdr(argv[2]), refused=refused)
    save_registry(REGISTRY, registry)
    crmedr = Crmedr(argv[1])
    counts = write_report(registry, inventory, REPORT, lint(registry, inventory, argv[1], argv[2]), crmedr, refused)
    print(f"{added} entries added; {counts}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
