"""Validate a dummy CRM export against the field map spec. Fail closed.

Spec and validator only, not a live portal or org. Dummy data only.
Exit code 1 when any row fails, so a sync or import step can stop
instead of writing drift into both systems.
"""
import csv
import re
import sys
from datetime import date
from pathlib import Path

from field_map import (
    ACCOUNT_SCORE_RULES, ALLOWED_TRANSITIONS, ENRICHMENT_MAX_AGE_DAYS,
    ENRICHMENT_MIN_CONFIDENCE, FIELD_MAP, FREE_EMAIL_DOMAINS,
    LEAD_SCORE_RULES, LIFECYCLE_STAGES, LIFECYCLE_TO_SF_STATUS,
    MQL_ACCOUNT_SCORE_MIN, MQL_LEAD_SCORE_MIN, RECYCLE_TRANSITIONS,
    REQUIRED_FIELDS, ROUTING, SEGMENT_BY_EMPLOYEE_BAND,
    SEQUENCE_REQUIRED_FIELDS, SEQUENCE_SOURCE, STAGE_RANK,
)

HERE = Path(__file__).parent
OWNED_STAGES = {"mql", "sql", "opportunity", "customer", "evangelist"}
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def recompute(row, rules):
    total = 0
    for field, points in rules.items():
        if row.get(field, "").strip() == "1":
            total += points
    return total


def parse_date(value):
    try:
        return date.fromisoformat(value.strip())
    except (ValueError, AttributeError):
        return None


