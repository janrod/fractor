#!/usr/bin/env python3
"""Derive each robust rung's turn geometry from its measured overheads (DECISIONS 2026-11-09, design.md "Turn geometry").

A turn is one DATA key-down, the turnaround, the reply and the turnaround back. Three of its terms carry no payload and
are fixed by physics or by measurement, not by choice:

* the preamble, sized for detection at the rung's floor (P11's L96 on rungs 7/8/9, the shipped preamble elsewhere);
* the reply, the detected ACK sized for the floor of the rung it acknowledges (`modem.detected_ack.chips_for_floor`);
* the turnaround each way, the session's 0.5 s plus the 0.3 s PTT allowance (`arq.turn`), and decode latency.

Turn efficiency is payload seconds over the whole turn. The rule: a rung's slot is the shortest length in
:data:`SLOTS_S` whose filled frame reaches :data:`ETA_TARGET`, and never longer than :data:`MAX_SLOT_S`, the loss
granularity cap (a lost frame costs its whole slot). The payload k is whatever fills the slot. The table prints
today's geometry beside the derived one; the floors at the derived k are what Step 0 measured (they move <= 0.30 dB,
`turn_slots_step0_2026-11-08.md`). `sim` (arithmetic on the emitter's own airtimes).

    python scripts/derive_turn_geometry.py [--json out.json]            # the turn layer's table (prd_turn_layer §3.8)
    python scripts/derive_turn_geometry.py --derived [--eta 0.7] [--max-slot 60]   # the derived single-block geometry

The default prints the turn layer's table ([PRD](../docs/reference/prd_turn_layer_2026-11-09.md) §3.8, its Step 0):
every rung at every slot of :data:`SLOTS_S`, N blocks of today's code block behind one preamble (rungs 4 / 5 one
slot-filling block at 448 / 560 bits), the turn as key-down + T + reply + T, eta as payload seconds over the turn, and
for N > 1 eta at the floor with the mixed reply (FER 0.10 per block). Then the design's chosen slot per rung beside
today's geometry in bytes per turn-second (the review's F13).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

os.environ.setdefault("OMP_NUM_THREADS", "1")
sys.path[:0] = [str(Path(__file__).resolve().parent.parent), str(Path(__file__).resolve().parent)]

from run_turn_slots_step0 import (HEADER_AND_CRC_BITS, MAX_LENGTH_OCTETS, _fill, floor_db,  # noqa: E402
                                  info_bps, link)

RUNGS = (4, 5, 6, 7, 8, 9, 14)
#: The slot set both ends know (FST4 offers 15/30/60/120 s at depth; the shorter two serve the mid rungs).
SLOTS_S = (4.0, 8.0, 15.0, 30.0, 60.0)
#: Turnaround each way: the session's 0.5 s + the 0.3 s PTT allowance + ~0.2 s decode latency (`arq.turn`).
TURNAROUND_S = 1.0
ETA_TARGET = 0.7
MAX_SLOT_S = 60.0


def reply_s(rung: int) -> float:
    """The detected ACK a receiver keys for a DATA frame on ``rung``: sized for that rung's floor."""
    from arq.link import DackPhy
    from modem.detected_ack import chips_for_floor
    ph = DackPhy()
    return float(ph.LEAD_S + ph.ack(chips_for_floor(floor_db(rung))).airtime_s + ph.TAIL_S)


