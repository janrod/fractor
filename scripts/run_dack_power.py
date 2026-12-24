#!/usr/bin/env python3
"""H-dack20: why is the detected ACK missed at depth, timing or sizing? `passband-sim`.

The trace of 2026-10-18 (`run_dack_depth.py`'s -20 dB sessions, seeds 1 and 3, every keyed ACK and
every span the detector was handed, logged with the sim's clock) found two faults:

* **Timing.** The listener searches the first `DackPhy.search_s` = 3.0 s of the span it is handed, sized
  from the bench's rung-3 reply onsets (median 0.66-0.70 s, `reply_arrival_2026-09-29.md`). At depth the
  responder resolves a robust burst late, and its ACKs began 10.5-33.8 s into the initiator's span
  (5 of 5 in seed 3, all missed). A coded ACK is decoded wherever it lands; the detected one is not.
* **Sizing.** Every ACK was 8192 chips, sized by `chips_for_floor` for its route rung's floor (rung 14,
  -14.4 dB@4k). That floor is measured on the route rung's own emission, the design points on the ACK's,
  and the two are not keyed at the same power: with the natural drive (no `--tx-peak`,
  `arq.phy.cap_natural_drive`) a robust burst is capped at peak 0.45 at its own 4 kHz and peaks ~0.57
  at the card, while the ACK keys at its natural 0.317, 6.9 dB less average power (with `--tx-peak`,
  ~1.8 dB, its higher PAPR). The detector itself is sound at its design point (16/16 at -20 dB, 24 576
  chips, AWGN, the ACK 1 s into the window, the station's `DackPhy.detect`).

Diagnostic arms, each the station's full-ladder session of `run_dack_depth.py` (1500 B, the same seeds
and SNRs; the shipped detected arm and the coded arm are the committed rows of 2026-10-17,
`results/dack_depth/runs_fixed.json`, which the trace reproduced exactly: seed 3 at -20 dB, 36 key-downs,
2214 s):

* ``sized``       the shipped search; the length chosen for the route rung's floor minus the power the
                  ACK is keyed below the route rung's emission (both after the station's drive).
* ``wide``        the shipped length; the listener searches the whole span it is handed (every lag at
                  which a code fits), at the same total false-alarm budget. A bound, not a design: its
                  CPU is reported per session.
* ``wide_sized``  both.

Reading rule, written 2026-10-18 before the run:
* timing binds if ``wide_sized`` hears at least 90% of the ACKs it keys at -20 dB and ``sized`` hears
  under 50%;
* sizing binds as well if ``wide`` hears under 90% at -20 dB where ``wide_sized`` hears at least 90%;
* none of the arms lands: whichever binds goes to the owner as a design question (where the search is
  anchored, or how the ACK is sized and keyed), with the time and CPU each arm costs at -11 / -15 / -20 dB.

SNR labels: the sim's band floor is referenced to the first burst (the coherent rung-3 CONNECT), so a
robust burst arrives 6.6 dB above the label and the ACK 0.3 dB below it (natural drive).

Instrument history, before any row: a first version (sizing arms only, the route power capped after
resampling, 4.6 dB) was stopped twice with no row written: once for the cap order (the station caps
before resampling, 6.6 dB), then when the timeline trace showed the timing fault it could not see.

    JOBS=8 python scripts/run_dack_power.py results/dack_power/runs.json
    python scripts/run_dack_power.py --report results/dack_power/runs.json
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import json  # noqa: E402
import sys  # noqa: E402
from multiprocessing import get_context  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(_REPO), str(_REPO / "scripts")]
SNRS = tuple(float(x) for x in os.environ.get("SNRS", "-11,-15,-20").split(","))
SEEDS = tuple(int(x) for x in os.environ.get("SEEDS", "1,2,3,4,5,6").split(","))
ARMS = tuple(os.environ.get("ARMS", "sized,wide,wide_sized").split(","))
BYTES = int(os.environ.get("BYTES", "1500"))
REFERENCE = _REPO / "results" / "dack_depth" / "runs_fixed.json"
_STATS: dict = {}


def _active_power(x: np.ndarray) -> float:
    a = np.asarray(x, dtype=float)
    a = a[np.abs(a) > 1e-9]
    return float(np.mean(a ** 2))


def route_emission(route: int) -> tuple[float, float]:
    """(active power, peak) of a control frame on ``route`` as the station keys it (natural drive)."""
    got = _STATS.get(("route", route))
    if got is None:
        from arq.frame import Frame, FrameType
        from arq.phy import RungLink, cap_natural_drive, resample_rational
        rl = RungLink(int(route))
        bits = Frame(type=FrameType.KEEPALIVE, session_id=1, seq=0, payload=b"").to_bits(rl.k)
        # The station's order: the drive cap at the rung's own rate, then `play()` resamples to the
        # card (the sim: `_transmit`, then `RadioChannel.emit`). A robust burst capped at 4 kHz peaks
        # ~0.57 once resampled, 6.6 dB above rung 3; capping after resampling would read 4.6 dB.
        x = cap_natural_drive(np.asarray(rl.transmit_burst([bits]), dtype=float))
        if abs(float(rl.fs) - 48000.0) > 1e-6:
            x = resample_rational(x, float(rl.fs), 48000.0)
        got = _STATS[("route", route)] = (_active_power(x), float(np.max(np.abs(x))))
    return got


def ack_emission(chips: int) -> tuple[float, float]:
    got = _STATS.get(("ack", chips))
    if got is None:
        from modem.detected_ack import DetectedAck
        a = DetectedAck(int(chips)).audio(0)
        got = _STATS[("ack", chips)] = (_active_power(a), float(np.max(np.abs(a))))
    return got


def sized_chips(route: int) -> int:
    """The design length for the route rung's floor, less the power the ACK is keyed below it."""
    from arq.rate_control import DEFAULT_LADDER
    from modem.detected_ack import DESIGN_POINTS, chips_for_floor
    p_route, _ = route_emission(route)
    floor = float(DEFAULT_LADDER[int(route)].snr_floor_db)
    # The ACK's power is the same at every design length (one chip waveform); the shortest one stands in.
    p_ack, _ = ack_emission(DESIGN_POINTS[0][1])
    return chips_for_floor(floor - max(0.0, 10.0 * np.log10(p_route / p_ack)))


