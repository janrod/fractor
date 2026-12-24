"""ROC for the CFAR acquisition gate — the merge gate of prd_acquisition_gate.md §6.

Measures, on the deployed anchor waveform (turbo BPSK r1/2, the rung every session opens
on and the shared coherent preamble's home):

1. noise-only false-alarm rate vs k, per window duration (AWGN at the 4 kHz convention);
2. the same with static-crash impulses (the review-F5 leg);
3. detection rate vs k for a frame at SNR@4k from +12 down past collapse — the collapse
   point is the preamble geometry's detection floor and goes to RESULTS;
4. steady-carrier interferer behaviour (documents the busy-channel false-alarm cost);
5. CPU: gated vs ungated silent window, and the detect pass alone.

Trials are deliberately many (the threshold reads a max-statistic's tail — review F4);
run time is dominated by the matched filter, not the (gated) decoder.

The recommendation window is derived at the **−8 dB@4k design point** (review 2026-08-29):
the CI margin test (prd_acquisition_gate.md §6.5) and the 113/113 field regression (§7)
both pin −8 dB as the deepest protected leg, so the k window's upper edge is the −8 dB
signal minimum, not the −6 dB one the earlier code used. The lower edge (AWGN noise max)
varies with window length, so the verdict emits a k window PER duration. No final k is
hand-picked here — the orchestrator reconciles the shipped constant after the CFAR fix.
"""

from __future__ import annotations

import os

os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")

import argparse
import json
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from arq.frame import Frame, FrameType
from arq.link import AdaptiveLink
from channel_sim.awgn import snr4k_noise_var, tx_power