def validate_row(row):
    """Return failure reasons for one row. Empty list means pass."""
    reasons = []
    stage = row.get("lifecycle_stage", "").strip()
    previous = row.get("previous_lifecycle_stage", "").strip()
    stage_rank = STAGE_RANK.get(stage, -1)

    for field in REQUIRED_FIELDS:
        if not row.get(field, "").strip():
            reasons.append(f"missing required field: {field}")

    # Stage gated requirements straight from the map: a field required
    # from MQL must exist on every MQL and later record. This is what
    # stops reporting fields being empty exactly when they matter.
    for spec in FIELD_MAP:
        if spec.required_from in STAGE_RANK and stage_rank >= STAGE_RANK[spec.required_from]:
            if spec.key in REQUIRED_FIELDS or spec.key in ("owner", "sla_due"):
                continue
            if not row.get(spec.key, "").strip():
                reasons.append(
                    f"missing {spec.key}: required from {spec.required_from}, "
                    f"record is {stage}")

    # Picklist legality. Invented values from imports are how one
    # funnel becomes three reporting dialects.
    for spec in FIELD_MAP:
        if spec.type == "picklist" and spec.values:
            value = row.get(spec.key, "").strip()
            if value and value not in spec.values:
                reasons.append(f"illegal value for {spec.key}: {value!r}")

    # Lifecycle transitions, with the documented recycle exception.
    if stage and stage not in LIFECYCLE_STAGES:
        reasons.append(f"unknown lifecycle stage: {stage}")
    elif previous and previous not in LIFECYCLE_STAGES:
        reasons.append(f"unknown previous lifecycle stage: {previous}")
    elif stage and previous and stage not in ALLOWED_TRANSITIONS.get(previous, set()):
        if (previous, stage) in RECYCLE_TRANSITIONS:
            if not row.get("recycle_reason", "").strip():
                reasons.append(
                    f"recycle {previous} to {stage} without recycle_reason: "
                    "undocumented demotion")
        else:
            reasons.append(f"bad lifecycle transition: {previous} to {stage}")

    # HubSpot lifecycle and Salesforce lead status must tell the same
    # story. Disqualified and nurture are working statuses and are
    # checked through their reason fields instead.
    sf_status = row.get("lead_status_sf", "").strip()
    expected_status = LIFECYCLE_TO_SF_STATUS.get(stage)
    if sf_status and expected_status and sf_status not in ("disqualified", "nurture"):
        if sf_status != expected_status:
            reasons.append(
                f"lifecycle mismatch: HubSpot {stage} maps to Salesforce "
                f"{expected_status}, record says {sf_status}")
    if sf_status == "disqualified" and not row.get("disqualified_reason", "").strip():
        reasons.append("disqualified in Salesforce without disqualified_reason")

    # Email: format, free domain, and account domain agreement. A
    # contact whose email domain is not the company domain is either
    # a personal address, a typo, or the wrong account association.
    email = row.get("email", "").strip().lower()
    domain = row.get("domain", "").strip().lower()
    if email and not EMAIL_RE.match(email):
        reasons.append(f"malformed email: {email!r}")
    elif email:
        email_domain = email.split("@", 1)[1]
        if email_domain in FREE_EMAIL_DOMAINS:
            reasons.append(f"free email domain: {email_domain}, no account to route to")
        elif domain and email_domain != domain:
            reasons.append(
                f"email domain {email_domain} does not match company domain {domain}")

    # Segment is derived from employee band. Disagreement means a hand
    # edit, and routing is about to send the lead to the wrong team.
    band = row.get("employee_band", "").strip()
    segment = row.get("segment", "").strip()
    if band in SEGMENT_BY_EMPLOYEE_BAND and segment:
        derived = SEGMENT_BY_EMPLOYEE_BAND[band]
        if segment != derived:
            reasons.append(
                f"segment mismatch: stored {segment}, employee band {band} derives {derived}")

    # Scores recomputed from source flags, negative rules included.
    for label, field, rules in (("lead", "lead_score", LEAD_SCORE_RULES),
                                ("account", "account_score", ACCOUNT_SCORE_RULES)):
        raw = row.get(field, "").strip()
        if raw:
            try:
                stored = int(raw)
            except ValueError:
                reasons.append(f"{field} is not a number: {raw!r}, fail closed")
                continue
            expected = recompute(row, rules)
            if stored != expected:
                reasons.append(f"{label} score mismatch: stored {stored}, spec recomputes {expected}")

    if stage == "mql":
        try:
            if int(row["lead_score"]) < MQL_LEAD_SCORE_MIN or int(row["account_score"]) < MQL_ACCOUNT_SCORE_MIN:
                reasons.append(
                    f"MQL below threshold: lead {row['lead_score']} needs {MQL_LEAD_SCORE_MIN}, "
                    f"account {row['account_score']} needs {MQL_ACCOUNT_SCORE_MIN}")
        except (ValueError, KeyError):
            pass

    # Consent and send eligibility. An opted out contact in a sequence
    # or sitting at MQL is a compliance incident, not a data nit.
    consent = row.get("consent_status", "").strip()
    if consent == "opted_out" and row.get("original_source", "").strip() == SEQUENCE_SOURCE:
        if row.get("sequence_name", "").strip():
            reasons.append("opted out contact still in an outbound sequence")
    if row.get("email_verification", "").strip() == "invalid" and stage_rank >= STAGE_RANK["mql"]:
        reasons.append("invalid email at MQL or later: verification gate was bypassed")

    # Enrichment freshness and confidence, measured against the export
    # date carried in the row so validation is reproducible.
    export_date = parse_date(row.get("export_date", ""))
    enriched = parse_date(row.get("enriched_date", ""))
    if export_date and enriched:
        age = (export_date - enriched).days
        if age > ENRICHMENT_MAX_AGE_DAYS:
            reasons.append(
                f"stale enrichment: {age} days old, limit {ENRICHMENT_MAX_AGE_DAYS}")
        if age < 0:
            reasons.append("enriched_date is after export_date, fail closed")
    confidence = row.get("enrichment_confidence", "").strip()
    if confidence:
        try:
            value = int(confidence)
            if not 0 <= value <= 100:
                reasons.append(f"enrichment_confidence out of range: {value}")
            elif value < ENRICHMENT_MIN_CONFIDENCE and stage_rank >= STAGE_RANK["mql"]:
                reasons.append(
                    f"low confidence enrichment at {stage}: {value} below {ENRICHMENT_MIN_CONFIDENCE}")
        except ValueError:
            reasons.append(f"enrichment_confidence is not a number: {confidence!r}")

    # Routing and ownership.
    owner = row.get("owner", "").strip()
    if stage in OWNED_STAGES and not owner:
        reasons.append(f"unowned lead at stage {stage}: no owner, no SLA clock")
    route = ROUTING.get((segment, row.get("region", "").strip()))
    if route is None:
        if segment or row.get("region"):
            reasons.append(
                f"no routing rule for segment {segment!r} region {row.get('region')!r}, fail closed")
    elif owner and stage_rank < STAGE_RANK["sql"] and owner != route[0]:
        # Before SQL the routing pool owns it. From SQL a named sales
        # owner in Salesforce legitimately replaces the pool.
        reasons.append(f"wrong owner pool: {owner}, routing spec says {route[0]}")
    if owner and stage in OWNED_STAGES and not row.get("sla_due", "").strip():
        reasons.append("routed lead missing sla_due")

    # Attribution for outbound sourced records.
    if row.get("original_source", "").strip() == SEQUENCE_SOURCE:
        for field in SEQUENCE_REQUIRED_FIELDS:
            if not row.get(field, "").strip():
                reasons.append(f"sequence attribution missing: {field}")
        signal_date = parse_date(row.get("signal_date", ""))
        if signal_date and export_date and (export_date - signal_date).days > 90:
            reasons.append("signal older than 90 days at export: freshness window missed")

    # Stage timestamps must exist and run in order. Out of order dates
    # mean backfilled history, and velocity reporting built on it lies.
    dated = [(name, parse_date(row.get(name, "")))
             for name in ("mql_date", "sql_date", "opp_created_date", "close_date")]
    present = [(name, d) for name, d in dated if d]
    for (name_a, date_a), (name_b, date_b) in zip(present, present[1:]):
        if date_b < date_a:
            reasons.append(f"date order broken: {name_b} {date_b} is before {name_a} {date_a}")
    for name, raw in (("mql_date", row.get("mql_date", "")),
                      ("sql_date", row.get("sql_date", "")),
                      ("sla_due", row.get("sla_due", ""))):
        if raw.strip() and parse_date(raw) is None:
            reasons.append(f"{name} is not an ISO date: {raw!r}")

    # Opportunity integrity. Salesforce owns these values; HubSpot
    # mirrors them. Amount and close date are forecast inputs.
    if stage_rank >= STAGE_RANK["opportunity"]:
        amount = row.get("opp_amount", "").strip()
        if amount:
            try:
                if float(amount) <= 0:
                    reasons.append(f"opportunity amount must be positive: {amount}")
            except ValueError:
                reasons.append(f"opp_amount is not a number: {amount!r}")
        if row.get("deal_stage_hs", "").strip() == "closed_lost" and not row.get("loss_reason", "").strip():
            reasons.append("closed lost without loss_reason: loss analysis impossible")

    # Sync health is data, not a log line nobody reads.
    if row.get("sync_status", "").strip() == "error":
        reasons.append("sync_status error: record is in the sync error queue")

    return reasons


