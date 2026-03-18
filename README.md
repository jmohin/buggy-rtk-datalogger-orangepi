# Buggy RTK Data Logger — Orange Pi 3B Edition

A portable RTK-GPS data logging system for CMU Buggy vehicles, built on the
Orange Pi 3B single-board computer and the u-blox ZED-F9P GNSS receiver.

Captures centimeter-accurate positional data during rolls, which can be
post-processed to derive line analysis, velocity/acceleration profiles, and
pusher performance metrics.

## Hardware

| Component | Recommended | Notes |
|-----------|-------------|-------|
| SBC | Orange Pi 3B (4GB+ RAM) | Debian 12 or Ubuntu 22.04 |
| GNSS receiver | Waveshare ZED-F9P GPS-RTK HAT | Plugs into 40-pin GPIO; includes antenna |
| Alt. receiver | SparkFun GPS-RTK-SMA (ZED-F9P) | USB-C connection; needs separate antenna |
| Antenna | L1/L2 multi-band active, SMA | Only needed with SparkFun board |
| Ground plane | ~4×4" aluminum plate | Buggy shell may serve as additional plane |
| Storage | MicroSD 32-64GB (U3) | For raw UBX + processed data |
| Power | USB-C power bank, 10-20Ah | 5V/3A; gives 2-4 hours runtime |

### Connection options

**Waveshare HAT (UART):**
- Attach HAT to 40-pin header
- DIP switch 1: set to UART mode
- Device appears at `/dev/ttyS0` (or check `dmesg`)

**SparkFun board (USB):**
- Connect via USB-C cable to Orange Pi USB 3.0 port
- Device appears at `/dev/ttyACM0` (or `/dev/ttyUSB0`)

## Installation

Managed with [uv](https://docs.astral.sh/uv/).

```bash
# 1. Install uv (if not already installed)
curl -LsSf https://astral.sh/uv/install.sh | sh

# 2. System dependencies
sudo apt update && sudo apt install -y \
    git build-essential gfortran libgfortran5

# 3. Build RTKLIB demo5 from source (ARM64)
git clone https://github.com/rtklibexplorer/RTKLIB.git ~/RTKLIB
cd ~/RTKLIB/app/consapp
make -C rnx2rtkp/gcc
make -C convbin/gcc
sudo cp rnx2rtkp/gcc/rnx2rtkp /usr/local/bin/
sudo cp convbin/gcc/convbin /usr/local/bin/

# 4. Install the project
cd ~/buggy-rtk-logger
uv sync

# 5. Serial port access
sudo usermod -aG dialout $USER
# Log out and back in for group change to take effect
```

To include optional dependencies:

```bash
uv sync --extra gui            # PyGPSClient GNSS monitor
uv sync --extra rtklib-python  # Python RTKLIB bindings
uv sync --extra dev            # ruff + pytest
```

## Usage

All Python commands below use `uv run`, which automatically activates the
project's virtual environment. You can also activate it manually with
`source .venv/bin/activate` and then run the entry-point commands directly.

### Step 1: Configure the ZED-F9P receiver (first time only)

```bash
uv run buggy-configure --port /dev/ttyACM0
```

This enables 10Hz raw satellite observation output (UBX-RXM-RAWX, UBX-RXM-SFRBX)
and saves the configuration to the receiver's flash memory.

### Step 2: Record data during rolls

```bash
uv run buggy-record --port /dev/ttyACM0 --output data/raw/
```

Press Ctrl+C to stop recording. Each session produces a timestamped `.ubx` file.

Optional: record with real-time NTRIP corrections for a live RTK fix:
```bash
uv run buggy-record --port /dev/ttyACM0 --output data/raw/ \
    --ntrip-host <host> --ntrip-port 2101 \
    --ntrip-user <user> --ntrip-pass <pass> \
    --ntrip-mount <mountpoint>
```

### Step 3: Post-process for centimeter accuracy

```bash
# Download or copy base station data for the same time window
# (24-hour UBX files from the Hamerschlag base station)

bash scripts/postprocess.sh \
    data/raw/2026-03-18_rolls.ubx \
    data/base/2026-03-18_base.ubx \
    data/processed/
```

This runs: UBX → RINEX conversion → RTKLIB kinematic PPK → position file.

### Step 4: Convert to CSV and split rolls

```bash
uv run buggy-convert \
    data/processed/2026-03-18_rolls.pos \
    data/csv/

uv run buggy-split data/csv/2026-03-18_rolls.csv
```

### Step 5: Visualize

```bash
uv run buggy-visualize data/csv/2026-03-18_roll_001.csv
# Generates an HTML file with interactive map + velocity/acceleration plots
```

## CSV output format

| Field | Description |
|-------|-------------|
| `timestamp` | Seconds since midnight UTC (≥3 decimal places) |
| `rtktype` | 0 = no corrections, 1 = RTK float, 2 = RTK fix |
| `latitude` | Decimal degrees |
| `longitude` | Decimal degrees |
| `altitude` | Meters above sea level |
| `ground_speed` | Miles per hour |
| `horizontal_accuracy` | Estimated error in lat/lon (meters) |
| `vertical_accuracy` | Estimated error in altitude (meters) |
| `speed_accuracy` | Estimated error in speed (mph) |

This matches the format defined in the CMU Buggy RTK project documentation.

## Project structure

```
buggy-rtk-logger/
├── src/buggy_rtk/
│   ├── __init__.py
│   ├── configure_rover.py   # One-time ZED-F9P setup
│   ├── record.py            # Raw UBX data recording
│   ├── convert_to_csv.py    # RTKLIB .pos → clean CSV
│   ├── split_rolls.py       # Segment recording into individual rolls
│   └── visualize.py         # Generate HTML maps + plots
├── scripts/
│   └── postprocess.sh       # UBX → RINEX → RTKLIB PPK pipeline
├── config/
│   ├── rtklib_ppk.conf      # RTKLIB postprocessing settings
│   └── base_station.conf    # Base station coordinates
├── data/
│   ├── raw/                 # Raw .ubx files from rover
│   ├── base/                # Base station data
│   ├── processed/           # RTKLIB .pos output
│   └── csv/                 # Final CSV files per roll
└── pyproject.toml
```

## Base station

The CMU buggy RTK project operates a base station on the Hamerschlag Hall
smokestack with a survey-grade antenna and ZED-F9P receiver. The surveyed
coordinates are approximately (40.442403483, -79.946996633, 286.257).

For postprocessing, you need the base station's raw observation data for the
same time window as your rover recording. Check with the Robotics Club for
current access to the base station data archives.

## Acknowledgments

Built on the foundation of the CMU Buggy RTK project by Anish Singhani and
the CMU Robotics Club. See:
- https://github.com/CMUBuggy/buggyrtk
- https://github.com/CMU-Robotics-Club/rtk-datalogger
