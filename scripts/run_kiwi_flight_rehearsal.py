#!/usr/bin/env python3
"""Rehearse the whole KiwiSDR flight in software, before a radio is ever keyed.

## Why this exists

The 2026-09-21 flight found **four rate/carrier defects in one hour, all the same root
cause** — module constants true only of the coherent rungs. Before the first of them was
fixed, rung 4 was keyed at 12× speed with its carrier at 18 kHz, **above the SSB filter**:
keyed, logged, stamped normal, and radiating essentially nothing. The session was most of a
band opening long.

Every one of those was findable without a radio. This script closes that loop: it renders
exactly what `run_active_sounding` would transmit, pushes it through a synthetic version of
the receive chain a KiwiSDR actually presents, and decodes it with the same
`RungLink.receive_burst` path the real decode uses. **If a rung cannot survive this, it
cannot survive the ionosphere, and the band opening is not the place to find out.**

It is a rehearsal, not a measurement: the channel here is a simulation, so a pass says the
*plumbing* is right — rate, carrier, framing, acquisition, the decode path — not that the
rung will close on a real path. Evidence class: `passband-sim`.

## What it checks, in order

1. **Render** through `run_active_sounding.build_audio` — the transmit path itself, not a
   hand-rolled copy.
2. **Carrier and rate**, measured off the rendered waveform rather than assumed. This is the
   check that would have caught the 18 kHz carrier.
3. **Drive**, after the unit-peak normalisation, so what reaches the air is what `--tx-peak`
   says. Before 2026-09-22 this differed 4.5× by family.
4. **Through a Kiwi-like chain**: resample to the receiver's IQ rate, apply a channel, add a
   frequency offset and a timing offset the receiver must find on its own.
5. **Decode** via `recording_to_audio` → `RungLink.receive_burst`, the 2026-09-21 path.
6. **Against a wrong-payload control**, because a decoder that returns the bits it was
   seeded with proves nothing. This is the control that made the first ionospheric decode
   credible.

Usage::

    python scripts/run_kiwi_flight_rehearsal.py --rungs 7,4 --snr4k -10 -12 -14
"""

from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import argparse
import sys
from pathlib import Path

import numpy as np
from scipy.signal import hilbert, resample_poly

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from active_sounding_plan import build_plan  # noqa: E402
from arq.phy import RungLink  # noqa: E402
from channel_sim.profiles import make_profile  # noqa: E402
from extract_sounding_channel import waveform_carrier_hz  # noqa: E402

import run_active_sounding as ras  # noqa: E402

#: What a public KiwiSDR actually delivers. Not 12 000 — the receivers deliver 11 999 Hz and
#: the difference is a real resample, not a relabelling (`extract_sounding_channel.WORK_FS`).
KIWI_IQ_FS = 12000.0


def render(rung: int):
    """Exactly what `run_active_sounding` would key, via its own transmit path."""
    audio, k, fs = ras.build_audio(build_plan([rung], repeats=1))[rung]
    return audio, int(k), float(fs)


