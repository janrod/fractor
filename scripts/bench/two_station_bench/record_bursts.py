"""Megatest block J: record real receive-chain captures of MULTI-FRAME bursts near the anchor length.

Instrument, not protocol code (CLAUDE.md: instruments are ungated). It exists to give the "L6" envelope
burst-length estimator (docs/reference/prd_streaming_receive.md §8 item 3) the one thing it has never
seen: real near-anchor-length DATA bursts through a real SSB receive chain. The one-frame rung-3 anchor
burst is 1.3246 s as emitted; the nearest data bursts in the plan are rung 13 x 2 (+66.7 ms), rung 0 x 5
(-91.3 ms), rung 0 x 5 and rung 0 x 5 (+102.5 ms) -- sign = data minus anchor. `run_direction.py` keys one
frame per burst and the station's `--pinned` does not select a rung, so neither can produce them.

Each capture: `RungLink(rung).transmit_burst([bits_1..bits_n])` (n seeded independent random frames),
peak-normalised like run_direction / the station's --tx-peak, scaled by the drive step IN SOFTWARE (the
codec volume is never touched), keyed with `bench_rigs.keyed_capture` and saved as
    bj_r<rung>_n<n>_t<trial>[_d<step dB>]_rx.npy     receiving radio's capture, as keyed_capture returns it
    bj_..._bits.npy                                    n x k int8 payload
    bj_..._air.npy (AIRSPY=1)                          AirSpy control audio (IQ kept on a failed conversion
                                                       or KEEP_IQ=1)
    bj_....json                                        sidecar: geometry, levels, padding, rigs, times, commit
plus a live decode (T/2, TAPS equalizer taps -- the station default) so the drive sweep knows when to stop.

Env:
  TX, RX          rig names (bench_rigs.RIGS), required
  CASES           "rung x frames" list, default "3x1,0x5"
  N_TRIALS        captures per case per drive step, default 2
  PEAK            burst peak; default TX_PEAK_<RIG> then the megatest levels (ic7300 0.45, ftx1f 0.16)
  DRIVE_STEPS_DB  optional, e.g. "0,-3,-6,-9,-12,-15": software gain per step, outer loop; the sweep STOPS
                  after the first step at which no capture decodes all its frames (STOP_ON_FAIL=0 disables)
  SEED            payload seed, default 0
  TAPS            live-decode equalizer taps, default 12 (T/2)
  AIRSPY=1        AirSpy control recording per capture (~48 MB IQ at 768 kHz before conversion)
  OUTDIR          default ~/fractor-bench-data/<date>_blockj_<tx>2<rx>; existing capture names refuse
  DRY             1 (default): build + validate every burst, print lengths/gaps/airtime, touch NO hardware.
                  0: key.

Safety parity with run_direction: readiness (`run_direction.ready`: CAT, PTT down, codecs, power cap) before
anything keys; before EVERY key-down both rigs must read unkeyed and the TX power cap is asserted; after every
capture both rigs are verified unkeyed (fail closed, SystemExit on DANGER); PTT dropped on any exit.
"""
from __future__ import annotations
import datetime, json, os, subprocess, sys, time
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = next(str(p) for p in __import__("pathlib").Path(HERE).resolve().parents if (p / "pyproject.toml").exists())
sys.path.insert(0, REPO)
sys.path.insert(0, HERE)
from bench_rigs import Rig, keyed_capture, airspy_audio, FS   # noqa: E402
from run_direction import ready                                # noqa: E402
from arq.phy import RungLink, MAX_FRAME_AIRTIME_S              # noqa: E402

ANCHOR = (3, 1)
# The research table (prd_streaming_receive.md §8 item 3; q1_gaps.py in the archived d3research): emitted
# data-burst length minus the emitted anchor length, ms. DRY re-derives these from the modulator.
#
# RE-DERIVED 2026-09-21 for the 2400 -> 2000 Bd narrowing, from the modulator, at the same cases:
# anchor 1.3246 -> 1.5895 s and the gaps 66.7 -> 80.0, -91.3 -> -109.5, 102.5 -> 123.0 ms. Every
# one is 1.200x its old value, which is the baud ratio exactly, because a gap is a difference of
# whole-symbol burst lengths and nothing about the burst STRUCTURE moved. The original table was
# measured at 2400 Bd; these are the same measurement at the rate the modulator now runs.
RESEARCH_ANCHOR_S = 1.5895
RESEARCH_GAPS_MS = {(0, 5): 123.0}   # v4 rungs 1/2/7's entries left with their rungs (deleted at v5, 2026-10-21)
DEFAULT_PEAK = {"ic7300": 0.45, "ftx1f": 0.16}     # megatest_run.sh TX_PEAK_IC7300 / TX_PEAK_FTX1F
EMIT_THRESH = 1e-9                                   # "above a tiny threshold" on the un-scaled burst
PAD_S, PRE_S = 6.0, 1.8                              # keyed_capture's defaults, passed explicitly
PTT_SETTLE_S, PTT_HOLD_S = 0.25, 0.15                # hard-coded inside keyed_capture (recorded only)


