#!/usr/bin/env python3
"""Automated hardware self-test for two Digirigs wired card-to-card on one machine.

Run this once the two Digirigs are plugged in and cross-wired (Tip=RIG_AFOUT ↔
Ring1=RIG_AFIN between the cards, sleeve straight — see docs/reference/live_operation.md §3).
It drives both cards from one process and checks, automatically and in order:

  1. tone A→B  — a tone out card A's OUT is heard on card B's IN (crossover leg 1).
  2. tone B→A  — the other leg of the crossover.
  3. modem A→B — a real robust-rung frame A→B (rung 4 by default, the establish rung),
                 channel noise injected to a test SNR, decoded bit-exact.
  4. modem B→A — the reverse.

Each check prints its measured numbers (peak Hz, level dBFS, tone SNR / decoded?) and
PASS/FAIL; the process exits 0 only if every check passes, so it scripts cleanly.

The two cards free-run on their own clocks (that is the point — it is the two-clock
condition a real two-radio link has), and the channel is injected in software so the
modem is tested at a deep SNR over the real DAC→cable→ADC path, before any RF.

    python scripts/run_digirig_selftest.py                 # auto-detect two Digirigs
    python scripts/run_digirig_selftest.py --dev-a 2 --dev-b 3 --snr4k -8
    python scripts/run_digirig_selftest.py --dry-run       # mock transport, no hardware

``--dry-run`` runs the identical check logic through a simulated cable, so you can see
the report format (and CI can exercise it) without the Digirigs.
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from arq.phy import RungLink
from radio.soundcard import analyze_tone, inject_snr4k, make_tone

#: The rung the modem checks fly: robust rung 4, the establish rung (one self-acquiring frame,
#: floor -11.9 dB@4k on `ccir_moderate`). Until 2026-10-11 this was a floor-family rung, deleted.
DEFAULT_RUNG = 4


def _phy(rate_idx: int = DEFAULT_RUNG) -> RungLink:
    return RungLink(int(rate_idx))


def check_tone(transport, fs, tone_hz, amp, label):
    """One tone-path check. ``transport(tx)->rx`` plays tx and returns the recording."""
    rx = transport(make_tone(tone_hz, 1.0, fs, amplitude=amp))
    r = analyze_tone(rx, fs)
    ok = (abs(r.peak_hz - tone_hz) < max(5.0, 0.05 * tone_hz)
          and r.tone_snr_db > 10.0 and not r.clipping)
    detail = (f"peak {r.peak_hz:.0f} Hz, {r.level_dbfs:+.1f} dBFS, "
              f"tone/rest {r.tone_snr_db:+.1f} dB, clip={r.clipping}")
    return {"name": label, "ok": ok, "detail": detail}


def check_modem(transport, phy, snr4k, seed, label):
    """One modem-path check: transmit a frame, inject noise at ``snr4k``, decode."""
    rng = np.random.default_rng(seed)
    msg = rng.integers(0, 2, phy.k)
    rx = transport(phy.transmit_burst([msg]))
    noisy, _ = inject_snr4k(rx, phy.fs, snr4k, seed=seed)
    results, info = phy.receive_burst(noisy, 1)
    out = results[0].bits
    ok = out is not None and bool(np.array_equal(out, msg))
    ber = float(np.mean(out != msg)) if out is not None else 0.5
    cfo = getattr(info, "cfo_hz", float("nan"))
    detail = f"decoded={ok}, BER={ber:.3f}, CFO {cfo:+.1f} Hz @ SNR@4k {snr4k:+.0f}"
    return {"name": label, "ok": ok, "detail": detail}


def selftest(transport_ab, transport_ba, phy, snr4k, tone_hz=1000.0, seed=7):
    """Run all four checks and return (results, overall_ok)."""
    fs = phy.fs
    amp = 0.3
    results = [
        check_tone(transport_ab, fs, tone_hz, amp, "1. tone A->B"),
        check_tone(transport_ba, fs, tone_hz, amp, "2. tone B->A"),
        check_modem(transport_ab, phy, snr4k, seed, "3. modem A->B"),
        check_modem(transport_ba, phy, snr4k, seed + 1, "4. modem B->A"),
    ]
    return results, all(r["ok"] for r in results)


def _mock_transports():
    """A simulated cable for --dry-run / tests: light attenuation + faint noise."""
    def make(seed):
        def transport(tx):
            rng = np.random.default_rng(seed)
            return 0.5 * np.asarray(tx, float) + 1e-4 * rng.standard_normal(len(tx))
        return transport
    return make(1), make(2)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dev-a", default=None, help="card A device index/name")
    ap.add_argument("--dev-b", default=None, help="card B device index/name")
    ap.add_argument("--name", default="digirig", help="auto-detect substring for the cards")
    ap.add_argument("--rung", type=int, default=DEFAULT_RUNG, help="robust rung index")
    ap.add_argument("--snr4k", type=float, default=-8.0, help="injected test SNR@4kHz")
    ap.add_argument("--device-fs", type=float, default=48000.0, help="card native rate")
    ap.add_argument("--tone-hz", type=float, default=1000.0)
    ap.add_argument("--dry-run", action="store_true", help="mock transport; no hardware")
    args = ap.parse_args(argv)

    phy = _phy(args.rung)
    fs = phy.fs

    link = None
    if args.dry_run:
        transport_ab, transport_ba = _mock_transports()
        header = "DIGIRIG SELF-TEST (DRY RUN — mock cable, no hardware)"
    else:
        from radio.hardware import TwoCardLink, find_devices

        a, b = args.dev_a, args.dev_b
        if a is None or b is None:
            found = find_devices(args.name)
            if len(found) < 2:
                print(f"could not auto-detect two '{args.name}' input devices "
                      f"(found {found}); pass --dev-a/--dev-b explicitly, or "
                      f"--name <substring>. List devices with "
                      f"python -m sounddevice.")
                return 2
            a, b = found[0][0], found[1][0]
            print(f"auto-detected: A={found[0]}  B={found[1]}")
        a = int(a) if str(a).isdigit() else a
        b = int(b) if str(b).isdigit() else b
        # Persistent streams (opened once) — the modem frames are long playbacks, exactly
        # what stalls a Digirig output codec under the per-burst open/close of
        # cross_play_record. See radio.hardware.TwoCardLink.
        link = TwoCardLink(a, b, fs=fs, device_fs=args.device_fs)
        transport_ab = lambda tx: link.play_record(tx, a_to_b=True)   # noqa: E731
        transport_ba = lambda tx: link.play_record(tx, a_to_b=False)  # noqa: E731
        header = f"DIGIRIG SELF-TEST (A={a}, B={b}, card fs={args.device_fs:.0f})"

    try:
        print("=" * 60)
        print(header)
        print(f"rung {args.rung} | modem fs={fs:.0f} | test SNR@4k {args.snr4k:+.0f} dB")
        print("=" * 60)
        results, ok = selftest(transport_ab, transport_ba, phy, args.snr4k, args.tone_hz)
        for r in results:
            print(f"[{'PASS' if r['ok'] else 'FAIL'}] {r['name']:<14} {r['detail']}")
        print("=" * 60)
        print("OVERALL: PASS — the two-Digirig audio path and modem are good"
              if ok else "OVERALL: FAIL — see the failing check(s) above")
        return 0 if ok else 1
    finally:
        if link is not None:
            link.close()


if __name__ == "__main__":
    sys.exit(main())