def validate(rows):
    """Validate all rows, including cross row duplicate checks."""
    results = {}
    seen_email = {}
    seen_person = {}
    for row in rows:
        reasons = validate_row(row)
        email = row.get("email", "").strip().lower()
        if email:
            if email in seen_email:
                reasons.append(
                    f"duplicate email: also on {seen_email[email]}, dedupe before sync")
            else:
                seen_email[email] = row["contact_id"]
        person_key = (
            row.get("first_name", "").strip().lower(),
            row.get("last_name", "").strip().lower(),
            row.get("domain", "").strip().lower(),
        )
        if all(person_key):
            if person_key in seen_person and seen_person[person_key] != row["contact_id"]:
                # Same person, same account, different email: the
                # classic duplicate that splits engagement history.
                if email not in seen_email or seen_email.get(email) == row["contact_id"]:
                    reasons.append(
                        f"possible duplicate person at same domain: also on {seen_person[person_key]}")
            else:
                seen_person[person_key] = row["contact_id"]
        results[row["contact_id"]] = reasons
    return results


def main():
    with open(HERE / "dummy_crm_export.csv", newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    results = validate(rows)
    failed = {cid: r for cid, r in results.items() if r}
    print("HubSpot to Salesforce field map validation, dummy export only.")
    print("Spec check, not a live portal or org.\n")
    print(f"Rows checked: {len(rows)}  Passed: {len(rows) - len(failed)}  Failed: {len(failed)}\n")
    for row in rows:
        reasons = results[row["contact_id"]]
        if reasons:
            print(f"{row['contact_id']} {row['company']}: FAIL")
            for reason in reasons:
                print(f"  - {reason}")
        else:
            print(f"{row['contact_id']} {row['company']}: PASS")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
