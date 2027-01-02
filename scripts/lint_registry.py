#!/usr/bin/env python3
"""Lint the celebration ID registry against the ID rules and the API's key inventory.

    python3 scripts/lint_registry.py /path/to/crmedr /path/to/cecdr

Reads data/celebration_ids.json and data/litcal_keys.json. Errors fail (exit 1), warnings inform:

- grammar             an ID is `slug` or `owner:slug`, lowercase ASCII words joined by hyphens;
- unique-id           no ID is used twice;
- enum                rite, kind and status take their allowed values;
- key-once            a LitCal key belongs to one entry;
- key-coverage        every inventory or generated key belongs to an entry, and every entry key is one of them;
- owner-kind          only a particular celebration has an owner, and it always has one;
- owner-prefix        an ID has a prefix exactly when it has an owner, and the prefix is that owner;
- owner-known         an owner is a nation, a wider region or a CECDR circumscription;
- martyrology-known   a martyrology reference is a crmedr eulogy ID (current or deprecated), or a person ID under one;
- qid-form            a Cathopedia reference is a QID (Q123), not a URL;
- provisional-has-no-eulogy  a provisional ID is for a celebration with no eulogy yet;
- merge-collision     two keys merged into one ID are not both created on one calendar's chain in one year;
- ambiguous-slug      (warning) the ID adopts a crmedr slug that names several subjects without its day;
- ambiguous-stale     (warning) data/crmedr_ambiguous_slugs.json lists a slug that fewer than two current crmedr
                      eulogies carry any more (entries linked by same_eulogy count as one): crmedr settled it,
                      so the entry goes.
"""
import json
import re
import sys
from collections import Counter, namedtuple
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REGISTRY = ROOT / "data" / "celebration_ids.json"
INVENTORY = ROOT / "data" / "litcal_keys.json"
AMBIGUOUS = ROOT / "data" / "crmedr_ambiguous_slugs.json"

Finding = namedtuple("Finding", "level code id message detail", defaults=(None,))

SLUG = r"[a-z0-9]+(?:-[a-z0-9]+)*"
ID = re.compile(rf"(?:({SLUG}):)?({SLUG})")
QID = re.compile(r"Q[0-9]+")
NATIONAL_MISSAL = re.compile(r"missal:propriumdesanctis_([A-Z]{2})_\d{4}")
RITES = {"roman", "ambrosian"}
KINDS = {"temporale", "sanctorale", "generic", "particular"}
STATUSES = {"draft", "reviewed", "provisional"}


