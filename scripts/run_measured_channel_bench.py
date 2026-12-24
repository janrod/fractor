#!/usr/bin/env python3
"""The most faithful channel we can build without transmitting: measured fading
**and** real captured HF noise, together.

Two campaigns measured the two halves separately and each returned a different
kind of answer:

* **Measured fading, AWGN noise** (`measured_vs_gaussian_2026-09-19.md`) — the
  ionosphere's Doppler spectrum is 4-8x a width-matched Gaussian, and it costs
  this modem **nothing measurable**: paired FER difference −0.0020 ± 0.0056.
* **Real noise, no fading** (`real_noise_2026-09-19.md`) — the waterfall barely
  moves, but a **residual error floor** appears above it: 7.5% against AWGN's
  1.0% across the nine dB where AWGN is clean.

Neither says what happens when a frame meets both at once, and there is no
reason to assume the effects add. A deep fade and an impulse are independent
events at the frame level but not at the *bit* level — an impulse landing inside
a fade is exactly when the decoder has least margin — so the interaction is the
question this bench exists to ask.

    python3 scripts/run_measured_channel_bench.py --rungs 3 --snrs -2 0 2 4

**A 2x2, fully paired.** Every cell runs the same frames with the same seeds:
fading {flat, measured} x noise {AWGN, real captured}. The two faded arms share
one fading realisation and the two real-noise arms share one noise slice, so the
difference between any pair is the factor being varied and nothing else. The
flat+AWGN cell is the shipped bench's own condition and is the control every
other cell is read against.

**Evidence class:** `sim`, against **measured fading and real noise**. The fading
is real, the noise is real, the delays are assumed and the modem is simulated.
Nothing was transmitted.
"""
from __future__ import annotations

import argparse
import json
import sys
from itertools import product
from math import comb
from pathlib import Path

import numpy as np
from scipy.signal import hilbert

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from arq.phy import RungLink  # noqa: E402
from channel_sim.awgn import tx_power  # noqa: E402
from channel_sim.measured import MeasuredMultipath, list_processes, load_process  # noqa: E402
from run_real_noise_bench import (  # noqa: E402
    AUDIO_FS,
    extract_noise,
    gaussian_twin,
    noise_power_for_snr4k,
    to_audio,
)

CELLS = ("flat+awgn", "flat+real", "faded+awgn", "faded+real")


def fisher_greater(a: int, n1: int, b: int, n2: int) -> float:
    """One-sided Fisher exact test: is arm 1's failure rate above arm 2's?"""
    tot, N = a + b, n1 + n2
    if tot == 0 or N == 0:
        return 1.0
    return sum(comb(n1, k) * comb(n2, tot - k)
               for k in range(a, min(n1, tot) + 1)) / comb(N, tot)


class _SyntheticFading:
    """A Watterson tap at a chosen spread, for the Doppler axis the corpus lacks.

    **Labelled synthetic on purpose.** Every stored measured process is
    0.716-2.05 Hz — the passive campaign only kept captures with enough
    independent fades to be worth storing, and those are the fast ones — so the
    corpus cannot say whether the fading error floor is a property of *fast*
    fading or of fading in general. That axis matters: the shipped surface is
    measured at `good` 0.1 Hz and `moderate` 0.5 Hz, and 49% of daylight
    channel-time sits above 0.5 Hz (`sounding_diurnal_2026-09-19.md`).

    Uses `channel_sim.watterson.gaussian_doppler_process`, the repo's own
    validated reference generator, so a row driven by this is `sim` in the
    ordinary sense and must never be quoted as measured fading.
    """

    def __init__(self, spread_hz: float, fs: float, seed: int = 0):
        self.spread_hz, self.fs = float(spread_hz), float(fs)
        self._rng = np.random.default_rng(seed)

    def reset(self, start_s: float = 0.0) -> None:
        return None                      # a fresh realisation per frame instead

    def apply(self, analytic: np.ndarray) -> np.ndarray:
        from channel_sim.watterson import gaussian_doppler_process
        g = gaussian_doppler_process(analytic.size, self.fs, self.spread_hz,
                                     rng=self._rng)
        return np.asarray(analytic) * g


