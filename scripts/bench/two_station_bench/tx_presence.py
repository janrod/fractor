"""Is the transmitter putting ANY RF on the dummy load? Ask that before asking about levels.

2026-09-13: ic7300 -> tx500 failed every burst with snr4k NEGATIVE (-7..-40 dB) and RXpk pinned at
0.044 across a 6x drive change (0.12 -> 0.02). Two readings are possible and they need separating
before a level sweep is worth running:

  NOT MODULATING   nothing reaches the receiver at any drive -- USB MOD GAIN at zero, the wrong
                   DATA/MOD source, PTT not actually engaging, or power far below what CAT reports.
  MIS-LEVELLED     RF is present but the drive sits outside the usable window.

`drive_knee.py` answers "where is the ALC knee", which presumes RF exists, and it captures the
AirSpy unconditionally -- so with no SDR attached it fails for a reason unrelated to the radio.
This asks only the prior question, using nothing but the two radios already wired.

Per amplitude: key the TX, play a 1500 Hz tone, capture the RX, and compare in-band power during the
tone against the same band BEFORE key-up (the receiver's own noise floor, same capture, same gain).

    presence_dB = 10*log10( P_tone(1400-1600 Hz) / P_unkeyed(1400-1600 Hz) )

Presence rising with drive = the transmitter works and this is a level problem. Presence ~0 dB at
EVERY amplitude = it is not modulating, and no level sweep will help. Deliberately NOT the OOB
detector: OOB measures distortion, so it reads a clean ~0 dB when there is no signal at all -- which
is precisely how run_direction.py's picker chose 0.12 and then ran twelve confirmation captures into
noise.

Env: TX / RX (required), AMPS (default 0.9,0.45,0.22,0.1,0.05), SECS (tone seconds, default 2.5),
OUTDIR. Fail-closed PTT; every capture saved.
"""
import os, sys
import numpy as np
from scipy.signal import welch
from pathlib import Path  # noqa: E402
sys.path.insert(0, str(next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bench_rigs import Rig, keyed_capture, FS

AMPS = [float(a) for a in os.environ.get("AMPS", "0.9,0.45,0.22,0.1,0.05").split(",")]
SECS = float(os.environ.get("SECS", "2.5"))
TONE = 1500.0
BAND = (1400.0, 1600.0)


def inband(x, fs=FS):
    if x.size < 4096:
        return float("nan")
    f, P = welch(x, fs, nperseg=2048)
    m = (f >= BAND[0]) & (f < BAND[1])
    return float(np.mean(P[m]))


def measure(x, pre_s=1.8):
    """(RXpk, presence dB, tone rms dBFS). Reference window is this capture's own pre-key silence."""
    pre = x[: int(max(0.3, pre_s - 0.5) * FS)]
    w = int(0.1 * FS)
    env = np.array([np.sqrt(np.mean(x[i:i + w] ** 2)) for i in range(0, x.size - w, w)])
    t = int(np.argmax(env)) * w if env.size else 0
    tone = x[t: t + int(0.5 * FS)]
    pt, pp = inband(tone), inband(pre)
    pres = 10 * np.log10(pt / pp) if (np.isfinite(pt) and np.isfinite(pp) and pp > 0) else float("nan")
    rms = 20 * np.log10(np.sqrt(np.mean(tone ** 2)) + 1e-20) if tone.size else float("nan")
    return float(np.abs(x).max()), pres, rms


if __name__ == "__main__":
    tx, rx = Rig(os.environ["TX"]), Rig(os.environ["RX"])
    OUT = os.environ.get("OUTDIR", f"/tmp/presence_{tx.name}_to_{rx.name}")
    os.makedirs(OUT, exist_ok=True)
    for r, role in ((tx, "TX"), (rx, "RX")):
        if r.q("f") == "rej":
            sys.exit(f"{r.name} ({role}): CAT unreachable")
        if r.keyed():
            sys.exit(f"{r.name} ({role}): already KEYED -- refusing to start")
    tx.assert_power_safe()
    w = tx.power_w()
    print(f"{tx.name} -> {rx.name}: {tx.q('f')} Hz, TX mode {tx.q('m')}, "
          f"power {'front-panel' if w is None else f'{w:.1f} W'}, RX mode {rx.q('m')}")
    print(f"presence = in-band 1400-1600 Hz during the tone minus the SAME band before key-up\n")
    print(f"  {'amp':>5} {'RXpk':>7} {'tone dBFS':>10} {'presence dB':>12}")
    rows = []
    n = int(SECS * FS)
    for a in AMPS:
        sig = (a * np.sin(2 * np.pi * TONE * np.arange(n) / FS)).astype(np.float32)
        rx_a, _ = keyed_capture(tx, rx, sig)
        np.save(os.path.join(OUT, f"tone_a{a:.2f}_rx.npy"), rx_a)
        pk, pres, rms = measure(rx_a)
        rows.append((a, pk, pres))
        print(f"  {a:>5.2f} {pk:>7.3f} {rms:>10.1f} {pres:>12.1f}", flush=True)
    for r in (tx, rx):
        if r.keyed():
            r.ptt(False)
    best = max((p for _, _, p in rows if np.isfinite(p)), default=float("nan"))
    spread = (max(p for _, _, p in rows if np.isfinite(p))
              - min(p for _, _, p in rows if np.isfinite(p))) if np.isfinite(best) else float("nan")
    print(f"\n  best presence {best:.1f} dB, spread across {len(AMPS)} amplitudes {spread:.1f} dB")
    if not np.isfinite(best) or best < 6.0:
        print(f"  VERDICT: {tx.name} is NOT MODULATING -- no drive reaches {rx.name} at any amplitude.\n"
              f"  A level sweep cannot fix this. Check, at the radio: USB MOD GAIN / DATA IN level,\n"
              f"  the DATA/MOD source (must be USB, not MIC), that the mode is a data mode, and that\n"
              f"  PTT actually engages (front-panel TX indicator + power meter deflecting).")
    elif spread < 3.0:
        print(f"  VERDICT: RF present but FLAT against drive -- the transmitter is clamping (ALC) or\n"
              f"  something downstream is levelling. Gain-stage with drive_knee.py.")
    else:
        print(f"  VERDICT: RF present and tracking drive -- this is a LEVEL problem; find the knee.")
    print("  PTT down: " + " ".join(f"{r.name}={'KEYED!' if r.keyed() else 'ok'}" for r in (tx, rx))
          + f" | {OUT}")
