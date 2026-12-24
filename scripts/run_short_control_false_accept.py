"""F-a4 for the short control frame: false accepts through the armed receive path.

`docs/reference/prd_short_payload_frame.md` step 3 (a), falsifier F-a4. An end armed for a fade
fallback tries the short control candidate (rung 7 geometry, 96-bit lean block, L48) on EVERY
window, and below the floor the robust receiver returns wrong bits rather than nothing (step 1:
21 of 24 misses at -14 dB). So each armed window is one CRC-16 trial, and a CRC-valid frame then
has to carry the session's own 8-bit id to reach session state (`TurnSession.on_burst`).

Counts, per decoy class, over N windows each:
  crc_valid   -- `_receive_short_control` returned a frame (it passed CRC-16 and is lean)
  session_hit -- ...and its session_id matches the session's (would reach session state)

Decoys: pure noise; and real frames of every OTHER routing the receiver can see during a fade,
at -14..+10 dB -- a full rung-7 DATA frame (same waveform, L192, k=972: the likeliest confusion),
rung 8/9 DATA, rung 5 lean control and rung 6 CONNECT. Evidence class: passband-less `sim`
(AWGN at the rung's own 4 kHz), no fading -- a false accept is a decoder property, and fading
only lowers the SNR at which the same thing happens.

Analytic expectation: ~2^-16 = 1.5e-5 per window CRC-valid, 1/256 of that past the session id.
N = 1e4 per class can only bound the CRC-valid rate at ~3e-4 (95%); the session-id stage is
therefore not resolvable by measurement and stands on arithmetic.
"""
from __future__ import annotations

import argparse
import os
import sys
from multiprocessing import Pool
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402

SESSION_ID = 0x5A


def _decoy(kind: str, rng: np.random.Generator):
    """(audio at 4 kHz, signal power or None) for one window of decoy class ``kind``."""
    from arq.frame import Frame, FrameType
    from arq.link import AdaptiveLink
    from arq.phy import RungLink
    fs = 4000
    if kind == "noise":
        return rng.standard_normal(int(8.0 * fs)), None
    sid = int(rng.integers(0, 256))
    if kind in ("r19_data", "r20_data", "r21_data"):
        rung = int(kind[1:3])
        link = RungLink(rung)
        bits = rng.integers(0, 2, link.k)
        return link.transmit_burst([bits]), link
    if kind == "CONTROL_short":
        # Positive control: the real thing, carrying this session's id. Must come back valid,
        # or every zero below measures a broken harness.
        link = AdaptiveLink()._robust_ctl_link(7, 96)
        f = Frame(type=FrameType.ACK, session_id=SESSION_ID, ack_seq=int(rng.integers(0, 256)),
                  rate_idx=7, end_of_turn=True)
        return link.transmit_burst([f.to_bits(link.k)]), link
    if kind == "r17_ctl":
        link = AdaptiveLink()._robust_ctl_link(5, 96)
        f = Frame(type=FrameType.ACK, session_id=sid, ack_seq=int(rng.integers(0, 256)),
                  rate_idx=5, end_of_turn=True)
        return link.transmit_burst([f.to_bits(link.k)]), link
    if kind == "r18_connect":
        link = AdaptiveLink()._robust_ctl_link(6, 232)
        f = Frame(type=FrameType.CONNECT, session_id=sid, payload=rng.integers(0, 256, 12).astype(np.uint8).tobytes(),
                  rate_idx=6, end_of_turn=True)
        return link.transmit_burst([f.to_bits(link.k)]), link
    raise ValueError(kind)


def _chunk(args):
    kind, seed, n, snrs = args
    from arq.link import AdaptiveLink
    from channel_sim.awgn import add_snr4k_noise
    rng = np.random.default_rng(seed)
    rx = AdaptiveLink()
    rx._consecutive_silent = 3                       # armed, as during a fade
    assert rx._short_control_rx
    crc = hit = 0
    for i in range(n):
        audio, link = _decoy(kind, rng)
        if link is not None:
            pad = np.zeros(int(1.0 * 4000))
            x = np.concatenate([pad, audio, pad])
            y, _v = add_snr4k_noise(x, float(np.mean(audio ** 2)), snrs[i % len(snrs)], 4000,
                                    rng=rng)
        else:
            y = audio
        if kind == "CONTROL_short":
            y, _v = add_snr4k_noise(x, float(np.mean(audio ** 2)), 10.0, 4000, rng=rng)
        got = rx._receive_short_control(y)
        if got is not None:
            crc += 1
            hit += int(got[0][0].session_id == SESSION_ID)
    return kind, crc, hit, n


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--noise", type=int, default=10000)
    ap.add_argument("--frames", type=int, default=1000, help="windows per real-frame decoy class")
    ap.add_argument("--jobs", type=int, default=4)
    args = ap.parse_args(argv)
    snrs = (-14.0, -11.0, -8.0, -4.0, 0.0, 10.0)
    classes = [("CONTROL_short", max(24, args.frames // 10)), ("noise", args.noise)] + [(k, args.frames) for k in
                                         ("r19_data", "r20_data", "r21_data", "r17_ctl",
                                          "r18_connect")]
    tasks = []
    for ci, (kind, n) in enumerate(classes):
        per = max(1, n // (4 * args.jobs))
        for j, start in enumerate(range(0, n, per)):
            tasks.append((kind, 1_000_003 * ci + j, min(per, n - start), snrs))
    tot: dict[str, list[int]] = {}
    with Pool(args.jobs, maxtasksperchild=1) as pool:
        for kind, crc, hit, n in pool.imap_unordered(_chunk, tasks):
            t = tot.setdefault(kind, [0, 0, 0])
            t[0] += crc; t[1] += hit; t[2] += n
    c_crc, c_hit, c_n = tot["CONTROL_short"]
    if c_hit < 0.9 * c_n:
        print(f"HARNESS FAILED ITS KNOWN-GOOD CHECK: {c_hit}/{c_n} real short frames at +10 dB")
        return 2
    print("F-a4: armed short-control candidate against decoys (sim, AWGN at 4 kHz)")
    print(f"{'decoy':<14}{'windows':>9}{'crc_valid':>11}{'session_hit':>13}{'95% upper, crc':>16}")
    for kind, _n in classes:
        crc, hit, n = tot[kind]
        upper = 3.0 / n if crc == 0 else float("nan")
        print(f"{kind:<14}{n:>9}{crc:>11}{hit:>13}{upper:>16.1e}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