def parse_cases(s: str) -> list[tuple[int, int]]:
    out = []
    for tok in s.split(","):
        r, n = tok.strip().lower().split("x")
        out.append((int(r), int(n)))
    return out


def parse_steps(s: str | None) -> list[float | None]:
    return [None] if not s else [float(x) for x in s.split(",")]


def tag(rung: int, n: int, trial: int, step: float | None) -> str:
    return f"bj_r{rung}_n{n}_t{trial}" + ("" if step is None else f"_d{step:g}")


def payload(rl: RungLink, rung: int, n: int, trial: int, seed: int) -> np.ndarray:
    # Independent of the drive step on purpose: across a sweep, level is the ONLY thing that changes.
    rng = np.random.default_rng([seed, rung, n, trial])
    return rng.integers(0, 2, (n, rl.k)).astype(np.int8)


def geometry(rl: RungLink, raw: np.ndarray, n: int) -> dict:
    """Emitted extent (first..last sample above EMIT_THRESH) against the burst-structure model:
    preamble + n x in-burst frame period + the RRC pulse-shaping tail (2*span*sps samples)."""
    nz = np.flatnonzero(np.abs(raw) > EMIT_THRESH)
    emit_n = int(nz[-1] + 1 - nz[0])
    shaping_n = int(rl.ota.pm._rrc.size - 1)
    model_s = rl.burst_airtime_s(n) + shaping_n / rl.fs
    sym_s = rl.ota.pm.sps / rl.fs
    return {"fs": float(rl.fs), "signal_samples": int(raw.size), "signal_s": raw.size / rl.fs,
            "emit_first_sample": int(nz[0]), "emit_last_sample": int(nz[-1]),
            "emitted_samples": emit_n, "emitted_s": emit_n / rl.fs,
            "model_s": model_s, "model_samples": model_s * rl.fs,
            "model_preamble_s": rl.burst_preamble_s, "model_frame_period_s": rl.burst_frame_period_s,
            "model_shaping_tail_s": shaping_n / rl.fs, "symbol_s": sym_s,
            "emit_minus_model_s": emit_n / rl.fs - model_s,
            "link_lead_silence_s": RungLink.LEAD_SILENCE_S, "link_tail_silence_s": RungLink.TAIL_SILENCE_S}


def build(rung: int, n: int, trial: int, step_i: int, step_db: float | None, peak: float, seed: int):
    """-> (bits n x k, keyed signal, geometry). Validates the case before anything can key it."""
    rl = RungLink(rung)
    if rl.is_robust:          # the burst-geometry model below is the coherent modem's (v8 robust trains are another tool's)
        raise SystemExit(f"rung {rung} ({rl.name}) is robust: this tool records coherent bursts only")
    if n < 1 or n > rl.max_burst_frames:
        raise SystemExit(f"rung {rung} ({rl.name}) carries 1..{rl.max_burst_frames} frames per key-down, asked {n}")
    bits = payload(rl, rung, n, trial, seed)
    raw = np.asarray(rl.transmit_burst(list(bits)), float)
    geo = geometry(rl, raw, n)
    # Compared in SAMPLES, not seconds. The tolerance is "one symbol per frame", and at
    # 2000 baud the measured discrepancy is EXACTLY one symbol (24 samples at 48 kHz) — a
    # threshold-crossing artefact, not drift — so the float form `abs(...) > n * symbol_s`
    # landed on its own boundary and decided it by rounding error. Integers decide it exactly.
    if abs(geo["emitted_samples"] - round(geo["model_samples"])) > n * rl.ota.pm.sps:
        raise SystemExit(f"r{rung}x{n}: emitted {geo['emitted_s']:.5f} s vs model {geo['model_s']:.5f} s, "
                         f"more than one symbol per frame apart -- the burst model has drifted")
    if geo["signal_s"] > MAX_FRAME_AIRTIME_S:
        raise SystemExit(f"r{rung}x{n}: {geo['signal_s']:.2f} s key-down exceeds the {MAX_FRAME_AIRTIME_S:.0f} s cap")
    gain = 1.0 if step_db is None else 10 ** (step_db / 20.0)
    if peak * gain > 1.0:
        raise SystemExit(f"peak {peak} x step {step_db} dB = {peak * gain:.3f} would clip the codec")
    sig = (raw / np.max(np.abs(raw)) * peak * gain).astype(np.float32)
    return bits, sig, geo


