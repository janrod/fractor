#!/usr/bin/env python3
"""Is the fast-fading deep-SNR floor physics, or a recoverable estimation wall?

The monkey's hardest trick (design.md §4.3 step 4) is the SNR breakpoint on the
*fading* CCIR channels, not the stable 0.1 Hz path. The project had recorded the
fast-fading floor as "~0 dB @ 4 kHz for any modem — physics" (robust_mode_analysis.md).
This script reproduces the diagnosis in docs/archive/fast_fading_analysis.md that shows
that verdict is a mis-diagnosis of the estimator (the delay-wall story again),
by decoding the 8.8 ms 2-ray channel at 10 Hz flutter with receivers that differ
only in what the channel estimator is given:

  genie      : perfect time-varying CSI      -> isolates equalizer + code
  data-aided : real CE-BEM estimator, TRUE symbols -> isolates BEM quality
  bem        : real CE-BEM, decision-directed  -> the actual receiver
  dd         : fixed-window soft-LS (prior)    -> the prior estimator

Result: genie and data-aided close (BER 0 to −9 dB); the live decision-directed
loop does not — so detection and estimation are NOT the barrier, the turbo
*bootstrap* is. See docs/archive/fast_fading_analysis.md.


SNR axis — INSTANTANEOUS, not a link curve (P1, engineering review 2026-09-05 R3)
--------------------------------------------------------------------------------
The noise here is scaled from the *faded* frame's own power, so every frame is
renormalised to its realisation and the flat-fading outage is divided out. That is
deliberate and correct for a **paired** diagnosis — the arms share frames and noise,
so the contrast between them is what the script reports — but it means the absolute
SNR on the axis is an instantaneous, post-fade figure. It is **not** comparable to a
ladder floor or to any SNR@4k curve elsewhere in the repo, which are
transmit-power referenced (`channel_sim.awgn.tx_power`); the two differ by 7.6 dB at
FER 0.05 (rung 3, `good`, 2400 sps, N=200).

Usage:
    python scripts/run_fast_fading_diagnosis.py [--doppler 10] [--spread 8]
        [--snrs -6 -9 -12] [--blocks 3] [--modes genie data-aided bem dd]
"""

from __future__ import annotations

import argparse
import sys
import time
import warnings
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from channel_sim.watterson import (ChannelProfile, WattersonChannel, WattersonTap,
                                    fractional_delay)
from fec.bp_decoder import BPDecoder
from fec.interleaver import Interleaver
from fec.ldpc import LDPCCode
from modem.turbo_link import TurboLink, TurboLinkConfig

SR, REF, DELAY = 2400.0, 4000.0, 8.8e-3


def _prof(dop):
    return ChannelProfile("p88", (WattersonTap(0.0, 0.0, dop),
                                   WattersonTap(DELAY, 0.0, dop)))


def _genie_hser(chan, prof_, n, L):
    """True time-varying tap series in the equalizer's convention (genie CSI)."""
    g = chan._last_gains
    d = np.zeros(4 * L, dtype=complex); d[0] = 1.0
    h = np.zeros((n, L), dtype=complex)
    for r, tap in enumerate(prof_.taps):
        h += np.outer(g[r], fractional_delay(d, tap.delay_s * SR)[:L])
    return h


def _sigma2(snr4k, S):
    return S * (SR / REF) / 10 ** (snr4k / 10)


class _GenieLink(TurboLink):
    def set_genie(self, h): self._g = h
    def _interp_channel(self, y, kv, km, n): return self._g
    def _bem_channel(self, y, xbar, n): return self._g
    def _wiener_channel(self, y, xbar, n): return self._g
    def _dd_channel(self, y, xbar, n): return self._g


class _DataAidedBEM(TurboLink):
    """Real CE-BEM, but fed the TRUE transmitted chips (isolates estimator quality)."""
    def set_true(self, x): self._xt = x
    def _interp_channel(self, y, kv, km, n): return TurboLink._bem_channel(self, y, self._xt, n)
    def _bem_channel(self, y, xbar, n): return TurboLink._bem_channel(self, y, self._xt, n)


def _sweep(mode, code, il, dec, dop, R, grid, nb, rng, data_block=64):
    est = "bem" if mode in ("genie", "data-aided", "bem") else mode
    cfg = TurboLinkConfig(
        n_taps=26, half_window=24, pilot_len=56, data_block=data_block,
        preamble_len=400, n_turbo=6, eq_block=8, spread_factor=R, estimator=est,
        doppler_hz=dop, bem_peaks=2, bem_dilate=2,
    )
    cls = {"genie": _GenieLink, "data-aided": _DataAidedBEM}.get(mode, TurboLink)
    link = cls(code, il, dec, cfg)
    P = _prof(dop)
    out = []
    for snr in grid:
        errs = 0
        for _ in range(nb):
            m = rng.integers(0, 2, code.k)
            stream, meta = link.modulate(m)
            if mode == "data-aided":
                link.set_true(np.asarray(stream, dtype=complex))
            chan = WattersonChannel(P, fs=SR, rng=rng)
            faded = chan.apply(stream)
            s2 = _sigma2(snr, float(np.mean(np.abs(faded) ** 2)))
            y = faded + np.sqrt(s2 / 2) * (rng.standard_normal(len(stream))
                                           + 1j * rng.standard_normal(len(stream)))
            if mode == "genie":
                link.set_genie(_genie_hser(chan, P, len(stream), cfg.n_taps))
            res = link.demodulate(y, meta, noise_var=s2, true_message=m)
            errs += int(np.sum(res.message_bits != m))
        out.append(errs / (nb * code.k))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--doppler", type=float, default=10.0)
    ap.add_argument("--spread", type=int, default=8)
    ap.add_argument("--snrs", type=float, nargs="+", default=[-6.0, -9.0, -12.0])
    ap.add_argument("--blocks", type=int, default=3)
    ap.add_argument("--data-block", type=int, default=64,
                    help="data symbols per pilot cluster; smaller = denser pilots "
                         "(56/(56+data_block) pilot fraction). 32 closes flutter "
                         "at −6 dB @ 4 kHz.")
    ap.add_argument("--modes", nargs="+",
                    default=["genie", "data-aided", "bem", "dd"])
    args = ap.parse_args(argv)
    warnings.filterwarnings("ignore")

    code = LDPCCode.from_802_11n("1/2")
    il = Interleaver(code.n, seed=1)
    dec = BPDecoder(code.H, max_iter=12, alpha=0.8)

    print("SNR axis: instantaneous (per-frame power normalisation; not a link curve)")
    print(f"Fast-fading diagnosis — {args.doppler} Hz flutter, 8.8 ms, R={args.spread}, "
          f"{args.blocks} blocks/pt")
    print(f"{'mode':>11}  " + "  ".join(f"{s:+.0f}dB" for s in args.snrs))
    print("-" * (13 + 8 * len(args.snrs)))
    for mode in args.modes:
        rng = np.random.default_rng(7)
        t0 = time.time()
        ber = _sweep(mode, code, il, dec, args.doppler, args.spread,
                     args.snrs, args.blocks, rng, data_block=args.data_block)
        print(f"{mode:>11}  " + "  ".join(f"{b:.1e}" for b in ber)
              + f"   [{time.time() - t0:.0f}s]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
