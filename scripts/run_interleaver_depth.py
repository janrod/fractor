#!/usr/bin/env python3
"""Interleaver depth vs coherence time — picking the number design.md §7 Phase 2.4 defers.

A coded block only gets **time diversity** if it spans independent fades — i.e. if its
duration covers enough coherence times of the channel. Too short and the whole codeword fades
together (a deep fade takes it whole — the non-ergodic outage); long enough and the fades
decorrelate and the code recovers them. This finds where that knee is, in the one
channel-independent unit that matters:

    span = block_duration × Doppler_spread   (≈ coherence times the block covers)

The measurement isolates the diversity question from waveform confounds: a **flat** Rayleigh
channel (no ISI), **genie CSI** (perfect coherent detection, so nothing but diversity is
varying), BPSK + the rate-1/2 LDPC. Fixing the block (its duration fixed) and sweeping the
Doppler walks the span; FER at a fixed Eb/N0 falls from the outage plateau to the diversity
floor as the block crosses ~1–2 coherence times. That crossing is the design rule: **interleave
over ≥ ~K coherence times** — inverted, at a measured Doppler ``fd`` make the block ≥ K/fd
seconds. Below that span, add frequency diversity instead (`run_freq_hop_diversity.py`).

Usage:
    python scripts/run_interleaver_depth.py [--frames 80] [--ebn0 6]
"""

from __future__ import annotations

import argparse
import sys
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np

from channel_sim.watterson import gaussian_doppler_process
from fec.bp_decoder import BPDecoder
from fec.ldpc import LDPCCode

BAUD = 100.0  # symbol rate (block duration = code.n / BAUD seconds)


def _fer(code, dec, fd_hz, ebn0_db, n_frames, seed0):
    n0 = 1.0 / (2 * code.rate * 10 ** (ebn0_db / 10))  # Es/N0 from Eb/N0, unit-energy BPSK
    fe = 0
    for f in range(n_frames):
        rng = np.random.default_rng(seed0 + f)
        m = rng.integers(0, 2, code.k)
        x = 1 - 2 * code.encode(m).astype(float)  # BPSK coded symbols
        g = gaussian_doppler_process(x.size, BAUD, fd_hz, rng=rng)  # flat Rayleigh gain
        y = g * x + np.sqrt(n0 / 2) * (rng.standard_normal(x.size) + 1j * rng.standard_normal(x.size))
        # genie-CSI coherent LLR (matched filter): L = 4·Re(conj(g)·y)/n0
        llr = 4.0 * np.real(np.conj(g) * y) / n0
        out = dec.decode(llr)
        fe += int(not np.array_equal(code.message_bits(out.bits), m))
    return fe


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--frames", type=int, default=80)
    ap.add_argument("--ebn0", type=float, default=6.0)
    args = ap.parse_args(argv)
    warnings.filterwarnings("ignore", category=RuntimeWarning)

    code = LDPCCode.from_802_11n("1/2")
    dec = BPDecoder(code.H, max_iter=50, alpha=0.8)
    T = code.n / BAUD  # block duration (s)
    N = args.frames

    print(f"Flat Rayleigh + genie CSI, BPSK + rate-1/2 LDPC, block T = {T:.1f} s, "
          f"Eb/N0 = {args.ebn0:+.0f} dB, N={N}.")
    print(f"AWGN reference (no fading) at this Eb/N0 decodes error-free.\n")
    print(f"{'Doppler':>8} {'span (coh times)':>17} {'FER':>12}")
    prev = None
    knee = None
    for fd in [0.02, 0.05, 0.1, 0.2, 0.3, 0.5, 1.0, 2.0, 4.0]:
        span = T * fd
        fer = _fer(code, dec, fd, args.ebn0, N, 700) / N
        marker = "  <- outage" if fer > 0.1 else ("  error-free" if fer <= 0.02 else "")
        print(f"{fd:>7.2f}  {span:>16.1f} {fer:>10.3f}{marker}")
        if knee is None and fer <= 0.02:  # first essentially-error-free span
            knee = span
        prev = fer
    print()
    if knee is not None:
        k = max(1, round(knee))
        print(f"Knee: FER reaches ~error-free once the block spans ~{knee:.1f} coherence times "
              f"=> interleave/block over >= ~{k} coherence times "
              f"(at Doppler fd, size the block >= {k}/fd seconds). Below ~1 coherence time it "
              f"sits in the non-ergodic outage; ~1-4 is the diversity transition.")
    else:
        print("FER stayed above 0.02 across the sweep; raise --ebn0.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