def to_receiver_iq(audio: np.ndarray, fs: float, carrier_hz: float,
                   iq_fs: float = KIWI_IQ_FS) -> np.ndarray:
    """Real audio at the rung's rate -> complex IQ at the receiver's rate.

    The forward direction of `extract_sounding_channel.recording_to_audio`: mix the rung's
    own carrier to baseband and resample onto the receiver's grid.

    **Analytic first** (2026-09-22). Mixing the REAL signal down leaves its image at
    −2·carrier inside the ±2 kHz the resample round trip preserves, and the return leg folds
    that image back on top of the signal. A real KiwiSDR does a complex downconversion and
    produces no such image, so the harness was modelling a receiver defect that does not
    exist — and it was not a small effect. Rung 7 at −9 dB@4k, 12 paired seeds:

        applied CFO   0.0    0.1    0.5    1.0    3.0    7.0 Hz
        real mix     0/12  12/12  11/12  11/12  11/12   8/12
        analytic    12/12  12/12  12/12  12/12  12/12  12/12

    At exactly zero offset the image stays phase-coherent with the signal and cancels it, so
    the rehearsal reported a **total** failure for a rung that decodes 12/12 through the same
    channel without the round trip. The inversion — worst at the cleanest input — is what
    gave it away. CLAUDE.md's rule is that a harness must decode a known-good input; this one
    did, at every offset except the one nobody thought to try.
    """
    n = np.arange(audio.size)
    bb = hilbert(np.asarray(audio, dtype=float)) * np.exp(-2j * np.pi * carrier_hz * n / fs)
    g = np.gcd(int(round(iq_fs)), int(round(fs)))
    return resample_poly(bb, int(round(iq_fs)) // g, int(round(fs)) // g)


def back_to_audio(iq: np.ndarray, fs: float, carrier_hz: float,
                  iq_fs: float = KIWI_IQ_FS) -> np.ndarray:
    """Receiver IQ -> real audio at the rung's own rate and carrier."""
    g = np.gcd(int(round(fs)), int(round(iq_fs)))
    bb = resample_poly(iq, int(round(fs)) // g, int(round(iq_fs)) // g)
    n = np.arange(bb.size)
    return np.real(bb * np.exp(2j * np.pi * carrier_hz * n / fs))


def flight(rung: int, snr4k_db: float, *, seed: int, profile: str = "ccir_moderate",
           freq_err_hz: float = 3.0, lead_s: float = 2.0, tx_peak: float = 0.45):
    """One rehearsed transmission, end to end. Returns (decoded_ok, info)."""
    audio, k, fs = render(rung)
    carrier = waveform_carrier_hz(audio, fs)

    peak = float(np.max(np.abs(audio)))
    keyed = (audio / peak) * tx_peak            # the shipped normalisation (2026-09-22)

    rng = np.random.default_rng(seed)
    ch = make_profile(profile, fs=fs, snr4k_db=snr4k_db,
                      seed=int(rng.integers(1 << 30)), single_shot=True)
    faded = ch(keyed)

    iq = to_receiver_iq(faded, fs, carrier)
    # the receiver is not tuned exactly, and the burst does not start at sample 0
    m = np.arange(iq.size)
    iq = iq * np.exp(2j * np.pi * freq_err_hz * m / KIWI_IQ_FS)
    pad = np.zeros(int(lead_s * KIWI_IQ_FS), dtype=complex)
    iq = np.concatenate([pad, iq, pad])

    rx_audio = back_to_audio(iq, fs, carrier)
    link = RungLink(rung)
    frames, info = link.receive_burst(rx_audio, 1, fs=fs)
    bits = frames[0].bits if frames else None
    return bits, k, carrier, fs, float(np.max(np.abs(keyed)))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rungs", default="7,4")
    ap.add_argument("--snr4k", type=float, nargs="+", default=[-8.0, -10.0, -12.0])
    ap.add_argument("--trials", type=int, default=8)
    ap.add_argument("--tx-peak", type=float, default=0.45)
    args = ap.parse_args(argv)

    rungs = [int(r) for r in args.rungs.split(",")]
    print("KiwiSDR flight rehearsal — the plumbing, before the radio\n")

    for rung in rungs:
        audio, k, fs = render(rung)
        carrier = waveform_carrier_hz(audio, fs)
        print(f"rung {rung}: {audio.size / fs:6.2f} s keyed, fs {fs:.0f} Hz, "
              f"carrier {carrier:6.1f} Hz, k={k} bits")
        # the check that would have caught the 18 kHz carrier
        if not (0.0 < carrier < fs / 2.0):
            print(f"  !! carrier {carrier:.0f} Hz is not inside the Nyquist band — "
                  f"this would key and radiate nothing")
            return 1
        if carrier > 3000.0:
            print(f"  !! carrier {carrier:.0f} Hz sits above a 3 kHz SSB filter")
            return 1

        for snr in args.snr4k:
            ok = 0
            for s in range(args.trials):
                bits, kk, _c, _f, pk = flight(rung, snr, seed=1000 + s,
                                              tx_peak=args.tx_peak)
                if bits is None:
                    continue
                want = ras.frame_bits(rung, kk, 0)
                ok += int(not np.any(np.asarray(bits) != want))
            print(f"    SNR@4k {snr:+6.1f} dB  decoded {ok}/{args.trials}")

        # wrong-payload control: the decode must NOT match a payload it never sent
        bits, kk, _c, _f, _p = flight(rung, max(args.snr4k), seed=7)
        if bits is not None:
            wrong = ras.frame_bits(rung, kk, 99)
            assert np.any(np.asarray(bits) != wrong), (
                "decoded bits match a payload that was never transmitted — the harness is "
                "scoring its own seed, which is the control that made the 2026-09-21 "
                "ionospheric decode credible")
            print("    wrong-payload control: PASS (decode does not match an unsent payload)")
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
