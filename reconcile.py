"""Reconcile the synthetic HubSpot and Salesforce estate. Synthetic only.

Matching is by crosswalk id first, never by fuzzy name matching. A
record that cannot be matched by crosswalk goes to the review queue,
because guessing identity is how two people's histories merge.

Outputs:
- outputs/conflict_log.csv: every field level disagreement between the
  paired records, with winner, rule, status and write target.
- outputs/review_queue.csv: everything a human must decide, with
  severity, queue owner and due date. Consent and identity first.

This module never reads data/planted_defects.csv. Detection has to
come from comparing the two systems and the governance rules. Tests
compare detections against the manifest afterwards.
"""

import csv
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

from field_map import REVIEW_OWNER_BY_SEVERITY, STAGE_RANK
from generate_data import AS_OF, DATA
from sync import resolve_detailed

HERE = Path(__file__).parent
OUTPUTS = HERE / "outputs"

# Fields compared on every paired person. Context fields (vendor
# stamps, verification, capture stamps) travel with the comparison.
COMPARE_FIELDS = [
    "email", "job_title", "industry", "lifecycle_stage", "owner",
    "original_source", "sql_date", "consent_status", "segment", "region",
]
DUE_DAYS = {"P1": 1, "P2": 3, "P3": 7}


def load(name, data_dir=DATA):
    with open(Path(data_dir) / name, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _context(hs, sf):
    return {
        "lifecycle_stage": hs.get("lifecycle_stage", ""),
        "recycle_reason": hs.get("recycle_reason") or sf.get("recycle_reason", ""),
        "disqualified_reason": hs.get("disqualified_reason") or sf.get("disqualified_reason", ""),
        "hubspot_updated_at": hs.get("updated_at", ""),
        "salesforce_updated_at": sf.get("updated_at", ""),
        "hubspot_captured_at": hs.get("captured_at", ""),
        "salesforce_captured_at": sf.get("captured_at", ""),
        "hubspot_enriched_date": hs.get("enriched_date", ""),
        "salesforce_enriched_date": sf.get("enriched_date", ""),
        "hubspot_email_verification": hs.get("email_verification", ""),
        "salesforce_email_verification": sf.get("email_verification", ""),
        "employee_band": hs.get("employee_band", ""),
        "country": hs.get("country", ""),
    }


def reconcile_people(contacts, sf_people, accounts, owners):
    """Field conflicts on paired people, plus identity governance."""
    hs_by_id = {c["contact_id"]: c for c in contacts}
    account_by_company = {a["hs_company_id"]: a for a in accounts
                          if a["hs_company_id"]}
    inactive = {o["owner_key"] for o in owners if o["active"] == "0"}
    conflicts, review = [], []
    paired = 0
    for sf in sf_people:
        contact_id = sf.get("contact_id", "")
        if not contact_id or contact_id not in hs_by_id:
            review.append(_review_item(
                sf["sf_person_id"], "salesforce_people", "contact_id",
                "sf_only_no_hubspot_capture", "P2",
                "Salesforce record with no HubSpot crosswalk, capture "
                "history and consent basis are unknown"))
            continue
        paired += 1
        hs = hs_by_id[contact_id]
        context = _context(hs, sf)
        # Ownership resolves against the resolved lifecycle stage, not
        # whichever stage HubSpot happens to hold. A Salesforce SQL
        # with a HubSpot MQL mirror is sales owned.
        if hs.get("lifecycle_stage") != sf.get("lifecycle_stage"):
            stage_result = resolve_detailed(
                "lifecycle_stage", hs.get("lifecycle_stage", ""),
                sf.get("lifecycle_stage", ""), context)
            if stage_result.value:
                context["lifecycle_stage"] = stage_result.value
        # Wrong account link: Salesforce points at an account whose
        # domain is not the contact domain.
        expected = account_by_company.get(hs["hs_company_id"], {})
        if sf.get("sf_account_id") and expected.get("sf_account_id") \
                and sf["sf_account_id"] != expected["sf_account_id"]:
            result = resolve_detailed("sf_account_id",
                                      expected["sf_account_id"],
                                      sf["sf_account_id"], context)
            conflicts.append(_conflict(contact_id, "sf_account_id",
                                       expected["sf_account_id"],
                                       sf["sf_account_id"], result))
        # Inactive owner: both systems agree, and both are wrong.
        if hs.get("owner") in inactive and sf.get("owner") == hs.get("owner") \
                and STAGE_RANK.get(hs.get("lifecycle_stage", ""), 0) >= STAGE_RANK["sql"]:
            conflicts.append({
                "record_id": contact_id, "field": "owner",
                "hubspot_value": hs["owner"], "salesforce_value": sf["owner"],
                "winner": "", "status": "review", "rule": "inactive_owner",
                "write_target": "none", "severity": "P2",
                "explanation": "qualified record owned by an inactive owner, "
                               "reassign before SLA and forecast reviews",
            })
        for field in COMPARE_FIELDS:
            hs_value, sf_value = hs.get(field, ""), sf.get(field, "")
            # Consent spellings differ across systems. Normalised
            # comparison still goes through the resolver so variants
            # are logged as conflicts with the opt-out winner.
            if hs_value == sf_value:
                continue
            result = resolve_detailed(field, hs_value, sf_value, context)
            conflict = _conflict(contact_id, field, hs_value, sf_value, result)
            if field == "owner" and result.value in inactive:
                conflict.update({
                    "status": "review", "rule": "inactive_owner_winner",
                    "winner": "", "write_target": "none", "severity": "P2",
                    "explanation": "winning owner is inactive, reassign "
                                   "instead of syncing a dead owner"})
            conflicts.append(conflict)
            if field == "consent_status" and result.value == "opted_out" \
                    and hs.get("sequence_status") == "active":
                review.append(_review_item(
                    contact_id, "paired_people", "sequence_status",
                    "opt_out_still_enrolled", "P1",
                    "opted out contact still actively enrolled in a "
                    "sequence, stop enrolment before any send"))
    return paired, conflicts, review


def _conflict(record_id, field, hs_value, sf_value, result):
    severity = result.severity
    if result.status == "review" and severity == "P3":
        severity = "P2"
    return {
        "record_id": record_id, "field": field,
        "hubspot_value": hs_value, "salesforce_value": sf_value,
        "winner": result.value, "status": result.status,
        "rule": result.rule, "write_target": result.write_target,
        "severity": severity if result.status == "review" else "P3",
        "explanation": result.explanation,
    }


def _review_item(record_id, dataset, field, category, severity, detail):
    return {
        "record_id": record_id, "dataset": dataset, "field": field,
        "category": category, "severity": severity,
        "queue_owner": REVIEW_OWNER_BY_SEVERITY[severity],
        "detected_on": AS_OF.isoformat(),
        "due_on": (AS_OF + timedelta(days=DUE_DAYS[severity])).isoformat(),
        "detail": detail,
    }


def find_duplicates(contacts, accounts):
    review = []
    seen_email, seen_person, seen_domain = {}, {}, {}
    for contact in contacts:
        email = contact["email"].lower()
        person = (contact["first_name"].lower(), contact["last_name"].lower(),
                  contact["domain"].lower())
        if email in seen_email:
            review.append(_review_item(
                contact["contact_id"], "hubspot_contacts", "email",
                "duplicate_email", "P1",
                f"same email as {seen_email[email]}, merge before sync, "
                "MQL counts and engagement history are split"))
        elif person in seen_person:
            review.append(_review_item(
                contact["contact_id"], "hubspot_contacts", "email",
                "duplicate_person", "P1",
                f"same person at same domain as {seen_person[person]}, "
                "different email, survivorship decision needed"))
        else:
            seen_email[email] = contact["contact_id"]
            seen_person[person] = contact["contact_id"]
    for account in accounts:
        domain = account["domain"].lower()
        if domain in seen_domain:
            review.append(_review_item(
                account["sf_account_id"], "salesforce_accounts", "domain",
                "duplicate_account_domain", "P2",
                f"second account on {domain}, pipeline and activity "
                "roll up to two places"))
        else:
            seen_domain[domain] = account["sf_account_id"]
    return review


def reconcile_opportunities(opps, deals, owners):
    """Mirror conflicts plus forecast governance defects."""
    deal_by_opp = {d["opp_id"]: d for d in deals}
    inactive = {o["owner_key"] for o in owners if o["active"] == "0"}
    conflicts, review, defective = [], [], {}
    for opp in opps:
        is_open = opp["deal_stage_hs"] not in ("closed_won", "closed_lost")
        defects = []
        deal = deal_by_opp.get(opp["opp_id"])
        if deal is None:
            defects.append("missing_hubspot_mirror")
            review.append(_review_item(
                opp["opp_id"], "salesforce_opportunities", "hs_deal_id",
                "missing_hubspot_mirror", "P2",
                "open opportunity with no HubSpot deal, marketing "
                "reporting understates pipeline"))
        else:
            if deal["amount"] != opp["amount"]:
                result = resolve_detailed("opp_amount", deal["amount"],
                                          opp["amount"])
                conflicts.append(_conflict(opp["opp_id"], "opp_amount",
                                           deal["amount"], opp["amount"],
                                           result))
                defects.append("amount_mismatch")
            if deal["deal_stage_hs"] != opp["deal_stage_hs"]:
                result = resolve_detailed("deal_stage_hs",
                                          deal["deal_stage_hs"],
                                          opp["deal_stage_hs"])
                conflicts.append(_conflict(opp["opp_id"], "deal_stage_hs",
                                           deal["deal_stage_hs"],
                                           opp["deal_stage_hs"], result))
                defects.append("stage_mismatch")
            for field, deal_key, opp_key in (
                    ("close_date", "close_date", "close_date"),
                    ("opp_owner", "owner", "owner"),
                    ("currency", "currency", "currency"),
                    ("campaign_id", "campaign_id", "campaign_id"),
                    ("original_source", "original_source", "original_source")):
                if deal.get(deal_key, "") != opp.get(opp_key, ""):
                    result = resolve_detailed(
                        field, deal.get(deal_key, ""), opp.get(opp_key, ""),
                        {"hubspot_captured_at": opp["created_date"],
                         "salesforce_captured_at": opp["created_date"]})
                    conflicts.append(_conflict(
                        opp["opp_id"], field, deal.get(deal_key, ""),
                        opp.get(opp_key, ""), result))
                    defects.append(f"{field}_mismatch")
        if is_open and date.fromisoformat(opp["close_date"]) < AS_OF:
            defects.append("past_close_date")
            review.append(_review_item(
                opp["opp_id"], "salesforce_opportunities", "close_date",
                "past_close_date", "P2",
                "open opportunity past close date, forecast hygiene, "
                "owner must re-date or close it"))
        if is_open and (not opp["original_source"] or not opp["campaign_id"]):
            # Campaign is only expected on outbound. Source is always
            # expected. Missing either on an outbound record, or
            # missing source at all, breaks spend to pipeline joins.
            if not opp["original_source"] or opp["original_source"] == "outbound_sequence":
                defects.append("missing_attribution")
                review.append(_review_item(
                    opp["opp_id"], "salesforce_opportunities",
                    "campaign_id_or_source", "missing_attribution", "P2",
                    "open pipeline that cannot be tied to a source or "
                    "campaign, budget decisions will misread it"))
        if is_open and opp["owner"] in inactive:
            defects.append("inactive_opp_owner")
            review.append(_review_item(
                opp["opp_id"], "salesforce_opportunities", "opp_owner",
                "inactive_opp_owner", "P2",
                "open pipeline owned by an inactive owner, nobody is "
                "working this forecast line"))
        if opp["deal_stage_hs"] == "closed_lost" and not opp["loss_reason"]:
            defects.append("lost_without_reason")
            review.append(_review_item(
                opp["opp_id"], "salesforce_opportunities", "loss_reason",
                "lost_without_reason", "P3",
                "closed lost with no loss reason, loss analysis and "
                "win rate by competitor are impossible"))
        if defects:
            defective[opp["opp_id"]] = defects
    opp_ids = {o["opp_id"] for o in opps}
    for deal in deals:
        if deal["opp_id"] not in opp_ids:
            review.append(_review_item(
                deal["hs_deal_id"], "hubspot_deals", "opp_id",
                "orphan_hubspot_deal", "P2",
                "HubSpot deal with no Salesforce opportunity, marketing "
                "pipeline with no forecast record behind it"))
    return conflicts, review, defective


def run(data_dir=DATA):
    contacts = load("hubspot_contacts.csv", data_dir)
    sf_people = load("salesforce_people.csv", data_dir)
    accounts = load("salesforce_accounts.csv", data_dir)
    owners = load("owners.csv", data_dir)
    opps = load("salesforce_opportunities.csv", data_dir)
    deals = load("hubspot_deals.csv", data_dir)

    paired, people_conflicts, review = reconcile_people(
        contacts, sf_people, accounts, owners)
    review.extend(find_duplicates(contacts, accounts))
    opp_conflicts, opp_review, defective_opps = reconcile_opportunities(
        opps, deals, owners)
    review.extend(opp_review)
    conflicts = people_conflicts + opp_conflicts
    for conflict in conflicts:
        if conflict["status"] == "review":
            review.append(_review_item(
                conflict["record_id"], "paired_records", conflict["field"],
                conflict["rule"], conflict["severity"],
                conflict["explanation"]))
    review.sort(key=lambda r: (r["severity"], r["due_on"], r["record_id"]))
    paired_ids = {sf["contact_id"] for sf in sf_people if sf.get("contact_id")}
    unpaired = [c for c in contacts
                if c["contact_id"] not in paired_ids
                and not c["contact_id"].startswith("HS-DUP")]
    return {
        "paired_people": paired,
        "unpaired_people": unpaired,
        "conflicts": conflicts,
        "people_conflicts": people_conflicts,
        "opp_conflicts": opp_conflicts,
        "review_queue": review,
        "defective_opps": defective_opps,
        "contacts": contacts, "sf_people": sf_people, "accounts": accounts,
        "owners": owners, "opps": opps, "deals": deals,
    }


def write_outputs(result, out_dir=OUTPUTS):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, rows in (("conflict_log.csv", result["conflicts"]),
                       ("review_queue.csv", result["review_queue"])):
        with open(out_dir / name, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)


def main():
    result = run()
    write_outputs(result)
    conflicts = result["conflicts"]
    by_status = Counter(c["status"] for c in conflicts)
    by_rule = Counter(c["rule"] for c in conflicts)
    review = result["review_queue"]
    print("Reconciliation, synthetic estate only. No live system accessed.")
    print(f"Paired people compared: {result['paired_people']}")
    print(f"Field conflicts: {len(conflicts)} "
          f"(auto {by_status['auto']}, review {by_status['review']})")
    print(f"  people conflicts: {len(result['people_conflicts'])}")
    print(f"  opportunity mirror conflicts: {len(result['opp_conflicts'])}")
    print("Conflicts by rule:")
    for rule, count in by_rule.most_common():
        print(f"  {count} x {rule}")
    print(f"Review queue: {len(review)} items "
          f"({dict(Counter(r['severity'] for r in review))})")
    print("Review queue by category:")
    for category, count in Counter(r["category"] for r in review).most_common():
        print(f"  {count} x {category}")
    print("Wrote outputs/conflict_log.csv and outputs/review_queue.csv")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
