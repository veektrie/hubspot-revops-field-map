"""Regression tests for resolver and validator edge cases.

Each test names a failure a hiring manager would probe: consent
spelling variants, documented recycles, direction guards, duplicate
ids masking failures, NaN amounts, malformed dates.
"""
import unittest

from sync import resolve, resolve_detailed
from test_validate import row
from validate import severity, validate, validate_row


class ResolverRegressionTests(unittest.TestCase):
    def test_opt_out_spelling_variants_win(self):
        for variant in ("Opted_Out", "opted_out ", "UNSUBSCRIBED",
                        "do-not-email", "optout"):
            result = resolve_detailed("consent_status", "opted_in", variant)
            self.assertEqual(result.value, "opted_out", variant)
            self.assertEqual(result.status, "auto")

    def test_unknown_consent_goes_to_review(self):
        result = resolve_detailed("consent_status", "opted_in", "maybe")
        self.assertEqual(result.status, "review")
        self.assertEqual(result.write_target, "none")

    def test_blank_never_erases_opt_out(self):
        result = resolve_detailed("consent_status", "", "opted_out")
        self.assertEqual(result.value, "opted_out")

    def test_documented_recycle_demotes(self):
        result = resolve_detailed(
            "lifecycle_stage", "lead", "sql",
            {"recycle_reason": "bad_timing",
             "hubspot_updated_at": "2026-12-23",
             "salesforce_updated_at": "2026-12-01"})
        self.assertEqual((result.value, result.rule),
                         ("lead", "documented_recycle"))

    def test_undocumented_demotion_reviews(self):
        result = resolve_detailed(
            "lifecycle_stage", "lead", "sql",
            {"hubspot_updated_at": "2026-12-23",
             "salesforce_updated_at": "2026-12-01"})
        self.assertEqual(result.status, "review")
        self.assertEqual(result.rule, "undocumented_demotion")

    def test_stale_demotion_loses_to_furthest_forward(self):
        result = resolve_detailed(
            "lifecycle_stage", "lead", "sql",
            {"hubspot_updated_at": "2026-12-01",
             "salesforce_updated_at": "2026-12-23"})
        self.assertEqual(result.value, "sql")

    def test_first_value_date_is_earliest_not_hubspot(self):
        result = resolve_detailed("sql_date", "2026-12-12", "2026-11-24")
        self.assertEqual(result.value, "2026-11-24")

    def test_first_value_attribution_uses_capture_stamps(self):
        result = resolve_detailed(
            "original_source", "paid_search", "outbound_sequence",
            {"hubspot_captured_at": "2026-12-20",
             "salesforce_captured_at": "2026-09-01"})
        self.assertEqual(result.value, "outbound_sequence")

    def test_direction_guard_blocks_mirror_writeback(self):
        result = resolve_detailed("opp_amount", "48000", "")
        self.assertEqual(result.status, "review")
        self.assertEqual(result.rule, "direction_guard")

    def test_id_mismatch_writes_nothing(self):
        result = resolve_detailed("sf_account_id", "001a", "001b")
        self.assertEqual(result.status, "review")
        self.assertEqual(result.value, "")
        self.assertEqual(result.severity, "P1")

    def test_unknown_sf_status_reviews_not_crashes(self):
        result = resolve_detailed("lead_status_sf", "working", "banana")
        self.assertEqual(result.status, "review")

    def test_disqualified_never_beats_converted(self):
        result = resolve_detailed(
            "lead_status_sf", "disqualified", "converted",
            {"disqualified_reason": "not_icp"})
        self.assertEqual(result.status, "review")

    def test_nurture_vs_working_uses_timestamps(self):
        result = resolve_detailed(
            "lead_status_sf", "working", "nurture",
            {"hubspot_updated_at": "2026-12-23",
             "salesforce_updated_at": "2026-12-01"})
        self.assertEqual(result.value, "working")

    def test_derived_segment_recomputed(self):
        result = resolve_detailed(
            "segment", "enterprise", "smb", {"employee_band": "51_200"})
        self.assertEqual(result.value, "mid-market")
        self.assertEqual(result.write_target, "both")

    def test_derived_without_source_reviews(self):
        result = resolve_detailed("segment", "enterprise", "smb")
        self.assertEqual(result.status, "review")

    def test_weighted_amount_recomputed(self):
        result = resolve_detailed(
            "weighted_amount", "999", "1",
            {"opp_amount": "40000", "probability": "25"})
        self.assertEqual(result.value, "10000.0")

    def test_enrichment_without_stamps_reviews(self):
        result = resolve_detailed("job_title", "VP Growth", "Growth Lead")
        self.assertEqual(result.status, "review")

    def test_email_both_verified_reviews(self):
        result = resolve_detailed(
            "email", "a@acct001.invalid", "b@acct001.invalid",
            {"hubspot_email_verification": "valid",
             "salesforce_email_verification": "valid"})
        self.assertEqual(result.status, "review")

    def test_timezone_aware_timestamp_comparison(self):
        result = resolve_detailed(
            "domain", "a.invalid", "b.invalid",
            {"hubspot_updated_at": "2026-12-23T12:00:00+02:00",
             "salesforce_updated_at": "2026-12-23T11:00:00Z"})
        # 12:00 at +02:00 is 10:00 UTC, so Salesforce is fresher.
        self.assertEqual(result.value, "b.invalid")


