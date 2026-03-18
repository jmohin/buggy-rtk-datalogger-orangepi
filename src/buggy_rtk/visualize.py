#!/usr/bin/env python3
"""
visualize.py — Generate interactive HTML visualizations from buggy GPS data.

Creates a standalone HTML file with:
  1. Interactive map showing the buggy's line on the course
  2. Speed profile over time
  3. Acceleration profile over time
  4. Summary statistics

Usage:
    python visualize.py data/csv/2026-03-18_roll_001.csv
    python visualize.py data/csv/2026-03-18_roll_001.csv --output output.html
    python visualize.py data/csv/*.csv  # Compare multiple rolls
"""

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

try:
    import folium
    from folium.plugins import AntPath
    HAS_FOLIUM = True
except ImportError:
    HAS_FOLIUM = False

try:
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots
    import plotly.io as pio
    HAS_PLOTLY = True
except ImportError:
    HAS_PLOTLY = False


def load_roll(path: str) -> pd.DataFrame:
    """Load a roll CSV and compute derived fields."""
    df = pd.read_csv(path)

    # Elapsed time from start
    df["elapsed"] = df["timestamp"] - df["timestamp"].iloc[0]

    # Compute acceleration (mph/s) from speed via finite differences
    if "ground_speed" in df.columns:
        dt = df["timestamp"].diff()
        dv = df["ground_speed"].diff()
        df["acceleration"] = (dv / dt).fillna(0)

        # Smooth acceleration (5-point moving average)
        df["acceleration_smooth"] = (
            df["acceleration"].rolling(window=5, center=True).mean().fillna(0)
        )

    return df


def haversine_distance(lat1, lon1, lat2, lon2):
    """Distance in meters between two GPS coordinates."""
    R = 6371000
    lat1, lon1, lat2, lon2 = map(math.radians, [lat1, lon1, lat2, lon2])
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    a = math.sin(dlat/2)**2 + math.cos(lat1)*math.cos(lat2)*math.sin(dlon/2)**2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1-a))


def compute_stats(df: pd.DataFrame) -> dict:
    """Compute summary statistics for a roll."""
    duration = df["elapsed"].iloc[-1]

    # Total distance
    lats = df["latitude"].values
    lons = df["longitude"].values
    distances = [
        haversine_distance(lats[i], lons[i], lats[i+1], lons[i+1])
        for i in range(len(lats) - 1)
    ]
    total_dist_m = sum(distances)

    # Speed stats (only when moving)
    moving = df[df["ground_speed"] > 2.0]["ground_speed"]

    return {
        "duration_s": round(duration, 1),
        "distance_m": round(total_dist_m, 1),
        "distance_ft": round(total_dist_m * 3.28084, 1),
        "max_speed_mph": round(df["ground_speed"].max(), 1),
        "avg_speed_mph": round(moving.mean(), 1) if len(moving) > 0 else 0,
        "rtk_fix_pct": round((df["rtktype"] == 2).mean() * 100, 1),
        "rtk_float_pct": round((df["rtktype"] == 1).mean() * 100, 1),
        "data_points": len(df),
        "avg_h_accuracy_m": round(df["horizontal_accuracy"].mean(), 4),
    }


def create_map(rolls: dict) -> str:
    """Create a Folium map with roll tracks, return HTML string."""
    if not HAS_FOLIUM:
        return "<p>Install folium for map visualization: pip install folium</p>"

    # Center on CMU buggy course
    center = [40.44167, -79.9428]

    m = folium.Map(
        location=center,
        zoom_start=17,
        tiles="CartoDB positron",
    )

    # Color palette for multiple rolls
    colors = ["#E24B4A", "#1D9E75", "#378ADD", "#D85A30",
              "#534AB7", "#D4537E", "#639922", "#BA7517"]

    for i, (name, df) in enumerate(rolls.items()):
        coords = list(zip(df["latitude"], df["longitude"]))
        color = colors[i % len(colors)]

        # Color-coded track
        folium.PolyLine(
            coords,
            weight=4,
            color=color,
            opacity=0.8,
            tooltip=name,
        ).add_to(m)

        # Start marker
        folium.CircleMarker(
            coords[0],
            radius=6,
            color=color,
            fill=True,
            popup=f"{name} start",
        ).add_to(m)

        # End marker
        folium.CircleMarker(
            coords[-1],
            radius=6,
            color=color,
            fill=True,
            fill_opacity=0.3,
            popup=f"{name} end",
        ).add_to(m)

    return m._repr_html_()


