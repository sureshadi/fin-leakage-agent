"""The real matcher (vector database + OpenAI judge) on the Nimbus invoices. Opt-in: it costs money.

    RUN_LIVE_TESTS=1 python -m unittest tests.tools.test_live_matcher -v

Skipped unless RUN_LIVE_TESTS=1, and when OPENAI_API_KEY or PINECONE_API_KEY is missing, so the
normal test run stays offline and free. The contract items must be in the vector database
(python -m app.cli items sync data/contracts/nimbus.json); the test only reads them.

No Nimbus line has a SKU or a description close enough to settle on text alone, so every line
goes through the vector search and the judge. The test is strict: each line must get the item of
its hand-written <name>.matches.json, matched lines must be confident enough to skip review, and
the report must equal data/invoices/expected.json. The judge's answers can vary between runs; a
failure names the line, what the judge chose, its confidence and its reason. OPENAI_MODEL in .env
picks the model tested. About 10 judge calls and 10 searches per run.
"""

import json
import os
import unittest
from decimal import Decimal

from ingestion import config
from tools import report
from tools.compare import DEFAULT_POLICY

from .helpers import DATA

INVOICES = DATA / "invoices"
EXPECTED = json.loads((INVOICES / "expected.json").read_text())

LIVE = os.environ.get("RUN_LIVE_TESTS") == "1"
MISSING = config.missing_keys() if LIVE else []


@unittest.skipUnless(LIVE, "live test: set RUN_LIVE_TESTS=1 to call the vector database and OpenAI (costs money)")
@unittest.skipIf(MISSING, f"live test needs {', '.join(MISSING)} in .env")
class LiveMatcherTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from app import cli

        cls.runs = {}
        with cli.make_matcher(config.SETTINGS["default_model"]) as make_matcher:
            for name, spec in EXPECTED.items():
                invoice = report.load_invoice(INVOICES / f"{name}.json")
                contract = report.load_contract(DATA / spec["contract"])
                matches = make_matcher(contract).match_invoice(invoice)
                labels = {m["line_id"]: m for m in json.loads((INVOICES / f"{name}.matches.json").read_text())}
                cls.runs[name] = (matches, labels, report.build_report(invoice, contract, matches))

    def test_every_line_gets_its_labelled_item(self):
        for name, (matches, labels, _) in self.runs.items():
            self.assertEqual(sorted(matches), sorted(labels), name)
            for line_id, label in labels.items():
                got = matches[line_id]
                with self.subTest(invoice=name, line=line_id):
                    self.assertEqual(
                        got.item_id, label.get("item_id"),
                        f"judge chose {got.item_id!r} at confidence {got.confidence}: {got.rationale}",
                    )

    def test_matched_lines_are_confident_enough_to_skip_review(self):
        threshold = DEFAULT_POLICY.min_confidence
        for name, (matches, labels, _) in self.runs.items():
            for line_id, label in labels.items():
                if label.get("item_id") is None:
                    continue
                got = matches[line_id]
                with self.subTest(invoice=name, line=line_id):
                    self.assertGreaterEqual(
                        got.confidence, threshold,
                        f"{got.item_id!r} at confidence {got.confidence} (review below {threshold}): {got.rationale}",
                    )

    def test_report_equals_the_expected_results(self):
        for name, spec in EXPECTED.items():
            result = self.runs[name][2]
            with self.subTest(invoice=name):
                self.assertEqual(result.status_counts, spec["status_counts"])
                self.assertEqual(result.overbilled, Decimal(spec["overbilled"]))
                self.assertEqual(result.underbilled, Decimal(spec["underbilled"]))
                self.assertEqual(result.held_for_review, Decimal(spec["held_for_review"]))
                self.assertEqual(result.not_in_contract, Decimal(spec["not_in_contract"]))
                self.assertEqual([f.value for f in result.invoice_flags], spec["invoice_flags"])
            for line_id, want in spec["lines"].items():
                got = next(r for r in result.lines if r.line_id == line_id)
                with self.subTest(invoice=name, line=line_id):
                    self.assertEqual(got.status.value, want["status"])
                    self.assertEqual([r.value for r in got.reasons], want["reasons"])


if __name__ == "__main__":
    unittest.main()
