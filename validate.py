"""Validate a synthetic CRM export against the field map spec. Fail closed.

Spec and validator only, not a live portal or org. Synthetic data only.
Exit code 1 when any row fails, so a sync or import step can stop
instead of writing drift into both systems.
"""
import csv
import math
import re
import sys
from datetime import date
from pathlib import Path

from field_map import (
    ACCOUNT_SCORE_RULES, ALLOWED_TRANSITIONS, COUNTRY_TO_REGION,
    ENRICHMENT_MAX_AGE_DAYS, ENRICHMENT_MIN_CONFIDENCE, FIELD_MAP,
    FREE_EMAIL_DOMAINS, LEAD_SCORE_RULES, LIFECYCLE_STAGES,
    LIFECYCLE_TO_SF_STATUS, MQL_ACCOUNT_SCORE_MIN, MQL_LEAD_SCORE_MIN,
    RECYCLE_TRANSITIONS, REQUIRED_FIELDS, ROUTING,
    SEGMENT_BY_EMPLOYEE_BAND, SEQUENCE_REQUIRED_FIELDS, SEQUENCE_SOURCE,
    SEVERITY_BY_PREFIX, STAGE_RANK,
)

HERE = Path(__file__).parent
OWNED_STAGES = {"mql", "sql", "opportunity", "customer", "evangelist"}
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
DATE_FIELDS = (
    "mql_date", "sql_date", "opp_created_date", "close_date", "sla_due",
    "first_touch_date", "signal_date", "enriched_date", "export_date",
    "last_synced_at", "converted_date", "last_activity_date",
    "next_step_date",
)
EXPECTED_HEADERS = {"contact_id", "email", "lifecycle_stage", "export_date"}


def _v(row, field):
    """Cell value as stripped text. Short CSV rows give None, not a crash."""
    value = row.get(field)
    return "" if value is None else str(value).strip()


def severity(reason):
    """Queue severity for a failure reason. Consent outranks cosmetics."""
    for prefix, level in SEVERITY_BY_PREFIX.items():
        if reason.startswith(prefix):
            return level
    return "P3"