def create_speed_chart(rolls: dict) -> str:
    """Create a Plotly speed + acceleration chart, return HTML string."""
    if not HAS_PLOTLY:
        return "<p>Install plotly for charts: pip install plotly</p>"

    fig = make_subplots(
        rows=2, cols=1,
        shared_xaxes=True,
        subplot_titles=("Speed (mph)", "Acceleration (mph/s)"),
        vertical_spacing=0.12,
    )

    colors = ["#E24B4A", "#1D9E75", "#378ADD", "#D85A30",
              "#534AB7", "#D4537E", "#639922", "#BA7517"]

    for i, (name, df) in enumerate(rolls.items()):
        color = colors[i % len(colors)]

        # Speed trace
        fig.add_trace(
            go.Scatter(
                x=df["elapsed"],
                y=df["ground_speed"],
                name=f"{name} speed",
                line=dict(color=color, width=1.5),
                hovertemplate="%{y:.1f} mph at %{x:.1f}s",
            ),
            row=1, col=1,
        )

        # Acceleration trace (smoothed)
        if "acceleration_smooth" in df.columns:
            fig.add_trace(
                go.Scatter(
                    x=df["elapsed"],
                    y=df["acceleration_smooth"],
                    name=f"{name} accel",
                    line=dict(color=color, width=1, dash="dot"),
                    hovertemplate="%{y:.1f} mph/s at %{x:.1f}s",
                ),
                row=2, col=1,
            )

    fig.update_layout(
        height=500,
        template="plotly_white",
        margin=dict(l=50, r=20, t=40, b=40),
        legend=dict(orientation="h", yanchor="bottom", y=1.02),
    )
    fig.update_xaxes(title_text="Elapsed time (seconds)", row=2, col=1)

    return pio.to_html(fig, full_html=False, include_plotlyjs="cdn")


def generate_html(rolls: dict, output_path: str):
    """Generate a standalone HTML report."""
    map_html = create_map(rolls)
    chart_html = create_speed_chart(rolls)

    # Build stats table
    stats_rows = ""
    for name, df in rolls.items():
        s = compute_stats(df)
        stats_rows += f"""
        <tr>
            <td><strong>{name}</strong></td>
            <td>{s['duration_s']}s</td>
            <td>{s['distance_ft']} ft ({s['distance_m']} m)</td>
            <td>{s['max_speed_mph']} mph</td>
            <td>{s['avg_speed_mph']} mph</td>
            <td>{s['rtk_fix_pct']}%</td>
            <td>{s['avg_h_accuracy_m']} m</td>
            <td>{s['data_points']}</td>
        </tr>"""

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Buggy RTK Analysis</title>
    <style>
        body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
               margin: 0; padding: 20px; background: #fafafa; color: #333; }}
        h1 {{ font-size: 22px; font-weight: 500; margin-bottom: 4px; }}
        .subtitle {{ color: #666; font-size: 14px; margin-bottom: 24px; }}
        .section {{ background: white; border-radius: 8px; padding: 20px;
                    margin-bottom: 20px; box-shadow: 0 1px 3px rgba(0,0,0,0.08); }}
        .section h2 {{ font-size: 16px; font-weight: 500; margin: 0 0 12px; }}
        table {{ border-collapse: collapse; width: 100%; font-size: 13px; }}
        th, td {{ padding: 8px 12px; text-align: left; border-bottom: 1px solid #eee; }}
        th {{ font-weight: 500; color: #555; background: #f8f8f8; }}
        .map-container {{ height: 500px; border-radius: 6px; overflow: hidden; }}
    </style>
</head>
<body>
    <h1>Buggy RTK Analysis</h1>
    <p class="subtitle">{len(rolls)} roll(s) analyzed</p>

    <div class="section">
        <h2>Summary</h2>
        <table>
            <thead>
                <tr>
                    <th>Roll</th><th>Duration</th><th>Distance</th>
                    <th>Max speed</th><th>Avg speed</th>
                    <th>RTK fix</th><th>H. accuracy</th><th>Points</th>
                </tr>
            </thead>
            <tbody>{stats_rows}</tbody>
        </table>
    </div>

    <div class="section">
        <h2>Course map</h2>
        <div class="map-container">{map_html}</div>
    </div>

    <div class="section">
        <h2>Speed and acceleration</h2>
        {chart_html}
    </div>
</body>
</html>"""

    with open(output_path, "w") as f:
        f.write(html)


def main():
    parser = argparse.ArgumentParser(
        description="Generate HTML visualizations from buggy GPS data"
    )
    parser.add_argument(
        "csv_files", nargs="+",
        help="One or more CSV files (individual rolls)"
    )
    parser.add_argument(
        "--output", default=None,
        help="Output HTML file (default: <first_csv_stem>_analysis.html)"
    )

    args = parser.parse_args()

    # Load all rolls
    rolls = {}
    for path in args.csv_files:
        name = Path(path).stem
        print(f"Loading: {path}")
        df = load_roll(path)
        rolls[name] = df

        stats = compute_stats(df)
        print(f"  {stats['data_points']} points, {stats['duration_s']}s, "
              f"max {stats['max_speed_mph']} mph, RTK fix {stats['rtk_fix_pct']}%")

    # Output path
    if args.output:
        output_path = args.output
    else:
        stem = Path(args.csv_files[0]).stem
        output_path = str(Path(args.csv_files[0]).parent / f"{stem}_analysis.html")

    print(f"\nGenerating: {output_path}")
    generate_html(rolls, output_path)
    print("Done. Open in a web browser to view.")


if __name__ == "__main__":
    main()
