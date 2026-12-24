#!/usr/bin/env python3
"""Payload timing search on the robust rungs: does it cost anything where it is not needed?

The bench found (2026-10-01, `RF-bench`) that through real SSB radios the split-baud payload
arrives 1.5-3.5 ms EARLY relative to its 300/420 Hz preamble -- group delay on the passband's
lower edge -- which rung 8 (5 ms symbols) cannot tolerate: 0/8 through the FTX-1F at +17 dB.
`SplitBaudConfig.payload_timing_search` re-times the payload on its own tone-energy
concentration; on the bench captures it takes 11/20 to 19/20 and loses none.

Two receivers are compared, paired seed for seed on the same audio:

* ``--mode search`` -- the search on EVERY frame (``payload_timing_search=True``). Measured
  first and REJECTED: on a correctly-timed ``moderate`` channel it cost rung 8 17-21 frames in
  128 (p < 1e-3), because a 5 ms symbol leaves a noisy metric no room.
* ``--mode retry`` (default) -- what ships: the preamble's timing first, and a re-timed second
  decode only when the frame CRC fails (``arq.phy.RungLink.robust_timing_retry``). The payload
  is a real CRC'd DATA frame, and the arms are ``RungLink`` with the retry off vs on, so this is
  the deployable's own receive path. By construction it cannot lose a frame; the run checks that
  and measures what it wins and costs.

This is the defect fix's no-regression gate, in `passband-sim` at each robust rung's OWN
geometry (fs 4000, the shipped preamble), paired seed for seed with the search off vs on:

* ``moderate``  -- ``ccir_moderate`` + 8 Hz dial offset (the crawl surface's channel), at the
  rung's declared floor and 1 dB below. Falsifier, written before the run: the search loses
  frames here (McNemar on the discordant pairs, p < 0.05 against it) on ANY rung -> not a
  default.
* ``ssb``       -- the same, plus a 6th-order Butterworth highpass at 250 Hz on the transmitted
  audio: a minimum-phase edge whose group delay is largest on the preamble's tones, the bench's
  mechanism in simulation. Expected: rung 8 fails with the search off and recovers with it on.

Also reports receive CPU (process time, threads pinned) off vs on, as a ratio.

    python scripts/run_payload_timing_search.py --seeds 128 --jobs 6
"""
from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import sys
import time
from dataclasses import replace
from functools import partial
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np  # noqa: E402

_REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_REPO))

from arq.phy import RungLink  # noqa: E402
from channel_sim.awgn import add_snr4k_noise, tx_power  # noqa: E402
from modem.split_baud import SplitBaudLink  # noqa: E402

RUNGS = (4, 5, 6, 7, 8, 9)
CFO_HZ, SEED_BASE = 8.0, 20261001


def _links(rung: int):
    base = RungLink(rung).ota
    return (base, SplitBaudLink(replace(base.cfg, payload_timing_search=True)))


def _audio(link: SplitBaudLink, bits, snr: float, seed: int, arm: str) -> np.ndarray:
    from channel_sim.profiles import compose, dial_offset_hz, make_profile
    from scipy.signal import butter, sosfilt
    fs = float(link.cfg.fs)
    rng = np.random.default_rng(seed)
    tx = np.asarray(link.transmit(bits), dtype=float)
    if arm == "ssb":
        tx = sosfilt(butter(6, 250.0, btype="highpass", fs=fs, output="sos"), tx)
    p_tx = tx_power(tx)
    fading = compose(make_profile("ccir_moderate", fs, snr4k_db=None, seed=seed, single_shot=True),
                     partial(dial_offset_hz, fs=fs, offset_hz=CFO_HZ))
    faded = fading(tx)
    lead = int(rng.integers(int(0.5 * fs), int(1.5 * fs)))
    window = np.concatenate([np.zeros(lead), faded, np.zeros(int(1.0 * fs))])
    noisy, _ = add_snr4k_noise(window, p_tx, float(snr), fs, rng=rng)
    return noisy


