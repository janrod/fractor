#!/usr/bin/env python3
"""Does the peer still decode a burst that carries the CW station ID in front of it? (A8.)

The deployable now keys ``[CW "DE <CALL>"][0.25 s][burst]`` in one key-down whenever its 600 s
identification interval runs out (`station_v0_03.StationId`). The peer's receiver was never
built for that: a keyed tone is a constant envelope, which is exactly what a Schmidl-Cox
metric reads as a perfect plateau (the QRM-carrier lesson), and the carrier tracker sees every
Morse gap as a possible burst end. So the question is not assumed away; it is measured through
the station's OWN receive chain:

* **the sender** is ``station_v0_03.build`` (pinned to the rung under test) and
  ``AdaptiveLink.transmit``, with the ID prepended by ``StationId.prepend`` -- the same call
  ``live()`` makes;
* **the channel** is ``ccir_moderate`` fading plus an 8 Hz dial offset at the sound card's
  48 kHz, noise referenced to the BURST's power (not the window's, and not the ID's -- the ID
  is louder than the data at equal peak, and folding it in would set the noise high);
* **the receiver** is ``RxTurn.receive_streaming`` -- ``StreamingReceiver.capture_burst`` +
  ``after_decode``, what ``live()`` runs every turn -- over a ``MockStreamingCapture``, in
  session (the handshake is run first, clean), with the burst arriving at the turnaround the
  receiver expects.

Arms, PAIRED per seed: the burst's fading, its dial offset and the noise under it are
identical in every arm, sample for sample, so a discordant pair is the ID's doing.

* ``none``   -- today's key-down: the burst at the turnaround;
* ``id``     -- the ID at the turnaround, the burst ``id_s + gap`` later (the shipped shape);
* ``silent`` -- the same delay with the ID replaced by silence, which separates "the burst
  came late" from "a tone came first";
* ``ctrl``   -- the ``none`` window through a receiver WITHOUT the station's CW-tone excision
  (``pre_receive = None``) and without the ceiling hook: the pre-A8 receiver. ``none`` and
  ``ctrl`` must agree on every seed, or the excision is not inert on a window with no ID.

The receiver runs the station's own A8 receive rules: ``link.pre_receive`` (the tone excision
and leading-ID trim ``build`` installs) and ``peer_id_ceiling_extension`` (the ceiling widened
by one peer ID only in a window that opened on one), as ``live()`` applies them.

Per trial: every frame decoded bit-exact (CRC-checked, and compared against what was sent),
the burst-end verdict, how far past the burst's true end capture stopped (a late stop delays
the reply), and the speculative decodes the carrier tracker ran on Morse gaps (CPU the ID
costs the peer).

FALSIFIER, written before the sweep: if the ``id`` arm loses significantly against ``none``
at any operating point (McNemar p < 0.05 on the paired all-frames outcome), the in-turn
placement is wrong and the ID must move (to a separate key-down after an agreed pause, or out
of the data band). A ``silent`` arm that loses as badly as ``id`` would say the delay, not the
tone, is the cause.

Evidence class: ``passband-sim``. Pin BLAS threads; at most ``--jobs`` workers.

    python scripts/run_station_id_tolerance.py --trials 24 --jobs 2
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import sys
import time
from functools import partial
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[_v] = "1"

import numpy as np  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))

from arq.phy import resample_rational  # noqa: E402
from channel_sim.awgn import snr4k_noise_var  # noqa: E402
from channel_sim.profiles import compose, dial_offset_hz, make_profile  # noqa: E402
from radio.streaming import MockStreamingCapture, ScriptedEmission  # noqa: E402
import scripts.stations.station_v0_03 as station  # noqa: E402

CARD_FS = 48000.0
CFO_HZ = 8.0
CALLSIGN = "JA1CALL"       # the licensee's own call: the ID's length is what matters here
TAIL_S = 3.0              # silence (noise) after the burst, so a drop can be confirmed
ARMS = ("none", "id", "silent", "ctrl")

#: Rungs and SNR@4k points. Rung 3 is the anchor and the coherent family's control path; its
#: floor is +0.0 dB@4k. Rung 4 is the crawl workhorse at 4 kHz (-11.0 floor), whose audio
#: crosses the station's 4k->48k->4k boundary.
DEFAULT_POINTS = {3: (3.0, 10.0), 4: (-8.0, 0.0)}


def _args(role: str, message: str = "") -> argparse.Namespace:
    return argparse.Namespace(role=role, message=message, pinned=True, no_chase=False,
                              t2=False, acq_gate=None, acq_gate_audit=0,
                              robust_establish=False, allow_cross_fs=True, session_id=42,
                              callsign=CALLSIGN, max_burst=1, doppler=0.1)


#: Incompressible enough that the first rung-3 DATA burst cannot carry all of it, so the
#: session is still sending when the ladder moves the data to a crawl rung.
MESSAGE = "".join(np.random.default_rng(8).choice(list("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"),
                                                   600))

#: The SNR the receiving end reports during the clean handshake, so both ends derive the rung
#: under test from the same report (the station's symmetric rule) without a faded handshake.
REPORT_DB = {4: -12.0}


def build_pair(rung: int):
    """Two stations built by the station's own ``build``, on a ladder that selects ``rung``.

    ``build`` has no rung argument, so it is handed a link factory that pins the ladder
    (``link_cls``, passed through to `arq.stack.build_stack`). Rung 3 is the anchor: ladder ``[3]``, pinned. A crawl rung
    cannot be pinned -- a CONNECT (184 bits) does not fit its 96-bit block -- so the ladder is
    ``[3, rung]``, adaptive: control flies rung 3, and the responder's report is held at
    :data:`REPORT_DB` so both ends derive ``rung`` for the data, the way a deep path does. The
    capture runs at 48 kHz and the data crosses the 4k->48k->4k boundary as on a cross-fs
    station.
    """
    def laddered(**kw):
        kw["rungs"] = [3] if rung == 3 else [3, rung]
        kw["adaptive"] = rung != 3
        return station.AdaptiveLink(**kw)

    a = station.build(_args("initiator", MESSAGE), link_cls=laddered)
    b = station.build(_args("responder"), link_cls=laddered)
    if rung in REPORT_DB:
        b[0].crawl_report_snr = lambda _meas, v=REPORT_DB[rung]: v
    return a, b


def to_session(rung: int):
    """Run the handshake CLEAN until the initiator's action carries DATA; return both ends."""
    (a_link, A), (b_link, B) = build_pair(rung)
    log = station.SessionLog(None, {})
    turns = {id(A): station.RxTurn(a_link, A, log, verbose=False),
             id(B): station.RxTurn(b_link, B, log, verbose=False)}
    cap_fs = a_link.capture_fs
    act = {id(A): A.start(), id(B): B.start()}
    tx, rx = (A, a_link), (B, b_link)
    for n in range(1, 24):
        a_tx = act[id(tx[0])]
        if (tx[0] is A and any(f.type.name == "DATA" for f in a_tx.frames)
                and a_link.transmit_rung(a_tx.frames, built_k=a_tx.built_k) == rung
                and B._peer_rate_idx == rung):   # steady state: B already prices this rung
            return a_link, A, a_tx, b_link, B, turns[id(B)], act[id(B)], cap_fs
        audio, r = tx[1].transmit(a_tx.frames, built_k=a_tx.built_k)
        audio = resample_rational(audio, float(tx[1].link(r).fs), cap_fs)
        t0 = rx[0].turnaround_s
        cap = MockStreamingCapture(fs=cap_fs, emissions=[ScriptedEmission(t0, audio)],
                                   duration_s=max(act[id(rx[0])].listen_s,
                                                  t0 + audio.size / cap_fs) + 2.0,
                                   noise_std=1e-3, seed=n)
        nxt, _b, _t, _e = turns[id(rx[0])].receive_streaming(cap, act[id(rx[0])], n=n,
                                                              cap_fs=cap_fs)
        act[id(rx[0])] = nxt
        tx, rx = rx, tx
    raise RuntimeError(f"rung {rung}: the clean handshake never reached DATA")


