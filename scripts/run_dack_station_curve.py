#!/usr/bin/env python3
"""The detected ACK's P(detect) through the station's own gate, against its arrival SNR (instrument, `sim`).

BACKLOG 2aa (`docs/bench_results/dack_drive_gap_2026-12-03.md`). `modem.detected_ack.DESIGN_POINTS` (the SNR at which
each length reaches P(detect) >= 0.99, which `chips_for_floor` sizes by) were measured by
`scripts/run_ack_detection_chain.py` with its own copy of the detector, an empirical threshold at P(fa) 0.01 per window
and a +-0.25 s window. The station runs `arq.link.DackPhy.detect`: every design length searched, a closed-form
threshold at P(fa) 1e-3 per window split over the lengths, over a 3 s search. This measures that gate, so a simulator
can draw a detected ACK's fate from the station's own curve and a sizing rule can be checked against it.

Each trial keys one code with `DackPhy.transmit` (the anchor's keying bracket), places the key-down so the code starts
0.3-1.2 s into the window (s366's codes started 0.3-1.1 s in), passes it through the channel (AWGN, or
`channel_sim.profiles` ccir_moderate, single shot), shifts it by the rig offset, adds AWGN at the arrival SNR@4k
referenced to the code's own keyed power, and asks `DackPhy.detect` with the receiver's `last_cfo_hz` either the true
offset (``removed``: BACKLOG 2ac fixed) or ``None`` (``raw``: `main` on a robust route). A hit is the keyed code; a
wrong code counts as a false detection. Noise-only windows give the false-alarm rate.

Reading rule, written 2026-12-03 before the run:
* a design point holds for the station if ``removed`` on ccir_moderate detects >= 0.95 of trials at it (40 trials:
  >= 38 of 40); one that detects < 0.90 (<= 35 of 40) is optimistic for the station's gate, and the table gives the
  SNR at which the gate reaches 0.95 instead;
* the false-alarm rate on noise-only windows must sit at or under the budget (1e-3 a window: 0 or 1 in 400);
* ``raw`` against ``removed`` gives 2ac's cost at the bench's 12.5 Hz.

    JOBS=8 python scripts/run_dack_station_curve.py results/dack_station_curve/runs.json
    python scripts/run_dack_station_curve.py --report results/dack_station_curve/runs.json
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import argparse  # noqa: E402
import json  # noqa: E402
import sys  # noqa: E402
from multiprocessing import get_context  # noqa: E402
from pathlib import Path  # noqa: E402
from types import SimpleNamespace  # noqa: E402

import numpy as np  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

FS = 48000.0
OFFSET_HZ = 12.5
LENGTHS = (4096, 8192, 24576)
REL_DB = (-6.0, -4.0, -2.0, 0.0, 2.0)
CHANNELS = ("awgn", "ccir_moderate")
CONDITIONS = ("removed", "raw")


def _shift(x: np.ndarray, hz: float) -> np.ndarray:
    from scipy.signal import hilbert
    return np.real(hilbert(x) * np.exp(2j * np.pi * hz * np.arange(x.size) / FS))


def trial(args: tuple) -> dict:
    """One window: ``chips`` keyed (or nothing, ``chips`` 0) at ``snr`` on ``channel``; the station's verdict."""
    chips, snr, channel, cond, seed = args
    from arq.link import DackPhy
    from channel_sim.awgn import add_snr4k_noise, tx_power
    from modem.detected_ack import DESIGN_POINTS, DetectedAck
    rng = np.random.default_rng(seed)
    phy = DackPhy()
    phy.reply_sized_search = False                       # the fixed 3 s search: one window, no history
    link = SimpleNamespace(last_cfo_hz=(OFFSET_HZ if cond == "removed" else None), anchor=3)
    longest = DetectedAck(max(c for _, c in DESIGN_POINTS)).airtime_s
    n = int((phy.search_s + longest + 1.0) * FS)
    x = np.zeros(n)
    code = int(rng.integers(0, 8))
    if chips:
        audio, _ = phy.transmit(link, code, int(chips), 5)
        p_ref = tx_power(audio)
        if channel == "ccir_moderate":
            from channel_sim.profiles import make_profile
            y = make_profile("ccir_moderate", FS, snr4k_db=None, seed=seed, single_shot=True)(audio)
            audio = np.real(y) if np.iscomplexobj(y) else np.asarray(y, float)
        audio = _shift(audio, OFFSET_HZ)
        start = int((rng.uniform(0.3, 1.2) - phy.LEAD_S) * FS)
        x[start:start + audio.size] = audio[: n - start]
    else:
        p_ref = tx_power(phy.transmit(link, 0, 4096, 5)[0])
    y, _ = add_snr4k_noise(x, p_ref, float(snr), FS, rng=rng)
    got = phy.detect(link, y, FS)
    return {"chips": int(chips), "snr": float(snr), "channel": channel, "cond": cond, "seed": int(seed),
            "hit": bool(chips) and got == code, "wrong": got is not None and (not chips or got != code)}


