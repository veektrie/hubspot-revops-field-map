import csv
import unittest
from pathlib import Path

from field_map import FIELD_MAP, FIELD_BY_KEY
from validate import validate, validate_row

HERE = Path(__file__).parent


def row(**overrides):
    base = {
        "contact_id": "T01", "sf_lead_id": "", "sf_account_id": "",
        "email": "maya@exampleco.invalid", "first_name": "Maya",
        "last_name": "Demo", "job_title": "VP Growth", "seniority": "vp",
        "company": "ExampleCo Demo", "domain": "exampleco.invalid",
        "industry": "saas", "employee_band": "51_200",
        "segment": "mid-market", "country": "United Kingdom",
        "region": "EMEA", "lifecycle_stage": "mql",
        "previous_lifecycle_stage": "lead", "lead_status_sf": "working",
        "recycle_reason": "", "disqualified_reason": "",
        "mql_date": "2026-12-10", "sql_date": "", "opp_created_date": "",
        "owner": "emea_mm_pool", "sla_due": "2026-12-11",
        "first_touch_date": "2026-12-10", "lead_score": "70", "account_score": "100",
        "signal_type": "hiring_sdr", "signal_date": "2026-12-01",
        "original_source": "outbound_sequence",
        "sequence_name": "tier1_hiring_sdr_dec",
        "campaign_id": "cmp_dummy_001", "utm_source": "", "utm_medium": "",
        "utm_campaign": "", "consent_status": "legitimate_interest",
        "email_verification": "valid",
        "enrichment_source": "clay_waterfall_dummy",
        "enrichment_confidence": "92", "enriched_date": "2026-12-01",
        "export_date": "2026-12-19", "opp_amount": "",
        "deal_stage_hs": "", "close_date": "", "loss_reason": "",
        "sync_status": "synced", "last_synced_at": "2026-12-19",
        "demo_request": "1", "pricing_page_view": "1",
        "sequence_reply_positive": "0", "content_download": "1",
        "webinar_attended": "0", "email_opt_out": "0",
        "competitor_domain": "0", "student_email": "0",
        "icp_industry": "1", "core_size_band": "1", "senior_title": "1",
        "active_signal": "1",
        "sf_contact_id": "", "sf_object_type": "",
        "converted_date": "", "hs_company_id": "hsco_exampleco",
        "parent_sf_account_id": "", "account_tier": "tier_2",
        "territory": "emea_mid-market", "buying_role": "",
        "last_activity_date": "2026-12-18", "next_step": "",
        "next_step_date": "", "opp_owner": "", "currency": "",
        "forecast_category": "", "probability": "",
        "weighted_amount": "", "contact_role": "",
    }
    base.update(overrides)
    return base


class FieldMapSpecTests(unittest.TestCase):
    def test_every_field_has_direction_truth_and_reporting_use(self):
        for spec in FIELD_MAP:
            self.assertIn(spec.direction,
                          ("hs_to_sf", "sf_to_hs", "bidirectional", "hs_only", "sf_only"))
            self.assertTrue(spec.source_of_truth)
            self.assertTrue(spec.conflict)
            self.assertTrue(spec.reporting)

    def test_bidirectional_is_the_exception(self):
        both = [f for f in FIELD_MAP if f.direction == "bidirectional"]
        self.assertLess(len(both), len(FIELD_MAP) / 3)

    def test_opportunity_fields_are_salesforce_owned(self):
        for key in ("opp_amount", "deal_stage_hs", "close_date", "loss_reason"):
            self.assertEqual(FIELD_BY_KEY[key].source_of_truth, "salesforce")
            self.assertEqual(FIELD_BY_KEY[key].direction, "sf_to_hs")


