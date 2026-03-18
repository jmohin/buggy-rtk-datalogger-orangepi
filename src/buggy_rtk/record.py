#!/usr/bin/env python3
"""
record.py — Record raw UBX data from ZED-F9P for RTK post-processing.

Logs all UBX messages (raw observations, navigation, satellite info) to a
timestamped .ubx file. Optionally connects to an NTRIP server and feeds
RTCM corrections to the receiver for real-time RTK.

Usage:
    # Basic recording (post-process later)
    python record.py --port /dev/ttyACM0 --output data/raw/

    # Recording with real-time NTRIP corrections
    python record.py --port /dev/ttyACM0 --output data/raw/ \
        --ntrip-host rtk2go.com --ntrip-port 2101 \
        --ntrip-mount BUGGYGPS --ntrip-user user --ntrip-pass pass

    # Quick test (print parsed messages, don't save)
    python record.py --port /dev/ttyACM0 --test
"""

import argparse
import os
import signal
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from serial import Serial
from pyubx2 import UBXReader, UBXMessage, NMEA_PROTOCOL, UBX_PROTOCOL, RTCM3_PROTOCOL

# Optional NTRIP client
try:
    from pygnssutils import GNSSNTRIPClient
    HAS_NTRIP = True
except ImportError:
    HAS_NTRIP = False


class RTKRecorder:
    """Records raw UBX data from a ZED-F9P receiver."""

    def __init__(self, port: str, baud: int, output_dir: str,
                 ntrip_config: dict = None, test_mode: bool = False):
        self.port = port
        self.baud = baud
        self.output_dir = Path(output_dir)
        self.ntrip_config = ntrip_config
        self.test_mode = test_mode

        self.running = False
        self.serial = None
        self.ubx_file = None
        self.ntrip_client = None

        # Statistics
        self.msg_count = 0
        self.bytes_written = 0
        self.last_fix = None
        self.rtk_type = 0
        self.start_time = None

    def start(self):
        """Start recording."""
        self.running = True
        self.start_time = time.time()

        # Open serial port
        print(f"Opening {self.port} at {self.baud} baud...")
        self.serial = Serial(self.port, self.baud, timeout=2)
        time.sleep(1)

        # Open output file
        if not self.test_mode:
            self.output_dir.mkdir(parents=True, exist_ok=True)
            timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H%M%S")
            filename = self.output_dir / f"{timestamp}_rover.ubx"
            self.ubx_file = open(filename, "wb")
            print(f"Recording to: {filename}")

        # Start NTRIP client if configured
        if self.ntrip_config and HAS_NTRIP:
            self._start_ntrip()

        # Main recording loop
        print("Recording... Press Ctrl+C to stop.\n")
        self._record_loop()

    def _start_ntrip(self):
        """Start NTRIP client in a background thread."""
        cfg = self.ntrip_config
        print(f"Connecting to NTRIP: {cfg['host']}:{cfg['port']}/{cfg['mount']}...")

        self.ntrip_client = GNSSNTRIPClient()

        # The NTRIP client will write RTCM data to the serial port
        ntrip_thread = threading.Thread(
            target=self.ntrip_client.run,
            kwargs={
                "server": cfg["host"],
                "port": cfg["port"],
                "mountpoint": cfg["mount"],
                "user": cfg.get("user", ""),
                "password": cfg.get("pass", ""),
                "output": self.serial,  # Feed corrections to receiver
                "ggainterval": 10,  # Send GGA every 10 seconds
            },
            daemon=True,
        )
        ntrip_thread.start()
        print("NTRIP client started.")

    def _record_loop(self):
        """Main loop: read from serial, write raw bytes, print status."""
        ubr = UBXReader(
            self.serial,
            protfilter=UBX_PROTOCOL | NMEA_PROTOCOL | RTCM3_PROTOCOL,
        )

        status_interval = time.time()

        while self.running:
            try:
                raw, parsed = ubr.read()

                if raw is None:
                    continue

                self.msg_count += 1

                # Write raw bytes to file (all protocols, for maximum data)
                if self.ubx_file:
                    self.ubx_file.write(raw)
                    self.bytes_written += len(raw)

                # Extract position info from NAV-PVT for status display
                if parsed and hasattr(parsed, "identity"):
                    if parsed.identity == "NAV-PVT":
                        self._update_status(parsed)

                # Test mode: print every message
                if self.test_mode and parsed:
                    print(f"  {parsed.identity}: {parsed}")

                # Periodic status update
                now = time.time()
                if now - status_interval >= 2.0:
                    self._print_status()
                    status_interval = now

            except Exception as e:
                if self.running:
                    print(f"\nRead error: {e}", file=sys.stderr)
                    time.sleep(0.1)

    def _update_status(self, pvt):
        """Extract position and RTK status from NAV-PVT message."""
        try:
            self.last_fix = {
                "lat": pvt.lat / 1e7 if hasattr(pvt, "lat") else None,
                "lon": pvt.lon / 1e7 if hasattr(pvt, "lon") else None,
                "alt": pvt.hMSL / 1000.0 if hasattr(pvt, "hMSL") else None,
                "hacc": pvt.hAcc / 1000.0 if hasattr(pvt, "hAcc") else None,
                "numSV": getattr(pvt, "numSV", 0),
                "fixType": getattr(pvt, "fixType", 0),
            }
            # carrSoln: 0=none, 1=float, 2=fixed
            flags = getattr(pvt, "flags", 0)
            if isinstance(flags, int):
                self.rtk_type = (flags >> 6) & 0x03
            else:
                self.rtk_type = 0
        except Exception:
            pass

    def _print_status(self):
        """Print a one-line status update."""
        elapsed = time.time() - self.start_time
        rate = self.msg_count / elapsed if elapsed > 0 else 0

        rtk_labels = {0: "None", 1: "Float", 2: "FIXED"}
        rtk_str = rtk_labels.get(self.rtk_type, "?")

        if self.last_fix and self.last_fix.get("lat"):
            fix = self.last_fix
            pos = f"{fix['lat']:.7f}, {fix['lon']:.7f}"
            acc = f"±{fix['hacc']:.3f}m" if fix.get("hacc") else "?"
            sats = fix.get("numSV", "?")
        else:
            pos = "no fix"
            acc = "?"
            sats = "?"

        size_mb = self.bytes_written / (1024 * 1024)

        print(
            f"\r  [{elapsed:6.0f}s] "
            f"RTK:{rtk_str:>5s} | "
            f"{pos} {acc} | "
            f"SVs:{sats} | "
            f"{rate:.1f} msg/s | "
            f"{size_mb:.1f} MB written",
            end="", flush=True,
        )

    def stop(self):
        """Stop recording and clean up."""
        self.running = False
        print("\n\nStopping...")

        if self.ntrip_client:
            try:
                self.ntrip_client.stop()
            except Exception:
                pass

        if self.ubx_file:
            self.ubx_file.close()
            print(f"  Wrote {self.bytes_written:,} bytes "
                  f"({self.msg_count:,} messages)")

        if self.serial and self.serial.is_open:
            self.serial.close()

        print("  Done.")