def wide_detect(dphy, audio, fs) -> int | None:
    """`DackPhy.detect` over EVERY lag of the span, tiled as consecutive ``search_s`` searches.

    One search over an 85 s span would hold the 24 576-chip code's spectra at nfft 2^18 (12.9 GB), so
    the span is cut into tiles of the shipped search width, each searched over its own slice; the
    false-alarm budget is split over lengths and tiles (Bonferroni), so the total per window is the
    shipped one. Shortest length first, first detection wins, as `DackPhy.detect` does.
    """
    from arq.link import _DACK_POINTS, DackPhy
    from arq.phy import resample_rational
    x = np.asarray(audio, dtype=float)
    if abs(float(fs) - DackPhy.KEY_FS) > 1e-6:
        x = resample_rational(x, float(fs), DackPhy.KEY_FS)
    span_s = x.size / DackPhy.KEY_FS
    lengths = [c for _, c in _DACK_POINTS]
    w = dphy.search_s
    for chips in lengths:
        ack = dphy.ack(chips)
        code_s = ack.n_chips / ack.pb.symbol_rate
        starts = np.arange(0.0, max(w, span_s - code_s), w)
        for c in starts:
            i0 = int(round(c * DackPhy.KEY_FS))
            i1 = int(round((c + w + code_s + 0.3) * DackPhy.KEY_FS))
            d = ack.detect(x[i0:i1], w, pfa=dphy.pfa / len(lengths) / len(starts))
            if d.code is not None:
                return int(d.code)
    return None


