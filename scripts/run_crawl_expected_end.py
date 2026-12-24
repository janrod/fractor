#!/usr/bin/env python3
"""Deep turns wait for the ceiling: does decoding at the commanded rung's end shorten them? `passband-sim`.

Found 2026-10-18 tracing H-dack20 (`scripts/run_dack_power.py`). In a deep full-ladder session the
responder's DATA window resolved a rung-14 burst at its 77.5 s ceiling, ~30 s after the burst ended,
with the crawl detector armed (2 detections, 2 scheduled decodes, 0 hits, 7 refused). The O2 detector
schedules a decode at the end of every candidate geometry of the detected preamble length, shortest
first; the gate-12 damage bound (owner, 2026-10-05: `CRAWL_DETECT_WINDOW_DECODES` = 2, and a miss drops
the whole detection) then spends both decodes on the shorter candidates (control frames, rungs 7-9),
which end while rung 14's 42.6 s frame is still on the air, and the window falls back to its ceiling.
Rung 14 landed (2026-10-14) after the bound was chosen. Every incumbent finds a burst's end from the
known length of the mode the peer was told to use (`docs/reference/prior_art_arq.md`, "Nobody guesses
at turnaround timing"); the receiver here knows it too (`AdaptiveLink.rx_rung`, receiver-commanded).

Arm ``expect`` (a diagnostic, not a design): in the RESPONDER's in-session windows (the DATA receiver in
this one-way scenario), a detection whose candidates include the commanded rung's link schedules that
geometry's end only. Every other window, and every other rule (the 2-decode budget, a miss dropping
the detection), is the shipped one. Run with the coded ACK and the detected ACK; the shipped rows are
the committed ones of 2026-10-17 (`results/dack_depth/runs_fixed.json`), which the trace reproduced
exactly.

Reading rule, written 2026-10-18 before the run:
* the mechanism is confirmed if, under ``expect``, the responder's in-session windows that heard a
  frame stop before their ceiling at least 80% of the time at -20 dB (shipped, from the trace of seed 3
  at -20 dB: 1 of 12; the stop is compared with the ceiling, since a window that decodes the handoff
  at its ceiling still reports `end_of_turn`);
* the arm's value is its median session time against shipped at -11 / -15 / -20 dB, per ACK type, and
  whether it completes on every seed shipped completes. Gate 12's bound is the owner's, so the
  numbers go to the owner either way.

SNR labels are the coherent anchor's: robust frames run 6.6 dB above them (natural drive).

After the run (2026-10-18): the shipped arm's window tally and the 6 s search were first run through
wrappers calling this file's `job` unchanged; their options were then folded in here (`ARMS=shipped`,
`SEARCH_S`), and one session re-run through them reproduced its row.

Instrument amendment, before any row: the first launch tallied windows by their stop reason, which
reads `end_of_turn` for a window that decoded the handoff at its ceiling; stopped after 5 minutes with
no row written, and restarted comparing each window's stop with its ceiling.

Fading leg (owner GO 2026-10-19: "fading and two-way falsifiers before default-on"; the two-way leg ran on the radios
2026-10-20, `s_span_fix_check_2026-10-20.md`). Reading rule, written 2026-10-20 before the run, arms ``shipped`` and
``both`` (`expected_end_decode` + `reply_sized_search`, the deployable pair), detected ACK, ``FADE=moderate``,
-15 and -20 dB, 8 seeds:
* F1: ``both`` completes on every seed ``shipped`` completes, bit-exact, with no exception;
* F2: its median session is <= 1.00x shipped's at -20 dB and <= 1.02x at -15 dB;
* reported, not judged: key-downs, detected ACKs keyed / heard, and the DATA windows stopped before their ceiling.

    ACKS=detected ARMS=shipped,both FADE=moderate SNRS=-15,-20 SEEDS=1,2,3,4,5,6,7,8 JOBS=10 \
        python scripts/run_crawl_expected_end.py results/crawl_expected_end/fade_2026-10-20.json

Per-family estimate (owner GO 2026-10-21; `DackPhy` keeps one reply-time estimate per family of our own last
key-down), rule written before its run: arm ``both`` on AWGN hears >= 90% of its detected ACKs at -20 dB (the single
estimate: 18/24), median <= 1352 s, and -11 / -15 dB within 1.02x of 825 / 951 s.

    ACKS=detected ARMS=both JOBS=10 python scripts/run_crawl_expected_end.py results/crawl_expected_end/family_2026-10-21.json

Seeded arm (2026-10-20, for the owner's call on H-dack20's bootstrap miss), rule written before its run: at -20 dB
AWGN the ``seeded`` arm (H-ceil + the reply-sized search, a 6 s first window after a robust key-down) hears >= 90% of
its detected ACKs (``flag_rs``: 18/24), with a median <= ``flag_rs``'s 1352 s, and -11 / -15 dB stay within 1.02x
of ``flag_rs`` (825 / 951 s).

    ACKS=detected ARMS=seeded JOBS=10 python scripts/run_crawl_expected_end.py results/crawl_expected_end/seeded_2026-10-20.json

H-dack20 reading rule, written 2026-10-19 before the run (arm ``flag`` + ``REPLY_SIZED=1``, detected ACK, the
deployable H-ceil and the deployable reply-sized search, which also carries the best-ratio length fix):
* F1: at -20 dB the detected ACK is heard on >= 90% of those keyed (the 6 s search: 18/18; the shipped 3 s
  with H-ceil's prototype: 6/30), every seed completes;
* F2: the -20 dB median session is <= 1.05x the 6 s search's 1306 s;
* F3: at -11 / -15 dB every seed completes, 18/18 heard, the median within 1.02x of the shipped detected rows
  (825 / 942 s).

    JOBS=8 python scripts/run_crawl_expected_end.py results/crawl_expected_end/runs.json
    ARMS=shipped JOBS=8 python scripts/run_crawl_expected_end.py results/crawl_expected_end/shipped.json
    ACKS=detected SEARCH_S=6 JOBS=4 python scripts/run_crawl_expected_end.py results/crawl_expected_end/expect_s6.json
    ACKS=detected ARMS=flag REPLY_SIZED=1 JOBS=8 python scripts/run_crawl_expected_end.py results/crawl_expected_end/rs.json
    python scripts/run_crawl_expected_end.py --report results/crawl_expected_end/runs.json
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import json  # noqa: E402
import sys  # noqa: E402
from collections import Counter  # noqa: E402
from multiprocessing import get_context  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(_REPO), str(_REPO / "scripts")]
SNRS = tuple(float(x) for x in os.environ.get("SNRS", "-11,-15,-20").split(","))
SEEDS = tuple(int(x) for x in os.environ.get("SEEDS", "1,2,3,4,5,6").split(","))
ACKS = tuple(os.environ.get("ACKS", "coded,detected").split(","))
ARMS = tuple(os.environ.get("ARMS", "expect").split(","))
#: The detected ACK's search width (`DackPhy.search_s`, shipped 3.0 s); set to widen it in every arm.
SEARCH_S = float(os.environ["SEARCH_S"]) if os.environ.get("SEARCH_S") else None
#: A Watterson profile name (`channel_sim.get_profile`) applied to every emission; unset = AWGN as before.
FADE = os.environ.get("FADE") or None
#: H-dack20 (2026-10-19): the deployable reply-sized search (`DackPhy.reply_sized_search`) in every arm.
REPLY_SIZED = os.environ.get("REPLY_SIZED") == "1"
BYTES = int(os.environ.get("BYTES", "1500"))
REFERENCE = _REPO / "results" / "dack_depth" / "runs_fixed.json"


def job(task):
    arm, ack, snr, seed = task
    import dataclasses

    import arq.protosim as P
    import arq.streaming_rx as srx
    import arq.wallclock_sim as W
    import run_crawl_fidelity_e2e as e2e
    from arq.turn import TurnRole
    op = P._payload
    P._payload = lambda n: op(BYTES)                  # one() hard-codes 60 B
    if SEARCH_S is not None:
        import arq.link as L
        d = list(L.DackPhy.__init__.__defaults__)
        d[0] = SEARCH_S
        L.DackPhy.__init__.__defaults__ = tuple(d)
    # Both flags set explicitly for every arm: they are default-on since 2026-10-21, so ``shipped`` means the
    # pre-2026-10-21 receiver (both off), as in every row this instrument wrote before that date.
    import arq.link as L
    L.DackPhy.reply_sized_search = bool(REPLY_SIZED or arm in ("both", "seeded"))
    srx.StreamingReceiver.expected_end_decode = arm in ("flag", "both", "seeded")
    if arm == "seeded":
        # Instrument arm for the owner's H-dack20 call (2026-10-20), not shipped code: before any reply has been
        # measured, a listener whose last key-down was on a robust rung starts the search at 6 s instead of 3 s.
        import arq.link as L
        from arq.phy import RungLink
        orig_detect = L.DackPhy.detect

        def seeded_detect(self, link, audio, fs):
            r = getattr(link, "_last_keyed_rung", None)
            if self._srtt is None and r is not None and RungLink(int(r)).is_robust:
                self._backoff = max(self._backoff, 6.0 / self.search_s)
            return orig_detect(self, link, audio, fs)
        L.DackPhy.detect = seeded_detect
        srx.StreamingReceiver.expected_end_decode = True
    if FADE:
        from channel_sim import get_profile
        prof = get_profile(FADE)
        orig_ch = W.RadioChannel.__init__

        def ch_init(self, *a, **k):
            k.setdefault("fade_profile", prof)
            orig_ch(self, *a, **k)
        W.RadioChannel.__init__ = ch_init
    narrowed = [0]
    if arm in ("flag", "both"):
        # The deployable H-ceil (`StreamingReceiver.expected_end_decode`, 2026-10-19): it must reproduce
        # the `expect` arm's rows session for session.
        srx.StreamingReceiver.expected_end_decode = True
    if arm == "expect":
        orig_sched = srx.StreamingReceiver._crawl_schedule

        def sched(self, schedule, d, listen_s, max_span_s):
            s = self.sess
            if s.role is TurnRole.RESPONDER and not s.is_idle:
                try:
                    want = self.link.link(self.link.rx_rung)
                except (AttributeError, IndexError, KeyError):
                    want = None
                keep = [c for c in d.candidates if c.link is want]
                if keep and len(keep) < len(d.candidates):
                    d = dataclasses.replace(d, candidates=keep)
                    narrowed[0] += 1
            return orig_sched(self, schedule, d, listen_s, max_span_s)
        srx.StreamingReceiver._crawl_schedule = sched
    reasons: Counter = Counter()
    orig_rs = W.WallClockStation.receive_streaming

    def rs(self, channel, t_open, action, **k):
        out = orig_rs(self, channel, t_open, action, **k)
        _nxt, n_heard, stop_s, _acct, _reason = out
        if self.sess.role is TurnRole.RESPONDER and not self.sess.is_idle and n_heard:
            # The reason does not say it: a window that waits for its ceiling and then decodes the
            # handoff there reports `end_of_turn`. Compare the stop with the window's own ceiling.
            ceiling = float(getattr(action, "listen_s", 0.0) or 0.0)
            reasons["before_ceiling" if float(stop_s) < ceiling - 0.5 else "at_ceiling"] += 1
        return out
    W.WallClockStation.receive_streaming = rs
    built = []
    orig = W.build_stations

    def build(*a, **k):
        k["detected_ack"] = (ack == "detected")
        st = orig(*a, **k)
        built.append(st)
        return st
    W.build_stations = build
    row = e2e.one(("real", seed, snr, 6000.0, "full", "det"))
    a, b = built[-1]
    lat = row.get("reply_latency_s") or []
    return {"arm": arm + (f"_s{SEARCH_S:g}" if SEARCH_S is not None else "") + ("_rs" if REPLY_SIZED else "")
            + (f"_{FADE}" if FADE else ""), "fade": FADE, "ack": ack, "snr": snr, "seed": seed,
            **{k: row[k] for k in ("bit_exact", "both_done", "keydowns", "virtual_s", "error")},
            "dack_keyed": int(a.link.detected_ack_txs + b.link.detected_ack_txs),
            "dack_heard": int(a.link.detected_ack_rxs + b.link.detected_ack_rxs),
            "responder_data_windows": dict(reasons), "narrowed": narrowed[0],
            "reply_latency_median_s": float(np.median([x for x in lat if x >= 0])) if lat else None}


def report(rows) -> None:
    ref = json.loads(REFERENCE.read_text()) if REFERENCE.exists() else []
    allrows = rows + [dict(r, arm="shipped") for r in ref if not any(x["arm"] == "shipped" for x in rows)]
    allrows = [dict(x, arm=x.get("arm", "shipped")) for x in allrows]
    ok = lambda r: bool(r["bit_exact"] and r["both_done"])  # noqa: E731
    print(f"{'SNR':>5} {'ack':<9}{'arm':<8}{'done':>5} {'median s':>9} {'kd':>4} {'heard/keyed':>12} "
          f"{'resp. data windows':>22}")
    early = {}
    for snr in SNRS:
        for ack in ACKS:
            base = None
            for arm in ["shipped"] + sorted({x["arm"] for x in rows} - {"shipped"}):
                r = [x for x in allrows if x["snr"] == snr and x["ack"] == ack and x["arm"] == arm
                     and x["seed"] in SEEDS]
                if not r:
                    continue
                med = float(np.median([x["virtual_s"] for x in r]))
                kd = float(np.median([x["keydowns"] for x in r]))
                win = Counter()
                for x in r:
                    win.update(x.get("responder_data_windows", {}))
                n = sum(win.values())
                pre = win.get("before_ceiling", 0)
                if n:
                    early[(arm, ack, snr)] = pre / n
                heard = sum(x.get("dack_heard", 0) for x in r)
                keyed = sum(x.get("dack_keyed", 0) for x in r)
                extra = ""
                if arm != "shipped" and base:
                    extra = f"  time {med / base:.2f}x"
                if arm == "shipped":
                    base = med
                print(f"{snr:+5.0f} {ack:<9}{arm:<8}{sum(map(ok, r)):>3}/{len(r)} {med:>9.0f} {kd:>4.0f} "
                      f"{(f'{heard}/{keyed}' if ack == 'detected' else '-'):>12} "
                      f"{(f'{pre}/{n} before ceiling' if n else '-'):>22}{extra}")
    e = [v for (arm, _a, s), v in early.items() if arm == "expect" and s == -20.0]
    print(f"mechanism confirmed (expect resolves >= 80% of the responder's heard data windows before the "
          f"ceiling at -20 dB): {bool(e) and min(e) >= 0.8}")


def main() -> int:
    if sys.argv[1] == "--report":
        report(json.loads(Path(sys.argv[2]).read_text()))
        return 0
    tasks = [(arm, ack, s, sd) for s in SNRS for sd in SEEDS for ack in ACKS for arm in ARMS]
    tasks.sort(key=lambda t: t[2])                    # the deepest (slowest) first
    with get_context("spawn").Pool(int(os.environ.get("JOBS", "6")), maxtasksperchild=1) as pool:
        rows = pool.map(job, tasks, chunksize=1)
    out = Path(sys.argv[1])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rows, indent=1))
    report(rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
