"""Where does a floor decode spend its time? (instrument, `passband-sim`, 2026-09-29)

The 0 dB bench found the receiver taking ~2.9 s to answer (13-16 decode slots, localize ~1 s,
decode 1-3 s) where it takes ~0.3-0.8 s at 7 dB, and the sender's 3.08 s listen window could not
hold a reply that late. This reproduces the station's receive of one 8-frame rung-3 DATA burst
exactly as the bench station ran it (`AdaptiveLink(frac_spaced=True, n_taps=12)`, streaming slot
count from the span), at a strong and a floor SNR, and reports process time and a cProfile of
the floor case. Threads pinned (CLAUDE.md measurement discipline); timing is a ratio on this
machine, not a Pi budget.
"""
from __future__ import annotations

import os
for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(v, "1")
import argparse, cProfile, io, pstats, sys, time
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from arq.frame import Frame, FrameType  # noqa: E402
from arq.link import AdaptiveLink  # noqa: E402
from channel_sim.awgn import add_snr4k_noise, tx_power  # noqa: E402

FS = 48000.0


PAD_S = 0.6


def burst_window(snr_db: float, rung: int, n: int, seed: int):
    tx = AdaptiveLink()
    frames = [Frame(type=FrameType.DATA, rate_idx=rung, session_id=7, seq=i, burst_len=n,
                    end_of_turn=(i == n - 1), payload=bytes(np.random.default_rng([seed, i])
                                                            .integers(0, 256, 100, dtype=np.uint8)))
              for i in range(n)]
    tx._ctl  # noqa: B018  (link built; transmit at the requested rung directly)
    link = tx.link(rung)
    audio = link.transmit_burst([f.to_bits(link.k) for f in frames])
    rng = np.random.default_rng(seed)
    pad = np.zeros(int(PAD_S * FS))
    x = np.concatenate([pad, audio, pad])
    y, _ = add_snr4k_noise(x, tx_power(audio), snr_db, FS, rng=rng)
    return y


def decode(rx: AdaptiveLink, window: np.ndarray, rung: int, n: int):
    slot_s = window.size / FS
    t0 = time.process_time()
    heard, meas, used = rx.receive(window, n, fs=FS,
                                   slots_at=lambda r: rx.link(r).slots_in_span(slot_s))
    return time.process_time() - t0, sum(h is not None for h in heard), rx.last_decode_slots, \
        rx.last_decode_passes


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rung", type=int, default=3)
    ap.add_argument("--frames", type=int, default=8)
    ap.add_argument("--snr", type=float, nargs="+", default=[20.0, 3.0, 0.0])
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--taps", type=int, default=12)
    ap.add_argument("--profile-snr", type=float, default=0.0)
    ap.add_argument("--pad", type=float, default=0.6, help="silence each side of the burst, s")
    ap.add_argument("--no-profile", action="store_true")
    a = ap.parse_args()
    global PAD_S
    PAD_S = a.pad
    for snr in a.snr:
        ts, oks = [], []
        for r in range(a.reps):
            rx = AdaptiveLink(frac_spaced=True, n_taps=a.taps)
            w = burst_window(snr, a.rung, a.frames, 100 + r)
            dt, ok, slots, passes = decode(rx, w, a.rung, a.frames)
            ts.append(dt); oks.append(ok)
        print(f"SNR {snr:+5.1f} dB  decode process-time {np.median(ts):6.2f} s "
              f"(min {min(ts):.2f}, max {max(ts):.2f})  frames ok {oks}  slots {slots} passes {passes}",
              flush=True)
    if a.no_profile:
        return
    rx = AdaptiveLink(frac_spaced=True, n_taps=a.taps)
    w = burst_window(a.profile_snr, a.rung, a.frames, 100)
    pr = cProfile.Profile(); pr.enable(); decode(rx, w, a.rung, a.frames); pr.disable()
    s = io.StringIO(); pstats.Stats(pr, stream=s).sort_stats("cumulative").print_stats(28)
    print(s.getvalue())


if __name__ == "__main__":
    main()
