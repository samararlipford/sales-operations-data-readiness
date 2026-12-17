import copy
import csv
import tempfile
import unittest
from pathlib import Path

import sales_ops as s
HERE = Path(__file__).resolve().parent
class SalesOpsTests(unittest.TestCase):
    def setUp(self):
        self.rows = s.load_rows(HERE / "data/accounts.csv")
        self.results = s.classify(self.rows)
        self.by_id = {r["source_id"]: r for r in self.results}
        self.packet = s.make_packet(self.results)

    def test_valid_account(self):
        self.assertEqual(self.by_id["A001"]["status"], "READY_FOR_REVIEW")
    def test_duplicate_normalization(self):
        self.assertIn("duplicate_site", self.by_id["A004"]["reasons"])
        self.assertIn("duplicate_site", self.by_id["A005"]["reasons"])
    def test_same_parent_distinct_facilities(self):
        self.assertEqual(self.by_id["A013"]["status"], "READY_FOR_REVIEW")
        self.assertEqual(self.by_id["A001"]["status"], "READY_FOR_REVIEW")
    def test_missing_domain(self):
        self.assertIn("invalid_domain", self.by_id["A006"]["reasons"])
    def test_stale_sync(self):
        self.assertIn("stale_sync", self.by_id["A007"]["reasons"])
    def test_owner_mismatch(self):
        self.assertEqual(self.by_id["A008"]["proposed_owner"], "C-01")
        self.assertIn("owner_mismatch", self.by_id["A008"]["reasons"])
    def test_unknown_stage(self):
        self.assertIn("invalid_stage", self.by_id["A009"]["reasons"])
    def test_negative_amount(self):
        self.assertIn("invalid_amount", self.by_id["A010"]["reasons"])
    def test_future_sync(self):
        self.assertIn("future_sync", self.by_id["A014"]["reasons"])
    def test_missing_owner(self):
        self.assertIn("owner_mismatch", self.by_id["A015"]["reasons"])
    def test_duplicate_source_id(self):
        rows = self.rows + [dict(self.rows[0], domain="new.test", site="Other")]
        affected = [r for r in s.classify(rows) if r["source_id"] == "A001"]
        self.assertEqual(len(affected), 2)
        self.assertTrue(all("duplicate_id" in r["reasons"] for r in affected))
    def test_amount_rejects_nan_and_fractional_cent(self):
        for value in ["NaN", "Infinity", "1.001", "-1"]:
            self.assertIsNone(s.amount_cents(value, "Proposal"))
    def test_independent_sql_reconciliation(self):
        self.assertEqual(s.sql_metrics(self.results), s.reference_metrics(self.results))
        self.assertEqual(self.packet["metrics"], {"input_rows":15,"ready_rows":6,"held_rows":9,
            "open_pipeline_cents":6800000,"closed_won_cents":3200000})
    def test_mock_agent_accepted(self):
        self.assertTrue(s.validate_agent(s.mock_agent(self.packet), self.packet))
    def test_hallucinated_metric_rejected(self):
        bad = s.mock_agent(self.packet)
        bad["metrics"]["open_pipeline_cents"] += 1
        self.assertFalse(s.validate_agent(bad, self.packet))
    def test_missing_source_rejected(self):
        bad = s.mock_agent(self.packet)
        bad["held_evidence"].pop()
        self.assertFalse(s.validate_agent(bad, self.packet))
    def test_extra_action_rejected(self):
        bad = s.mock_agent(self.packet)
        bad["action"] = "UPDATE_CRM"
        self.assertFalse(s.validate_agent(bad, self.packet))
    def test_float_or_bool_rejected(self):
        bad = s.mock_agent(self.packet)
        bad["metrics"]["input_rows"] = 15.0
        self.assertFalse(s.validate_agent(bad, self.packet))
    def test_empty_snapshot(self):
        self.assertEqual(s.make_packet([])["metrics"]["input_rows"], 0)
    def test_threshold_live_change(self):
        # Changing approved freshness rule 7 -> 21 days clears only the stale fixture.
        m = s.make_packet(s.classify(self.rows, max_age=21), max_age=21)["metrics"]
        self.assertEqual(m["ready_rows"], 7)
        self.assertEqual(m["open_pipeline_cents"], 9000000)
    def test_malformed_header(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "bad.csv"
            p.write_text("id,value\nA1,1\n")
            with self.assertRaises(ValueError):
                s.load_rows(p)
    def test_deterministic_rerun_and_source_unchanged(self):
        path = HERE / "data/accounts.csv"
        before = path.read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            s.run(path,out)
            first = {p.name: p.read_bytes() for p in out.iterdir()}
            s.run(path,out)
            self.assertEqual(first, {p.name: p.read_bytes() for p in out.iterdir()})
        self.assertEqual(before, path.read_bytes())

if __name__ == "__main__":
    unittest.main(verbosity=2)
