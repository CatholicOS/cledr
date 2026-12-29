#!/usr/bin/env python3
"""Cathopedia QIDs for the registry: check the ones it has, suggest candidates for the ones it lacks.

    python3 scripts/cathopedia.py check <crmedr_root>
    python3 scripts/cathopedia.py suggest <crmedr_root>

`check` reports QIDs that do not exist (error) or redirect to another item (warning). `suggest` searches Cathopedia by
each QID-less entry's crmedr Italian subject name, else by its Italian LitCal name, and writes the candidates to
data/cathopedia_review.json; it never writes the registry. The Catholic Engineering Task Force copies accepted QIDs
into entries.

Every answer is cached in .cache/cathopedia/, keyed by the request, so a second run asks nothing.
"""

import hashlib
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from lint_registry import Finding  # noqa: E402
from mint_sanctorale import Crmedr  # noqa: E402
from slugs import HONORIFICS, fold  # noqa: E402

ITALIAN_HONORIFICS = {"san", "santo", "santa", "sant", "santi", "sante", "beato", "beata", "beati", "beate"}

API = "https://data.cathopedia.org/w/api.php"
USER_AGENT = "cledr-registry/0.1"
CACHE = ROOT / ".cache" / "cathopedia"
REGISTRY = ROOT / "data" / "celebration_ids.json"
INVENTORY = ROOT / "data" / "litcal_keys.json"
REVIEW = ROOT / "data" / "cathopedia_review.json"
BATCH = 50


def fetch(params):
    """The API's answer to `params` (format=json added), from the cache when it has it."""
    query = urllib.parse.urlencode(sorted({**params, "format": "json"}.items()))
    path = CACHE / f"{hashlib.sha256(query.encode()).hexdigest()}.json"
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    req = urllib.request.Request(f"{API}?{query}", headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.load(resp)
    CACHE.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data


def check(registry, fetch):
    by_qid = {}
    for e in registry["entries"]:
        if e.get("cathopedia"):
            by_qid.setdefault(e["cathopedia"], []).append(e["id"])
    qids = sorted(by_qid)
    out = []
    for i in range(0, len(qids), BATCH):
        chunk = qids[i:i + BATCH]
        ents = fetch({"action": "wbgetentities", "ids": "|".join(chunk), "props": "info", "redirects": "yes"})
        ents = ents.get("entities", {})
        moved = {e["redirects"]["from"]: e["redirects"]["to"] for e in ents.values() if e.get("redirects")}
        for qid in chunk:
            for id_ in by_qid[qid]:
                if qid in moved:
                    out.append(Finding("warning", "cathopedia-redirect", id_, f"{qid} redirects to {moved[qid]}"))
                elif qid not in ents or "missing" in ents[qid]:
                    out.append(Finding("error", "cathopedia-missing", id_, f"{qid} does not exist"))
    return out


def _search_name(name):
    """A name as Cathopedia labels it: no honorific before it, nothing after its first comma."""
    head = name.split(",", 1)[0].strip()
    while True:
        first, _, rest = head.partition(" ")
        word, apos, after = first.replace("’", "'").partition("'")
        if fold(word).strip(".") not in HONORIFICS | ITALIAN_HONORIFICS:
            return head
        head = (after + (" " + rest if rest else "")) if apos and after else rest


def _italian(entry, crmedr, inventory):
    for mrid in entry.get("martyrology", []):
        if crmedr.italian.get(mrid):
            return crmedr.italian[mrid]
    for key in entry.get("litcal_keys", []):
        names = inventory["keys"].get(key, {}).get("names", {})
        it = names.get("it") or next((v for k, v in sorted(names.items()) if k.startswith("it_")), None)
        if it:
            return it
    return None


def suggest(registry, crmedr, fetch, inventory=None):
    inventory = json.loads(INVENTORY.read_text(encoding="utf-8")) if inventory is None else inventory
    out = {}
    for e in registry["entries"]:
        if e.get("cathopedia"):
            continue
        name = _italian(e, crmedr, inventory)
        if not name:
            continue
        hits = fetch({"action": "wbsearchentities", "search": _search_name(name), "language": "it", "type": "item",
                      "limit": "5"}).get("search", [])
        if hits:
            out[e["id"]] = [{"qid": h["id"], "label": h.get("label"), "description": h.get("description")} for h in hits]
    return out


def main(argv):
    if len(argv) != 3 or argv[1] not in ("check", "suggest"):
        print(__doc__.strip().splitlines()[2], file=sys.stderr)
        return 2
    registry = json.loads(REGISTRY.read_text(encoding="utf-8"))
    if argv[1] == "check":
        findings = check(registry, fetch)
        for f in findings:
            print(f"{f.level}: {f.code}: {f.id}: {f.message}")
        print(f"{sum(f.level == 'error' for f in findings)} errors, {sum(f.level == 'warning' for f in findings)} warnings")
        return 1 if any(f.level == "error" for f in findings) else 0
    review = suggest(registry, Crmedr(argv[2]), fetch)
    REVIEW.write_text(json.dumps(review, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    todo = sum(1 for e in registry["entries"] if not e.get("cathopedia"))
    print(f"{len(review)} of {todo} entries without a QID have candidates; written to {REVIEW.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
