#!/usr/bin/env python3
"""Turn sounding captures into replayable fading processes for `channel_sim`.

The bridge from `docs/bench_results/sounding_campaign_2026-09-18.md` back into
the simulator every number in this repo rests on. A capture's complex gain
``g(t)`` **is** the path's fading; saved here, `channel_sim.measured` can fade a
waveform through the real thing instead of through a Gaussian model of it.

    python3 scripts/extract_gain_processes.py results/sounding_campaign_c \\
        -o channel_sim/data/measured_fading.npz

What this can and cannot carry. A carrier is one tone, so the process is a
**single tap**: it replays fading, never delay spread. Every Doppler-shaped
question is in scope; equalizer span is not (PRD §3).

Storage rate. The process is decimated to `STORE_FS` before saving, which bounds
the fastest fading it can represent to `STORE_FS/2`. At 25 Hz that is +/-12.5 Hz
against a measured range of 0.03-2.4 Hz, and it keeps a 400 s process to about
80 kB so a representative corpus can live in the repo.

Selection. A process is only useful to a sweep if it contains many *independent*
fades, and that is duration times spread: the 400 s auroral capture at 2.0 Hz
holds ~800, while a 0.06 Hz mid-latitude one holds ~24 and cannot support a
frame-error measurement however long the sweep runs. `--min-fades` enforces it.
"""
from __future__ import annotations

import argparse
import glob
import os
import sys
from pathlib import Path

import numpy as np
from scipy.signal import resample_poly

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from modem.carrier_channel import (  # noqa: E402
    carrier_gain,
    carrier_presence_db,
    coherence_time_s,
    find_carrier_hz,
    gaussian_shape_residual,
)
from modem.doppler import estimate_doppler_spread_hz  # noqa: E402
from radio.sdr_rx import (  # noqa: E402
    capture_continuity,
    longest_contiguous_run,
    read_iq_wav,
)
from scripts.run_carrier_doppler import (  # noqa: E402
    DEFAULT_GAIN_FS,
    MAX_PLAUSIBLE_SHIFT_HZ,
    MIN_PRESENCE_DB,
    spread_is_resolvable,
    STATIONS,
    shift_agrees_with_peak,
    station_gain_fs,
)

STORE_FS = 25.0          # Hz; bounds representable fading to +/-12.5 Hz
MIN_DURATION_S = 60.0


