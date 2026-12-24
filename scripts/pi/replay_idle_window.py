#!/usr/bin/env python3
"""Replay a recorded idle window through the station's own receive (`RxTurn.receive_streaming`) and time it.

WS-R's Pi 5 measurement (`docs/bench_results/pi5_first_measurement_2026-11-22.md`). Adapted from the frame-driven
step-1 replay (`~/fractor-bench-data/2026-11-22_bench/f2q/replay_fd.py`), with its frame-driven assertion dropped, so
that the same driver runs on `main` (whole-buffer decodes on energy events) and on `rx/frame-driven-step4`.

    FRACTOR_REPO=<tree> python replay_idle_window.py <bench dir> s241 s242 ...

Each session directory holds `resp/resp_connect_1.npy` (the responder's idle window, 48 kHz) and `resp/resp.jsonl`
(its log, for the CONNECT's reply time). It prints one JSON line a window: the frames heard, the resolution instant
on the mock clock against the CONNECT's end, the window's `time.process_time` CPU, the audio's length and their
ratio (the keep-up ratio; below 1 keeps up), and the receiver's accounting. Evidence class `passband-sim` (recorded
RF-bench audio, timed on the named machine).
"""
import os
import sys

for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[v] = "1"
REPO = os.environ["FRACTOR_REPO"]
sys.path.insert(0, REPO)

import argparse  # noqa: E402
import dataclasses  # noqa: E402
import json  # noqa: E402
import subprocess  # noqa: E402
import time  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

import arq.streaming_rx as srx  # noqa: E402
import scripts.stations.station_v0_03 as station  # noqa: E402
from radio.streaming import MockStreamingCapture, ScriptedEmission  # noqa: E402

FS = 48000.0
FRAME_DRIVEN = hasattr(srx.StreamingReceiver, "_frame_driven_poll")
HEAD = subprocess.run(["git", "log", "--oneline", "-1"], cwd=REPO, capture_output=True, text=True).stdout.strip()


class Clock:
    t = 1000.0

    def __call__(self):
        return self.t


def replay(bench: Path, sess_id: str) -> dict:
    sid = int(sess_id[1:])
    a = argparse.Namespace(role="responder", message="", pinned=False, no_chase=False, t2=True, acq_gate=None,
                           acq_gate_audit=0, robust_establish=True, allow_cross_fs=True, session_id=sid,
                           callsign="JA1CALL", max_burst=1, doppler=None)
    link, sess = station.build(a)
    turn = station.RxTurn(link, sess, station.SessionLog(None, {}), verbose=False)
    act = sess.start()
    d = bench / sess_id / "resp"
    rec = next(json.loads(ln) for ln in open(d / "resp.jsonl") if '"event": "rx"' in ln and '"state": "idle"' in ln)
    audio = np.load(d / "resp_connect_1.npy").astype(float)
    audio_s = audio.size / FS
    cap = MockStreamingCapture(fs=FS, emissions=[ScriptedEmission(0.0, audio)], duration_s=audio_s, noise_std=0.0)
    t0 = time.process_time()
    nxt, res, _t, _e = turn.receive_streaming(cap, act, n=1, cap_fs=FS, clock=Clock())
    cpu = time.process_time() - t0
    conn_end = float(rec["reply_at_s"]) + 1.99
    acct = turn.streamer.acct
    acct = dataclasses.asdict(acct) if dataclasses.is_dataclass(acct) else dict(vars(acct))
    return {"session": sess_id, "tree": HEAD, "frame_driven": FRAME_DRIVEN,
            "heard": [f.type.name for f in res.heard if f is not None], "reason": str(res.burst_end_reason),
            "stop_s": round(res.elapsed_at_stop_s, 2), "connect_end_s": round(conn_end, 2),
            "lag_s": round(res.elapsed_at_stop_s - conn_end, 2), "next": [f.type.name for f in nxt.frames],
            "cpu_s": round(cpu, 2), "audio_s": round(audio_s, 2), "keepup": round(cpu / audio_s, 3),
            "acct": {k: v for k, v in acct.items() if isinstance(v, (int, float))}}


if __name__ == "__main__":
    bench = Path(sys.argv[1])
    for s in sys.argv[2:]:
        print(json.dumps(replay(bench, s)), flush=True)