def turn(rung: int, k: int | None) -> dict:
    """One turn's geometry at block ``k`` (``None`` = today's)."""
    rl = link(rung, k)
    kk = int(rl.k)
    frame = float(rl.frame_airtime_s)
    pre = float(rl.ota.preamble_samples) / float(rl.fs)
    payload_s = max(0.0, (kk - HEADER_AND_CRC_BITS)) / info_bps(rung)
    cycle = frame + 2 * TURNAROUND_S + reply_s(rung)
    return {"k": kk, "bytes": max(0, (kk - HEADER_AND_CRC_BITS) // 8), "frame_s": round(frame, 2),
            "preamble_s": round(pre, 2), "preamble_share": round(pre / frame, 2), "cycle_s": round(cycle, 2),
            "eta": round(payload_s / cycle, 2), "bytes_per_s": round(max(0, (kk - HEADER_AND_CRC_BITS) // 8) / cycle, 2)}


def derive(rung: int, eta: float, max_slot: float) -> dict:
    """The shortest slot whose filled frame reaches ``eta``, else the longest allowed."""
    cap = HEADER_AND_CRC_BITS + 8 * MAX_LENGTH_OCTETS
    best = None
    for slot in SLOTS_S:
        if slot > max_slot:
            break
        k = _fill(rung, slot, cap)
        if not k or k < HEADER_AND_CRC_BITS + 8:
            continue
        t = dict(turn(rung, k), slot_s=slot)
        best = t
        if t["eta"] >= eta:
            break
    return best or {}


# ---- the turn layer (prd_turn_layer_2026-11-09.md §3.3, §3.4, §3.8) ------------------------------------------ #
#: The cap on blocks in one turn: Burst Len's 5 bits announce 1..31.
N_CAP = 31
#: Rungs 4 / 5 key one slot-filling block (§3.3: a train of 96-bit blocks caps eta near 0.4).
SINGLE_BLOCK_K = {4: 448, 5: 560}
#: Per-block FER at a rung's floor, where the mixed reply is priced (§3.4).
FLOOR_FER = 0.10
#: The design's slot per rung in message mode (§3.8's bold cells) and under a host (the 45 s cap, §3.7).
CHOSEN_S = {4: 30.0, 5: 60.0, 7: 60.0, 8: 60.0, 9: 60.0}
HOST_S = {4: 30.0, 7: 30.0, 8: 30.0, 9: 30.0}
COHERENT_SLOT_S = 15.0
#: Today's coherent burst: at most 16 frames (the station's cap) within MAX_FRAME_AIRTIME_S.
TODAY_COHERENT_FRAMES = 16


def full_report_s(rung: int) -> float:
    """The full report's airtime at a rung's floor (§3.4's table): the anchor's frame above the −5 dB coherent control
    floor, the short control frame to −11 dB, rung 5's 96-bit block to −17, rung 6's below."""
    from arq.phy import RungLink
    f = floor_db(rung)
    if f >= -5.0:
        return float(RungLink(3).keydown_airtime_s(1))
    if f >= -11.9:
        from arq.link import AdaptiveLink
        return float(AdaptiveLink()._robust_ctl_link(7, 96).frame_airtime_s)
    if f >= -18.1:
        return float(RungLink(5).frame_airtime_s)
    return float(RungLink(6).frame_airtime_s)


def keydown_s(rung: int, n: int, k: int | None = None) -> float:
    """One key-down of ``n`` blocks behind one preamble, at the emitter's own sample counts."""
    from arq.phy import RungLink
    L = RungLink(rung) if k is None else RungLink(rung, message_len=int(k))
    if not L.is_robust:
        return float(L.keydown_airtime_s(n))
    o = L.ota
    return float(o.cfg.lead_silence_s + o.cfg.tail_silence_s + (o.preamble_samples + n * o.payload_samples) / L.fs)


def block_bytes(rung: int, k: int, compact_header: bool = False) -> int:
    """Payload octets one block carries: the full layout (104 bits of header and CRC), or on the 96-bit crawl block
    today's compact frame; ``compact_header`` prices the compact header with a 6-bit Length on any block (§8 Q3)."""
    from arq.frame import COMPACT_HEADER_BITS, COMPACT_K, COMPACT_REPORT_BITS, max_data_payload_bytes
    if compact_header:
        return max(0, (k - (COMPACT_HEADER_BITS + 3) - COMPACT_REPORT_BITS - 16) // 8)
    if k == COMPACT_K:
        return max_data_payload_bytes(k, compact=True)
    return max(0, (k - HEADER_AND_CRC_BITS) // 8)


def cell(rung: int, n: int, k: int | None = None, compact_header: bool = False) -> dict:
    """One turn: N blocks, the key-down, the turn, eta at nominal (the detected ACK) and at the floor (mixed reply)."""
    from arq.phy import RungLink
    kk = int(RungLink(rung).k if k is None else k)
    kd = keydown_s(rung, n, k)
    pay_b = n * block_bytes(rung, kk, compact_header)
    pay_s = 8 * pay_b / info_bps(rung)
    r_dack = reply_s(rung)
    t = kd + 2 * TURNAROUND_S + r_dack
    p_all = (1.0 - FLOOR_FER) ** n
    t_floor = kd + 2 * TURNAROUND_S + p_all * r_dack + (1.0 - p_all) * full_report_s(rung)
    return {"rung": rung, "n": n, "k": kk, "keydown_s": round(kd, 2), "turn_s": round(t, 2), "bytes": pay_b,
            "eta": round(pay_s / t, 3), "eta_floor": round(pay_s / t_floor, 3), "bytes_per_turn_s": round(pay_b / t, 3)}


def slot_cell(rung: int, slot: float, compact_header: bool = False) -> dict | None:
    """The fullest turn a slot holds: rungs 4 / 5 their one block if it fits, else the most blocks of today's k."""
    k = SINGLE_BLOCK_K.get(rung)
    if k is not None:
        return cell(rung, 1, k, compact_header) if keydown_s(rung, 1, k) <= slot else None
    n = 0
    while n < N_CAP and keydown_s(rung, n + 1) <= slot:
        n += 1
    return cell(rung, n) if n else None


def today_cell(rung: int) -> dict:
    """Today's geometry: a coherent burst of up to 16 frames within 15 s, a robust rung's one frame."""
    from arq.phy import MAX_FRAME_AIRTIME_S, RungLink
    L = RungLink(rung)
    if L.is_robust:
        return cell(rung, 1)
    n = 1
    while n < TODAY_COHERENT_FRAMES and keydown_s(rung, n + 1) <= MAX_FRAME_AIRTIME_S:
        n += 1
    return cell(rung, n)


def turn_layer(json_out: str | None) -> None:
    from arq.phy import RungLink, session_rungs
    rungs = sorted(session_rungs(), key=lambda r: -floor_db(r))
    print(f"turn layer (prd_turn_layer §3.8): T = {TURNAROUND_S:.1f} s each way, header + CRC {HEADER_AND_CRC_BITS} bits, "
          f"shipped preambles, detected ACK as the reply; [eta at the floor, mixed reply, FER {FLOOR_FER}]; cap N <= {N_CAP}")
    print(f"{'rung':>4} {'floor':>6} {'reply':>6} | " + " | ".join(f"{s:>4g} s: N x k / key-down / turn / eta [floor] / B" for s in SLOTS_S))
    rows = []
    for r in rungs:
        cells = []
        for s in SLOTS_S:
            c = slot_cell(r, s)
            cells.append("—" if c is None else f"{c['n']}x{c['k']} / {c['keydown_s']:.1f} / {c['turn_s']:.1f} / {c['eta']:.2f}"
                         + (f" [{c['eta_floor']:.2f}]" if c["n"] > 1 else "") + f" / {c['bytes']}")
            rows.append({"slot_s": s, **(c or {"rung": r, "n": 0})})
        print(f"{r:>4} {floor_db(r):>6.1f} {reply_s(r):>6.2f} | " + " | ".join(f"{x:>40}" for x in cells))
    print()
    print("F13: bytes per turn-second, the design's slot against today's geometry (both header options on rungs 4 / 5 / 6)")
    print(f"{'rung':>4} {'today':>28} {'message mode':>30} {'host (45 s)':>30} {'F13':>5}")
    summary = []
    for r in rungs:
        L = RungLink(r)
        now = today_cell(r)
        chosen_s = CHOSEN_S.get(r, COHERENT_SLOT_S if not L.is_robust else None)
        msg = slot_cell(r, chosen_s) if chosen_s else now
        host = slot_cell(r, HOST_S[r]) if r in HOST_S else (msg if not L.is_robust else None)
        ok = msg["bytes_per_turn_s"] >= now["bytes_per_turn_s"] - 1e-9
        fmt = lambda c: "—" if c is None else f"{c['n']}x{c['k']} {c['bytes']:>5} B {c['bytes_per_turn_s']:>8.3f} B/s"
        print(f"{r:>4} {fmt(now):>28} {fmt(msg):>30} {fmt(host):>30} {'ok' if ok else 'FAIL':>5}")
        summary.append({"rung": r, "today": now, "message": msg, "host": host, "f13_ok": ok})
    print()
    print("rungs 4 / 5 / 6, header options at the design's block (§8 Q3): full layout against the compact header with a 6-bit Length")
    for r, k in ((4, 448), (5, 560), (6, 144)):
        full, comp = cell(r, 1, k), cell(r, 1, k, compact_header=True)
        print(f"{r:>4} k {k}: full {full['bytes']:>3} B {full['bytes_per_turn_s']:.3f} B/s; compact {comp['bytes']:>3} B "
              f"{comp['bytes_per_turn_s']:.3f} B/s; today {today_cell(r)['bytes_per_turn_s']:.3f} B/s")
    if json_out:
        Path(json_out).write_text(json.dumps({"turnaround_s": TURNAROUND_S, "header_crc_bits": HEADER_AND_CRC_BITS,
                                              "slots_s": SLOTS_S, "cells": rows, "summary": summary}, indent=1))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--derived", action="store_true", help="the derived single-block geometry instead of the turn layer")
    ap.add_argument("--eta", type=float, default=ETA_TARGET)
    ap.add_argument("--max-slot", type=float, default=MAX_SLOT_S)
    ap.add_argument("--json", default=None)
    ap.add_argument("--shipped-preamble", action="store_true",
                    help="rungs 7/8/9 at their shipped preamble instead of P11's L96 (the unbundled arm)")
    a = ap.parse_args()
    if not a.derived:
        import run_turn_slots_step0 as s0
        s0.PREAMBLE.clear()          # the turn layer's table is at the shipped preambles (§8 Q13)
        turn_layer(a.json)
        return
    if a.shipped_preamble:
        import run_turn_slots_step0 as s0
        s0.PREAMBLE.clear()
    rows = []
    print(f"preambles {'shipped' if a.shipped_preamble else 'P11 L96 on 7/8/9'}; turnaround {TURNAROUND_S:.1f} s each way; target eta {a.eta:.2f}; slots {SLOTS_S}, cap {a.max_slot:g} s")
    print(f"{'rung':>4} {'floor':>6} {'reply':>6} | {'today: k':>8} {'frame':>6} {'pre%':>5} {'eta':>5} {'B/s':>6} |"
          f" {'slot':>5} {'k':>5} {'frame':>6} {'pre%':>5} {'eta':>5} {'B/s':>6} {'x':>5}")
    for r in RUNGS:
        now, d = turn(r, None), derive(r, a.eta, a.max_slot)
        gain = d["bytes_per_s"] / now["bytes_per_s"] if now["bytes_per_s"] else float("inf")
        rows.append({"rung": r, "floor_db": floor_db(r), "reply_s": round(reply_s(r), 2), "today": now, "derived": d})
        print(f"{r:>4} {floor_db(r):>6.1f} {reply_s(r):>6.2f} | {now['k']:>8} {now['frame_s']:>6.2f} "
              f"{now['preamble_share']:>5.0%} {now['eta']:>5.2f} {now['bytes_per_s']:>6.2f} | {d['slot_s']:>5g} "
              f"{d['k']:>5} {d['frame_s']:>6.2f} {d['preamble_share']:>5.0%} {d['eta']:>5.2f} {d['bytes_per_s']:>6.2f} "
              f"{gain:>5.1f}")
    if a.json:
        Path(a.json).write_text(json.dumps({"eta": a.eta, "max_slot_s": a.max_slot, "turnaround_s": TURNAROUND_S,
                                            "slots_s": SLOTS_S, "rows": rows}, indent=1))


if __name__ == "__main__":
    main()
