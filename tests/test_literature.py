import io
import json
import sqlite3
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

SCRIPTS = Path(__file__).resolve().parents[1] / ".agents/skills/eql/scripts"
sys.path.insert(0, str(SCRIPTS))
import assessment
import eql
import papers
import prior_art

CLAIM = "All finite forests are bipartite."
DATE = date(2020, 1, 1)


def example(**overrides):
    p = papers.paper(
        "A proof about finite forests", CLAIM, ["A. Example"], "2015-03-01", "10.1234/test", ""
    )
    return {**p, "indexes": ["Crossref"], **overrides}


class IndexTests(unittest.TestCase):
    def test_remote_metadata_cannot_embed_images_in_report(self):
        attack = "<img src=x> ![beacon](https://example.org)"
        self.assertNotIn("<img", prior_art.text(attack))
        self.assertNotIn("![", prior_art.text(attack))

    def test_private_phrases_replace_auto_queries(self):
        self.assertEqual(
            papers.queries("secret unpublished idea", ["public term"]), ["public term"]
        )
        self.assertGreater(
            len(papers.queries("Ternary Goldbach conjecture for all odd integers", [])), 1
        )
        with self.assertRaises(ValueError):
            papers.queries(CLAIM, ["x"] * 4)

    def test_openalex_inverted_index(self):
        response = {
            "results": [
                {
                    "id": "https://openalex.org/W12",
                    "title": "Some result",
                    "doi": "https://doi.org/10.1234/ABC",
                    "publication_date": "2019-12-31",
                    "abstract_inverted_index": {"test": [1, 3], "A": [0], "to": [2]},
                }
            ]
        }
        with patch.object(papers, "fetch", return_value=json.dumps(response).encode()):
            (p,) = papers.openalex("some result", DATE)
        self.assertEqual(p["abstract"], "A test to test")
        self.assertEqual(p["doi"], "10.1234/abc")

    def test_crossref_strips_markup(self):
        response = {
            "message": {
                "items": [
                    {
                        "DOI": "10.1234/test",
                        "published": {"date-parts": [[2019]]},
                        "title": ["Proof"],
                        "abstract": "<jats:p>one &amp; two</jats:p>",
                    }
                ]
            }
        }
        with patch.object(papers, "fetch", return_value=json.dumps(response).encode()):
            (p,) = papers.crossref("proof", DATE)
        self.assertEqual(p["abstract"], "one & two")
        self.assertEqual(p["published"], "2019")

    def test_arxiv_uses_revision_date(self):
        try:
            import pyexpat  # noqa: F401
        except ImportError:
            self.skipTest("XML support missing in this interpreter")
        response = b"""<feed xmlns="http://www.w3.org/2005/Atom"><entry>
        <id>http://arxiv.org/abs/1901.12345v3</id><title>Results</title>
        <author><name>Author</name></author><summary>A result</summary>
        <published>2019-01-01T00:00:00Z</published><updated>2022-05-01T00:00:00Z</updated>
        </entry></feed>"""
        with patch.object(papers, "fetch", return_value=response):
            (p,) = papers.arxiv("result", DATE)
        self.assertEqual(p["published"], "2022-05-01")
        self.assertFalse(papers.earlier(p["published"], DATE))
        self.assertTrue(p["url"].endswith("v3"))

    def test_unknown_dates_and_cutoff_day_excluded(self):
        for value in ["", "undated", "2020", "2020-01-01", "2021-01-01"]:
            self.assertFalse(papers.earlier(value, DATE))
        self.assertFalse(papers.earlier("2019", date(2019, 7, 1)))
        self.assertTrue(papers.earlier("2019-12", DATE))

    def test_partial_outage_and_cutoff(self):
        bad = Mock(side_effect=TimeoutError)
        good = Mock(return_value=[example(), example(published="2020-01-01")])
        with patch.object(papers, "PROVIDERS", {"A": (bad, 0), "B": (good, 0)}):
            results, log = papers.collect(["first", "second"], DATE, lambda _: None)
        self.assertEqual(len(results), 2)
        self.assertIn("error", log[0])
        self.assertEqual(log[1]["accepted"], 1)
        bad.assert_called_once()

    def test_dedup_preserves_abstract_date_and_provenance(self):
        records = [example(abstract="", published="2012"), example(indexes=["OpenAlex"])]
        (match,) = papers.rank(CLAIM, records, ["forests"])
        self.assertEqual(match["published"], "2015-03-01")
        self.assertEqual(match["indexes"], ["Crossref", "OpenAlex"])
        self.assertEqual(match["signal"], "matching sentence")

    def test_ordered_query_terms_outrank_scattered_words(self):
        unrelated = example(title="CAP prep course set for summer", abstract="")
        related = example(
            title="New cap set bounds",
            abstract="",
            doi="10.1000/other",
            url="https://doi.org/10.1000/other",
        )
        ranked = papers.rank("Construct a cap set", [unrelated, related], ["cap set constructions"])
        self.assertEqual(ranked[0]["title"], related["title"])
        self.assertEqual(ranked[0]["signal"], "topic overlap")

    def test_high_overlap_negation_is_not_an_automatic_match(self):
        data = {
            "requests": [{"index": "test"}],
            "papers": papers.rank(
                CLAIM, [example(abstract="Not all finite forests are bipartite.")], ["forests"]
            ),
        }
        self.assertNotIn("identified", prior_art.summary(data))
        self.assertNotIn("assessment", data["papers"][0])


