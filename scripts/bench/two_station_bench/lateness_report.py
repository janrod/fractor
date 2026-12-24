"""Turn-timing and rung-agreement report for a two-station bench run — the WS2 pass/fail gate.

Reads the two stations' forensic JSONL logs from one leg of `two_station_exchange.py` and
answers, per receive window, the two questions the 2026-09-13 diagnosis turned on:

  1. TIMING — did the peer's reply start inside my window, and if not, by how much did my
     window close early?  (fault 1, T1: replies keyed at window END under the blocking record)
  2. RUNG — when the peer's burst was inside my window, did I decode it at the rung it flew?
     (fault 2: sender and receiver each applied their own OLLA offset to different maps)

Why this is a tool and not an ad-hoc script: lateness was computed by hand three times that day
and got wrong twice — once by aligning on the per-process `t` field (seconds since each
process started, NOT a shared clock), and once by counting "distance to the next peer key-down"
as lateness, which turns skipped turns into multi-second phantom delays. Both mistakes are
closed here:

  * Clock. Each rx record carries `window_open_wall` and `window_open_mono`; their difference is
    that process's monotonic->wall offset, so key-down/up stamps (monotonic) convert to wall time
    exactly. Two stations on one host share the wall clock; on two hosts this needs NTP.
  * Lateness. Counted only for the peer's REPLY: its first key-down after my own previous key-up
    AND before my next key-down. A peer key-down after I have keyed again answers a later burst;
    a window with no reply in that sense is reported as "no reply", never as a large number.
  * Containment. Key-down/up brackets include PTT lead and the RungLink lead/tail silence, so the
    RF is SHORTER than the bracket. "Contained" (bracket fully inside the window) is therefore
    certain; "partial" may hide RF that was in fact contained. Contained-but-undecoded counts are
    a lower bound.

PASS criteria (design review, 2026-09-13), all required:
  * every REPLY that exists lands inside the listening window (lateness < 0);
  * zero windows where the peer's burst was fully contained yet nothing decoded;
  * where a streaming `burst_end_reason` is logged, every decoded window ended on
    end_of_turn/announced (a `ceiling` stop is allowed only on windows with no peer key-down);
  * `rung_used` equals the peer's flown rung on 100% of decoded windows;
  * every session closed clean (`done` and not `gave_up`) — reported from the session record.

Judge a fix on a Winlink-sized payload (~3 kB), both directions, >= 3 sessions each way. A
29-byte transfer passed on 2026-09-13 while the fault was fully present, by phase luck.

Usage:  python lateness_report.py <run_dir> [A|B ...]     (default: every leg found)
Exit status 0 = every reported leg PASSES, 1 = any FAIL, 2 = the logs lack instrumentation.
"""
from __future__ import annotations

import glob
import json
import os
import statistics as st
import sys

REPLY_END_OK = {"end_of_turn", "announced", "announced_end"}


def _load(path: str) -> list[dict]:
    with open(path) as fh:
        return [json.loads(line) for line in fh if line.strip()]


def _station(path: str) -> dict:
    recs = _load(path)
    rx = [r for r in recs if r.get("event") == "rx" and "window_open_wall" in r]
    if not rx:
        return {"name": os.path.basename(path), "instrumented": False}
    off = st.median(r["window_open_wall"] - r["window_open_mono"] for r in rx)
    keys: dict[int, tuple[float, float]] = {}
    for r in rx:
        if r.get("last_key_down_mono") and r.get("last_key_up_mono"):
            keys[r["n"]] = (r["last_key_down_mono"] + off, r["last_key_up_mono"] + off)
    tx_rung = {r["n"]: r.get("rung") for r in recs if r.get("event") == "tx"}
    sess = next((r for r in reversed(recs) if r.get("event") == "session"), {})
    return {"name": os.path.basename(path), "instrumented": True, "rx": rx,
            "tx": sorted((n, d, u) for n, (d, u) in keys.items()), "tx_rung": tx_rung,
            "session": sess}


def _window(r: dict) -> tuple[float, float]:
    """The interval this window actually CAPTURED, in wall time.

    Ends where capture stopped, not at ``window_close_mono``: that stamp comes after the decode,
    and a peer burst keyed during my decode was never in my capture. Counting it as in-window
    failed the 2026-09-14 floor run: the responder's opening listen reached its ceiling, and
    the initiator's CONNECT keyed 0.5 s after capture stopped. That CONNECT decoded in the next
    window with 0 retransmits, yet the report called it a ceiling stop with the peer keyed
    in-window. A streaming window records ``elapsed_at_stop_s``; a legacy blocking record
    captured ``listen_s`` from the open. The decode-inclusive close is the last resort, for logs
    that carry neither."""
    o = r["window_open_wall"]
    span = r.get("elapsed_at_stop_s")
    if span is None:
        span = r.get("listen_s")
    if span is None:
        span = r["window_close_mono"] - r["window_open_mono"]
    return o, o + float(span)


