#!/usr/bin/env python3
"""
configure_rover.py — One-time ZED-F9P configuration for RTK data logging.

Enables raw satellite observations at 10Hz for post-processing, and optionally
enables NMEA output for real-time monitoring. Saves config to receiver flash.

Usage:
    python configure_rover.py --port /dev/ttyACM0
    python configure_rover.py --port /dev/ttyUSB0 --baud 38400
"""

import argparse
import sys
import time
from serial import Serial
from pyubx2 import UBXMessage, UBXReader, SET, POLL

# Configuration key-value pairs for the ZED-F9P
# Reference: u-blox ZED-F9P Interface Description (UBX-18010854)
ROVER_CONFIG = {
    # Navigation rate: 10Hz (100ms measurement period)
    "CFG_RATE_MEAS": 100,
    "CFG_RATE_NAV": 1,

    # Enable raw observation messages on USB (for recording)
    "CFG_MSGOUT_UBX_RXM_RAWX_USB": 1,     # Raw satellite measurements
    "CFG_MSGOUT_UBX_RXM_SFRBX_USB": 1,    # Subframe data (ephemeris)
    "CFG_MSGOUT_UBX_NAV_PVT_USB": 1,      # Position/velocity/time (sanity check)
    "CFG_MSGOUT_UBX_NAV_SAT_USB": 5,      # Satellite info (every 5th epoch)
    "CFG_MSGOUT_UBX_NAV_STATUS_USB": 5,   # Receiver status

    # Enable same on UART1 (if using GPIO connection)
    "CFG_MSGOUT_UBX_RXM_RAWX_UART1": 1,
    "CFG_MSGOUT_UBX_RXM_SFRBX_UART1": 1,
    "CFG_MSGOUT_UBX_NAV_PVT_UART1": 1,

    # UART1 baud rate (needs to be high enough for 10Hz raw data)
    "CFG_UART1_BAUDRATE": 460800,

    # Enable RTCM input on UART2 (for receiving corrections)
    "CFG_UART2INPROT_RTCM3X": 1,
    "CFG_UART2_BAUDRATE": 115200,

    # Enable UBX + NMEA + RTCM protocols on USB
    "CFG_USBINPROT_UBX": 1,
    "CFG_USBINPROT_NMEA": 1,
    "CFG_USBINPROT_RTCM3X": 1,
    "CFG_USBOUTPROT_UBX": 1,
    "CFG_USBOUTPROT_NMEA": 1,

    # Dynamic model: automotive (appropriate for buggy speeds)
    "CFG_NAVSPG_DYNMODEL": 4,

    # Use all available GNSS constellations
    "CFG_SIGNAL_GPS_ENA": 1,
    "CFG_SIGNAL_GLO_ENA": 1,
    "CFG_SIGNAL_GAL_ENA": 1,
    "CFG_SIGNAL_BDS_ENA": 1,

    # Enable both L1 and L2 bands
    "CFG_SIGNAL_GPS_L1CA_ENA": 1,
    "CFG_SIGNAL_GPS_L2C_ENA": 1,
    "CFG_SIGNAL_GLO_L1OF_ENA": 1,
    "CFG_SIGNAL_GLO_L2OF_ENA": 1,
    "CFG_SIGNAL_GAL_E1_ENA": 1,
    "CFG_SIGNAL_GAL_E5B_ENA": 1,
    "CFG_SIGNAL_BDS_B1_ENA": 1,
    "CFG_SIGNAL_BDS_B2_ENA": 1,
}


def send_config(port: str, baud: int, save: bool = True):
    """Send configuration to ZED-F9P and optionally save to flash."""

    print(f"Opening {port} at {baud} baud...")
    ser = Serial(port, baud, timeout=3)
    time.sleep(1)  # Wait for receiver to be ready

    # Send configuration in batches (max ~64 key-value pairs per message)
    items = list(ROVER_CONFIG.items())
    batch_size = 32

    for i in range(0, len(items), batch_size):
        batch = dict(items[i : i + batch_size])
        print(f"  Sending config batch {i // batch_size + 1} "
              f"({len(batch)} keys)...")

        layers = 1  # RAM only first
        transaction = 0

        msg = UBXMessage.config_set(layers, transaction, batch)
        ser.write(msg.serialize())
        time.sleep(0.5)

    # Poll back a key to verify communication
    print("  Verifying communication...")
    poll = UBXMessage(
        "CFG", "CFG-VALGET", SET,
        layers=0,  # RAM
        position=0,
        keys=["CFG_RATE_MEAS"],
    )
    ser.write(poll.serialize())
    time.sleep(1)

    # Read response
    ubr = UBXReader(ser, protfilter=2)  # UBX only
    try:
        for _ in range(20):
            raw, parsed = ubr.read()
            if parsed is not None:
                if hasattr(parsed, "identity") and "VALGET" in parsed.identity:
                    print(f"  Receiver responded: {parsed}")
                    break
    except Exception:
        pass

    if save:
        print("  Saving configuration to flash (BBR + Flash)...")
        # layers=7 means RAM + BBR + Flash
        save_batch = dict(items[:batch_size])
        msg = UBXMessage.config_set(7, 0, save_batch)
        ser.write(msg.serialize())
        time.sleep(0.5)

        for i in range(batch_size, len(items), batch_size):
            batch = dict(items[i : i + batch_size])
            msg = UBXMessage.config_set(7, 0, batch)
            ser.write(msg.serialize())
            time.sleep(0.5)

        print("  Configuration saved.")

    ser.close()
    print("Done. Receiver configured for 10Hz raw observation logging.")
    print("Reconnect and verify with: python scripts/record.py --port " + port + " --test")


def main():
    parser = argparse.ArgumentParser(
        description="Configure ZED-F9P for RTK data logging"
    )
    parser.add_argument(
        "--port", required=True,
        help="Serial port (e.g. /dev/ttyACM0, /dev/ttyUSB0, /dev/ttyS0)"
    )
    parser.add_argument(
        "--baud", type=int, default=9600,
        help="Current baud rate of the receiver (default: 9600)"
    )
    parser.add_argument(
        "--no-save", action="store_true",
        help="Don't save to flash (RAM only, lost on power cycle)"
    )
    args = parser.parse_args()

    send_config(args.port, args.baud, save=not args.no_save)


if __name__ == "__main__":
    main()
