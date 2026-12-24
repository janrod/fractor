#!/usr/bin/env python3
"""Does two-look Chase combining transfer to the deployed rung-3 AdaptiveLink path?

TASK 2.x-a (docs/archive/todo_from_review_2026-08-29.md). RESULTS.md records a
5/6-at-(-5/-6 dB) two-look Chase delivery figure, but that was measured on the
`TurboLink`/`ChaseRx` path (modem/tests/test_turbo_link_fs.py), NOT the deployed
`arq.link.AdaptiveLink` rung-3 anchor path that a live station flies. The two differ by
the ~16 % ladder-vs-deployed framing gap CLAUDE.md flags (turbo-bpsk-803bps vs the
693.5 bps hand-built link the field station once ran), and by the whole
acquisition/CFAR-feed machinery AdaptiveLink wraps around the PHY.

This harness measures Chase on the FLOWN path only: build an `AdaptiveLink` pinned to the
anchor (rung 3, coherent BPSK r1/2), transmit ONE DATA frame, pass it through the calibrated
AWGN@4k channel (channel_sim.profiles.make_profile) at two INDEPENDENT noise draws of the
SAME codeword -- the bit-identical retransmit that M8's single-frame / total-loss regime
makes verbatim, the honest Chase domain (no live snr_q/command churn). Then:

  * solo   -- decode look 1 alone (the single-look floor);
  * chase2 -- feed look 1 (fails -> its channel_llr accumulates in link._combiners),
              then feed the identical look 2 -> the combiner sums and re-decodes.

det vs deliver reported separately (an acquisition/decode that returns bits vs a CRC-valid
Frame). The instruments that answer the *diagnosis* -- is a non-transfer (a) the feed
threshold starving the faded-look CFAR, (b) the combiner never fed (channel_llr None, the
historical dead-code bug), or (c) the combine genuinely not closing on this waveform:

  * fed_frac    -- fraction of failed look-1 receptions that actually fed the combiner
                   (cfar_ratio >= feed_k, feed_k = --acq-gate or ACQ_GATE_K_RECOMMENDED=30);
  * combine_frac-- fraction of trials where look 2 produced a genuine LLR sum (combines>0);
  * cfar stats  -- min/median/max of the look-1 CFAR ratio, vs feed_k (the (a) diagnosis).

Evidence class: sim / passband-sim (real acquisition + passband chain, calibrated AWGN@4k;
no fading unless --channel says so). BLAS pinned; foreground; writes results/chase_transfer.json.

Usage:  scripts/run_chase_transfer.py [--seeds N] [--grid ...] [--channel awgn4k] [--acq-gate K]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

# Pin BLAS threads before numpy (CLAUDE.md measurement discipline).
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402

from arq.frame import Frame, FrameType  # noqa: E402
from arq.link import ACQ_GATE_K_RECOMMENDED, AdaptiveLink  # noqa: E402
from channel_sim.profiles import make_profile  # noqa: E402


def _data_frame(k_bytes: int, rng: np.random.Generator) -> Frame:
    """A DATA frame with seq==0 (so no SACK-clear path fires) and a random payload."""
    return Frame(FrameType.DATA, seq=0,
                 payload=bytes(rng.integers(0, 256, size=k_bytes).tolist()),
                 snr_q=0)


def _delivered(heard: list) -> bool:
    return any(f is not None for f in heard)


def measure_point(snr4k_db: float, *, seeds: int, channel: str,
                  acq_gate_k: float | None, payload_bytes: int = 40) -> dict:
    """Solo vs two-look Chase on the AdaptiveLink anchor at one SNR@4k point.

    Each seed: build one DATA frame, transmit it ONCE (bit-identical retransmit == the
    same audio re-noised), draw two independent AWGN@4k looks, then run three receivers:
      * a fresh solo link on look 1 (single-look floor);
      * a fresh chase link fed look 1 then the identical look 2 (the combine);
    all with chase ENABLED on the chase link. The feed threshold is exactly the flown
    default (feed_k = acq_gate_k or ACQ_GATE_K_RECOMMENDED).
    """
    feed_k = acq_gate_k if acq_gate_k is not None else ACQ_GATE_K_RECOMMENDED

    solo_deliver = 0
    chase_deliver = 0
    look2_solo_deliver = 0          # best-of-two control: does look 2 alone ever deliver?
    fed = 0                          # failed look-1 receptions that fed the combiner
    combined = 0                     # trials where look 2 produced a genuine LLR sum
    combine_helped = 0               # trials: solo failed, chase delivered (the real gain)
    cfars: list[float] = []

    # A reference link just to get anchor geometry (k, fs) and build the one frame/audio.
    ref = AdaptiveLink(adaptive=False, chase=True, acq_gate_k=acq_gate_k)

    for s in range(seeds):
        rng = np.random.default_rng(1000 + s)
        frame = _data_frame(payload_bytes, rng)
        audio, _rung = ref.transmit([frame])
        # Two INDEPENDENT noise draws of the SAME transmitted audio (bit-identical repeat).
        ch1 = make_profile(channel, fs=ref.fs, snr4k_db=snr4k_db, seed=2 * s + 1)
        ch2 = make_profile(channel, fs=ref.fs, snr4k_db=snr4k_db, seed=2 * s + 2)
        rx1 = ch1(audio)
        rx2 = ch2(audio)

        # --- solo: look 1 alone, fresh link (no combining state) ---
        solo = AdaptiveLink(adaptive=False, chase=True, acq_gate_k=acq_gate_k)
        h1, _snr1, _u1 = solo.receive(rx1, 1, idle=False)
        solo_ok = _delivered(h1)
        solo_deliver += solo_ok
        # the look-1 CFAR ratio (from last_acq: peak, median, gated)
        peak, med, _gated = solo.last_acq
        cfar1 = float(peak) / max(float(med), 1e-12)
        cfars.append(cfar1)

        # control: does look 2 alone deliver? (best-of-two = solo_ok or look2_ok)
        solo2 = AdaptiveLink(adaptive=False, chase=True, acq_gate_k=acq_gate_k)
        h2c, _snr2, _u2 = solo2.receive(rx2, 1, idle=False)
        look2_solo_deliver += _delivered(h2c)

        # --- chase2: feed look 1, then the identical look 2, on ONE link ---
        chase = AdaptiveLink(adaptive=False, chase=True, acq_gate_k=acq_gate_k)
        hc1, _c1, _cu1 = chase.receive(rx1, 1, idle=False)
        # Was the failed look-1 actually fed to a combiner? (channel_llr present AND
        # cfar>=feed_k). A delivered look-1 pops its accumulator, so only measure feed
        # on the FAILED case -- the case Chase exists for.
        chase1_ok = _delivered(hc1)
        was_fed = (not chase1_ok) and (len(chase._combiners) > 0)
        fed += was_fed
        combines_before = chase.combines
        hc2, _c2, _cu2 = chase.receive(rx2, 1, idle=False)
        did_combine = chase.combines > combines_before
        combined += did_combine
        chase_ok = _delivered(hc2)
        chase_deliver += chase_ok
        if (not solo_ok) and chase_ok:
            combine_helped += 1

    n = float(seeds)
    ca = np.asarray(cfars, dtype=float)
    return {
        "snr4k_db": snr4k_db,
        "seeds": seeds,
        "channel": channel,
        "feed_k": feed_k,
        "solo_deliver": solo_deliver,
        "solo_deliver_rate": solo_deliver / n,
        "look2_solo_deliver": look2_solo_deliver,
        "best_of_two_est": None,  # filled by caller if wanted; kept per-look here
        "chase2_deliver": chase_deliver,
        "chase2_deliver_rate": chase_deliver / n,
        "combine_helped": combine_helped,         # solo failed AND chase delivered
        "fed_failed_frac": fed / n,               # of all seeds; feed among failed look-1
        "combined_frac": combined / n,            # look2 produced a genuine LLR sum
        "cfar_min": float(ca.min()),
        "cfar_median": float(np.median(ca)),
        "cfar_max": float(ca.max()),
        "cfar_below_feed_k_frac": float(np.mean(ca < feed_k)),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seeds", type=int, default=30)
    ap.add_argument("--grid", nargs="*", type=float,
                    default=[-4.0, -5.0, -6.0, -7.0, -8.0])
    ap.add_argument("--channel", default="awgn4k",
                    help="channel_sim.profiles fixture (awgn4k, ccir_poor, ...)")
    ap.add_argument("--acq-gate", type=float, default=None,
                    help="operator CFAR gate k; None = station default (gate off, "
                         "feed_k falls back to ACQ_GATE_K_RECOMMENDED=30)")
    ap.add_argument("--out", default="results/chase_transfer.json")
    args = ap.parse_args(argv)

    print(f"Chase transfer to the deployed rung-3 AdaptiveLink path (anchor BPSK r1/2)")
    print(f"channel={args.channel}  seeds/point={args.seeds}  "
          f"feed_k={args.acq_gate if args.acq_gate is not None else ACQ_GATE_K_RECOMMENDED}"
          f"  (evidence: passband-sim, calibrated AWGN@4k)\n")
    hdr = (f"  {'SNR@4k':>7} {'solo':>7} {'look2':>7} {'chase2':>7} {'helped':>7} "
           f"{'fed*':>6} {'comb':>6} {'cfar[min/med/max]':>22} {'<fk':>5}")
    print(hdr)
    print("  " + "-" * (len(hdr) - 2))

    rows = []
    for snr in args.grid:
        r = measure_point(snr, seeds=args.seeds, channel=args.channel,
                          acq_gate_k=args.acq_gate)
        rows.append(r)
        print(f"  {snr:>+7.1f} "
              f"{r['solo_deliver']:>3}/{r['seeds']:<3} "
              f"{r['look2_solo_deliver']:>3}/{r['seeds']:<3} "
              f"{r['chase2_deliver']:>3}/{r['seeds']:<3} "
              f"{r['combine_helped']:>3}/{r['seeds']:<3} "
              f"{r['fed_failed_frac']:>5.2f} "
              f"{r['combined_frac']:>5.2f} "
              f"{r['cfar_min']:>6.1f}/{r['cfar_median']:>6.1f}/{r['cfar_max']:>6.1f} "
              f"{r['cfar_below_feed_k_frac']:>4.0%}")

    # Verdict scaffolding for the report.
    gain_points = [r for r in rows
                   if r["chase2_deliver"] > r["solo_deliver"] and r["combine_helped"] > 0]
    deepest_gain = min((r["snr4k_db"] for r in gain_points), default=None)
    transfer = bool(gain_points)

    out = {
        "task": "2.x-a chase transfer to AdaptiveLink rung-3 anchor",
        "evidence_class": "passband-sim",
        "path": "arq.link.AdaptiveLink anchor rung 3 (turbo-bpsk-803bps, coherent BPSK r1/2)",
        "regime": "single-frame / total-loss, bit-identical retransmit (M8), seq==0",
        "channel": args.channel,
        "seeds_per_point": args.seeds,
        "feed_k": args.acq_gate if args.acq_gate is not None else ACQ_GATE_K_RECOMMENDED,
        "rows": rows,
        "chase_transfers": transfer,
        "deepest_snr_with_combining_gain": deepest_gain,
        "results_md_reference": "5/6 two-look at SNR@4k -5/-6 dB on the TurboLink/ChaseRx path",
    }
    outp = Path(args.out)
    outp.parent.mkdir(parents=True, exist_ok=True)
    outp.write_text(json.dumps(out, indent=2))
    print(f"\nchase_transfers={transfer}  "
          f"deepest_snr_with_combining_gain={deepest_gain}")
    print(f"wrote {outp}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