_STATE: dict = {}


def _state(rung: int):
    if rung not in _STATE:
        _STATE[rung] = to_session(rung)
    return _STATE[rung]


def trial(rung: int, snr: float, seed: int) -> dict:
    """One seed, all three arms, paired."""
    a_link, A, a_act, b_link, B, b_turn, b_act, cap_fs = _state(rung)
    burst, r = a_link.transmit(a_act.frames, built_k=a_act.built_k)
    assert r == rung and not B.is_idle, (r, rung, B.state)   # measuring the rung it claims
    fs_tx = float(a_link.link(r).fs)
    sid = station.StationId(CALLSIGN)
    sid.timer.anchor()
    keyed = sid.prepend(burst, fs_tx)             # exactly what live() keys
    n_id = keyed.size - burst.size                # ID + gap, at the rung's rate
    burst48 = resample_rational(burst, fs_tx, cap_fs)
    id48 = resample_rational(keyed[:n_id], fs_tx, cap_fs)
    d = id48.size                                 # the delay the ID adds, at the card rate

    rng = np.random.default_rng((_v4(rung), int(round((snr + 100.0) * 10)), seed))
    fade = compose(make_profile("ccir_moderate", cap_fs, snr4k_db=None, seed=seed,
                                single_shot=True),
                   partial(dial_offset_hz, fs=cap_fs, offset_hz=CFO_HZ))
    fade_id = compose(make_profile("ccir_moderate", cap_fs, snr4k_db=None, seed=seed + 7919,
                                   single_shot=True),
                      partial(dial_offset_hz, fs=cap_fs, offset_hz=CFO_HZ))
    faded = fade(burst48)
    faded_id = fade_id(id48)
    sigma = np.sqrt(snr4k_noise_var(float(np.mean(burst48 ** 2)), snr, cap_fs, band="real"))

    t0 = float(B.turnaround_s) + float(rng.uniform(0.0, 0.3))   # PTT jitter, shared by arms
    pre = int(round(t0 * cap_fs))
    sid_rx = station.StationId(CALLSIGN)
    listen_s = float(station.rx_action_for_peer_id(b_act, B, sid_rx).listen_s)  # the most it can run
    total = max(pre + d + faded.size + int(TAIL_S * cap_fs),
                int((listen_s + TAIL_S) * cap_fs) + d)
    noise = sigma * rng.standard_normal(total)     # indexed from the ID-arm timeline

    sent = [f.payload for f in a_act.frames]
    out = {}
    for arm in ARMS:
        if arm in ("none", "ctrl"):
            # The burst at the turnaround; the noise under it is noise[pre+d : ...] in every arm.
            win = noise[d:].copy()
            win[pre:pre + faded.size] += faded
            burst_end_s = (pre + faded.size) / cap_fs
        else:
            win = noise.copy()
            if arm == "id":
                win[pre:pre + d] += faded_id
            win[pre + d:pre + d + faded.size] += faded
            burst_end_s = (pre + d + faded.size) / cap_fs
        cap = MockStreamingCapture(fs=cap_fs, emissions=[ScriptedEmission(0.0, win)],
                                   duration_s=win.size / cap_fs, noise_std=0.0)
        link_c, sess_c, turn_c = copy.deepcopy((b_link, B, b_turn))
        turn_c.link, turn_c.sess, turn_c.streamer = link_c, sess_c, None
        act = b_act
        if arm == "ctrl":
            link_c.pre_receive = None
        else:
            turn_c.ceiling_extension = station.peer_id_ceiling_extension(sess_c, sid_rx)
        t_cpu = time.process_time()
        _nxt, got, _t, _e = turn_c.receive_streaming(cap, act, n=99, cap_fs=cap_fs)
        cpu = time.process_time() - t_cpu
        heard = [f for f in got.heard if f is not None]
        exact = (len(heard) == len(sent)
                 and all(h.payload == s for h, s in zip(heard, sent)))
        timing = getattr(got, "timing", None) or {}
        out[arm] = {"exact": bool(exact), "heard": len(heard), "want": len(sent),
                    "reason": got.burst_end_reason,
                    "stop_late_s": round(float(got.elapsed_at_stop_s) - burst_end_s, 3),
                    "spec": int(timing.get("speculative_decodes", 0) or 0),
                    "cpu_s": round(cpu, 3)}
    return {"rung": rung, "snr": snr, "seed": seed, "id_s": round(d / cap_fs, 3), **out}


