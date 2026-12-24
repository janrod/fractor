"""One command per direction: stage the level, then measure the ladder. For the full 3-radio matrix.

Today's lesson, expensively learned: a direction measured at the wrong level measures the receiver's
overload, not its channel — that is what produced (and then retracted) the "FTX filters smear over
5-6 symbols" finding. So every direction gets staged before it is characterised:

  1. readiness   — CAT reachable, PTT down, both codecs present, power within cap
  2. level sweep — the hardest rung at descending burst peaks, watching the OOB detector
                   (in-burst 3300-3900 Hz minus the same band in the keyed gap: ~0 dB clean)
  3. pick        — the HIGHEST peak whose OOB is still clean (most SNR while out of overload)
  4. confirm     — all rungs at that peak, symbol-spaced vs T/2, with the 41/161-tap fit gain

Env: TX, RX (required, e.g. TX=ftx1f RX=tx500), RUNGS (default 2,1,0), PEAKS, N_LEVEL (default 1),
N_CONFIRM (default 4), OOB_MAX (default 6.0), SEED, OUTDIR. Fail-closed PTT; every capture saved.
"""
import os, sys, json, time
import numpy as np
sys.path.insert(0, ".")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bench_rigs import Rig, keyed_capture, airspy_audio
from arq.phy import RungLink
import sinr_tools as T
from qam_eq_sweep import decode          # shared decoder: (label, frac, n_taps) -> result
from qam_level_sweep import levels       # shared level/OOB measurement

PEAKS = [float(p) for p in os.environ.get("PEAKS", "0.45,0.32,0.22,0.16,0.11").split(",")]
RUNGS = [int(r) for r in os.environ.get("RUNGS", "0").split(",")]
N_LEVEL = int(os.environ.get("N_LEVEL", "1"))
N_CONFIRM = int(os.environ.get("N_CONFIRM", "4"))
OOB_MAX = float(os.environ.get("OOB_MAX", "6.0"))
SNR_MIN = float(os.environ.get("SNR_MIN", "3.0"))   # below this, with no decode, suspect NO signal
RXPK_MIN = float(os.environ.get("RXPK_MIN", "0.05"))  # ...but only if the received level is this low
# AIRSPY=1 adds an INDEPENDENT SDR decode of every confirmation burst. It is what makes a failure
# diagnostic rather than ambiguous: a rung that fails at the receiving radio but decodes on the
# AirSpy indicts that radio's receive chain, while failing on both indicts the transmit chain or the
# waveform itself. Costs ~61 MB per burst at 768 kHz.
USE_AIR = os.environ.get("AIRSPY", "0") == "1"
SEED = int(os.environ.get("SEED", "0"))
CONFIGS = [("n6", False, 6), ("n12", False, 12), ("T2n6", True, 6), ("T2n12", True, 12)]


def ready(tx, rx):
    ok = True
    for r, role in ((tx, "TX"), (rx, "RX")):
        if r.q("f") == "rej":
            print(f"  {r.name} ({role}): CAT unreachable — powered off or cable out"); ok = False; continue
        if r.keyed():
            print(f"  {r.name} ({role}): KEYED — refusing to start"); ok = False
        try:
            r.codec()
        except SystemExit as e:
            print(f"  {r.name} ({role}): {e}"); ok = False
        print(f"  {r.name} ({role}): {r.q('f')} Hz, {r.q('m')}, PTT {r.q('t')}"
              + (f", {r.power_w():.1f} W" if r.power_w() is not None else ""))
    try:
        tx.assert_power_safe()
    except SystemExit as e:
        print(f"  {e}"); ok = False
    return ok


def burst(idx, peak, seed):
    rl = RungLink(idx)
    bits = np.random.default_rng(seed).integers(0, 2, rl.k).tolist()
    b = np.asarray(rl.transmit_burst([bits]), np.float32)
    return bits, b / np.max(np.abs(b)) * peak


