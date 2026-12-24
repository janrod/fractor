"""Does gating coherent frames on the LDPC ``converged`` flag lose a correct decode? (3(b))

`docs/bench_results/integrity_2026-09-28.md`. Instrument for the owner gate of 2026-09-28,
item 3(b). Falsifier G1, written before this ran: **a single CRC-valid, bit-exact coherent
decode whose decoder did not converge, anywhere on the grid, means the gate costs delivered
frames and is not free.** G2: a wrong output that also passes CRC-16 is a 2^-16 event and
cannot be counted in laptop trials, so the gain is priced from its factor instead -- the
fraction of WRONG outputs the gate removes before the parser ever sees them. If that fraction
is not ~1, the gate buys less than the 2^-16 -> 2^-16 x P(wrong and converged) the doc claims.

Every trial is PAIRED by construction: one reception, one ``RungRx``, scored twice -- the
shipped-before rule (parse whatever bits came back) and the gated rule (parse only converged
bits). So a "lost" decode is one the before-rule delivered bit-exact and the gate dropped.

Grid: every coherent rung 0-3, on AWGN, ``ccir_good`` and ``ccir_moderate`` (+8 Hz CFO through
the 48 kHz card rate, the frame at a random offset in a window 1.5x its length), at three SNRs
around each rung's knee: ``floor-7/-5/-3`` dB@4k on AWGN (the waterfall sits below the fading
floor there), ``floor-3/0/+3`` on the fading channels. The station's receiver: ``RungLink`` at
T/2 with the ladder's shipped adaptive tap lead.

Chase leg: at each rung's lower two fading points, two independent looks at the same frame;
their first-iteration channel LLRs are combined exactly as ``AdaptiveLink._to_frame`` does, and
the combined decode is scored the same two ways.

Evidence class: ``passband-sim``. Positive control: 16 frames per rung at +20 dB AWGN must
decode bit-exact, or the run exits 2.
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[_v] = "1"

import argparse  # noqa: E402
import json  # noqa: E402
import sys  # noqa: E402
from collections import Counter  # noqa: E402
from functools import partial  # noqa: E402
from multiprocessing import get_context  # noqa: E402
from pathlib import Path  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402

from arq.frame import Frame, FrameType  # noqa: E402

CARD_FS = 48000.0
CFO_HZ = 8.0
RUNGS = tuple(range(9))
CHANNELS = ("awgn", "ccir_good", "ccir_moderate")
_LINKS: dict[int, object] = {}


def link_for(rung: int):
    got = _LINKS.get(rung)
    if got is None:
        from arq.phy import RungLink
        got = _LINKS[rung] = RungLink(rung, frac_spaced=True)
    return got


def floor_of(rung: int) -> float:
    from arq.rate_control import DEFAULT_LADDER
    return float(DEFAULT_LADDER[rung].snr_floor_db)


def snr_grid(rung: int, channel: str) -> tuple[float, ...]:
    fl = floor_of(rung)
    offs = (-7.0, -5.0, -3.0) if channel == "awgn" else (-3.0, 0.0, 3.0)
    return tuple(fl + o for o in offs)


def chain(tx, snr: float, channel: str, rng):
    from channel_sim.awgn import add_snr4k_noise
    from channel_sim.profiles import compose, dial_offset_hz, make_profile
    if channel == "awgn":
        rx = tx
    else:
        seed = int(rng.integers(0, 2**31 - 1))
        rx = compose(make_profile(channel, CARD_FS, snr4k_db=None, seed=seed, single_shot=True),
                     partial(dial_offset_hz, fs=CARD_FS, offset_hz=CFO_HZ))(tx)
    win_n = int(round(1.5 * tx.size)) + int(1.0 * CARD_FS)
    lo = int(0.5 * CARD_FS)
    off = int(rng.integers(lo, max(lo + 1, win_n - rx.size - lo)))
    window = np.zeros(win_n)
    window[off:off + rx.size] = rx[: win_n - off]
    noisy, _ = add_snr4k_noise(window, float(np.mean(tx ** 2)), float(snr), CARD_FS, rng=rng)
    return noisy


def make_frame(link, rng) -> Frame:
    n = Frame.max_payload_bytes(link.k)
    return Frame(type=FrameType.DATA, seq=int(rng.integers(0, 256)),
                 ack_seq=int(rng.integers(0, 256)), rate_idx=int(link.rate_idx),
                 snr_q=int(rng.integers(0, 256)), session_id=0x5A, end_of_turn=True,
                 burst_len=1, payload=rng.integers(0, 256, n).astype(np.uint8).tobytes())


def score(c: Counter, bits, converged: bool, sent, frame_bits: int) -> None:
    """One reception, both rules. ``correct`` is bit-exact over the frame's own bits."""
    c["n"] += 1
    if bits is None:
        c["nobits"] += 1
        return
    b = np.asarray(bits, dtype=np.uint8)
    correct = bool(np.array_equal(b[:frame_bits], np.asarray(sent[:frame_bits], np.uint8)))
    crc = isinstance(Frame.from_bits(b), Frame)
    conv = bool(converged)
    c["out"] += 1
    c[f"{'correct' if correct else 'wrong'}_{'conv' if conv else 'unconv'}"] += 1
    if crc:
        c["crc"] += 1
        # before = parse whatever came back; after = parse only converged bits
        c["before_delivered"] += int(correct)
        c["before_false_accept"] += int(not correct)
        c["after_delivered"] += int(correct and conv)
        c["after_false_accept"] += int((not correct) and conv)
        c["lost_by_gate"] += int(correct and not conv)
        c["removed_false_accept"] += int((not correct) and not conv)
    elif not correct:
        # wrong output rejected by CRC-16 anyway: does the gate remove it in front of CRC?
        c["wrong_crcfail_removed_by_gate"] += int(not conv)


