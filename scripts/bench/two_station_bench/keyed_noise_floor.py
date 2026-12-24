#!/usr/bin/env python3
"""Is the FTX-1F radiating broadband noise when keyed? Compare the floor keyed vs unkeyed.

Everything else is ruled out: the transmitter is frequency-stable to 0.09 Hz, the received level
is unchanged, both receivers fail together, the CPU is idle and the AirSpy is not the source.
What remains is a risen noise floor -- SNR fell 5.5 dB while the total received power did not.

The in-burst estimator measures noise in the 0.3 s lead silence (`arq/airtime.py` LEAD_SILENCE_S),
which elapses while the transmitter is ALREADY KEYED. So a PA radiating broadband noise poisons
the very measurement meant to characterise the channel, and would be invisible to a tone test
(all power in one bin), to a level check (the signal is unchanged) and to an unkeyed noise
recording (the PA is off).

This keys the FTX with a SILENT buffer -- an SSB key-down with no audio radiates no carrier, only
whatever the PA itself makes -- and compares the receiver's in-band power against the same
measurement with the transmitter idle. Keying goes through `bench_rigs.keyed_capture`, so the
band-plan interlock still applies.
"""
import os, sys
import numpy as np
import sounddevice as sd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bench_rigs import Rig, keyed_capture, FS   # noqa: E402

N = int(os.environ.get("ROUNDS", "4"))
SEC = float(os.environ.get("SEC", "2.0"))


def inband_dbfs(x: np.ndarray) -> float:
    x = np.asarray(x, float)
    if x.size < 2048:
        return float("nan")
    f = np.fft.rfftfreq(x.size, 1 / FS)
    S = np.abs(np.fft.rfft(x * np.hanning(x.size))) ** 2
    band = (f > 300) & (f < 2700)          # the SSB passband the rung occupies
    p = S[band].sum() / max(S.sum(), 1e-30) * float(np.mean(x ** 2))
    return 10 * np.log10(max(p, 1e-30))


def main() -> int:
    tx, rx = Rig("ftx1f"), Rig("ic7300")
    dev, nch, _, _ = rx.codec()
    print(f"{'round':>5} {'idle dBFS':>10} {'keyed-silent dBFS':>18} {'rise dB':>8}")
    rises = []
    for i in range(1, N + 1):
        idle = sd.rec(int(SEC * FS), samplerate=int(FS), channels=nch,
                      dtype="float32", device=dev); sd.wait()
        a = inband_dbfs(idle[:, 0])
        silent = np.zeros(int(SEC * FS), dtype=np.float32)   # keyed, no audio -> no carrier
        cap = keyed_capture(tx, rx, silent)
        cap = cap[0] if isinstance(cap, tuple) else cap
        cap = np.asarray(cap, float)
        mid = cap[len(cap) // 4: 3 * len(cap) // 4]          # well inside the key-down
        b = inband_dbfs(mid)
        rises.append(b - a)
        print(f"{i:>5} {a:>10.1f} {b:>18.1f} {b - a:>+8.1f}", flush=True)
    r = np.array(rises)
    print(f"\nmean rise {r.mean():+.1f} dB  (spread {r.max()-r.min():.1f})")
    print("A large positive rise means the PA is the noise source and the bench's own SNR")
    print("measurement has been measuring the transmitter, not the channel.")
    for n, g in (("ftx1f", tx), ("ic7300", rx)):
        print(f"{n}: ptt={g.q('t')} unkey_verified={g.unkey_verified()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
