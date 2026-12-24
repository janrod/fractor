"""Where, if anywhere, does T/2 beat symbol-spaced on the *deployed* BPSK station waveform?

A first sweep at echo amplitude 0.7 / 12 dB found both receivers at 100% across every
fractional delay: BPSK r1/2 is a much stronger code than the 16-QAM r7/8 the sound-card bench
resonated at (docs/bench_results/soundcard_frac_spaced.md), and it simply absorbs the loss. So
the question is not "does T/2 win" but "at what stress does the symbol-grid resonance become
visible on *this* waveform, and is that stress anywhere near the field operating point".

This probes the (echo amplitude × SNR) plane at a half-symbol delay — the resonant case — with
an integer-delay control at the same amplitude, so a difference can be attributed to *where the
echo falls* rather than to the echo's presence. Reports delivery for both receivers.

    python scripts/run_frac_spaced_station_probe.py --trials 8
"""
import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[_v] = "1"

import numpy as np  # noqa: E402

from scripts.run_frac_spaced_station import make_phy, trial  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--trials", type=int, default=8)
    ap.add_argument("--n-taps", type=int, default=2)
    ap.add_argument("--amps", type=float, nargs="*", default=[0.85, 0.95, 1.0])
    ap.add_argument("--snrs", type=float, nargs="*", default=[4.0, 6.0, 9.0])
    ap.add_argument("--delays", type=float, nargs="*", default=[0.5, 1.0])
    ap.add_argument("--seed", type=int, default=999)
    ap.add_argument("--out", default="results/frac_spaced_station_probe.json")
    args = ap.parse_args(argv)

    ota, code = make_phy(args.n_taps)
    sps = ota.pm.sps
    msg = np.random.default_rng(args.seed).integers(0, 2, code.k)

    print(f"deployed BPSK r1/2, n_taps={args.n_taps} (auto), sps={sps}, "
          f"{args.trials} trials/point")
    print(f"{'amp':>5} {'SNR':>6} {'delay':>6} {'sym-spaced':>11} {'T/2':>7}")
    rows = []
    for amp in args.amps:
        for snr in args.snrs:
            for d in args.delays:
                ss = fs = 0
                for t in range(args.trials):
                    r = np.random.default_rng(args.seed + 7919 * t)
                    a, b = trial(ota, code, msg, d, amp, snr, sps, r)
                    ss += a
                    fs += b
                rows.append({"amp": amp, "snr_db": snr, "delay_symbols": d,
                             "ss": ss, "fs": fs, "trials": args.trials})
                print(f"{amp:>5.2f} {snr:>6.1f} {d:>6.2f} "
                      f"{ss}/{args.trials:<9} {fs}/{args.trials}")
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(
        {"n_taps": args.n_taps, "trials": args.trials, "rows": rows}, indent=2))
    print(f"\n-> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
