#!/usr/bin/env python3
"""Two-radio decode-rate trials for one ladder rung: N key-downs, Wilson CI, optional SDR control.

**Why this exists and why the earlier attempt was thrown away.** A 2026-09-24 session rebuilt
concurrent audio I/O, codec identification and level mapping by hand, in `/tmp`, while all three
were already here -- and got the codec mapping backwards twice. Everything in this file that
touches hardware goes through `bench_rigs`: codec discovery by name + channel count (never index),
the fail-closed power cap, the band-plan interlock on the dial the rig READS BACK, and
`keyed_capture`'s separate InputStream/OutputStream (never `sd.play`/`sd.rec`, which share one
global stream -- README section 1).

**Alignment.** `run_active_sounding.decode_repeats` slices the single-frame families at
`audio[j*span:(j+1)*span]`, i.e. it assumes sample 0 is the burst start. A `keyed_capture`
recording opens ~2 s before RF, so feeding it raw truncates every frame and scores a working
link 0/N. This module detects the onset first and slices from there with a margin.

**Rate.** Rungs render at their own `fs` (the robust crawl at 4 kHz); the codecs run at 48 kHz.
Resample on both sides rather than opening a 4 kHz stream -- playing a crawl rung as though it
were 48 kHz puts its carrier at 18 kHz, above the SSB transmit filter, and essentially nothing
radiates (`arq/phy.py` R1).

Usage:
  TX=ic7300 RX=ftx1f python rung_trials.py --rung 6 --blocks 12 --peak 0.11
  python rung_trials.py --rung 6 --selftest        # no radio: prove the scoring works first
"""
from __future__ import annotations

import argparse, json, os, sys, time
import numpy as np
from scipy.signal import resample_poly

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bench_rigs import Rig, keyed_capture, airspy_audio, FS   # noqa: E402  (also puts repo root on path)

import bench_rigs                                            # noqa: E402
from arq.phy import RungLink, RungRx                          # noqa: E402
sys.path.insert(0, os.path.join(bench_rigs._REPO, "scripts"))
from run_active_sounding import frame_bits, render_repeats     # noqa: E402


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Binomial 95% interval. A decode rate from 12 trials without one is a point with no width."""
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def onset(x: np.ndarray, fs: float, rise_db: float = 6.0) -> int:
    """First sample of the transmission inside a capture that starts before RF."""
    w = max(1, int(0.01 * fs))
    e = np.convolve(x.astype(float) ** 2, np.ones(w) / w, mode="same")
    head = e[: int(0.5 * fs)] if e.size > fs else e
    floor = float(np.median(head)) + 1e-20
    hits = np.flatnonzero(e > floor * 10 ** (rise_db / 10))
    return int(hits[0]) if hits.size else 0


def decode_aligned(link: RungLink, cap48: np.ndarray, n_frames: int, margin_s: float = 0.3):
    """Resample a 48 kHz capture to the rung's rate, find the burst, decode each frame."""
    x = (resample_poly(cap48, int(link.fs), FS) if int(link.fs) != FS else np.asarray(cap48, float))
    t0 = onset(x, link.fs)
    m = int(margin_s * link.fs)
    if n_frames <= 1 or link.max_burst_frames > 1:
        return link.receive_burst(x[max(0, t0 - m):], n_frames=n_frames), t0
    span = int(round(link.frame_airtime_s * link.fs))
    res, first = [], None
    for j in range(n_frames):
        seg = x[max(0, t0 + j * span - m): t0 + (j + 1) * span + m]
        if seg.size < span:
            res.append(RungRx(bits=None))
            continue
        got, info = link.receive_burst(seg, 1)
        res.extend(got)
        if first is None:
            first = info
    return (res, first), t0


def read_snr(info):
    """SNR@4k from either PHY family's result object.

    The split-baud/robust rungs report `snr4k_inburst_db`; the COHERENT rungs have no such
    field and carry `snr4k_db` instead. Reading only the first returns None for every coherent
    rung, which would have produced a decode-rate campaign with no x-axis at all.
    """
    if info is None:
        return None
    for attr in ("snr4k_inburst_db", "snr4k_db"):
        v = getattr(info, attr, None)
        if v is not None and np.isfinite(v):
            return round(float(v), 2)
    return None


