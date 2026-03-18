#!/usr/bin/env python3
"""
split_rolls.py — Split a continuous GPS recording into individual buggy rolls.

Detects individual rolls by finding gaps in time or periods where the buggy
is stationary (speed near zero), then writes each roll to a separate CSV file.

Usage:
    python split_rolls.py data/csv/2026-03-18_rolls.csv
    python split_rolls.py data/csv/2026-03-18_rolls.csv --min-speed 2.0 --min-duration 30
"""

import argparse
import csv
import sys
from pathlib import Path

import pandas as pd
import numpy as np


def load_csv(path: str) -> pd.DataFrame:
    """Load a buggy RTK CSV file."""
    df = pd.read_csv(path)
    required = {"timestamp", "latitude", "longitude", "ground_speed"}
    missing = required - set(df.columns)
    if missing:
        print(f"ERROR: Missing columns: {missing}", file=sys.stderr)
        sys.exit(1)
    return df


def detect_rolls(df: pd.DataFrame, min_speed_mph: float = 2.0,
                 min_duration_s: float = 30.0,
                 gap_threshold_s: float = 5.0) -> list:
    """
    Detect individual rolls in the data.

    A "roll" is a continuous period where:
    - The buggy is moving above min_speed_mph
    - The period lasts at least min_duration_s seconds
    - There are no time gaps larger than gap_threshold_s

    Returns a list of (start_idx, end_idx) tuples.
    """
    # Boolean mask: buggy is moving
    moving = df["ground_speed"] >= min_speed_mph

    # Find transitions
    rolls = []
    in_roll = False
    roll_start = 0

    for i in range(len(df)):
        if moving.iloc[i] and not in_roll:
            # Start of potential roll
            in_roll = True
            roll_start = i
        elif not moving.iloc[i] and in_roll:
            # End of potential roll
            in_roll = False
            duration = df["timestamp"].iloc[i - 1] - df["timestamp"].iloc[roll_start]
            if duration >= min_duration_s:
                rolls.append((roll_start, i - 1))
        elif in_roll and i > 0:
            # Check for time gaps within a roll
            dt = df["timestamp"].iloc[i] - df["timestamp"].iloc[i - 1]
            if dt > gap_threshold_s:
                # Gap detected — end current roll, potentially start new one
                duration = df["timestamp"].iloc[i - 1] - df["timestamp"].iloc[roll_start]
                if duration >= min_duration_s:
                    rolls.append((roll_start, i - 1))
                in_roll = False

    # Handle roll that extends to end of data
    if in_roll:
        duration = df["timestamp"].iloc[-1] - df["timestamp"].iloc[roll_start]
        if duration >= min_duration_s:
            rolls.append((roll_start, len(df) - 1))

    return rolls


def add_context(df: pd.DataFrame, start: int, end: int,
                context_s: float = 3.0) -> tuple:
    """
    Expand roll boundaries to include a few seconds of context
    before and after (useful for seeing the push start and slowdown).
    """
    t_start = df["timestamp"].iloc[start] - context_s
    t_end = df["timestamp"].iloc[end] + context_s

    new_start = df["timestamp"].searchsorted(t_start)
    new_end = df["timestamp"].searchsorted(t_end, side="right") - 1

    return int(max(0, new_start)), int(min(len(df) - 1, new_end))


def main():
    parser = argparse.ArgumentParser(
        description="Split continuous GPS recording into individual rolls"
    )
    parser.add_argument("csv_file", help="Input CSV file")
    parser.add_argument(
        "--min-speed", type=float, default=2.0,
        help="Minimum speed (mph) to count as moving (default: 2.0)"
    )
    parser.add_argument(
        "--min-duration", type=float, default=30.0,
        help="Minimum roll duration in seconds (default: 30)"
    )
    parser.add_argument(
        "--gap-threshold", type=float, default=5.0,
        help="Max time gap before splitting a roll (seconds, default: 5.0)"
    )
    parser.add_argument(
        "--context", type=float, default=3.0,
        help="Seconds of context to include before/after each roll (default: 3.0)"
    )
    parser.add_argument(
        "--output-dir",
        help="Output directory (default: same directory as input)"
    )

    args = parser.parse_args()

    csv_path = Path(args.csv_file)
    output_dir = Path(args.output_dir) if args.output_dir else csv_path.parent
    output_dir.mkdir(parents=True, exist_ok=True)

    print(f"Loading: {csv_path}")
    df = load_csv(str(csv_path))
    print(f"  {len(df)} data points, "
          f"{df['timestamp'].iloc[-1] - df['timestamp'].iloc[0]:.0f}s total")

    # Detect rolls
    rolls = detect_rolls(
        df,
        min_speed_mph=args.min_speed,
        min_duration_s=args.min_duration,
        gap_threshold_s=args.gap_threshold,
    )

    if not rolls:
        print("  No rolls detected. Try lowering --min-speed or --min-duration.")
        return

    print(f"  Detected {len(rolls)} roll(s):")

    stem = csv_path.stem

    for i, (start, end) in enumerate(rolls, 1):
        # Add context
        ctx_start, ctx_end = add_context(df, start, end, args.context)

        roll_df = df.iloc[ctx_start:ctx_end + 1]
        duration = roll_df["timestamp"].iloc[-1] - roll_df["timestamp"].iloc[0]
        max_speed = roll_df["ground_speed"].max()
        avg_speed = roll_df.loc[
            roll_df["ground_speed"] >= args.min_speed, "ground_speed"
        ].mean()

        # Count RTK fix quality
        fix_pct = (roll_df["rtktype"] == 2).mean() * 100

        out_path = output_dir / f"{stem}_roll_{i:03d}.csv"
        roll_df.to_csv(out_path, index=False)

        print(f"    Roll {i}: {duration:.1f}s, "
              f"max {max_speed:.1f} mph, avg {avg_speed:.1f} mph, "
              f"RTK fix {fix_pct:.0f}% → {out_path.name}")


if __name__ == "__main__":
    main()
