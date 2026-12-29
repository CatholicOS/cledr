import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from slugs import fold, propose_slug, tokens  # noqa: E402


class SlugsTest(unittest.TestCase):
    def test_fold(self):
        self.assertEqual(fold("Beatæ Mariæ"), "beatae mariae")
        self.assertEqual(fold("Œcumenius Ł"), "oecumenius l")
        self.assertEqual(fold("Peñafort"), "penafort")

    def test_propose_slug_drops_honorifics_and_descriptors(self):
        self.assertEqual(propose_slug("Sancti Stanislai, episcopi et martyris"), "stanislai")
        self.assertEqual(propose_slug("S. Gregorii Magni, papae"), "gregorii-magni")
        self.assertEqual(propose_slug("Beatæ Mariæ Virginis Reginæ Poloniæ"), "mariae-virginis-reginae-poloniae")

    def test_tokens_keep_roman_numerals(self):
        self.assertIn("ii", tokens("Beato Giovanni Paolo II"))

    def test_propose_slug_takes_more_parts_on_request(self):
        self.assertEqual(propose_slug("Domina Nostra, Regina Poloniae", parts=2), "domina-nostra-regina-poloniae")

    def test_propose_slug_never_empty(self):
        self.assertEqual(propose_slug("Sancti"), "sancti")
