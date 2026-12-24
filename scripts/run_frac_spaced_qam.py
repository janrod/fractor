"""End-to-end: does the T/2 equalizer beat symbol-spaced on the real QAM link, on dispersive
channels — and does it revive 64-QAM?

Same 2×-oversampled physical channel (RRC β=0.35 TX, Watterson at 2·baud, common noise) decoded
two ways: symbol-spaced (centre polyphase branch only, the shipped receiver) vs fractionally
spaced (both branches, modem.turbo_qam_fs). Reports FER for each on `moderate`/`poor`, so the
gap is the T/2 gain on exactly the dispersive regime the 2026-08-27 retarget says is the real
frontier (docs/reference/comparison.md). 64-QAM is included because STANAG 4539 runs it at 2400 baud with
turbo equalization, and the open question is whether a better equalizer makes it deliverable
where the symbol-spaced one could not.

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
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[_v] = "1"

import argparse
import numpy as np

from channel_sim import get_profile
from channel_sim.watterson import WattersonChannel
from modem.reference_bpsk import root_raised_cosine
from modem.turbo_qam import QAMTurboConfig, build_qam_link
from modem.turbo_qam_fs import transmit_2x, to_branches, demodulate_fs, SPS, SPAN, BETA

SYMBOL_RATE = 2400.0
LEAN = dict(preamble_len=60, pilot_len=12, data_block=96, n_taps=6, half_window=20, n_turbo=10)
RRC = root_raised_cosine(SPS, SPAN, BETA)


def _frac_shift(sig, samples):
    """Shift a signal by a fractional number of samples (linear interpolation)."""
    idx = np.arange(sig.size)
    return (np.interp(idx - samples, idx, sig.real)
            + 1j * np.interp(idx - samples, idx, sig.imag))


def one_block(link, profile, esn0_db, rng, timing_off=0.0):
    """Return ok flags for three receivers on one frame through the *same* 2× channel:
    symbol-spaced+MF and T/2, both sampled with a ``timing_off`` (in symbols) sampling-phase
    error — the regime where a fractionally-spaced equalizer is meant to win. ``timing_off``
    is applied by shifting the received stream before sampling, so both receivers see the same
    offset; T/2 should be insensitive to it, symbol-spaced should degrade."""
    m = rng.integers(0, 2, link.code.k)
    waveform, meta, filt_delay = transmit_2x(link, m)
    P = get_profile(profile)
    faded = WattersonChannel(P, fs=SPS * SYMBOL_RATE, rng=rng).apply(waveform)
    npow = float(np.mean(np.abs(faded) ** 2)) / (10 ** (esn0_db / 10))
    r = faded + np.sqrt(npow / 2) * (rng.standard_normal(faded.size)
                                     + 1j * rng.standard_normal(faded.size))
    r = _frac_shift(r, timing_off * SPS)               # sampling-phase error, in symbols
    y0, y1 = to_branches(r, meta["n"], filt_delay)
    r_mf = np.convolve(r, RRC)
    base = 2 * filt_delay + SPS * np.arange(meta["n"])
    y_mf = r_mf[base]
    ss = link.demodulate(y0, meta, noise_var=npow, true_message=m)
    mf = link.demodulate(y_mf, meta, noise_var=npow, true_message=m)
    fs = demodulate_fs(link, y0, y1, meta, noise_var=npow, true_message=m)
    return (not np.any(ss.message_bits != m)), (not np.any(mf.message_bits != m)), \
        (not np.any(fs.message_bits != m))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--blocks", type=int, default=80)
    ap.add_argument("--profiles", nargs="+", default=["moderate", "poor"])
    ap.add_argument("--rungs", nargs="+", default=["16qam:7/8", "64qam:2/3", "64qam:3/4"])
    ap.add_argument("--esn0", type=float, default=22.0)
    ap.add_argument("--timing", type=float, nargs="+", default=[0.0, 0.15, 0.3, 0.5])
    ap.add_argument("--seed", type=int, default=20260827)
    args = ap.parse_args()

    print("SNR axis: instantaneous (per-frame power normalisation; not a link curve)")
    print(f"2×-oversampled channel, {args.blocks} blocks, Es/N0={args.esn0} dB. FER vs sampling"
          f"-phase error (symbols). MF = symbol-spaced + matched filter, FS = T/2.")
    for rung in args.rungs:
        con, cr = rung.split(":")
        link = build_qam_link(QAMTurboConfig(constellation=con, code_rate=cr, **LEAN))
        print(f"\n=== {con} r{cr} ===")
        for prof in args.profiles:
            print(f"  {prof}:  {'timing':>7} {'FER MF':>8} {'FER FS':>8}   {'FS/MF':>6}")
            for toff in args.timing:
                rng = np.random.default_rng(args.seed)
                mf = fs = 0
                for _ in range(args.blocks):
                    _, b, c = one_block(link, prof, args.esn0, rng, timing_off=toff)
                    mf += (not b)
                    fs += (not c)
                fmf, ffs = mf / args.blocks, fs / args.blocks
                ratio = ffs / fmf if fmf > 0 else float("nan")
                print(f"  {'':9}{toff:7.2f} {fmf:8.3f} {ffs:8.3f}   {ratio:6.2f}")


if __name__ == "__main__":
    main()
