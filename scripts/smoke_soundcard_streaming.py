#!/usr/bin/env python3
"""Hardware smoke: SoundCardStreamingCapture on a real USB codec while the same codec plays.

The merge gate named in ``radio/streaming.py`` (PRD §3.2 sound-card backend). It NEVER keys a
radio: no PTT call exists here. A CAT guard refuses to start if the rig reports VOX on or PTT
keyed, polls PTT throughout playback, and aborts (sending T 0) if the rig ever reads keyed.

Per capture it asserts:
  * no read found the capture ring overflowed since start() (BACKLOG 2t: the loss signal of the blocking ring);
  * the reads stitch exactly: concat(read_new) == stop()[:len] (sample-identical);
  * if a tone is actually audible on the input, its phase is continuous across every read boundary.

Arrangements: ``play`` = persistent blocking InputStream + per-burst ``sd.play`` on the same codec (what the
station does, hardware.py SoundDeviceAudio.play); ``ostream`` = TwoCardLink-style persistent
callback OutputStream feeding the tone. Devices are resolved by name (indices drift).

    .venv/bin/python scripts/smoke_soundcard_streaming.py --codec "USB Audio CODEC" \
        --rig-port /dev/cu.usbserial-0003
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import threading
import time

os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

import numpy as np  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from radio.streaming import SoundCardStreamingCapture  # noqa: E402

FS_DEV = 48000


class CatGuard:
    def __init__(self, model: str, port: str, baud: str, disabled: bool) -> None:
        self.cmd = ["rigctl", "-m", model, "-r", port, "-s", baud]
        self.disabled = disabled
        self.polls: list[str] = []

    def q(self, *a: str) -> str:
        r = subprocess.run(self.cmd + list(a), capture_output=True, text=True, timeout=6)
        return r.stdout.strip()

    def preflight(self) -> None:
        if self.disabled:
            print("CAT guard DISABLED (--no-cat-guard)")
            return
        vox, ptt = self.q("u", "VOX"), self.q("t")
        print(f"CAT preflight: VOX={vox!r} PTT={ptt!r}")
        if vox != "0" or ptt != "0":
            sys.exit("refusing: VOX not confirmed off or rig keyed -- codec audio could key the TX")

    def poll(self) -> None:
        if self.disabled:
            return
        p = self.q("t")
        self.polls.append(p)
        if p != "0":
            self.q("T", "0")
            sys.exit(f"ABORT: rig reads PTT={p!r} during playback (sent T 0)")


def codec_pair(sd, name: str) -> tuple[int, int, int]:
    devs = list(enumerate(sd.query_devices()))
    ins = [(i, d) for i, d in devs if name in d["name"] and d["max_input_channels"] > 0]
    outs = [(i, d) for i, d in devs if name in d["name"] and d["max_output_channels"] > 0]
    if len(ins) != 1 or len(outs) != 1:
        sys.exit(f"need one input and one output named {name!r}: in={ins} out={outs}")
    return ins[0][0], int(ins[0][1]["max_input_channels"]), outs[0][0]


def tone_level_db(x: np.ndarray, f0: float, fs: float) -> float:
    """Power in a ±5 Hz band at f0 relative to the median band power over 300-3000 Hz (dB)."""
    X = np.abs(np.fft.rfft(x * np.hanning(x.size))) ** 2
    f = np.fft.rfftfreq(x.size, 1 / fs)
    band = (f > f0 - 5) & (f < f0 + 5)
    ref = (f > 300) & (f < 3000) & ~((f > f0 - 50) & (f < f0 + 50))
    return float(10 * np.log10(X[band].max() / np.median(X[ref]) + 1e-30))


def phase_jumps(x: np.ndarray, f0: float, fs: float, bounds: list[int], w: int = 480) -> list[float]:
    """Phase discontinuity (rad) at each boundary: fit a tone on [b-w,b) and extrapolate to [b,b+w)."""
    out = []
    for b in bounds:
        if b - w < 0 or b + w > x.size:
            continue
        n = np.arange(-w, w)
        seg = x[b - w:b + w]
        z = seg * np.exp(-2j * np.pi * f0 * n / fs)
        pre, post = np.angle(z[:w].mean()), np.angle(z[w:].mean())
        out.append(float(np.angle(np.exp(1j * (post - pre)))))
    return out


def run_capture(sd, cap, arrangement, out_dev, n_out, guard, f0, amp, secs, poll_s, rng):
    t = np.arange(int(secs * FS_DEV)) / FS_DEV
    tone = (amp * np.sin(2 * np.pi * f0 * t)).astype(np.float32)
    state = {"buf": np.repeat(tone.reshape(-1, 1), n_out, axis=1), "i": 0, "ostatus": 0}

    cap.start()
    ostream = None
    player, errs = None, []
    if arrangement == "duplex":
        def _p():
            try:
                cap.play(tone, timeout_s=secs + 5.0)
            except Exception as exc:  # noqa: BLE001 - reported in the verdict
                errs.append(repr(exc))
        player = threading.Thread(target=_p, daemon=True)
        player.start()
    elif arrangement == "play":
        sd.play(state["buf"], FS_DEV, device=out_dev)
    else:
        def ocb(outdata, frames, time_info, status):
            if status:
                state["ostatus"] += 1
            b, i = state["buf"], state["i"]
            m = max(0, min(frames, b.shape[0] - i))
            outdata[:m] = b[i:i + m]
            outdata[m:] = 0.0
            state["i"] = i + m
        ostream = sd.OutputStream(device=out_dev, samplerate=FS_DEV, channels=n_out,
                                  dtype="float32", callback=ocb)
        ostream.start()
    reads, last_cat = [], time.monotonic()
    t_end = time.monotonic() + secs + 0.5
    while time.monotonic() < t_end:
        time.sleep(poll_s * (0.5 + rng.random()))       # irregular polls: boundaries land anywhere
        reads.append(cap.read_new())
        if time.monotonic() - last_cat > 0.4:
            guard.poll()
            last_cat = time.monotonic()
    if player is not None:
        player.join(secs + 6.0)
        state["ostatus"] = len(errs) + cap.out_xruns + int(player.is_alive())
        for e in errs:
            print(f"  duplex play error: {e}")
    elif ostream is not None:
        ostream.stop()
        ostream.close()
    else:
        sd.wait()
    full = cap.stop()
    return reads, full, state["ostatus"]


def evaluate(cap, reads, full, f0, fs, ostatus) -> dict:
    stitched = np.concatenate([r for r in reads if r.size]) if any(r.size for r in reads) else np.zeros(0)
    exact = bool(np.array_equal(full[:stitched.size], stitched))
    bounds = list(np.cumsum([r.size for r in reads if r.size])[:-1])
    lvl = tone_level_db(full, f0, fs) if full.size > fs else float("nan")
    jumps = phase_jumps(full, f0, fs, bounds, w=int(fs // 100)) if lvl > 30 else []
    return {
        "samples": int(full.size), "reads": len(reads), "nonempty": sum(r.size > 0 for r in reads),
        "ring_reads": cap.reads, "overflows": cap.overflows, "flags": cap.status_dict(),
        "out_status_cb": ostatus, "stitch_exact": exact,
        "tone_db": lvl, "phase_jumps_checked": len(jumps),
        "max_phase_jump_rad": float(np.max(np.abs(jumps))) if jumps else float("nan"),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--codec", default="USB Audio CODEC")
    ap.add_argument("--rig-model", default="3073")
    ap.add_argument("--rig-port", default="/dev/cu.usbserial-0003")
    ap.add_argument("--rig-baud", default="115200")
    ap.add_argument("--no-cat-guard", action="store_true")
    ap.add_argument("--arrangement", choices=["play", "ostream", "both", "duplex"], default="both",
                    help="duplex = one full-duplex Stream, transmit via cap.play (combined codecs)")
    ap.add_argument("--cap-fs", type=float, default=48000.0,
                    help="capture rate; 48000 = identity, so the check is on raw device samples")
    ap.add_argument("--bursts", type=int, default=4)
    ap.add_argument("--secs", type=float, default=3.0)
    ap.add_argument("--tone-hz", type=float, default=1000.0)
    ap.add_argument("--amp", type=float, default=0.05)
    ap.add_argument("--poll-s", type=float, default=0.05)
    args = ap.parse_args()

    import sounddevice as sd

    guard = CatGuard(args.rig_model, args.rig_port, args.rig_baud, args.no_cat_guard)
    guard.preflight()
    in_dev, n_in, out_dev = codec_pair(sd, args.codec)
    print(f"codec {args.codec!r}: in={in_dev} ({n_in} ch) out={out_dev}")
    n_out = int(sd.query_devices(out_dev)["max_output_channels"])
    rng = np.random.default_rng(7)
    arrangements = ["play", "ostream"] if args.arrangement == "both" else [args.arrangement]
    verdict = {}
    cap_kw = {}
    if args.arrangement == "duplex":
        if in_dev != out_dev:
            sys.exit(f"duplex needs one combined device; {args.codec!r} is split ({in_dev}/{out_dev})")
        cap_kw["duplex_out_device"] = out_dev
    with SoundCardStreamingCapture(args.codec, fs=args.cap_fs, device_fs=FS_DEV, channels=n_in,
                                   sd_module=sd, **cap_kw) as cap:
        assert cap.device == in_dev
        time.sleep(0.5)                                   # let the persistent stream settle
        for arr in arrangements:
            ok_all = True
            for k in range(args.bursts):
                reads, full, ost = run_capture(sd, cap, arr, out_dev, n_out, guard, args.tone_hz,
                                               args.amp, args.secs, args.poll_s, rng)
                r = evaluate(cap, reads, full, args.tone_hz, args.cap_fs, ost)
                ok = (r["overflows"] == 0 and r["stitch_exact"]
                      and (r["phase_jumps_checked"] == 0 or r["max_phase_jump_rad"] < 0.1)
                      and (arr != "duplex" or r["out_status_cb"] == 0))
                ok_all &= ok
                print(f"[{arr} #{k}] {'PASS' if ok else 'FAIL'} {r}", flush=True)
                time.sleep(0.3)
            verdict[arr] = ok_all
    print(f"CAT PTT polls: {len(guard.polls)}, all '0': {all(p == '0' for p in guard.polls)}")
    print("VERDICT:", {k: ("PASS" if v else "FAIL") for k, v in verdict.items()})
    return 0 if all(verdict.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