def _frame_bits(k: int, seed: int) -> np.ndarray:
    from arq.frame import HEADER_BITS, Frame, FrameType
    n_bytes = max(0, (k - HEADER_BITS - 16) // 8)          # header + CRC-16
    payload = np.random.default_rng(seed).integers(0, 256, n_bytes).astype(np.uint8).tobytes()
    return np.asarray(Frame(FrameType.DATA, seq=seed % 256, payload=payload).to_bits(k), dtype=int)


def _cell(task):
    rung, snr, arm, s0, s1, mode = task
    out = []
    if mode == "search":
        off, on = _links(rung)
        rx_off = lambda y: off.receive(y)[0]  # noqa: E731
        rx_on = lambda y: on.receive(y)[0]  # noqa: E731
        k, sb = off.message_bits, off
    else:
        l_off, l_on = RungLink(rung), RungLink(rung)
        l_off.robust_timing_retry = False
        rx_off = lambda y: l_off.receive_burst(y, 1)[0][0].bits  # noqa: E731
        rx_on = lambda y: l_on.receive_burst(y, 1)[0][0].bits  # noqa: E731
        k, sb = l_off.k, l_off.ota
    for s in range(s0, s1):
        seed = SEED_BASE + 1_000_003 * rung + 100_003 * int(round(snr * 10)) + s
        bits = (_frame_bits(k, seed) if mode == "retry"
                else np.random.default_rng(seed).integers(0, 2, k))
        y = _audio(sb, bits, snr, seed, arm)
        t0 = time.process_time(); m0 = rx_off(y); c0 = time.process_time() - t0
        t1 = time.process_time(); m1 = rx_on(y); c1 = time.process_time() - t1
        ok = lambda m: m is not None and np.array_equal(np.asarray(m)[:bits.size], bits)  # noqa: E731
        out.append({"rung": rung, "snr": snr, "arm": arm, "s": s, "mode": mode,
                    "off": bool(ok(m0)), "on": bool(ok(m1)), "cpu_off": c0, "cpu_on": c1})
    return out


def mcnemar_p(b: int, c: int) -> float:
    from math import comb
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    return min(1.0, 2 * sum(comb(n, i) for i in range(k + 1)) / 2 ** n)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--seeds", type=int, default=128)
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--rungs", default=",".join(map(str, RUNGS)))
    ap.add_argument("--mode", choices=("retry", "search"), default="retry")
    ap.add_argument("--out", default=str(_REPO / "results" / "payload_timing_search.json"))
    a = ap.parse_args(argv)
    from arq.rate_control import DEFAULT_LADDER
    tasks = []
    for r in (int(x) for x in a.rungs.split(",")):
        floor = float(DEFAULT_LADDER[r].snr_floor_db)
        for snr in (floor, floor - 1.0):
            for arm in ("moderate", "ssb"):
                for s0 in range(0, a.seeds, 16):
                    tasks.append((r, snr, arm, s0, min(s0 + 16, a.seeds), a.mode))
    t0 = time.time()
    with mp.Pool(a.jobs, maxtasksperchild=8) as pool:
        recs = [x for part in pool.imap_unordered(_cell, tasks) for x in part]
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(recs))
    print(f"{len(recs)} paired receptions in {time.time() - t0:.0f} s -> {a.out} (evidence: passband-sim)")
    print("rung  SNR    arm       off     on    off-only on-only  McNemar p   CPU on/off")
    for r in sorted({x["rung"] for x in recs}):
        for snr in sorted({x["snr"] for x in recs if x["rung"] == r}, reverse=True):
            for arm in ("moderate", "ssb"):
                c = [x for x in recs if x["rung"] == r and x["snr"] == snr and x["arm"] == arm]
                if not c:
                    continue
                n = len(c)
                k0, k1 = sum(x["off"] for x in c), sum(x["on"] for x in c)
                b = sum(x["off"] and not x["on"] for x in c)
                d = sum(x["on"] and not x["off"] for x in c)
                cpu = np.median([x["cpu_on"] / max(x["cpu_off"], 1e-9) for x in c])
                print(f"{r:>4} {snr:+5.1f}  {arm:8s} {k0:3d}/{n} {k1:3d}/{n}  {b:6d}  {d:6d}   {mcnemar_p(b, d):8.3g}   {cpu:.2f}x")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