def recompute(row, rules):
    total = 0
    for field, points in rules.items():
        if _v(row, field) == "1":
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
    stage = _v(row, "lifecycle_stage")
    previous = _v(row, "previous_lifecycle_stage")
    stage_rank = STAGE_RANK.get(stage, -1)

    for field in REQUIRED_FIELDS:
        if not _v(row, field):
            reasons.append(f"missing required field: {field}")
    if stage_rank >= STAGE_RANK["lead"] and not previous:
        reasons.append("missing previous_lifecycle_stage: transition audit "
                       "needs the prior stage from lead onward")
    if not _v(row, "export_date"):
        reasons.append("missing export_date: freshness checks cannot run, "
                       "fail closed")

    # Stage gated requirements straight from the map: a field required
    # from MQL must exist on every MQL and later record. This is what
    # stops reporting fields being empty exactly when they matter.
    for spec in FIELD_MAP:
        if spec.required_from in STAGE_RANK and stage_rank >= STAGE_RANK[spec.required_from]:
            if spec.key in REQUIRED_FIELDS or spec.key in ("owner", "sla_due"):
                continue
            if not _v(row, spec.key):
                reasons.append(
                    f"missing {spec.key}: required from {spec.required_from}, "
                    f"record is {stage}")

    # Picklist legality. Invented values from imports are how one
    # funnel becomes three reporting dialects.
    for spec in FIELD_MAP:
        if spec.type == "picklist" and spec.values:
            value = _v(row, spec.key)
            if value and value not in spec.values:
                reasons.append(f"illegal value for {spec.key}: {value!r}")

    # Lifecycle transitions, with the documented recycle exception.
    if stage and stage not in LIFECYCLE_STAGES:
        reasons.append(f"unknown lifecycle stage: {stage}")
    elif previous and previous not in LIFECYCLE_STAGES:
        reasons.append(f"unknown previous lifecycle stage: {previous}")
    elif stage and previous and stage not in ALLOWED_TRANSITIONS.get(previous, set()):
        if (previous, stage) in RECYCLE_TRANSITIONS:
            if not _v(row, "recycle_reason"):
                reasons.append(
                    f"recycle {previous} to {stage} without recycle_reason: "
                    "undocumented demotion")
        else:
            reasons.append(f"bad lifecycle transition: {previous} to {stage}")

    # HubSpot lifecycle and Salesforce lead status must tell the same
    # story. Disqualified and nurture are working statuses and are
    # checked through their reason fields instead.
    sf_status = _v(row, "lead_status_sf")
    expected_status = LIFECYCLE_TO_SF_STATUS.get(stage)
    if sf_status and expected_status and sf_status not in ("disqualified", "nurture"):
        if sf_status != expected_status:
            reasons.append(
                f"lifecycle mismatch: HubSpot {stage} maps to Salesforce "
                f"{expected_status}, record says {sf_status}")
    if sf_status == "disqualified" and not _v(row, "disqualified_reason"):
        reasons.append("disqualified in Salesforce without disqualified_reason")
    if sf_status == "nurture" and not _v(row, "recycle_reason"):
        reasons.append("nurture in Salesforce without recycle_reason: "
                       "paused leads need a reason and a re-entry date")

    # Email: format, free domain, and account domain agreement. A
    # contact whose email domain is not the company domain is either
    # a personal address, a typo, or the wrong account association.
    email = _v(row, "email").lower()
    domain = _v(row, "domain").lower()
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
    band = _v(row, "employee_band")
    segment = _v(row, "segment")
    if band in SEGMENT_BY_EMPLOYEE_BAND and segment:
        derived = SEGMENT_BY_EMPLOYEE_BAND[band]
        if segment != derived:
            reasons.append(
                f"segment mismatch: stored {segment}, employee band {band} derives {derived}")

    country = _v(row, "country")
    region = _v(row, "region")
    if country and region:
        expected_region = COUNTRY_TO_REGION.get(country)
        if expected_region is None:
            reasons.append(f"no region mapping for country {country!r}, fail closed")
        elif region != expected_region:
            reasons.append(f"region mismatch: {country} maps to "
                           f"{expected_region}, record says {region}")

    # Scores recomputed from source flags, negative rules included.
    for label, field, rules in (("lead", "lead_score", LEAD_SCORE_RULES),
                                ("account", "account_score", ACCOUNT_SCORE_RULES)):
        raw = _v(row, field)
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
    consent = _v(row, "consent_status")
    if consent == "opted_out" and _v(row, "sequence_name"):
        reasons.append("opted out contact still in an outbound sequence")
    if consent == "opted_out" and stage_rank >= STAGE_RANK["mql"]:
        reasons.append("consent breach: opted out contact at MQL or later, "
                       "send eligibility and scoring are both wrong")
    if _v(row, "email_opt_out") == "1" and consent != "opted_out":
        reasons.append("consent mismatch: email_opt_out flag set but "
                       f"consent_status is {consent or 'blank'}")
    if _v(row, "email_verification") == "invalid" and stage_rank >= STAGE_RANK["mql"]:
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
    confidence = _v(row, "enrichment_confidence")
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
    owner = _v(row, "owner")
    if stage in OWNED_STAGES and not owner:
        reasons.append(f"unowned lead at stage {stage}: no owner, no SLA clock")
    route = ROUTING.get((segment, _v(row, "region")))
    if route is None:
        if segment or row.get("region"):
            reasons.append(
                f"no routing rule for segment {segment!r} region {row.get('region')!r}, fail closed")
    elif owner and stage_rank < STAGE_RANK["sql"] and owner != route[0]:
        # Before SQL the routing pool owns it. From SQL a named sales
        # owner in Salesforce legitimately replaces the pool.
        reasons.append(f"wrong owner pool: {owner}, routing spec says {route[0]}")
    if owner and stage in OWNED_STAGES and not _v(row, "sla_due"):
        reasons.append("routed lead missing sla_due")
    sla_due = parse_date(_v(row, "sla_due"))
    mql_on = parse_date(_v(row, "mql_date"))
    if sla_due and mql_on and sla_due < mql_on:
        reasons.append("sla_due is before mql_date: SLA clock started "
                       "before the lead existed")
    first_touch = parse_date(_v(row, "first_touch_date"))
    export_on = parse_date(_v(row, "export_date"))
    if stage_rank >= STAGE_RANK["mql"] and sla_due and export_on:
        touched_in_time = first_touch and first_touch <= sla_due
        if export_on > sla_due and not touched_in_time:
            reasons.append("SLA breach: no first touch by sla_due, "
                           "speed to lead reporting must show this record")

    # Attribution for outbound sourced records.
    if _v(row, "original_source") == SEQUENCE_SOURCE:
        for field in SEQUENCE_REQUIRED_FIELDS:
            if not _v(row, field):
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
    for name in DATE_FIELDS:
        raw = _v(row, name)
        if raw and parse_date(raw) is None:
            reasons.append(f"{name} is not an ISO date: {raw!r}, fail closed")
    export_on = parse_date(_v(row, "export_date"))
    if export_on:
        for name in ("mql_date", "sql_date", "opp_created_date",
                     "first_touch_date", "signal_date", "enriched_date"):
            when = parse_date(_v(row, name))
            if when and when > export_on:
                reasons.append(f"future date: {name} {when} is after "
                               f"export_date {export_on}, stage history "
                               "cannot come from the future")

    # Opportunity integrity. Salesforce owns these values; HubSpot
    # mirrors them. Amount and close date are forecast inputs.
    if stage_rank >= STAGE_RANK["opportunity"]:
        amount = _v(row, "opp_amount")
        if amount:
            try:
                value = float(amount)
                if not math.isfinite(value) or value <= 0:
                    reasons.append(f"opportunity amount must be positive: {amount}")
            except ValueError:
                reasons.append(f"opp_amount is not a number: {amount!r}")
        probability = _v(row, "probability")
        weighted = _v(row, "weighted_amount")
        if amount and probability and weighted:
            try:
                expected_weighted = round(float(amount) * float(probability) / 100.0, 2)
                if abs(float(weighted) - expected_weighted) > 0.01:
                    reasons.append(f"weighted amount mismatch: stored {weighted}, "
                                   f"amount and probability give {expected_weighted}")
            except ValueError:
                reasons.append("probability or weighted_amount is not a number")
        if stage in ("customer", "evangelist") and \
                _v(row, "deal_stage_hs") == "closed_lost":
            reasons.append("customer lifecycle with closed_lost deal: "
                           "one system says won, the other says lost")
        if _v(row, "deal_stage_hs") == "closed_lost" and not _v(row, "loss_reason"):
            reasons.append("closed lost without loss_reason: loss analysis impossible")

    # Sync health is data, not a log line nobody reads.
    if _v(row, "sync_status") == "error":
        reasons.append("sync_status error: record is in the sync error queue")

    return reasons


