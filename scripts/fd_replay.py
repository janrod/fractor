"""Replay the frame-driven receiver itself, offline, on one window the differential harness dumped (instrument, 2026-11-23).

``scripts/fd_diff.py`` decodes a window with the ungated reference; this tool runs the LIVE receiver
(``StreamingReceiver.receive_window``) on the same audio from the same opening link, so a miss the diff finds can be
reproduced, traced and fixed offline. The session is a stand-in carrying what the receiver reads (``expects_control``,
``is_idle``, ``state``, ``cfg``), from the window's dump metadata and ``rx`` record; the capture is a
``MockStreamingCapture`` playing the dumped audio on a clock the tool advances. Known-good first: a window the live
receiver decoded must replay to the same frames before a replayed miss is believed.

Usage: ``python scripts/fd_replay.py <run dir> <stem> [--listen-s S] [--realtime SPEED]``.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")
REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402


def rx_record(run: Path, stem: str) -> dict:
    side = stem.split("_win_")[0]
    for line in (run / f"{side}.jsonl").read_text().splitlines():
        r = json.loads(line)
        if r.get("event") == "rx" and (r.get("win_dump") or "").endswith(stem):
            return r
    raise KeyError(stem)


def replay(run: Path, stem: str, listen_s: float | None = None, reply_at: float | None = "record",
           crawl_detector: bool = True, scheduled_end=None, realtime: float | None = None, pad_s: float = 0.0) -> dict:
    """Replay one dumped window. ``realtime`` (a speed factor, 1.0 = this machine at wall speed) plays the audio
    on the wall clock as the live capture does, so a receiver that falls behind reads the backlog in one chunk,
    as it did live; ``None`` advances the clock one poll per read (a receiver with unlimited CPU)."""
    import fd_diff
    from arq.streaming_rx import StreamingReceiver
    from arq.turn import TurnAction, TurnConfig, TurnState
    from radio.streaming import MockStreamingCapture, ScriptedEmission

    rec = rx_record(run, stem)
    link, meta = fd_diff.restore_link(str(run / stem))
    audio = np.load(run / f"{stem}.npy").astype(float)
    fs = float(meta["fs"])
    if pad_s > 0:
        # The dump ends where the live window stopped; a replay that looks past its ceiling (rule 5) needs a little more.
        # The last second is tiled on, the same in every arm a comparison runs (noise, in a window that ended silent).
        tail = audio[-int(fs):]
        audio = np.concatenate([audio, np.tile(tail, int(np.ceil(pad_s * fs / tail.size)))[:int(pad_s * fs)]])
    state = {"idle": TurnState.IDLE, "listening": TurnState.LISTENING}.get(rec.get("state"), TurnState.SENDING)
    sess = SimpleNamespace(expects_control=bool(meta["expect_control"]), is_idle=bool(meta["idle"]),
                           state=state, cfg=TurnConfig(), turnaround_s=float(rec.get("reply_pred_s") or 0.5),
                           is_listening=(rec.get("state") == "listening"))
    rx = StreamingReceiver(link, sess, scheduled_end=scheduled_end, crawl_detector=crawl_detector)
    cap = MockStreamingCapture(fs=fs, emissions=[ScriptedEmission(t_start=0.0, audio=audio)],
                               duration_s=audio.size / fs)
    cap.start()
    ls = float(listen_s if listen_s is not None else rec["listen_s"])
    ra = rec.get("reply_pred_s") if reply_at == "record" else reply_at
    if meta["idle"]:
        ra = None
    orig_read = cap.read_new
    import time as _time
    t_wall0 = _time.perf_counter()

    def read_new():                    # the pipeline polls; advance the scripted clock by one poll each read
        if realtime is None:
            cap.advance(rx.poll_s)
        else:                          # the live backend: wait for a poll's worth, return all the wall clock reached
            due = cap.elapsed_s() + rx.poll_s
            while (now := (_time.perf_counter() - t_wall0) * realtime) < min(due, cap.total_s):
                _time.sleep(min(0.01, (due - now) / realtime))
            cap.advance_to(now)
        return orig_read()
    cap.read_new = read_new
    out = rx.capture_burst(cap, TurnAction(frames=[], listen_s=ls), ra)       # the station's own call
    heard = [f.type.name for f in (out.heard or []) if f is not None]
    return dict(stem=stem, live_frames=rec.get("frames"), live_stop_s=rec.get("elapsed_at_stop_s"),
                replay_frames=heard, replay_stop_s=round(out.elapsed_at_stop_s, 3),
                trace=getattr(rx, "last_reply_trace", None),
                span_decode_s=round(float(rx.acct.span_decode_s), 4), span_decodes=int(rx.acct.span_decodes),
                failed_span_decodes=int(rx.acct.failed_span_decodes))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run", type=Path)
    ap.add_argument("stems", nargs="+")
    ap.add_argument("--listen-s", type=float, default=None)
    ap.add_argument("--realtime", type=float, default=None, metavar="SPEED",
                    help="play the audio on the wall clock at this speed (1.0 = live) instead of one poll per read")
    a = ap.parse_args()
    for stem in a.stems:
        r = replay(a.run, stem, listen_s=a.listen_s, realtime=a.realtime)
        print(json.dumps({k: v for k, v in r.items() if k != "trace"}))
        print("   trace", json.dumps(r["trace"])[:600])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
