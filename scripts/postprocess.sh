#!/usr/bin/env bash
#
# postprocess.sh — Convert raw UBX to RINEX and run RTKLIB PPK processing.
#
# Usage:
#   bash postprocess.sh <rover.ubx> <base.ubx> <output_dir>
#   bash postprocess.sh data/raw/2026-03-18_rolls.ubx data/base/2026-03-18_base.ubx data/processed/
#
# Prerequisites:
#   - convbin and rnx2rtkp installed (from RTKLIB, see README)
#   - Base station coordinates in config/base_station.conf

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
CONFIG_DIR="${PROJECT_DIR}/config"

# --- Arguments ---
if [ $# -lt 3 ]; then
    echo "Usage: $0 <rover.ubx> <base.ubx> <output_dir>"
    echo ""
    echo "  rover.ubx   - Raw UBX file from the buggy receiver"
    echo "  base.ubx    - Raw UBX file from the base station"
    echo "  output_dir  - Directory for processed output"
    exit 1
fi

ROVER_UBX="$1"
BASE_UBX="$2"
OUTPUT_DIR="$3"

# Validate inputs
if [ ! -f "$ROVER_UBX" ]; then
    echo "ERROR: Rover file not found: $ROVER_UBX"
    exit 1
fi
if [ ! -f "$BASE_UBX" ]; then
    echo "ERROR: Base file not found: $BASE_UBX"
    exit 1
fi

# Check for required tools
for tool in convbin rnx2rtkp; do
    if ! command -v "$tool" &>/dev/null; then
        echo "ERROR: $tool not found. Install RTKLIB (see README)."
        exit 1
    fi
done

# Create output directory
mkdir -p "$OUTPUT_DIR"

# Derive filenames
BASENAME=$(basename "$ROVER_UBX" .ubx)
ROVER_OBS="${OUTPUT_DIR}/${BASENAME}_rover.obs"
ROVER_NAV="${OUTPUT_DIR}/${BASENAME}_rover.nav"
BASE_OBS="${OUTPUT_DIR}/${BASENAME}_base.obs"
BASE_NAV="${OUTPUT_DIR}/${BASENAME}_base.nav"
POS_FILE="${OUTPUT_DIR}/${BASENAME}.pos"

echo "=== Buggy RTK Post-Processing Pipeline ==="
echo ""
echo "  Rover: $ROVER_UBX"
echo "  Base:  $BASE_UBX"
echo "  Output: $OUTPUT_DIR"
echo ""

# --- Step 1: Convert UBX to RINEX ---
echo "[1/3] Converting rover UBX → RINEX..."
convbin -r ubx -o "$ROVER_OBS" -n "$ROVER_NAV" "$ROVER_UBX"
echo "  → ${ROVER_OBS} ($(du -h "$ROVER_OBS" | cut -f1))"

echo "[2/3] Converting base UBX → RINEX..."
convbin -r ubx -o "$BASE_OBS" -n "$BASE_NAV" "$BASE_UBX"
echo "  → ${BASE_OBS} ($(du -h "$BASE_OBS" | cut -f1))"

# --- Step 2: Run RTKLIB kinematic PPK ---
echo "[3/3] Running RTKLIB kinematic PPK..."

# Use project config if it exists, otherwise use defaults
RTKLIB_CONF="${CONFIG_DIR}/rtklib_ppk.conf"
if [ -f "$RTKLIB_CONF" ]; then
    echo "  Using config: $RTKLIB_CONF"
    rnx2rtkp -k "$RTKLIB_CONF" \
        -o "$POS_FILE" \
        "$ROVER_OBS" "$BASE_OBS" "$ROVER_NAV" "$BASE_NAV"
else
    echo "  Using default settings (kinematic, L1+L2, fix-and-hold)"
    # Default settings optimized for short-baseline buggy RTK:
    #   -p 2     = kinematic mode
    #   -m 15    = elevation mask 15°
    #   -f 2     = dual frequency (L1+L2)
    #   -h       = fix-and-hold ambiguity resolution
    #   -t       = output time in GPST
    #   -e       = output lat/lon/height
    #   -d 8     = 8 decimal places
    rnx2rtkp \
        -p 2 \
        -m 15 \
        -f 2 \
        -t \
        -e \
        -d 8 \
        -o "$POS_FILE" \
        "$ROVER_OBS" "$BASE_OBS" "$ROVER_NAV" "$BASE_NAV"
fi

# Check output
if [ -f "$POS_FILE" ]; then
    LINES=$(grep -c "^[0-9]" "$POS_FILE" 2>/dev/null || echo "0")
    echo ""
    echo "=== Done ==="
    echo "  Position file: $POS_FILE"
    echo "  Data points:   $LINES"
    echo ""
    echo "Next step:"
    echo "  python scripts/convert_to_csv.py $POS_FILE data/csv/"
else
    echo ""
    echo "ERROR: No output produced. Check input files and RTKLIB configuration."
    exit 1
fi
