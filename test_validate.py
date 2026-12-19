import csv
import unittest
from pathlib import Path

from validate import validate, validate_row

HERE = Path(__file__).parent


def row(**overrides):
    base = {
        "contact_id": "T01", "email": "test@exampleco.invalid",
        "company": "ExampleCo Demo", "domain": "exampleco.invalid",
        "lifecycle_stage": "mql", "previous_lifecycle_stage": "lead",
        "lead_score": "70", "account_score": "100",
        "segment": "mid-market", "region": "EMEA",
        "owner": "emea_mm_pool", "sla_due": "2026-12-17",
        "original_source": "outbound_sequence",
        "sequence_name": "tier1_hiring_sdr_dec", "campaign_id": "cmp_dummy_001",
        "signal_type": "hiring_sdr",
        "demo_request": "1", "pricing_page_view": "1", "sequence_reply_positive": "0",
        "content_download": "1", "webinar_attended": "0",
        "icp_industry": "1", "core_size_band": "1", "senior_title": "1", "active_signal": "1",
    }
    base.update(overrides)
    return base


class ValidateTests(unittest.TestCase):
    def test_clean_row_passes(self):
        self.assertEqual(validate_row(row()), [])

    def test_missing_required_field_fails(self):
        reasons = validate_row(row(lead_score=""))
        self.assertIn("missing required field: lead_score", reasons)

    def test_unknown_lifecycle_stage_fails(self):
        reasons = validate_row(row(lifecycle_stage="partner"))
        self.assertTrue(any("unknown lifecycle stage" in r for r in reasons))

    def test_stage_jump_fails(self):
        reasons = validate_row(row(lifecycle_stage="customer", previous_lifecycle_stage="lead"))
        self.assertTrue(any("bad lifecycle transition: lead to customer" in r for r in reasons))

    def test_backward_transition_fails(self):
        reasons = validate_row(row(lifecycle_stage="lead", previous_lifecycle_stage="mql",
                                   lead_score="45", demo_request="0", content_download="1",
                                   webinar_attended="1", active_signal="0", account_score="90"))
        self.assertTrue(any("mql to lead" in r for r in reasons))

    def test_lead_score_mismatch_fails(self):
        reasons = validate_row(row(lead_score="30"))
        self.assertTrue(any("lead score mismatch: stored 30, spec recomputes 70" in r for r in reasons))

    def test_account_score_mismatch_fails(self):
        reasons = validate_row(row(account_score="55"))
        self.assertTrue(any("account score mismatch" in r for r in reasons))

    def test_mql_below_threshold_fails(self):
        reasons = validate_row(row(lead_score="20", account_score="30", demo_request="0",
                                   content_download="0", icp_industry="0", core_size_band="0"))
        self.assertTrue(any("MQL below threshold" in r for r in reasons))

    def test_unowned_mql_fails(self):
        reasons = validate_row(row(owner=""))
        self.assertTrue(any("unowned lead at stage mql" in r for r in reasons))

    def test_wrong_owner_pool_fails(self):
        reasons = validate_row(row(owner="wrong_pool"))
        self.assertTrue(any("wrong owner pool" in r for r in reasons))

    def test_routed_lead_without_sla_fails(self):
        reasons = validate_row(row(sla_due=""))
        self.assertIn("routed lead missing sla_due", reasons)

    def test_sequence_attribution_missing_fails(self):
        reasons = validate_row(row(sequence_name="", campaign_id=""))
        self.assertIn("sequence attribution missing: sequence_name", reasons)
        self.assertIn("sequence attribution missing: campaign_id", reasons)

    def test_non_sequence_source_skips_attribution(self):
        reasons = validate_row(row(original_source="content_download",
                                   sequence_name="", campaign_id="", signal_type=""))
        self.assertEqual(reasons, [])

    def test_dummy_export_pass_fail_split(self):
        with open(HERE / "dummy_crm_export.csv", newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        results = validate(rows)
        passed = [cid for cid, r in results.items() if not r]
        self.assertEqual(sorted(passed), ["C01", "C02", "C03", "C11"])
        self.assertTrue(all(r for cid, r in results.items() if cid not in passed))


if __name__ == "__main__":
    unittest.main()
