#!/usr/bin/env python3
"""Phase 1 baseline validation — serial-tone RLS-DFE modem on the Phase 0 bench.

Characterises the Phase 1 baseline (docs/design.md §7 Phase 1): a MIL-STD-style
serial-tone BPSK modem with ~50% training and an RLS-DFE, run over the Watterson
channel simulator that Phase 0 validated. Produces:

  1. AWGN data-BER vs BPSK theory — shows the equalizer's benign-channel
     misadjustment penalty (a few dB) but that it otherwise tracks theory.
  2. Data-BER vs Eb/N0 over CCIR moderate/poor, with the memoryless-slicer ISI
     floor for contrast — the RLS-DFE resolves the multipath the slicer can't.
  3. RLS vs LMS on a fading multipath channel — RLS tracks, LMS collapses. This
     is the concrete reason the baseline uses RLS (docs/design.md §4.2).

This is NOT a go/no-go gate (that is Phase 2's breakpoint curve, design.md §7
Phase 2.6). It is the "working, unremarkable baseline" checkpoint: evidence the
serial-tone + RLS-DFE core behaves correctly before the turbo loop is added.
Honest caveats (hard-decision only, 50% training overhead, timing/CFO assumed
known) are in docs/archive/phase1_progress.md.

Outputs to ``results/`` (gitignored): PNG plots + phase1_summary.json.

Usage:
    python scripts/run_phase1_validation.py [--bits N] [--seed S] [--outdir DIR]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from scipy.special import erfc

import channel_sim as cs
from channel_sim.watterson import ChannelProfile, WattersonChannel, WattersonTap
from modem.lms_dfe import LMSDFE
from modem.rls_dfe import RLSDFE
from modem.serial_tone import FrameConfig, SerialToneModem


def awgn_ber_theory(ebn0_db):
    return 0.5 * erfc(np.sqrt(10 ** (np.asarray(ebn0_db) / 10)))


def _fading_profile(delay_ms, doppler_hz):
    return ChannelProfile(
        f"{delay_ms}ms_{doppler_hz}Hz",
        (
            WattersonTap(0.0, 0.0, doppler_hz),
            WattersonTap(delay_ms * 1e-3, 0.0, doppler_hz),
        ),
    )


def run_over_channel(st, profile, ebn0_grid, ndata, rng, navg=1):
    """Data-BER of the serial-tone modem over a channel, + memoryless floor.

    Averages over ``navg`` fresh (channel, data) realizations per Eb/N0 point so
    the multipath curves aren't dominated by single-fade variance.
    """
    ber_eq, ber_slicer = [], []
    for ebn0 in ebn0_grid:
        eqs, slcs = [], []
        for _ in range(navg):
            bits = rng.integers(0, 2, ndata)
            tx, meta = st.modulate(bits)
            if profile is None:
                rx = cs.add_awgn(
                    tx, st.modem.ebn0_to_snr4k_db(ebn0), fs=st.modem.fs, rng=rng
                )
                slcs.append(np.nan)
            else:
                ch = WattersonChannel(profile, fs=st.modem.fs, rng=rng)
                rx = cs.add_awgn(
                    ch.apply(tx), st.modem.ebn0_to_snr4k_db(ebn0), fs=st.modem.fs, rng=rng
                )
                # Memoryless slicer, genie phase from tap 0 (isolates the ISI).
                r = st.modem.matched_filter_symbols(rx, meta["n_symbols"])
                idx = (
                    2 * st.modem.span * st.modem.sps
                    + st.modem.sps * np.arange(meta["n_symbols"])
                )
                g0 = ch._last_gains[0][idx]
                slic = (np.real(np.conj(g0) * r) < 0).astype(int)
                slcs.append(float(np.mean(slic[meta["data_index"]] != bits)))
            res = st.demodulate(rx, meta)
            eqs.append(float(np.mean(res.data_bits != bits)))
        ber_eq.append(float(np.mean(eqs)))
        ber_slicer.append(float(np.mean(slcs)))
    return np.array(ber_eq), np.array(ber_slicer)


def run_rls_vs_lms_fading(frame, ebn0_db, dopplers, ndata, rng):
    """RLS-DFE vs LMS-DFE data-BER on a 2 ms fading channel across Doppler.

    Both see the same frame (~50% training). The RLS modem re-trains on every
    midamble; the LMS baseline can only use the leading preamble (the stub has
    no midamble-aware API — that handicap is precisely the point) and then runs
    decision-directed, so it cannot follow the fade rate and collapses.
    """
    rls_ber, lms_ber = [], []
    st = SerialToneModem(
        frame=frame, equalizer=RLSDFE(n_ff=21, n_fb=8, lam=0.97, decision_delay=10)
    )
    for dop in dopplers:
        prof = _fading_profile(2.0, dop)
        bits = rng.integers(0, 2, ndata)
        tx, meta = st.modulate(bits)
        ch = WattersonChannel(prof, fs=st.modem.fs, rng=rng)
        rx = cs.add_awgn(
            ch.apply(tx), st.modem.ebn0_to_snr4k_db(ebn0_db), fs=st.modem.fs, rng=rng
        )

        # RLS: full midamble-aware equalization.
        res = st.demodulate(rx, meta)
        rls_ber.append(float(np.mean(res.data_bits != bits)))

        # LMS: preamble-only training, then decision-directed.
        r = st.modem.matched_filter_symbols(rx, meta["n_symbols"])
        pre = frame.preamble_len
        lms = LMSDFE(n_ff=21, n_fb=8, mu=0.01, decision_delay=10)
        lres = lms.equalize(r, training=st._preamble())
        lms_ber.append(float(np.mean(lres.bits[meta["data_index"]] != bits)))
    return np.array(rls_ber), np.array(lms_ber)


def _plot(path, title, series, ylabel="data BER", ymin=None, xlabel="Eb/N0 (dB)"):
    fig, ax = plt.subplots(figsize=(7, 5))
    for x, y, label, style in series:
        y = np.asarray(y, float).copy()
        y[~np.isfinite(y)] = np.nan
        y[y <= 0] = np.nan
        ax.semilogy(x, y, style, label=label, markersize=6)
    ax.set_xlabel(xlabel)
    ax.set_ylabel(ylabel)
    ax.set_title(title)
    ax.grid(True, which="both", alpha=0.3)
    if ymin is not None:
        ax.set_ylim(bottom=ymin)  # keep a deep theory tail from squashing the scale
    ax.legend()
    fig.tight_layout()
    fig.savefig(path, dpi=120)
    plt.close(fig)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--bits", type=int, default=15_000, help="data bits per point")
    ap.add_argument("--seed", type=int, default=4242)
    ap.add_argument("--outdir", type=Path, default=Path("results"))
    args = ap.parse_args(argv)
    args.outdir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(args.seed)

    st = SerialToneModem(frame=FrameConfig())

    grid = np.arange(4, 19, 4.0)

    print("AWGN sweep...")
    awgn_ber, _ = run_over_channel(st, None, grid, args.bits, rng)

    print("CCIR moderate (1 ms / 0.5 Hz) sweep...")
    mod_eq, mod_sl = run_over_channel(
        st, _fading_profile(1.0, 0.5), grid, args.bits, rng, navg=3
    )

    print("CCIR poor (2 ms / 1 Hz) sweep...")
    poor_eq, poor_sl = run_over_channel(
        st, _fading_profile(2.0, 1.0), grid, args.bits, rng, navg=3
    )

    print("RLS vs LMS across Doppler (2 ms, @14 dB)...")
    dopplers = [1.0, 2.0, 5.0, 10.0]
    rls_ber, lms_ber = run_rls_vs_lms_fading(st.frame, 14.0, dopplers, args.bits, rng)

    _plot(
        args.outdir / "phase1_awgn.png",
        "Serial-tone RLS-DFE over AWGN (equalizer misadjustment penalty)",
        [
            (grid, awgn_ber_theory(grid), "BPSK theory", "-"),
            (grid, awgn_ber, "serial-tone RLS-DFE (data)", "-o"),
        ],
        ymin=1e-5,
    )
    _plot(
        args.outdir / "phase1_ccir.png",
        "Serial-tone RLS-DFE over CCIR channels vs memoryless floor",
        [
            (grid, awgn_ber_theory(grid), "BPSK/AWGN theory", "-"),
            (grid, mod_eq, "moderate (1 ms/0.5 Hz) RLS-DFE", "-o"),
            (grid, mod_sl, "moderate memoryless floor", "--s"),
            (grid, poor_eq, "poor (2 ms/1 Hz) RLS-DFE", "-o"),
            (grid, poor_sl, "poor memoryless floor", "--s"),
        ],
        ymin=1e-5,
    )
    _plot(
        args.outdir / "phase1_rls_vs_lms.png",
        "RLS vs LMS DFE on 2 ms fading (data BER @14 dB) vs Doppler",
        [
            (dopplers, rls_ber, "RLS-DFE (tracks)", "-o"),
            (dopplers, lms_ber, "LMS-DFE (preamble only, collapses)", "-s"),
        ],
        ylabel="data BER",
        xlabel="Doppler spread (Hz)",
    )

    summary = {
        "config": {"bits_per_point": args.bits, "seed": args.seed,
                    "training_fraction": st.frame.training_fraction_steady},
        "awgn": {"ebn0_db": grid.tolist(), "ber": awgn_ber.tolist(),
                 "theory": awgn_ber_theory(grid).tolist()},
        "moderate": {"ebn0_db": grid.tolist(), "ber_rls_dfe": mod_eq.tolist(),
                     "ber_memoryless": mod_sl.tolist()},
        "poor": {"ebn0_db": grid.tolist(), "ber_rls_dfe": poor_eq.tolist(),
                 "ber_memoryless": poor_sl.tolist()},
        "rls_vs_lms": {"doppler_hz": dopplers, "ebn0_db": 14.0,
                       "ber_rls": rls_ber.tolist(), "ber_lms": lms_ber.tolist()},
    }
    (args.outdir / "phase1_summary.json").write_text(json.dumps(summary, indent=2))

    print("\nAWGN (Eb/N0 -> data BER / theory):")
    for e, b, t in zip(grid, awgn_ber, awgn_ber_theory(grid)):
        print(f"  {e:4.0f}  {b:.3e} / {t:.3e}")
    print("\nCCIR poor (Eb/N0 -> RLS-DFE / memoryless floor):")
    for e, b, s in zip(grid, poor_eq, poor_sl):
        print(f"  {e:4.0f}  {b:.3e} / {s:.3e}")
    print("\nRLS vs LMS @14 dB (Doppler -> RLS / LMS):")
    for d, r, l in zip(dopplers, rls_ber, lms_ber):
        print(f"  {d:4.0f} Hz  {r:.3e} / {l:.3e}")
    print(f"\nPlots + summary written to {args.outdir}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
