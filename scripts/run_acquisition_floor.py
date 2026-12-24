#!/usr/bin/env python3
"""How deep in SNR can the repeated-preamble acquisition hold CFO sync?

Quantifies the "next fidelity step" flagged in docs/archive/phase2_gate_memo.md and
docs/archive/acquisition_progress.md: the full-chain monkey (spread data + real turbo
equalizer) is validated to a negative SNR@4kHz, but the *acquisition preamble*
is unspread, so at some depth the CFO/timing estimate itself fails — before the
equalizer would. This measures where.

The repeated-preamble Schmidl-Cox estimator (modem/acquisition.py) gets its
processing gain from the total number of preamble samples it integrates. So the
acquisition floor should improve as √(preamble length). This script sweeps the
repeat count M (⇒ preamble length M·Ls) against SNR@4kHz on the real passband
audio (real SSB CFO + real AWGN) and reports the CFO-estimate RMS error, i.e.
how long a preamble a floor mode needs at a given operating SNR.

Finding (see the printed table): the default M=16 (256-symbol) preamble holds
CFO sync to ≈ −6 dB SNR@4kHz; a few-thousand-symbol preamble reaches −14…−18 dB
— the deep-SNR sync gap is a bounded preamble-length choice, not a fundamental
barrier (the same shape as the equalizer/estimation result). A residual CFO of a
few Hz remains at the deepest points, which a data-aided fine-CFO stage (after
despreading) would need to clean up — flagged as the floor-mode design follow-on.

Usage:
    python scripts/run_acquisition_floor.py [--ls 16] [--trials 12]
        [--repeats 16 64 256 1024] [--snrs -6 -10 -14 -18] [--cfo 25]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
from scipy.signal import hilbert

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from modem.acquisition import estimate_cfo_timing, make_repeated_preamble
from modem.passband import PassbandModem


def cfo_error(pm: PassbandModem, ls: int, m: int, snr4k_db: float,
              cfo_true: float, rng: np.random.Generator) -> float:
    """Absolute CFO-estimate error (Hz) for one preamble-only burst."""
    pre = make_repeated_preamble(ls, m).astype(complex)
    audio = pm.to_audio(pre)
    s = np.mean(audio**2)
    sigma2 = (s / 10 ** (snr4k_db / 10)) * (pm.audio_fs / 2.0) / 4000.0
    a = np.concatenate([np.zeros(3000), audio])
    t = np.arange(a.size)
    a = np.real(hilbert(a) * np.exp(2j * np.pi * cfo_true * t / pm.audio_fs))
    a = a + np.sqrt(sigma2) * rng.standard_normal(a.size)
    bb = a * (2.0 * np.exp(-2j * np.pi * pm.carrier_hz * np.arange(a.size) / pm.audio_fs))
    mf = np.convolve(bb, pm.rrc)
    acq = estimate_cfo_timing(mf, ls * pm.sps, m, pm.audio_fs)
    return abs(acq.cfo_hz - cfo_true)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--ls", type=int, default=16)
    ap.add_argument("--trials", type=int, default=12)
    ap.add_argument("--repeats", type=int, nargs="+", default=[16, 64, 256, 1024])
    ap.add_argument("--snrs", type=float, nargs="+", default=[-6.0, -10.0, -14.0, -18.0])
    ap.add_argument("--cfo", type=float, default=25.0)
    args = ap.parse_args()

    pm = PassbandModem()
    rng = np.random.default_rng(0)
    print(f"CFO-estimate RMS error (Hz)  |  Ls={args.ls}  cfo_true={args.cfo:g} Hz  "
          f"|  {args.trials} trials/cell")
    print(f"{'M':>5} {'symbols':>8}  " + " ".join(f"{s:>7.0f}" for s in args.snrs)
          + "   (SNR@4kHz, dB)")
    print("-" * (16 + 8 * len(args.snrs)))
    for m in args.repeats:
        row = []
        for snr in args.snrs:
            errs = [cfo_error(pm, args.ls, m, snr, args.cfo, rng)
                    for _ in range(args.trials)]
            row.append(np.sqrt(np.mean(np.square(errs))))
        print(f"{m:>5} {m * args.ls:>8}  " + " ".join(f"{e:>7.2f}" for e in row))


if __name__ == "__main__":
    main()
