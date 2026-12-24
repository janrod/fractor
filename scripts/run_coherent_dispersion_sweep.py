#!/usr/bin/env python3
"""Coherent rungs v4-4/3/10 through the station chain on dispersive channels (C-disp, 2026-10-09).

Why: on 2026-10-09 the 40 m path kept its power after 08:30 while rung v4-4 went 0/576, and the
extractor measured 1.4-2.1 ms rms delay spread with 1.9-4.6 Hz differential Doppler. This asks
which of the two is the wall, and whether more SNR helps (`docs/bench_results/
coherent_dispersion_sweep_2026-10-09.md`).

The chain is `run_surface_through_chain.py`'s, unchanged: RungLink.transmit_burst -> Watterson on
the analytic passband -> +8 Hz dial -> the frame at a random offset in a 3x window -> AWGN on the
keyed power -> RungLink.receive_burst (the shipped receiver). Channels (two equal-power taps):
  moderate      ccir_moderate (1 ms / 0.5 Hz): the control, must reproduce the chain surface
  good          ccir_good (0.5 ms / 0.1 Hz): the own regime of rungs 0-1 and 11
  s2ms_<d>Hz    2 ms apart, Gaussian Doppler spread d Hz (2-sigma) on both taps
  meas_ecoh     2.8 ms apart (rms 1.4 ms), 0.5 Hz spread, tap 1 shifted +4.6 Hz
  meas_kobe     4.2 ms apart (rms 2.1 ms), 0.5 Hz spread, tap 1 shifted +1.9 Hz
  SPLIT=1       delay-only (2.8/4.2/6 ms, no shift) vs shift-only (1-2 ms, +1.9/+4.6 Hz)
TAPS=12 overrides the equalizer span (the station's `--taps 12` opt-in); DDTAPS=N widens only the
decision-directed passes (R-eq prototype, `QAMTurboConfig.dd_n_taps`); DDPRE=K adds K precursor lags to
the DD span (`dd_pre_taps`); DDTHR=x zeroes DD taps below x of the largest (`dd_tap_threshold`). T2=1 runs the station's
T/2 receiver (`frac_spaced`); DDOFF=1 the receiver before the R-eq default; HW=N
the equalizer half-window; NTURBO / DDWIN the turbo passes and the DD half-window. RUNGS / SNRS / CHANS
(comma lists) narrow the sweep.

    BLOCKS=64 JOBS=10 python scripts/run_coherent_dispersion_sweep.py out.jsonl
"""
import os
for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[v] = "1"
import json, sys, time
from multiprocessing import Pool
import numpy as np
sys.path.insert(0, "scripts"); sys.path.insert(0, ".")

BLOCKS = int(os.environ.get("BLOCKS", "32"))
RUNGS = tuple(int(x) for x in os.environ.get("RUNGS", "11,3,10").split(","))
SNRS = (tuple(float(x) for x in os.environ["SNRS"].split(",")) if os.environ.get("SNRS")
        else (10.0, 30.0) if os.environ.get("SPLIT") else (5.0, 10.0, 20.0, 30.0))


def profiles():
    from channel_sim.watterson import ChannelProfile, WattersonTap
    from channel_sim.profiles import two_path_profile
    P = {"moderate": two_path_profile("ccir_moderate_copy", 1.0, 0.5),
         "good": two_path_profile("ccir_good_copy", 0.5, 0.1)}
    for d in (0.5, 1.0, 2.0, 3.0, 5.0):
        P[f"s2ms_{d:g}Hz"] = two_path_profile(f"s2ms_{d:g}", 2.0, d)
    def shifted(name, sep_ms, shift):
        return ChannelProfile(name=name, taps=(
            WattersonTap(delay_s=0.0, gain_db=0.0, doppler_spread_hz=0.5),
            WattersonTap(delay_s=sep_ms * 1e-3, gain_db=0.0, doppler_spread_hz=0.5,
                         doppler_shift_hz=shift)), description=name)
    P["meas_ecoh"] = shifted("meas_ecoh", 2.8, 4.6)
    P["meas_kobe"] = shifted("meas_kobe", 4.2, 1.9)
    if os.environ.get("SPLIT"):
        P = {"d2.8_noshift": shifted("d2.8", 2.8, 0.0), "d4.2_noshift": shifted("d4.2", 4.2, 0.0),
             "d1_shift4.6": shifted("d1s", 1.0, 4.6), "d2_shift4.6": shifted("d2s", 2.0, 4.6),
             "d2_shift1.9": shifted("d2s19", 2.0, 1.9), "d6_noshift": shifted("d6", 6.0, 0.0)}
    return P