def cell(job) -> tuple[str, dict]:
    rung, channel, snr, seed, n = job
    link = link_for(rung)
    rng = np.random.default_rng(seed)
    c = Counter()
    for _ in range(n):
        f = make_frame(link, rng)
        sent = f.to_bits(link.k)
        audio = chain(link.transmit_burst([sent]), snr, channel, rng)
        res, _info = link.receive_burst(audio, 1)
        score(c, res[0].bits, res[0].converged, sent, f.frame_bits)
    return f"{rung}|{channel}|{snr:+.1f}", dict(c)


def chase_cell(job) -> tuple[str, dict]:
    """Two independent looks at one frame, combined as `AdaptiveLink._to_frame` combines."""
    from fec.bp_decoder import BPDecoder
    from fec.harq import ChaseCombiner
    rung, channel, snr, seed, n = job
    link = link_for(rung)
    rng = np.random.default_rng(seed)
    c = Counter()
    for _ in range(n):
        f = make_frame(link, rng)
        sent = f.to_bits(link.k)
        tx = link.transmit_burst([sent])
        looks = []
        for _look in range(2):
            res, _info = link.receive_burst(chain(tx, snr, channel, rng), 1)
            looks.append(res[0])
        if looks[0].channel_llr is None or looks[1].channel_llr is None:
            c["no_llr"] += 1
            continue
        comb = ChaseCombiner(BPDecoder(link.code.H, max_iter=link.decoder_iters,
                                       alpha=link.decoder_alpha), link.code.n)
        comb.add(0, looks[0].channel_llr)
        out = comb.add(0, looks[1].channel_llr)
        bits = np.asarray(link.code.message_bits(out.bits)).astype(int)
        score(c, bits, bool(out.success), sent, f.frame_bits)
        # The station consults Chase only when the look in hand fails on its own
        # (`AdaptiveLink._to_frame` returns a converged, CRC-valid direct decode first), so the
        # DECISIVE combines are the ones where the second look did not deliver by itself.
        second_alone = bool(looks[1].bits is not None and looks[1].converged and np.array_equal(
            np.asarray(looks[1].bits)[:f.frame_bits], sent[:f.frame_bits]))
        c["single_look_delivered"] += int(any(
            r.bits is not None and np.array_equal(np.asarray(r.bits)[:f.frame_bits],
                                                  sent[:f.frame_bits]) for r in looks))
        if not second_alone:
            d = Counter()
            score(d, bits, bool(out.success), sent, f.frame_bits)
            c.update({f"decisive_{k}": v for k, v in d.items()})
    return f"chase|{rung}|{channel}|{snr:+.1f}", dict(c)