def plan(trials: int, noise: int, lengths=LENGTHS, seed0: int = 1) -> list[tuple]:
    from modem.detected_ack import DESIGN_POINTS
    design = {c: s for s, c in DESIGN_POINTS}
    jobs, seed = [], int(seed0)
    for ch in CHANNELS:
        for cond in CONDITIONS:
            for chips in lengths:
                for rel in REL_DB:
                    for _ in range(trials):
                        jobs.append((chips, design[chips] + rel, ch, cond, seed))
                        seed += 1
    for _ in range(noise):
        jobs.append((0, 0.0, "awgn", "removed", seed))
        seed += 1
    return jobs


def report(rows: list[dict]) -> None:
    from modem.detected_ack import DESIGN_POINTS
    design = {c: s for s, c in DESIGN_POINTS}
    noise = [r for r in rows if r["chips"] == 0]
    print(f"noise-only windows: {sum(r['wrong'] for r in noise)} detections in {len(noise)}")
    for ch in CHANNELS:
        for chips in sorted({r["chips"] for r in rows if r["chips"]}):
            print(f"\n{ch}, {chips} chips (design point {design[chips]:+.0f} dB@4k)")
            print("  arrival dB@4k | removed       | raw")
            for snr in sorted({r["snr"] for r in rows if r["chips"] == chips and r["channel"] == ch}):
                cells = []
                for cond in CONDITIONS:
                    sel = [r for r in rows if (r["chips"], r["snr"], r["channel"], r["cond"]) == (chips, snr, ch, cond)]
                    cells.append(f"{sum(r['hit'] for r in sel):3d}/{len(sel):<3d} ({sum(r['wrong'] for r in sel)} wrong)")
                print(f"  {snr:+6.1f}        | " + " | ".join(cells))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("out", nargs="?", default="results/dack_station_curve/runs.json")
    ap.add_argument("--trials", type=int, default=40)
    ap.add_argument("--noise", type=int, default=400)
    ap.add_argument("--lengths", default=",".join(map(str, LENGTHS)), help="comma-separated chip lengths")
    ap.add_argument("--seed0", type=int, default=1, help="first trial seed (a second run starts past the first's)")
    ap.add_argument("--report", action="store_true", help="print the table from an earlier run's rows")
    a = ap.parse_args(argv)
    out = Path(a.out)
    if a.report:
        report(json.loads(out.read_text())["rows"])
        return 0
    jobs = plan(a.trials, a.noise, tuple(int(c) for c in a.lengths.split(",")), a.seed0)
    with get_context("spawn").Pool(int(os.environ.get("JOBS", "4"))) as pool:
        rows = []
        for i, r in enumerate(pool.imap_unordered(trial, jobs, chunksize=4), 1):
            rows.append(r)
            if i % 200 == 0:
                print(f"{i}/{len(jobs)}", flush=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"offset_hz": OFFSET_HZ, "trials": a.trials, "rows": rows}))
    report(rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
