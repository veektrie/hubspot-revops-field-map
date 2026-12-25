"""One command: regenerate, validate, reconcile, report. Synthetic only.

python3 run_all.py

Exit code is non-zero if the small planted fault export stops failing
in the expected way, because that export failing is the test.
"""
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent


def step(title, command, expect=0):
    print(f"\n=== {title} ===", flush=True)
    result = subprocess.run([sys.executable] + command, cwd=HERE)
    if result.returncode != expect:
        print(f"FAILED: {title} exited {result.returncode}, expected {expect}")
        return False
    return True


def main():
    ok = True
    ok &= step("Generate synthetic estate", ["generate_data.py"])
    # The 32 row export carries planted failures, so exit 1 is correct.
    ok &= step("Validate planted fault export", ["validate.py"], expect=1)
    ok &= step("Data quality report", ["data_quality.py"])
    ok &= step("Reconcile HubSpot against Salesforce", ["reconcile.py"])
    ok &= step("Commercial report", ["commercial_report.py"])
    print("\nAll steps completed." if ok else "\nSome steps failed.")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
