"""Dataset, reconciliation and commercial metric tests. Synthetic only.

Detection is compared against the planted defect manifest after the
fact. reconcile.py never reads the manifest.
"""
import unittest
from collections import Counter

from commercial_report import compute, render
from generate_data import build_all
from reconcile import load, run

RESULT = None
DATASETS = None


def setUpModule():
    global RESULT, DATASETS
    RESULT = run()
    DATASETS = build_all()


class DatasetTests(unittest.TestCase):
    def test_estate_counts(self):
        counts = {k: len(v) for k, v in DATASETS.items()}
        self.assertEqual(counts["hubspot_contacts.csv"], 2460)
        self.assertEqual(counts["salesforce_people.csv"], 1660)
        self.assertEqual(counts["hubspot_companies.csv"], 400)
        self.assertEqual(counts["salesforce_accounts.csv"], 420)
        self.assertEqual(counts["salesforce_opportunities.csv"], 360)
        self.assertEqual(counts["hubspot_deals.csv"], 348)
        self.assertEqual(counts["owners.csv"], 24)
        total = sum(v for k, v in counts.items()
                    if k != "planted_defects.csv")
        self.assertEqual(total, 5672)

    def test_generator_is_deterministic(self):
        again = build_all()
        self.assertEqual(again["hubspot_contacts.csv"][0],
                         DATASETS["hubspot_contacts.csv"][0])
        self.assertEqual(again["salesforce_opportunities.csv"][-1],
                         DATASETS["salesforce_opportunities.csv"][-1])
        self.assertEqual(len(again["planted_defects.csv"]), 709)

    def test_all_domains_are_invalid(self):
        for row in DATASETS["hubspot_contacts.csv"]:
            self.assertTrue(row["domain"].endswith(".invalid"))
            self.assertTrue(row["email"].endswith(".invalid"))

    def test_opportunity_stage_mix(self):
        stages = Counter(o["deal_stage_hs"]
                         for o in DATASETS["salesforce_opportunities.csv"])
        open_count = sum(v for k, v in stages.items()
                         if k not in ("closed_won", "closed_lost"))
        self.assertEqual((open_count, stages["closed_won"],
                          stages["closed_lost"]), (200, 70, 90))

    def test_manifest_category_counts(self):
        counts = Counter(r["category"]
                         for r in DATASETS["planted_defects.csv"])
        self.assertEqual(counts["opt_out_mismatch"], 40)
        self.assertEqual(counts["enrichment_differs"], 50)
        self.assertEqual(counts["amount_mismatch"], 36)
        self.assertEqual(counts["missing_hubspot_mirror"], 12)
        self.assertEqual(sum(counts.values()), 709)


class ReconcileTests(unittest.TestCase):
    def test_paired_people_count(self):
        self.assertEqual(RESULT["paired_people"], 1620)

    def test_people_conflicts_exactly_planted(self):
        self.assertEqual(len(RESULT["people_conflicts"]), 420)
        by_status = Counter(c["status"] for c in RESULT["people_conflicts"])
        self.assertEqual(by_status, {"auto": 350, "review": 70})

    def test_people_detection_matches_manifest(self):
        manifest = {(r["record_id"], r["field"])
                    for r in load("planted_defects.csv")
                    if r["dataset"] == "paired_people"
                    and r["category"] != "opt_out_still_enrolled"}
        detected = {(c["record_id"], c["field"])
                    for c in RESULT["people_conflicts"]}
        self.assertEqual(detected, manifest)

    def test_opp_mirror_conflicts(self):
        self.assertEqual(len(RESULT["opp_conflicts"]), 54)
        self.assertTrue(all(c["status"] == "auto"
                            for c in RESULT["opp_conflicts"]))
        self.assertTrue(all(c["winner"] == c["salesforce_value"]
                            for c in RESULT["opp_conflicts"]))

    def test_defective_opportunities_match_manifest(self):
        manifest = Counter()
        for r in load("planted_defects.csv"):
            if r["dataset"] == "salesforce_opportunities":
                manifest[r["category"]] += 1
        detected = Counter()
        for defects in RESULT["defective_opps"].values():
            detected.update(defects)
        self.assertEqual(detected, manifest)
        self.assertEqual(len(RESULT["defective_opps"]), 91)
        self.assertEqual(sum(detected.values()), 144)

    def test_review_queue_shape(self):
        review = RESULT["review_queue"]
        self.assertEqual(len(review), 305)
        self.assertEqual(Counter(r["severity"] for r in review),
                         {"P1": 115, "P2": 181, "P3": 9})
        for item in review:
            self.assertTrue(item["queue_owner"])
            self.assertTrue(item["due_on"] > item["detected_on"])

    def test_review_queue_sorted_by_severity(self):
        severities = [r["severity"] for r in RESULT["review_queue"]]
        self.assertEqual(severities, sorted(severities))

    def test_winners_and_statuses_match_manifest(self):
        manifest = {(r["record_id"], r["field"]): r
                    for r in load("planted_defects.csv")
                    if r["dataset"] == "paired_people"
                    and r["category"] != "opt_out_still_enrolled"}
        for conflict in RESULT["people_conflicts"]:
            expected = manifest[(conflict["record_id"], conflict["field"])]
            self.assertEqual(conflict["status"], expected["expected_status"],
                             conflict)
            if expected["expected_winner"] != "none":
                self.assertEqual(conflict["winner"],
                                 expected["expected_winner"], conflict)

    def test_opt_out_enrolment_queued_p1(self):
        queued = [r for r in RESULT["review_queue"]
                  if r["category"] == "opt_out_still_enrolled"]
        self.assertEqual(len(queued), 25)
        self.assertTrue(all(r["severity"] == "P1" for r in queued))

    def test_estate_dates_and_mql_scores_coherent(self):
        from datetime import date
        for contact in DATASETS["hubspot_contacts.csv"]:
            for field in ("mql_date", "sql_date", "opp_created_date",
                          "first_touch_date"):
                if contact[field]:
                    self.assertLessEqual(date.fromisoformat(contact[field]),
                                         date(2026, 12, 24), contact)
            if contact["lifecycle_stage"] == "mql":
                self.assertGreaterEqual(int(contact["lead_score"]), 50)
                self.assertGreaterEqual(int(contact["account_score"]), 60)

    def test_no_review_conflict_writes_anywhere(self):
        for conflict in RESULT["conflicts"]:
            if conflict["status"] == "review":
                self.assertEqual(conflict["write_target"], "none")


