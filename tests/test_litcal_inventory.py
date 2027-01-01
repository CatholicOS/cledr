import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from litcal_inventory import build_inventory  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "api"


class InventoryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inv = build_inventory(FIXTURE)
        cls.keys = cls.inv["keys"]

    def test_key_in_two_missals_is_one_entry_with_two_layers(self):
        layers = [l["layer"] for l in self.keys["StPeterClaver"]["layers"]]
        self.assertEqual(layers, ["missal:propriumdesanctis_2002", "missal:propriumdesanctis_US_2011"])

    def test_actionless_diocesan_row_is_createNew(self):
        layer = self.keys["SanTestino"]["layers"][0]
        self.assertEqual(layer["layer"], "diocese:testdi_xx")
        self.assertEqual(layer["action"], "createNew")
        self.assertEqual((layer["month"], layer["day"]), (6, 7))

    def test_diocese_parents_are_its_nation_then_regions(self):
        self.assertEqual(self.inv["calendars"]["diocese:testdi_xx"]["parents"], ["nation:XX", "wider_region:testregion"])

    def test_deprecated_single_wider_region_is_read(self):
        self.assertEqual(self.inv["calendars"]["nation:YY"]["parents"], ["wider_region:testregion"])

    def test_latin_name_comes_first(self):
        self.assertEqual(next(iter(self.keys["StGregoryGreat"]["names"])), "la")

    def test_temporale_keys_have_kind_hint_temporale(self):
        self.assertEqual(self.keys["Easter"]["kind_hint"], "temporale")
        self.assertEqual(self.keys["StGregoryGreat"]["kind_hint"], "sanctorale")

    def test_ambrosian_key_has_rite_ambrosian(self):
        self.assertEqual(self.keys["StAmbrose"]["rite"], ["ambrosian"])
        self.assertEqual(self.keys["Advent1"]["rite"], ["ambrosian"])
        self.assertEqual(self.keys["Easter"]["rite"], ["roman"])

    def test_every_layer_records_its_rite(self):
        self.assertEqual(self.keys["StAmbrose"]["layers"][0]["rite"], "ambrosian")
        self.assertEqual(self.keys["SanTestino"]["layers"][0]["rite"], "roman")

    def test_layers_record_their_years(self):
        layer = self.keys["StPaulVI"]["layers"][0]
        self.assertEqual((layer["since_year"], layer["until_year"]), (2019, None))

    def test_a_missal_row_applies_from_its_editions_year(self):
        years = {l["layer"]: l["since_year"] for l in self.keys["StPeterClaver"]["layers"]}
        self.assertEqual(years, {"missal:propriumdesanctis_2002": 2002, "missal:propriumdesanctis_US_2011": 2011})
        self.assertIsNone(self.keys["Easter"]["layers"][0]["since_year"])

    def test_a_path_that_is_not_the_api_is_refused(self):
        with self.assertRaises(ValueError):
            build_inventory(Path(__file__).parent)

    def test_decree_row_is_a_layer_with_its_url(self):
        layer = self.keys["StPaulVI"]["layers"][0]
        self.assertEqual(layer["layer"], "decree:StPaulVI_Create")
        self.assertEqual(layer["url"], "https://example.va/decree")

    def test_name_key_is_recorded_on_its_event_key(self):
        self.assertIn("StGregoryGreat_XX", self.keys["StGregoryGreat"]["name_keys"])
        self.assertNotIn("StGregoryGreat_XX", self.keys)

    def test_property_row_is_a_layer_but_not_a_definition(self):
        actions = {l["layer"]: l["action"] for l in self.keys["StGregoryGreat"]["layers"]}
        self.assertEqual(actions["nation:XX"], "makePatron")


if __name__ == "__main__":
    unittest.main()
