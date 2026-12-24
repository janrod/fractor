#!/usr/bin/env python3
"""H-idle: how late an idle robust responder resolves a lone CONNECT on each H-ctl tier. `sim`.

The measurement of `docs/bench_results/v5_b4_protocol_2026-10-22.md` ("A defect found"), rebuilt as an
instrument: one CONNECT (the 232-bit block on rung 7, 5 or 6, the tiers of `arq.link._CONNECT_TIERS`) keyed 5 s
into an idle responder's window, through the station's `StreamingReceiver` with its crawl detector, at an AWGN
SNR. Reported per run: whether the CONNECT decoded, and the seconds past its end at which the window resolved
(0.29 s is a resolution at the frame's end). The owner's falsifier for H-idle option A: resolutions back near
0.3 s on every decodable tier, and no session slower (`scripts/run_crawl_expected_end.py`).

    python scripts/run_idle_connect_resolve.py --seeds 4
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

os.environ.setdefault("OMP_NUM_THREADS", "1")
_REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(_REPO), str(_REPO / "arq" / "tests")]

import numpy as np  # noqa: E402

TIERS = ((7, "tier 0, rung 7"), (5, "tier 1, rung 5"), (6, "tier 2, rung 6"))


def one(rung: int, snr: float, seed: int) -> tuple[bool, float]:
    from arq.frame import Frame, FrameType
    from arq.link import _ROBUST_CONNECT_BITS, AdaptiveLink
    from arq.phy import resample_rational
    from arq.streaming_rx import StreamingReceiver
    from arq.turn import TurnAction, TurnRole, TurnSession
    import test_crawl_burst_detector_rx as T

    a = AdaptiveLink(robust_control=True)
    tx = a._robust_ctl_link(rung, _ROBUST_CONNECT_BITS)
    f = Frame(type=FrameType.CONNECT, session_id=42, end_of_turn=True, burst_len=1, rate_idx=rung,
              payload=TurnSession(TurnRole.INITIATOR, session_id=42)._connect_payload())
    audio = resample_rational(np.asarray(tx.transmit_burst([f.to_bits(tx.k)]), float), float(tx.fs), T.FS)
    b = AdaptiveLink(robust_control=True)
    sess = TurnSession(TurnRole.RESPONDER, session_id=42, k=b.k, config=T._cfg(b))
    off = 5.0
    end = off + audio.size / T.FS
    cap = T._capture(audio, T.FS, snr4k_db=snr, duration_s=end + 160.0, at_s=off, seed=seed)
    rx = StreamingReceiver(b, sess)
    burst = rx.capture_burst(cap, TurnAction(listen_s=end + 140.0), 0.5)
    heard = any(h is not None and h.type is FrameType.CONNECT for h in burst.heard)
    return heard, float(burst.elapsed_at_stop_s) - end


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seeds", type=int, default=4)
    ap.add_argument("--snrs", type=float, nargs="+", default=[-15.0, -20.0])
    a = ap.parse_args(argv)
    print("sim: idle robust responder, lone CONNECT 5 s into the window, AWGN; s past the CONNECT's end")
    for rung, name in TIERS:
        cells = []
        for snr in a.snrs:
            runs = [one(rung, snr, s) for s in range(1, a.seeds + 1)]
            dec = sum(h for h, _ in runs)
            lates = ", ".join(f"{t:.1f}" for h, t in runs if h)
            cells.append(f"{snr:+.0f} dB: {dec}/{len(runs)} decoded; {lates or '-'}")
        print(f"  {name:16s} | " + " | ".join(cells))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