class CommercialTests(unittest.TestCase):
    def test_headline_metrics(self):
        m = compute(RESULT)
        self.assertEqual(m["open_opps"], 200)
        self.assertEqual(m["at_risk_opps"], 82)
        self.assertGreater(m["sf_open_pipeline"], 0)
        self.assertGreater(m["gross_variance"], abs(m["net_variance"]))
        self.assertEqual(m["unattributed_opps"], 30)
        self.assertEqual(m["inactive_opp_count"], 15)
        self.assertEqual(m["past_close_opps"], 24)
        self.assertEqual(m["conflicts_total"], 474)
        self.assertEqual(m["mirror_only_opps"] + m["record_fault_opps"],
                         m["at_risk_opps"])
        self.assertEqual(m["optout_in_sequence"], 25)
        self.assertEqual(m["unpaired_people"], 780)

    def test_at_risk_counts_each_opp_once(self):
        m = compute(RESULT)
        # 144 defect instances, 91 defective opps, 82 of them open.
        self.assertLess(m["at_risk_opps"], 144)
        self.assertLessEqual(m["at_risk_pct"], 100.0)

    def test_hand_calculated_tiny_estate(self):
        result = {
            "opps": [
                {"opp_id": "O1", "deal_stage_hs": "discovery",
                 "amount": "100000", "weighted_amount": "25000",
                 "original_source": "outbound_sequence",
                 "campaign_id": "cmp1", "owner": "owner_01",
                 "close_date": "2027-03-01", "segment": "enterprise"},
                {"opp_id": "O2", "deal_stage_hs": "proposal",
                 "amount": "50000", "weighted_amount": "25000",
                 "original_source": "", "campaign_id": "",
                 "owner": "owner_21", "close_date": "2026-12-01",
                 "segment": "mid-market"},
                {"opp_id": "O3", "deal_stage_hs": "closed_won",
                 "amount": "80000", "weighted_amount": "80000",
                 "original_source": "demo_request", "campaign_id": "",
                 "owner": "owner_01", "close_date": "2026-11-01",
                 "segment": "enterprise"},
            ],
            "deals": [
                {"opp_id": "O1", "deal_stage_hs": "discovery",
                 "amount": "90000"},
                {"opp_id": "O2", "deal_stage_hs": "proposal",
                 "amount": "60000"},
            ],
            "contacts": [], "owners": [
                {"owner_key": "owner_01", "active": "1"},
                {"owner_key": "owner_21", "active": "0"}],
            "defective_opps": {"O2": ["missing_attribution",
                                      "inactive_opp_owner",
                                      "past_close_date"]},
            "people_conflicts": [], "conflicts": [], "review_queue": [],
            "paired_people": 0,
        }
        m = compute(result)
        self.assertEqual(m["sf_open_pipeline"], 150000)
        self.assertEqual(m["hs_open_pipeline"], 150000)
        self.assertEqual(m["net_variance"], 0)
        # Errors cancel in net, gross shows both.
        self.assertEqual(m["gross_variance"], 20000)
        self.assertEqual(m["at_risk_amount"], 50000)
        self.assertEqual(m["at_risk_pct"], 33.3)
        self.assertEqual(m["unattributed_amount"], 50000)
        self.assertEqual(m["inactive_opp_amount"], 50000)
        self.assertEqual(m["past_close_amount"], 50000)

    def test_report_is_labelled_synthetic_and_claims_no_revenue(self):
        text = render(compute(RESULT))
        self.assertIn("Synthetic data only", text)
        self.assertIn("No lost revenue figure", text)
        self.assertNotIn("revenue recovered", text.lower())
        self.assertNotIn("\u2014", text)


if __name__ == "__main__":
    unittest.main()
