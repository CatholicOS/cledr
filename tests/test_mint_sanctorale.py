import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from litcal_inventory import build_inventory  # noqa: E402
from lint_registry import load_registry, save_registry  # noqa: E402
from mint_sanctorale import Cecdr, Crmedr, add_sanctorale, match, write_report  # noqa: E402

FIX = ROOT / "tests" / "fixtures"


def key_info(names, month, day, layer="missal:propriumdesanctis_1970"):
    return {"rite": ["roman"], "kind_hint": "sanctorale", "names": names, "name_keys": [],
            "layers": [{"layer": layer, "action": "createNew", "month": month, "day": day}]}


class MatchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.crmedr = Crmedr(FIX / "crmedr")

    def test_same_day_name_match(self):
        m = match(key_info({"it": "San Gregorio Magno, papa"}, 9, 3), self.crmedr)
        self.assertEqual((m.tier, m.slug, m.eulogy_ids), ("same-day", "gregorius-magnus", ["mr:0903-gregorius-magnus"]))

    def test_other_day_unique_match_lists_every_eulogy_of_the_slug(self):
        m = match(key_info({"en": "Saint Gregory the Great"}, 4, 1), self.crmedr)
        self.assertEqual(m.tier, "other-day")
        self.assertEqual(m.slug, "gregorius-magnus")
        self.assertEqual(m.eulogy_ids, ["mr:0312-gregorius-magnus", "mr:0903-gregorius-magnus"])

    def test_no_match(self):
        m = match(key_info({"en": "Our Lady of Testland"}, 5, 3), self.crmedr)
        self.assertEqual(m.tier, "none")
        self.assertIsNone(m.slug)

    def test_same_day_needs_the_eulogys_whole_name_or_two_words(self):
        m = match(key_info({"it": "San Giovanni Enrico Newman, presbitero"}, 1, 2), self.crmedr)
        self.assertEqual(m.tier, "none")

    def test_same_day_subjects_own_name_is_enough(self):
        m = match(key_info({"la": "Sanctæ Birgittæ, religiosæ"}, 7, 23), self.crmedr)
        self.assertEqual((m.tier, m.slug), ("same-day", "birgitta-romae"))

    def test_other_day_by_a_common_given_name_is_no_match(self):
        m = match(key_info({"la": "Sancti Ioannis, episcopi"}, 4, 4), self.crmedr)
        self.assertEqual(m.tier, "none")

    def test_other_day_needs_a_name_equal_to_the_eulogys(self):
        # Giovanni Paolo II is not Giovanni e Paolo: a numeral tells two names apart
        m = match(key_info({"it": "San Giovanni Buono II"}, 4, 1), self.crmedr)
        self.assertEqual(m.tier, "none")

    def test_a_shared_honorific_is_not_a_match(self):
        m = match(key_info({"en": "Saint Testino, bishop"}, 9, 3), self.crmedr)
        self.assertEqual(m.tier, "none")


class AddSanctoraleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.inventory = build_inventory(FIX / "api")
        self.crmedr = Crmedr(FIX / "crmedr")
        self.cecdr = Cecdr(FIX / "cecdr")
        self.curated = {}

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def run_add(self, registry=None):
        registry = registry or {"entries": []}
        add_sanctorale(registry, self.inventory, self.crmedr, self.cecdr, curated=self.curated)
        return registry, {e["id"]: e for e in registry["entries"]}

    def test_matched_key_takes_the_crmedr_slug(self):
        _, by_id = self.run_add()
        self.assertEqual(by_id["gregorius-magnus"]["litcal_keys"], ["StGregoryGreat"])
        self.assertEqual(by_id["gregorius-magnus"]["match"], "same-day")
        self.assertEqual(by_id["gregorius-magnus"]["kind"], "sanctorale")
        self.assertIsNone(by_id["gregorius-magnus"]["owner"])

    def test_key_in_two_missals_makes_one_entry(self):
        _, by_id = self.run_add()
        self.assertEqual(by_id["petrus-claver"]["litcal_keys"], ["StPeterClaver"])
        self.assertEqual(by_id["petrus-claver"]["source"], "propriumdesanctis_2002")

    def test_no_match_in_nation_mints_particular_with_owner(self):
        _, by_id = self.run_add()
        e = next(e for e in by_id.values() if e["litcal_keys"] == ["OurLadyTestland"])
        self.assertEqual((e["kind"], e["owner"], e["match"], e["status"]), ("particular", "xx", "minted", "draft"))
        self.assertTrue(e["id"].startswith("xx:"))
        self.assertEqual(e["source"], "https://example.org/decree-xx")

    def test_no_match_in_diocese_uses_cecdr_owner(self):
        _, by_id = self.run_add()
        e = next(e for e in by_id.values() if e["litcal_keys"] == ["SanTestino"])
        self.assertEqual(e["owner"], "xx-testdi")
        self.assertTrue(e["id"].startswith("xx-testdi:"))

    def test_no_match_in_the_general_calendar_is_provisional_without_owner(self):
        _, by_id = self.run_add()
        e = next(e for e in by_id.values() if e["litcal_keys"] == ["StPaulVI"])
        self.assertEqual((e["kind"], e["owner"], e["status"]), ("sanctorale", None, "provisional"))

    def test_two_placeholders_of_one_owner_are_told_apart(self):
        for key, title in (("OurLadyA", "Domina Nostra, Regina Testlandiae"), ("OurLadyB", "Domina Nostra, Auxilium Christianorum")):
            self.inventory["keys"][key] = {"rite": ["roman"], "kind_hint": "sanctorale", "names": {"la": title}, "name_keys": [],
                                           "layers": [{"layer": "nation:XX", "rite": "roman", "action": "createNew", "month": 5, "day": 3}]}
        _, by_id = self.run_add()
        ids = sorted(i for i, e in by_id.items() if set(e["litcal_keys"]) & {"OurLadyA", "OurLadyB"})
        self.assertEqual(ids, ["xx:domina-nostra-auxilium-christianorum", "xx:domina-nostra-regina-testlandiae"])

    def test_report_tables_are_aligned(self):
        from mint_sanctorale import _table
        out = _table([("`a`", "Święty"), ("`bcd`", "x|y")], ["ID", "Name"])
        self.assertEqual(out, ["| ID    | Name   |", "|-------|--------|", "| `a`   | Święty |", "| `bcd` | x\\|y   |"])

    def test_temporale_keys_are_left_alone(self):
        _, by_id = self.run_add()
        self.assertFalse(any("Easter" in e["litcal_keys"] for e in by_id.values()))

    def test_curated_beats_matcher(self):
        self.curated = {"StGregoryGreat": {"id": "gregorius-papa", "martyrology": ["mr:0903-gregorius-magnus"]}}
        _, by_id = self.run_add()
        self.assertEqual(by_id["gregorius-papa"]["match"], "curated")
        self.assertNotIn("gregorius-magnus", by_id)

    def test_curated_generic(self):
        self.curated = {"SanTestino": {"id": "dedicatio-ecclesiae-cathedralis", "kind": "generic"}}
        _, by_id = self.run_add()
        e = by_id["dedicatio-ecclesiae-cathedralis"]
        self.assertEqual((e["kind"], e["owner"]), ("generic", None))

    def test_rerun_leaves_edited_entry_unchanged(self):
        registry, by_id = self.run_add()
        by_id["gregorius-magnus"]["cathopedia"] = "Q970"
        by_id["gregorius-magnus"]["status"] = "reviewed"
        path = self.tmp / "r.json"
        save_registry(path, registry)
        before = path.read_bytes()
        registry = load_registry(path)
        self.assertEqual(add_sanctorale(registry, self.inventory, self.crmedr, self.cecdr, curated=self.curated), 0)
        save_registry(path, registry)
        self.assertEqual(path.read_bytes(), before)

    def test_report_lists_heuristic_ambiguous_and_provisional(self):
        registry, _ = self.run_add()
        registry["entries"].append({"id": "ioannes-bonus", "rite": ["roman"], "owner": None, "kind": "sanctorale",
                                    "cathopedia": None, "martyrology": ["mr:0102-ioannes-bonus"], "title_la": None,
                                    "source": None, "litcal_keys": ["X"], "status": "draft", "match": "other-day",
                                    "note": None})
        report = write_report(registry, self.inventory, self.tmp / "report.md")
        text = (self.tmp / "report.md").read_text(encoding="utf-8")
        self.assertIn("ioannes-bonus", text)
        self.assertIn("crmedr#324", text)
        self.assertIn("## Provisional", text)
        self.assertIn("## Minted", text)
        self.assertEqual(report["other-day"], 1)


if __name__ == "__main__":
    unittest.main()
