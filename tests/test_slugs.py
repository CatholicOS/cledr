import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from slugs import fold, propose_slug, tokens, words  # noqa: E402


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

    def test_a_typographic_apostrophe_splits_words(self):
        self.assertEqual(words("Sant’Agata d’Alessandria"), ["sant", "agata", "d", "alessandria"])

    def test_propose_slug_drops_vernacular_ranks(self):
        self.assertEqual(propose_slug("Błogosławiony Rafał Chyliński, prezbiter"), "rafal-chylinski")
        self.assertEqual(propose_slug("HH. Maria Adolfina en gezellinnen"), propose_slug("ZZ. Maria Adolfina en gezellinnen"))
        self.assertEqual(propose_slug("Blessed André Grasset, Priest and Martyr"), "andre-grasset")

    def test_propose_slug_keeps_the_part_after_a_marian_opener(self):
        self.assertEqual(propose_slug("Our Lady, Mother of Africa"), "our-lady-mother-of-africa")
        self.assertEqual(propose_slug("Heilige Maagd Maria, Sterre der Zee"), "maagd-maria-sterre-der-zee")

    def test_an_article_before_a_marian_opener_keeps_the_next_part(self):
        self.assertEqual(propose_slug("The Blessed Virgin Mary, Help of Christians"), "virgin-mary-help-of-christians")

    def test_propose_slug_never_empty(self):
        self.assertEqual(propose_slug("Sancti"), "sancti")