def cell(args):
    rung, chan, snr = args
    import run_surface_through_chain as rst
    from channel_sim.profiles import _watterson_real, dial_offset_hz
    from channel_sim.awgn import add_snr4k_noise, tx_power
    from arq.phy import RungLink
    prof = profiles()[chan]
    kw = {"frac_spaced": True} if os.environ.get("T2") else {}   # the station's default receiver
    link = RungLink(rung, n_taps=int(os.environ["TAPS"]), **kw) if os.environ.get("TAPS") else RungLink(rung, **kw)
    if os.environ.get("DDOFF"):             # the receiver before the R-eq default (2026-10-10)
        from dataclasses import replace as _rep
        link.ota.turbo.cfg = _rep(link.ota.turbo.cfg, dd_n_taps=None, dd_pre_taps=0,
                                  dd_tap_threshold=0.0)
    if os.environ.get("NTURBO") or os.environ.get("DDWIN"):   # turbo passes / DD window (R-eq)
        from dataclasses import replace as _rep
        c = link.ota.turbo.cfg
        link.ota.turbo.cfg = _rep(c, n_turbo=int(os.environ.get("NTURBO") or c.n_turbo),
                                  dd_window=int(os.environ.get("DDWIN") or c.dd_window))
    if os.environ.get("HW"):                # equalizer half-window override (R-eq, 16-QAM residual)
        from dataclasses import replace as _rep
        link.ota.turbo.cfg = _rep(link.ota.turbo.cfg, half_window=int(os.environ["HW"]))
    if os.environ.get("DDTAPS"):            # R-eq prototype: widen the decision-directed span
        from dataclasses import replace as _rep
        link.ota.turbo.cfg = _rep(link.ota.turbo.cfg, dd_n_taps=int(os.environ["DDTAPS"]),
                                  dd_pre_taps=int(os.environ.get("DDPRE", "0")),
                                  dd_tap_threshold=float(os.environ.get("DDTHR", "0")))
    fs = float(link.fs)
    ok = 0
    t0 = time.process_time()
    for b in range(BLOCKS):
        seed = rst._seed(snr, b) + 7919 * rung
        rng = np.random.default_rng(seed)
        bits = rng.integers(0, 2, link.k)
        tx = link.transmit_burst([bits])
        p_tx = tx_power(tx)
        faded = _watterson_real(prof, tx, fs, seed)
        faded = dial_offset_hz(lambda x: x, fs, offset_hz=rst.CFO_HZ)(faded)
        win_n = int(round(rst.WINDOW_X * tx.size))
        lo = int(rst.GUARD_S * fs)
        hi = max(lo + 1, win_n - faded.size - lo)
        off = int(rng.integers(lo, hi))
        window = np.zeros(win_n)
        window[off:off + faded.size] = faded
        noisy, _ = add_snr4k_noise(window, p_tx, float(snr), fs, rng=rng)
        ok += rst._decode_ok(link, noisy.astype(np.float32), bits)
    return {"rung": rung, "channel": chan, "snr": snr, "ok": ok, "n": BLOCKS,
            "cpu_s": round(time.process_time() - t0, 1)}


if __name__ == "__main__":
    out = sys.argv[1]
    chans = os.environ.get("CHANS")
    cells = [(r, c, s) for c in profiles() if not chans or c in chans.split(",")
             for r in RUNGS for s in SNRS]
    with Pool(int(os.environ.get("JOBS", "10")), maxtasksperchild=1) as pool, open(out, "w") as f:
        for res in pool.imap_unordered(cell, cells):
            f.write(json.dumps(res) + "\n"); f.flush()
            print(res, flush=True)
