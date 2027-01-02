import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from litcal_inventory import build_inventory  # noqa: E402
from lint_registry import lint, load_registry, save_registry, stale_ambiguous  # noqa: E402

FIX = ROOT / "tests" / "fixtures"
CRMEDR = FIX / "crmedr"
CECDR = FIX / "cecdr"


def entry(id_, keys, kind="sanctorale", owner=None, rite=("roman",), martyrology=(), status="draft", cathopedia=None):
    return {"id": id_, "rite": list(rite), "owner": owner, "kind": kind, "cathopedia": cathopedia,
            "martyrology": list(martyrology), "title_la": None, "source": None, "litcal_keys": list(keys),
            "status": status, "match": "curated", "note": None}


def valid_registry():
    return {"entries": [
        entry("pascha", ["Easter"], kind="temporale"),
        entry("dominica-i-adventus", ["Advent1"], kind="temporale", rite=("ambrosian",)),
        entry("gregorius-magnus", ["StGregoryGreat"], martyrology=["mr:0903-gregorius-magnus"], cathopedia="Q970"),
        entry("petrus-claver", ["StPeterClaver"], martyrology=["mr:0909-petrus-claver"]),
        entry("ambrosius", ["StAmbrose"], rite=("ambrosian",), martyrology=["mr:1207-ambrosius"]),
        entry("paulus-vi", ["StPaulVI"], status="provisional"),
        entry("testregion:sanctus-regionis", ["TestRegionSaint"], kind="particular", owner="testregion"),
        entry("xx:domina-nostra-testlandiae", ["OurLadyTestland"], kind="particular", owner="xx"),
        entry("xx-testdi:testinus", ["SanTestino"], kind="particular", owner="xx-testdi"),
    ]}


class LintTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inv = build_inventory(FIX / "api")

    def run_lint(self, registry, generated=None):
        return lint(registry, self.inv, CRMEDR, CECDR, generated={} if generated is None else generated)

    def codes(self, registry, level="error"):
        return sorted({f.code for f in self.run_lint(registry) if f.level == level})

    def mutate(self, index, **changes):
        reg = valid_registry()
        reg["entries"][index].update(changes)
        return reg

    def test_valid_registry_has_no_errors(self):
        self.assertEqual(self.codes(valid_registry()), [])

    def test_grammar(self):
        self.assertIn("grammar", self.codes(self.mutate(0, id="Pascha")))
        # A namespace prefix parses as an owner segment, and an entry without that owner rejects it.
        self.assertIn("owner-prefix", self.codes(self.mutate(0, id="mr:pascha")))

    def test_unique_id(self):
        reg = valid_registry()
        reg["entries"].append(entry("pascha", [], kind="temporale"))
        self.assertIn("unique-id", self.codes(reg))

    def test_key_once(self):
        reg = valid_registry()
        reg["entries"][3]["litcal_keys"].append("Easter")
        self.assertIn("key-once", self.codes(reg))

    def test_key_coverage_both_ways(self):
        reg = valid_registry()
        del reg["entries"][0]
        self.assertIn("key-coverage", self.codes(reg))
        self.assertIn("key-coverage", self.codes(self.mutate(0, litcal_keys=["Easter", "NoSuchKey"])))

    def test_generated_keys_are_known_and_covered(self):
        generated = {"OrdWeekday1Monday": ("feria-ii-hebdomadae-i-per-annum", ["roman"])}
        reg = valid_registry()
        codes = sorted({f.code for f in self.run_lint(reg, generated) if f.level == "error"})
        self.assertEqual(codes, ["key-coverage"])
        reg["entries"].append(entry("feria-ii-hebdomadae-i-per-annum", ["OrdWeekday1Monday"], kind="temporale"))
        self.assertEqual([f for f in self.run_lint(reg, generated) if f.level == "error"], [])

    def test_owner_kind(self):
        self.assertIn("owner-kind", self.codes(self.mutate(2, owner="xx")))
        self.assertIn("owner-kind", self.codes(self.mutate(7, owner=None, id="domina-nostra-testlandiae")))

    def test_owner_known(self):
        self.assertIn("owner-known", self.codes(self.mutate(7, owner="qq", id="qq:domina")))
        self.assertIn("owner-known", self.codes(self.mutate(6, owner="nowhere", id="nowhere:sanctus")))
        self.assertIn("owner-known", self.codes(self.mutate(8, owner="zz-unknown", id="zz-unknown:testinus")))

    def test_owner_matches_id_prefix(self):
        self.assertIn("owner-prefix", self.codes(self.mutate(7, id="yy:domina-nostra-testlandiae")))

    def test_martyrology_known(self):
        self.assertIn("martyrology-known", self.codes(self.mutate(2, martyrology=["mr:0904-gregorius-magnus"])))
        self.assertNotIn("martyrology-known", self.codes(self.mutate(2, martyrology=["mr:0101-circumcisio-domini"])))
        self.assertNotIn("martyrology-known",
                         self.codes(self.mutate(2, martyrology=["mr:0903-gregorius-magnus/gregorius"])))

    def test_qid_form(self):
        self.assertIn("qid-form", self.codes(self.mutate(2, cathopedia="https://data.cathopedia.org/wiki/Item:Q970")))

    def test_enums(self):
        self.assertIn("enum", self.codes(self.mutate(0, status="final")))
        self.assertIn("enum", self.codes(self.mutate(0, kind="feast")))
        self.assertIn("enum", self.codes(self.mutate(0, rite=["byzantine"])))

    def test_provisional_has_no_eulogy(self):
        self.assertIn("provisional-has-no-eulogy",
                      self.codes(self.mutate(3, status="provisional")))

    def test_merge_collision_on_one_chain(self):
        reg = valid_registry()
        reg["entries"][2]["litcal_keys"].append("OurLadyTestland")
        del reg["entries"][7]
        self.assertIn("merge-collision", self.codes(reg))

    def test_no_merge_collision_across_rites(self):
        reg = valid_registry()
        reg["entries"][2]["litcal_keys"].append("StAmbrose")
        reg["entries"][2]["rite"] = ["roman", "ambrosian"]
        del reg["entries"][4]
        self.assertNotIn("merge-collision", self.codes(reg))

    def test_a_layer_belongs_to_its_own_rite_only(self):
        def layer(name, rite):
            return {"layer": name, "rite": rite, "action": "createNew", "month": 1, "day": 1}
        inv = {"calendars": {"nation:XX": {"type": "nation", "rite": "roman", "parents": []}}, "keys": {
            "Both": {"rite": ["roman", "ambrosian"], "kind_hint": "sanctorale", "names": {}, "name_keys": [],
                     "layers": [layer("missal:propriumdesanctis_1970", "roman"), layer("missal:propriumdesanctis_2024", "ambrosian")]},
            "AmbrosianOnly": {"rite": ["ambrosian"], "kind_hint": "sanctorale", "names": {}, "name_keys": [],
                              "layers": [layer("missal:propriumdesanctis_2024", "ambrosian")]},
            "RomanNational": {"rite": ["roman"], "kind_hint": "sanctorale", "names": {}, "name_keys": [],
                              "layers": [layer("nation:XX", "roman")]}}}
        reg = {"entries": [entry("both", ["Both"], rite=("roman", "ambrosian")),
                           entry("merged", ["AmbrosianOnly", "RomanNational"], rite=("roman", "ambrosian"))]}
        findings = lint(reg, inv, CRMEDR, CECDR, generated={})
        self.assertEqual([f for f in findings if f.code == "merge-collision"], [])

    def test_keys_of_successive_years_do_not_collide(self):
        def layer(name, since, until):
            return {"layer": name, "rite": "roman", "action": "createNew", "month": 1, "day": 15,
                    "since_year": since, "until_year": until}
        inv = {"calendars": {"nation:XX": {"type": "nation", "rite": "roman", "parents": []}}, "keys": {
            "BlX": {"rite": ["roman"], "kind_hint": "sanctorale", "names": {}, "name_keys": [], "layers": [layer("nation:XX", 1979, 2004)]},
            "StX": {"rite": ["roman"], "kind_hint": "sanctorale", "names": {}, "name_keys": [], "layers": [layer("nation:XX", 2004, None)]},
            "StY": {"rite": ["roman"], "kind_hint": "sanctorale", "names": {}, "name_keys": [], "layers": [layer("nation:XX", 2003, None)]}}}
        ok = {"entries": [entry("x", ["BlX", "StX"]), entry("y", ["StY"])]}
        self.assertEqual([f for f in lint(ok, inv, CRMEDR, CECDR, generated={}) if f.code == "merge-collision"], [])
        bad = {"entries": [entry("x", ["BlX", "StY"]), entry("y", ["StX"])]}
        self.assertEqual([f.code for f in lint(bad, inv, CRMEDR, CECDR, generated={}) if f.level == "error"], ["merge-collision"])

    def test_an_allowed_collision_is_a_warning_and_others_stay_errors(self):
        from lint_registry import Finding, allow
        known = ("diocese:aa", "KeyA", "KeyB")
        found = [Finding("error", "merge-collision", "x", "m", known),
                 Finding("error", "merge-collision", "x", "m", ("diocese:bb", "KeyA", "KeyC")),
                 Finding("error", "merge-collision", "y", "m", known),
                 Finding("error", "grammar", "x", "m")]
        out = allow(found, {"merge-collision": [{"id": "x", "calendar": "diocese:aa", "keys": ["KeyB", "KeyA"]}]})
        self.assertEqual([(f.level, f.code, f.id) for f in out],
                         [("warning", "merge-collision", "x"), ("error", "merge-collision", "x"),
                          ("error", "merge-collision", "y"), ("error", "grammar", "x")])

    def test_every_collision_of_an_id_is_reported(self):
        def layer(name):
            return {"layer": name, "rite": "roman", "action": "createNew", "month": 1, "day": 15}
        inv = {"calendars": {"nation:XX": {"type": "nation", "rite": "roman", "parents": []},
                             "nation:YY": {"type": "nation", "rite": "roman", "parents": []}}, "keys": {
            k: {"rite": ["roman"], "kind_hint": "sanctorale", "names": {}, "name_keys": [], "layers": [layer(l)]}
            for k, l in (("StX", "missal:propriumdesanctis_1970"), ("XxX", "nation:XX"), ("YyX", "nation:YY"))}}
        reg = {"entries": [entry("x", ["StX", "XxX", "YyX"])]}
        hits = sorted(f.detail for f in lint(reg, inv, CRMEDR, CECDR, generated={}) if f.code == "merge-collision")
        self.assertEqual(hits, [("nation:XX", "StX", "XxX"), ("nation:YY", "StX", "YyX")])

    def test_the_allowlist_names_each_known_collision(self):
        data = json.loads((ROOT / "data" / "lint_allow.json").read_text(encoding="utf-8"))
        for item in data["merge-collision"]:
            self.assertEqual(sorted(item), ["calendar", "id", "keys"])
            self.assertEqual(len(item["keys"]), 2)

    def test_the_allowed_collisions_name_their_api_issue(self):
        data = json.loads((Path(__file__).resolve().parent.parent / "data" / "lint_allow.json").read_text(encoding="utf-8"))
        self.assertIn("1336", data["$comment"])

    def test_ambiguous_crmedr_slug_is_a_warning(self):
        reg = self.mutate(3, id="ioannes-bonus", martyrology=["mr:0102-ioannes-bonus"])
        listed = {"ioannes-bonus": {"slug": "ioannes-bonus", "status": "different subjects", "issue": "CatholicOS/crmedr#324"}}
        findings = [f for f in lint(reg, self.inv, CRMEDR, CECDR, generated={}, ambiguous=listed)
                    if f.code == "ambiguous-slug"]
        self.assertEqual([f.level for f in findings], ["warning"])
        self.assertIn("crmedr#324", findings[0].message)

    def test_a_listed_slug_crmedr_no_longer_repeats_is_a_warning(self):
        listed = {s: {"slug": s, "status": "different subjects", "issue": "CatholicOS/crmedr#324"}
                  for s in ("ioannes-bonus", "petrus-claver", "circumcisio-domini")}
        findings = lint(valid_registry(), self.inv, CRMEDR, CECDR, generated={}, ambiguous=listed)
        stale = sorted((f.level, f.message.split("'")[1]) for f in findings if f.code == "ambiguous-stale")
        # ioannes-bonus still names two current eulogies; petrus-claver one; circumcisio-domini only a deprecated one.
        self.assertEqual(stale, [("warning", "circumcisio-domini"), ("warning", "petrus-claver")])

    def test_one_eulogy_printed_on_two_days_is_not_ambiguous(self):
        # Durando: 10 June in the Latin print, 10 December in the CEI edition, linked by same_eulogy
        entries = [
            {"id": "mr:0610-marcus-antonius-durando", "same_eulogy": ["mr:1210-marcus-antonius-durando"]},
            {"id": "mr:1210-marcus-antonius-durando", "same_eulogy": ["mr:0610-marcus-antonius-durando"]},
            {"id": "mr:0101-testinus"}, {"id": "mr:0202-testinus"},
        ]
        self.assertEqual(stale_ambiguous(["marcus-antonius-durando", "testinus"], entries),
                         ["marcus-antonius-durando"])

    def test_a_linked_eulogy_counts_for_every_slug_it_carries_in_any_order(self):
        entries = [
            {"id": "mr:0101-testinus", "same_eulogy": ["mr:0202-alias"]},
            {"id": "mr:0202-alias", "same_eulogy": ["mr:0101-testinus"]},
            {"id": "mr:0303-testinus"},
        ]
        self.assertEqual(stale_ambiguous(["testinus"], entries), [])
        self.assertEqual(stale_ambiguous(["testinus"], list(reversed(entries))), [])

    def test_save_registry_is_stable(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "r.json"
            reg = {"$comment": "x", "entry_count": 0, "entries": list(reversed(valid_registry()["entries"]))}
            save_registry(path, copy.deepcopy(reg))
            first = path.read_bytes()
            save_registry(path, load_registry(path))
            self.assertEqual(path.read_bytes(), first)
            saved = json.loads(first)
            self.assertEqual(saved["entry_count"], 9)
            self.assertEqual([e["id"] for e in saved["entries"]], sorted(e["id"] for e in saved["entries"]))


if __name__ == "__main__":
    unittest.main()
