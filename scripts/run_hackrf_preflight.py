#!/usr/bin/env python3
"""Safety preflight for the two-HackRF conducted bench — run this BEFORE any transmit.

The bench is two HackRF Ones wired **ANT ──[fixed pad]── ANT**, references shared
(CLKOUT→CLKIN), each on its own Raspberry Pi. This script is the gate that makes it
fry-proof: it enumerates both units, confirms the fixed pad, and only then prints
"CLEARED TO ARM TX" — and it computes the guarantee from the pad value *you type in*,
refusing to clear anything that doesn't pull the worst-case RX level to the safe line.

The guarantee (see radio/hackrf.py): worst-case TX is +15 dBm, so through a pad P the
receiving HackRF can never see more than 15 − P dBm, no matter what any software does.
A 40 dB pad ⇒ −25 dBm at the RX — 25 dB below the damage line. That is a fact of the
resistor, not of the code; this script just makes it procedural.

    python scripts/run_hackrf_preflight.py --pad 40         # confirm a 40 dB pad
    python scripts/run_hackrf_preflight.py --pad 40 --pad 20  # stacked (=60 dB)
    python scripts/run_hackrf_preflight.py                  # prompt for the pad value
    python scripts/run_hackrf_preflight.py --dry-run        # no hardware; show the report

Exit code is 0 only when both units enumerate AND the pad clears the guarantee — so it
scripts as a hard precondition in a bench runbook.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from radio.hackrf import (  # noqa: E402
    MIN_PAD_DB_TO_ARM,
    RECOMMENDED_PAD_DB,
    HackRFDevice,
    HackRFInfo,
    evaluate_pad,
    evaluate_radiated,
)

# The staged bring-up order — printed so the operator follows it top to bottom. Each
# stage is safe by construction (nothing radiates until the geometry is confirmed).
CONDUCTED_STAGES = [
    ("S0  parts + pad", "Confirm the fixed SMA pad (≥40 dB, 50 Ω) and two SMA M–M "
                        "jumpers are on hand. Visual: connectors clean, nothing bent."),
    ("S1  power, no RF cables", "Plug both HackRFs into their Pis. NO ANT or CLK cables "
                                "yet. This preflight enumerates them (hackrf_info)."),
    ("S2  clock link", "Connect ONE clock cable: HackRF-2 CLKOUT → HackRF-1 CLKIN. "
                       "(One direction only — never both, that is two-master contention.)"),
    ("S3  pad + RF cable", "Screw the pad onto HackRF-1 ANT; jumper pad → HackRF-2 ANT. "
                           "The pad goes in BEFORE any transmit — this is the guarantee."),
    ("S4  arm + gentle TX", "Arm TX at MINIMUM gain. Bring the RX up first, watch the "
                            "level, raise TX gain slowly. Never enable the +14 dB amp."),
    ("S5  reverse direction", "Repeat the TX check the other way (HackRF-2 → HackRF-1)."),
    ("S6  software link", "Run the floor mode over the pad at zero CFO (clocks shared): "
                          "a frame should decode bit-exact at deep SNR."),
    ("S7  SNR sweep", "Swap/stack pads (60→40→30 dB) to raise RX SNR in steps; measure "
                      "FER vs SNR@4k — the first real conducted breakpoint."),
    ("S8  CFO experiment", "Unplug the clock cable to let the two references free-run; "
                           "measure the carrier-frequency offset and test acquisition."),
]

RADIATED_STAGES = [
    ("S0  parts + spacing", "Whip on each HackRF ANT; set the two ≥2 m apart. One SMA "
                            "M–M cable for the clock link. NO cable between the ANT ports."),
    ("S1  power, whips only", "Plug both HackRFs into their Pis. This preflight "
                              "enumerates them (hackrf_info). No clock cable yet."),
    ("S2  clock link", "Connect ONE clock cable: HackRF-2 CLKOUT → HackRF-1 CLKIN "
                       "(the ONLY cable; carries the 10 MHz reference, not RF power)."),
    ("S3  tone at MIN gain", "TX a CW tone on #1 at TX-VGA 0, amp OFF; RX-capture on #2 "
                             "(run_hackrf_link_check.py). Confirm the tone appears."),
    ("S4  gentle ramp", "Raise TX-VGA in steps, watching the RX capture power. Stop the "
                        "instant it approaches clipping. Never enable the +14 dB amp."),
    ("S5  reverse direction", "Repeat the tone check #2 → #1."),
    ("S6  software link", "Run the floor mode over the air at zero CFO (clocks shared): "
                          "a frame should decode. Set the exact test SNR by software noise."),
    ("S7  SNR sweep", "Add software noise (inject_snr4k) to sweep SNR@4k; measure FER — "
                      "the first real over-the-air breakpoint. Distance sets the baseline."),
    ("S8  CFO experiment", "Unplug the clock cable to let the two references free-run; "
                           "measure the carrier-frequency offset and test acquisition."),
]


def _units_section(devices: list[HackRFInfo], tools_present: bool) -> tuple[list[str], bool]:
    lines = ["", "Units (hackrf_info):"]
    ok = True
    if not tools_present:
        lines.append("  [WARN] hackrf tools not on PATH — install `hackrf` on the Pi.")
    serials = [d.serial for d in devices if d.serial]
    if len(devices) < 2:
        lines.append(f"  [FAIL] found {len(devices)} HackRF(s); need 2.")
        ok = False
    elif len(set(serials)) < 2:
        lines.append(f"  [FAIL] {len(devices)} units but serials not distinct: {serials}")
        ok = False
    else:
        lines.append("  [ OK ] 2 units enumerated, distinct serials:")
    for i, d in enumerate(devices):
        lines.append(f"         #{i}: serial {d.serial}  board {d.board_id}  fw {d.firmware}")
    return lines, ok


def build_report(
    devices: list[HackRFInfo],
    pad_db: float | None = None,
    *,
    tools_present: bool,
    radiated: tuple[float, float] | None = None,
) -> tuple[list[str], bool]:
    """Assemble the preflight report lines and the overall pass/fail.

    Pure (no I/O, no hardware) so the report format is unit-tested against good and bad
    inputs. Give ``pad_db`` for the conducted (pad) bench, or ``radiated=(freq_hz,
    dist_m)`` for the whip-to-whip bench — either way, pass requires two distinct units
    AND a guarantee that clears the RX to the safe operating line.
    """
    lines = ["=" * 66, "HackRF two-SDR bench — SAFETY PREFLIGHT", "=" * 66]
    unit_lines, ok = _units_section(devices, tools_present)
    lines += unit_lines

    if radiated is not None:
        freq_hz, dist_m = radiated
        v = evaluate_radiated(freq_hz, dist_m)
        lines += [
            "",
            "Radiated guarantee (worst-case TX = +15 dBm, whip-to-whip):",
            f"  {freq_hz / 1e6:.0f} MHz @ {dist_m:.1f} m  →  free-space loss "
            f"{v.path_loss_db:.0f} dB (+{v.coupling_margin_db:.0f} dB margin)",
            f"  worst-case RX = {v.worst_rx_dbm:+.0f} dBm   "
            f"(safe {-20:+.0f} | damage {0:+.0f})",
            f"  {'[ OK ]' if v.arm_ok else '[FAIL]'} {v.level}: {v.reason}",
        ]
        if not v.arm_ok:
            lines.append("         raise frequency (2.4 GHz) and/or distance until SAFE.")
            ok = False
        stages, cleared_msg = RADIATED_STAGES, (
            "CLEARED TO TRANSMIT — the air gap holds the worst-case RX below the safe "
            "line; there is no cable to inject full power.")
    else:
        v = evaluate_pad(pad_db if pad_db is not None else 0.0)
        lines += [
            "",
            "Pad guarantee (worst-case TX = +15 dBm):",
            f"  pad = {v.pad_db:.0f} dB  →  worst-case RX = {v.worst_rx_dbm:+.0f} dBm",
            f"  safe line {-20:+.0f} dBm  |  damage line {0:+.0f} dBm",
            f"  {'[ OK ]' if v.arm_ok else '[FAIL]'} {v.level}: {v.reason}",
        ]
        if not v.arm_ok:
            need = MIN_PAD_DB_TO_ARM - v.pad_db
            lines.append(f"         need ≥ {MIN_PAD_DB_TO_ARM:.0f} dB "
                         f"(add {need:.0f} dB more; recommended {RECOMMENDED_PAD_DB:.0f} dB).")
            ok = False
        stages, cleared_msg = CONDUCTED_STAGES, (
            "CLEARED TO ARM TX — the pad makes a receiver-damaging level physically "
            "impossible.")

    lines += ["", "=" * 66]
    lines.append(cleared_msg if ok
                 else "NOT CLEARED — resolve the [FAIL] item(s) above before transmitting.")
    lines += ["=" * 66, "", "Staged bring-up (each stage safe by construction):"]
    for name, desc in stages:
        lines.append(f"  {name:<24} {desc}")
    return lines, ok


def _mock_devices() -> list[HackRFInfo]:
    return [
        HackRFInfo("0000000000000000457863dc2b4f4f5f", "2 (HackRF One)", "2021.03.1", "0xa000cb3c"),
        HackRFInfo("00000000000000009f77c0dc2f3a1e10", "2 (HackRF One)", "2021.03.1", "0xa000cb3c"),
    ]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pad", type=float, action="append", default=None,
                    help="conducted bench: installed pad attenuation in dB; repeat to stack")
    ap.add_argument("--radiated", nargs=2, type=float, metavar=("FREQ_MHZ", "DIST_M"),
                    default=None, help="radiated bench: center frequency (MHz) and "
                                       "whip-to-whip distance (m), e.g. --radiated 2450 2")
    ap.add_argument("--dry-run", action="store_true",
                    help="do not touch hardware; use mock enumeration")
    args = ap.parse_args(argv)

    pad_db = None
    radiated = None
    if args.radiated is not None:
        radiated = (args.radiated[0] * 1e6, args.radiated[1])
    elif args.pad:
        pad_db = float(sum(args.pad))  # stacked pads sum
    else:
        try:
            raw = input("Enter installed pad attenuation in dB (e.g. 40), or "
                        "'r <MHz> <m>' for a radiated setup: ").strip()
            if raw.lower().startswith("r"):
                _, mhz, m = raw.split()
                radiated = (float(mhz) * 1e6, float(m))
            else:
                pad_db = float(raw)
        except (EOFError, ValueError):
            print("no valid setup given — re-run with --pad <dB> or --radiated <MHz> <m>.")
            return 2

    if args.dry_run:
        devices = _mock_devices()
        tools_present = True
    else:
        tools_present = HackRFDevice.tools_available()
        try:
            devices = HackRFDevice().info() if tools_present else []
        except Exception as exc:  # pragma: no cover - hardware-only path
            print(f"hackrf_info failed: {exc}")
            devices = []

    lines, ok = build_report(devices, pad_db, tools_present=tools_present, radiated=radiated)
    print("\n".join(lines))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
