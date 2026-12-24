"""End-to-end message CRC-32, paired before/after in the real ``TurnSession`` (3(a)).

`docs/bench_results/integrity_2026-09-28.md`. Instrument for the owner gate of 2026-09-28,
item 3(a). Falsifiers, written before this ran:

* I1 -- with the check on, a CRC-valid DATA frame carrying a corrupted payload is delivered
  corrupt in **0** of the trials; with it off (``end_to_end_crc=False`` at both ends, the
  paired "before", same seed and same tamper) it is delivered corrupt in every trial that
  completes. Anything other than 0 with the check on falsifies the design.
* I3 -- on clean and lossy transfers with no tamper, the check changes no delivery outcome:
  the paired arms deliver the same set of seeds bit-exact. A seed the "after" arm fails and
  the "before" arm delivers is a correct message lost to the check.
* Cost -- the frames and wire bytes the trailer adds, per block size, paired.

One trial = one session pair driven to completion under frame loss ``p_loss`` in both
directions. ``tamper`` picks ONE DATA frame of the transfer (uniform over the message's
chunk indices; the first time that chunk flies) and replaces its payload -- either one random
bit flipped or every byte redrawn -- keeping the header, then round-trips it through
``Frame.to_bits``/``from_bits``: exactly what a below-floor decode with a surviving header
hands the session, CRC-16 valid by construction.

Evidence class: ``sim`` (the real ``TurnSession``, no PHY).
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402

from arq.frame import Frame, FrameType  # noqa: E402
from arq.turn import TurnConfig, TurnRole, TurnSession  # noqa: E402

_TEXT = (b"Field day report from the coastal site. Conditions were marginal through the "
         b"morning with heavy QSB on twenty metres, improving after local noon. ")


def _message(kind: str, n: int, rng) -> bytes:
    if kind == "text":
        return (_TEXT * (n // len(_TEXT) + 1))[:n]
    return rng.integers(0, 256, n).astype(np.uint8).tobytes()


def _corrupt(f: Frame, how: str, rng, k: int) -> Frame:
    pay = bytearray(f.payload)
    if how == "bitflip":
        b = int(rng.integers(0, len(pay) * 8))
        pay[b // 8] ^= 1 << (b % 8)
    else:
        new = rng.integers(0, 256, len(pay)).astype(np.uint8).tobytes()
        pay = bytearray(new if new != bytes(pay) else bytes([pay[0] ^ 1]) + bytes(pay[1:]))
    g = replace(f, payload=bytes(pay))
    back = Frame.from_bits(g.to_bits(max(k, g.frame_bits)))
    assert isinstance(back, Frame) and back.payload == bytes(pay)
    return back


def trial(seed: int, crc: bool, k: int, kind: str, size: int, p_loss: float,
          tamper: str | None) -> dict:
    rng = np.random.default_rng(seed)              # identical draws in both arms
    msg = _message(kind, size, np.random.default_rng(seed + 1))
    cfg = TurnConfig(frame_airtime_s=1.5)
    A = TurnSession(TurnRole.INITIATOR, data=msg, session_id=0x5A, k=k, config=cfg,
                    end_to_end_crc=crc)
    B = TurnSession(TurnRole.RESPONDER, session_id=0x5A, k=k, config=cfg, end_to_end_crc=crc)
    # The tampered chunk is chosen among the MESSAGE's chunks, so both arms corrupt the same
    # bytes of the same message (the "after" arm's extra trailer chunk is never the target).
    n_msg_chunks = max(1, -(-len(A._message_stream) // Frame.max_payload_bytes(k)))
    target = int(np.random.default_rng(seed + 2).integers(0, n_msg_chunks))
    trng = np.random.default_rng(seed + 3)
    tampered = False
    act = A.start()
    tx, rx = A, B
    for _step in range(4000):
        if A.done and B.done:
            break
        heard = []
        for f in act.frames:
            if rng.random() < p_loss:
                heard.append(None)
                continue
            if (tamper and not tampered and f.type is FrameType.DATA and tx is A
                    and f.seq == (target & 0xFF)):
                f = _corrupt(f, tamper, trng, k)
                tampered = True
            heard.append(f)
        act = rx.on_burst(heard, 10.0, 0.2)
        tx, rx = rx, tx
    got = B.received_data()
    if got == msg and B.delivery_complete:
        outcome = "delivered_exact"
    elif got and not B.delivery_complete and msg.startswith(got):
        outcome = "partial_prefix"       # a stalled transfer's true prefix, reported incomplete
    elif got and got != msg:
        outcome = "delivered_corrupt"
    elif B.integrity_failed:
        outcome = "refused_integrity"
    else:
        outcome = "not_delivered"
    return {"outcome": outcome, "tampered": tampered, "sender_gave_up": bool(A.gave_up),
            "sender_peer_abort": bool(A.peer_integrity_abort),
            "rejections": int(B.integrity_rejections), "tx_frames": int(A.tx_frames),
            "wire_bytes": int(A.wire_bytes_sent), "agreed": bool(B.stream_crc_agreed),
            "done": bool(A.done and B.done), "complete": bool(B.delivery_complete)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--n", type=int, default=400, help="seeds per cell")
    ap.add_argument("--out", default="results/integrity_session_2026-09-28.json")
    args = ap.parse_args(argv)
    # (k, message sizes): the anchor/mid block and the crawl block (1 payload byte per frame)
    geoms = {972: (300, 3000), 96: (40,)}
    out: dict = {}
    for k, sizes in geoms.items():
        for size in sizes:
            for kind in ("random", "text"):
                for p_loss in (0.0, 0.2):
                    for tamper in (None, "bitflip", "redraw"):
                        key = f"k{k}|{size}B|{kind}|loss{p_loss}|{tamper or 'clean'}"
                        cell = {"before": Counter(), "after": Counter(), "pairs": Counter(),
                                "cost": Counter()}
                        for s in range(args.n):
                            seed = 1_000 * s + 17
                            b = trial(seed, False, k, kind, size, p_loss, tamper)
                            a = trial(seed, True, k, kind, size, p_loss, tamper)
                            assert not b["agreed"] and a["agreed"]
                            for arm, r in (("before", b), ("after", a)):
                                cell[arm][r["outcome"]] += 1
                                cell[arm]["sender_gave_up"] += int(r["sender_gave_up"])
                                cell[arm]["sender_peer_abort"] += int(r["sender_peer_abort"])
                                cell[arm]["tampered"] += int(r["tampered"])
                                cell[arm]["rejections"] += r["rejections"]
                                cell[arm]["undone"] += int(not r["done"])
                                cell[arm]["complete_but_empty"] += int(
                                    r["complete"] and r["outcome"] == "not_delivered")
                            cell["pairs"][f"{b['outcome']}->{a['outcome']}"] += 1
                            if tamper is None and p_loss == 0.0:
                                cell["cost"]["tx_frames_before"] += b["tx_frames"]
                                cell["cost"]["tx_frames_after"] += a["tx_frames"]
                                cell["cost"]["wire_bytes_before"] += b["wire_bytes"]
                                cell["cost"]["wire_bytes_after"] += a["wire_bytes"]
                        out[key] = {kk: dict(v) for kk, v in cell.items()}
                        print(key, json.dumps(out[key]["pairs"]), flush=True)
    bad = sum(v["after"].get("delivered_corrupt", 0) for v in out.values())
    lost = sum(n for v in out.values() for pair, n in v["pairs"].items()
               if pair.startswith("delivered_exact->") and not pair.endswith("delivered_exact"))
    print(f"after-arm corrupt deliveries: {bad}; exact deliveries lost to the check: {lost}")
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps({"evidence": "sim", "cells": out}, indent=1,
                                         sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
