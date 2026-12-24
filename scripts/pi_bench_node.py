#!/usr/bin/env python3
"""Per-node audio endpoint for the two-Raspberry-Pi (or two-box) two-station bench.

Deploy this to each node (it needs only ``numpy`` + ``sounddevice``; the DSP/decode
stays on the orchestrating host, which drives the two nodes over SSH — the software
analogue of the deleted ``run_two_pi_test.py``). The Digirig is auto-detected by ALSA name, so a
device-index reshuffle across reconnects doesn't matter.

Commands::

    pi_bench_node.py dev                    # list devices; print the Digirig index
    pi_bench_node.py floor [sec]            # record idle input -> peak/RMS/top-bins
    pi_bench_node.py play  <wav>            # play wav on the Digirig output (left=AFOUT)
    pi_bench_node.py rec   <sec> <out.wav>  # record the Digirig input to a wav

Both ``play`` and ``rec`` use **explicit callback streams** (not the blocking
``sd.play``/``sd.rec`` convenience calls) with PortAudio ``status``/xrun accounting —
the same drop-free discipline as :class:`radio.hardware.TwoCardLink`. A dropped input
block silently slips a modem frame (preamble aligns, the rest goes to noise → BER ~0.5,
a continuous tone survives so a level check won't catch it); the callback copies every
block, and ``xrun`` in the printed line must read 0 for a valid capture.

Bench hygiene the hard way (see docs/bench_results/audio_bench_2026-08-20.md):
disable the CM108 **Auto Gain Control** (it fights a modem signal) and set the mixer
before use::

    amixer -c <card> sset "Auto Gain Control" off
    amixer -c <card> sset Speaker 100% unmute
    amixer -c <card> sset Mic 100% cap
"""

import sys
import wave

import numpy as np
import sounddevice as sd

FS = 48000


def digirig():
    """First input-capable ``USB Audio Device`` (the Digirig's CM108); index or None."""
    for i, d in enumerate(sd.query_devices()):
        if "USB Audio Device" in d["name"] and d["max_input_channels"] >= 1:
            return i
    return None


def wread(path):
    with wave.open(path, "rb") as w:
        fs = w.getframerate(); ch = w.getnchannels(); raw = w.readframes(w.getnframes())
    x = np.frombuffer(raw, "<i2").astype(np.float32) / 32767.0
    return (x.reshape(-1, ch) if ch > 1 else x), fs


def wwrite(path, x, fs):
    x = np.asarray(x, float)
    pcm = np.clip(np.round(x * 32767), -32768, 32767).astype("<i2")
    ch = 1 if x.ndim == 1 else x.shape[1]
    with wave.open(path, "wb") as w:
        w.setnchannels(ch); w.setsampwidth(2); w.setframerate(int(fs)); w.writeframes(pcm.tobytes())


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    cmd = argv[0]
    dev = digirig()
    if cmd == "dev":
        print("digirig_index", dev)
        for i, d in enumerate(sd.query_devices()):
            print(i, d["name"], d["max_input_channels"], d["max_output_channels"])
    elif cmd == "floor":
        sec = float(argv[1]) if len(argv) > 1 else 0.7
        x = np.asarray(sd.rec(int(sec * FS), samplerate=FS, channels=1,
                              device=dev, dtype="float32")).ravel(); sd.wait()
        if not np.any(x):
            print("ALLZERO"); return
        x0 = x - np.mean(x); w = len(x0); X = np.abs(np.fft.rfft(x0 * np.hanning(w)))
        f = np.fft.rfftfreq(w, 1 / FS); cg = np.sum(np.hanning(w)); top = np.argsort(X)[::-1][:4]
        peak = float(np.max(np.abs(x))); rms = 20 * np.log10(np.sqrt(np.mean(x0 ** 2)) + 1e-12)
        bins = [(round(float(f[i]), 1), round(20 * np.log10(2 * X[i] / cg + 1e-12), 1)) for i in top]
        print("dev", dev, "peak %.3f" % peak, "CLIP" if peak >= 0.99 else "ok",
              "RMS %+.1f" % rms, "bins", bins)
    elif cmd == "play":
        import threading
        x, fs = wread(argv[1])
        if x.ndim == 1:
            x = np.column_stack([x, np.zeros_like(x)])  # left channel = Digirig AFOUT
        x = x.astype(np.float32)
        ch = x.shape[1]; idx = [0]; xrun = [0]; done = threading.Event()

        def ocb(outdata, frames, t, status):
            if status:
                xrun[0] += 1
            n = min(frames, len(x) - idx[0])
            if n > 0:
                outdata[:n] = x[idx[0]:idx[0] + n]
            outdata[n:] = 0.0; idx[0] += n
            if idx[0] >= len(x):
                done.set()

        with sd.OutputStream(samplerate=fs, channels=ch, dtype="float32", device=dev, callback=ocb):
            done.wait(timeout=len(x) / fs + 2.0)
        print("played", dev, "xrun", xrun[0])
    elif cmd == "rec":
        import threading
        sec = float(argv[1]); out = argv[2]; n_rec = int(sec * FS)
        buf = np.zeros((n_rec, 1), np.float32); ri = [0]; xrun = [0]; done = threading.Event()

        def icb(indata, frames, t, status):
            if status:
                xrun[0] += 1
            n = min(frames, n_rec - ri[0])
            if n > 0:
                buf[ri[0]:ri[0] + n] = indata[:n]
            ri[0] += n
            if ri[0] >= n_rec:
                done.set()

        with sd.InputStream(samplerate=FS, channels=1, dtype="float32", device=dev, callback=icb):
            done.wait(timeout=sec + 2.0)
        wwrite(out, buf.ravel(), FS)
        print("recorded", dev, "n", ri[0], "xrun", xrun[0])
    else:
        print(__doc__)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
