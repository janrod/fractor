#!/usr/bin/env python3
"""Record one rig's codec to a file on THIS machine — the receive half of a two-machine capture.

`bench_rigs.keyed_remote_capture` runs this on the machine the receiving rig is plugged into,
inside that machine's tmux session (a process started over plain ssh on macOS records digital
silence: it has no microphone permission — `two_machine_bench_2026-09-30.md`). It transmits
nothing and touches no CAT port: it opens the codec named by ``--codec`` (+ ``--nin`` inputs, the
registry's own disambiguation), records ``--seconds`` at 48 kHz, and writes channel 0 as float32.

Markers, so the keying side never guesses at timing:
    <out>.started   the input stream is running (written after the first callback)
    <out>.npy       the capture
    <out>.done      the capture is complete (or <out>.err with the reason)
"""
from __future__ import annotations

import argparse
import sys
import threading
import time
from pathlib import Path

import numpy as np

FS = 48000


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--codec", required=True)
    ap.add_argument("--nin", type=int, default=None)
    ap.add_argument("--seconds", type=float, required=True)
    ap.add_argument("--out", required=True, help="path stem; .npy/.started/.done are added")
    a = ap.parse_args(argv)
    stem = Path(a.out)
    stem.parent.mkdir(parents=True, exist_ok=True)
    try:
        import sounddevice as sd
        devs = sd.query_devices()
        ins = [i for i, d in enumerate(devs) if a.codec in d["name"] and d["max_input_channels"] > 0
               and (a.nin is None or d["max_input_channels"] == a.nin)]
        if len(ins) != 1:
            raise SystemExit(f"need exactly one input matching {a.codec!r}/{a.nin}; found {ins}")
        dev = ins[0]
        nch = int(devs[dev]["max_input_channels"])
        buf: list[np.ndarray] = []
        first = threading.Event()

        def cb(indata, frames, t, status):
            buf.append(indata[:, 0].copy())
            first.set()

        with sd.InputStream(device=dev, channels=nch, samplerate=FS, dtype="float32", callback=cb):
            if not first.wait(5.0):
                raise SystemExit("input stream produced no audio within 5 s")
            Path(str(stem) + ".started").write_text(f"{time.time():.3f}\n")
            time.sleep(a.seconds)
        x = np.concatenate(buf).astype(np.float32)
        np.save(str(stem) + ".npy", x)
        Path(str(stem) + ".done").write_text(f"{x.size} samples, {np.count_nonzero(x)} non-zero\n")
        return 0
    except BaseException as e:  # noqa: BLE001 -- the keying side reads this file, never a hang
        Path(str(stem) + ".err").write_text(f"{type(e).__name__}: {e}\n")
        return 1


if __name__ == "__main__":
    sys.exit(main())