class ValidateTests(unittest.TestCase):
    def test_clean_row_passes(self):
        self.assertEqual(validate_row(row()), [])

    def test_missing_required_field_fails(self):
        reasons = validate_row(row(lead_score=""))
        self.assertTrue(any("missing lead_score" in r for r in reasons))

    def test_stage_gated_field_required_from_mql(self):
        reasons = validate_row(row(mql_date=""))
        self.assertTrue(any("missing mql_date" in r for r in reasons))

    def test_illegal_picklist_value_fails(self):
        reasons = validate_row(row(industry="crypto_casino"))
        self.assertTrue(any("illegal value for industry" in r for r in reasons))

    def test_unknown_lifecycle_stage_fails(self):
        reasons = validate_row(row(lifecycle_stage="partner"))
        self.assertTrue(any("unknown lifecycle stage" in r for r in reasons))

    def test_stage_jump_fails(self):
        reasons = validate_row(row(lifecycle_stage="customer",
                                   previous_lifecycle_stage="lead"))
        self.assertTrue(any("bad lifecycle transition: lead to customer" in r
                            for r in reasons))

    def test_recycle_with_reason_passes(self):
        reasons = validate_row(row(
            lifecycle_stage="lead", previous_lifecycle_stage="mql",
            lead_status_sf="nurture", recycle_reason="bad_timing",
            lead_score="45", demo_request="0", webinar_attended="1",
            account_score="90", active_signal="0"))
        self.assertEqual(reasons, [])

    def test_recycle_without_reason_fails(self):
        reasons = validate_row(row(lifecycle_stage="lead",
                                   previous_lifecycle_stage="mql",
                                   lead_status_sf="new"))
        self.assertTrue(any("without recycle_reason" in r for r in reasons))

    def test_lifecycle_salesforce_status_mismatch_fails(self):
        reasons = validate_row(row(lead_status_sf="new"))
        self.assertTrue(any("lifecycle mismatch" in r for r in reasons))

    def test_disqualified_without_reason_fails(self):
        reasons = validate_row(row(lead_status_sf="disqualified"))
        self.assertTrue(any("disqualified_reason" in r for r in reasons))

    def test_free_email_domain_fails(self):
        reasons = validate_row(row(email="maya@gmail.com"))
        self.assertTrue(any("free email domain" in r for r in reasons))

    def test_email_domain_mismatch_fails(self):
        reasons = validate_row(row(email="maya@otherco.invalid"))
        self.assertTrue(any("does not match company domain" in r for r in reasons))

    def test_segment_derived_from_employee_band(self):
        reasons = validate_row(row(segment="enterprise"))
        self.assertTrue(any("segment mismatch" in r for r in reasons))

    def test_lead_score_mismatch_fails(self):
        reasons = validate_row(row(lead_score="30"))
        self.assertTrue(any("lead score mismatch: stored 30, spec recomputes 70"
                            in r for r in reasons))

    def test_negative_scoring_buries_opt_out(self):
        reasons = validate_row(row(email_opt_out="1", lead_score="70"))
        self.assertTrue(any("spec recomputes 20" in r for r in reasons))

    def test_account_score_mismatch_fails(self):
        reasons = validate_row(row(account_score="55"))
        self.assertTrue(any("account score mismatch" in r for r in reasons))

    def test_mql_below_threshold_fails(self):
        reasons = validate_row(row(lead_score="20", account_score="30",
                                   demo_request="0", content_download="0",
                                   icp_industry="0", core_size_band="0",
                                   segment="smb", employee_band="11_50",
                                   owner="smb_pooled_queue"))
        self.assertTrue(any("MQL below threshold" in r for r in reasons))

    def test_opted_out_in_sequence_fails(self):
        reasons = validate_row(row(consent_status="opted_out",
                                   email_opt_out="1", lead_score="20"))
        self.assertTrue(any("opted out contact still in" in r for r in reasons))

    def test_invalid_email_at_mql_fails(self):
        reasons = validate_row(row(email_verification="invalid"))
        self.assertTrue(any("invalid email at MQL" in r for r in reasons))

    def test_stale_enrichment_fails(self):
        reasons = validate_row(row(enriched_date="2026-01-01"))
        self.assertTrue(any("stale enrichment" in r for r in reasons))

    def test_low_confidence_enrichment_at_mql_fails(self):
        reasons = validate_row(row(enrichment_confidence="40"))
        self.assertTrue(any("low confidence" in r for r in reasons))

    def test_unowned_mql_fails(self):
        reasons = validate_row(row(owner=""))
        self.assertTrue(any("unowned lead at stage mql" in r for r in reasons))

    def test_wrong_owner_pool_fails_before_sql(self):
        reasons = validate_row(row(owner="wrong_pool"))
        self.assertTrue(any("wrong owner pool" in r for r in reasons))

    def test_named_owner_allowed_from_sql(self):
        reasons = validate_row(row(
            lifecycle_stage="sql", previous_lifecycle_stage="mql",
            lead_status_sf="qualified", sf_lead_id="00Qdummy",
            sf_account_id="001dummy", sql_date="2026-12-15",
            owner="named_owner_emea", sf_object_type="Lead",
            buying_role="champion"))
        self.assertEqual(reasons, [])

    def test_routed_lead_without_sla_fails(self):
        self.assertIn("routed lead missing sla_due",
                      validate_row(row(sla_due="")))

    def test_sequence_attribution_missing_fails(self):
        reasons = validate_row(row(sequence_name="", campaign_id=""))
        self.assertIn("sequence attribution missing: sequence_name", reasons)
        self.assertIn("sequence attribution missing: campaign_id", reasons)

    def test_old_signal_fails_freshness_window(self):
        reasons = validate_row(row(signal_date="2026-06-01"))
        self.assertTrue(any("signal older than 90 days" in r for r in reasons))

    def test_non_sequence_source_skips_attribution(self):
        reasons = validate_row(row(original_source="content_download",
                                   sequence_name="", campaign_id="",
                                   signal_type="", signal_date=""))
        self.assertEqual(reasons, [])

    def test_date_order_broken_fails(self):
        reasons = validate_row(row(
            lifecycle_stage="sql", previous_lifecycle_stage="mql",
            lead_status_sf="qualified", sf_lead_id="00Qdummy",
            sf_account_id="001dummy", mql_date="2026-12-15",
            sql_date="2026-12-10", owner="named_owner_emea"))
        self.assertTrue(any("date order broken" in r for r in reasons))

    def test_closed_lost_without_loss_reason_fails(self):
        reasons = validate_row(row(
            lifecycle_stage="opportunity", previous_lifecycle_stage="sql",
            lead_status_sf="converted", sf_lead_id="00Qdummy",
            sf_account_id="001dummy", sql_date="2026-12-12",
            opp_created_date="2026-12-16", opp_amount="30000",
            deal_stage_hs="closed_lost", close_date="2026-12-18",
            owner="named_owner_emea"))
        self.assertTrue(any("closed lost without loss_reason" in r for r in reasons))

    def test_sync_error_fails(self):
        reasons = validate_row(row(sync_status="error"))
        self.assertTrue(any("sync error queue" in r for r in reasons))

    def test_duplicate_email_across_rows_fails(self):
        results = validate([row(), row(contact_id="T02")])
        self.assertEqual(results["T01"], [])
        self.assertTrue(any("duplicate email" in r for r in results["T02"]))

    def test_duplicate_person_same_domain_fails(self):
        results = validate([row(), row(contact_id="T02",
                                       email="maya.alt@exampleco.invalid")])
        self.assertTrue(any("duplicate person" in r for r in results["T02"]))

    def test_dummy_export_pass_fail_split(self):
        with open(HERE / "dummy_crm_export.csv", newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        results = validate(rows)
        passed = sorted(cid for cid, r in results.items() if not r)
        self.assertEqual(passed, [f"P0{i}" for i in range(1, 9)])
        self.assertEqual(len(rows), 32)


if __name__ == "__main__":
    unittest.main()