def cfar_ratio(ol, audio) -> float:
    _res, info = ol.receive_burst(audio, 1, gate_k=None)
    return float(info.metric / max(info.metric_median, 1e-12))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--noise-trials", type=int, default=400)
    ap.add_argument("--signal-trials", type=int, default=120)
    ap.add_argument("--durations", nargs="*", type=float, default=[2.0, 4.0, 8.0, 14.0])
    ap.add_argument("--snrs", nargs="*", type=float,
                    default=[12, 0, -4, -5, -6, -7, -8, -9, -10, -11, -12])
    ap.add_argument("--out", default="results/acq_gate_roc.json")
    args = ap.parse_args()

    link = AdaptiveLink()
    ol = link.link(link.anchor)
    fs = link.fs
    out = {"anchor": link.anchor, "durations": args.durations,
           # The noise here is REAL audio at link.fs, so the 4 kHz label converts
           # with (fs/2)/4000 (channel_sim.awgn.snr4k_noise_var, band="real").
           # The pre-P1 line used a 4000/2400 symbol-rate factor on 48 kHz audio
           # and ran 3.34 dB HOTTER than its label -- i.e. the signal leg was
           # easier than stated (review 2026-09-05 R3, item 1.2). The signal
           # power is the ACTIVE (keyed) power: the anchor burst is 23.2%
           # silence, worth a further 1.15 dB.
           "snr_convention": "transmit_power", "signal_power_basis": "active",
           "legs": {}}

    # ---- leg 1+2: noise (AWGN, and AWGN + impulses) ----------------------- #
    for leg, impulses in (("noise_awgn", False), ("noise_impulsive", True)):
        rows = {}
        for secs in args.durations:
            ratios = np.empty(args.noise_trials)
            for i in range(args.noise_trials):
                rng = np.random.default_rng(1_000_000 * int(secs) + i)
                n = rng.standard_normal(int(secs * fs)) * 0.01
                if impulses:
                    for _ in range(rng.integers(1, 4)):
                        at = rng.integers(0, n.size - 2400)
                        width = int(rng.uniform(0.010, 0.050) * fs)
                        amp = rng.uniform(3, 20)
                        n[at:at + width] += amp * 0.01 * rng.standard_normal(width)
                ratios[i] = cfar_ratio(ol, n)
            rows[secs] = {"q50": float(np.median(ratios)), "q99": float(np.quantile(ratios, .99)),
                          "max": float(ratios.max())}
            print(f"[{leg}] {secs:4.0f}s: med {rows[secs]['q50']:6.2f}  "
                  f"q99 {rows[secs]['q99']:6.2f}  max {rows[secs]['max']:6.2f}", flush=True)
        out["legs"][leg] = rows

    # ---- leg 3: frame-in-window detection ---------------------------------- #
    f = Frame(type=FrameType.KEEPALIVE, session_id=7, seq=0, payload=b"")
    audio, _ = link.transmit([f])
    sig_p = tx_power(audio)   # ACTIVE power: the keying silence must not dilute it
    det = {}
    for snr in args.snrs:
        sd = float(np.sqrt(snr4k_noise_var(sig_p, snr, link.fs, band="real")))
        ratios = np.empty(args.signal_trials)
        for i in range(args.signal_trials):
            rng = np.random.default_rng(7_000_000 + 1000 * int(snr * 10) + i)
            pad = (rng.standard_normal(int(1.0 * fs)) * sd,
                   rng.standard_normal(int(1.0 * fs)) * sd)
            y = np.concatenate([pad[0], audio + rng.standard_normal(audio.size) * sd, pad[1]])
            ratios[i] = cfar_ratio(ol, y)
        det[snr] = {"min": float(ratios.min()), "q01": float(np.quantile(ratios, .01)),
                    "q50": float(np.median(ratios))}
        print(f"[signal] {snr:+5.1f} dB: min {det[snr]['min']:8.2f}  "
              f"q01 {det[snr]['q01']:8.2f}  med {det[snr]['q50']:8.2f}", flush=True)
    out["legs"]["signal"] = det

    # ---- leg 4: steady carrier (only + under a CONNECT) --------------------- #
    rows = []
    for i in range(60):
        rng = np.random.default_rng(9_000_000 + i)
        t = np.arange(int(4.0 * fs))
        tone = 0.02 * np.sin(2 * np.pi * rng.uniform(300, 2800) * t / fs)
        n = rng.standard_normal(t.size) * 0.01
        rows.append(cfar_ratio(ol, tone + n))
    out["legs"]["carrier"] = {"q50": float(np.median(rows)), "max": float(np.max(rows))}
    print(f"[carrier] med {out['legs']['carrier']['q50']:.2f}  "
          f"max {out['legs']['carrier']['max']:.2f}", flush=True)

    # 4b: a CONNECT *under* a carrier, through the shipped escalation ladder (gate-armed
    # receive_burst path, so tone subtraction runs). This is the case the first carrier
    # leg missed and the field would have hit on any birdie-occupied channel.
    sig_rms = float(np.sqrt(sig_p))
    rows = {}
    for cs_db in (-10, 0, 6, 10, 20):
        det = 0
        for i in range(40):
            rng = np.random.default_rng(9_500_000 + 1000 * cs_db + i)
            pad = rng.standard_normal(int(1.0 * fs)) * 0.01
            y = np.concatenate([pad, audio + rng.standard_normal(audio.size) * 0.01, pad])
            amp = sig_rms * np.sqrt(2) * 10 ** (cs_db / 20)
            y = y + amp * np.sin(2 * np.pi * rng.uniform(400, 2600) * np.arange(y.size) / fs)
            _res, info = ol.receive_burst(y, 1, gate_k=30.0)
            det += not info.gated
        rows[cs_db] = det / 40
        print(f"[carrier+signal] C/S {cs_db:+3d} dB: {det}/40 detected", flush=True)
    out["legs"]["carrier_plus_signal"] = rows

    # ---- leg 5: CPU --------------------------------------------------------- #
    n = np.random.default_rng(0).standard_normal(int(8.0 * fs)) * 0.01
    gl = AdaptiveLink(acq_gate_k=30.0)
    gl._reported_snr = 12.7          # mid-ladder rx rung: the field's silent-window shape
    for name, lk in (("ungated", AdaptiveLink()), ("gated", gl)):
        lk._reported_snr = 12.7
        t0 = time.process_time()
        lk.receive(n, 9, idle=True)      # the window gate is IDLE-only by design
        dt = time.process_time() - t0
        out["legs"].setdefault("cpu", {})[name] = dt
        print(f"[cpu] 8 s silent window, 9 slots, {name}: {dt:.3f} s", flush=True)
    t0 = time.process_time()
    ol.ota._detect(n)
    out["legs"]["cpu"]["detect_only"] = time.process_time() - t0
    print(f"[cpu] detect pass alone: {out['legs']['cpu']['detect_only']:.3f} s", flush=True)

    # ---- verdict ------------------------------------------------------------ #
    # k is bounded by AWGN false alarms only: the impulsive leg's exploded ratios are
    # the designed FAIL-OPEN behaviour (impulse windows pass the gate and cost CPU, not
    # correctness), so they must not inflate the k window's lower edge. Post the
    # 2026-08-29 CFAR fix the impulsive leg no longer saturates (median over surviving
    # cells) — but the k window is still derived from AWGN alone, by policy above.
    #
    # DESIGN POINT = −8 dB@4k, NOT −6 (review 2026-08-29, ROC task): the CI margin test
    # (prd_acquisition_gate.md §6.5) and the 113/113 field regression (§7) both pin −8 dB
    # as the deepest protected leg. Deriving k from the −6 dB minimum (the previous code)
    # left the recommendation above the −8 dB signal minimum, so it would gate 1 %+ of
    # genuine −8 dB bursts. The lower edge (noise max) varies with window duration, so we
    # emit a k window PER window length; the upper edge is the −8 dB signal minimum (the
    # deepest burst any k must still admit). Both legs are reported for transparency. We
    # deliberately do NOT hand-pick a final k here — the orchestrator re-runs the sweep
    # after the CFAR fix and reconciles the shipped constant (link.py comment,
    # prd_acquisition_gate.md) against these windows.
    def _sig(snr: float) -> dict:
        legs = out["legs"]["signal"]
        return legs.get(snr, legs.get(int(snr), legs.get(float(snr), {})))

    noise_by_dur = {secs: r["max"] for secs, r in out["legs"]["noise_awgn"].items()}
    noise_max = max(noise_by_dur.values())
    sig_min_8 = _sig(-8).get("min")
    sig_min_6 = _sig(-6).get("min")
    out["design_point_db"] = -8
    out["noise_max"] = noise_max
    out["signal_min_at_-8"] = sig_min_8
    out["signal_min_at_-6"] = sig_min_6

    if sig_min_8 is None:
        print("\n[verdict] design leg −8 dB not in --snrs; cannot derive a k window "
              "(pass --snrs including -8).")
        out["k_windows_by_duration"] = {}
        os.makedirs(os.path.dirname(args.out), exist_ok=True)
        json.dump(out, open(args.out, "w"), indent=1)
        print(f"-> {args.out}")
        return 1

    # Per-window-length k window: [noise-max at that duration, −8 dB signal minimum].
    # A duration passes when its own noise ceiling clears the design floor by >1.2×.
    k_windows = {}
    print(f"\nk windows per window length (lo = AWGN noise max at that duration; "
          f"hi = −8 dB signal min {sig_min_8:.1f}):")
    for secs in sorted(noise_by_dur):
        lo = noise_by_dur[secs]
        passed = sig_min_8 > lo * 1.2
        k_windows[secs] = {"lo": lo, "hi": sig_min_8, "pass": bool(passed),
                           "k_geom": float(np.sqrt(lo * sig_min_8))}
        print(f"  {float(secs):5.1f}s: [{lo:6.2f}, {sig_min_8:6.2f}]  "
              f"k_geom {k_windows[secs]['k_geom']:6.2f}  "
              f"-> {'PASS' if passed else 'FAIL'}")
    out["k_windows_by_duration"] = k_windows

    # Overall feasibility: the widest (worst) noise ceiling across durations must still
    # clear the −8 dB design floor. This is the binding window the orchestrator reads.
    ok = sig_min_8 > noise_max * 1.2
    out["k_window"] = [noise_max, sig_min_8]      # binding window, all durations
    out["margin_ok_at_-8"] = bool(ok)
    print(f"\nbinding k window (all durations): [{noise_max:.1f}, {sig_min_8:.1f}]  "
          f"-> {'PASS' if ok else 'FAIL'} (>1.2x separation at −8 dB). A FAIL here means "
          f"the −8 dB window is thin/window-length-dependent (the review's finding), not a "
          f"broken run — the orchestrator picks k within the window and reconciles.")
    # Report where the OLD −6 dB rule would have landed, so the shift is auditable.
    if sig_min_6 is not None:
        old_k6 = float(np.sqrt(noise_max * sig_min_6))
        out["k_recommended_old_rule_at_-6"] = old_k6
        if old_k6 > sig_min_8:
            print(f"[audit] the superseded −6 dB rule would have recommended "
                  f"k≈{old_k6:.1f} — ABOVE the −8 dB min {sig_min_8:.1f}, i.e. it would "
                  f"gate genuine −8 dB bursts (the defect this task fixes).")
        else:
            print(f"[audit] superseded −6 dB rule -> k≈{old_k6:.1f}; below the −8 dB min "
                  f"{sig_min_8:.1f} in this run (full-artifact numbers put it above).")
    print("[note] no final k is hand-picked here; the orchestrator reconciles the "
          "shipped constant against the windows above after the CFAR fix.")

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    json.dump(out, open(args.out, "w"), indent=1)
    print(f"-> {args.out}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
