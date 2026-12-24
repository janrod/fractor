#!/usr/bin/env python3
"""Recompute a campaign's measurements from its kept IQ, with today's estimators.

    python3 scripts/reanalyze_sounding_captures.py results/sounding_campaign \\
        -o results/sounding_campaign/captures_recomputed.jsonl

Why this exists, and why the campaign keeps its raw captures. Two defects were
found *after* data had been collected, and both changed the numbers:

* **A station's own modulation can dominate the estimate.** RWM's 10 Hz pulse
  train sits only 3.8 dB below its carrier, so a +/-50 Hz passband read 13.16 Hz
  of "Doppler spread" on a path that measures **0.30 Hz** once the sidebands are
  excluded. The passband is per-station now
  (`scripts.run_carrier_doppler.station_gain_fs`), and every RWM row collected
  before that fix is wrong by a factor of forty.
* **The quality gate was rate-dependent.** A snapshot count cannot judge a
  record, because a narrow passband legitimately yields few snapshots of a
  perfectly good capture. Independent fades can, and do.

So the measurements in `captures.jsonl` are a function of the code that happened
to be running, while the `.wav` files are the evidence. This walks the latter.

Rows carry `source: "recomputed"` and the `gain_fs_hz` actually used, so a
recomputed file can never be mistaken for the original.
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np  # noqa: E402

from modem.carrier_channel import (  # noqa: E402
    carrier_gain,
    carrier_presence_db,
    find_carrier_hz,
    measure_carrier_channel,
)
from radio.sdr_rx import (  # noqa: E402
    capture_continuity,
    gps_timestamps,
    longest_contiguous_run,
    read_iq_wav,
)
from scripts.run_carrier_doppler import (  # noqa: E402
    DEFAULT_GAIN_FS,
    max_resolvable_spread_hz,
    spread_is_resolvable,
    MAX_PLAUSIBLE_SHIFT_HZ,
    MIN_FADES,
    shift_agrees_with_peak,
    MIN_PRESENCE_DB,
    MIN_SNAPSHOTS,
    STATIONS,
    station_gain_fs,
)


def capture_dirs(root: Path):
    """Every ``r<NNN>_<label>_<station>`` directory holding at least one capture."""
    for d in sorted(root.glob("r[0-9]*_*")):
        if not d.is_dir():
            continue
        wavs = sorted(d.glob("*.wav"), key=lambda p: p.stat().st_size, reverse=True)
        if not wavs:
            continue
        parts = d.name.split("_")
        if len(parts) < 3:
            continue
        yield int(parts[0][1:]), parts[1], "_".join(parts[2:]), wavs


def measure(wav: Path, station_key: str, default_gain_fs: float) -> dict:
    """One capture, measured the way the current code would measure it."""
    st = STATIONS.get(station_key)
    gain_fs = station_gain_fs(st, default_gain_fs) if st else default_gain_fs
    iq, fs = read_iq_wav(wav)
    cont = capture_continuity(wav, fs, iq.size)
    # A stalled stream is salvaged rather than discarded: the lag estimators need
    # a uniform spacing, but the longest uniformly-sampled run usually holds most
    # of the record. Measured on the Philippines capture that first tripped the
    # guard: 83.7 s of audio spanning 93.4 s, and a 44.2 s clean run inside it.
    used_run = None
    if cont["contiguous"] is False:
        run = longest_contiguous_run(wav, fs)
        if run:
            a, b = run[0], min(run[1], iq.size)
            if b - a >= 0.25 * iq.size:
                iq = iq[a:b]
                used_run = (b - a) / fs
    m = measure_carrier_channel(iq, fs, 0.0, gain_fs=gain_fs)
    g, _dt = carrier_gain(iq, fs, 0.0, gain_fs=gain_fs)
    env = np.abs(g)
    fades = (m.duration_s / m.coherence_time_s) if m.coherence_time_s else None

    if cont["contiguous"] is False and used_run is None:
        status = "gapped"
    else:
        presence = carrier_presence_db(iq, fs, 0.0, search_hz=gain_fs / 2)
        peak = find_carrier_hz(iq, fs, search_hz=gain_fs / 2)
        if not spread_is_resolvable(m.doppler_spread_hz, gain_fs) \
                and m.doppler_spread_hz is not None:
            # Before presence: presence asks if the carrier is strong, this asks
            # whether the width was resolvable. White noise decorrelates in one
            # sample, so an empty channel reports a wide spread from a record
            # that otherwise looks ordinary.
            status = "unresolvable"
        elif presence < MIN_PRESENCE_DB:
            status = "no_carrier"
        elif m.n_snapshots < MIN_SNAPSHOTS:
            status = "short"
        elif abs(peak) > MAX_PLAUSIBLE_SHIFT_HZ:
            status = "offset"          # another signal in the passband, not Doppler
        elif not shift_agrees_with_peak(peak, m.doppler_shift_hz, m.doppler_spread_hz):
            status = "disagree"        # interferer rotating the autocorrelation
        elif m.doppler_spread_hz is not None and m.doppler_spread_hz <= 0.0:
            status = "thin"        # "no fading seen", not "static channel"
        elif fades is not None and fades < MIN_FADES:
            status = "thin"
        else:
            status = "ok"
    return {
        "source": "recomputed",
        "wav": str(wav),
        "station_key": station_key,
        "freq_hz": st.freq_hz if st else None,
        "gain_fs_hz": gain_fs,
        "status": status,
        "presence_db": carrier_presence_db(iq, fs, 0.0, search_hz=gain_fs / 2),
        "peak_hz": find_carrier_hz(iq, fs, search_hz=gain_fs / 2),
        "doppler_shift_hz": m.doppler_shift_hz,
        "doppler_spread_hz": m.doppler_spread_hz,
        "coherence_time_s": m.coherence_time_s,
        "rician_k_db": (None if m.rician_k_db is None or not np.isfinite(m.rician_k_db)
                        else float(m.rician_k_db)),
        "envelope_cv": float(env.std() / max(env.mean(), 1e-12)),
        "n_snapshots": m.n_snapshots,
        "duration_s": m.duration_s,
        "fades": fades,
        "gps_stamps": sum(1 for t in gps_timestamps(wav) if any(t)),
        "span_s": cont["span_s"],
        "contiguous": cont["contiguous"],
        "clean_run_s": used_run,
        "n_files": None,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root", help="campaign output directory (holds r000_* subdirs)")
    ap.add_argument("-o", "--out", default=None, help="output JSONL (default: stdout summary only)")
    ap.add_argument("--gain-fs", type=float, default=DEFAULT_GAIN_FS)
    args = ap.parse_args(argv)

    root = Path(args.root)
    index = {}
    original = root / "captures.jsonl"
    if original.exists():
        for line in original.read_text().splitlines():
            if line.strip():
                r = json.loads(line)
                index[(r["round_index"], r["label"], r["station_key"])] = r

    out_rows, changed = [], 0
    for rnd, label, station, wavs in capture_dirs(root):
        try:
            row = measure(wavs[0], station, args.gain_fs)
        except Exception as exc:                                   # noqa: BLE001
            print(f"r{rnd:03d} {label:<12} {station:<9} FAILED: {exc}", file=sys.stderr)
            continue
        row.update(round_index=rnd, label=label, n_files=len(wavs))
        prev = index.get((rnd, label, station))
        if prev:
            row["path_km"] = prev.get("path_km")
            row["host"] = prev.get("host")
            row["utc"] = prev.get("utc")
            was, now = prev.get("doppler_spread_hz"), row["doppler_spread_hz"]
            if was is not None and now is not None and max(was, now) > 2 * min(was, now):
                changed += 1
                print(f"r{rnd:03d} {label:<12} {station:<9} spread {was:.3f} -> {now:.3f} Hz "
                      f"(passband {row['gain_fs_hz']:.0f} Hz)")
        out_rows.append(row)

    ok = sum(1 for r in out_rows if r["status"] == "ok")
    print(f"\n{len(out_rows)} captures recomputed, {ok} usable; "
          f"{changed} spread figures moved by more than 2x")
    if args.out:
        Path(args.out).write_text("\n".join(json.dumps(r) for r in out_rows) + "\n")
        print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