def control(job) -> tuple[str, dict]:
    rung, seed, n = job
    link = link_for(rung)
    rng = np.random.default_rng(seed)
    c = Counter()
    for _ in range(n):
        f = make_frame(link, rng)
        sent = f.to_bits(link.k)
        res, _ = link.receive_burst(chain(link.transmit_burst([sent]), 20.0, "awgn", rng), 1)
        score(c, res[0].bits, res[0].converged, sent, f.frame_bits)
    return f"control|{rung}", dict(c)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--n", type=int, default=64, help="frames per (rung, channel, SNR)")
    ap.add_argument("--chase", type=int, default=32, help="frame pairs per chase cell")
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--rungs", default=",".join(map(str, RUNGS)))
    ap.add_argument("--legs", default="control,single,chase")
    ap.add_argument("--out", default="results/converged_gate_2026-09-28.json")
    args = ap.parse_args(argv)
    rungs = [int(r) for r in args.rungs.split(",") if r]
    per = 16
    jobs_c = [(r, 9_000 + r, 16) for r in rungs]
    jobs = []
    for r in rungs:
        for ci, ch in enumerate(CHANNELS):
            for si, snr in enumerate(snr_grid(r, ch)):
                for j, st in enumerate(range(0, args.n, per)):
                    jobs.append((r, ch, snr, 1_000_000 * r + 10_000 * ci + 100 * si + j,
                                 min(per, args.n - st)))
    jobs_x = []
    for r in rungs:
        for ci, ch in enumerate(CHANNELS[1:]):
            for si, snr in enumerate(snr_grid(r, ch)[:2]):
                for j, st in enumerate(range(0, args.chase, per)):
                    jobs_x.append((r, ch, snr, 7_000_000 + 1_000_000 * r + 10_000 * ci
                                   + 100 * si + j, min(per, args.chase - st)))
    total: dict[str, Counter] = {}
    ctx = get_context("spawn")
    done = 0
    with ctx.Pool(args.jobs, maxtasksperchild=20) as pool:
        legs = set(args.legs.split(","))
        plan = [(fn, js) for name, fn, js in (("control", control, jobs_c), ("single", cell, jobs),
                                               ("chase", chase_cell, jobs_x)) if name in legs]
        for fn, js in plan:
            for key, c in pool.imap_unordered(fn, js):
                total.setdefault(key, Counter()).update(c)
                done += 1
                if done % 20 == 0:
                    print(f"  {done}/{len(jobs_c) + len(jobs) + len(jobs_x)} chunks", flush=True)
    ok = True
    for r in rungs:
        c = total.get(f"control|{r}", Counter())
        if c.get("after_delivered", 0) < c.get("n", 0):
            print(f"HARNESS FAILED ITS KNOWN-GOOD CHECK on rung {r}: {dict(c)}")
            ok = False
    agg = Counter()
    agg_x = Counter()
    for key, c in total.items():
        if key.startswith("control"):
            continue
        (agg_x if key.startswith("chase") else agg).update(c)
    out = {"cells": {k: dict(v) for k, v in sorted(total.items())},
           "pooled_single_look": dict(agg), "pooled_chase": dict(agg_x),
           "evidence": "passband-sim"}
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(out, indent=1, sort_keys=True))
    print(json.dumps({"pooled_single_look": dict(agg), "pooled_chase": dict(agg_x)}, indent=1))
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
