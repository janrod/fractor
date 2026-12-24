"""What can a CRC-valid FALSE frame do once it reaches ``TurnSession``? (F5)

`docs/bench_results/false_accept_2026-09-27.md`. Instrument. The PHY leg
(`scripts/run_false_accept.py`) measures how often a wrong decoder output passes
``Frame.from_bits``; this one takes that event as given and asks what it does to the session.

Four classes of false frame, each a frame ``Frame.from_bits`` would accept:

* ``noise``      -- every header field uniform, conditioned only on what the parser checks
                    (version 4, a length that fits the block): a noise decode, claim off.
* ``structural`` -- the same, with ``rate_idx`` the rung decoded and ``burst_len`` <= 1
                    (the ``known_bits="structural"`` claim forces those bits).
* ``session``    -- ``structural`` plus our own ``session_id`` (``known_bits="session"``).
* ``wrongpay``   -- the TRUE header of the frame the peer sent (DATA, our session, the
                    expected ``seq``) with a corrupted payload: a below-floor decode whose
                    header survived and whose payload did not, as the signal leg finds.

Three session states: an IDLE responder (the null it sees most), a responder mid-transfer
(one DATA frame in, the next expected), and an initiator awaiting the ACK of a burst it keyed.
Each false frame is ingested into a fresh deep copy of the state and the outcome recorded.
Evidence class: ``sim`` (the real ``TurnSession``, no PHY).
"""
from __future__ import annotations

import argparse
import copy
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402

from arq.frame import Frame, FrameType  # noqa: E402
from arq.turn import TurnRole, TurnSession, TurnState  # noqa: E402

SID = 0x5A


def _states():
    rng = np.random.default_rng(1)
    data = rng.integers(0, 256, 4000).astype(np.uint8).tobytes()   # incompressible, multi-burst
    ini = TurnSession(TurnRole.INITIATOR, data=data, session_id=SID)
    res = TurnSession(TurnRole.RESPONDER)
    idle = copy.deepcopy(res)
    idle.start()
    res.start()
    a = ini.start()
    r = res.on_burst(a.frames, 10.0)                  # CONNECT -> CONNECT_ACK
    a = ini.on_burst(r.frames, 10.0)                  # -> first DATA burst, awaiting its ack
    data_burst = [f for f in a.frames if f.type is FrameType.DATA]
    assert len(data_burst) >= 2, data_burst
    awaiting = copy.deepcopy(ini)
    res.ingest(data_burst[:1], 10.0)                  # one DATA in, seq 1 expected next
    res.advance()
    receiving = res
    return {"idle": idle, "receiving": receiving, "awaiting": awaiting}, data_burst


def _false_frame(cls: str, rng, k: int, rung: int, true_next: Frame) -> Frame:
    if cls == "wrongpay":
        pay = bytearray(true_next.payload)
        i = int(rng.integers(0, len(pay)))
        pay[i] ^= int(rng.integers(1, 256))
        return Frame(**{**true_next.__dict__, "payload": bytes(pay)})
    lmax = k // 8 - 11
    length = int(rng.integers(0, lmax + 1))
    fl = int(rng.integers(0, 32))
    return Frame(
        type=FrameType(int(rng.integers(0, 8))), seq=int(rng.integers(0, 256)),
        ack_seq=int(rng.integers(0, 256)),
        rate_idx=rung if cls in ("structural", "session") else int(rng.integers(0, 32)),
        snr_q=int(rng.integers(0, 256)), cmd_rung=int(rng.integers(0, 16)),
        session_id=SID if cls == "session" else int(rng.integers(0, 256)),
        more_fragments=bool(fl & 1), compressed=bool(fl & 2), end_of_turn=bool(fl & 4),
        more_queued=bool(fl & 8), stream_complete=bool(fl & 16),
        burst_len=int(rng.integers(0, 2)) if cls in ("structural", "session")
        else int(rng.integers(0, 32)),
        payload=rng.integers(0, 256, length).astype(np.uint8).tobytes())


def run(n: int, k: int, rung: int, seed: int) -> dict:
    states, burst = _states()
    true_next = burst[1]
    rng = np.random.default_rng(seed)
    out: dict[str, dict[str, Counter]] = {}
    for cls in ("noise", "structural", "session", "wrongpay"):
        for name, base in states.items():
            if cls == "wrongpay" and name != "receiving":
                continue
            c = Counter()
            for _ in range(n):
                f = _false_frame(cls, rng, k, rung, true_next)
                # Round-trip through the wire so the frame is exactly what the parser returns.
                f = Frame.from_bits(f.to_bits(max(k, f.frame_bits)))
                s = copy.deepcopy(base)
                q0 = len(getattr(s, "_tx_queue", []) or [])
                buf0 = list(s._rx_buf)
                st0 = s.state
                s.ingest([f], 10.0)
                admitted = bool(s.ingested_frames)
                act = s.advance()
                c["n"] += 1
                if not admitted:
                    c["dropped"] += 1
                    continue
                c["admitted"] += 1
                c[f"admitted_{f.type.name}"] += 1
                if act.frames:
                    c["keys_reply"] += 1
                    if any(x.type is FrameType.CONNECT_ACK for x in act.frames):
                        c["keys_CONNECT_ACK"] += 1
                if s.state in (TurnState.LINGER, TurnState.DONE) and st0 not in (
                        TurnState.LINGER, TurnState.DONE):
                    c["teardown"] += 1
                if list(s._rx_buf) != buf0:
                    grew = s._rx_buf[len(buf0):] if s._rx_buf[:len(buf0)] == buf0 else None
                    if grew and any(g != true_next.payload for g in grew):
                        c["corrupt_bytes_accepted"] += 1
                    elif grew is None:
                        c["rx_buffer_reset"] += 1
                q1 = len(getattr(s, "_tx_queue", []) or [])
                if q1 < q0:
                    c["sender_retired_chunks"] += 1
            out.setdefault(cls, {})[name] = c
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--n", type=int, default=20000)
    ap.add_argument("--k", type=int, default=972)
    ap.add_argument("--rung", type=int, default=3)
    ap.add_argument("--seed", type=int, default=2026_09_27)
    args = ap.parse_args(argv)
    res = run(args.n, args.k, args.rung, args.seed)
    for cls, by in res.items():
        for name, c in by.items():
            n = c["n"]
            items = ", ".join(f"{k}={v}" for k, v in sorted(c.items()) if k != "n")
            print(f"{cls:<11}{name:<10} n={n}  {items}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
