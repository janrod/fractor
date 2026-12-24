#!/usr/bin/env python3
"""Phase 0 acceptance run — validate the channel test bench against theory.

Reproduces two closed-form BER-vs-SNR references (docs/design.md §7 Phase 0.4)
by driving the reference BPSK stub through the Watterson/AWGN simulator:

    1. BPSK over AWGN          vs  0.5 * erfc(sqrt(Eb/N0))
    2. BPSK over flat Rayleigh vs  0.5 * (1 - sqrt(gbar/(1+gbar)))   [coherent]

and a qualitative multipath demonstration (BPSK over the CCIR "poor" channel,
memoryless slicer vs LMS-DFE) to show the delay-spread path is real and
equalizable.

Passing (1) and (2) within tolerance is the Phase 0 gate: if the simulator
can't reproduce a known curve it isn't trustworthy for anything downstream
(CLAUDE.md, docs/design.md §7 Phase 0.4). See docs/archive/phase0_validation.md for the
argument that these closed-form references stand in for the MIL-STD-188-110A
curve at this phase.

Outputs (default ``results/``): PNG plots + a ber_summary.json with the numbers
and pass/fail verdict. Exit code is non-zero if the acceptance check fails.

Usage:
    python scripts/run_phase0_validation.py [--bits N] [--seed S] [--outdir DIR]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Allow running as `python scripts/run_phase0_validation.py` from the repo root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import matplotlib

matplotlib.use("Agg")  # headless: save figures, never show() (CLAUDE.md)
import matplotlib.pyplot as plt
import numpy as np
from scipy.special import erfc

import channel_sim as cs
from channel_sim.watterson import ChannelProfile, WattersonChannel, WattersonTap
from modem.lms_dfe import LMSDFE
from modem.reference_bpsk import BPSKModem

# Tolerances for the acceptance verdict. BER is a Monte-Carlo estimate, so we
# compare in log space with a relative floor and a small absolute floor for the
# lowest-BER points (few errors -> high relative variance).
REL_TOL = 0.25
ABS_TOL = 3e-4


def awgn_ber_theory(ebn0_db: np.ndarray) -> np.ndarray:
    return 0.5 * erfc(np.sqrt(10 ** (ebn0_db / 10)))


def rayleigh_ber_theory(ebn0_db: np.ndarray) -> np.ndarray:
    gbar = 10 ** (ebn0_db / 10)
    return 0.5 * (1 - np.sqrt(gbar / (1 + gbar)))


def run_awgn(modem: BPSKModem, ebn0_grid, nbits, rng):
    ber = []
    for ebn0 in ebn0_grid:
        bits = rng.integers(0, 2, nbits)
        tx = modem.modulate(bits)
        snr4k = modem.ebn0_to_snr4k_db(ebn0)
        rx = cs.add_awgn(tx, snr4k, fs=modem.fs, rng=rng)
        out = modem.demodulate(rx, nbits)
        ber.append(float(np.mean(out != bits)))
    return np.array(ber)


def run_flat_rayleigh(modem: BPSKModem, ebn0_grid, nbits, rng, doppler_hz=30.0):
    ber = []
    for ebn0 in ebn0_grid:
        bits = rng.integers(0, 2, nbits)
        tx = modem.modulate(bits)
        prof = ChannelProfile(
            "flat", (WattersonTap(0.0, 0.0, doppler_spread_hz=doppler_hz),)
        )
        ch = WattersonChannel(prof, fs=modem.fs, rng=rng, normalize_power=True)
        faded = ch.apply(tx)
        snr4k = modem.ebn0_to_snr4k_db(ebn0)
        rx = cs.add_awgn(faded, snr4k, fs=modem.fs, rng=rng)
        # Genie-aided CSI at the symbol instants (coherent-detection reference).
        csi = ch._last_gains[0][modem.symbol_sample_indices(nbits)]
        out = modem.demodulate(rx, nbits, csi=csi)
        ber.append(float(np.mean(out != bits)))
    return np.array(ber)


def _matched_filter_symbols(modem, rx, n_symbols):
    """RX matched filter + symbol sampling -> one complex sample per symbol."""
    mf = np.convolve(rx, modem.rrc)
    idx = 2 * modem.span * modem.sps + modem.sps * np.arange(n_symbols)
    return mf[idx]


def run_isi_floor_demo(modem, deltas_ms, ebn0_grid, nbits, rng, doppler_hz=30.0):
    """Memoryless-slicer BER vs Eb/N0 for a flat channel and 2-ray channels of
    increasing delay spread — all at the same (well-resolved) Doppler.

    Illustrates the design-doc motivation (§3, §4): a genie phase reference
    removes the fading, so the residual error floor is pure inter-symbol
    interference from the delayed ray, and it grows with delay spread. The flat
    (0 ms) case has no ISI and tracks the Rayleigh curve; the delayed cases
    floor out — no amount of Eb/N0 fixes them without equalization.
    """
    results = {}
    for delta in deltas_ms:
        if delta == 0.0:
            taps = (WattersonTap(0.0, 0.0, doppler_hz),)
        else:
            taps = (
                WattersonTap(0.0, 0.0, doppler_hz),
                WattersonTap(delta * 1e-3, 0.0, doppler_hz),
            )
        prof = ChannelProfile(f"{delta}ms", taps)
        ber = []
        for ebn0 in ebn0_grid:
            bits = rng.integers(0, 2, nbits)
            tx = modem.modulate(bits)
            ch = WattersonChannel(prof, fs=modem.fs, rng=rng)
            faded = ch.apply(tx)
            rx = cs.add_awgn(faded, modem.ebn0_to_snr4k_db(ebn0), fs=modem.fs, rng=rng)
            r = _matched_filter_symbols(modem, rx, nbits)
            g0 = ch._last_gains[0][modem.symbol_sample_indices(nbits)]
            out = (np.real(np.conj(g0) * r) < 0).astype(int)
            ber.append(float(np.mean(out != bits)))
        results[delta] = np.array(ber)
    return results


def run_static_dfe_demo(modem, ebn0_grid, nbits, rng, n_chan=6, delay_ms=2.0):
    """LMS-DFE vs memoryless slicer on a *static* 2-ray channel (frozen taps).

    Shows the delay spread is equalizable: on a time-invariant 2-ray channel
    the LMS-DFE (data-aided preamble, then decision-directed) drives the ISI
    floor down toward the AWGN level, where the memoryless slicer stays floored.
    Restricted to the SNR range where LMS converges — the stub diverges at low
    SNR (error propagation), which is exactly why the Phase 1 modem uses RLS and
    why fast-fading tracking is deferred to Phase 1/2 (docs/design.md §4.2).
    Averaged over ``n_chan`` random static realizations for a smooth curve.
    """
    prof = ChannelProfile(
        "static_2ray",
        (WattersonTap(0.0, 0.0, 0.0), WattersonTap(delay_ms * 1e-3, 0.0, 0.0)),
    )
    ber_mem, ber_dfe = [], []
    n_train = nbits // 4
    for ebn0 in ebn0_grid:
        mem, dfe = [], []
        for _ in range(n_chan):
            bits = rng.integers(0, 2, nbits)
            tx = modem.modulate(bits)
            ch = WattersonChannel(prof, fs=modem.fs, rng=rng)
            faded = ch.apply(tx)
            rx = cs.add_awgn(faded, modem.ebn0_to_snr4k_db(ebn0), fs=modem.fs, rng=rng)
            r = _matched_filter_symbols(modem, rx, nbits)
            g0 = ch._last_gains[0][modem.symbol_sample_indices(nbits)]
            mem.append(np.mean((np.real(np.conj(g0) * r) < 0).astype(int) != bits))
            train = (1 - 2 * bits[:n_train]).astype(float)
            res = LMSDFE(n_ff=15, n_fb=6, mu=0.006, decision_delay=7).equalize(
                r, training=train
            )
            payload = slice(n_train + 2000, nbits)
            dfe.append(np.mean(res.bits[payload] != bits[payload]))
        ber_mem.append(float(np.mean(mem)))
        ber_dfe.append(float(np.mean(dfe)))
    return np.array(ber_mem), np.array(ber_dfe)


def verdict(measured, theory):
    """Per-point pass if within REL_TOL (log space) or ABS_TOL of theory."""
    ok = []
    for m, t in zip(measured, theory):
        ok.append(abs(m - t) <= max(REL_TOL * t, ABS_TOL))
    return ok


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--bits", type=int, default=200_000, help="bits per SNR point")
    ap.add_argument("--seed", type=int, default=2024)
    ap.add_argument("--outdir", type=Path, default=Path("results"))
    args = ap.parse_args(argv)

    args.outdir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(args.seed)
    modem = BPSKModem(sps=4, span=10, beta=0.35, symbol_rate=2400.0)

    # --- reference curves -------------------------------------------------- #
    awgn_grid = np.arange(0, 11, 2.0)
    ray_grid = np.arange(0, 26, 5.0)

    print("Running AWGN BPSK sweep...")
    awgn_ber = run_awgn(modem, awgn_grid, args.bits, rng)
    awgn_th = awgn_ber_theory(awgn_grid)
    awgn_ok = verdict(awgn_ber, awgn_th)

    print("Running flat-Rayleigh BPSK sweep...")
    ray_ber = run_flat_rayleigh(modem, ray_grid, args.bits, rng)
    ray_th = rayleigh_ber_theory(ray_grid)
    ray_ok = verdict(ray_ber, ray_th)

    print("Running multipath ISI-floor demonstration...")
    demo_bits = min(args.bits, 80_000)
    isi_grid = np.arange(0, 31, 5.0)
    isi_deltas = [0.0, 1.0, 2.0, 7.0]  # flat, moderate, poor, disturbed delays
    isi_floor = run_isi_floor_demo(modem, isi_deltas, isi_grid, demo_bits, rng)

    print("Running static-channel DFE demonstration...")
    dfe_grid = np.arange(10, 26, 5.0)  # LMS converged range
    dfe_bits = min(args.bits, 40_000)
    dfe_mem, dfe_dfe = run_static_dfe_demo(modem, dfe_grid, dfe_bits, rng)

    # --- plots ------------------------------------------------------------- #
    _plot_ber(
        args.outdir / "ber_awgn.png",
        "BPSK over AWGN — simulator vs theory",
        [
            (awgn_grid, awgn_th, "theory 0.5·erfc(√(Eb/N0))", "-", None),
            (awgn_grid, awgn_ber, "simulator", "o", None),
        ],
    )
    _plot_ber(
        args.outdir / "ber_flat_rayleigh.png",
        "BPSK over flat Rayleigh (coherent) — simulator vs theory",
        [
            (ray_grid, ray_th, "theory 0.5·(1−√(γ̄/(1+γ̄)))", "-", None),
            (ray_grid, ray_ber, "simulator (genie CSI)", "o", None),
        ],
    )
    _plot_ber(
        args.outdir / "ber_isi_floor.png",
        "ISI floor vs delay spread (memoryless slicer, genie phase, 30 Hz)",
        [
            (isi_grid, rayleigh_ber_theory(isi_grid), "flat Rayleigh theory", "-", None),
        ]
        + [
            (
                isi_grid,
                isi_floor[d],
                ("flat (0 ms, no ISI)" if d == 0.0 else f"2-ray Δτ = {d} ms"),
                "o",
                None,
            )
            for d in isi_deltas
        ],
    )
    _plot_ber(
        args.outdir / "ber_static_dfe.png",
        "Static 2-ray (2 ms) — LMS-DFE removes the ISI floor",
        [
            (dfe_grid, dfe_mem, "memoryless slicer (ISI floor)", "s", None),
            (dfe_grid, dfe_dfe, "LMS-DFE stub", "o", None),
        ],
    )

    # --- summary ----------------------------------------------------------- #
    passed = all(awgn_ok) and all(ray_ok)
    summary = {
        "config": {
            "bits_per_point": args.bits,
            "seed": args.seed,
            "modem": {
                "sps": modem.sps,
                "span": modem.span,
                "beta": modem.beta,
                "symbol_rate": modem.symbol_rate,
                "fs": modem.fs,
            },
            "rel_tol": REL_TOL,
            "abs_tol": ABS_TOL,
        },
        "awgn": _curve_dict(awgn_grid, awgn_ber, awgn_th, awgn_ok),
        "flat_rayleigh": _curve_dict(ray_grid, ray_ber, ray_th, ray_ok),
        "isi_floor": {
            "ebn0_db": isi_grid.tolist(),
            "delta_ms": isi_deltas,
            "ber": {str(d): isi_floor[d].tolist() for d in isi_deltas},
        },
        "static_dfe": {
            "ebn0_db": dfe_grid.tolist(),
            "ber_memoryless": dfe_mem.tolist(),
            "ber_lms_dfe": dfe_dfe.tolist(),
        },
        "acceptance_passed": bool(passed),
    }
    (args.outdir / "ber_summary.json").write_text(json.dumps(summary, indent=2))

    _print_report(awgn_grid, awgn_ber, awgn_th, awgn_ok, "AWGN")
    _print_report(ray_grid, ray_ber, ray_th, ray_ok, "Flat Rayleigh")
    print(f"\nPlots + summary written to {args.outdir}/")
    print(f"ACCEPTANCE: {'PASS' if passed else 'FAIL'}")
    return 0 if passed else 1


def _curve_dict(grid, ber, theory, ok):
    return {
        "ebn0_db": grid.tolist(),
        "ber_measured": [float(x) for x in ber],
        "ber_theory": [float(x) for x in theory],
        "within_tol": [bool(x) for x in ok],
    }


def _plot_ber(path, title, series):
    fig, ax = plt.subplots(figsize=(7, 5))
    for x, y, label, marker, _ in series:
        y = np.asarray(y, float).copy()
        y[y <= 0] = np.nan  # log scale can't show zero-error points
        style = "-" + marker if marker in ("o", "s", "^") else marker
        ax.semilogy(x, y, style, label=label, markersize=6)
    ax.set_xlabel("Eb/N0 (dB)")
    ax.set_ylabel("BER")
    ax.set_title(title)
    ax.grid(True, which="both", alpha=0.3)
    ax.legend()
    fig.tight_layout()
    fig.savefig(path, dpi=120)
    plt.close(fig)


def _print_report(grid, ber, theory, ok, name):
    print(f"\n{name} BER vs theory:")
    print(f"  {'Eb/N0':>6} {'measured':>12} {'theory':>12} {'ok':>4}")
    for g, m, t, o in zip(grid, ber, theory, ok):
        print(f"  {g:6.1f} {m:12.3e} {t:12.3e} {'Y' if o else 'N':>4}")


if __name__ == "__main__":
    sys.exit(main())