def score(got, msgs) -> int:
    """`receive_burst` yields RungRx RECORDS. Comparing a record to a bit array is always False,
    which scored 18 decoding frames as 0/18 on 2026-09-24. Read `.bits`."""
    return sum(1 for g, w in zip(got or [], msgs)
               if g is not None and getattr(g, "bits", None) is not None
               and np.array_equal(np.asarray(g.bits), np.asarray(w, int)))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rung", type=int, required=True)
    ap.add_argument("--blocks", type=int, default=12, help="key-downs (one trial each by default)")
    ap.add_argument("--per-key", type=int, default=1, help="frames per key-down")
    ap.add_argument("--peak", type=float, default=0.11, help="digital peak into the TX codec (run drive_knee.py first)")
    ap.add_argument("--gap-s", type=float, default=3.0)
    ap.add_argument("--max-key-s", type=float, default=60.0, help="refuse a key-down longer than this")
    ap.add_argument("--airspy", action="store_true", help="record an SDR control alongside")
    ap.add_argument("--selftest", action="store_true", help="no radio: decode the generated audio")
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)

    link = RungLink(a.rung)
    msgs = [frame_bits(a.rung, link.k, i) for i in range(a.per_key)]
    wave = np.asarray(render_repeats(link, msgs), float)
    keyed_s = wave.size / link.fs
    print(f"rung {a.rung} ({link.name}) k={link.k} fs={int(link.fs)} "
          f"max_burst_frames={link.max_burst_frames}: {a.per_key} frame(s) = {keyed_s:.1f} s key-down")
    if keyed_s > a.max_key_s:
        sys.exit(f"refusing: {keyed_s:.1f} s key-down exceeds --max-key-s {a.max_key_s}")

    pk = float(np.max(np.abs(wave))) or 1.0
    sig48 = resample_poly(wave / pk * a.peak, FS, int(link.fs)) if int(link.fs) != FS else wave / pk * a.peak
    sig48 = np.ascontiguousarray(sig48.astype(np.float32))

    if a.selftest:
        # A harness that has not decoded a known-good input proves nothing. Feed the emitted audio
        # back through the exact capture path (lead-in silence included, so onset alignment is
        # exercised) and require every frame.
        cap = np.concatenate([np.zeros(int(1.8 * FS), np.float32), sig48, np.zeros(int(2.0 * FS), np.float32)])
        (got, info), t0 = decode_aligned(link, cap, a.per_key)
        ok = score(got, msgs)
        snr = read_snr(info)
        print(f"SELFTEST: {ok}/{a.per_key} decoded, onset at {t0/link.fs:.2f} s"
              + (f", SNR@4k {snr:+.1f} dB" if snr is not None else ""))
        return 0 if ok == a.per_key else 1

    tx, rx = Rig(os.environ.get("TX", "ic7300")), Rig(os.environ.get("RX", "ftx1f"))
    print(f"TX={tx.name} ({tx.power_w():.1f} W)  RX={rx.name}  peak {a.peak}  "
          f"dial {tx.assert_dial_legal()/1e6:.4f} MHz")
    print(f"  TX codec {tx.codec()}   RX codec {rx.codec()}")

    outdir = os.environ.get("OUTDIR", "/tmp/rung_trials"); os.makedirs(outdir, exist_ok=True)
    rows, total = [], 0
    air_total, air_seen = 0, 0
    for b in range(a.blocks):
        air_path = os.path.join(outdir, f"r{a.rung}_b{b}.iq") if a.airspy else None
        print(f"  block {b+1}/{a.blocks}: keying {keyed_s:.1f} s ...", end="", flush=True)
        cap, iq = keyed_capture(tx, rx, sig48, pad_s=max(4.0, 0.15 * keyed_s), airspy_path=air_path)
        (got, info), t0 = decode_aligned(link, cap, a.per_key)
        ok = score(got, msgs); total += ok
        snr = read_snr(info)
        # snr_valid: `SplitBaudLink` measures snr4k_inburst_db against the tones the DECODED
        # message re-encodes to, and its own comment says the link layer reports it only for a
        # CRC-valid frame. On a failed decode the message is garbage, so the figure is measured
        # against tones that were never transmitted and describes nothing -- rung 9 returned
        # -9.2..-12.1 dB on failures whose decoded siblings all read -2.2. Record the flag rather
        # than relying on whoever reads the JSON to remember.
        row = {"block": b, "decoded": int(ok), "offered": a.per_key, "snr4k_inburst_db": snr,
               "snr_valid": bool(ok), "rx_peak": round(float(np.abs(cap).max()), 4),
               "onset_s": round(t0 / link.fs, 2)}
        if iq:
            try:
                (agot, ainfo), _ = decode_aligned(link, airspy_audio(iq), a.per_key)
                aok = score(agot, msgs); air_total += aok; air_seen += a.per_key
                row["airspy_decoded"] = int(aok)
            except Exception as exc:                                         # noqa: BLE001
                row["airspy_error"] = str(exc)
            finally:
                if os.path.exists(iq):
                    os.remove(iq)
        rows.append(row)
        print(f" {ok}/{a.per_key}" + (f"  SNR {snr:+.1f} dB" if snr is not None else "")
              + f"  RXpk {row['rx_peak']:.3f}"
              + (f"  [airspy {row.get('airspy_decoded')}/{a.per_key}]" if iq and "airspy_decoded" in row else ""))
        if row["rx_peak"] > 0.99:
            print("     WARNING: RX capture is clipping -- lower the Mac input slider; nothing here is trustworthy")
        if b + 1 < a.blocks:
            time.sleep(a.gap_s)

    n = a.blocks * a.per_key
    lo, hi = wilson(total, n)
    print(f"\nrung {a.rung} @ peak {a.peak}, {tx.name} -> {rx.name}: "
          f"**{total}/{n} = {total/n:.0%}**  Wilson 95% [{lo:.0%}, {hi:.0%}]")
    if air_seen:
        alo, ahi = wilson(air_total, air_seen)
        print(f"  AirSpy control: {air_total}/{air_seen} = {air_total/air_seen:.0%}  [{alo:.0%}, {ahi:.0%}]")
    snrs = [r["snr4k_inburst_db"] for r in rows
            if r["snr4k_inburst_db"] is not None and r["snr_valid"]]
    if snrs:
        print(f"  SNR@4k over {len(snrs)} DECODED blocks: min {min(snrs):+.1f}  "
              f"median {float(np.median(snrs)):+.1f}  max {max(snrs):+.1f}"
              f"   (failed-block SNR is undefined and excluded)")
    print("PTT down: " + " ".join(f"{r.name}={'KEYED!' if r.keyed() else 'ok'}" for r in (tx, rx)))
    out = a.out or os.path.join(outdir, f"rung_trials_r{a.rung}_{tx.name}_to_{rx.name}_{int(time.time())}.json")
    with open(out, "w") as fh:
        json.dump({"rung": a.rung, "name": link.name, "tx": tx.name, "rx": rx.name, "peak": a.peak,
                   "trials": n, "decoded": total, "wilson95": [lo, hi],
                   "airspy": {"decoded": air_total, "trials": air_seen} if air_seen else None,
                   "blocks": rows}, fh, indent=2)
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