def build_fading(process: str, partner: str | None, delay_ms: float):
    """One measured tap, or two at an assumed delay.

    A captured carrier is one tap — real fading, no delay spread — and a flat
    channel flatters the `lean` framing geometry, which trades equalizer
    capability for payload (`measured_surface_2026-09-19.md`). Pairing two
    captures at a CCIR-scale delay puts something back for the equalizer.
    """
    a = load_process(process, AUDIO_FS, on_exhaust="wrap")
    if not partner:
        return a
    b = load_process(partner, AUDIO_FS, on_exhaust="wrap")
    return MeasuredMultipath([a, b], [0.0, delay_ms / 1000.0], AUDIO_FS)


def run_point(rung: int, snr4k_db: float, trials: int, noise_sample,
              process: str, partner: str | None, delay_ms: float,
              seed: int, synthetic_fd: float | None = None) -> dict:
    """One rung at one SNR, all four cells, paired frame by frame."""
    link = RungLink(rung)
    fading = (_SyntheticFading(synthetic_fd, AUDIO_FS, seed) if synthetic_fd
              else build_fading(process, partner, delay_ms))
    errs = {c: 0 for c in CELLS}

    for i in range(trials):
        rng = np.random.default_rng((seed, _v4(rung), int(snr4k_db * 10) + 1000, i))
        bits = rng.integers(0, 2, link.k).astype(int)
        clean = link.transmit_burst([bits])
        p_sig = tx_power(clean)          # PRE-fade, the transmit-power convention (R3)
        target = noise_power_for_snr4k(p_sig, snr4k_db)

        # One fading realisation, shared by both faded cells.
        fading.reset(start_s=float(rng.uniform(0.0, 60.0)))
        faded = np.real(fading.apply(hilbert(clean)))

        # One noise slice and one AWGN draw, each shared by the cells that use it.
        start = int(rng.integers(0, max(1, noise_sample.baseband.size - clean.size)))
        real_bb = noise_sample.baseband[start:start + clean.size]
        if real_bb.size < clean.size:
            real_bb = np.tile(real_bb,
                              int(np.ceil(clean.size / real_bb.size)))[:clean.size]
        noises = {}
        for name, bb in (("real", real_bb), ("awgn", gaussian_twin(clean.size, rng))):
            a = to_audio(bb)
            noises[name] = a * np.sqrt(target / float(np.mean(a ** 2)))

        for fade_name, sig in (("flat", clean), ("faded", faded)):
            for noise_name, nz in noises.items():
                results, _info = link.receive_burst(sig + nz, n_frames=1)
                got = results[0].bits if results else None
                ok = got is not None and np.array_equal(
                    np.asarray(got)[:link.k], bits)
                errs[f"{fade_name}+{noise_name}"] += (not ok)

    out = {"rung": rung, "rung_name": link.name, "snr4k_db": snr4k_db,
           "trials": trials, "source": noise_sample.source,
           "process": (f"SYNTHETIC fd={synthetic_fd:g}Hz" if synthetic_fd else process),
           "synthetic_fd": synthetic_fd, "partner": partner,
           "delay_ms": delay_ms if partner else 0.0,
           "kurtosis": noise_sample.kurtosis}
    for c in CELLS:
        out[f"fer_{c}"] = errs[c] / trials
        out[f"err_{c}"] = errs[c]
    # The interaction: does meeting both cost more than the two costs added?
    d_noise = out["fer_flat+real"] - out["fer_flat+awgn"]
    d_fade = out["fer_faded+awgn"] - out["fer_flat+awgn"]
    d_both = out["fer_faded+real"] - out["fer_flat+awgn"]
    out["interaction"] = round(d_both - (d_noise + d_fade), 4)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rungs", default="3")
    ap.add_argument("--snrs", type=float, nargs="*",
                    default=[-4.0, -2.0, 0.0, 2.0, 4.0])
    ap.add_argument("--trials", type=int, default=40)
    ap.add_argument("--captures", default="results/sounding_24h")
    ap.add_argument("--noise-source", default="r017_tokyo_bpm10",
                    help="capture folder to draw real noise from; the default is "
                         "the most impulsive sample measured (kurtosis 3.22)")
    ap.add_argument("--process", default=None,
                    help="measured fading process; default: the fastest stored")
    ap.add_argument("--synthetic-fd", type=float, default=None,
                    help="use a SYNTHETIC Watterson tap at this 2-sigma spread (Hz) "
                         "instead of a measured process. The stored corpus is all "
                         "0.72-2.05 Hz, so this is the only way to reach the shipped "
                         "profiles' 0.1/0.5 Hz. Rows so driven are plain `sim`.")
    ap.add_argument("--partner", default=None,
                    help="second measured process, as a delayed ray")
    ap.add_argument("--delay-ms", type=float, default=1.0)
    ap.add_argument("--seed", type=int, default=17)
    ap.add_argument("--out", default="results/measured_channel_bench.json")
    args = ap.parse_args(argv)

    wavs = sorted((Path(args.captures) / args.noise_source).glob("*.wav"))
    if not wavs:
        print(f"no capture under {args.captures}/{args.noise_source}", file=sys.stderr)
        return 1
    noise = extract_noise(wavs[0], int(AUDIO_FS * 8))

    procs = sorted(list_processes(), key=lambda p: -p.spread_hz)
    process = args.process or procs[0].name
    fd = next(p.spread_hz for p in procs if p.name == process)

    rungs = [int(r) for r in args.rungs.split(",")]
    label = (f"SYNTHETIC Watterson @ {args.synthetic_fd:g} Hz" if args.synthetic_fd
             else f"{process} @ {fd:.2f} Hz (measured)")
    print(f"2x2 channel: fading {{flat, {label}}} x noise {{AWGN, {noise.source}}}")
    print(f"   noise kurtosis {noise.kurtosis:.2f} (2.00 = complex Gaussian), "
          f"peak/median {noise.peak_over_median_db:.1f} dB")
    if args.partner:
        print(f"   second ray: {args.partner} delayed {args.delay_ms:g} ms")
    print(f"   {len(rungs)} rungs x {len(args.snrs)} SNR x {args.trials} trials, "
          f"every cell paired frame by frame")

    rows = []
    for rung in rungs:
        print(f"\n== rung {rung}")
        print(f"   {'SNR@4k':>7} {'flat+awgn':>10} {'flat+real':>10} "
              f"{'faded+awgn':>11} {'faded+real':>11} {'interact':>9}")
        for snr in args.snrs:
            r = run_point(rung, snr, args.trials, noise, process, args.partner,
                          args.delay_ms, args.seed, args.synthetic_fd)
            rows.append(r)
            print(f"   {snr:>7.1f} {r['fer_flat+awgn']:>10.3f} {r['fer_flat+real']:>10.3f} "
                  f"{r['fer_faded+awgn']:>11.3f} {r['fer_faded+real']:>11.3f} "
                  f"{r['interaction']:>+9.3f}")
            sys.stdout.flush()

    n = args.trials
    print("\npooled over every point:")
    tot = {c: sum(r[f"err_{c}"] for r in rows) for c in CELLS}
    N = len(rows) * n
    for c in CELLS:
        print(f"   {c:<12} {tot[c]:>4}/{N} = {tot[c] / N:.3f}")
    inter = float(np.mean([r["interaction"] for r in rows]))
    se = float(np.std([r["interaction"] for r in rows], ddof=1)
               / np.sqrt(max(len(rows), 1))) if len(rows) > 1 else float("nan")
    print(f"\n   interaction (both − noise − fading): {inter:+.4f} ± {se:.4f}")
    print(f"   faded+real vs flat+awgn: Fisher p = "
          f"{fisher_greater(tot['faded+real'], N, tot['flat+awgn'], N):.2e}")
    print(f"   faded+real vs faded+awgn (the noise effect under fading): p = "
          f"{fisher_greater(tot['faded+real'], N, tot['faded+awgn'], N):.2e}")

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(
        {"evidence": "sim (measured fading + real captured noise)",
         "process": process, "spread_hz": fd, "noise_source": noise.source,
         "kurtosis": noise.kurtosis, "trials": args.trials,
         "pooled": {c: tot[c] for c in CELLS}, "pooled_n": N,
         "interaction_mean": inter, "interaction_se": se,
         "rows": rows}, indent=2))
    print(f"\nwrote {args.out}")
    return 0


def _v4(rung):
    """The rung's v4 index: seeds drawn from it keep the inputs these runs used before the v5 renumbering."""
    from arq.rate_control import V4_RATE_IDX
    return V4_RATE_IDX.get(int(rung), int(rung))


if __name__ == "__main__":
    sys.exit(main())
