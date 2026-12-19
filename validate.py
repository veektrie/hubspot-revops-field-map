"""Validate a dummy CRM export against the field map spec. Fail closed.

Spec and validator only, not a live HubSpot portal. Dummy data only.
Exit code 1 when any row fails, so a sync or import step can stop.
"""
import csv
import sys
from pathlib import Path

from field_map import (
    ACCOUNT_SCORE_RULES, ALLOWED_TRANSITIONS, LEAD_SCORE_RULES,
    LIFECYCLE_STAGES, MQL_ACCOUNT_SCORE_MIN, MQL_LEAD_SCORE_MIN,
    REQUIRED_FIELDS, ROUTING, SEQUENCE_REQUIRED_FIELDS, SEQUENCE_SOURCE,
)

HERE = Path(__file__).parent
OWNED_STAGES = {"mql", "sql", "opportunity", "customer", "evangelist"}


def recompute(row, rules):
    total = 0
    for field, points in rules.items():
        if row.get(field, "").strip() == "1":
            total += points
    return total


def validate_row(row):
    """Return a list of failure reasons. Empty list means the row passes."""
    reasons = []

    for field in REQUIRED_FIELDS:
        # sequence fields are checked under attribution, owner under routing,
        # so a missing value gets one precise reason, not three generic ones.
        if field in SEQUENCE_REQUIRED_FIELDS or field in ("owner", "sla_due"):
            continue
        if not row.get(field, "").strip():
            reasons.append(f"missing required field: {field}")

    stage = row.get("lifecycle_stage", "").strip()
    previous = row.get("previous_lifecycle_stage", "").strip()
    if stage and stage not in LIFECYCLE_STAGES:
        reasons.append(f"unknown lifecycle stage: {stage}")
    elif previous and previous not in LIFECYCLE_STAGES:
        reasons.append(f"unknown previous lifecycle stage: {previous}")
    elif stage and previous and stage not in ALLOWED_TRANSITIONS.get(previous, set()):
        reasons.append(f"bad lifecycle transition: {previous} to {stage}")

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

    if stage in OWNED_STAGES and stage == "mql":
        try:
            if int(row["lead_score"]) < MQL_LEAD_SCORE_MIN or int(row["account_score"]) < MQL_ACCOUNT_SCORE_MIN:
                reasons.append(
                    f"MQL below threshold: lead {row['lead_score']} needs {MQL_LEAD_SCORE_MIN}, "
                    f"account {row['account_score']} needs {MQL_ACCOUNT_SCORE_MIN}")
        except (ValueError, KeyError):
            pass  # missing score already reported above

    owner = row.get("owner", "").strip()
    if stage in OWNED_STAGES and not owner:
        reasons.append(f"unowned lead at stage {stage}: no owner, no SLA clock")
    route = ROUTING.get((row.get("segment", "").strip(), row.get("region", "").strip()))
    if route is None:
        if row.get("segment") or row.get("region"):
            reasons.append(f"no routing rule for segment {row.get('segment')!r} region {row.get('region')!r}, fail closed")
    elif owner and owner != route[0]:
        reasons.append(f"wrong owner pool: {owner}, routing spec says {route[0]}")
    if owner and not row.get("sla_due", "").strip():
        reasons.append("routed lead missing sla_due")

    if row.get("original_source", "").strip() == SEQUENCE_SOURCE:
        for field in SEQUENCE_REQUIRED_FIELDS:
            if not row.get(field, "").strip():
                reasons.append(f"sequence attribution missing: {field}")

    return reasons


def validate(rows):
    return {row["contact_id"]: validate_row(row) for row in rows}


def main():
    with open(HERE / "dummy_crm_export.csv", newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    results = validate(rows)
    failed = {cid: r for cid, r in results.items() if r}
    print("HubSpot field map validation, dummy export only. Spec check, not a live portal.\n")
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