def extract(wav: Path, station_key: str) -> dict | None:
    """One capture -> one normalised gain process, or ``None`` if unusable.

    Applies the campaign's own gates, so a process can never be built from a
    capture the campaign would have rejected — an empty channel, an interferer
    in the passband, or a stalled stream.
    """
    st = STATIONS.get(station_key)
    gain_fs = station_gain_fs(st, DEFAULT_GAIN_FS) if st else DEFAULT_GAIN_FS
    iq, fs = read_iq_wav(wav)
    cont = capture_continuity(wav, fs, iq.size)
    if cont["contiguous"] is False:
        run = longest_contiguous_run(wav, fs)
        if not run:
            return None
        a, b = run[0], min(run[1], iq.size)
        iq = iq[a:b]
    if iq.size / fs < MIN_DURATION_S:
        return None
    presence = carrier_presence_db(iq, fs, 0.0, search_hz=gain_fs / 2)
    if presence < MIN_PRESENCE_DB:
        return None
    peak = find_carrier_hz(iq, fs, search_hz=gain_fs / 2)
    if abs(peak) > MAX_PLAUSIBLE_SHIFT_HZ:
        return None

    g, dt = carrier_gain(iq, fs, 0.0, gain_fs=gain_fs)
    fd = estimate_doppler_spread_hz(g, dt)
    if not fd or fd <= 0:
        return None
    # A spread the analysis band could not resolve is the band, not the channel:
    # an empty channel still yields a gain process and white noise decorrelates
    # in one sample. Two captures reached the 24 h corpus this way at 27.9 and
    # 34.7 Hz, both clearing the presence gate. A fixture built from one of those
    # would put noise under every downstream measured-channel result.
    if not spread_is_resolvable(fd, gain_fs):
        return None
    from modem.doppler import estimate_doppler_shift_hz
    shift = estimate_doppler_shift_hz(g, dt)
    if not shift_agrees_with_peak(peak, shift, fd):
        return None

    # Decimate to the storage rate. resample_poly's FIR is the anti-alias filter;
    # without it the fast processes would fold onto the slow ones.
    up, down = int(STORE_FS), int(round(1.0 / dt))
    from math import gcd
    k = gcd(up, down)
    g_store = resample_poly(g, up // k, down // k)
    # Unit average power, so an SNR set by a caller still means what it says.
    p = float(np.mean(np.abs(g_store) ** 2))
    if p <= 0:
        return None
    g_store = g_store / np.sqrt(p)

    # RE-MEASURE the width of the process as STORED, and record that as the one
    # the Gaussian twin must match. The decimation and the spline that replays it
    # both soften the spectrum a little: the first auroral process measured
    # 1.996 Hz in the capture and 1.815 Hz after the round trip, so a twin built
    # from the capture figure would have been 10% faster than the path it is
    # supposed to twin — a width difference that would then be reported as a
    # shape difference, which is exactly the error this pairing exists to avoid.
    fd_stored = estimate_doppler_spread_hz(g_store, 1.0 / STORE_FS)
    if not fd_stored or fd_stored <= 0:
        return None

    duration = g_store.size / STORE_FS
    shape = gaussian_shape_residual(g, dt, band_hz=6.0)
    return {
        "g": g_store.astype(np.complex64),
        "store_fs": STORE_FS,
        "duration_s": duration,
        "spread_hz": float(fd_stored),
        "spread_capture_hz": float(fd),
        "shift_hz": float(shift) if shift is not None else 0.0,
        "coherence_s": float(coherence_time_s(fd_stored) or 0.0),
        "fades": float(duration / (coherence_time_s(fd_stored) or 1e9)),
        "presence_db": float(presence),
        "gaussian_ratio": float(shape["ratio"]) if shape.get("ratio") else float("nan"),
        "source": str(wav),
        "station": station_key,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("roots", nargs="+", help="campaign directories to walk")
    ap.add_argument("-o", "--out", required=True, help="output .npz")
    ap.add_argument("--min-fades", type=float, default=200.0,
                    help="independent fades a process must hold to be worth keeping")
    ap.add_argument("--max-keep", type=int, default=8)
    args = ap.parse_args(argv)

    found = []
    for root in args.roots:
        for d in sorted(Path(root).glob("r[0-9]*_*")):
            wavs = sorted(d.glob("*.wav"), key=lambda p: p.stat().st_size, reverse=True)
            if not wavs:
                continue
            parts = d.name.split("_")
            if len(parts) < 3:
                continue
            label, station = parts[1], "_".join(parts[2:])
            try:
                rec = extract(wavs[0], station)
            except Exception as exc:                            # noqa: BLE001
                print(f"  {d.name}: failed ({exc})", file=sys.stderr)
                continue
            if rec is None:
                continue
            rec["label"] = label
            found.append(rec)

    keep = [r for r in found if r["fades"] >= args.min_fades]
    keep.sort(key=lambda r: -r["fades"])
    keep = keep[: args.max_keep]
    print(f"{len(found)} processes extracted, {len(keep)} hold >= {args.min_fades:g} fades")
    if not keep:
        print("nothing worth keeping: a sweep needs many independent fades, and "
              "duration x spread is what supplies them.", file=sys.stderr)
        return 1

    out: dict[str, np.ndarray] = {}
    for i, r in enumerate(keep):
        name = f"{r['label']}_{r['station']}_{i}"
        out[f"g_{name}"] = r["g"]
        out[f"meta_{name}"] = np.array(
            [r["store_fs"], r["duration_s"], r["spread_hz"], r["shift_hz"],
             r["coherence_s"], r["fades"], r["presence_db"], r["gaussian_ratio"],
             r["spread_capture_hz"]],
            dtype=np.float64)
        print(f"  {name:<28} fd={r['spread_hz']:6.3f} Hz  {r['duration_s']:5.0f}s  "
              f"{r['fades']:6.0f} fades  gauss x{r['gaussian_ratio']:.1f}  "
              f"(capture {r['spread_capture_hz']:.3f})")
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(args.out, **out)
    print(f"wrote {args.out} ({os.path.getsize(args.out) / 1024:.0f} kB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
