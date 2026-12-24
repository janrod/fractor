#!/usr/bin/env python3
"""How much HackRF interference actually reaches the IC-7300? Measure before experimenting.

The HackRF feeds a 70 cm whip (0.067 lambda at 28.58 MHz -- a severe mismatch) and the bench
radios run into dummy loads, so the coupling is whatever leaks between them. That number is not
predictable and it decides whether an interference experiment is possible at all: too weak and
nothing happens, too strong and every rung dies at once with no usable middle.

This keys the HackRF through `hackrf_interferer.py` -- so the band-plan interlock, the bench-dial
gate, the -n sample bound and the fail-closed terminate all still apply -- while recording the
IC-7300, and reports the received level against the receiver's own noise floor. It transmits
NOTHING from the bench radios.
"""
import os, subprocess, sys, time
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bench_rigs import Rig, FS                      # noqa: E402
import sounddevice as sd                            # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
PY_EXE = sys.executable
RX = os.environ.get("RX", "ic7300")
GAINS = [int(g) for g in os.environ.get("GAINS", "0,10,20").split(",")]
SECS = float(os.environ.get("SECS", "6"))
MODE = os.environ.get("MODE", "cw")
NOISE_BW = os.environ.get("NOISE_BW", "2400")
ON_S = os.environ.get("ON_S", "1.7")
OFF_S = os.environ.get("OFF_S", "0.45")


def record(dev: int, nch: int, secs: float) -> np.ndarray:
    """Channel 0 of the rig's capture codec. Device comes from `Rig.codec()` -- by NAME plus input
    count, never a bare index, because PortAudio indices shift when a device is replugged."""
    x = sd.rec(int(secs * FS), samplerate=int(FS), channels=nch, dtype="float32", device=dev)
    sd.wait()
    return x[:, 0].astype(float)


def rms_db(x: np.ndarray) -> float:
    return 20.0 * np.log10(max(float(np.sqrt(np.mean(x ** 2))), 1e-12))


def main() -> int:
    rig = Rig(RX)
    print(f"{RX}: dial {rig.q('f')} Hz  ptt {rig.q('t')}  ATT {rig.q('l','ATT')}")
    dev, nch, _, _ = rig.codec()
    print(f"recording on device {dev} ({nch} ch), resolved by name from the registry\n")

    base = record(dev, nch, SECS)
    b = rms_db(base)
    print(f"  noise floor (HackRF OFF): {b:+.1f} dBFS rms   peak {np.max(np.abs(base)):.5f}")

    for g in GAINS:
        cmd = [PY_EXE, os.path.join(HERE, "hackrf_interferer.py"),
               "--mode", MODE, "--duration", str(SECS + 2), "--tx-gain", str(g)]
        if MODE in ("noise", "pulse-noise"):
            cmd += ["--noise-bw", NOISE_BW]
        if MODE in ("pulse", "pulse-noise"):
            cmd += ["--on-s", ON_S, "--off-s", OFF_S]
        p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        time.sleep(1.2)                       # let the carrier come up
        try:
            x = record(dev, nch, SECS)
        finally:
            try:
                p.wait(timeout=SECS + 8)
            except subprocess.TimeoutExpired:
                p.terminate()
        if p.returncode not in (0, None):
            print(f"  gain {g:>2} dB: interferer refused (rc={p.returncode}) {p.stderr.read()[:160]}")
            continue
        print(f"  gain {g:>2} dB: {rms_db(x):+.1f} dBFS rms  peak {np.max(np.abs(x)):.5f}  "
              f"-> {rms_db(x) - b:+.1f} dB over floor")
    print(f"\n{RX}: ptt {rig.q('t')} (bench radios never keyed by this script)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