class ModelTests(unittest.TestCase):
    def model_response(self, passage):
        output = {"relation": "same", "reason": "Same assumptions.", "passage": passage}
        opener = Mock()
        opener.open.return_value = io.BytesIO(
            json.dumps({"message": {"content": json.dumps(output)}}).encode()
        )
        return patch.object(assessment, "build_opener", return_value=opener)

    def test_selected_passage_comes_from_input(self):
        with self.model_response(2):
            result = assessment.compare("test", CLAIM, "Background. " + CLAIM)
        self.assertEqual(result["excerpt"], CLAIM)

    def test_invalid_reference_cannot_establish_priority(self):
        p = example()
        with self.model_response(7):
            assessment.assess("test", CLAIM, [p], lambda _: None)
        self.assertNotIn("assessment", p)
        self.assertIn("assessment_error", p)


class LiteratureWorkflow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "v1.sqlite"
        self.cli(
            "init",
            "--question",
            "Question",
            "--scope",
            "Finite",
            "--success",
            "Proof",
            "--budget",
            "1",
        )
        self.cli("propose", CLAIM, "--approach", "Color by depth")
        progress = patch.object(prior_art, "progress")
        progress.start()
        self.addCleanup(progress.stop)

    def cli(self, *args):
        return eql.run(eql.arguments().parse_args([str(self.db), *args]))

    def test_search_cache_review_supersession_export_and_budget(self):
        log = [{"query": "forests", "index": "Crossref", "accepted": 1, "returned": 1}]
        with patch.object(papers, "collect", return_value=([example()], log)) as lookup:
            first = self.cli("prior-art", "1", "--query", "forests", "--json")
            self.assertEqual(first, self.cli("prior-art", "1", "--query", "forests", "--json"))
            lookup.assert_called_once()
            self.cli("prior-art", "1", "--query", "forests", "--refresh")
            self.assertEqual(lookup.call_count, 2)
        self.assertEqual(json.loads(first)["papers"][0]["abstract"], CLAIM)
        self.cli("compare", "1", "1", "same", "--locator", "Theorem 1", "--reason", "Same domain")
        self.assertIn("identified", self.cli("papers", "1"))
        self.assertNotIn("identified", self.cli("papers", "2"))
        self.cli("compare", "1", "1", "partial", "--locator", "p.2", "--reason", "Narrower domain")
        current = json.loads(self.cli("papers", "1", "--json"))
        self.assertEqual(len(current["papers"][0]["reviews"]), 2)
        self.assertNotIn("identified", current["summary"])
        with self.assertRaises(ValueError):
            self.cli("compare", "1", "2", "same", "--locator", "p.2", "--reason", "Mistake")
        self.cli("check", "1", "supports", "True", "--kind", "argument", "--method", "Coloring")
        archive = self.db.parent / "export"
        self.cli("export", str(archive))
        self.assertIn("Theorem 1", (archive / "report.md").read_text())
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        db.close()

    def test_outage_is_distinct_from_zero_hits_and_can_retry(self):
        failed = [{"index": "arXiv", "query": "forests", "error": "HTTP 429"}]
        empty = [{"index": "arXiv", "query": "forests", "accepted": 0, "returned": 0}]
        with patch.object(papers, "collect", side_effect=[([], failed), ([], empty)]) as lookup:
            first = json.loads(self.cli("prior-art", "1", "--json"))
            second = json.loads(self.cli("prior-art", "1", "--json"))
        self.assertEqual(lookup.call_count, 2)
        self.assertFalse(first["complete"])
        self.assertIn("unavailable", first["summary"])
        self.assertTrue(second["complete"])
        self.assertIn("open", second["summary"])

    def test_invalid_hypothesis_never_sends_terms(self):
        with patch.object(papers, "collect") as lookup, self.assertRaises(ValueError):
            self.cli("prior-art", "777")
        lookup.assert_not_called()
