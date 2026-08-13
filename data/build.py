#!/usr/bin/env python3
"""Rebuild the warehouse from the raw layer.

Reads every raw snapshot, decodes the protobuf, and writes one Parquet file per
snapshot into a partitioned warehouse directory.

The important property is idempotency: a snapshot that has already been built is
skipped, so running this twice produces exactly the same warehouse as running it
once. That is what makes it safe to schedule, and safe to interrupt.

Usage:
    python build.py              # build anything new
    python build.py --rebuild    # discard the warehouse and rebuild from raw
"""

import argparse
import gzip
import shutil
from datetime import datetime
from pathlib import Path

import duckdb
import pandas as pd
from google.transit import gtfs_realtime_pb2

BASE = Path(__file__).resolve().parent
RAW_DIR = BASE / "raw"
WAREHOUSE = BASE / "warehouse" / "positions"

# Greater Sydney. Anything outside is a bad GPS fix, not a real vehicle.
BOUNDS = {"min_lat": -34.3, "max_lat": -33.4, "min_lon": 150.3, "max_lon": 151.6}


def decode(path: Path) -> pd.DataFrame:
    """Turn one raw snapshot into a dataframe of vehicle positions."""
    feed = gtfs_realtime_pb2.FeedMessage()
    with gzip.open(path, "rb") as handle:
        feed.ParseFromString(handle.read())

    feed_timestamp = feed.header.timestamp or None
    rows = []

    for entity in feed.entity:
        if not entity.HasField("vehicle"):
            continue
        vehicle = entity.vehicle
        if not vehicle.HasField("position"):
            continue

        rows.append(
            {
                "vehicle_id": entity.id,
                "route_id": vehicle.trip.route_id or None,
                "trip_id": vehicle.trip.trip_id or None,
                "latitude": vehicle.position.latitude,
                "longitude": vehicle.position.longitude,
                "bearing": vehicle.position.bearing or None,
                "speed": vehicle.position.speed or None,
                "vehicle_timestamp": vehicle.timestamp or None,
                "feed_timestamp": feed_timestamp,
            }
        )

    frame = pd.DataFrame(rows)
    if frame.empty:
        return frame

    # Two vehicles can report the same position twice in one snapshot. Keep one.
    frame = frame.drop_duplicates(subset=["vehicle_id", "vehicle_timestamp"])

    frame["in_bounds"] = (
        frame["latitude"].between(BOUNDS["min_lat"], BOUNDS["max_lat"])
        & frame["longitude"].between(BOUNDS["min_lon"], BOUNDS["max_lon"])
    )
    return frame


def build(rebuild: bool = False) -> None:
    if rebuild and WAREHOUSE.exists():
        shutil.rmtree(WAREHOUSE)
        print("Warehouse cleared.")

    snapshots = sorted(RAW_DIR.rglob("*.pb.gz"))
    if not snapshots:
        print(f"No snapshots in {RAW_DIR}. Run collect.py first.")
        return

    built = skipped = failed = 0
    total_rows = 0

    for snapshot in snapshots:
        # raw/mode=buses/date=2026-08-12/143000.pb.gz
        mode_part = snapshot.parent.parent.name
        date_part = snapshot.parent.name
        target_dir = WAREHOUSE / mode_part / date_part
        target = target_dir / snapshot.name.replace(".pb.gz", ".parquet")

        if target.exists():
            skipped += 1
            continue

        try:
            frame = decode(snapshot)
        except Exception as error:
            failed += 1
            print(f"  could not decode {snapshot.name}: {error}")
            continue

        if frame.empty:
            skipped += 1
            continue

        # Stored naive and always UTC. Converting to Sydney time is a
        # presentation concern, and mixing tz-aware types into Parquet drags in
        # dependencies the pipeline does not need.
        frame["snapshot_at"] = datetime.strptime(
            f"{date_part.removeprefix('date=')} {snapshot.stem.removesuffix('.pb')}",
            "%Y-%m-%d %H%M%S",
        )

        target_dir.mkdir(parents=True, exist_ok=True)
        frame.to_parquet(target, index=False)
        built += 1
        total_rows += len(frame)

    print(f"\nBuilt {built} new snapshots ({total_rows:,} rows), skipped {skipped}, failed {failed}.")

    if built or skipped:
        con = duckdb.connect()
        summary = con.execute(
            f"""
            SELECT
                count(*)                       AS position_rows,
                count(DISTINCT vehicle_id)     AS vehicles,
                count(DISTINCT route_id)       AS routes,
                min(snapshot_at)               AS first_snapshot,
                max(snapshot_at)               AS last_snapshot
            FROM read_parquet('{WAREHOUSE}/**/*.parquet')
            """
        ).fetchone()
        print(
            f"Warehouse now holds {summary[0]:,} positions, "
            f"{summary[1]:,} vehicles, {summary[2]:,} routes\n"
            f"covering {summary[3]} to {summary[4]}."
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rebuild", action="store_true", help="rebuild from scratch")
    build(**vars(parser.parse_args()))