#!/usr/bin/env python3
"""T-qam step 6, the transmit half: does a rig's analogue TX path carry 64-QAM? (RF-bench)

`docs/reference/prd_top_rung_2026-10-14.md` §7 step 6 (falsifier written 2026-10-18 before keying).
The two bench rigs couple at only +3...+8 dB@4k, too little for 64-QAM, so the receiver here is the
AirSpy HF+: a clean SDR beside the bench that judges each transmitter's codec + audio chain + PA.

    make   ARM N OUT          bursts of N frames for ARM (r0 | r27), seeded; OUT.npy audio + OUT_bits.npy
    key    RIG FILE PEAK      key a LOCAL rig with FILE scaled to PEAK, bench_rigs' fail-closed sequence
    decode ARM IQ BITS        AirSpy cf32 IQ (768 kS/s, centre AIRSPY_CENTRE_HZ) -> USB audio -> decode

ARM r27 is the rung-15 candidate (64-QAM r2/3 at the 4x lift, `2/3@z324`, rung 0's frame), injected
in-process exactly as `scripts/run_qam_top_rung.py` does; it is never on the wire. Decoding uses the
station's T/2 receiver (`RungLink(..., frac_spaced=True)`), scored bit-exact against the sent frames.
"""
from __future__ import annotations

import os
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np

REPO = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())
sys.path.insert(0, str(REPO)); sys.path.insert(0, str(Path(__file__).resolve().parent))

FS = 48000
DIAL_HZ = float(os.environ.get("DIAL_HZ", "28580000"))
CENTRE_HZ = float(os.environ.get("AIRSPY_CENTRE_HZ", "28571500"))
SDR_FS = 768000.0


def link_for(arm: str):
    from arq import rate_control
    from arq.phy import RungLink
    if arm == "r0":
        return RungLink(0, frac_spaced=True)
    if arm != "r27":
        raise SystemExit(f"unknown arm {arm!r} (r0 | r27)")
    base = rate_control.DEFAULT_LADDER[0]
    cfg = replace(base.turbo_config, constellation="64qam", code_rate="2/3@z324", n_kept=None)
    op = replace(base, name="bench-r27-64qam-r23x4", turbo_config=cfg, fer_key=None,
                 note="in-process bench injection; never on the wire")
    rate_control.DEFAULT_LADDER = tuple(rate_control.DEFAULT_LADDER) + (op,)
    import arq.phy as phy
    if hasattr(phy, "DEFAULT_LADDER"):
        phy.DEFAULT_LADDER = rate_control.DEFAULT_LADDER
    return RungLink(len(rate_control.DEFAULT_LADDER) - 1, frac_spaced=True)


def make(arm: str, n: int, out: str) -> None:
    link = link_for(arm)
    rng = np.random.default_rng(20261018 + (0 if arm == "r0" else 27))
    bits = np.array([rng.integers(0, 2, link.k) for _ in range(n)], dtype=np.int8)
    audio = np.asarray(link.transmit_burst(list(bits)), dtype=np.float64)
    if float(link.fs) != FS:
        raise SystemExit(f"{arm}: rung renders at {link.fs} Hz, expected {FS}")
    audio = (audio / np.max(np.abs(audio))).astype(np.float32)      # unit peak; `key` scales it
    np.save(out + ".npy", audio); np.save(out + "_bits.npy", bits)
    print(f"{arm}: {n} frames x k={link.k}, {audio.size / FS:.2f} s -> {out}.npy")


def key(rig_name: str, path: str, peak: float) -> None:
    """One keyed burst through `bench_rigs.keyed_play` (power cap, read-back dial through the band
    plan and the antenna interlock, verified release)."""
    from bench_rigs import Rig, keyed_play
    tx = Rig(rig_name)
    sig = np.load(path).astype(np.float32) * float(peak)
    print(f"{rig_name}: keying {sig.size / FS:.2f} s at peak {peak:.2f}", flush=True)
    f = keyed_play(tx, sig)
    print(f"{rig_name}: unkeyed, verified ({f / 1e6:.4f} MHz)", flush=True)


def decode(arm: str, iq_path: str, bits_path: str) -> int:
    from radio.sdr_rx import sdr_iq_to_audio
    link = link_for(arm)
    sent = np.load(bits_path)
    x = np.fromfile(iq_path, dtype=np.float32)
    iq = x[0::2] + 1j * x[1::2]
    audio = sdr_iq_to_audio(iq, SDR_FS, FS, tune_hz=DIAL_HZ - CENTRE_HZ, usb=True).astype(np.float32)
    audio = audio / (np.max(np.abs(audio)) + 1e-12)
    res, info = link.receive_burst(audio, n_frames=len(sent), fs=FS)
    ok = sum(1 for r, b in zip(res, sent) if r is not None and r.bits is not None
             and np.array_equal(np.asarray(r.bits, dtype=np.int8), b))
    snrs = [r.snr4k_db for r in res if r is not None and np.isfinite(getattr(r, "snr4k_db", np.nan))]
    snr = f"{np.median(snrs):+.1f}" if snrs else "n/a"
    print(f"{arm} {Path(iq_path).name}: {ok}/{len(sent)} frames bit-exact, SNR4k {snr} dB")
    return ok


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "make":
        make(sys.argv[2], int(sys.argv[3]), sys.argv[4])
    elif cmd == "key":
        key(sys.argv[2], sys.argv[3], float(sys.argv[4]))
    elif cmd == "decode":
        decode(sys.argv[2], sys.argv[3], sys.argv[4])
    else:
        sys.exit(__doc__)
