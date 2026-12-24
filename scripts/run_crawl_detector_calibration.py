#!/usr/bin/env python3
"""Calibrate and characterise the crawl-family burst detector (O2, owner gate 12; instrument).

``modem.crawl_burst_detector.CrawlBurstDetector`` scores every candidate preamble start with the
split-baud acquirer's own statistic. That statistic is an argmax over a CFO grid and always returns
something, so its threshold must come from a NOISE-ONLY control at a fixed false-alarm rate (T7's rule,
``scripts/run_acquire_vs_decode.py``), per preamble length, never pooled. This harness measures:

* ``noise``  -- the per-length thresholds on white Gaussian noise at 4 kHz (hours of it), the noise
  median beside each, and the realised EVENT rate at those thresholds on held-out noise through both
  the direct 4 kHz path and the 48 kHz decimated path the mixed-ladder station actually runs;
* ``kiwi``   -- the event rate on REAL band noise: the fan-out's KiwiSDR captures (12 kHz IQ ->
  4 kHz USB audio at the dial, the crawl passband), with every keyed block masked out from the
  session manifest, read-only from the main checkout's ``results/active_sounding``;
* ``qrn``    -- synthetic impulsive noise, a steady in-band carrier, and an RTTY-like FSK neighbour;
* ``reach``  -- P(detect) against SNR@4k per preamble length, on ``ccir_moderate`` + 8 Hz through the
  48 kHz capture path (rung 4 = L48, rung 7 = L192, rung 6 = L384), with the refined start's error
  against the true preamble start and P(decode) on the same audio beside it;
* ``cpu``    -- the detector's per-poll cost as a RATIO to one coherent ``detect_cfar`` pass, BLAS
  pinned, ``process_time``, repeated -- the Pi question is a ratio, never a budget (CLAUDE.md).

FALSIFIERS, written before any sweep ran:

* F_cal  -- "the thresholds transfer from the direct 4 kHz path to the 48 kHz decimated path" (the
  statistic is a per-window energy fraction over two tones 120 Hz apart, and the decimation lowpass
  is flat there). Dead if the held-out event rate through the 48 kHz path exceeds 3x the target for
  any length, or reads 0 where the direct path fires over the same hour.
* F_real -- "real band noise is no worse than white noise for this normalised statistic". Dead if the
  Kiwi noise-only event rate per hour exceeds 3x the white-noise rate for any length. (Foreign
  narrowband signals in the captures are NOT excluded -- they are what a real band has.)
* F_reach -- "the detector reaches at least 3 dB below each rung's declared floor" (T7 measured rung
  16's L192 acquisition at 1.00 six dB below its floor; the per-rung preamble rule sized each
  preamble to >= 0.98 at its own floor). Dead if P(detect) < 0.9 at floor - 3 dB for any of the three
  lengths, or if the refined start is off by more than 0.5 s on more than 10 % of detected trials at
  floor + 3 dB -- then start + length cannot be trusted as the burst's end.
* F_cpu  -- "the detector is cheaper than the coherent detect it runs beside". Dead if its per-poll
  cost on the 48 kHz path with all three groups armed exceeds 0.5x one ``detect_cfar`` pass.

Evidence class: ``sim`` (``noise``, ``qrn``, ``cpu``), ``passband-sim`` (``reach``), ``real-HF``
(``kiwi``: real captures, noise-only stretches). At most ``--jobs`` workers, BLAS pinned.

    python scripts/run_crawl_detector_calibration.py noise --hours 4 --heldout-hours 1 --jobs 3
    python scripts/run_crawl_detector_calibration.py kiwi --max-captures 60 --jobs 3
    python scripts/run_crawl_detector_calibration.py qrn
    python scripts/run_crawl_detector_calibration.py reach --trials 24 --jobs 3
    python scripts/run_crawl_detector_calibration.py cpu

Results: ``docs/bench_results/crawl_burst_detector_2026-09-28.md``;
``results/crawl_detector_calibration.json`` holds the thresholds ``NOISE_THRESHOLDS`` pins.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[_v] = "1"

import numpy as np  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))
sys.path.insert(0, str(_REPO / "scripts"))

from modem.crawl_burst_detector import (  # noqa: E402
    DETECTOR_FS, FALSE_ALARM_PER_S, CrawlBurstDetector, candidate_from_link, noise_threshold,
    offline_metrics)

LENGTHS = (48, 192, 384)
#: The rung whose DATA link carries each preamble length (the reach sweep's bursts).
RUNG_OF_LEN = {48: 4, 192: 7, 384: 6}
FLOOR_DB = {4: -11.0, 7: -11.0, 6: -20.0}
CFO_HZ = 8.0
OUT = Path("results/crawl_detector_calibration.json")


# --------------------------------------------------------------------------- #
def _link():
    from arq.link import AdaptiveLink
    a = AdaptiveLink(robust_control=True, adaptive=True)
    cands = {4: candidate_from_link(a.link(4)), 7: candidate_from_link(a.link(7)),
             6: candidate_from_link(a.link(6))}
    return a, cands, a.link(4).ota.acq


def _events(mask: np.ndarray, gap: int) -> int:
    """Crossing runs separated by more than ``gap`` starts are separate events."""
    idx = np.flatnonzero(mask)
    if idx.size == 0:
        return 0
    return 1 + int(np.sum(np.diff(idx) > gap))


def _load(out: Path) -> dict:
    return json.loads(out.read_text()) if out.exists() else {}


def _save(out: Path, rec: dict) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rec, indent=1) + "\n")


# ---- noise -------------------------------------------------------------- #
def _noise_chunk(job):
    seed, seconds, lengths = job
    _a, cands, acq = _link()
    x = np.random.default_rng(seed).standard_normal(int(seconds * DETECTOR_FS)) * 0.05
    res = {}
    for L in lengths:
        met, _ = offline_metrics(x, acq, cands[RUNG_OF_LEN[L]].pattern)
        res[L] = met.astype(np.float32)
    return res


def cmd_noise(args) -> None:
    import multiprocessing as mp
    chunk_s = 600.0
    n_cal = int(round(args.hours * 3600 / chunk_s))
    n_held = int(round(args.heldout_hours * 3600 / chunk_s))
    jobs = [(1000 + i, chunk_s, LENGTHS) for i in range(n_cal)]
    held = [(5000 + i, chunk_s, LENGTHS) for i in range(n_held)]
    with mp.get_context("spawn").Pool(args.jobs) as pool:
        cal = pool.map(_noise_chunk, jobs, chunksize=1)
        hld = pool.map(_noise_chunk, held, chunksize=1)
    _a, cands, acq = _link()
    sps_rate = DETECTOR_FS / acq.hop
    rec = _load(OUT)
    rec["noise"] = {"hours": args.hours, "heldout_hours": args.heldout_hours,
                    "false_alarm_per_s": FALSE_ALARM_PER_S, "starts_per_s": sps_rate,
                    "per_start_p": FALSE_ALARM_PER_S / sps_rate, "lengths": {}}
    thr = {}
    for L in LENGTHS:
        m = np.concatenate([c[L] for c in cal])
        t = noise_threshold(m, sps_rate)
        thr[L] = t
        h = np.concatenate([c[L] for c in hld])
        gap = L * (acq.sps // acq.hop)
        ev = _events(h >= t, gap)
        hours_h = h.size / sps_rate / 3600.0
        rec["noise"]["lengths"][str(L)] = {
            "threshold": round(float(t), 5), "median": round(float(np.median(m)), 5),
            "p90": round(float(np.quantile(m, 0.9)), 5), "max": round(float(m.max()), 5),
            "starts": int(m.size), "heldout_starts": int(h.size), "heldout_events": ev,
            "heldout_events_per_hour": round(ev / hours_h, 3),
            "target_events_per_hour": round(FALSE_ALARM_PER_S * 3600, 3)}
        print(f"L{L}: threshold {t:.4f} (noise median {np.median(m):.4f}, p90 "
              f"{np.quantile(m, 0.9):.4f}, max {m.max():.4f} over {m.size} starts); held-out "
              f"{ev} events in {hours_h:.2f} h = {ev / hours_h:.2f}/h (target "
              f"{FALSE_ALARM_PER_S * 3600:.1f}/h)")
    # F_cal: the same thresholds through the 48 kHz decimated STREAMING path, held-out seeds.
    from arq.phy import resample_rational
    stream = {str(L): 0 for L in LENGTHS}
    secs = 0.0
    all_c = [cands[4], cands[7], cands[6]]
    for i in range(max(1, int(round(args.heldout_hours * 6)))):    # 10-minute chunks
        x = np.random.default_rng(9000 + i).standard_normal(int(chunk_s * DETECTOR_FS)) * 0.05
        x48 = resample_rational(x, DETECTOR_FS, 48000.0)
        det = CrawlBurstDetector(all_c, 48000.0, acq, thresholds=thr)
        for j in range(0, x48.size, 4800):
            det.feed(x48[j:j + 4800])
        det.flush()
        for d in det.detections:
            if not d.provisional:
                stream[str(d.pattern_len)] += 1
        secs += chunk_s
    rec["noise"]["stream48k_heldout"] = {"hours": secs / 3600.0,
                                         "events": stream,
                                         "events_per_hour": {k: round(v / (secs / 3600.0), 3)
                                                             for k, v in stream.items()}}
    print(f"48 kHz streaming path, held-out {secs / 3600:.2f} h: events/h "
          f"{rec['noise']['stream48k_heldout']['events_per_hour']}")
    _save(OUT, rec)


def _thresholds() -> dict[int, float]:
    rec = _load(OUT)
    got = {int(k): v["threshold"] for k, v in rec.get("noise", {}).get("lengths", {}).items()}
    if len(got) < len(LENGTHS):
        raise SystemExit("run `noise` first: no calibrated thresholds in " + str(OUT))
    return got


# ---- kiwi: real band noise ------------------------------------------------ #
def _kiwi_audio(path: Path) -> tuple[np.ndarray, float]:
    """A kiwirecorder IQ capture -> 4 kHz real USB audio at the dial (the crawl passband), DC
    blocked as a sound card's AC coupling would (the Kiwi's DC spike sits at the dial)."""
    from scipy.signal import butter, sosfiltfilt

    from radio.sdr_rx import read_iq_wav, sdr_iq_to_audio
    iq, fs = read_iq_wav(path)
    a = sdr_iq_to_audio(iq, fs, DETECTOR_FS, tune_hz=0.0, usb=True)
    sos = butter(2, 60.0, "high", fs=DETECTOR_FS, output="sos")
    return sosfiltfilt(sos, a), fs


def _kiwi_jobs(root: Path, max_captures: int) -> list:
    import datetime as dt
    jobs = []
    for sess in sorted(root.iterdir()):
        man = sess / "manifest.json"
        if not man.is_file():
            continue
        try:
            m = json.loads(man.read_text())
        except (OSError, ValueError):
            continue
        blocks = [(dt.datetime.fromisoformat(b["utc_key_on"]), float(b["airtime_s"]))
                  for b in m.get("blocks", []) if b.get("utc_key_on")]
        for rx in m.get("receivers", []):
            d = Path(rx.get("dir", ""))
            d = d if d.is_absolute() else (root.parent.parent / d)
            if not d.is_dir():
                continue
            wavs = sorted(p for p in d.glob("*.wav") if p.stat().st_size > 1_000_000)
            if not wavs:
                continue
            jobs.append((str(wavs[0]), [(k.isoformat(), a) for k, a in blocks],
                         rx.get("label", d.name), sess.name))
    # Spread over sessions: every third capture until the cap.
    if len(jobs) > max_captures:
        step = max(1, len(jobs) // max_captures)
        jobs = jobs[::step][:max_captures]
    return jobs


def _kiwi_one(job):
    import datetime as dt
    path, blocks, label, sess = job
    from decode_sounding_session import GUARD_S, recording_start
    thr = _thresholds()
    _a, cands, acq = _link()
    try:
        a, fs_iq = _kiwi_audio(Path(path))
    except Exception as e:  # a corrupt capture is recorded, not hidden
        return {"path": path, "label": label, "session": sess, "error": f"{type(e).__name__}: {e}"}
    t0 = recording_start(path)
    keep = np.ones(a.size, dtype=bool)
    for k_iso, air in blocks:
        k0 = (dt.datetime.fromisoformat(k_iso) - t0).total_seconds() - GUARD_S
        k1 = k0 + air + 2 * GUARD_S
        lo, hi = max(0, int(k0 * DETECTOR_FS)), min(a.size, int(k1 * DETECTOR_FS))
        if hi > lo:
            keep[lo:hi] = False
    # Noise-only stretches of at least 60 s, scored separately so a masked block never sits in one.
    edges = np.flatnonzero(np.diff(np.concatenate([[0], keep.astype(int), [0]])))
    out = {"path": path, "label": label, "session": sess, "iq_fs": fs_iq,
           "capture_s": round(a.size / DETECTOR_FS, 1), "noise_s": 0.0,
           "events": {str(L): 0 for L in LENGTHS}, "max_metric": {str(L): 0.0 for L in LENGTHS},
           # per-start statistic histogram on the noise stretches (bins of HIST_STEP from 0 to
           # 1): what a real-band threshold is derived from
           "hist": {str(L): [0] * int(round(1.0 / HIST_STEP)) for L in LENGTHS},
           "rms_db": round(20 * np.log10(np.sqrt(np.mean(a[keep] ** 2)) + 1e-12), 1)
           if keep.any() else None}
    wps = acq.sps // acq.hop
    for lo, hi in zip(edges[0::2], edges[1::2]):
        if hi - lo < 60 * DETECTOR_FS:
            continue
        seg = a[lo:hi]
        out["noise_s"] += seg.size / DETECTOR_FS
        for L in LENGTHS:
            met, _ = offline_metrics(seg, acq, cands[RUNG_OF_LEN[L]].pattern)
            if met.size == 0:
                continue
            out["events"][str(L)] += _events(met >= thr[L], L * wps)
            out["max_metric"][str(L)] = max(out["max_metric"][str(L)], float(met.max()))
            h, _e = np.histogram(np.clip(met, 0.0, 1.0 - 1e-9), bins=int(round(1.0 / HIST_STEP)),
                                 range=(0.0, 1.0))
            out["hist"][str(L)] = [int(x + y) for x, y in zip(out["hist"][str(L)], h)]
    return out


#: Histogram resolution of the per-start statistic kept per capture (``kiwi``).
HIST_STEP = 0.001


def real_noise_thresholds(rows: list, starts_per_s: float,
                          false_alarm_per_s: float = FALSE_ALARM_PER_S) -> dict:
    """The per-length threshold giving ``false_alarm_per_s`` per-start crossings on the pooled
    real-band histograms (the T7 rule on real noise instead of white)."""
    out = {}
    p = false_alarm_per_s / starts_per_s
    for L in LENGTHS:
        h = np.sum([r["hist"][str(L)] for r in rows if "hist" in r], axis=0)
        n = h.sum()
        if n == 0:
            out[str(L)] = None
            continue
        tail = np.cumsum(h[::-1])[::-1] / n            # P(metric >= bin lower edge)
        idx = np.flatnonzero(tail <= p)
        out[str(L)] = round(float(idx[0] * HIST_STEP), 4) if idx.size else 1.0
    return out


def cmd_kiwi(args) -> None:
    import multiprocessing as mp
    root = Path(args.root)
    jobs = _kiwi_jobs(root, args.max_captures)
    print(f"{len(jobs)} captures from {root}")
    with mp.get_context("spawn").Pool(args.jobs, maxtasksperchild=4) as pool:
        rows = pool.map(_kiwi_one, jobs, chunksize=1)
    rec = _load(OUT)
    ok = [r for r in rows if "error" not in r]
    hours = sum(r["noise_s"] for r in ok) / 3600.0
    ev = {str(L): sum(r["events"][str(L)] for r in ok) for L in LENGTHS}
    _a, _c, acq = _link()
    real_thr = real_noise_thresholds(ok, DETECTOR_FS / acq.hop)
    rec["kiwi"] = {"captures": len(rows), "errors": [r for r in rows if "error" in r],
                   "noise_hours": round(hours, 3), "events": ev,
                   "events_per_hour": {k: (round(v / hours, 3) if hours else None)
                                       for k, v in ev.items()},
                   "white_thresholds": {str(k): v for k, v in _thresholds().items()},
                   "real_noise_thresholds": real_thr,
                   "rows": ok}
    _save(OUT, rec)
    print(f"real band noise: {hours:.2f} h over {len(ok)} captures; events/h "
          f"{rec['kiwi']['events_per_hour']} (white-noise target {FALSE_ALARM_PER_S * 3600:.1f}/h)")
    print(f"thresholds at the same per-start rate on REAL noise: {real_thr} "
          f"(white: {rec['kiwi']['white_thresholds']})")
    worst = sorted(ok, key=lambda r: -sum(r["events"].values()))[:8]
    for r in worst:
        print(f"  {r['session']}/{r['label']}: noise {r['noise_s']:.0f} s rms {r['rms_db']} dB "
              f"events {r['events']} max {r['max_metric']}")


# ---- qrn: synthetic impairments ----------------------------------------- #
def _qrn_audio(kind: str, seconds: float, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = int(seconds * DETECTOR_FS)
    x = 0.05 * rng.standard_normal(n)
    t = np.arange(n) / DETECTOR_FS
    if kind == "impulsive":
        # 5 impulses/s, +30 dB over the floor, ~2 ms each (lightning-like QRN).
        starts = rng.integers(0, n - 8, int(5 * seconds))
        for s in starts:
            x[s:s + 8] += 0.05 * 10 ** (30 / 20) * rng.standard_normal(8)
    elif kind == "carrier":
        x += 0.05 * 10 ** (20 / 20) * np.sqrt(2) * np.cos(2 * np.pi * 300.0 * t + 0.3)
    elif kind == "rtty":
        # 45.45 Bd FSK, 170 Hz shift, centred in the preamble band at 360 Hz, +10 dB, random bits.
        baud, shift = 45.45, 170.0
        bits = rng.integers(0, 2, int(seconds * baud) + 1)
        f = 360.0 + (bits[(t * baud).astype(int)] - 0.5) * shift
        phase = 2 * np.pi * np.cumsum(f) / DETECTOR_FS
        x += 0.05 * 10 ** (10 / 20) * np.sqrt(2) * np.cos(phase)
    return x


def cmd_qrn(args) -> None:
    thr = _thresholds()
    _a, cands, acq = _link()
    wps = acq.sps // acq.hop
    rec = _load(OUT)
    rec["qrn"] = {}
    for kind in ("impulsive", "carrier", "rtty"):
        ev = {str(L): 0 for L in LENGTHS}
        mx = {str(L): 0.0 for L in LENGTHS}
        secs = 0.0
        for i in range(int(args.hours * 6)):
            x = _qrn_audio(kind, 600.0, 7000 + i)
            secs += 600.0
            for L in LENGTHS:
                met, _ = offline_metrics(x, acq, cands[RUNG_OF_LEN[L]].pattern)
                ev[str(L)] += _events(met >= thr[L], L * wps)
                mx[str(L)] = max(mx[str(L)], float(met.max()))
        rec["qrn"][kind] = {"hours": secs / 3600, "events": ev,
                            "events_per_hour": {k: round(v / (secs / 3600), 3) for k, v in ev.items()},
                            "max_metric": mx}
        print(f"{kind:>10}: {secs / 3600:.1f} h, events/h {rec['qrn'][kind]['events_per_hour']} "
              f"max metric {mx}")
    _save(OUT, rec)


# ---- reach: P(detect) vs SNR through the 48 kHz path ----------------------- #
def _reach_one(job):
    L, snr, seed, thr = job
    from functools import partial

    from arq.frame import Frame, FrameType, quantize_doppler, quantize_snr
    from arq.link import AdaptiveLink
    from arq.phy import resample_rational
    from channel_sim.awgn import snr4k_noise_var
    from channel_sim.profiles import compose, dial_offset_hz, make_profile
    rung = RUNG_OF_LEN[L]
    cap_fs = 48000.0
    tx = AdaptiveLink(rungs=[3, rung], adaptive=True)
    report_db = {4: -12.0, 7: -9.0, 6: -18.0}[rung]
    tx.on_peer_report(report_db, tx.command_for(quantize_snr(report_db), quantize_doppler(0.1)))   # v9: the command
    assert tx.tx_rung == rung, (rung, tx.tx_rung)
    frames = [Frame(type=FrameType.DATA, session_id=42, seq=0, payload=b"\x5a",
                    end_of_turn=True)]
    audio, r = tx.transmit(frames, built_k=tx.tx_k)
    assert r == rung
    rl = tx.link(rung)
    lead = float(rl.ota.cfg.lead_silence_s)
    a48 = resample_rational(audio, float(rl.fs), cap_fs)
    rng = np.random.default_rng((L, int(round((snr + 100) * 10)), seed))
    fade = compose(make_profile("ccir_moderate", cap_fs, snr4k_db=None, seed=seed,
                                single_shot=True),
                   partial(dial_offset_hz, fs=cap_fs, offset_hz=CFO_HZ))
    faded = fade(a48)
    sigma = np.sqrt(snr4k_noise_var(float(np.mean(a48 ** 2)), snr, cap_fs, band="real"))
    pre_s = 6.0 + float(rng.uniform(0, 2.0))
    post_s = 6.0
    n = int((pre_s + post_s) * cap_fs) + faded.size
    win = sigma * rng.standard_normal(n)
    b0 = int(pre_s * cap_fs)
    win[b0:b0 + faded.size] += faded
    true_start = pre_s + lead                       # the preamble's first sample
    a, cands, acq = _link()
    det = CrawlBurstDetector([cands[4], cands[7], cands[6]], cap_fs, acq, thresholds=thr)
    dets = []
    for j in range(0, win.size, 4800):
        dets.extend(det.feed(win[j:j + 4800]))
    dets.extend(det.flush())
    final = [d for d in dets if not d.provisional and d.pattern_len == L]
    # the detection nearest the truth, and any that are not the burst
    hit = None
    for d in final:
        if hit is None or abs(d.start_s - true_start) < abs(hit.start_s - true_start):
            hit = d
    err = None if hit is None else float(hit.start_s - true_start)
    # detection = a final detection of this length within +-1 s of the true start
    detected = hit is not None and abs(err) <= 1.0
    other_len = [d for d in dets if not d.provisional and d.pattern_len != L
                 and abs(d.start_s - true_start) <= 1.0]
    spurious = [d for d in final if hit is not None and d is not hit]
    # P(decode) on the same audio, whole window, the rung's own receiver. `transmit` stamped the
    # frame (rate_idx, the SNR/ack fields), so the decoded bits are parsed back to a frame and
    # matched on type and payload, not compared to the unstamped frame's bits.
    x4 = resample_rational(win, cap_fs, float(rl.fs))
    results, info = rl.receive_burst(x4, 1)
    parsed = (Frame.from_bits(np.asarray(results[0].bits)[: rl.k])
              if results and results[0].bits is not None else None)
    decoded = isinstance(parsed, Frame) and parsed.type == frames[0].type \
        and parsed.payload == frames[0].payload
    prov = [d for d in dets if d.provisional and d.pattern_len == L and hit is not None
            and d.ident == hit.ident]
    return {"L": L, "rung": rung, "snr": snr, "seed": seed, "detected": bool(detected),
            "start_err_s": None if err is None else round(err, 3),
            "metric": None if hit is None else round(hit.metric, 4),
            "provisional_lead_s": (round(hit.start_s - prov[0].start_s, 3) if prov else None),
            "spurious": len(spurious), "shorter_len_hits": [d.pattern_len for d in other_len],
            "decoded": bool(decoded), "acq_metric": round(float(info.metric), 4)}


def cmd_reach(args) -> None:
    import multiprocessing as mp
    thr = _thresholds()
    jobs = []
    for L in LENGTHS:
        floor = FLOOR_DB[RUNG_OF_LEN[L]]
        for d in (-6.0, -4.0, -3.0, -2.0, 0.0, 3.0):
            jobs += [(L, floor + d, k, thr) for k in range(args.trials)]
    with mp.get_context("spawn").Pool(args.jobs, maxtasksperchild=16) as pool:
        rows = pool.map(_reach_one, jobs, chunksize=2)
    rec = _load(OUT)
    table = {}
    print(f"{'L':>4}{'rung':>5}{'SNR@4k':>8}{'n':>4}{'P(det)':>8}{'P(dec)':>8}{'err med':>9}"
          f"{'err p90':>9}{'|err|>0.5':>10}{'spur':>5}{'prov lead med':>14}")
    for L in LENGTHS:
        for snr in sorted({r["snr"] for r in rows if r["L"] == L}):
            g = [r for r in rows if r["L"] == L and r["snr"] == snr]
            det = [r for r in g if r["detected"]]
            errs = [abs(r["start_err_s"]) for r in det]
            leads = [r["provisional_lead_s"] for r in det if r["provisional_lead_s"] is not None]
            row = {"n": len(g), "p_detect": len(det) / len(g),
                   "p_decode": sum(r["decoded"] for r in g) / len(g),
                   "err_med_s": round(float(np.median(errs)), 3) if errs else None,
                   "err_p90_s": round(float(np.quantile(errs, 0.9)), 3) if errs else None,
                   "err_over_0p5": int(sum(e > 0.5 for e in errs)),
                   "spurious": int(sum(r["spurious"] for r in g)),
                   "prov_lead_med_s": round(float(np.median(leads)), 3) if leads else None}
            table.setdefault(str(L), {})[str(snr)] = row
            print(f"{L:>4}{RUNG_OF_LEN[L]:>5}{snr:>8.1f}{row['n']:>4}{row['p_detect']:>8.2f}"
                  f"{row['p_decode']:>8.2f}{str(row['err_med_s']):>9}{str(row['err_p90_s']):>9}"
                  f"{row['err_over_0p5']:>10}{row['spurious']:>5}{str(row['prov_lead_med_s']):>14}")
    rec["reach"] = {"channel": "ccir_moderate+8Hz", "capture_fs": 48000.0, "trials": args.trials,
                    "table": table, "rows": rows}
    _save(OUT, rec)


# ---- cpu -------------------------------------------------------------- #
def cmd_cpu(args) -> None:
    import time

    from arq.phy import resample_rational
    from arq.streaming_rx import StreamingReceiver
    from arq.turn import TurnConfig, TurnRole, TurnSession
    thr = _thresholds()
    a, cands, acq = _link()
    cfg = TurnConfig(frame_airtime_s=a.link(a.anchor).frame_airtime_s,
                     k_of_rate=lambda r: a.link(r).k, airtime_of_rate=a.rung_worst_frame_airtime_s)
    sess = TurnSession(TurnRole.RESPONDER, session_id=42, k=a.k, config=cfg)
    sess.start()
    rx = StreamingReceiver(a, sess)
    rng = np.random.default_rng(3)
    x = 0.05 * rng.standard_normal(int(4000 * 60.0))
    x48 = resample_rational(x, 4000.0, 48000.0)
    rec = _load(OUT)
    out = {}
    for label, cs in (("3 groups (L48+L192+L384)", [cands[4], cands[7], cands[6]]),
                      ("1 group (L192)", [cands[7]])):
        per = []
        for rep in range(args.repeats):
            det = CrawlBurstDetector(cs, 48000.0, acq, thresholds=thr)
            t0 = time.process_time()
            polls = 0
            for j in range(0, x48.size, 4800):
                det.feed(x48[j:j + 4800])
                polls += 1
            per.append((time.process_time() - t0) / polls)
        out[label] = {"ms_per_poll_median": round(1e3 * float(np.median(per)), 3),
                      "ms_per_poll_min": round(1e3 * min(per), 3),
                      "ms_per_poll_max": round(1e3 * max(per), 3)}
    coh = []
    w = x48[: int(0.5 * 48000)]
    for rep in range(args.repeats):
        t0 = time.process_time()
        for _ in range(50):
            rx.detect_cfar(w)
        coh.append((time.process_time() - t0) / 50)
    out["coherent detect_cfar"] = {"ms_per_pass_median": round(1e3 * float(np.median(coh)), 3),
                                   "ms_per_pass_min": round(1e3 * min(coh), 3),
                                   "ms_per_pass_max": round(1e3 * max(coh), 3)}
    ratio = out["3 groups (L48+L192+L384)"]["ms_per_poll_median"] / out["coherent detect_cfar"][
        "ms_per_pass_median"]
    out["ratio_3groups_over_coherent"] = round(ratio, 3)
    out["platform"] = sys.platform + " " + os.uname().machine
    rec["cpu"] = out
    _save(OUT, rec)
    for k, v in out.items():
        print(k, v)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=("noise", "kiwi", "qrn", "reach", "cpu"))
    ap.add_argument("--hours", type=float, default=4.0)
    ap.add_argument("--heldout-hours", type=float, default=1.0)
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--trials", type=int, default=24)
    ap.add_argument("--repeats", type=int, default=5)
    ap.add_argument("--max-captures", type=int, default=60)
    ap.add_argument("--root", default="/Users/user/Dev/fractor/results/active_sounding",
                    help="the main checkout's fan-out captures (read only)")
    args = ap.parse_args(argv)
    {"noise": cmd_noise, "kiwi": cmd_kiwi, "qrn": cmd_qrn, "reach": cmd_reach,
     "cpu": cmd_cpu}[args.what](args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
