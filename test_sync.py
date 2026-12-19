import unittest

from data_quality import grade, report
from sync import resolve, sync_plan
from test_validate import row


class ConflictResolutionTests(unittest.TestCase):
    def test_empty_never_overwrites(self):
        value, rule, _ = resolve("job_title", "", "VP Growth")
        self.assertEqual((value, rule), ("VP Growth", "empty_never_overwrites"))
        value, _, _ = resolve("job_title", "VP Growth", "")
        self.assertEqual(value, "VP Growth")

    def test_opt_out_always_wins(self):
        value, rule, _ = resolve("consent_status", "opted_in", "opted_out")
        self.assertEqual(value, "opted_out")
        value, _, _ = resolve("consent_status", "opted_out", "legitimate_interest")
        self.assertEqual(value, "opted_out")

    def test_furthest_lifecycle_wins(self):
        value, _, _ = resolve("lifecycle_stage", "mql", "sql")
        self.assertEqual(value, "sql")
        value, _, _ = resolve("lifecycle_stage", "opportunity", "mql")
        self.assertEqual(value, "opportunity")

    def test_first_value_wins_for_attribution(self):
        value, rule, _ = resolve("original_source", "outbound_sequence", "paid_search")
        self.assertEqual((value, rule), ("outbound_sequence", "first_value_wins"))

    def test_salesforce_owns_opportunity_amount(self):
        value, _, _ = resolve("opp_amount", "10000", "48000")
        self.assertEqual(value, "48000")

    def test_owner_handover_at_sql(self):
        value, _, _ = resolve("owner", "emea_mm_pool", "named_owner",
                              {"lifecycle_stage": "mql"})
        self.assertEqual(value, "emea_mm_pool")
        value, _, _ = resolve("owner", "emea_mm_pool", "named_owner",
                              {"lifecycle_stage": "sql"})
        self.assertEqual(value, "named_owner")

    def test_freshest_enrichment_wins(self):
        value, _, _ = resolve(
            "job_title", "Growth Lead", "VP Growth",
            {"hubspot_enriched_date": "2026-06-01",
             "salesforce_enriched_date": "2026-12-01"})
        self.assertEqual(value, "VP Growth")

    def test_verified_email_wins(self):
        value, _, _ = resolve(
            "email", "maya@exampleco.invalid", "maya@oldco.invalid",
            {"hubspot_email_verification": "valid",
             "salesforce_email_verification": "risky"})
        self.assertEqual(value, "maya@exampleco.invalid")

    def test_id_mismatch_flagged_not_auto_resolved(self):
        _, rule, explanation = resolve("contact_id", "111", "222")
        self.assertEqual(rule, "id_pair_immutable")
        self.assertIn("human review", explanation)

    def test_sync_plan_mostly_one_way(self):
        plan = sync_plan()
        one_way = sum(len(plan.get(d, []))
                      for d in ("hs_to_sf", "sf_to_hs", "hs_only", "sf_only"))
        self.assertGreater(one_way, len(plan.get("bidirectional", [])) * 2)


class DataQualityTests(unittest.TestCase):
    def test_grade_thresholds(self):
        self.assertEqual(grade(97), "A")
        self.assertEqual(grade(85), "C")
        self.assertEqual(grade(25), "F")

    def test_report_shape(self):
        rep = report([row(), row(contact_id="T02", owner="")])
        self.assertEqual(rep["rows"], 2)
        self.assertEqual(rep["passed"], 1)
        self.assertEqual(rep["completeness_pct"]["email"], 100.0)
        self.assertTrue(rep["top_failure_reasons"])


if __name__ == "__main__":
    unittest.main()