def main():
    parser = argparse.ArgumentParser(
        description="Record raw UBX data from ZED-F9P"
    )
    parser.add_argument(
        "--port", required=True,
        help="Serial port (e.g. /dev/ttyACM0)"
    )
    parser.add_argument(
        "--baud", type=int, default=460800,
        help="Baud rate (default: 460800, set by configure_rover.py)"
    )
    parser.add_argument(
        "--output", default="data/raw/",
        help="Output directory for .ubx files"
    )
    parser.add_argument(
        "--test", action="store_true",
        help="Test mode: print messages, don't save to file"
    )

    # NTRIP options
    ntrip = parser.add_argument_group("NTRIP corrections (optional)")
    ntrip.add_argument("--ntrip-host", help="NTRIP server hostname")
    ntrip.add_argument("--ntrip-port", type=int, default=2101)
    ntrip.add_argument("--ntrip-mount", help="NTRIP mountpoint")
    ntrip.add_argument("--ntrip-user", default="")
    ntrip.add_argument("--ntrip-pass", default="")

    args = parser.parse_args()

    # Build NTRIP config if provided
    ntrip_config = None
    if args.ntrip_host and args.ntrip_mount:
        if not HAS_NTRIP:
            print("ERROR: pygnssutils not installed. "
                  "Install with: pip install pygnssutils", file=sys.stderr)
            sys.exit(1)
        ntrip_config = {
            "host": args.ntrip_host,
            "port": args.ntrip_port,
            "mount": args.ntrip_mount,
            "user": args.ntrip_user,
            "pass": args.ntrip_pass,
        }

    recorder = RTKRecorder(
        port=args.port,
        baud=args.baud,
        output_dir=args.output,
        ntrip_config=ntrip_config,
        test_mode=args.test,
    )

    # Handle Ctrl+C gracefully
    def signal_handler(sig, frame):
        recorder.stop()
        sys.exit(0)

    signal.signal(signal.SIGINT, signal_handler)

    try:
        recorder.start()
    except KeyboardInterrupt:
        recorder.stop()


if __name__ == "__main__":
    main()