class ValidatorRegressionTests(unittest.TestCase):
    def test_duplicate_contact_id_cannot_mask_failure(self):
        bad = row(owner="")
        good = row()
        results = validate([bad, good])
        self.assertEqual(len(results), 2)
        self.assertTrue(any(results.values()))
        self.assertTrue(any("duplicate contact_id" in r
                            for reasons in results.values() for r in reasons))

    def test_blank_contact_id_fails(self):
        results = validate([row(contact_id="")])
        reasons = next(iter(results.values()))
        self.assertTrue(any("blank contact_id" in r for r in reasons))

    def test_short_row_none_cells_do_not_crash(self):
        sparse = {k: None for k in row()}
        sparse.update(contact_id="T99", email="a@b.invalid",
                      lifecycle_stage="subscriber", export_date="2026-12-19")
        reasons = validate_row(sparse)
        self.assertIsInstance(reasons, list)

    def test_new_subscriber_without_previous_stage_passes_identity(self):
        reasons = validate_row(row(
            lifecycle_stage="subscriber", previous_lifecycle_stage="",
            lead_status_sf="new", owner="", sla_due="", mql_date="",
            first_touch_date="", last_activity_date=""))
        self.assertFalse(any("previous_lifecycle_stage" in r for r in reasons))

    def test_nan_amount_fails(self):
        reasons = validate_row(row(
            lifecycle_stage="opportunity", previous_lifecycle_stage="sql",
            lead_status_sf="converted", sf_lead_id="00Q", sf_account_id="001",
            sf_contact_id="003", sf_object_type="Contact",
            converted_date="2026-12-16", sql_date="2026-12-12",
            opp_created_date="2026-12-16", opp_amount="nan",
            deal_stage_hs="discovery", close_date="2027-02-01",
            owner="owner_01", buying_role="champion", next_step="call",
            next_step_date="2026-12-22", opp_owner="owner_01",
            currency="USD", forecast_category="pipeline",
            probability="25", weighted_amount="", contact_role="champion"))
        self.assertTrue(any("amount must be positive" in r for r in reasons))

    def test_malformed_enriched_date_fails(self):
        reasons = validate_row(row(enriched_date="last Tuesday"))
        self.assertTrue(any("enriched_date is not an ISO date" in r
                            for r in reasons))

    def test_missing_export_date_fails_closed(self):
        reasons = validate_row(row(export_date=""))
        self.assertTrue(any("missing export_date" in r for r in reasons))

    def test_opted_out_mql_any_source_fails(self):
        reasons = validate_row(row(
            consent_status="opted_out", email_opt_out="1", lead_score="20",
            original_source="content_download", sequence_name="",
            campaign_id="", signal_type="", signal_date=""))
        self.assertTrue(any("consent breach" in r for r in reasons))

    def test_opt_out_flag_without_consent_status_fails(self):
        reasons = validate_row(row(email_opt_out="1", lead_score="20"))
        self.assertTrue(any("consent mismatch" in r for r in reasons))

    def test_nurture_without_reason_fails(self):
        reasons = validate_row(row(lead_status_sf="nurture"))
        self.assertTrue(any("nurture" in r for r in reasons))

    def test_region_country_mismatch_fails(self):
        reasons = validate_row(row(country="United States"))
        self.assertTrue(any("region mismatch" in r for r in reasons))

    def test_sla_breach_untouched_fails(self):
        reasons = validate_row(row(first_touch_date=""))
        self.assertTrue(any("SLA breach" in r for r in reasons))

    def test_customer_with_closed_lost_fails(self):
        reasons = validate_row(row(
            lifecycle_stage="customer", previous_lifecycle_stage="opportunity",
            lead_status_sf="converted", sf_lead_id="00Q", sf_account_id="001",
            sf_contact_id="003", sf_object_type="Contact",
            converted_date="2026-12-16", sql_date="2026-12-12",
            opp_created_date="2026-12-16", opp_amount="30000",
            deal_stage_hs="closed_lost", close_date="2026-12-18",
            loss_reason="price", owner="owner_01", buying_role="champion",
            next_step="closed", next_step_date="2026-12-22",
            opp_owner="owner_01", currency="USD",
            forecast_category="closed", probability="0",
            weighted_amount="0.0", contact_role="champion"))
        self.assertTrue(any("customer lifecycle" in r for r in reasons))

    def test_severity_orders_consent_first(self):
        self.assertEqual(severity("opted out contact still in sequence"), "P1")
        self.assertEqual(severity("unowned lead at stage mql"), "P2")
        self.assertEqual(severity("stale enrichment: 200 days"), "P3")


if __name__ == "__main__":
    unittest.main()