def job(task):
    arm, snr, seed = task
    import time

    import arq.link as L
    import arq.protosim as P
    import arq.wallclock_sim as W
    import run_crawl_fidelity_e2e as e2e
    orig_payload = P._payload
    P._payload = lambda n: orig_payload(BYTES)       # one() hard-codes 60 B
    keyed: list = []
    det_cpu = [0.0, 0]
    orig_tx, orig_det = L.DackPhy.transmit, L.DackPhy.detect

    def tx(self, link, code, chips, route_rung):
        if arm in ("sized", "wide_sized"):
            chips = sized_chips(route_rung)
        keyed.append((int(chips), int(route_rung)))
        return orig_tx(self, link, code, chips, route_rung)

    def det(self, link, audio, fs):
        t0 = time.process_time()
        try:
            if arm in ("wide", "wide_sized"):
                return wide_detect(self, audio, fs)
            return orig_det(self, link, audio, fs)
        finally:
            det_cpu[0] += time.process_time() - t0
            det_cpu[1] += 1
    L.DackPhy.transmit, L.DackPhy.detect = tx, det
    built = []
    orig = W.build_stations

    def build(*a, **k):
        k["detected_ack"] = True
        st = orig(*a, **k)
        built.append(st)
        return st
    W.build_stations = build
    row = e2e.one(("real", seed, snr, 6000.0, "full", "det"))
    a, b = built[-1]
    return {"ack": arm, "snr": snr, "seed": seed,
            **{k: row[k] for k in ("bit_exact", "both_done", "keydowns", "virtual_s", "error",
                                   "established_at_s")},
            "dack_keyed": int(a.link.detected_ack_txs + b.link.detected_ack_txs),
            "dack_heard": int(a.link.detected_ack_rxs + b.link.detected_ack_rxs),
            "chips_keyed": sorted({c for c, _ in keyed}), "routes": sorted({r for _, r in keyed}),
            "detect_cpu_s": round(det_cpu[0], 1), "detect_calls": det_cpu[1]}


def report(rows) -> None:
    ref = json.loads(REFERENCE.read_text()) if REFERENCE.exists() else []
    allrows = rows + [dict(r, ack=("shipped" if r["ack"] == "detected" else r["ack"])) for r in ref]
    arms = ("coded", "shipped") + tuple(a for a in ("sized", "wide", "wide_sized") if any(r["ack"] == a for r in rows))
    ok = lambda r: bool(r["bit_exact"] and r["both_done"])  # noqa: E731
    print(f"{'SNR':>5} {'arm':<11}{'done':>5} {'median s':>9} {'heard/keyed':>12} {'detect CPU s':>13}  chips keyed")
    heard_at = {}
    for snr in SNRS:
        for arm in arms:
            r = [x for x in allrows if x["snr"] == snr and x["ack"] == arm and x["seed"] in SEEDS]
            if not r:
                continue
            med = float(np.median([x["virtual_s"] for x in r]))
            keyed = sum(x.get("dack_keyed", 0) for x in r)
            heard = sum(x.get("dack_heard", 0) for x in r)
            cpu = sum(x.get("detect_cpu_s", 0.0) for x in r) / len(r)
            chips = sorted({c for x in r for c in x.get("chips_keyed", [])})
            heard_at[(arm, snr)] = heard / keyed if keyed else float("nan")
            print(f"{snr:+5.0f} {arm:<11}{sum(map(ok, r)):>3}/{len(r)} {med:>9.0f} {heard:>5}/{keyed:<6} "
                  f"{(f'{cpu:.0f}/session' if 'detect_cpu_s' in r[0] else '-'):>13}  {chips or ''}")
    h = lambda arm: heard_at.get((arm, -20.0), float("nan"))  # noqa: E731
    print(f"timing binds: {h('wide_sized') >= 0.9 and h('sized') < 0.5} "
          f"(wide_sized {h('wide_sized'):.0%}, sized {h('sized'):.0%} at -20 dB)")
    print(f"sizing binds as well: {h('wide') < 0.9 <= h('wide_sized')} (wide {h('wide'):.0%})")


def main() -> int:
    if sys.argv[1] == "--report":
        report(json.loads(Path(sys.argv[2]).read_text()))
        return 0
    tasks = [(a, s, sd) for s in SNRS for sd in SEEDS for a in ARMS]
    tasks.sort(key=lambda t: t[1])                    # the deepest (slowest) first
    with get_context("spawn").Pool(int(os.environ.get("JOBS", "6")), maxtasksperchild=1) as pool:
        rows = pool.map(job, tasks, chunksize=1)
    out = Path(sys.argv[1])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rows, indent=1))
    report(rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
