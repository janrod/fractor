#!/usr/bin/env python3
"""Remote reboot + recover a PortaPack/Mayhem-hosted HackRF — no physical power cycle.

Why this exists: on the bench r9 clone, a deteriorated clock state (e.g. after a
CLKIN experiment) sticks until a power cycle — the firmware's frequency-gate
detector can latch onto a marginal reference and won't fall back to the crystal
(see docs/bench_results/hackrf_clock_sharing_investigation.md). This tool does
the equivalent remotely, so a hung bench doesn't block progress.

The recovery chain (all scriptable):
  1. If the unit is in HackRF USB mode, `hackrf_spiflash -R` resets it. A
     PortaPack reboots into the **Mayhem UI**, not back into HackRF mode.
  2. The Mayhem UI exposes a **USB serial console** (prompt ``ch> ``) at a
     /dev/cu.usbmodem* device. Its command set includes ``reboot``, ``dfu`` and
     ``hackrf`` (the last re-enters HackRF mode). Ref:
     https://github.com/portapack-mayhem/mayhem-firmware/wiki/usb-serial-console
  3. Sending ``hackrf`` on that console flips the unit back to HackRF mode; it
     re-enumerates on USB and hackrf_info sees it again.

So: reset (force reboot to Mayhem) -> serial `hackrf` (back to HackRF mode).
For a truly clean reboot you can instead drive the console `reboot` then `hackrf`
when the console is already up.

Local use:
    python scripts/bench/hackrf_recover.py                 # full reset+recover
    python scripts/bench/hackrf_recover.py --console-only  # just send `hackrf`
    python scripts/bench/hackrf_recover.py --reboot        # console `reboot` then `hackrf`

Remote (Pro on the Mac Mini): run this on that host over ssh; the Mayhem console
appears there as /dev/cu.usbmodem* once the Pro is in the Mayhem UI.
"""
from __future__ import annotations

import argparse
import glob
import subprocess
import sys
import time


def find_console() -> str | None:
    ports = sorted(glob.glob("/dev/cu.usbmodem*"))
    # Mayhem enumerates as ...Transceiver1; fall back to any usbmodem.
    for p in ports:
        if "Transceiver" in p:
            return p
    return ports[0] if ports else None


def hackrf_present() -> bool:
    return subprocess.run(
        ["hackrf_info"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    ).returncode == 0


def wait(cond, timeout: float, label: str) -> bool:
    t0 = time.time()
    while time.time() - t0 < timeout:
        if cond():
            print(f"  {label} after ~{time.time()-t0:.0f}s")
            return True
        time.sleep(1)
    print(f"  TIMEOUT waiting for {label}")
    return False


def console_send(port: str, cmd: str, settle: float = 0.6) -> None:
    """Send one line to the Mayhem console. Ignores the device dropping (mode switch)."""
    import serial  # lazy: only needed for console work

    try:
        s = serial.Serial(port, 115200, timeout=1)
        time.sleep(0.3)
        s.reset_input_buffer()
        s.write((cmd + "\r\n").encode())
        time.sleep(settle)
        try:
            print(f"  console '{cmd}':", s.read(2000)[:200])
        except OSError:
            pass  # device re-enumerated (expected for `hackrf`/`reboot`)
        s.close()
    except OSError as e:
        # For hackrf/reboot the port may already be tearing down; that's fine.
        print(f"  console '{cmd}': port closed ({e})")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--console-only", action="store_true",
                    help="skip the reset; just send `hackrf` on the Mayhem console")
    ap.add_argument("--reboot", action="store_true",
                    help="drive console `reboot` then `hackrf` (console must be up)")
    ap.add_argument("--port", default=None, help="Mayhem serial device (auto if omitted)")
    args = ap.parse_args(argv)

    if args.reboot:
        port = args.port or find_console()
        if not port:
            print("no Mayhem console found; is the unit in the Mayhem UI?"); return 1
        print(f"console reboot via {port}")
        console_send(port, "reboot")
        wait(lambda: find_console() is not None, 25, "Mayhem console back")
    elif not args.console_only:
        if hackrf_present():
            print("unit in HackRF mode -> hackrf_spiflash -R")
            subprocess.run(["hackrf_spiflash", "-R"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            print("no HackRF present; assuming already in Mayhem UI")
        wait(lambda: find_console() is not None, 25, "Mayhem console up")

    port = args.port or find_console()
    if not port:
        print("no Mayhem console found — unit may need a screen tap"); return 1
    print(f"sending `hackrf` on {port}")
    console_send(port, "hackrf")
    ok = wait(hackrf_present, 25, "HackRF mode")
    if ok:
        subprocess.run(["hackrf_info"])
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
