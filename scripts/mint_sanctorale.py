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
import re
import sys
from collections import Counter, namedtuple
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from lint_registry import INVENTORY, REGISTRY, ambiguous_slugs, lint, load_registry, save_registry  # noqa: E402
from slugs import COMMON_NAMES, head, propose_slug, stems, tokens  # noqa: E402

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
        self.heads = {}
        for e in self.entries:
            self.by_day.setdefault((e["month"], e["day"]), []).append(e["id"])
            sets = [stems(tokens(n)) for n in names.get(e["id"], [])] + [stems(tokens(_slug(e["id"]).replace("-", " ")))]
            self.name_stems[e["id"]] = [s for s in sets if s]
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


def match(info, crmedr, key=""):
    have = _key_stems(key, info)
    days = {(l["month"], l["day"]) for l in info["layers"] if l["action"] == "createNew" and l["month"]}
    best, best_score = None, 0
    for day in sorted(days):
        for mrid in crmedr.by_day.get(day, []):
            # the eulogy's whole name, at least two of its words, or its subject's own name if not a common one
            score = max((len(have & s) for s in crmedr.name_stems[mrid] if len(have & s) >= min(2, len(s))), default=0)
            if not score and have & crmedr.heads[mrid]:
                score = 1
            if score > best_score:
                best, best_score = mrid, score
    if best:
        same = sorted(m for d in days for m in crmedr.by_day.get(d, []) if _slug(m) == _slug(best))
        return Match("same-day", same, _slug(best))
    names = _name_stems(key, info)
    slugs = {_slug(mrid) for mrid, sets in crmedr.name_stems.items() if any(len(s) >= 2 and s in names for s in sets)}
    if len(slugs) == 1:
        slug = slugs.pop()
        return Match("other-day", crmedr.of_slug(slug), slug)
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


def _place(registry, by_id, key, new):
    """Put key in the entry with new's ID, or add new; return 1 when an entry was added."""
    old = by_id.get(new["id"])
    if old is None:
        new["litcal_keys"] = [key]
        registry["entries"].append(new)
        by_id[new["id"]] = new
        return 1
    if old["status"] != "reviewed" and key not in old["litcal_keys"]:
        old["litcal_keys"].append(key)
        old["rite"] += [r for r in new["rite"] if r not in old["rite"]]
    return 0


def add_sanctorale(registry, inventory, crmedr, cecdr, curated=None):
    curated = _read(CURATED) if curated is None else curated
    held = {k for e in registry["entries"] for k in e["litcal_keys"]}
    by_id = {e["id"]: e for e in registry["entries"]}
    decided, to_mint = [], []
    for key, info in inventory["keys"].items():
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
        elif general:
            decided.append((key, _entry(propose_slug(_title(info)), info, "sanctorale", None, (), "minted",
                                        "provisional", source)))
        else:
            to_mint.append((key, info, owner, source))
    ids = _minted_ids([(key, owner, _title(info)) for key, info, owner, _ in to_mint], by_id)
    for key, info, owner, source in to_mint:
        decided.append((key, _entry(ids[key], info, "particular", owner, (), "minted", "draft", source)))
    added = 0
    for key, new in decided:
        added += _place(registry, by_id, key, new)
    return added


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


def write_report(registry, inventory, path=REPORT, findings=()):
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
             "`data/sanctorale_curated.json`), then set `status` to `reviewed`.", ""]
    lines += _table(sorted(counts.items()), ["Match", "Entries"])
    sections = [
        ("Other day", "A crmedr subject whose whole name the key's names contain, kept on another day.",
         [e for e in entries if e["match"] == "other-day"]),
        ("Same day, one shared word", "A eulogy of the key's day sharing a single word with it.",
         [e for e in entries if e["note"] == "same day, one shared word"]),
        ("Ambiguous crmedr slugs", "The slug names more than one subject without its day (crmedr#324).",
         [e for e in entries if e["id"].split(":")[-1] in ambiguous]),
        ("Merged keys", "Several LitCal keys become one ID.", [e for e in entries if len(e["litcal_keys"]) > 1]),
        ("Minted", "No eulogy: the slug is a placeholder from the title, to put in crmedr's form.",
         [e for e in entries if e["match"] == "minted" and e["status"] != "provisional"]),
        ("Provisional", "No eulogy yet in the general calendar (spec rule 7).",
         [e for e in entries if e["status"] == "provisional"]),
    ]
    for title, blurb, sel in sections:
        lines += ["", f"## {title}", "", f"{blurb} ({len(sel)})", ""] + _table(rows(sel, lambda e: e["note"] or ""), header)
    collisions = [f for f in findings if f.code == "merge-collision"]
    lines += ["", "## Merge collisions", "",
              "One calendar would define two keys of one ID. Where the keys are one celebration, the API holds a",
              "duplicate to fix before the swap; where they are two celebrations of one subject, give each an event",
              f"lemma in `data/sanctorale_curated.json`. ({len(collisions)})", ""]
    lines += _table([(f"`{f.id}`", f.message) for f in collisions], ["ID", "Collision"])
    Path(path).parent.mkdir(exist_ok=True)
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return dict(counts)


def main(argv):
    if len(argv) != 3:
        print("usage: mint_sanctorale.py /path/to/crmedr /path/to/cecdr", file=sys.stderr)
        return 2
    registry = load_registry(REGISTRY)
    inventory = _read(INVENTORY)
    added = add_sanctorale(registry, inventory, Crmedr(argv[1]), Cecdr(argv[2]))
    save_registry(REGISTRY, registry)
    counts = write_report(registry, inventory, REPORT, lint(registry, inventory, argv[1], argv[2]))
    print(f"{added} entries added; {counts}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
