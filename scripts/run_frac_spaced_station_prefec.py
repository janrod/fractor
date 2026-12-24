"""Pre-FEC: does the deployed BPSK waveform's equalizer resonate at fractional delay?

The delivery sweep (``run_frac_spaced_station.py``) found both receivers at 100% across every
fractional delay at echo amp 0.7 / 12 dB. That answers "does the *link* care" but not "does the
equalizer resonate" — a rate-1/2 LDPC can absorb a lot of pre-FEC loss, and a margin the code
is currently spending is still margin the link does not have at the edge.

So this puts the equalizer on trial instead of the code, exactly as ``run_frac_spaced_proof.py``
does for the abstract case: it reads ``channel_llr`` — the first-iteration coded-bit LLRs,
straight off the equalizer, before any decoder feedback — hard-decides them, and reports
**pre-FEC coded BER** against the true codeword. One turbo iteration, so no decoder feedback
can launder the difference.

Interpreting it: a symbol-spaced receiver whose pre-FEC BER spikes at half-symbol delays and
dips at integer ones is resonating on the symbol grid. A T/2 receiver that is flat across delay
has removed it. Whether that matters at the *field* operating point is the delivery sweep's
question, and the two together are the answer.

    python scripts/run_frac_spaced_station_prefec.py --trials 6 --snr-db 8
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
from scripts.run_frac_spaced_station import (  # noqa: E402
    LEAD_SAMPLES, awgn_sigma, two_path)


def make_phy(n_taps: int, n_turbo: int = 1):
    """The station waveform with the turbo loop cut to ``n_turbo`` — the equalizer on trial."""
    code = LDPCCode.from_802_11n("1/2")
    il = Interleaver(code.n, seed=1)
    dec = BPDecoder(code.H, max_iter=1, alpha=0.8)
    ota = OTALink(TurboLink(code, il, dec,
                            TurboLinkConfig(n_taps=n_taps, n_turbo=n_turbo, auto_taps=True)),
                  PassbandModem(), OTALinkConfig(ls=16, m=16))
    return ota, code


def prefec_ber(llr: np.ndarray, coded: np.ndarray) -> float:
    """Hard-decide equalizer LLRs and compare to the true codeword.

    The sign convention is read off the data rather than assumed: whichever polarity gives the
    lower error rate is the convention, and a genuinely broken receiver sits at ~0.5 either way.
    """
    hard = (llr < 0).astype(int)
    e = float(np.mean(hard != coded))
    return min(e, 1.0 - e)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--trials", type=int, default=6)
    ap.add_argument("--snr-db", type=float, default=2.0,
                    help="SNR@4k in dB (project convention)")
    ap.add_argument("--echo-amp", type=float, default=0.9)
    ap.add_argument("--n-taps", type=int, default=2)
    ap.add_argument("--delays", type=float, nargs="*",
                    default=[0.0, 0.25, 0.5, 0.75, 1.0, 1.25, 1.5])
    ap.add_argument("--seed", type=int, default=4242)
    ap.add_argument("--out", default="results/frac_spaced_station_prefec.json")
    args = ap.parse_args(argv)

    ota, code = make_phy(args.n_taps)
    sps = ota.pm.sps
    rng = np.random.default_rng(args.seed)
    msg = rng.integers(0, 2, code.k)
    coded = np.asarray(code.encode(msg)).astype(int)

    print(f"deployed BPSK, n_taps={args.n_taps}, echo amp {args.echo_amp}, "
          f"SNR {args.snr_db} dB, {args.trials} trials/point — PRE-FEC coded BER")
    print(f"{'delay (T)':>10} {'symbol-spaced':>15} {'T/2':>10} {'ratio':>8}")
    rows = []
    for d in args.delays:
        ss, fs = [], []
        for t in range(args.trials):
            r = np.random.default_rng(args.seed + 104729 * t)
            audio, meta = ota.transmit(msg)
            faded = two_path(audio, d, args.echo_amp, sps)
            sigma = awgn_sigma(faded, args.snr_db)
            rx = np.concatenate([sigma * r.standard_normal(LEAD_SAMPLES),
                                 faded + sigma * r.standard_normal(faded.size)])
            for fn, acc in ((ota.receive, ss), (ota.receive_fs, fs)):
                try:
                    res, _ = fn(rx, meta)
                    acc.append(prefec_ber(res.channel_llr, coded))
                except Exception:
                    acc.append(0.5)
        a, b = float(np.mean(ss)), float(np.mean(fs))
        rows.append({"delay_symbols": d, "ss_ber": a, "fs_ber": b})
        print(f"{d:>10.2f} {a:>15.4f} {b:>10.4f} {(a / max(b, 1e-9)):>8.2f}x")

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(
        {"n_taps": args.n_taps, "snr_db": args.snr_db, "echo_amp": args.echo_amp,
         "trials": args.trials, "rows": rows}, indent=2))
    print(f"\n-> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