def load_registry(path=REGISTRY):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def save_registry(path, registry):
    registry["entries"] = sorted(registry["entries"], key=lambda e: e["id"])
    registry["entry_count"] = len(registry["entries"])
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(registry, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


def _read(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def crmedr_entries(crmedr_root):
    return _read(Path(crmedr_root) / "data" / "martyrology_ids.json")["entries"]


def crmedr_ids(crmedr_root):
    return {e["id"] for e in crmedr_entries(crmedr_root)}


def stale_ambiguous(ambiguous, entries):
    """The listed slugs that fewer than two current (not deprecated) eulogies carry. Entries crmedr links by
    `same_eulogy` (one eulogy printed on different days in different editions) count as one eulogy, which carries
    every slug of its entries."""
    current = [e for e in entries if not e.get("deprecated")]
    parent = {e["id"]: e["id"] for e in current}

    def root(i):
        while parent[i] != i:
            i = parent[i]
        return i
    for e in current:
        for other in e.get("same_eulogy") or ():
            if other in parent:
                parent[root(other)] = root(e["id"])
    slugs_of = {}
    for i in parent:
        slugs_of.setdefault(root(i), set()).add(re.sub(r"^mr:\d{4}-", "", i))
    eulogies = Counter(s for slugs in slugs_of.values() for s in slugs)
    return sorted(s for s in ambiguous if eulogies[s] < 2)


def cecdr_owners(cecdr_root):
    data = _read(Path(cecdr_root) / "data" / "circumscriptions.json")
    return {e["id"].removeprefix("circ:") for e in data["entries"]}


def ambiguous_slugs():
    return {s["slug"]: s for s in _read(AMBIGUOUS)["slugs"]}


def chains(inventory):
    """{chain name: {(rite, layer)}}: the layers whose rows that calendar (or the general calendar) keeps.

    A layer name (missal:propriumdetempore) can exist in both rites, so layers are told apart by rite."""
    general = {}
    national = {}
    for info in inventory["keys"].values():
        for layer in info["layers"]:
            name = layer["layer"]
            m = NATIONAL_MISSAL.fullmatch(name)
            if m:
                national.setdefault(m.group(1), set()).add(name)
            elif name.startswith(("missal:", "decree:")):
                general.setdefault(layer["rite"], set()).add(name)
    out = {f"general:{rite}": {(rite, l) for l in layers} for rite, layers in general.items()}
    for cal, info in inventory["calendars"].items():
        rite = info["rite"]
        layers = {cal, *info["parents"], *general.get(rite, set())}
        nation = next((p for p in [cal, *info["parents"]] if p.startswith("nation:")), None)
        if nation:
            layers |= national.get(nation.removeprefix("nation:"), set())
        out[cal] = {(rite, l) for l in layers}
    return out


def _overlap(a, b):
    """Whether two rows' liturgical years overlap (until_year exclusive, None unbounded)."""
    lo = max(a.get("since_year") or 0, b.get("since_year") or 0)
    hi = min(a.get("until_year") or 10**6, b.get("until_year") or 10**6)
    return lo < hi


def _collision(merged, created, all_chains):
    """(calendar, key, key) for two merged keys that one calendar would define in the same year, else None."""
    return next(_collisions(merged, created, all_chains), None)


def _collisions(merged, created, all_chains):
    """Every (calendar, key, key) of two merged keys that one calendar would define in the same year."""
    for cal, layers in sorted(all_chains.items()):
        for i, a in enumerate(merged):
            for b in merged[i + 1:]:
                for la in created[a]:
                    if (la["rite"], la["layer"]) not in layers:
                        continue
                    if any((lb["rite"], lb["layer"]) in layers and _overlap(la, lb) for lb in created[b]):
                        yield cal, a, b
                        break


def _check_entry(e, known_owners, mr_ids, ambiguous, out):
    eid = e.get("id", "")
    m = ID.fullmatch(eid) if isinstance(eid, str) else None
    if not m:
        out.append(Finding("error", "grammar", eid, "not `slug` or `owner:slug` in lowercase ASCII"))
    for field, allowed, value in (("rite", RITES, e.get("rite") or []), ("kind", KINDS, [e.get("kind")]),
                                  ("status", STATUSES, [e.get("status")])):
        bad = [v for v in value if v not in allowed]
        if bad or not value:
            out.append(Finding("error", "enum", eid, f"{field} {bad or value} not in {sorted(allowed)}"))
    owner = e.get("owner")
    if (e.get("kind") == "particular") != (owner is not None):
        out.append(Finding("error", "owner-kind", eid, "only a particular celebration has an owner, and it must"))
    if m and m.group(1) != owner:
        out.append(Finding("error", "owner-prefix", eid, f"the ID's prefix {m.group(1)!r} is not its owner {owner!r}"))
    if owner is not None and owner not in known_owners:
        out.append(Finding("error", "owner-known", eid, f"owner {owner!r} is no nation, wider region or circumscription"))
    for ref in e.get("martyrology") or []:
        if ref.split("/", 1)[0] not in mr_ids:
            out.append(Finding("error", "martyrology-known", eid, f"{ref} is not a crmedr eulogy"))
    qid = e.get("cathopedia")
    if qid is not None and not QID.fullmatch(qid):
        out.append(Finding("error", "qid-form", eid, f"{qid!r} is not a data.cathopedia.org QID"))
    if e.get("status") == "provisional" and e.get("martyrology"):
        out.append(Finding("error", "provisional-has-no-eulogy", eid, "a provisional ID has no eulogy yet"))
    if m and m.group(2) in ambiguous:
        out.append(Finding("warning", "ambiguous-slug", eid,
                           f"crmedr slug {m.group(2)!r} names more than one subject without its day "
                           f"({ambiguous[m.group(2)]['status']}; {ambiguous[m.group(2)]['issue'].replace('CatholicOS/', '')})"))


def lint(registry, inventory, crmedr_root, cecdr_root, generated=None, ambiguous=None):
    """generated: {key: (id, rites)} of the engine's generated keys; by default data/weekday_patterns.json's.
    ambiguous: {slug: entry} of the ambiguous crmedr slugs; by default data/crmedr_ambiguous_slugs.json's."""
    if generated is None:
        from mint_temporale import generated_keys
        generated = generated_keys()
    out = []
    keys = inventory["keys"]
    known_owners = ({c.removeprefix("nation:").lower() for c in inventory["calendars"] if c.startswith("nation:")}
                    | {c.removeprefix("wider_region:") for c in inventory["calendars"] if c.startswith("wider_region:")}
                    | cecdr_owners(cecdr_root))
    entries = crmedr_entries(crmedr_root)
    mr_ids = {e["id"] for e in entries}
    if ambiguous is None:
        ambiguous = ambiguous_slugs()
    for slug in stale_ambiguous(ambiguous, entries):
        out.append(Finding("warning", "ambiguous-stale", None,
                           f"{slug!r} is listed as ambiguous, but fewer than two current crmedr eulogies carry it"))
    seen_ids, owner_of_key = set(), {}
    for e in registry["entries"]:
        eid = e.get("id")
        if eid in seen_ids:
            out.append(Finding("error", "unique-id", eid, "ID used twice"))
        seen_ids.add(eid)
        _check_entry(e, known_owners, mr_ids, ambiguous, out)
        for k in e.get("litcal_keys") or []:
            if k in owner_of_key:
                out.append(Finding("error", "key-once", eid, f"{k} already belongs to {owner_of_key[k]}"))
            owner_of_key.setdefault(k, eid)
            if k not in keys and k not in generated:
                out.append(Finding("error", "key-coverage", eid, f"{k} is not an API key"))
    for k in [*keys, *generated]:
        if k not in owner_of_key:
            out.append(Finding("error", "key-coverage", None, f"{k} belongs to no entry"))
    all_chains = chains(inventory)
    for e in registry["entries"]:
        merged = [k for k in e.get("litcal_keys") or [] if k in keys]
        if len(merged) < 2:
            continue
        created = {k: [l for l in keys[k]["layers"] if l["action"] == "createNew"] for k in merged}
        for hit in dict.fromkeys(_collisions(merged, created, all_chains)):
            out.append(Finding("error", "merge-collision", e["id"], f"{hit[0]} would define {hit[1]} and {hit[2]}", hit))
    return out


ALLOW = ROOT / "data" / "lint_allow.json"


def _allowed(f, item):
    """An allowlist item names an ID, or for a merge collision an ID, its calendar and its two keys."""
    if isinstance(item, str):
        return f.id == item
    return (f.id == item["id"] and f.detail is not None and f.detail[0] == item["calendar"]
            and sorted(f.detail[1:]) == sorted(item["keys"]))


def allow(findings, allowed):
    """Findings with the errors `allowed` names ({code: [item, …]}) made warnings: known data to fix elsewhere."""
    return [f._replace(level="warning") if f.level == "error" and any(_allowed(f, i) for i in allowed.get(f.code, ()))
            else f for f in findings]


def main(argv):
    if len(argv) != 3:
        print("usage: lint_registry.py /path/to/crmedr /path/to/cecdr", file=sys.stderr)
        return 2
    allowed = {k: v for k, v in _read(ALLOW).items() if not k.startswith("$")} if ALLOW.is_file() else {}
    findings = allow(lint(load_registry(), _read(INVENTORY), argv[1], argv[2]), allowed)
    for f in findings:
        print(f"{f.level}: {f.code}: {f.id or '-'}: {f.message}")
    errors = sum(f.level == "error" for f in findings)
    print(f"{errors} errors, {len(findings) - errors} warnings")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
