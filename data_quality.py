"""Data quality report over a dummy CRM export. Dummy data only.

Validation answers pass or fail per record. RevOps also needs the
aggregate picture: completeness per reporting field, failure reasons
ranked, duplicate rate, sync health, and a grade a leadership team can
track week over week. That is this module.
"""

import csv
import sys
from collections import Counter
from pathlib import Path

from field_map import DQ_GRADES, FIELD_MAP
from validate import validate

HERE = Path(__file__).parent

# Fields whose completeness is reported by name, because a named
# report breaks when each one empties.
REPORTING_FIELDS = [
    "email", "domain", "industry", "employee_band", "segment", "region",
    "lifecycle_stage", "owner", "original_source", "signal_type",
    "campaign_id", "consent_status", "email_verification", "mql_date",
    "sql_date", "opp_amount", "sync_status",
]


def completeness(rows, field):
    if not rows:
        return 0.0
    filled = sum(1 for r in rows if r.get(field, "").strip())
    return round(100.0 * filled / len(rows), 1)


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
    for reasons in results.values():
        for reason in reasons:
            # Bucket by the check, not the record specific detail.
            reason_counts[reason.split(":")[0]] += 1

    duplicates = sum(
        1 for reasons in results.values()
        if any("duplicate" in r for r in reasons))
    sync_errors = sum(
        1 for r in rows if r.get("sync_status", "").strip() == "error")
    opted_out = sum(
        1 for r in rows if r.get("consent_status", "").strip() == "opted_out")

    return {
        "rows": len(rows),
        "passed": len(passed),
        "failed": len(rows) - len(passed),
        "pass_rate_pct": pass_rate,
        "grade": grade(pass_rate),
        "field_map_fields": len(FIELD_MAP),
        "completeness_pct": {f: completeness(rows, f) for f in REPORTING_FIELDS},
        "top_failure_reasons": reason_counts.most_common(10),
        "duplicate_rows": duplicates,
        "sync_error_rows": sync_errors,
        "opted_out_rows": opted_out,
    }


def main():
    with open(HERE / "dummy_crm_export.csv", newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    rep = report(rows)
    print("Data quality report, dummy export only.\n")
    print(f"Rows {rep['rows']}  Passed {rep['passed']}  Failed {rep['failed']}  "
          f"Pass rate {rep['pass_rate_pct']}%  Grade {rep['grade']}")
    print(f"Field map fields: {rep['field_map_fields']}")
    print(f"Duplicate rows: {rep['duplicate_rows']}  "
          f"Sync error rows: {rep['sync_error_rows']}  "
          f"Opted out rows: {rep['opted_out_rows']}\n")
    print("Completeness by reporting field:")
    for field, pct in rep["completeness_pct"].items():
        print(f"  {field}: {pct}%")
    print("\nTop failure reasons:")
    for reason, count in rep["top_failure_reasons"]:
        print(f"  {count} x {reason}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
