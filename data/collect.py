#!/usr/bin/env python3
"""Poll the TfNSW vehicle-position feed and archive every response, untouched.

This is the raw layer. Nothing here parses, cleans or filters: it writes the
exact bytes the API returned, gzipped, under a timestamped path. Every table
downstream is rebuilt from these files, so a bug in the transform costs a
rerun rather than a week of lost history.

Usage:
    python collect.py                      # buses, every 30s, until Ctrl+C
    python collect.py --mode ferries       # a different feed
    python collect.py --once               # single snapshot, useful for testing
"""

import argparse
import gzip
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

FEEDS = {
    "buses": "https://api.transport.nsw.gov.au/v1/gtfs/vehiclepos/buses",
    "ferries": "https://api.transport.nsw.gov.au/v1/gtfs/vehiclepos/ferries/sydneyferries",
    "lightrail": "https://api.transport.nsw.gov.au/v1/gtfs/vehiclepos/lightrail/cbdandsoutheast",
    "nswtrains": "https://api.transport.nsw.gov.au/v1/gtfs/vehiclepos/nswtrains",
    "sydneytrains": "https://api.transport.nsw.gov.au/v2/gtfs/vehiclepos/sydneytrains",
    "metro": "https://api.transport.nsw.gov.au/v2/gtfs/vehiclepos/metro",
}

RAW_DIR = Path(__file__).resolve().parent / "raw"


def snapshot(mode: str, api_key: str) -> tuple[Path, int]:
    """Fetch once and write the raw bytes. Returns the path and byte count."""
    response = requests.get(
        FEEDS[mode],
        headers={"Authorization": f"apikey {api_key}"},
        timeout=20,
    )
    response.raise_for_status()

    now = datetime.now(timezone.utc)
    directory = RAW_DIR / f"mode={mode}" / f"date={now:%Y-%m-%d}"
    directory.mkdir(parents=True, exist_ok=True)

    path = directory / f"{now:%H%M%S}.pb.gz"
    with gzip.open(path, "wb") as handle:
        handle.write(response.content)

    return path, len(response.content)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", default="buses", choices=sorted(FEEDS))
    parser.add_argument("--interval", type=int, default=30, help="seconds between polls")
    parser.add_argument("--once", action="store_true", help="take one snapshot and exit")
    args = parser.parse_args()

    api_key = os.environ.get("TFNSW_API_KEY")
    if not api_key:
        print("TFNSW_API_KEY is not set. Copy .env.example to .env and add your key.", file=sys.stderr)
        return 1

    print(f"Collecting {args.mode} every {args.interval}s into {RAW_DIR}")
    print("Leave this running. Ctrl+C to stop.\n")

    failures = 0
    while True:
        try:
            path, size = snapshot(args.mode, api_key)
            failures = 0
            print(f"{datetime.now():%H:%M:%S}  {size:>7,} bytes  {path.name}")
        except KeyboardInterrupt:
            print("\nStopped.")
            return 0
        except Exception as error:
            failures += 1
            print(f"{datetime.now():%H:%M:%S}  failed ({failures}): {error}", file=sys.stderr)
            # Back off so a feed outage doesn't turn into a retry storm.
            if failures > 3:
                time.sleep(min(args.interval * failures, 300))

        if args.once:
            return 0

        try:
            time.sleep(args.interval)
        except KeyboardInterrupt:
            print("\nStopped.")
            return 0


if __name__ == "__main__":
    raise SystemExit(main())