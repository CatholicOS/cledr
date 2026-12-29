import json
import unittest
from pathlib import Path

CURATED = json.loads((Path(__file__).resolve().parent.parent / "data" / "sanctorale_curated.json").read_text(encoding="utf-8"))


class CuratedSeedsTest(unittest.TestCase):
    """The final review's wrong matches, fixed by curation (one celebration, its own subjects)."""

    def test_caterina_and_giuliana_take_their_own_eulogies(self):
        c = CURATED["BlsCaterinaGiulianaVarese"]
        self.assertEqual(c["martyrology"], ["mr:0406-catharina-de-pallantia", "mr:0815-iuliana-de-busto-arsitio"])

    def test_osanna_of_kotor_takes_catharina_cathari(self):
        self.assertEqual(CURATED["BlessedOzanaKotorska"]["id"], "catharina-cathari")

    def test_restituta_is_not_restitutus(self):
        self.assertEqual(CURATED["SantaRestituta"]["martyrology"], ["mr:0527-restituta"])

    def test_martha_mary_and_lazarus_is_one_celebration_in_both_rites(self):
        self.assertEqual(CURATED["StMartha"]["id"], CURATED["StsMarthaMaryLazarus"]["id"])

    def test_wiro_plechelmus_and_otger_keep_every_eulogy(self):
        self.assertIn("mr:0715-plechelmus-ruraemundae", CURATED["HHWiroPlechelmusenOtger"]["martyrology"])


if __name__ == "__main__":
    unittest.main()