def _run(job):
    return trial(*job)


def mcnemar_p(b: int, c: int) -> float:
    """Exact two-sided McNemar on the discordant counts."""
    from scipy.stats import binomtest
    n = b + c
    return 1.0 if n == 0 else float(binomtest(b, n, 0.5).pvalue)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--trials", type=int, default=24)
    ap.add_argument("--rungs", default="3,4")
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--out", default="results/station_id_tolerance.json")
    args = ap.parse_args(argv)
    rungs = [int(x) for x in args.rungs.split(",")]
    jobs = [(r, s, k) for r in rungs for s in DEFAULT_POINTS[r] for k in range(args.trials)]
    if args.jobs > 1:
        import multiprocessing as mp
        with mp.get_context("spawn").Pool(args.jobs, maxtasksperchild=8) as pool:
            rows = pool.map(_run, jobs, chunksize=1)
    else:
        rows = [_run(j) for j in jobs]

    print(f"passband-sim: station build -> [CW ID][{station.STATION_ID_GAP_S} s][burst] -> "
          f"ccir_moderate + {CFO_HZ:g} Hz -> RxTurn.receive_streaming; "
          f"{args.trials} paired seeds/point")
    print(f"{'rung':>4} {'SNR':>6}  {'none':>6} {'id':>6} {'silent':>6} {'ctrl':>6}   "
          f"{'id vs none':>12} {'p':>6}   {'stop late (id/none, med s)':>28}  "
          f"{'spec dec (id/none, mean)':>25}")
    for r in rungs:
        for s in DEFAULT_POINTS[r]:
            g = [x for x in rows if x["rung"] == r and x["snr"] == s]
            k = {a: sum(x[a]["exact"] for x in g) for a in ARMS}
            b = sum(x["none"]["exact"] and not x["id"]["exact"] for x in g)
            c = sum(x["id"]["exact"] and not x["none"]["exact"] for x in g)
            late = {a: float(np.median([x[a]["stop_late_s"] for x in g])) for a in ARMS}
            spec = {a: float(np.mean([x[a]["spec"] for x in g])) for a in ARMS}
            print(f"{r:>4} {s:>+6.1f}  {k['none']:>3}/{len(g):<2} {k['id']:>3}/{len(g):<2} "
                  f"{k['silent']:>3}/{len(g):<2} {k['ctrl']:>3}/{len(g):<2}   "
                  f"{b:>5}:{c:<6} {mcnemar_p(b, c):>6.3f}   "
                  f"{late['id']:>+12.2f} / {late['none']:>+6.2f}        "
                  f"{spec['id']:>8.1f} / {spec['none']:<6.1f}")
            dis = sum(x["none"]["exact"] != x["ctrl"]["exact"] for x in g)
            cpu = {a: float(np.median([x[a]["cpu_s"] for x in g])) for a in ARMS}
            print(f"{'':>13}excision inertness: none vs ctrl discordant {dis}/{len(g)}; "
                  f"receive CPU median id {cpu['id']:.2f} s / none {cpu['none']:.2f} s "
                  f"(ratio {cpu['id'] / max(cpu['none'], 1e-9):.1f}x, this machine)")
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(rows, indent=1))
    print(f"rows -> {args.out}")
    return 0


def _v4(rung):
    """The rung's v4 index: seeds drawn from it keep the inputs these runs used before the v5 renumbering."""
    from arq.rate_control import V4_RATE_IDX
    return V4_RATE_IDX.get(int(rung), int(rung))


if __name__ == "__main__":
    sys.exit(main())