def analyse(me: dict, peer: dict) -> dict:
    late, no_reply = [], 0
    contained_miss = partial_miss = contained_rung_mismatch = collisions = 0
    rung_ok = rung_bad = 0
    reasons: dict[str, int] = {}
    ceiling_with_peer = 0
    for r in me["rx"]:
        o, c = _window(r)
        heard = r.get("heard", 0) or 0
        inside = [(n, d, u) for n, d, u in peer["tx"] if d < c and u > o]
        reason = r.get("burst_end_reason")
        if reason is not None:
            reasons[reason] = reasons.get(reason, 0) + 1
            if reason == "ceiling" and inside:
                ceiling_with_peer += 1
        for n, d, u in inside:
            full = d >= o and u <= c
            if not heard:
                contained_miss += full
                partial_miss += not full
                # The fault-2 signature lives HERE, not in decoded windows: a burst fully inside
                # the window, undecoded, listened for at a rung the peer did not fly.
                flown = peer["tx_rung"].get(n)
                if full and flown is not None and r.get("rung_used") is not None \
                        and flown != r["rung_used"]:
                    contained_rung_mismatch += 1
            elif full:
                flown = peer["tx_rung"].get(n)
                if flown is not None and r.get("rung_used") is not None:
                    if flown == r["rung_used"]:
                        rung_ok += 1
                    else:
                        rung_bad += 1
        my_prev_up = max((u for _, _, u in me["tx"] if u <= o), default=None)
        if my_prev_up is None:
            continue
        # Which peer key-down is the REPLY to my last burst? Bounded by the END of my next burst:
        #  * no upper bound (v1) counted a key-down turns later as "lateness" (+16.9 s phantoms on a
        #    session where the peer never replied);
        #  * bounding at the START of my next burst (v2) discarded the T1 collision case — I decode
        #    my empty window, re-key, and the late reply lands WHILE I AM TRANSMITTING. That is the
        #    most damaging form of the fault and must be counted, and flagged as a collision.
        # Both versions were validated against the 2026-09-13 x4 run and failed it; this rule
        # recovers its measured +0.77/+1.39/+1.83 s and still rejects the multi-second phantoms.
        # Those figures were against the decode-inclusive close. Since `_window` ends at capture
        # stop (2026-09-14) the same three replies read +1.05/+1.64/+2.13 s, each later by the
        # decode that followed the capture.
        nxt = min(((d, u) for _, d, u in me["tx"] if d > my_prev_up), default=(float("inf"), float("inf")))
        my_next_down, my_next_up = nxt
        reply = min((d for _, d, _ in peer["tx"] if my_prev_up < d < my_next_up), default=None)
        if reply is not None and my_next_down <= reply < my_next_up:
            collisions += 1                             # reply began under my next key-down
        if reply is None:
            no_reply += 1
        elif reply >= c:
            late.append(reply - c)                      # reply began after my window closed
        else:
            late.append(min(0.0, reply - c))            # inside (negative = margin before close)
    s = me["session"]
    clean = bool(s.get("done")) and not bool(s.get("gave_up"))
    fails = []
    if any(x > 0 for x in late):
        fails.append(f"{sum(1 for x in late if x > 0)} reply(ies) after window close "
                     f"({collisions} began while this station was keyed again)")
    if contained_miss:
        fails.append(f"{contained_miss} fully-contained burst(s) not decoded "
                     f"({contained_rung_mismatch} listened for at a rung the peer did not fly)")
    if rung_bad:
        fails.append(f"rung disagreement on {rung_bad} decoded window(s)")
    if ceiling_with_peer:
        fails.append(f"{ceiling_with_peer} ceiling stop(s) with the peer keyed in-window")
    if not s:
        # A station with no session record never reached its summary: killed, hung, or crashed
        # in teardown. That is a failure, not an absence of evidence.
        fails.append("no session record (the process did not reach a clean exit)")
    elif not clean:
        fails.append(f"session not clean (done={s.get('done')}, gave_up={s.get('gave_up')})")
    return {"windows": len(me["rx"]), "late": late, "no_reply": no_reply,
            "contained_miss": contained_miss, "partial_miss": partial_miss,
            "contained_rung_mismatch": contained_rung_mismatch, "collisions": collisions,
            "rung_ok": rung_ok, "rung_bad": rung_bad, "reasons": reasons,
            "session": {k: s.get(k) for k in ("done", "gave_up", "delivered_bytes",
                                              "retransmits", "tx_rung_final")},
            "fails": fails}


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__.split("Usage:")[1].strip().splitlines()[0])
        return 2
    run = os.path.expanduser(argv[0])
    legs = argv[1:] or sorted({os.path.basename(p)[0] for p in glob.glob(f"{run}/[AB]_*.jsonl")})
    worst = 0
    for leg in legs:
        paths = sorted(glob.glob(f"{run}/{leg}_*.jsonl"))
        if len(paths) != 2:
            print(f"leg {leg}: expected 2 station logs, found {len(paths)}")
            worst = max(worst, 2)
            continue
        a, b = (_station(p) for p in paths)
        if not (a["instrumented"] and b["instrumented"]):
            print(f"leg {leg}: logs lack window instrumentation (pre-2026-09-13 station)")
            worst = max(worst, 2)
            continue
        print(f"=== leg {leg} ===")
        for me, peer in ((a, b), (b, a)):
            res = analyse(me, peer)
            late = res["late"]
            pos = [x for x in late if x > 0]
            print(f"  {me['name']}: {res['windows']} windows; session {res['session']}")
            print(f"    replies: {len(late)} measured, {len(pos)} LATE"
                  + (f" (late by {' '.join(f'{x:+.2f}' for x in pos)} s)" if pos else "")
                  + (f", worst margin {max(late):+.2f} s" if late else "")
                  + f"; {res['no_reply']} window(s) with no reply")
            print(f"    undecoded overlaps: {res['contained_miss']} fully contained, "
                  f"{res['partial_miss']} partial (edge)")
            print(f"    rung agreement on decoded windows: {res['rung_ok']} ok, {res['rung_bad']} mismatched")
            if res["reasons"]:
                print(f"    burst_end_reason: {res['reasons']}")
            verdict = "PASS" if not res["fails"] else "FAIL: " + "; ".join(res["fails"])
            print(f"    -> {verdict}")
            if res["fails"]:
                worst = max(worst, 1)
    return worst


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
