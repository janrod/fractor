"""Does T/2 help the *deployed* BPSK station waveform, and where?

The fractionally-spaced receiver was proven on the QAM ladder and on real sound cards
(docs/bench_results/soundcard_frac_spaced.md: 0/24 vs 22/24 under a half-symbol echo). The
station that actually flies runs a different link — ``TurboLink`` BPSK r1/2 through
``OTALink``/``PassbandModem`` — so that result does not transfer by assertion. This measures
it on the waveform the radio will emit, through the real acquisition / CFO / matched-filter
chain, with the echo injected in the **audio** domain where a real path puts it.

Method: the station's own ``make_phy()``; one frame per trial; a two-path channel
``y(t) = x(t) + a·x(t − d·T)`` with the delay ``d`` swept in *symbols* across integer and
half-symbol values; AWGN at a fixed SNR@4k (the project convention). The same received audio is decoded twice — symbol
spaced (``OTALink.receive``) and T/2 (``OTALink.receive_fs``) — so the channel, noise and
acquisition are identical and only the equalizer front end differs. Reports frame error rate
over ``--trials`` seeds per delay.

The station pins ``n_taps=2`` (right for a flat bench path, and what flew at 6 m); ``--n-taps``
re-runs the sweep at a wider tap budget, because a tap support shorter than the echo is a
different failure from the fractional-delay resonance and the two must not be confused.

    python scripts/run_frac_spaced_station.py --trials 12 --snr-db 12
    python scripts/run_frac_spaced_station.py --trials 12 --snr-db 12 --n-taps 8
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

from fec.bp_decoder import BPDecoder  # noqa: E402
from fec.interleaver import Interleaver  # noqa: E402
from fec.ldpc import LDPCCode  # noqa: E402
from modem.otalink import OTALink, OTALinkConfig  # noqa: E402
from modem.passband import PassbandModem  # noqa: E402
from modem.turbo_link import TurboLink, TurboLinkConfig  # noqa: E402

FS = 48000.0
LEAD_SAMPLES = 4000  # leading silence, so the SNR estimator has a noise gap


def make_phy(n_taps: int):
    """The station's E2 waveform, with the receive tap budget as the only knob."""
    code = LDPCCode.from_802_11n("1/2")
    il = Interleaver(code.n, seed=1)
    dec = BPDecoder(code.H, max_iter=30, alpha=0.8)
    ota = OTALink(TurboLink(code, il, dec,
                            TurboLinkConfig(n_taps=n_taps, n_turbo=8, auto_taps=True)),
                  PassbandModem(), OTALinkConfig(ls=16, m=16))
    return ota, code


def two_path(audio, delay_symbols, amp, sps):
    """x(t) + amp·x(t − delay_symbols·T), delayed by fractional-sample interpolation."""
    d = delay_symbols * sps
    idx = np.arange(audio.size)
    echo = np.interp(idx - d, idx, audio, left=0.0, right=0.0)
    return audio + amp * echo


def awgn_sigma(signal, snr4k_db, fs=FS):
    """Noise sigma for ``snr4k_db`` in the 4 kHz reference band, project convention.

    Matches ``radio.tnc.make_hf_channel``: real passband audio at ``fs`` spreads its noise
    over ``fs/2`` of bandwidth, so hitting a 4 kHz-referenced SNR needs the extra
    ``(fs/2)/4000`` factor — 7.78 dB at 48 kHz. Omitting it (the first version of this
    harness did) quietly measures ~8 dB easier than the label claims. Signal power is taken
    over the *active* samples so leading silence does not deflate it.
    """
    active = signal[np.abs(signal) > 1e-9]
    p = float(np.mean(active ** 2)) if active.size else float(np.mean(signal ** 2))
    return float(np.sqrt((p / 10 ** (snr4k_db / 10.0)) * (fs / 2.0) / 4000.0))


def trial(ota, code, msg, delay, amp, snr_db, sps, rng):
    """One frame through the two-path channel, decoded both ways. Returns (ss_ok, fs_ok)."""
    audio, meta = ota.transmit(msg)
    faded = two_path(audio, delay, amp, sps)
    sigma = awgn_sigma(faded, snr_db)
    noisy = faded + sigma * rng.standard_normal(faded.size)
    rx = np.concatenate([sigma * rng.standard_normal(LEAD_SAMPLES), noisy])

    def ok(fn):
        try:
            res, _ = fn(rx, meta)
        except Exception:
            return False
        return bool(res.converged) and not np.any(res.message_bits != msg)

    return ok(ota.receive), ok(ota.receive_fs)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--trials", type=int, default=12, help="frames per delay point")
    ap.add_argument("--snr-db", type=float, default=6.0,
                    help="SNR@4k in dB (project convention)")
    ap.add_argument("--echo-amp", type=float, default=0.7,
                    help="second-path amplitude (0.7 = the sound-card bench's headline point)")
    ap.add_argument("--n-taps", type=int, default=2,
                    help="receive tap budget; 2 is what the station pins today")
    ap.add_argument("--delays", type=float, nargs="*",
                    default=[0.0, 0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0])
    ap.add_argument("--seed", type=int, default=12345)
    ap.add_argument("--out", default="results/frac_spaced_station.json")
    args = ap.parse_args(argv)

    ota, code = make_phy(args.n_taps)
    sps = ota.pm.sps
    rng = np.random.default_rng(args.seed)
    msg = rng.integers(0, 2, code.k)

    print(f"station BPSK r1/2, n_taps={args.n_taps} (auto), sps={sps}, "
          f"echo amp {args.echo_amp}, SNR {args.snr_db} dB, {args.trials} trials/point")
    print(f"{'delay (T)':>10} {'symbol-spaced':>15} {'T/2':>10}   delivered/trials")
    rows = []
    for d in args.delays:
        ss = fs = 0
        for t in range(args.trials):
            r = np.random.default_rng(args.seed + 1000 * t + int(d * 100))
            a, b = trial(ota, code, msg, d, args.echo_amp, args.snr_db, sps, r)
            ss += a
            fs += b
        rows.append({"delay_symbols": d, "ss_delivered": ss, "fs_delivered": fs,
                     "trials": args.trials})
        print(f"{d:>10.2f} {ss/args.trials:>15.2f} {fs/args.trials:>10.2f}"
              f"   {ss}/{args.trials} vs {fs}/{args.trials}")

    out = {"n_taps": args.n_taps, "snr_db": args.snr_db, "echo_amp": args.echo_amp,
           "trials": args.trials, "sps": sps, "rows": rows}
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(out, indent=2))
    tot_ss = sum(r["ss_delivered"] for r in rows)
    tot_fs = sum(r["fs_delivered"] for r in rows)
    n = args.trials * len(rows)
    print(f"\ntotal: symbol-spaced {tot_ss}/{n}, T/2 {tot_fs}/{n}  -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