if __name__ == "__main__":
    tx, rx = Rig(os.environ["TX"]), Rig(os.environ["RX"])
    pair = f"{tx.name}_to_{rx.name}"
    # Durable by default (see the note in two_station_exchange.py): every capture this saves is
    # a radio in a particular state at a particular level, and cannot be regenerated later.
    OUT = os.environ.get(
        "OUTDIR", os.path.expanduser(f"~/fractor-bench-data/dir_{pair}"))
    os.makedirs(OUT, exist_ok=True)
    print(f"=== {tx.name} -> {rx.name} ===\n[1] readiness")
    if not ready(tx, rx):
        sys.exit("not ready — fix the above before transmitting")

    # Stage on the MOST ROBUST rung in the set, not the fastest. Staging on the fastest was backwards:
    # it is the rung most likely to fail for legitimate reasons, so a level that is perfectly good for
    # the ladder reads as "nothing works". On 2026-09-13 that aborted a full-ladder sweep -- rung 0
    # (16QAM r3/4) failed at ~0 dB snr4k, which is simply what that rung does at that SNR, while RXpk
    # 0.34-0.37 and OOB -12..-17 dB showed a clean, present signal. STAGE_RUNG overrides.
    hard = int(os.environ.get("STAGE_RUNG", max(RUNGS)))
    print(f"\n[2] level sweep on rung {hard} (the hardest), peaks {PEAKS}")
    print(f"    {'peak':>5} {'RXpk':>6} {'OOB dB':>7} {'snr4k':>6}  n6 / T2n6")
    lv = []
    for peak in PEAKS:
        oobs, snrs, res, pks = [], [], [], []
        for t in range(N_LEVEL):
            bits, sig = burst(hard, peak, SEED + 1000 + t)
            rx_a, _ = keyed_capture(tx, rx, sig)
            np.save(os.path.join(OUT, f"lvl_p{peak:.2f}_t{t}_rx.npy"), rx_a)
            pk, rms, oob = levels(rx_a)
            a, snr = decode(rx_a, hard, bits, None, False)
            b, _ = decode(rx_a, hard, bits, None, True)   # None = shipped config, the --t2 path
            oobs.append(oob); snrs.append(float(snr)); res.append((a, b)); pks.append(float(pk))
            print(f"    {peak:>5.2f} {pk:>6.3f} {oob:>7.1f} {snr:>6.1f}  {a:>4} / {b:>4}", flush=True)
        lv.append({"peak": peak, "oob": float(np.median(oobs)), "snr": float(np.median(snrs)),
                   "rxpk": float(np.median(pks)), "res": res})

    # SIGNAL-PRESENCE GUARD. OOB is a DISTORTION detector: with no signal at all it compares noise
    # against noise and reads a clean ~0 dB, so the picker below would cheerfully choose a level at
    # which nothing decodes. Not hypothetical -- on 2026-09-13 ic7300 -> tx500 read OOB -1.1 dB at
    # EVERY peak while snr4k was negative and RXpk sat pinned at 0.044, and this harness went on to
    # take twelve confirmation captures of pure noise and print an authoritative 0/4 table. A
    # measurement that cannot tell "the rung failed" from "the transmitter was off" must refuse.
    # The guard must separate "the transmitter is off" from "this rung legitimately fails here", and
    # snr4k alone cannot: it read ~0 dB on a clean present signal (RXpk 0.37, OOB -15 dB) that simply
    # could not carry 16QAM r3/4. RXpk is the discriminator -- a silent transmitter leaves the
    # receiver at its own noise floor, which is far below the level a real burst produces.
    best_snr = max(c["snr"] for c in lv)
    best_pk = max(c.get("rxpk", 0.0) for c in lv)
    decoded = any(r == "OK" for c in lv for pair in c["res"] for r in pair)
    if not decoded and best_snr < SNR_MIN and best_pk < RXPK_MIN:
        sys.exit(f"\nNO SIGNAL: best snr4k {best_snr:.1f} dB across every peak, and not one decode.\n"
                 f"{rx.name} is hearing noise, so there is no operating point to choose and the\n"
                 f"confirmation stage would measure nothing at all. Run tx_presence.py on\n"
                 f"{tx.name} -> {rx.name} to separate 'not modulating' from 'mis-levelled' first.")

    clean = [c for c in lv if c["oob"] <= OOB_MAX]
    chosen = (max(clean, key=lambda c: c["peak"]) if clean else min(lv, key=lambda c: c["oob"]))["peak"]
    why = (f"highest peak with OOB <= {OOB_MAX} dB" if clean else
           f"no peak reached OOB <= {OOB_MAX} dB — using the cleanest ({min(c['oob'] for c in lv):.1f} dB)")
    print(f"\n[3] chosen peak {chosen:.2f}  ({why})")

    print(f"\n[4] confirmation at peak {chosen:.2f}, rungs {RUNGS}, N={N_CONFIRM}"
          + ("  (+ AirSpy control decode)" if USE_AIR else ""))
    print(f"    {'rung':>4} {'t':>2} {'snr4k':>6} {'LS41':>6} {'LS161':>6} {'gain':>6}  "
          + "  ".join(f"{c[0]:>6}" for c in CONFIGS)
          + (f" {'AirSpy':>7}" if USE_AIR else ""))
    log, tally = [], {}
    for idx in RUNGS:
        for t in range(N_CONFIRM):
            bits, sig = burst(idx, chosen, SEED + 31 * t + idx)
            tag = f"conf_r{idx}_t{t}"
            air_path = os.path.join(OUT, tag + "_air.iq") if USE_AIR else None
            rx_a, cap = keyed_capture(tx, rx, sig, airspy_path=air_path)
            air_res = ""
            if USE_AIR and cap and os.path.exists(cap):
                try:
                    air_a = airspy_audio(cap)
                    np.save(os.path.join(OUT, tag + "_air.npy"), air_a)
                    ar, _ = decode(air_a, idx, bits, None, False)
                    air_res = ar
                    tally.setdefault((idx, "AirSpy"), []).append(ar == "OK")
                    if ar == "OK":
                        os.remove(cap)      # decoded clean: the 40 MB IQ has served its purpose
                    else:
                        # A decode that RUNS but does not clear ("363e", "nf") is precisely what the
                        # control exists to capture -- this leg decodes with the SHIPPED n6 config,
                        # and n6 is what fails on a dispersive transmit chain. Keep the IQ so the
                        # transmission can be re-decoded offline at other tap counts. Only a clean
                        # decode earns deletion.
                        print(f"      AirSpy did not clear ({ar}); IQ KEPT: {cap}", flush=True)
                except Exception as e:
                    air_res = "err"
                    # KEEP the IQ when the control decode fails. This leg exists precisely to make a
                    # failure diagnostic; deleting it in a `finally` destroyed the control evidence
                    # for an entire direction on 2026-09-13, when the decode threw on every burst.
                    print(f"      AirSpy decode failed: {type(e).__name__}: {e}\n"
                          f"      IQ KEPT for offline decode: {cap}", flush=True)
            np.save(os.path.join(OUT, tag + "_rx.npy"), rx_a)
            np.save(os.path.join(OUT, tag + "_bits.npy"), np.asarray(bits, np.int8))
            ref = np.asarray(RungLink(idx).transmit_burst([bits]), float)
            ref = ref / np.abs(ref).max() * chosen
            # Both fits at nblocks=1 so the 41 -> 161 gain is span alone. qam_eq_sweep left the
            # 41-tap fit at the nblocks=6 default, which gives the short fit six independent
            # blocks to track time variation with -- a confound, and why these absolute ls41
            # numbers do not line up with the ones already in README section 3.
            q41 = T.ls_sinr(rx_a, ref, ntaps=41, nblocks=1)
            q161 = T.ls_sinr(rx_a, ref, ntaps=161, nblocks=1)
            cells, snr = [], float("nan")
            row = {"rung": idx, "trial": t, "peak": chosen,
                   "ls41": round(float(q41["sinr4k_db"]), 1), "ls161": round(float(q161["sinr4k_db"]), 1)}
            for lab, frac, nt in CONFIGS:
                # nt=None means the shipping turbo_config (6 taps) reached through RungLink --
                # the exact path `--t2` flies. Passing 6 explicitly rebuilds an equivalent OTALink
                # by hand instead, which is no longer the shipped code path.
                r, s = decode(rx_a, idx, bits, (None if nt == 6 else nt), frac)
                cells.append(f"{r:>6}"); snr = s; row[lab] = r
                tally.setdefault((idx, lab), []).append(r == "OK")
            row["snr4k"] = round(float(snr), 1); log.append(row)
            g = row["ls161"] - row["ls41"]
            if USE_AIR:
                row["airspy"] = air_res
            print(f"    {idx:>4} {t:>2} {snr:>6.1f} {row['ls41']:>6.1f} {row['ls161']:>6.1f} {g:>+6.2f}  "
                  + "  ".join(cells)
                  + (f" {air_res:>7}" if USE_AIR else ""), flush=True)
            json.dump({"pair": pair, "chosen_peak": chosen, "level": lv, "confirm": log},
                      open(os.path.join(OUT, "direction_log.json"), "w"), indent=1)

    print(f"\n=== {tx.name} -> {rx.name}: peak {chosen:.2f} ===")
    for idx in RUNGS:
        line = "  ".join(f"{lab} {sum(tally[(idx, lab)])}/{len(tally[(idx, lab)])}"
                         for lab, _, _ in CONFIGS)
        if USE_AIR and (idx, "AirSpy") in tally:
            a = tally[(idx, "AirSpy")]
            line += f"  |  AirSpy {sum(a)}/{len(a)}"
        print(f"  rung {idx}: " + line)
    gains = [r["ls161"] - r["ls41"] for r in log]
    # Do NOT read this as dispersion. 161 taps carry 4x the free parameters of 41 and fit the
    # noise better through any chain, so the figure moves with operating SNR, and measured across
    # the 2026-09-12 sweep it does not separate the directions at all -- it is LARGER on the one
    # that works. tx500 -> ftx1f: +0.37 dB at snr4k 23.2, symbol-spaced rung 0 0/4. ftx1f -> tx500:
    # +2.83 dB at snr4k 15.6, symbol-spaced 48/48 bit-exact. Over-reading an absolute figure here
    # is how the "FTX smears a symbol over 5-6 symbols" claim was reached, and later retracted.
    print(f"  41->161 tap gain: mean {np.mean(gains):+.2f} dB "
          f"(SNR-confounded; does not track symbol-spaced failure -- see the comment above)")
    for r in (tx, rx):
        if r.keyed():
            r.ptt(False)
    print("  PTT down:", " ".join(f"{r.name}={'KEYED!' if r.keyed() else 'ok'}" for r in (tx, rx)),
          f"| {OUT}")
