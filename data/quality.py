#!/usr/bin/env python3
"""Assert things about the warehouse that should always be true.

Each check returns a row count of violations. Zero means pass. The script exits
non-zero if any check fails, so it works as a scheduled job or a CI step.

Usage:
    python quality.py
"""

import json
import sys
from pathlib import Path

import duckdb

BASE = Path(__file__).resolve().parent
WAREHOUSE = BASE / "warehouse" / "positions"
REPORT = BASE / "quality_report.json"

CHECKS = [
    (
        "no_null_identifiers",
        "Every position must identify its vehicle",
        "SELECT count(*) FROM positions WHERE vehicle_id IS NULL",
    ),
    (
        "coordinates_in_sydney",
        "Positions must fall inside greater Sydney",
        """SELECT count(*) FROM positions
           WHERE latitude NOT BETWEEN -34.3 AND -33.4
              OR longitude NOT BETWEEN 150.3 AND 151.6""",
    ),
    (
        "no_duplicate_readings",
        "A vehicle cannot report twice at the same instant in one snapshot",
        """SELECT count(*) FROM (
             SELECT vehicle_id, vehicle_timestamp, snapshot_at
             FROM positions
             WHERE vehicle_timestamp IS NOT NULL
             GROUP BY 1, 2, 3 HAVING count(*) > 1
           )""",
    ),
    (
        "plausible_speeds",
        "No bus travels faster than 120 km/h",
        "SELECT count(*) FROM positions WHERE speed > 33.3",
    ),
    (
        "vehicle_clock_not_ahead_of_feed",
        "A vehicle timestamp must not be newer than the feed that carried it",
        """SELECT count(*) FROM positions
           WHERE vehicle_timestamp IS NOT NULL AND feed_timestamp IS NOT NULL
             AND vehicle_timestamp > feed_timestamp + 60""",
    ),
    (
        "snapshots_are_populated",
        "A snapshot with almost no vehicles means the feed was degraded",
        """SELECT count(*) FROM (
             SELECT snapshot_at FROM positions
             GROUP BY 1 HAVING count(*) < 10
           )""",
    ),
]


def main() -> int:
    if not WAREHOUSE.exists() or not any(WAREHOUSE.rglob("*.parquet")):
        print(f"No warehouse at {WAREHOUSE}. Run build.py first.")
        return 1

    con = duckdb.connect()
    con.execute(
        f"CREATE VIEW positions AS SELECT * FROM read_parquet('{WAREHOUSE}/**/*.parquet')"
    )

    total = con.execute("SELECT count(*) FROM positions").fetchone()[0]
    results = []
    failures = 0

    print(f"Checking {total:,} rows\n")

    for name, description, sql in CHECKS:
        violations = con.execute(sql).fetchone()[0]
        passed = violations == 0
        failures += 0 if passed else 1
        results.append(
            {"check": name, "description": description, "violations": violations, "passed": passed}
        )
        mark = "PASS" if passed else "FAIL"
        detail = "" if passed else f"  ({violations:,} rows)"
        print(f"  {mark}  {description}{detail}")

    # Freshness is reported rather than asserted: an old warehouse is a fact
    # about when you last collected, not a defect in the data itself.
    gap = con.execute(
        """SELECT date_diff('minute', max(snapshot_at), get_current_timestamp()::TIMESTAMP)
           FROM positions"""
    ).fetchone()[0]

    report = {
        "rows_checked": total,
        "checks_failed": failures,
        "minutes_since_last_snapshot": gap,
        "results": results,
    }
    REPORT.write_text(json.dumps(report, indent=2, default=str))

    print(f"\nLast snapshot was {gap} minutes ago.")
    print(f"{len(CHECKS) - failures}/{len(CHECKS)} checks passed. Report written to {REPORT.name}.")

    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())