def decode_frames(rx_audio: np.ndarray, rung: int, bits: np.ndarray, taps: int) -> tuple[list[str], float]:
    """Live verdict per frame, station receiver (T/2, `taps`): "OK", "<k>e" or "nf"."""
    rl = RungLink(rung, frac_spaced=True, n_taps=taps)
    res, info = rl.receive_burst(np.asarray(rx_audio, float), len(bits), fs=FS)
    out = []
    for r, b in zip(res, bits):
        if r.bits is None:
            out.append("nf")
        else:
            ne = int(np.sum(np.asarray(r.bits, int) != np.asarray(b, int)))
            out.append("OK" if ne == 0 else f"{ne}e")
    snr = float("nan") if info is None else float(getattr(info, "snr4k_db", float("nan")))
    return out, snr


def code_ref() -> dict:
    def git(*a):
        try:
            return subprocess.run(["git", "-C", REPO, *a], capture_output=True, text=True, timeout=10).stdout.strip()
        except Exception:
            return ""
    return {"commit": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain", "--untracked-files=no"))}


def print_lengths(cases, peak):
    anchor_s = build(*ANCHOR, 0, 0, None, peak, 0)[2]["emitted_s"]
    print(f"  anchor r3x1 emitted {anchor_s:.5f} s (research {RESEARCH_ANCHOR_S} s, "
          f"diff {(anchor_s - RESEARCH_ANCHOR_S) * 1e3:+.2f} ms)")
    print(f"  {'case':>6} {'emitted s':>10} {'model s':>9} {'emit-model ms':>13} {'gap ms':>8} {'research':>9} {'key-down s':>10}")
    worst, disagree = 0.0, []
    for r, n in cases:
        g = build(r, n, 0, 0, None, peak, 0)[2]
        gap = (g["emitted_s"] - anchor_s) * 1e3
        ref = RESEARCH_GAPS_MS.get((r, n))
        if ref is not None and abs(gap - ref) > 0.1:
            disagree.append((r, n, gap, ref))
        worst = max(worst, g["signal_s"])
        print(f"  {f'r{r}x{n}':>6} {g['emitted_s']:>10.5f} {g['model_s']:>9.5f} {g['emit_minus_model_s'] * 1e3:>+13.3f} "
              f"{gap:>+8.2f} {'' if ref is None else f'{ref:+.1f}':>9} {g['signal_s']:>10.3f}")
    print(f"  longest key-down (incl. 0.3/0.1 s link silence) {worst:.3f} s, cap {MAX_FRAME_AIRTIME_S:.0f} s")
    for r, n, gap, ref in disagree:
        print(f"  DISAGREES with research table: r{r}x{n} gap {gap:+.2f} ms vs {ref:+.1f} ms")
    return anchor_s, disagree


def main(env=os.environ) -> int:
    txn, rxn = env["TX"], env["RX"]
    tx, rx = Rig(txn), Rig(rxn)             # name validation only: no CAT traffic in the constructor
    cases = parse_cases(env.get("CASES", "3x1,0x5"))
    trials = int(env.get("N_TRIALS", "2"))
    steps = parse_steps(env.get("DRIVE_STEPS_DB"))
    seed, taps = int(env.get("SEED", "0")), int(env.get("TAPS", "12"))
    pk = env.get("PEAK") or env.get(f"TX_PEAK_{txn.upper()}") or DEFAULT_PEAK.get(txn)
    if pk is None:
        raise SystemExit(f"no default peak for {txn}: set PEAK")
    peak = float(pk)
    dry = env.get("DRY", "1") != "0"
    use_air = env.get("AIRSPY", "0") == "1"
    stop_on_fail = env.get("STOP_ON_FAIL", "1") != "0"
    out = env.get("OUTDIR") or os.path.expanduser(
        f"~/fractor-bench-data/{datetime.date.today().isoformat()}_blockj_{txn}2{rxn}")

    plan = [(si, s, r, n, t) for si, s in enumerate(steps) for (r, n) in cases for t in range(trials)]
    print(f"=== block J  {txn} -> {rxn}  peak {peak}  cases {cases}  trials {trials}  steps {steps}  "
          f"{'DRY (no hardware)' if dry else 'LIVE'} ===")
    # Build EVERY burst first: a bad case must refuse before the first key-down, not halfway through.
    built = {}
    for si, s, r, n, t in plan:
        built[(si, r, n, t)] = build(r, n, t, si, s, peak, seed)
    _, disagree = print_lengths(cases, peak)
    airtime = sum(b[1].size / FS for b in built.values())
    wall = sum(b[1].size / FS + PAD_S for b in built.values())
    print(f"  {len(plan)} captures, {airtime:.1f} s total key-down audio, ~{wall / 60:.1f} min recording "
          f"(pad {PAD_S} s each; decode time extra){' -- sweep may stop early' if steps != [None] else ''}")
    names = [tag(r, n, t, s) for si, s, r, n, t in plan]
    clash = [nm for nm in names if os.path.exists(os.path.join(out, nm + "_rx.npy"))]
    if dry:
        if env.get("DRY_DECODE", "1") != "0":
            for r, n in cases:
                bits, sig, _ = build(r, n, 0, 0, steps[0], peak, seed)
                x = np.concatenate([np.zeros(int(PRE_S * FS)), sig, np.zeros(int(2 * FS))])
                v, snr = decode_frames(x, r, bits, taps)
                print(f"  clean decode r{r}x{n}: {' '.join(v)}")
                if any(c != "OK" for c in v):
                    raise SystemExit(f"r{r}x{n} does not decode clean -- fix before keying")
        if clash:
            print(f"  NOTE: {len(clash)} capture names already exist in {out}; a live run would refuse")
        print(f"  DRY: nothing keyed. OUTDIR would be {out}")
        return 1 if disagree else 0
    if clash:
        raise SystemExit(f"{len(clash)} captures already exist in {out} (e.g. {clash[0]}): refusing to overwrite")

    print("[1] readiness")
    if not ready(tx, rx):
        raise SystemExit("not ready -- fix the above before transmitting")
    os.makedirs(out, exist_ok=True)
    ref = code_ref()
    print(f"[2] recording -> {out}  (code {ref['commit'][:10]}{' +dirty' if ref['dirty'] else ''})")
    try:
        for si, s in enumerate(steps):
            step_ok = 0
            for (r, n) in cases:
                for t in range(trials):
                    bits, sig, geo = built[(si, r, n, t)]
                    nm = tag(r, n, t, s)
                    for rig, role in ((tx, "TX"), (rx, "RX")):
                        if rig.keyed():
                            raise SystemExit(f"{rig.name} ({role}) reads KEYED before {nm} -- refusing")
                    tx.assert_power_safe()
                    air_path = os.path.join(out, nm + "_air.iq") if use_air else None
                    t0 = datetime.datetime.now(datetime.timezone.utc).isoformat()
                    rx_a, cap = keyed_capture(tx, rx, sig, pad_s=PAD_S, pre_s=PRE_S, airspy_path=air_path)
                    t1 = datetime.datetime.now(datetime.timezone.utc).isoformat()
                    for rig in (tx, rx):
                        if not rig.unkey_verified():
                            raise SystemExit(f"DANGER: {rig.name} still keyed after {nm}")
                    np.save(os.path.join(out, nm + "_rx.npy"), rx_a)
                    np.save(os.path.join(out, nm + "_bits.npy"), bits)
                    air_npy, air_note = None, None
                    if use_air and cap and os.path.exists(cap):
                        try:
                            air_npy = os.path.join(out, nm + "_air.npy")
                            np.save(air_npy, airspy_audio(cap))
                            if env.get("KEEP_IQ", "0") != "1":
                                os.remove(cap); cap = None
                        except Exception as e:     # keep the IQ: the control is the evidence
                            air_npy, air_note = None, f"{type(e).__name__}: {e}"
                    verdicts, snr = decode_frames(rx_a, r, bits, taps)
                    all_ok = all(v == "OK" for v in verdicts)
                    step_ok += all_ok
                    side = {"rung": r, "n_frames": n, "trial": t, "drive_step_db": s, "peak": peak,
                            "keyed_peak": float(np.max(np.abs(sig))), "k": int(bits.shape[1]), "seed": seed,
                            "sample_rate": FS, "tx": tx.name, "rx": rx.name, **geo,
                            "capture": {"pre_s": PRE_S, "pad_s": PAD_S, "ptt_settle_s": PTT_SETTLE_S,
                                        "ptt_hold_s": PTT_HOLD_S, "rx_samples": int(np.size(rx_a)),
                                        "nominal_burst_onset_s": PRE_S + PTT_SETTLE_S + geo["emit_first_sample"] / FS},
                            "t_start_utc": t0, "t_end_utc": t1, "code": ref,
                            "airspy_iq": cap, "airspy_audio": air_npy, "airspy_error": air_note,
                            "decode": {"taps": taps, "frac_spaced": True, "frames": verdicts, "snr4k_db": snr}}
                    with open(os.path.join(out, nm + ".json"), "w") as f:
                        json.dump(side, f, indent=1)
                    print(f"  {nm:<24} {geo['emitted_s']:.4f} s  snr4k {snr:>5.1f}  {' '.join(verdicts)}", flush=True)
            if s is not None and stop_on_fail and step_ok == 0:
                print(f"[3] drive step {s:g} dB: no capture decoded every frame -- sweep stops here")
                break
    finally:
        for rig in (tx, rx):
            try:
                if rig.keyed():
                    rig.ptt(False)
            except Exception:
                pass
    print("  PTT down:", " ".join(f"{r.name}={'KEYED!' if r.keyed() else 'ok'}" for r in (tx, rx)), f"| {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
