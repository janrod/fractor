#!/usr/bin/env python3
"""BACKLOG N4 lever (c), Step 0: how much of the robust rungs' G1 gap can detection or coding buy?

The robust rungs 4-9 fly orthogonal M-FSK (M = 2, 8, 32) under a rate-1/3 K=9 convolutional
code, detected symbol by symbol and non-coherently (square law). FST4's recipe adds two things:
a short LDPC and multi-symbol (block) detection (``docs/reference/prior_art_phy.md`` §6, §7.1).
P9 has already measured the code half at k ~ 100 (its F4 fired: the (240,100) LDPC matched
k9_r13 at equal airtime, ``docs/bench_results/p9_constant_airtime_2026-09-28.md``). This prices
the rest without building anything, from the channel the payload actually presents.

The bound
---------
For each rung, the payload carries ``r_s = info_bps / payload_baud`` information bits per FSK
symbol (the code rate times log2 M, over the repetition). A capacity-achieving code over the
symbol-detection channel needs the mutual information I(X;Y) per symbol to reach ``r_s``. That
fixes the minimum Es/N0, hence the minimum SNR@4k (``Es/N0 = SNR@4k * 4000 / baud``), for:

* ``nc``  -- non-coherent detection, the posterior from |y_m| (what the receiver does today);
* ``coh`` -- coherent detection with the carrier phase (AWGN) or the complex gain (Rayleigh)
  known: the limit multi-symbol block detection approaches as its block grows (§7.1);

on AWGN and on flat Rayleigh fading independent per symbol (ideal interleaving -- optimistic for
`ccir_moderate`'s 0.5 Hz, so the Rayleigh bounds are lower bounds on what fading costs). Then:

* ``coh - nc``                        -- the most block detection can buy, any block length;
* ``static floor - nc(AWGN)``         -- the room a better code + receiver has on a static channel;
* ``% C at the nc(Rayleigh) bound``   -- the G1 ceiling of this waveform at this rate with a
  PERFECT code: if it is under 30%, no code and no detector reaches G1 on this geometry, and
  the lever is the waveform (order, rate, preamble), not the decoder.

Evidence class ``sim`` (Monte Carlo, 400 000 symbols per point, common random numbers across
Es/N0 so I(Es/N0) is monotone and the bisection is stable). Self-test: coherent BPSK-equivalent
M = 2 AWGN must reach I = 0.5 bit within 0.1 dB of the closed-form orthogonal-BFSK value
(Es/N0 = 0.19 dB... see ``_self_test``), and every I must lie in [0, log2 M].

Usage:  python scripts/run_g1_mfsk_bound.py [--self-test] [--n 400000]
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import numpy as np
from scipy.special import i0e

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))


def _draws(M: int, n: int, seed: int):
    rng = np.random.default_rng(seed)
    noise = (rng.standard_normal((n, M)) + 1j * rng.standard_normal((n, M))) / math.sqrt(2)
    h = (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / math.sqrt(2)
    phase = np.exp(2j * np.pi * rng.random(n))
    return noise, h, phase


def mutual_info(M: int, esn0_db: float, detector: str, channel: str, draws) -> float:
    """I(X;Y) in bits/symbol for M-ary orthogonal signalling. Symbol 0 is sent (by symmetry).
    N0 = 1; noise per branch CN(0, 1)."""
    noise, h, phase = draws
    es = 10 ** (esn0_db / 10)
    a = math.sqrt(es)
    g = (h if channel == "rayleigh" else np.ones_like(h)) * phase
    y = noise.copy()
    y[:, 0] += a * g
    if detector == "coh":            # gain + phase known: metric 2 Re(conj(g a) y)
        L = 2.0 * np.real(np.conj(g * a)[:, None] * y)
    elif channel == "awgn":          # unknown phase, known amplitude: log I0(2 a |y|)
        x = 2.0 * a * np.abs(y)
        L = np.log(i0e(x)) + x
    else:                            # unknown Rayleigh gain: |y|^2 Es / (Es + 1)
        L = np.abs(y) ** 2 * es / (es + 1.0)
    L = L - L.max(axis=1, keepdims=True)
    logp0 = L[:, 0] - np.log(np.exp(L).sum(axis=1))
    return float(math.log2(M) + np.mean(logp0) / math.log(2))


def esn0_for(M: int, r_bits: float, detector: str, channel: str, draws) -> float:
    lo, hi = -15.0, 30.0
    for _ in range(40):
        mid = 0.5 * (lo + hi)
        if mutual_info(M, mid, detector, channel, draws) >= r_bits:
            hi = mid
        else:
            lo = mid
    return hi


def _self_test(n: int) -> int:
    # Coherent orthogonal BFSK on AWGN is BPSK at half the distance-squared: the binary-input
    # AWGN channel at Es/N0 - 3.01 dB (antipodal equivalent Es' = Es/2). BPSK BI-AWGN reaches
    # I = 0.5 bit at Es/N0 = -2.82 dB (Eb/N0 0.19 dB at rate 1/2, the standard figure), so
    # orthogonal coherent BFSK must reach it at -2.82 + 3.01 = +0.19 dB.
    d = _draws(2, n, 1)
    got = esn0_for(2, 0.5, "coh", "awgn", d)
    ok = abs(got - 0.19) <= 0.1
    print(f"  coherent BFSK AWGN, I = 0.5 bit at Es/N0 {got:+.2f} dB (closed form +0.19)  "
          f"{'ok' if ok else 'FAIL'}")
    d32 = _draws(32, n // 4, 2)
    vals = [mutual_info(32, e, det, ch, d32) for e in (-10, 0, 10, 20)
            for det in ("coh", "nc") for ch in ("awgn", "rayleigh")]
    ok2 = all(-1e-6 <= v <= 5 + 1e-6 for v in vals) and vals[-4] > 4.99
    print(f"  M=32 MI within [0, 5] bits at every point, saturates at +20 dB  {'ok' if ok2 else 'FAIL'}")
    # Non-coherent can never beat coherent.
    ok3 = all(esn0_for(8, 1.0, "nc", ch, _draws(8, n // 4, 3)) >=
              esn0_for(8, 1.0, "coh", ch, _draws(8, n // 4, 3)) for ch in ("awgn", "rayleigh"))
    print(f"  non-coherent never needs less Es/N0 than coherent (M=8)  {'ok' if ok3 else 'FAIL'}")
    good = ok and ok2 and ok3
    print("SELF-TEST", "PASS" if good else "FAIL")
    return 0 if good else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=400_000)
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args(argv)
    if a.self_test:
        return _self_test(a.n)

    from arq.phy import RungLink
    from modem.split_baud import ROBUST_CRAWL_RUNGS
    from run_g1_scoring import score, snr_for_fraction
    from run_ladder_profile import capacity_bps

    # FST4 as the calibration of what a real block detector + short LDPC achieves against these
    # bounds: 4-GFSK, 77 info bits on 120 data symbols (40 sync), measured Eb/N0 4.16 dB at 50%
    # decode on AWGN over the WHOLE transmission (prior_art_phy.md §1.1), i.e. 4.16 - 10log10(160/120)
    # on data-symbol energy alone. The fraction of the coh-nc gap it recovers is computed, not assumed.
    r4 = 77 / 120
    d4 = _draws(4, a.n, 104)
    nc4, coh4 = (esn0_for(4, r4, det, "awgn", d4) - 10 * math.log10(r4) for det in ("nc", "coh"))
    fst4 = 4.16 - 10 * math.log10(160 / 120)
    frac = (nc4 - fst4) / (nc4 - coh4)
    print(f"FST4 calibration (AWGN, Eb/N0 on data symbols): nc bound {nc4:.2f} dB, coh bound {coh4:.2f} dB, "
          f"FST4 measured {fst4:.2f} dB at 50% decode -> recovers {frac:.0%} of the coh-nc gap\n")
    rows = {r["idx"]: r for r in score("moderate")}
    st = {r["idx"]: r for r in score("static")}
    print("| rung | M | baud | r_s bit/sym | static floor | moderate floor | nc AWGN | coh AWGN | "
          "nc Rayleigh | coh Rayleigh | block-detection ceiling dB (Rayleigh coh−nc) | "
          "code+rx room on static dB | fading tax dB | % C at nc-Rayleigh bound (info) | "
          "% C at nc-Rayleigh bound (key-down) | FST4-grade floor (hypothesis) | % C there (info) | "
          "% C there (key-down) | drop for 30% dB |")
    print("|" + "---|" * 19)
    for r in (20, 21, 19, 16, 17, 18):
        cfg = ROBUST_CRAWL_RUNGS[r]
        M = int(cfg.get("payload_m", 2))
        baud = float(cfg["payload_baud"])
        row = rows[r]
        r_s = row["rate"] / baud
        to4k = 10 * math.log10(baud / 4000.0)
        d = _draws(M, a.n if M <= 8 else a.n // 2, 100 + M)
        b = {(det, ch): esn0_for(M, r_s, det, ch, d) + to4k
             for det in ("nc", "coh") for ch in ("awgn", "rayleigh")}
        bw = row["bw"]
        kd_rate = RungLink(r).k / RungLink(r).frame_airtime_s
        pc = 100 * row["rate"] / capacity_bps(b[("nc", "rayleigh")], bw)
        pkd = 100 * kd_rate / capacity_bps(b[("nc", "rayleigh")], bw)
        # FST4-grade: the nc Rayleigh bound, minus the share of the coh-nc gap FST4 recovers on
        # AWGN, plus 0.5 dB for FER 0.10 against FST4's 50% decode. A HYPOTHESIS for fading.
        f4 = b[("nc", "rayleigh")] - frac * (b[("nc", "rayleigh")] - b[("coh", "rayleigh")]) + 0.5
        pf, pfk = (100 * x / capacity_bps(f4, bw) for x in (row["rate"], kd_rate))
        print(f"| {r} | {M} | {baud:.2f} | {r_s:.3f} | {st[r]['floor']:+.1f} | {row['floor']:+.1f} | "
              f"{b[('nc','awgn')]:+.1f} | {b[('coh','awgn')]:+.1f} | {b[('nc','rayleigh')]:+.1f} | "
              f"{b[('coh','rayleigh')]:+.1f} | {b[('nc','rayleigh')] - b[('coh','rayleigh')]:.1f} | "
              f"{st[r]['floor'] - b[('nc','awgn')]:.1f} | {row['floor'] - st[r]['floor']:.1f} | "
              f"{pc:.1f}% | {pkd:.1f}% | {f4:+.1f} | {pf:.1f}% | {pfk:.1f}% | {row['drop30']:.1f} |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
