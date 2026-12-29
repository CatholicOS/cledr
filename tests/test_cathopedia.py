import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent / "scripts"))

from cathopedia import check, suggest  # noqa: E402
from mint_sanctorale import Crmedr  # noqa: E402

FIX = HERE / "fixtures" / "cathopedia"


class FakeFetch:
    def __init__(self):
        self.get = json.loads((FIX / "wbgetentities.json").read_text(encoding="utf-8"))
        self.search = json.loads((FIX / "wbsearchentities.json").read_text(encoding="utf-8"))
        self.calls = []

    def __call__(self, params):
        self.calls.append(params)
        if params["action"] == "wbgetentities":
            ids = params["ids"].split("|")
            ents = {}
            for qid in ids:
                hit = self.get["entities"].get(qid) or next(
                    (e for e in self.get["entities"].values() if e.get("redirects", {}).get("from") == qid), None)
                ents[(hit or {}).get("id", qid)] = hit or {"id": qid, "missing": ""}
            return {"entities": ents, "success": 1}
        return self.search.get(params["search"], {"search": []})


def entry(id_, qid=None, martyrology=(), keys=()):
    return {"id": id_, "rite": ["roman"], "kind": "sanctorale", "cathopedia": qid, "martyrology": list(martyrology),
            "title_la": None, "litcal_keys": list(keys), "status": "draft", "match": "same-day"}


INVENTORY = {"calendars": {}, "keys": {"StStanislausKostkaPL": {"names": {"pl_PL": "Święty Stanisław Kostka",
                                                                           "it_IT": "Stanislao Kostka"}}}}


class CheckTest(unittest.TestCase):
    def run_check(self, *entries):
        return check({"entries": list(entries)}, FakeFetch())

    def test_existing_qid_passes(self):
        self.assertEqual(self.run_check(entry("gregorius-magnus", "Q970")), [])

    def test_missing_qid_is_an_error(self):
        out = self.run_check(entry("nemo", "Q999999"))
        self.assertEqual([(f.level, f.code, f.id) for f in out], [("error", "cathopedia-missing", "nemo")])

    def test_redirected_qid_is_reported_with_target(self):
        out = self.run_check(entry("unitus", "Q4999"))
        self.assertEqual([(f.level, f.code) for f in out], [("warning", "cathopedia-redirect")])
        self.assertIn("Q5000", out[0].message)

    def test_ids_are_asked_fifty_at_a_time(self):
        fetch = FakeFetch()
        check({"entries": [entry(f"e{i}", f"Q{i + 1}") for i in range(120)]}, fetch)
        self.assertEqual([len(c["ids"].split("|")) for c in fetch.calls], [50, 50, 20])


class FetchTest(unittest.TestCase):
    def setUp(self):
        import tempfile
        import cathopedia
        self.mod = cathopedia
        self.tmp = Path(tempfile.mkdtemp())
        self.saved = (cathopedia.CACHE, cathopedia.urllib.request.urlopen)
        cathopedia.CACHE = self.tmp
        self.answers = []

        class Resp:
            def __init__(self, data):
                self.data = json.dumps(data).encode()

            def read(self, *a):
                return self.data

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def urlopen(req, timeout=None):
            return Resp(self.answers.pop(0))

        cathopedia.urllib.request.urlopen = urlopen

    def tearDown(self):
        import shutil
        self.mod.CACHE, self.mod.urllib.request.urlopen = self.saved
        shutil.rmtree(self.tmp)

    def test_an_api_error_is_raised_and_not_cached(self):
        self.answers = [{"error": {"code": "ratelimited", "info": "slow down"}}, {"entities": {}, "success": 1}]
        with self.assertRaises(RuntimeError):
            self.mod.fetch({"action": "wbgetentities", "ids": "Q970"})
        self.assertEqual(list(self.tmp.iterdir()), [])
        self.assertEqual(self.mod.fetch({"action": "wbgetentities", "ids": "Q970"}), {"entities": {}, "success": 1})

    def test_a_cached_error_is_fetched_again(self):
        self.answers = [{"entities": {}, "success": 1}]
        path = self.mod._cache_path({"action": "wbgetentities", "ids": "Q970"})
        path.write_text(json.dumps({"error": {"code": "ratelimited"}}), encoding="utf-8")
        self.assertEqual(self.mod.fetch({"action": "wbgetentities", "ids": "Q970"}), {"entities": {}, "success": 1})


class SuggestTest(unittest.TestCase):
    def setUp(self):
        self.crmedr = Crmedr(HERE / "fixtures" / "crmedr")

    def test_suggest_searches_italian_name(self):
        reg = {"entries": [entry("stanislaus-kostka", martyrology=["mr:0815-stanislaus-kostka"])]}
        out = suggest(reg, self.crmedr, FakeFetch(), INVENTORY)
        self.assertEqual(out["stanislaus-kostka"][0]["qid"], "Q4958")
        self.assertEqual(out["stanislaus-kostka"][0]["label"], "Stanislao Kostka")

    def test_suggest_falls_back_to_the_italian_litcal_name(self):
        reg = {"entries": [entry("pl:x", keys=["StStanislausKostkaPL"])]}
        fetch = FakeFetch()
        suggest(reg, self.crmedr, fetch, INVENTORY)
        self.assertEqual(fetch.calls[0]["search"], "Stanislao Kostka")

    def test_an_entry_with_no_italian_name_is_not_searched(self):
        fetch = FakeFetch()
        out = suggest({"entries": [entry("nl:x", keys=["Unknown"])]}, self.crmedr, fetch, INVENTORY)
        self.assertEqual((out, fetch.calls), ({}, []))

    def test_honorifics_are_dropped_from_the_search(self):
        from cathopedia import _search_name
        self.assertEqual([_search_name(n) for n in ("Sant'Agata, vergine", "SS. Pietro e Paolo", "Beato Matteo")],
                         ["Agata", "Pietro e Paolo", "Matteo"])

    def test_suggest_skips_entries_with_a_qid(self):
        fetch = FakeFetch()
        out = suggest({"entries": [entry("gregorius-magnus", "Q970")]}, self.crmedr, fetch, INVENTORY)
        self.assertEqual((out, fetch.calls), ({}, []))


if __name__ == "__main__":
    unittest.main()
