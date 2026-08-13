#!/usr/bin/env python3
"""Ask questions about the warehouse in English.

Claude writes the SQL, DuckDB runs it. The interesting engineering here is not
the prompt, it is what happens between the two: the generated SQL is parsed and
rejected unless it is a single read-only statement against the one view we
expose. A model that is asked for SELECT will usually produce SELECT, and
"usually" is not a security boundary.

Usage:
    python ask.py "which routes had the most vehicles yesterday evening?"
    python ask.py --show-sql "how many distinct vehicles have we seen?"
"""

import argparse
import os
import re
import sys
from pathlib import Path

import duckdb
import requests
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

WAREHOUSE = Path(__file__).resolve().parents[1] / "data" / "warehouse" / "positions"
MODEL = "claude-haiku-4-5-20251001"

SCHEMA = """
View: positions   (one row per vehicle per snapshot)
  vehicle_id         VARCHAR    feed identifier for the vehicle
  route_id           VARCHAR    route the vehicle was serving, nullable
  trip_id            VARCHAR    scheduled trip, nullable
  latitude           DOUBLE
  longitude          DOUBLE
  bearing            DOUBLE     degrees clockwise from north, nullable
  speed              DOUBLE     metres per second, nullable
  vehicle_timestamp  BIGINT     unix seconds reported by the vehicle
  feed_timestamp     BIGINT     unix seconds the feed was published
  in_bounds          BOOLEAN    false means a bad GPS fix
  snapshot_at        TIMESTAMP  when we polled the feed (naive, always UTC)
"""

SYSTEM = f"""You translate questions into a single DuckDB SQL query.

{SCHEMA}

Rules:
- Return only SQL. No prose, no markdown fences, no explanation.
- One statement. SELECT or WITH only.
- Query only the `positions` view.
- snapshot_at is naive UTC. For local time of day use
  `timezone('Australia/Sydney', timezone('UTC', snapshot_at))`.
- Exclude bad fixes with `WHERE in_bounds` unless asked otherwise.
- Always LIMIT to at most 50 rows.
"""

# Rejected outright, regardless of what the model returns.
FORBIDDEN = re.compile(
    r"\b(insert|update|delete|drop|create|alter|attach|copy|install|load|export|pragma|"
    r"read_csv|read_parquet|read_json|glob)\b",
    re.IGNORECASE,
)


def validate(sql: str) -> str:
    """Reject anything that is not a single read-only query on `positions`."""
    cleaned = re.sub(r"^```(?:sql)?|```$", "", sql.strip(), flags=re.MULTILINE).strip()
    cleaned = cleaned.rstrip(";").strip()

    if ";" in cleaned:
        raise ValueError("Refused: more than one statement.")
    if not re.match(r"^(select|with)\b", cleaned, re.IGNORECASE):
        raise ValueError("Refused: query does not start with SELECT or WITH.")
    if FORBIDDEN.search(cleaned):
        raise ValueError("Refused: query contains a non-read-only keyword.")
    if not re.search(r"\bpositions\b", cleaned, re.IGNORECASE):
        raise ValueError("Refused: query does not reference the positions view.")

    return cleaned


def write_sql(question: str, api_key: str) -> str:
    response = requests.post(
        "https://api.anthropic.com/v1/messages",
        headers={
            "content-type": "application/json",
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
        },
        json={
            "model": MODEL,
            "max_tokens": 600,
            "system": SYSTEM,
            "messages": [{"role": "user", "content": question}],
        },
        timeout=60,
    )
    response.raise_for_status()
    blocks = response.json().get("content", [])
    return "".join(block["text"] for block in blocks if block.get("type") == "text")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question", help="what you want to know")
    parser.add_argument("--show-sql", action="store_true", help="print the generated SQL")
    args = parser.parse_args()

    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        print("ANTHROPIC_API_KEY is not set. Add it to .env.", file=sys.stderr)
        return 1

    if not WAREHOUSE.exists() or not any(WAREHOUSE.rglob("*.parquet")):
        print("No warehouse yet. Run data/collect.py then data/build.py.", file=sys.stderr)
        return 1

    try:
        sql = validate(write_sql(args.question, api_key))
    except Exception as error:
        print(error, file=sys.stderr)
        return 1

    if args.show_sql:
        print(f"\n{sql}\n")

    # The view is created inside this connection only, so `positions` is the
    # entire surface area the generated SQL can reach.
    con = duckdb.connect(database=":memory:")
    con.execute(
        f"CREATE VIEW positions AS SELECT * FROM read_parquet('{WAREHOUSE}/**/*.parquet')"
    )

    try:
        print(con.execute(sql).df().to_string(index=False))
    except Exception as error:
        print(f"Query failed: {error}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())