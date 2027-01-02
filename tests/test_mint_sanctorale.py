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

    def test_stephen_is_not_a_common_name(self):
        m = match(key_info({"la": "Sancti Stephani, protomartyris"}, 12, 26), self.crmedr)
        self.assertEqual((m.tier, m.slug), ("same-day", "stephanus-hierosolymorum"))

    def test_same_day_one_distinctive_surname_when_the_only_candidate(self):
        m = match(key_info({"nl": "H. Jozefmaria Escrivá, priester"}, 6, 26), self.crmedr)
        self.assertEqual((m.tier, m.slug), ("same-day", "iosephus-maria-escriva-de-balaguer"))

    def test_near_day_by_the_subjects_own_name(self):
        m = match(key_info({"nl": "H. Athanasius, bisschop en kerkleraar"}, 5, 4), self.crmedr)
        self.assertEqual((m.tier, m.slug), ("near-day", "athanasius-alexandriae"))

    def test_near_day_for_several_subjects_needs_two_shared_words(self):
        # the Ambrosian Felix and Abundius are not Felix and Adauctus
        m = match(key_info({"la": "Sanctorum Athanasii et Testini, episcoporum"}, 5, 4), self.crmedr)
        self.assertEqual(m.tier, "none")

    def test_typographic_apostrophe_in_crmedr_names(self):
        m = match(key_info({"it": "Sant'Atanasio, vescovo"}, 5, 2), self.crmedr)
        self.assertEqual((m.tier, m.slug), ("same-day", "athanasius-alexandriae"))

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

    def add_key(self, key, names, month, day, layer="missal:propriumdesanctis_1970", rite="roman", **years):
        self.inventory["keys"][key] = {"rite": [rite], "kind_hint": "sanctorale", "names": names, "name_keys": [],
                                       "layers": [{"layer": layer, "rite": rite, "action": "createNew", "month": month,
                                                   "day": day, "since_year": years.get("since"), "until_year": years.get("until")}]}

    def test_a_key_with_no_eulogy_joins_an_entry_of_the_same_name_in_another_rite(self):
        self.add_key("StTestonus", {"la": "Sancti Testoni, abbatis"}, 5, 3)
        self.add_key("StTestonusAmbr", {"la": "Sancti Testoni, abbatis"}, 5, 4, "missal:propriumdesanctis_2024", "ambrosian")
        _, by_id = self.run_add()
        e = next(e for e in by_id.values() if "StTestonus" in e["litcal_keys"])
        self.assertEqual((e["litcal_keys"], e["rite"]), (["StTestonus", "StTestonusAmbr"], ["ambrosian", "roman"]))

    def test_a_one_word_name_far_from_its_namesakes_day_does_not_join(self):
        # Agrigento's San Pancrazio (3 April) is not Pancras of Rome (12 May)
        self.add_key("StRomuald", {"la": "Sancti Romualdi, abbatis"}, 6, 19)
        self.add_key("SanRomualdo", {"it": "San Romualdo"}, 3, 3, "nation:XX")
        _, by_id = self.run_add()
        self.assertEqual(by_id["romualdus-ravennae"]["litcal_keys"], ["StRomuald"])

    def test_a_join_that_would_collide_is_not_made(self):
        # Agrigento's Maria Madre della Chiesa (8 May) beside the universal memorial: two celebrations in one calendar
        self.add_key("MotherA", {"la": "Testae Matris Ecclesiae"}, 5, 8, "missal:propriumdesanctis_2002")
        self.add_key("MotherB", {"la": "Testae Matris Ecclesiae"}, 6, 9, "nation:XX")
        _, by_id = self.run_add()
        hits = [e for e in by_id.values() if {"MotherA", "MotherB"} & set(e["litcal_keys"])]
        self.assertEqual(len(hits), 2)

    def test_a_beatus_joins_the_saints_provisional_entry_by_name(self):
        self.add_key("BeatoTestino", {"it": "Beato Pio Testino, papa"}, 10, 22, "nation:XX", since=2011, until=2014)
        self.add_key("StTestino", {"it": "San Pio Testino, papa"}, 10, 22, "missal:propriumdesanctis_2002", since=2014)
        _, by_id = self.run_add()
        hits = [e for e in by_id.values() if {"BeatoTestino", "StTestino"} & set(e["litcal_keys"])]
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["status"], "provisional")

    def report(self, registry, crmedr=None):
        write_report(registry, self.inventory, self.tmp / "report.md", crmedr=crmedr or self.crmedr)
        return (self.tmp / "report.md").read_text(encoding="utf-8")

    def section(self, text, title):
        return text.split(f"## {title}\n", 1)[1].split("\n## ", 1)[0]

    def test_report_lists_a_key_kept_on_several_days(self):
        # StIsidore before #939: Seville on 4 April in the 1970 missal, the Farmer on 15 May in US_2011
        self.add_key("StIsidore", {"la": "Sancti Isidori, episcopi"}, 4, 4)
        self.inventory["keys"]["StIsidore"]["layers"].append(
            {"layer": "missal:propriumdesanctis_US_2011", "rite": "roman", "action": "createNew", "month": 5, "day": 15,
             "since_year": 2011, "until_year": None})
        registry, _ = self.run_add()
        self.assertIn("StIsidore", self.section(self.report(registry), "Several days"))

    def test_report_lists_a_same_day_match_by_a_different_name(self):
        self.add_key("SantaRestituta", {"it": "Santa Restituta"}, 5, 27, "nation:XX")
        registry, by_id = self.run_add()
        self.assertEqual(by_id["restitutus-romae"]["litcal_keys"], ["SantaRestituta"])
        self.assertIn("SantaRestituta", self.section(self.report(registry), "Different name"))

    def test_the_report_keeps_a_provisional_entry_provisional_in_every_calendar(self):
        # a particular calendar's blessed is made provisional by curation, so the report must not say "general"
        registry, _ = self.run_add()
        text = self.report(registry)
        intro = " ".join(text.split("\n## ", 1)[0].split())
        self.assertIn("a provisional entry stays `provisional` until crmedr has its eulogy", intro)
        section = self.section(text, "Provisional")
        self.assertIn("in any calendar", section)
        self.assertNotIn("general calendar", section)

    def test_report_lists_a_key_naming_more_subjects_than_its_eulogies(self):
        self.add_key("StsRomualdTestinus", {"it": "Santi Romualdo e Testino, abati"}, 6, 19)
        registry, _ = self.run_add()
        self.assertIn("StsRomualdTestinus", self.section(self.report(registry), "Several subjects"))

    def test_minted_blurb_says_no_eulogy_matched(self):
        registry, _ = self.run_add()
        self.assertIn("No eulogy matched", self.section(self.report(registry), "Minted"))

    def test_a_curated_decision_wins_over_an_earlier_automatic_key_of_its_id(self):
        self.add_key("AGregory", {"it": "San Gregorio Magno, papa"}, 9, 3)
        self.inventory["keys"]["ZGregory"] = dict(self.inventory["keys"]["AGregory"])
        self.curated = {"ZGregory": {"id": "gregorius-magnus", "martyrology": ["mr:0312-gregorius-magnus"], "note": "curated"}}
        _, by_id = self.run_add()
        e = by_id["gregorius-magnus"]
        self.assertEqual((e["match"], e["martyrology"], e["note"]), ("curated", ["mr:0312-gregorius-magnus"], "curated"))

    def test_a_refused_join_never_shares_its_id(self):
        for layer, owner in (("missal:propriumdesanctis_2002", ""), ("nation:XX", "xx:")):
            self.inventory["keys"] = {k: v for k, v in self.inventory["keys"].items() if not k.startswith("Testo")}
            self.add_key("TestoA", {"la": "Sancti Testoni, abbatis"}, 5, 3, layer)
            self.add_key("TestoB", {"la": "Sancti Testoni, abbatis"}, 5, 4, layer)
            _, by_id = self.run_add()
            hits = [i for i, e in by_id.items() if {"TestoA", "TestoB"} & set(e["litcal_keys"])]
            self.assertEqual(len(hits), 2, layer)
            self.assertTrue(all(i.startswith(owner) for i in hits))

    def test_a_particular_key_never_joins_another_owners_saved_entry(self):
        self.add_key("XTestina", {"nl": "HH. Testina en gezellinnen, maagden"}, 7, 9, "nation:XX")
        registry, _ = self.run_add()
        self.add_key("YTestina", {"nl": "HH. Testina en gezellinnen, maagden"}, 7, 9, "nation:YY")
        _, by_id = self.run_add(registry)
        owner = {k: i.partition(":")[0] for i, e in by_id.items() for k in e["litcal_keys"]}
        self.assertEqual((owner["XTestina"], owner["YTestina"]), ("xx", "yy"))

    def test_a_key_found_by_a_joined_keys_other_name_joins_its_group(self):
        # A and B share a Dutch name, B and C an Italian one: one succession, one ID in a single run
        self.add_key("ATestina", {"nl": "ZZ. Testina en gezellinnen"}, 7, 9, "nation:XX", until=1990)
        self.add_key("BTestina", {"nl": "ZZ. Testina en gezellinnen", "it": "Beate Testina e compagne"}, 7, 9,
                     "nation:XX", since=1990, until=2000)
        self.add_key("CTestina", {"it": "Beate Testina e compagne"}, 7, 9, "nation:XX", since=2000)
        _, by_id = self.run_add()
        hits = [i for i, e in by_id.items() if {"ATestina", "BTestina", "CTestina"} & set(e["litcal_keys"])]
        self.assertEqual(len(hits), 1, hits)

    def test_a_new_reviewed_curated_entry_still_takes_the_keys_of_its_run(self):
        self.add_key("AGregory", {"it": "San Gregorio Magno, papa"}, 9, 3)
        self.inventory["keys"]["ZGregory"] = dict(self.inventory["keys"]["AGregory"])
        self.curated = {"ZGregory": {"id": "gregorius-magnus", "status": "reviewed"}}
        _, by_id = self.run_add()
        e = by_id["gregorius-magnus"]
        self.assertEqual((e["status"], set(e["litcal_keys"]) >= {"AGregory", "ZGregory"}), ("reviewed", True))

    def test_a_key_a_reviewed_entry_refuses_is_reported(self):
        registry, _ = self.run_add()
        registry["entries"][[e["id"] for e in registry["entries"]].index("gregorius-magnus")]["status"] = "reviewed"
        self.add_key("AGregory", {"it": "San Gregorio Magno, papa"}, 9, 3)
        refused = []
        add_sanctorale(registry, self.inventory, self.crmedr, self.cecdr, curated=self.curated, refused=refused)
        self.assertEqual(refused, [("AGregory", "gregorius-magnus")])
        write_report(registry, self.inventory, self.tmp / "report.md", crmedr=self.crmedr, refused=refused)
        text = (self.tmp / "report.md").read_text(encoding="utf-8")
        self.assertIn("| `gregorius-magnus` | AGregory", self.section(text, "Refused by a reviewed entry"))

    def test_a_particular_beatus_and_saint_of_one_owner_are_one_minted_entry(self):
        # Breda: ZZ. Maria Adolfina (beatae) until 2000, HH. Maria Adolfina (saints) after
        self.add_key("ZTestina", {"nl": "ZZ. Testina en gezellinnen, maagden"}, 7, 9, "nation:XX", since=1979, until=2000)
        self.add_key("HTestina", {"nl": "HH. Testina en gezellinnen, maagden"}, 7, 9, "nation:XX", since=2000)
        _, by_id = self.run_add()
        hits = [e for e in by_id.values() if {"ZTestina", "HTestina"} & set(e["litcal_keys"])]
        self.assertEqual([sorted(e["litcal_keys"]) for e in hits], [["HTestina", "ZTestina"]])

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