def validate(rows):
    """Validate all rows, including cross row duplicate checks.

    Results are keyed by contact_id, with a row suffix when an id is
    blank or repeated, so a clean duplicate can never overwrite an
    earlier failure and turn the run green.
    """
    results = {}
    seen_email = {}
    seen_person = {}
    seen_ids = {}
    for index, row in enumerate(rows, start=1):
        reasons = validate_row(row)
        contact_id = _v(row, "contact_id")
        if not contact_id:
            reasons.append(f"blank contact_id on row {index}: no join key, "
                           "record cannot sync")
        elif contact_id in seen_ids:
            reasons.append(f"duplicate contact_id: also on row "
                           f"{seen_ids[contact_id]}, crosswalk is ambiguous")
        else:
            seen_ids[contact_id] = index
        email = _v(row, "email").lower()
        if email:
            if email in seen_email:
                reasons.append(
                    f"duplicate email: also on {seen_email[email]}, dedupe before sync")
            else:
                seen_email[email] = contact_id or f"row{index}"
        person_key = (
            _v(row, "first_name").lower(),
            _v(row, "last_name").lower(),
            _v(row, "domain").lower(),
        )
        if all(person_key):
            if person_key in seen_person and seen_person[person_key] != contact_id:
                # Same person, same account, different email: the
                # classic duplicate that splits engagement history.
                if email not in seen_email or seen_email.get(email) == contact_id:
                    reasons.append(
                        f"possible duplicate person at same domain: also on {seen_person[person_key]}")
            else:
                seen_person[person_key] = contact_id
        key = contact_id if contact_id and contact_id not in results \
            else f"{contact_id or 'blank'}#row{index}"
        results[key] = reasons
    return results


def main():
    with open(HERE / "dummy_crm_export.csv", newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        headers = set(reader.fieldnames or [])
        rows = list(reader)
    if not rows or not EXPECTED_HEADERS.issubset(headers):
        print("Export is empty or missing expected headers, fail closed.")
        return 1
    results = validate(rows)
    failed = {cid: r for cid, r in results.items() if r}
    print("HubSpot to Salesforce field map validation, synthetic export only.")
    print("Spec check, not a live portal or org.\n")
    print(f"Rows checked: {len(rows)}  Passed: {len(rows) - len(failed)}  Failed: {len(failed)}\n")
    keys = list(results)
    for row, key in zip(rows, keys):
        reasons = results[key]
        if reasons:
            print(f"{row['contact_id']} {row['company']}: FAIL")
            for reason in reasons:
                print(f"  - {reason}")
        else:
            print(f"{row['contact_id']} {row['company']}: PASS")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
