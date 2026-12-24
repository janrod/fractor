#!/usr/bin/env python3
"""Does the acknowledgement-state clear cost delivered bytes? (PRD option B, the measurement)

`prd_chase_ack_clear_2026-09-22.md` gates **measuring** a narrowed eviction. This is that
measurement, and it needs a harness the existing D4 one deliberately is not:
`run_chase_burst_shape.py` says so in its own docstring — *"this burst is all-DATA, so no
acknowledgement state exists here at all"* — because the clear fires in
:meth:`arq.link.AdaptiveLink.transmit`, and D4's receiving arm only ever calls ``receive``.
**The clear never fires there.** D4 measured "repeats must be bit-identical"; this measures
the clear.

## The scenario, which is where the cost actually lives

The clear cannot fire when nothing is delivered — a total loss keys one unchanging signature.
It fires on a **partial** success, and that is also when the peer re-cuts:

1. the receiver decodes *some* frames of a burst, so its cumulative frontier advances by ``d``;
2. it acknowledges, which moves ``(ack_seq, seq)`` and clears **every** accumulator;
3. the sender re-cuts from the new frontier, so the frame that sat at slot ``s`` comes back,
   **bit-identical**, at slot ``s - d``.

Step 2 throws away exactly the soft information step 3 was about to complete. That is the
26–90% of already-bit-identical repeats the PRD measured being discarded.

## Arms — four, all on identical frames, slots, audio and noise draws

* ``no_ack``       the receiver never acknowledges, so the clear never fires. **Upper bound.**
* ``evict_all``    today's shipped behaviour.
* ``evict_covered`` drop the accumulators the advance covers, re-index the survivors by ``d``.
* ``evict_none``   never clear on the signature.

**``evict_none`` is expected to LOSE, and that is the point of including it.** With the peer
re-cutting, an un-re-indexed accumulator sits at the wrong slot and cross-sums; the CRC
catches it, so the cost is a wasted combine and a retransmit rather than corruption. An arm
that can only lose is how you tell a real mechanism from a hopeful one.

    python3 scripts/run_chase_ack_clear.py --grid -5 -6 --seeds 40 --jobs 3

Instrument plus a receiver-only, default-off option. Proposes no default change.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np                                            # noqa: E402

from arq.frame import Frame, FrameType                        # noqa: E402
from arq.link import AdaptiveLink                             # noqa: E402
from channel_sim.profiles import make_profile                 # noqa: E402

PAYLOAD_B = 40
ARMS = ("no_ack", "evict_all", "evict_covered", "evict_none")


def _frames(base: int, n_total: int, rng_payloads: list[bytes],
            hold_shape: bool = False) -> list[Frame]:
    """The sender's burst, re-cut from cumulative frontier ``base``.

    Slot *i* carries frame ``base + i``. Payloads are fixed per sequence number, so a frame
    that reappears after a re-cut is **bit-identical apart from its slot** — the precondition
    Chase needs, and the thing the clear then discards.
    """
    n = n_total - base
    # `burst_len` rides INSIDE the frame, so a re-cut that shortens the burst changes the
    # codeword -- and then Chase cannot combine for a reason that has nothing to do with the
    # clear. `hold_shape` announces a constant `burst_len`, which makes a repeat BIT-IDENTICAL
    # apart from its slot and isolates the clear as the only remaining obstacle. Running both
    # configurations is what separates "the clear costs" from "the reshape costs".
    announced = n_total if hold_shape else n
    return [Frame(FrameType.DATA, seq=base + i, payload=rng_payloads[base + i],
                  snr_q=0, burst_len=announced, end_of_turn=(i == n - 1))
            for i in range(n)]


def _ack(frontier: int) -> Frame:
    return Frame(FrameType.ACK, seq=0, ack_seq=frontier, snr_q=0, burst_len=1)


def _run_seed(job) -> dict:
    snr4k_db, seed, looks, burst_n, channel, hold_shape = job
    rng = np.random.default_rng(10_000 + seed)
    payloads = [bytes(rng.integers(0, 256, size=PAYLOAD_B).tolist()) for _ in range(burst_n)]

    tx = AdaptiveLink(adaptive=False, chase=True)
    chans = [make_profile(channel, fs=tx.fs, snr4k_db=snr4k_db, seed=1_000_003 * seed + i)
             for i in range(looks)]

    out = {"snr4k_db": snr4k_db, "seed": seed, "looks": looks, "burst_n": burst_n,
           "channel": channel, "hold_shape": hold_shape,
           "offered_bytes": burst_n * PAYLOAD_B}

    for arm in ARMS:
        mode = {"no_ack": "all", "evict_all": "all",
                "evict_covered": "covered", "evict_none": "none"}[arm]
        rx = AdaptiveLink(adaptive=False, chase=True, chase_evict=mode)
        got: dict[int, bytes] = {}
        frontier = 0
        for i in range(looks):
            # The sender re-cuts from the frontier the receiver has acknowledged. Every arm
            # sees the SAME audio for the same (frontier, look) and the same noise draw, so
            # the arms differ only in what the receiver keeps.
            burst = _frames(frontier, burst_n, payloads, hold_shape)
            if not burst:
                break
            audio = tx.transmit(burst)[0]
            heard, _snr, _used = rx.receive(chans[i](audio), len(burst), idle=False)
            for f in heard:
                if f is not None:
                    got[f.seq] = f.payload
            new_frontier = frontier
            while new_frontier in got:
                new_frontier += 1
            if arm != "no_ack" and new_frontier != frontier:
                rx.transmit([_ack(new_frontier)])     # fires the clear under `mode`
            frontier = new_frontier
        out[arm] = {"delivered_bytes": sum(len(p) for p in got.values()),
                    "delivered_frames": len(got),
                    "combines": int(rx.combines),
                    "chase_evictions": int(rx.chase_evictions)}
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--grid", nargs="*", type=float, default=[-4.5, -5.0, -6.0])
    ap.add_argument("--seeds", type=int, default=40)
    ap.add_argument("--looks", type=int, default=4)
    ap.add_argument("--burst", type=int, default=4)
    ap.add_argument("--channel", default="awgn4k")
    ap.add_argument("--hold-shape", action="store_true",
                    help="announce a constant burst_len across re-cuts, so a repeat is "
                         "bit-identical and the CLEAR is the only obstacle left")
    ap.add_argument("--jobs", type=int, default=1, help="BUDGET ACROSS AGENTS")
    ap.add_argument("--out", default="results/chase_ack_clear.json")
    args = ap.parse_args()

    print(f"arms: {' | '.join(ARMS)}   burst={args.burst} looks={args.looks} "
          f"seeds={args.seeds} channel={args.channel} "
          f"shape={'HELD (repeats bit-identical)' if args.hold_shape else 're-cut'}")
    rows = []
    for snr in args.grid:
        jobs = [(snr, s, args.looks, args.burst, args.channel, args.hold_shape)
                for s in range(args.seeds)]
        if args.jobs > 1:
            import multiprocessing as mp
            with mp.Pool(processes=args.jobs, maxtasksperchild=1) as pool:
                rows += pool.map(_run_seed, jobs)
        else:
            rows += [_run_seed(j) for j in jobs]

    print(f"\n{'SNR@4k':>7} {'offered':>8} " + " ".join(f"{a:>14}" for a in ARMS))
    summary = []
    for snr in args.grid:
        r = [x for x in rows if x["snr4k_db"] == snr]
        offered = sum(x["offered_bytes"] for x in r)
        cells = {a: sum(x[a]["delivered_bytes"] for x in r) for a in ARMS}
        ev = {a: sum(x[a]["chase_evictions"] for x in r) for a in ARMS}
        print(f"{snr:>7.1f} {offered:>8} " + " ".join(f"{cells[a]:>14}" for a in ARMS))
        summary.append({"snr4k_db": snr, "offered": offered,
                        "delivered": cells, "evictions": ev})
    print("\nchase_evictions (accumulators destroyed):")
    for s in summary:
        print(f"{s['snr4k_db']:>7.1f} " + " ".join(f"{s['evictions'][a]:>14}" for a in ARMS))

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps({"summary": summary, "rows": rows}, indent=2))
    print(f"\nwrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
