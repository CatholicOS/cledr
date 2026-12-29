import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import mint_temporale  # noqa: E402
from mint_temporale import add_temporale, generated_keys, weekday_id  # noqa: E402
from lint_registry import load_registry, save_registry  # noqa: E402

API = Path("/home/johnrdorazio/development/LiturgicalCalendar/wt-api-1300")
GOLDEN = API / "phpunit_tests" / "fixtures" / "golden-master"
DERIVED = re.compile(r"(_vigil|^[a-z]+_[a-z]{2}_.*)$")  # vigils and group members derive from a base key


class WeekdayIdTest(unittest.TestCase):
    def test_ordinary_time(self):
        self.assertEqual(weekday_id("OrdWeekday2Wednesday"), "feria-iv-hebdomadae-ii-per-annum")
        self.assertEqual(weekday_id("OrdWeekday34Saturday"), "sabbatum-hebdomadae-xxxiv-per-annum")

    def test_lent_and_advent(self):
        self.assertEqual(weekday_id("LentWeekday1Monday"), "feria-ii-hebdomadae-i-quadragesimae")
        self.assertEqual(weekday_id("AdventWeekdayDec17"), "dies-xvii-decembris")
        self.assertEqual(weekday_id("ThursdayAfterAshWednesday"), "feria-v-post-cineres")

    def test_christmas_time(self):
        self.assertEqual(weekday_id("ChristmasWeekdayDec30"), "dies-vi-infra-octavam-nativitatis")
        self.assertEqual(weekday_id("ChristmasWeekdayJan2"), "dies-ii-ianuarii")
        self.assertEqual(weekday_id("DayAfterEpiphanyJan7"), "dies-vii-ianuarii-post-epiphaniam")
        self.assertEqual(weekday_id("DayAfterEpiphanyMonday"), "feria-ii-post-epiphaniam")

    def test_ambrosian_shapes(self):
        self.assertEqual(weekday_id("AdventWeekday1119"), "dies-xix-novembris")
        self.assertEqual(weekday_id("AdventWeekday1217"), weekday_id("AdventWeekdayDec17"))
        self.assertEqual(weekday_id("ChristmasWeekday1230"), weekday_id("ChristmasWeekdayDec30"))
        self.assertEqual(weekday_id("ChristmasWeekday0108"), "dies-viii-ianuarii-post-epiphaniam")
        self.assertEqual(weekday_id("AfterEpiphanyWeekday2Tuesday"), "feria-iii-post-dominicam-i-post-epiphaniam")
        self.assertEqual(weekday_id("AfterPentecostWeekday1Saturday"), "sabbatum-post-pentecosten")
        self.assertEqual(weekday_id("AfterPentecostWeekday2Monday"), "feria-ii-post-dominicam-i-post-pentecosten")
        self.assertEqual(weekday_id("AfterPentecostMartyrdomWeekday1Monday"),
                         "feria-ii-post-dominicam-i-post-decollationem")
        self.assertEqual(weekday_id("AfterPentecostDedicationWeekday1Monday"), "feria-ii-post-dedicationem")
        self.assertEqual(weekday_id("AfterPentecost2"), "dominica-ii-post-pentecosten")
        self.assertEqual(weekday_id("LentWeekday6Monday"), "feria-ii-hebdomadae-authenticae")

    def test_saturday_of_mary_is_one_id(self):
        self.assertEqual(weekday_id("SatMemBVM1"), weekday_id("SatMemBVM40"))
        self.assertEqual(weekday_id("SatMemBVM1"), "memoria-sanctae-mariae-in-sabbato")

    def test_not_generated(self):
        self.assertIsNone(weekday_id("Easter"))

    @unittest.skipUnless(GOLDEN.is_dir(), "API golden masters not available")
    def test_every_generated_key_in_the_golden_masters_has_a_pattern(self):
        inventory = json.loads((ROOT / "data" / "litcal_keys.json").read_text(encoding="utf-8"))["keys"]
        missing = set()
        for f in GOLDEN.glob("*.json"):
            for event in json.loads(f.read_text(encoding="utf-8")).get("litcal", []):
                key = event["event_key"]
                if key not in inventory and not DERIVED.search(key) and weekday_id(key) is None:
                    missing.add(key)
        self.assertEqual(sorted(missing), [])


class CuratedTest(unittest.TestCase):
    def test_curated_covers_every_temporale_key(self):
        inventory = json.loads((ROOT / "data" / "litcal_keys.json").read_text(encoding="utf-8"))["keys"]
        curated = json.loads((ROOT / "data" / "temporale_curated.json").read_text(encoding="utf-8"))
        temporale = {k for k, v in inventory.items() if v["kind_hint"] == "temporale"}
        self.assertEqual(sorted(temporale - set(curated)), [])
        self.assertEqual(sorted(set(curated) - set(inventory)), [])


class AddTemporaleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.path = self.tmp / "celebration_ids.json"
        save_registry(self.path, {"$comment": "t", "entry_count": 0, "entries": []})
        self.inventory = json.loads((ROOT / "data" / "litcal_keys.json").read_text(encoding="utf-8"))

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_adds_curated_and_generated_entries(self):
        reg = load_registry(self.path)
        added = add_temporale(reg, self.inventory)
        self.assertGreater(added, 0)
        by_id = {e["id"]: e for e in reg["entries"]}
        self.assertEqual(by_id["pascha"]["litcal_keys"], ["Easter"])
        self.assertEqual(by_id["pascha"]["kind"], "temporale")
        self.assertEqual(by_id["pascha"]["status"], "draft")
        self.assertEqual(sorted(by_id["dies-xvii-decembris"]["litcal_keys"]), ["AdventWeekday1217", "AdventWeekdayDec17"])
        self.assertEqual(by_id["dies-xvii-decembris"]["rite"], ["roman", "ambrosian"])
        self.assertEqual(len(by_id["memoria-sanctae-mariae-in-sabbato"]["litcal_keys"]), 53)
        self.assertEqual(by_id["nativitas-domini"]["martyrology"], ["mr:1225-nativitas-domini"])

    def test_rerun_adds_nothing_and_keeps_edits(self):
        reg = load_registry(self.path)
        add_temporale(reg, self.inventory)
        next(e for e in reg["entries"] if e["id"] == "pascha")["cathopedia"] = "Q1"
        save_registry(self.path, reg)
        before = self.path.read_bytes()
        reg = load_registry(self.path)
        self.assertEqual(add_temporale(reg, self.inventory), 0)
        save_registry(self.path, reg)
        self.assertEqual(self.path.read_bytes(), before)

    def test_generated_keys_are_known_to_the_linter(self):
        self.assertIn("OrdWeekday1Monday", generated_keys())
        self.assertNotIn("Easter", generated_keys())
        self.assertIs(mint_temporale.generated_keys, generated_keys)


if __name__ == "__main__":
    unittest.main()
