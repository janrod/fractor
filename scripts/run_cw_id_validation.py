#!/usr/bin/env python3
"""Validate the CW-ID control's verdicts on real captures — old rule vs the local-null rule.

The question: can `decode_cw_id` say NOT HEARD and be believed? Ground truth on a sky
session is one-sided — a receiver that decoded a data frame bit-exact heard us, a receiver
that decoded nothing may or may not have — so this harness uses three instruments:

1. **Positives (real).** Every (session, receiver) with >= 1 bit-exact data frame in its
   `decodes.json` heard this transmitter. A "not heard" there is a miss.
2. **Negatives (real, by construction).** (a) Leave-one-bin-out: at every real ID time, each
   off-tone bin in turn plays the ID bin and is judged against the other off-tone bins — our
   ID was not in that bin, so "heard" is a false alarm. (b) Off-time: the on-tone bin at fake
   key-on times in stretches where the manifest shows nothing keyed.
3. **Sensitivity (real noise, synthetic ID).** The ID's own waveform (`radio.station_id.render_cw`,
   analytic so it lands at +tone only) injected into off-time stretches of every capture at a
   known tone SNR per 100 Hz; detection rate vs SNR says what "not heard" rules out. Steady
   tone — no fading on the injected ID, so it is an upper bound on real-path sensitivity.

Falsifiers, fixed before the run (see `docs/bench_results/cw_id_local_null_2026-09-27.md`):
  F1 false alarm: the new rule's "heard" rate on (2a) and (2b) must be <= 1%.
  F2 positives: the new rule must not call "not heard" on more decoded receivers than the old.
  F3 timing: every new-rule "heard" ID lies within ±TIMING_TOL_S and a receiver's heard IDs
     agree on the offset to <= 0.3 s.
  F4 sensitivity: the SNR detected >= 90% must be reported; if "not heard" fires at >= 10%
     at a tone SNR the data rungs would need, "not heard" does not rule out a data decode.

Reads captures only; writes nothing into `results/`. Evidence class `real-HF` (+ synthetic ID
injection for F4).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np
from scipy import signal

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))
sys.path.insert(0, str(_REPO / "scripts"))

import decode_cw_id as d  # noqa: E402
from radio.station_id import render_cw, _elements  # noqa: E402

INJECT_SNR_DB = (-16.0, -13.0, -10.0, -8.0, -6.0, -4.0, -2.0, 0.0, 3.0)


def old_rule(iq, fs, t0, sid, keyed):
    """`decode_cw_id.detect_ids` as it stood at 2a2cb90 (covariance, unkeyed-stretch null)."""
    tmpl = d._template(sid["text"], float(sid["wpm"]))
    env_all = d._envelope(iq, fs, float(sid["tone_hz"]))
    rows = []
    for k in sid.get("keyed", []):
        off = d._utc(k["utc_key_on"]) - t0
        a = int((off - d.SEARCH_S) * d.ENV_FS)
        b = int((off + d.SEARCH_S) * d.ENV_FS) + tmpl.size
        if a < 0 or b > env_all.size:
            rows.append({"position": k["position"], "heard": False, "z": float("nan")})
            continue
        env = env_all[a:b]
        t = (tmpl - tmpl.mean()) / tmpl.std()
        corr = np.correlate(env - env.mean(), t, mode="valid") / tmpl.size
        lag = int(np.argmax(corr))
        seg = env[lag:lag + tmpl.size]
        p_on, p_off = seg[tmpl > 0].mean(), seg[tmpl == 0].mean()
        snr = 10 * np.log10(max(p_on - p_off, 1e-30) / p_off)
        quiet = np.ones(env_all.size, bool)
        for k_on, k_off in keyed:
            q0 = max(0, int((d._utc(k_on) - t0 - 1.0) * d.ENV_FS))
            q1 = min(env_all.size, int((d._utc(k_off) - t0 + 1.0) * d.ENV_FS))
            quiet[q0:q1] = False
        quiet[max(0, a - tmpl.size):b + tmpl.size] = False
        null_env = env_all[quiet]
        z = float("nan")
        if null_env.size > 3 * tmpl.size:
            nc = np.correlate(null_env - null_env.mean(), t, mode="valid") / tmpl.size
            z = (corr[lag] - nc.mean()) / (nc.std() + 1e-30)
        rows.append({"position": k["position"], "z": float(z), "snr_db": float(snr),
                     "heard": bool(z > 5 and snr > 0)})
    return rows


def loo_false_alarms(scan: dict) -> tuple[int, int]:
    """Each null bin as a pseudo-ID against the rest: (#heard, #trials)."""
    nm = scan["r_null"]
    hits = 0
    for j in range(nm.shape[0]):
        rest = np.delete(nm, j, axis=0)
        jj = d.judge(nm[j], rest)
        hits += d.verdict(jj["z"], jj["r"]) == "heard"
    return hits, nm.shape[0]


def quiet_times(t0, dur_iq, keyed, id_s, search_s=None, guard=1.0, step=3.0):
    """Fake key-on times (UTC) whose searched span (``±search_s``) touches nothing keyed."""
    search_s = d.TIMING_TOL_S if search_s is None else search_s
    spans = [(d._utc(a) - t0 - guard, d._utc(b) - t0 + guard) for a, b in keyed]
    out = []
    t = search_s + 0.5
    while t + id_s + search_s + 0.5 < dur_iq:
        lo, hi = t - search_s - 0.3, t + id_s + search_s + 0.3
        if all(hi < a or lo > b for a, b in spans):
            out.append(t0 + t)
        t += step
    return out


def _one(wav, sid, iq, fs, key_on, keyed):
    """The full per-ID rule (window, nulls, floors, timing check) at an arbitrary key-on."""
    fake = dict(sid, keyed=[{"position": "fake", "utc_key_on": _iso(key_on)}])
    return d.detect(wav, fake, (iq, fs), keyed=keyed)["ids"][0]


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()


def inject(iq, fs, t0, key_on, sid, snr_db, rng):
    """Add the ID (analytic, at +tone) at ``key_on`` with tone power ``snr_db`` over the
    noise power in the ID's own ~100 Hz filter, measured on this stretch before injection."""
    cw = render_cw(sid["text"], fs, float(sid["tone_hz"]), float(sid["wpm"]))
    cw = signal.hilbert(cw)                               # one-sided: +tone only
    a = int(round((key_on - t0) * fs))
    seg = iq[a: a + cw.size]
    noise_100 = float(np.mean(d._envelope(seg, fs, float(sid["tone_hz"]))))
    amp = np.sqrt(noise_100 * 10 ** (snr_db / 10))       # |A|^2 = tone power
    phase = np.exp(2j * np.pi * rng.random())
    out = iq.copy()
    out[a: a + cw.size] += amp * phase * cw
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", default=str(_REPO / "results" / "active_sounding"))
    ap.add_argument("--glob", default="20260927T*")
    ap.add_argument("--out", default=None, help="JSON of every row (default: none)")
    ap.add_argument("--inject-per-capture", type=int, default=3)
    ap.add_argument("--bin-hz", type=float, default=d.BIN_HZ,
                    help="STFT bin width to evaluate (default: the shipped constant)")
    args = ap.parse_args(argv)
    d.BIN_HZ = args.bin_hz
    rng = np.random.default_rng(20260927)

    recs, fa_loo, fa_loo_joint, fa_off, inj = [], [0, 0], [0, 0], [0, 0], {}
    fa_off_old, fa_off_hits = [0, 0], []
    for s in sorted(Path(args.root).glob(args.glob)):
        mp = s / "manifest.json"
        if not mp.exists():
            continue
        m = json.loads(mp.read_text())
        sid = m.get("station_id")
        if not sid or not (s / "decodes.json").exists():
            continue
        dec = json.loads((s / "decodes.json").read_text())
        frames = {r["receiver"]: sum(len(b.get("frames_decoded") or []) for b in r["blocks"])
                  for r in dec["receivers"]}
        keyed = [(b["utc_key_on"], b["utc_key_off"]) for b in m["blocks"]
                 if b.get("utc_key_on") and b.get("utc_key_off")]
        keyed += [(k["utc_key_on"], k["utc_key_off"]) for k in sid["keyed"]]
        id_s = sum(k for _o, k in _elements(sid["text"])) * 1.2 / float(sid["wpm"])
        for rx in sorted(p for p in s.iterdir() if p.is_dir()):
            wavs = sorted(rx.glob("*_iq.wav"), key=lambda p: p.stat().st_size)
            if not wavs or wavs[-1].stat().st_size < 10_000:
                continue
            iq, fs = d._read_iq(wavs[-1])
            t0 = d._t0(wavs[-1])
            old = old_rule(iq, fs, t0, sid, keyed)
            new = d.detect(wavs[-1], sid, (iq, fs), keyed=keyed)
            # negatives (2a): leave-one-bin-out, per ID and joint
            scans = []
            for k in sid["keyed"]:
                sc = d.scan_id(iq, fs, t0, d._utc(k["utc_key_on"]), sid["text"],
                               float(sid["wpm"]), float(sid["tone_hz"]))
                if sc is not None:
                    h, n = loo_false_alarms(sc)
                    fa_loo[0] += h; fa_loo[1] += n
                    scans.append(sc)
            if len(scans) >= 2:
                n = min(x["r_on"].size for x in scans)
                nb = min(x["r_null"].shape[0] for x in scans)
                rj = np.mean([x["r_null"][:nb, :n] for x in scans], axis=0)
                h, nn = loo_false_alarms({"r_null": rj})
                fa_loo_joint[0] += h; fa_loo_joint[1] += nn
            # negatives (2b) + injection: off-time stretches of the on-tone bin
            qts = quiet_times(t0, iq.size / fs, keyed, id_s)
            for qt in qts:
                c = _one(wavs[-1], sid, iq, fs, qt, keyed)
                if c["status"] != "measured":
                    continue
                if c["verdict"] == "heard":
                    fa_off[0] += 1
                    fa_off_hits.append((s.name[:16], rx.name, round(qt - t0, 1),
                                        c["z"], c["r"]))
                fa_off[1] += 1
            # the old rule at its own (±SEARCH_S) quiet times, for the old-vs-new comparison
            for qt in quiet_times(t0, iq.size / fs, keyed, id_s, search_s=d.SEARCH_S + 0.5):
                fake = dict(sid, keyed=[{"position": "fake",
                                         "utc_key_on": _iso(qt)}])
                o = old_rule(iq, fs, t0, fake, keyed)[0]
                fa_off_old[0] += o["heard"]; fa_off_old[1] += 1
            pick = rng.permutation(len(qts))[: args.inject_per_capture] if qts else []
            for i in pick:
                qt = qts[int(i)]
                for snr in INJECT_SNR_DB:
                    iq2 = inject(iq, fs, t0, qt, sid, snr, rng)
                    c = _one(wavs[-1], sid, iq2, fs, qt, keyed)
                    if c["status"] != "measured":
                        continue
                    v = c["verdict"]
                    inj.setdefault(snr, {"heard": 0, "indeterminate": 0, "not heard": 0})[v] += 1
            rec = {"session": s.name, "receiver": rx.name, "frames": frames.get(rx.name, 0),
                   "old_ids": [(o["position"], round(o["z"], 1), o["heard"]) for o in old],
                   "old_heard": any(o["heard"] for o in old),
                   "new_ids": [(c["position"], c.get("r"), c.get("z"), c.get("offset_s"),
                                c["verdict"]) for c in new["ids"]],
                   "new_receiver": new["receiver"]}
            recs.append(rec)
            print(f"{s.name[:16]} {rx.name:<18} frames {rec['frames']:>2}  old "
                  f"{'HEARD' if rec['old_heard'] else '-':<5}  new "
                  f"{new['receiver']['verdict']:<13} z {new['receiver']['z']:>6}  ids "
                  + "  ".join(f"{p}:{v}(z {z}, {o:+.2f}s)" if o is not None else f"{p}:{v}"
                              for p, _r, z, o, v in rec["new_ids"]), flush=True)

    # --- confusion matrices, receiver level ---
    pos = [r for r in recs if r["frames"] > 0]
    unk = [r for r in recs if r["frames"] == 0]
    print("\nReceiver-session level (ground truth: >= 1 data frame decoded => heard us)")
    print(f"  decoded receivers: {len(pos)}   no-decode receivers: {len(unk)}")
    for name, key in (("old", lambda r: "heard" if r["old_heard"] else "not heard"),
                      ("new", lambda r: r["new_receiver"]["verdict"])):
        for lab, grp in (("decoded", pos), ("no decode", unk)):
            c = {"heard": 0, "indeterminate": 0, "not heard": 0, "not covered": 0}
            for r in grp:
                c[key(r)] += 1
            print(f"  {name:<3} | {lab:<9} | heard {c['heard']:>3}  indeterminate "
                  f"{c['indeterminate']:>3}  not heard {c['not heard']:>3}  not covered {c['not covered']:>3}")
    # per ID, among decoded receivers
    print("\nPer ID at decoded receivers (an ID can legitimately fade; receiver level is the test)")
    for name, idx in (("old", "old_ids"), ("new", "new_ids")):
        c = {}
        for r in pos:
            for t in r[idx]:
                v = ("heard" if t[2] else "not heard") if name == "old" else t[4]
                c[v] = c.get(v, 0) + 1
        print(f"  {name}: {c}")
    # F3 timing
    bad = []
    for r in recs:
        offs = [o for _p, _r, _z, o, v in r["new_ids"] if v == "heard"]
        if any(abs(o) > d.TIMING_TOL_S for o in offs) or (len(offs) >= 2 and max(offs) - min(offs) > 0.3):
            bad.append((r["session"], r["receiver"], offs))
    print(f"\nF1 false alarm, leave-one-bin-out per ID: {fa_loo[0]}/{fa_loo[1]} "
          f"= {fa_loo[0] / max(fa_loo[1], 1):.4f}")
    print(f"F1 false alarm, leave-one-bin-out joint:  {fa_loo_joint[0]}/{fa_loo_joint[1]} "
          f"= {fa_loo_joint[0] / max(fa_loo_joint[1], 1):.4f}")
    print(f"F1 false alarm, on-tone off-time:          {fa_off[0]}/{fa_off[1]} "
          f"= {fa_off[0] / max(fa_off[1], 1):.4f}")
    print(f"   (old rule, same test at its own ±{d.SEARCH_S:.0f} s search: {fa_off_old[0]}/"
          f"{fa_off_old[1]} = {fa_off_old[0] / max(fa_off_old[1], 1):.4f})")
    print(f"   new-rule off-time hits: {fa_off_hits or 'none'}")
    print(f"F3 timing violations among heard IDs: {bad or 'none'}")
    print("F4 injection (steady tone, real noise), verdict counts by tone SNR dB/100 Hz:")
    for snr in sorted(inj):
        c = inj[snr]; n = sum(c.values())
        print(f"  {snr:+6.1f}  heard {c['heard'] / n:5.2f}  indeterminate "
              f"{c['indeterminate'] / n:5.2f}  not heard {c['not heard'] / n:5.2f}  (n={n})")
    if args.out:
        Path(args.out).write_text(json.dumps({"receivers": recs, "fa_loo": fa_loo,
                                              "fa_loo_joint": fa_loo_joint, "fa_off": fa_off,
                                              "fa_off_old": fa_off_old, "fa_off_hits": fa_off_hits,
                                              "injection": {str(k): v for k, v in inj.items()}},
                                             indent=1, default=float))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
