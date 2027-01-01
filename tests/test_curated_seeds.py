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


class ParticularSaintsTest(unittest.TestCase):
    """Saints of particular calendars take crmedr's slug where they have a eulogy (spec rule 2), a provisional bare
    ID where they were beatified after the 2004 Martyrology (rule 7)."""

    def test_a_saint_named_in_the_vernacular_takes_the_latin_eulogy(self):
        self.assertEqual(CURATED["StJozefBilczewski"], {"id": "iosephus-bilczewski", "martyrology": ["mr:0320-iosephus-bilczewski"],
                                                        "note": CURATED["StJozefBilczewski"]["note"]})
        self.assertEqual(CURATED["StRafalKalinowski"]["id"], "iosephus-kalinowski")

    def test_a_saint_celebrated_alone_from_a_group_eulogy_takes_the_person_id(self):
        for key, person in (("StMelchiorGrodziecki", "melchior-grodziecki"), ("StMarkofKrizevci", "marcus-crisini"),
                            ("BlAndreGrasset", "andreas-grasset-de-saint-sauveur")):
            c = CURATED[key]
            self.assertEqual(c["id"], person)
            self.assertEqual([m.split("/", 1)[1] for m in c["martyrology"]], [person])

    def test_a_pair_with_two_eulogies_takes_the_pair_rule(self):
        c = CURATED["BeatiLuigieMariaBeltrameQuattrocchi"]
        self.assertEqual(c["id"], "aloysius-beltrame-quattrocchi-et-maria-beltrame-quattrocchi")
        self.assertEqual(len(c["martyrology"]), 2)

    def test_blesseds_after_2004_are_provisional_and_ownerless(self):
        for key in ("BlStefanWyszynski", "BlBenedictDaswa", "BlessedMiroslavBulesic", "BeatoCarloAcutis"):
            c = CURATED[key]
            self.assertEqual(c["status"], "provisional")
            self.assertNotIn(":", c["id"])
            self.assertFalse(c.get("martyrology"))


if __name__ == "__main__":
    unittest.main()
