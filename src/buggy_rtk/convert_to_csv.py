#!/usr/bin/env python3
"""
convert_to_csv.py — Convert RTKLIB .pos output to clean CSV format.

Reads the position file produced by rnx2rtkp and outputs a CSV matching
the CMU Buggy RTK project's format.

Usage:
    python convert_to_csv.py data/processed/2026-03-18_rolls.pos data/csv/
"""

import argparse
import csv
import math
import sys
from datetime import datetime, timezone
from pathlib import Path


def parse_rtklib_pos(pos_file: str):
    """
    Parse an RTKLIB .pos file into a list of data points.

    RTKLIB .pos format (lat/lon/height):
        GPST               latitude(deg) longitude(deg)  height(m)   Q  ns   sdn(m)   sde(m)   sdu(m)  sdne(m)  sdeu(m)  sdun(m) age(s)  ratio
        2026/03/18 12:00:00.000  40.44240348  -79.94699663   286.257   1  12   0.0042   0.0035   0.0087  ...

    Q values: 1=fix, 2=float, 5=single (no corrections)
    """
    points = []

    with open(pos_file, "r") as f:
        for line in f:
            line = line.strip()

            # Skip header lines (start with %)
            if line.startswith("%") or not line:
                continue

            parts = line.split()
            if len(parts) < 9:
                continue

            try:
                # Parse timestamp (GPST format: YYYY/MM/DD HH:MM:SS.SSS)
                date_str = parts[0]
                time_str = parts[1]
                dt = datetime.strptime(
                    f"{date_str} {time_str}",
                    "%Y/%m/%d %H:%M:%S.%f"
                )
                dt = dt.replace(tzinfo=timezone.utc)

                # Seconds since midnight UTC
                midnight = dt.replace(hour=0, minute=0, second=0, microsecond=0)
                timestamp = (dt - midnight).total_seconds()

                # Position
                lat = float(parts[2])
                lon = float(parts[3])
                alt = float(parts[4])

                # Quality flag
                q = int(parts[5])
                # Map RTKLIB Q to project rtktype:
                #   RTKLIB Q=1 (fix) → rtktype=2 (RTK Fix)
                #   RTKLIB Q=2 (float) → rtktype=1 (RTK Float)
                #   RTKLIB Q=5 (single) → rtktype=0 (no corrections)
                #   Others → rtktype=0
                rtktype_map = {1: 2, 2: 1, 5: 0}
                rtktype = rtktype_map.get(q, 0)

                # Number of satellites
                num_sats = int(parts[6])

                # Standard deviations (horizontal accuracy)
                sdn = float(parts[7])  # north std dev (meters)
                sde = float(parts[8])  # east std dev (meters)
                sdu = float(parts[9])  # up std dev (meters)

                # Horizontal accuracy = sqrt(sdn² + sde²)
                horizontal_accuracy = math.sqrt(sdn ** 2 + sde ** 2)
                vertical_accuracy = sdu

                points.append({
                    "timestamp": round(timestamp, 3),
                    "rtktype": rtktype,
                    "latitude": round(lat, 8),
                    "longitude": round(lon, 8),
                    "altitude": round(alt, 3),
                    "ground_speed": 0.0,  # Computed in next step
                    "horizontal_accuracy": round(horizontal_accuracy, 4),
                    "vertical_accuracy": round(vertical_accuracy, 4),
                    "speed_accuracy": 0.0,  # Not available from RTKLIB
                    "num_sats": num_sats,
                    "datetime": dt,
                })

            except (ValueError, IndexError) as e:
                # Skip malformed lines
                continue

    return points


def compute_speed(points):
    """
    Compute ground speed from consecutive position fixes.

    Uses the haversine formula for distance between consecutive points,
    divided by the time interval. Speed is in miles per hour.
    """
    R = 6371000  # Earth radius in meters
    MPS_TO_MPH = 2.23694

    for i in range(1, len(points)):
        p0 = points[i - 1]
        p1 = points[i]

        dt = p1["timestamp"] - p0["timestamp"]
        if dt <= 0 or dt > 1.0:
            # Skip if time gap is too large (likely a recording break)
            continue

        # Haversine distance
        lat0, lon0 = math.radians(p0["latitude"]), math.radians(p0["longitude"])
        lat1, lon1 = math.radians(p1["latitude"]), math.radians(p1["longitude"])

        dlat = lat1 - lat0
        dlon = lon1 - lon0

        a = (math.sin(dlat / 2) ** 2 +
             math.cos(lat0) * math.cos(lat1) * math.sin(dlon / 2) ** 2)
        c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
        dist = R * c  # meters

        speed_mps = dist / dt
        speed_mph = speed_mps * MPS_TO_MPH

        p1["ground_speed"] = round(speed_mph, 2)

    return points


def write_csv(points, output_path: str):
    """Write points to CSV in the CMU Buggy RTK format."""
    fields = [
        "timestamp", "rtktype", "latitude", "longitude",
        "ground_speed", "altitude", "horizontal_accuracy",
        "vertical_accuracy", "speed_accuracy",
    ]

    with open(output_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(points)


def main():
    parser = argparse.ArgumentParser(
        description="Convert RTKLIB .pos to CSV"
    )
    parser.add_argument("pos_file", help="RTKLIB .pos file")
    parser.add_argument("output_dir", help="Output directory for CSV")
    parser.add_argument(
        "--min-quality", type=int, default=0, choices=[0, 1, 2],
        help="Minimum rtktype to include (0=all, 1=float+fix, 2=fix only)"
    )

    args = parser.parse_args()

    print(f"Reading: {args.pos_file}")
    points = parse_rtklib_pos(args.pos_file)
    print(f"  Parsed {len(points)} data points")

    if not points:
        print("ERROR: No data points found.", file=sys.stderr)
        sys.exit(1)

    # Filter by quality
    if args.min_quality > 0:
        before = len(points)
        points = [p for p in points if p["rtktype"] >= args.min_quality]
        print(f"  Filtered to {len(points)} points "
              f"(removed {before - len(points)} below quality {args.min_quality})")

    # Compute speed
    points = compute_speed(points)

    # Count fix types
    fix_counts = {0: 0, 1: 0, 2: 0}
    for p in points:
        fix_counts[p["rtktype"]] = fix_counts.get(p["rtktype"], 0) + 1
    print(f"  Fix types: {fix_counts[2]} fixed, "
          f"{fix_counts[1]} float, {fix_counts[0]} none")

    # Write CSV
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    stem = Path(args.pos_file).stem
    csv_path = output_dir / f"{stem}.csv"

    write_csv(points, str(csv_path))
    print(f"  Wrote: {csv_path}")


if __name__ == "__main__":
    main()
