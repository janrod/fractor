#!/usr/bin/env python3
"""D4's prior measurement: does holding the burst shape between looks move delivered BYTES?

`docs/reference/prd_pedestal_2026-09-21.md` §D4 asks one question before any wire change is
considered, and the owner gate of 2026-09-22 approved **only** this measurement:

    Run the -5/-6 dB@4k Chase bench (the 0/24-vs-5/6 corpus) with multi-frame bursts and a
    forced burst-shape change between looks, against a control where the shape is held. If
    delivered bytes do not move, D4 is worth nothing.

Two things have to be true for D4 to be worth a gate, and they are measured separately here
because they live at different layers:

* **Part 1 — effect size (PHY in the loop, the FLOWN path).** Paired arms on one
  `arq.link.AdaptiveLink` anchor (rung 3, coherent BPSK r1/2), multi-frame bursts, L looks of
  the same frames at the same slots through the *same* channel realisations. Arm ``held``
  announces one `burst_len` on every look, so every repeat is bit-identical and the combiner
  can work — the upper bound on what D4 could deliver. Arm ``change`` moves the announced
  `burst_len` between looks, which is the only thing D4 changes; the frame set, the slots, the
  airtime and the noise draws are identical to ``held``. A third arm ``nocombine`` runs the
  held-shape audio with `chase=False`: plain best-of-L retransmission, the honest baseline
  M4 was gated against. Measured in **delivered bytes**, never combine counts — 15 genuine
  combines once delivered 0 bytes at -5 dB (M4).

  Measuring on `AdaptiveLink` is deliberate: M4's re-measurement found the `TurboLink`/`ChaseRx`
  5/6 figure does **not** transfer to the flown anchor, so a number taken on the other path
  reproduces something already known not to transfer.

* **Part 2 — prevalence (no PHY).** An effect that never occurs is worth nothing however
  large it is. A real `arq.turn.TurnSession` pair is driven to completion under an independent
  Bernoulli frame-loss mask (the `arq.pedestal_audit` instrument's model) and every DATA
  repeat is classified against what `AdaptiveLink`'s Chase state would actually have done
  with it: the accumulator is keyed ``(rung, slot)``, an outgoing acknowledgement whose
  ``(ack_seq, seq)`` changes clears every accumulator (`AdaptiveLink.transmit`), and a decode
  of an ``n``-frame burst evicts every accumulator at slot >= n (`_drop_unoffered_slots`). So a
  repeat is counted as one D4 would *rescue* only when it is bit-identical apart from
  `burst_len`, lands in the same slot, and survived both eviction rules.

Evidence class: Part 1 `passband-sim` (real acquisition + passband chain through
`RungLink`, calibrated AWGN@4k); Part 2 `sim` (protocol state machine, Bernoulli mask, no
channel and no decoder).

No ratio in the output is quoted without its operating point: every row carries its rung,
burst size, look count, SNR@4k and channel.

Usage:
    OMP_NUM_THREADS=1 scripts/run_chase_burst_shape.py --seeds 40 --jobs 4
See docs/reference/prd_pedestal_2026-09-21.md §D4 and docs/reference/prd_turn_protocol.md M4.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from dataclasses import replace
from pathlib import Path

# Pin BLAS threads before numpy (CLAUDE.md measurement discipline: a sweep that fans out
# with multiprocessing otherwise starts a thread pool inside every worker).
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402

from arq.frame import Frame, FrameType  # noqa: E402
from arq.link import AdaptiveLink  # noqa: E402
from arq.pedestal_audit import REPEAT_FIELDS, rung_geometry  # noqa: E402
from arq.turn import TurnConfig, TurnRole, TurnSession  # noqa: E402
from channel_sim.profiles import make_profile  # noqa: E402
from modem.passband import SHIPPED_SYMBOL_RATE  # noqa: E402

#: This harness measures the shipped coherent anchor through `arq.phy.RungLink`, so it runs at
#: whatever the modem transmits — never a hand-written number (scripts/tests/
#: test_shipped_symbol_rate.py).
SYMBOL_RATE = SHIPPED_SYMBOL_RATE

#: Payload bytes per DATA frame. Small and fixed: the question is the header field that rides
#: every frame, not the payload, and a constant payload keeps "delivered bytes" a frame count
#: in disguise so the two arms cannot differ by chunking.
PAYLOAD_B = 40


def _burst(n: int, rng: np.random.Generator, announced: int) -> list[Frame]:
    """One burst of ``n`` DATA frames announcing ``announced`` as the burst length.

    ``seq`` starts at 0 so no SACK-clear path can fire (`AdaptiveLink.transmit` clears every
    accumulator when an outgoing non-DATA frame's ``(ack_seq, seq)`` moves); this burst is
    all-DATA, so no acknowledgement state exists here at all. ``end_of_turn`` marks the last
    frame, as `TurnSession._build_burst` does.
    """
    return [Frame(FrameType.DATA, seq=i,
                  payload=bytes(rng.integers(0, 256, size=PAYLOAD_B).tolist()),
                  snr_q=0, burst_len=announced,
                  end_of_turn=(i == n - 1))
            for i in range(n)]


def _shape_sequence(n: int, looks: int) -> list[int]:
    """Announced `burst_len` per look for the forced-change arm.

    Look 1 announces ``n`` — identical to the held arm, so the two arms are paired exactly on
    the first look and only diverge on the repeats, which is where D4 lives. Later looks step
    the announced count down and back, never repeating the previous value: a retry burst today
    is a different size than the burst the frame first flew in, and that is what breaks
    `_build_burst`'s cache guard (`cached.burst_len == announced`).
    """
    out = [n]
    for i in range(1, looks):
        out.append(max(1, n - (1 + (i - 1) % 2)))
    return out


def _run_seed(job) -> dict:
    """One paired trial: three arms over identical frames, slots, airtime and noise draws."""
    snr4k_db, seed, looks, burst_n, channel = job
    rng = np.random.default_rng(10_000 + seed)
    frames = _burst(burst_n, rng, announced=burst_n)
    shapes = _shape_sequence(burst_n, looks)

    ref = AdaptiveLink(adaptive=False, chase=True)
    held_audio = ref.transmit(frames)[0]
    change_audio = [ref.transmit([replace(f, burst_len=b) for f in frames])[0]
                    for b in shapes]
    # One channel realisation per look, SHARED by every arm: the arms differ only in the bits
    # they put on the air, never in the noise they meet.
    chans = [make_profile(channel, fs=ref.fs, snr4k_db=snr4k_db, seed=1_000_003 * seed + i)
             for i in range(looks)]

    arms = {
        "held":      ([held_audio] * looks, True),
        "change":    (change_audio, True),
        "nocombine": ([held_audio] * looks, False),
    }
    out = {"snr4k_db": snr4k_db, "seed": seed, "looks": looks, "burst_n": burst_n,
           "channel": channel, "offered_bytes": burst_n * PAYLOAD_B}
    for name, (audios, chase) in arms.items():
        link = AdaptiveLink(adaptive=False, chase=bool(chase))
        got: dict[int, bytes] = {}
        per_look = []
        for i in range(looks):
            heard, _snr, _used = link.receive(chans[i](audios[i]), burst_n, idle=False)
            for f in heard:
                if f is not None:
                    got[f.seq] = f.payload
            per_look.append(len(got))
        out[name] = {
            "delivered_bytes": sum(len(p) for p in got.values()),
            "delivered_frames": len(got),
            "frames_after_look": per_look,
            "combines": int(link.combines),
            "chase_evictions": int(link.chase_evictions),
        }
    return out


def measure_point(snr4k_db: float, *, seeds: int, looks: int, burst_n: int,
                  channel: str, jobs: int) -> dict:
    jobs_arg = [(snr4k_db, s, looks, burst_n, channel) for s in range(seeds)]
    if jobs > 1:
        import multiprocessing as mp
        with mp.Pool(processes=jobs, maxtasksperchild=1) as pool:
            rows = pool.map(_run_seed, jobs_arg)
    else:
        rows = [_run_seed(j) for j in jobs_arg]

    offered = sum(r["offered_bytes"] for r in rows)
    agg = {"snr4k_db": snr4k_db, "seeds": seeds, "looks": looks, "burst_n": burst_n,
           "channel": channel, "offered_bytes": offered}
    for name in ("held", "change", "nocombine"):
        agg[name] = {
            "delivered_bytes": sum(r[name]["delivered_bytes"] for r in rows),
            "delivered_frames": sum(r[name]["delivered_frames"] for r in rows),
            "offered_frames": seeds * burst_n,
            "combines": sum(r[name]["combines"] for r in rows),
            "chase_evictions": sum(r[name]["chase_evictions"] for r in rows),
            "seeds_fully_delivered": sum(r[name]["delivered_frames"] == burst_n for r in rows),
        }
    # Paired, per seed: the only comparison that is not confounded by which seeds are easy.
    agg["paired"] = {
        "held_gt_change": sum(r["held"]["delivered_bytes"] > r["change"]["delivered_bytes"]
                              for r in rows),
        "change_gt_held": sum(r["change"]["delivered_bytes"] > r["held"]["delivered_bytes"]
                              for r in rows),
        "tied": sum(r["change"]["delivered_bytes"] == r["held"]["delivered_bytes"]
                    for r in rows),
        "mean_byte_delta_held_minus_change": float(np.mean(
            [r["held"]["delivered_bytes"] - r["change"]["delivered_bytes"] for r in rows])),
    }
    agg["rows"] = rows
    return agg


# --------------------------------------------------------------------------- Part 2


def _repeat_prevalence(payload: bytes, *, rate_idx: int, fer: float, seed: int,
                       cfg: TurnConfig | None = None) -> dict:
    """Classify every DATA repeat a real `TurnSession` pair builds, against Chase's own rules.

    Mirrors `arq.pedestal_audit.audit_session`'s driver (Bernoulli loss mask, fixed rung, no
    PHY) and adds the two things the audit does not track, both of which decide whether a
    repeat D4 would make bit-identical could have been combined at all:

    * **slot** — the accumulator key is ``(rung, slot)``, so a chunk that moves position
      between looks lands on a different accumulator whatever its bytes say;
    * **eviction** — `AdaptiveLink.transmit` clears every accumulator when the acknowledgement
      state it puts on the wire (``(ack_seq, seq)`` of an outgoing non-DATA frame) changes,
      and `_drop_unoffered_slots` evicts slot >= n on every decode of an n-frame burst.
    """
    geo = rung_geometry(rate_idx)
    cfg = cfg or TurnConfig(frame_airtime_s=geo.frame_period_s + geo.preamble_s)
    rng = np.random.default_rng(seed)
    a = TurnSession(TurnRole.INITIATOR, data=payload, session_id=42, k=geo.k, config=cfg,
                    rate_idx=rate_idx, compress=True, declared_doppler=0.3)
    b = TurnSession(TurnRole.RESPONDER, session_id=42, k=geo.k, config=cfg,
                    rate_idx=rate_idx, compress=True, declared_doppler=0.3)

    # Per DATA seq: (frame, slot, epoch) of the most recent look. `epoch` counts eviction
    # events at the DATA receiver, so two looks in different epochs cannot combine.
    seen: dict[int, tuple[Frame, int, int]] = {}
    epoch = 0
    last_ack_sig: tuple[int, int] = (0, 0)
    counts = {"repeats": 0, "combinable_now": 0, "d4_rescues": 0,
              "lost_slot": 0, "lost_evicted": 0, "lost_other_fields": 0,
              # The counterfactual that bounds D4 from above: among the repeats the eviction
              # rule has ALREADY killed, how many would D4 have made bit-identical? That is
              # D4's entire addressable set if the eviction rule did not exist, so a large
              # number here with a zero in `d4_rescues` says the two rules fire on the same
              # event rather than that the shape is stable.
              "evicted_bit_identical": 0, "evicted_burst_len_only": 0}
    fields_moved: dict[tuple[str, ...], int] = {}

    action = a.start()
    tx, rx = a, b
    for _ in range(4000):
        if a.done and b.done:
            break
        heard: list[Frame | None] = []
        if action.frames:
            data_frames = [f for f in action.frames if f.type is FrameType.DATA]
            if data_frames:
                n_offered = len(action.frames)
                # A decode of this burst evicts every accumulator at slot >= n_offered.
                if any(slot >= n_offered for _b, slot, _e in seen.values()):
                    epoch += 1
                for slot, f in enumerate(action.frames):
                    if f.type is not FrameType.DATA:
                        continue
                    prior = seen.get(f.seq)
                    seen[f.seq] = (f, slot, epoch)
                    if prior is None:
                        continue
                    counts["repeats"] += 1
                    prior_f, p_slot, p_epoch = prior
                    moved = tuple(n for n in REPEAT_FIELDS
                                  if getattr(prior_f, n) != getattr(f, n))
                    identical = prior_f.to_bytes() == f.to_bytes()
                    if p_epoch != epoch:
                        counts["lost_evicted"] += 1
                        if identical:
                            counts["evicted_bit_identical"] += 1
                        elif set(moved) <= {"burst_len"}:
                            counts["evicted_burst_len_only"] += 1
                        continue
                    if p_slot != slot:
                        counts["lost_slot"] += 1
                        continue
                    if identical:
                        counts["combinable_now"] += 1
                        continue
                    fields_moved[moved] = fields_moved.get(moved, 0) + 1
                    if set(moved) <= {"burst_len"}:
                        counts["d4_rescues"] += 1
                    else:
                        counts["lost_other_fields"] += 1
            elif tx is b:
                # A control key-down from the DATA RECEIVER: its own outgoing acknowledgement
                # state is what clears its accumulators (`AdaptiveLink.transmit`). The data
                # sender's control frames (its quiet probes) clear nothing at the receiver, so
                # only `b`'s key-downs count here.
                sig = next(((f.ack_seq, f.seq) for f in action.frames
                            if f.type is not FrameType.DATA), None)
                if sig is not None and sig != last_ack_sig:
                    last_ack_sig = sig
                    epoch += 1
        if action.frames:
            ok = rng.random(len(action.frames)) >= fer
            heard = [f if good else None for f, good in zip(action.frames, ok)]
        rx.ingest(heard, 20.0, 0.3)
        action = rx.advance()
        tx, rx = rx, tx

    counts["fields_moved"] = {"+".join(k) if k else "(none)": v
                              for k, v in sorted(fields_moved.items())}
    counts["bit_exact"] = b.received_data() == payload
    counts["clean_close"] = bool(a.done and b.done)
    return counts


def _incompressible(n: int, seed: int = 7) -> bytes:
    rng = np.random.default_rng(seed)
    alphabet = bytes(range(32, 127))
    return bytes(alphabet[i] for i in rng.integers(0, len(alphabet), size=n))


def part2(rungs=(0, 3), fers=(0.05, 0.10, 0.25, 0.40), seeds: int = 12,
          payload_bytes: int = 3600) -> list[dict]:
    payload = _incompressible(payload_bytes)
    out = []
    for rung in rungs:
        for fer in fers:
            tot = {"repeats": 0, "combinable_now": 0, "d4_rescues": 0,
                   "lost_slot": 0, "lost_evicted": 0, "lost_other_fields": 0,
                   "evicted_bit_identical": 0, "evicted_burst_len_only": 0}
            fields: dict[str, int] = {}
            clean = 0
            for s in range(seeds):
                r = _repeat_prevalence(payload, rate_idx=rung, fer=fer, seed=s)
                for kk in tot:
                    tot[kk] += r[kk]
                for kk, vv in r["fields_moved"].items():
                    fields[kk] = fields.get(kk, 0) + vv
                clean += bool(r["clean_close"] and r["bit_exact"])
            out.append({"rung": rung, "fer": fer, "seeds": seeds,
                        "payload_bytes": payload_bytes,
                        "sessions_bit_exact_clean": clean,
                        "fields_moved": fields, **tot})
    return out


# --------------------------------------------------------------------------- main


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seeds", type=int, default=40, help="paired trials per SNR point")
    ap.add_argument("--looks", type=int, default=4,
                    help="transmissions of the same frames (1 first look + L-1 retries)")
    ap.add_argument("--burst", type=int, default=4, help="frames per key-down")
    ap.add_argument("--grid", nargs="*", type=float,
                    default=[10.0, -4.0, -4.5, -5.0, -6.0],
                    help="SNR@4k points; the FIRST is the sanity point and must deliver all")
    ap.add_argument("--channel", default="awgn4k")
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--skip-part2", action="store_true")
    ap.add_argument("--part2-seeds", type=int, default=12)
    ap.add_argument("--out", default="results/chase_burst_shape.json")
    args = ap.parse_args(argv)

    jobs = max(1, min(int(args.jobs), 4))
    t0 = time.time()
    print("D4 prior: does holding the burst shape between looks move DELIVERED BYTES?")
    print(f"flown path = arq.link.AdaptiveLink anchor (rung 3, coherent BPSK r1/2) at "
          f"{SYMBOL_RATE:.0f} Bd")
    print(f"burst {args.burst} frames x {PAYLOAD_B} B, {args.looks} looks, "
          f"{args.seeds} paired seeds/point, channel {args.channel}, jobs {jobs}")
    print("arms: held = one announced burst_len on every look (D4's upper bound);")
    print("      change = announced burst_len moves between looks (today, when a retry "
          "reshapes);")
    print("      nocombine = held audio with chase disabled (plain best-of-L ARQ).\n")

    hdr = (f"  {'SNR@4k':>7} {'held B':>9} {'change B':>9} {'nocomb B':>9} "
           f"{'held f':>8} {'chg f':>8} {'ncmb f':>8} {'H>C':>5} {'C>H':>5} {'tie':>5} "
           f"{'comb H':>7} {'comb C':>7}")
    print(hdr)
    print("  " + "-" * (len(hdr) - 2))

    points = []
    sanity_ok = None
    for i, snr in enumerate(args.grid):
        p = measure_point(snr, seeds=args.seeds, looks=args.looks, burst_n=args.burst,
                          channel=args.channel, jobs=jobs)
        points.append(p)
        h, c, nb = p["held"], p["change"], p["nocombine"]
        pr = p["paired"]
        print(f"  {snr:>+7.1f} {h['delivered_bytes']:>9} {c['delivered_bytes']:>9} "
              f"{nb['delivered_bytes']:>9} "
              f"{h['delivered_frames']:>4}/{h['offered_frames']:<3} "
              f"{c['delivered_frames']:>4}/{c['offered_frames']:<3} "
              f"{nb['delivered_frames']:>4}/{nb['offered_frames']:<3} "
              f"{pr['held_gt_change']:>5} {pr['change_gt_held']:>5} {pr['tied']:>5} "
              f"{h['combines']:>7} {c['combines']:>7}")
        if i == 0:
            sanity_ok = all(p[a]["delivered_frames"] == p[a]["offered_frames"]
                            for a in ("held", "change", "nocombine"))
            print(f"    SANITY (first row, {snr:+.1f} dB@4k): every arm delivers every frame "
                  f"-> {sanity_ok}")
            if not sanity_ok:
                print("    STOP: the high-SNR arm did not deliver everything; no row below "
                      "this one means anything.")
                return 2

    report = {
        "measurement": "prd_pedestal_2026-09-21 D4 prior — held vs forced-change burst shape",
        "evidence_class": {"part1": "passband-sim", "part2": "sim"},
        "path": "arq.link.AdaptiveLink anchor rung 3 (turbo-bpsk-803bps, coherent BPSK r1/2)",
        "symbol_rate_bd": float(SYMBOL_RATE),
        "channel": args.channel,
        "burst_frames": args.burst,
        "payload_bytes_per_frame": PAYLOAD_B,
        "looks": args.looks,
        "seeds_per_point": args.seeds,
        "sanity_point_all_delivered": bool(sanity_ok),
        "part1": points,
    }

    if not args.skip_part2:
        print("\nPart 2 — prevalence: of every DATA repeat a real TurnSession pair builds, how "
              "many\nwould D4 rescue that Chase could actually have used? "
              f"({args.part2_seeds} seeds x 3.6 kB, sim, no PHY)\n")
        p2 = part2(seeds=args.part2_seeds)
        report["part2"] = p2
        h2 = (f"  {'rung':>4} {'FER':>5} {'repeats':>8} {'combinable':>11} {'D4 rescues':>11} "
              f"{'slot':>6} {'evicted':>8} {'  of those: bitid / len-only':>30}")
        print(h2)
        print("  " + "-" * (len(h2) - 2))
        for r in p2:
            n = max(1, r["repeats"])
            e = max(1, r["lost_evicted"])
            print(f"  {r['rung']:>4} {r['fer']:>5.2f} {r['repeats']:>8} "
                  f"{r['combinable_now']:>6} {r['combinable_now']/n:>5.0%} "
                  f"{r['d4_rescues']:>6} {r['d4_rescues']/n:>5.0%} "
                  f"{r['lost_slot']:>6} {r['lost_evicted']:>8} "
                  f"{r['evicted_bit_identical']:>10} {r['evicted_bit_identical']/e:>5.0%}"
                  f" / {r['evicted_burst_len_only']:>4} {r['evicted_burst_len_only']/e:>4.0%}")

    outp = Path(args.out)
    outp.parent.mkdir(parents=True, exist_ok=True)
    outp.write_text(json.dumps(report, indent=2))
    print(f"\nwrote {outp}  ({time.time() - t0:.0f} s wall)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
