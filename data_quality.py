"""Data quality report over a synthetic CRM export. Synthetic data only.

Validation answers pass or fail per record. RevOps also needs the
aggregate picture: completeness per reporting field, failure reasons
ranked, duplicate rate, sync health, and a grade a leadership team can
track week over week. That is this module.
"""

import csv
import sys
from collections import Counter
from pathlib import Path

from field_map import DQ_GRADES, FIELD_MAP, STAGE_RANK
from validate import severity, validate

HERE = Path(__file__).parent

# Fields whose completeness is reported by name, because a named
# report breaks when each one empties.
REPORTING_FIELDS = [
    "email", "domain", "industry", "employee_band", "segment", "region",
    "lifecycle_stage", "owner", "original_source", "signal_type",
    "campaign_id", "consent_status", "email_verification", "mql_date",
    "sql_date", "opp_amount", "sync_status",
]


# Completeness denominators follow the stage gate. sql_date completeness
# over all rows is meaningless. Over SQL and later rows it is a report
# that breaks when it empties.
STAGE_GATED_COMPLETENESS = {
    "owner": "mql", "mql_date": "mql", "sql_date": "sql",
    "opp_amount": "opportunity",
}
# Stable failure codes. Reason text carries record values and never
# groups cleanly. Codes group, trend and route to a queue.
CODE_BY_PREFIX = [
    ("opted out", "CONSENT_001"), ("consent", "CONSENT_002"),
    ("duplicate", "IDENTITY_001"), ("possible duplicate", "IDENTITY_002"),
    ("blank contact_id", "IDENTITY_003"),
    ("unowned", "OWNERSHIP_001"), ("wrong owner", "OWNERSHIP_002"),
    ("routed lead missing", "OWNERSHIP_003"), ("SLA breach", "SLA_001"),
    ("sla_due is before", "SLA_002"),
    ("sequence attribution", "ATTRIBUTION_001"),
    ("lifecycle mismatch", "FUNNEL_001"), ("bad lifecycle", "FUNNEL_002"),
    ("recycle", "FUNNEL_003"), ("unknown lifecycle", "FUNNEL_004"),
    ("illegal value", "PICKLIST_001"), ("missing", "REQUIRED_001"),
    ("segment mismatch", "DERIVED_001"), ("region mismatch", "DERIVED_002"),
    ("score mismatch", "SCORING_001"), ("MQL below", "SCORING_002"),
    ("stale enrichment", "ENRICHMENT_001"),
    ("low confidence", "ENRICHMENT_002"),
    ("free email", "EMAIL_001"), ("email domain", "EMAIL_002"),
    ("malformed email", "EMAIL_003"), ("invalid email", "EMAIL_004"),
    ("date order", "DATES_001"), ("is not an ISO date", "DATES_002"),
    ("opportunity amount", "PIPELINE_001"), ("closed lost", "PIPELINE_002"),
    ("weighted amount", "PIPELINE_003"), ("customer lifecycle", "PIPELINE_004"),
    ("sync_status", "SYNC_001"), ("signal older", "SIGNAL_001"),
    ("disqualified", "FUNNEL_005"), ("nurture", "FUNNEL_006"),
]


def failure_code(reason):
    if "is not an ISO date" in reason:
        return "DATES_002"
    # Longest prefix first so possible duplicate beats duplicate and
    # nurture beats the recycle substring inside its message.
    for prefix, code in sorted(CODE_BY_PREFIX, key=lambda kv: -len(kv[0])):
        if reason.startswith(prefix):
            return code
    return "OTHER_001"


def completeness(rows, field):
    gate = STAGE_GATED_COMPLETENESS.get(field)
    pool = rows
    if gate:
        pool = [r for r in rows
                if STAGE_RANK.get((r.get("lifecycle_stage") or "").strip(), -1)
                >= STAGE_RANK[gate]]
    if not pool:
        return 100.0
    filled = sum(1 for r in pool if (r.get(field) or "").strip())
    return round(100.0 * filled / len(pool), 1)


def grade(pass_rate):
    for threshold, letter in DQ_GRADES:
        if pass_rate >= threshold:
            return letter
    return "F"


def report(rows):
    results = validate(rows)
    passed = [cid for cid, r in results.items() if not r]
    pass_rate = round(100.0 * len(passed) / len(rows), 1) if rows else 0.0

    reason_counts = Counter()
    code_counts = Counter()
    severity_counts = Counter()
    rows_by_code = {}
    for record_id, reasons in results.items():
        for reason in reasons:
            reason_counts[reason.split(":")[0]] += 1
            code = failure_code(reason)
            code_counts[code] += 1
            severity_counts[severity(reason)] += 1
            rows_by_code.setdefault(code, set()).add(record_id)

    duplicates = sum(
        1 for reasons in results.values()
        if any("duplicate" in r for r in reasons))
    sync_errors = sum(
        1 for r in rows if (r.get("sync_status") or "").strip() == "error")
    opted_out = sum(
        1 for r in rows if (r.get("consent_status") or "").strip() == "opted_out")

    return {
        "rows": len(rows),
        "passed": len(passed),
        "failed": len(rows) - len(passed),
        "pass_rate_pct": pass_rate,
        "grade": grade(pass_rate),
        "field_map_fields": len(FIELD_MAP),
        "completeness_pct": {f: completeness(rows, f) for f in REPORTING_FIELDS},
        "top_failure_reasons": reason_counts.most_common(10),
        "failure_codes": code_counts.most_common(),
        "failure_rows_by_code": {code: len(ids)
                                 for code, ids in sorted(rows_by_code.items())},
        "severity_counts": dict(sorted(severity_counts.items())),
        "total_failure_reasons": sum(reason_counts.values()),
        "duplicate_rows": duplicates,
        "sync_error_rows": sync_errors,
        "opted_out_rows": opted_out,
    }


def main():
    with open(HERE / "dummy_crm_export.csv", newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    rep = report(rows)
    print("Data quality report, synthetic export only.\n")
    print(f"Rows {rep['rows']}  Passed {rep['passed']}  Failed {rep['failed']}  "
          f"Pass rate {rep['pass_rate_pct']}%  Grade {rep['grade']}")
    print(f"Field map fields: {rep['field_map_fields']}")
    print(f"Duplicate rows: {rep['duplicate_rows']}  "
          f"Sync error rows: {rep['sync_error_rows']}  "
          f"Opted out rows: {rep['opted_out_rows']}\n")
    print("Completeness by reporting field:")
    for field, pct in rep["completeness_pct"].items():
        print(f"  {field}: {pct}%")
    print(f"Failure reasons total: {rep['total_failure_reasons']} "
          f"across {rep['failed']} failed rows, "
          f"severity {rep['severity_counts']}")
    print("\nTop failure reasons:")
    for reason, count in rep["top_failure_reasons"]:
        print(f"  {count} x {reason}")
    print("\nFailure codes, reasons and distinct rows:")
    for code, count in rep["failure_codes"]:
        print(f"  {code}: {count} reasons, "
              f"{rep['failure_rows_by_code'][code]} rows")
    return 0


if __name__ == "__main__":
    sys.exit(main())
