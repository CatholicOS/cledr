#!/usr/bin/env python3
"""Inventory every event key the Liturgical Calendar API defines in its source data.

    python3 scripts/litcal_inventory.py /path/to/LiturgicalCalendarAPI

Writes data/litcal_keys.json: for each key, its rites, whether it belongs to the temporale, every layer
(missal, decree, wider region, nation, diocese) that has a row for it, and its names in each i18n file;
and, for each calendar, the calendars it inherits from. Keys the engine generates (weekdays) are not in
the source data: data/weekday_patterns.json covers them.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "litcal_keys.json"
RITES = ("roman", "ambrosian")
TEMPORALE = "propriumdetempore"


def _read(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _names(folder):
    """{locale: {key: name}} from a folder's i18n/, Latin first."""
    out = {}
    i18n = folder / "i18n"
    if not i18n.is_dir():
        return out
    files = sorted(i18n.glob("*.json"), key=lambda p: (p.stem != "la", p.stem))
    for f in files:
        data = _read(f)
        if isinstance(data, dict):
            out[f.stem] = {k: v for k, v in data.items() if isinstance(v, str)}
    return out


class _Collector:
    def __init__(self):
        self.keys = {}
        self.calendars = {}

    def add(self, key, rite, layer, action, month, day, names, url=None, name_key=None, temporale=False, years=(None, None)):
        info = self.keys.setdefault(key, {"rite": [], "kind_hint": "sanctorale", "layers": [], "names": {}, "name_keys": []})
        if rite not in info["rite"]:
            info["rite"].append(rite)
        if temporale:
            info["kind_hint"] = "temporale"
        entry = {"layer": layer, "rite": rite, "action": action, "month": month, "day": day,
                 "since_year": years[0], "until_year": years[1]}
        if url:
            entry["url"] = url
        info["layers"].append(entry)
        if name_key and name_key != key and name_key not in info["name_keys"]:
            info["name_keys"].append(name_key)
        for locale, table in names.items():
            for k in (key, name_key):
                if k and k in table:
                    info["names"].setdefault(locale, table[k])

    def rows(self, rows, rite, layer, folder):
        names = _names(folder)
        for row in rows:
            ev = row.get("liturgical_event", {})
            meta = row.get("metadata", {})
            key = ev.get("event_key")
            if not key:
                continue
            self.add(key, rite, layer, meta.get("action", "createNew"), ev.get("month"), ev.get("day"), names,
                     url=meta.get("url"), name_key=ev.get("name_key"),
                     years=(meta.get("since_year"), meta.get("until_year")))


def build_inventory(api_root):
    api_root = Path(api_root)
    base = api_root / "jsondata" / "sourcedata" / "rite"
    if not all((base / rite / "missals").is_dir() for rite in RITES):
        raise ValueError(f"{api_root} is not a LiturgicalCalendarAPI checkout (no jsondata/sourcedata/rite/*/missals)")
    c = _Collector()
    for rite in RITES:
        for folder in sorted(p for p in (base / rite / "missals").glob("*") if p.is_dir()):
            structure = folder / f"{folder.name}.json"
            if not structure.is_file():
                continue
            names = _names(folder)
            edition = re.search(r"_(\d{4})$", folder.name)
            for row in _read(structure):
                # a Missal's row applies from the year of its edition (the temporale's from no year)
                since = row.get("since_year") or (int(edition.group(1)) if edition else None)
                c.add(row["event_key"], rite, f"missal:{folder.name}", "createNew", row.get("month"), row.get("day"),
                      names, temporale=folder.name == TEMPORALE, years=(since, row.get("until_year")))
        decrees = base / rite / "decrees" / "decrees.json"
        if decrees.is_file():
            names = _names(decrees.parent)
            for row in _read(decrees):
                ev, meta = row.get("liturgical_event", {}), row.get("metadata", {})
                if ev.get("event_key"):
                    c.add(ev["event_key"], rite, f"decree:{row['decree_id']}", meta.get("action", "createNew"),
                          ev.get("month"), ev.get("day"), names, url=meta.get("url"), name_key=ev.get("name_key"),
                          years=(meta.get("since_year"), meta.get("until_year")))
        cal = base / rite / "calendars"
        for folder in sorted(p for p in (cal / "wider_regions").glob("*") if p.is_dir()):
            data = _read(folder / f"{folder.name}.json")
            c.calendars[f"wider_region:{folder.name}"] = {"type": "wider_region", "rite": rite, "parents": []}
            c.rows(data.get("litcal", []), rite, f"wider_region:{folder.name}", folder)
        for folder in sorted(p for p in (cal / "nations").glob("*") if p.is_dir()):
            data = _read(folder / f"{folder.name}.json")
            meta = data.get("metadata", {})
            regions = meta.get("wider_regions") or ([meta["wider_region"]] if meta.get("wider_region") else [])
            c.calendars[f"nation:{folder.name}"] = {"type": "nation", "rite": rite,
                                                    "parents": [f"wider_region:{r}" for r in regions]}
            c.rows(data.get("litcal", []), rite, f"nation:{folder.name}", folder)
        for nation in sorted(p for p in (cal / "dioceses").glob("*") if p.is_dir()):
            for folder in sorted(p for p in nation.glob("*") if p.is_dir()):
                files = sorted(folder.glob("*.json"))
                if not files:
                    continue
                data = _read(files[0])
                nation_id = f"nation:{nation.name}"
                same_rite = c.calendars.get(nation_id, {}).get("rite") == rite
                parents = [nation_id] + c.calendars[nation_id]["parents"] if same_rite else []
                c.calendars[f"diocese:{folder.name}"] = {"type": "diocese", "rite": rite, "parents": parents}
                c.rows(data.get("litcal", []), rite, f"diocese:{folder.name}", folder)
    return {"api_commit": _commit(api_root), "keys": dict(sorted(c.keys.items())),
            "calendars": dict(sorted(c.calendars.items()))}


def _commit(api_root):
    try:
        return subprocess.run(["git", "-C", str(api_root), "rev-parse", "HEAD"], capture_output=True, text=True,
                              check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def main(argv):
    if len(argv) != 2:
        print(__doc__.strip().splitlines()[2].strip(), file=sys.stderr)
        return 2
    try:
        inv = build_inventory(argv[1])
    except ValueError as err:
        print(err, file=sys.stderr)
        return 2
    OUT.parent.mkdir(exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(inv, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    print(f"{len(inv['keys'])} keys, {len(inv['calendars'])} calendars")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
