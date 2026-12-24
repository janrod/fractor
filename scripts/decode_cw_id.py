"""Decode our own CW station ID in each KiwiSDR capture — a per-receiver control.

Every sounding session keys "DE <CALL>" in CW (A8 ID half, `radio/station_id.py`) at a known
tone (1500 Hz audio -> +1500 Hz in the dial-centred IQ), speed and UTC time (manifest
`station_id.keyed[*].utc_key_on`). That makes it the ideal control for a fan-out: it tells
whether a receiver heard THIS transmitter at all, independently of whether any data rung
decoded, so a failed block can be sorted into "path too weak / receiver broken" vs "the rung
failed". It is narrowband (~100 Hz), so it survives well below most data rungs.

**The detection statistic (local null, 2026-09-27).** The first version correlated the tone
envelope's *covariance* with the keying pattern and judged it against the same statistic at
lags far away in the capture. That was trustworthy only when it said HEARD: covariance scales
with power, so any strong signal anywhere in the capture (another station, our own data if a
key-down leaked into the null) inflated the null's spread and read a +10.6 dB/100 Hz ID as z 3;
and a capture keyed end-to-end had no unkeyed stretch at all, so the null was empty (z nan).

Now:
  * the statistic is the **Pearson correlation** ``r`` of the tone envelope with the keying
    template — scale-free, so a loud neighbour elsewhere in the capture cannot move it;
  * the **null is off-tone at the same time**: the identical statistic, searched over the
    identical lags, in every other 100 Hz bin of the same capture (``|f - tone| >= 400 Hz``).
    Same receiver, same AGC, same minute, and it always exists. ``z`` is the ID's ``r``
    against that null's median and MAD (robust to one off-tone bin carrying someone's CW);
  * the **timing sanity check**: the search is restricted to ``±TIMING_TOL_S`` of the
    manifest's key-on (the capture's start is known only to the second from its filename;
    measured offsets of clearly heard IDs span −0.66…+0.58 s), and at the receiver level all
    of a capture's IDs must peak at ONE common offset, because they share one recording clock.
    The receiver verdict averages the IDs' ``r`` at a common offset and is judged against the
    off-tone null averaged the same way. A window alone is not enough — a strong tone keyed 2-3 s
    from the manifest time still reaches r ~0.25 inside it through the template's sidelobes — so
    an ID whose best peak within ``±WIDE_S`` lies outside the window (our own other key-downs
    excluded) is marked ``mistimed`` and cannot be ``heard``;
  * two floors: the null's MAD is floored at ``NULL_MAD_FLOOR`` and ``heard`` needs
    ``r >= R_MIN_HEARD``. A broadband burst dominating every bin at once collapses the
    off-tone null (MAD 0.003 measured) and would otherwise turn an ordinary r into z 37.

Three verdicts, not two: ``heard`` (``z >= Z_HEARD`` and ``r >= R_MIN_HEARD``, not mistimed),
``not heard`` (``z < Z_NOT_HEARD``) and ``indeterminate`` between; the receiver verdict is
``not covered`` when no ID fell inside the capture. "Not heard" is a claim with a sensitivity
behind it: injected into real 2026-09-27 captures, a steady ID at 0 dB/100 Hz tone SNR reads
"not heard" 5% of the time and at +3 dB 2%, while at −6 dB it reads "not heard" 91%. So "not
heard" rules out an ID at or above ~0 dB/100 Hz and says nothing about one well below it
(`scripts/run_cw_id_validation.py`, `docs/bench_results/cw_id_local_null_2026-09-27.md`).

A Morse read of the envelope at the best lag is printed for a human; it is not part of the
verdict.

Evidence class `real-HF` when run on a sky session.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from scipy import signal

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from radio.sdr_rx import read_iq_wav  # noqa: E402
from radio.station_id import _elements  # noqa: E402

#: Search half-width of the old covariance rule (kept for `_envelope`/`_morse_read` callers).
SEARCH_S = 6.0
ENV_FS = 200.0                     # envelope rate: 5 ms resolution, dot = 60 ms at 20 WPM

#: The ID must peak within this many seconds of the manifest's key-on. The capture start is
#: known only to the second (filename stamp); heard IDs on 2026-09-27 fell in −0.66…+0.58 s.
TIMING_TOL_S = 1.0
#: At the receiver level, the IDs of one capture must agree on the offset to within this.
#: The joint statistic enforces it by construction (one common lag).
#: The timing sanity check looks this far either side for a stronger peak outside the window.
WIDE_S = 4.0
#: ...and calls the ID mistimed if that peak beats the in-window one by this much in r.
MISTIMED_MARGIN = 0.05
BIN_HZ = 100.0                     # STFT bin: the ID's own ~100 Hz occupied bandwidth
#: Off-tone bins closer than this to the ID tone are excluded from the null (Hann leakage).
NULL_GUARD_HZ = 400.0
#: Off-tone bins are drawn from |f| <= this fraction of the IQ rate (skip filter edges).
NULL_BAND_FRAC = 0.42
#: Verdict thresholds on the robust z against the off-tone null. Calibrated in
#: `scripts/run_cw_id_validation.py` (leave-one-bin-out false-alarm rate and injection).
#: Floor on the null's MAD. On every clean capture of 2026-09-27 the off-tone null's MAD was
#: 0.011-0.042; a broadband burst that dominates every bin at once collapses it (0.003 measured,
#: taiwan 08:04, nothing keyed) and turns an unremarkable r into z 37. A null that tight is not
#: independent noise, so it is not allowed to be tighter than noise.
NULL_MAD_FLOOR = 0.010
#: And an absolute floor on r itself: the off-tone null's median on clean captures is
#: 0.078-0.109 with MAD <= 0.042, so an r below this is inside noise whatever the null says.
R_MIN_HEARD = 0.15
Z_HEARD = 6.0
Z_NOT_HEARD = 3.0

MORSE = {".-": "A", "-...": "B", "-.-.": "C", "-..": "D", ".": "E", "..-.": "F", "--.": "G",
         "....": "H", "..": "I", ".---": "J", "-.-": "K", ".-..": "L", "--": "M", "-.": "N",
         "---": "O", ".--.": "P", "--.-": "Q", ".-.": "R", "...": "S", "-": "T", "..-": "U",
         "...-": "V", ".--": "W", "-..-": "X", "-.--": "Y", "--..": "Z", ".----": "1",
         "..---": "2", "...--": "3", "....-": "4", ".....": "5", "-....": "6", "--...": "7",
         "---..": "8", "----.": "9", "-----": "0"}


def _read_iq(path: Path) -> tuple[np.ndarray, float]:
    # NOT scipy.io.wavfile: KiwiSDR IQ files carry non-standard chunks and scipy reads only
    # the first 512 samples of them (0.04 s of a 152 s capture), silently.
    iq, fs = read_iq_wav(str(path))
    return np.asarray(iq), float(fs)


def _t0(path: Path) -> float:
    stamp = path.name.split("_")[0]                      # 20260927T012326Z
    return datetime.strptime(stamp, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).timestamp()


def _utc(s: str) -> float:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def _envelope(iq: np.ndarray, fs: float, tone_hz: float) -> np.ndarray:
    n = np.arange(iq.size)
    bb = iq * np.exp(-2j * np.pi * tone_hz * n / fs)
    sos = signal.butter(4, 50.0, fs=fs, output="sos")        # ~100 Hz two-sided, the ID's OBW
    y = signal.sosfiltfilt(sos, bb)
    p = np.abs(y) ** 2
    step = int(round(fs / ENV_FS))
    return p[: p.size // step * step].reshape(-1, step).mean(axis=1)


def _template(text: str, wpm: float, rate: float = ENV_FS) -> np.ndarray:
    unit = 1.2 / wpm
    parts = [np.full(int(round(k * unit * rate)), 1.0 if on else 0.0)
             for on, k in _elements(text)]
    return np.concatenate(parts)


def _morse_read(env: np.ndarray, wpm: float) -> str:
    unit = int(round(1.2 / wpm * ENV_FS))
    lo, hi = np.percentile(env, 20), np.percentile(env, 95)
    on = env > (lo + hi) / 2
    runs, cur, n = [], on[0], 0
    for v in on:
        if v == cur:
            n += 1
        else:
            runs.append((cur, n)); cur, n = v, 1
    runs.append((cur, n))
    out, sym = [], ""
    for v, k in runs:
        u = k / unit
        if v:
            sym += "." if u < 2 else "-"
        elif u >= 2:
            out.append(MORSE.get(sym, "?") if sym else "")
            sym = ""
            if u >= 5:
                out.append(" ")
    if sym:
        out.append(MORSE.get(sym, "?"))
    return "".join(out).strip()


def power_grid(iq: np.ndarray, fs: float) -> tuple[np.ndarray, np.ndarray, float]:
    """Per-bin power envelopes of a complex IQ slice: ``(freqs_hz, P[bin, t], env_rate)``.

    A Hann STFT with ``BIN_HZ`` bins and a half-bin hop, so every bin is a ~100 Hz
    filter sampled at ~``ENV_FS`` — the same filter the ID tone gets, for every candidate
    null frequency at once.
    """
    nper = max(int(round(fs / BIN_HZ)), 8)
    hop = max(int(round(fs / ENV_FS)), 1)
    f, _t, z = signal.stft(iq, fs=fs, window="hann", nperseg=nper, noverlap=nper - hop,
                           return_onesided=False, boundary=None, padded=False)
    return np.fft.fftshift(f), np.fft.fftshift(np.abs(z) ** 2, axes=0), fs / hop


def pearson_scan(env: np.ndarray, tmpl: np.ndarray) -> np.ndarray:
    """Pearson r of ``env[l : l + len(tmpl)]`` with ``tmpl`` for every valid lag ``l``.

    Scale-free, which is the point: a loud signal elsewhere cannot move it, and a steady
    carrier in the bin reads r ~ 0 rather than a large covariance.
    """
    L = tmpl.size
    t = (tmpl - tmpl.mean()) / tmpl.std()
    num = np.correlate(env, t, mode="valid") / L
    c = np.cumsum(np.r_[0.0, env])
    c2 = np.cumsum(np.r_[0.0, env ** 2])
    mu = (c[L:] - c[:-L]) / L
    var = (c2[L:] - c2[:-L]) / L - mu ** 2
    return num / np.sqrt(np.maximum(var, 1e-300))


def _robust_z(x: float, null: np.ndarray) -> tuple[float, float, float]:
    med = float(np.median(null))
    mad = float(1.4826 * np.median(np.abs(null - med)))
    return (x - med) / max(mad, NULL_MAD_FLOOR), med, mad


def verdict(z: float, r: float) -> str:
    """heard / not heard / indeterminate from the robust z and the raw r (see the constants)."""
    if not np.isfinite(z):
        return "indeterminate"
    if z >= Z_HEARD:
        return "heard" if r >= R_MIN_HEARD else "indeterminate"
    if z < Z_NOT_HEARD:
        return "not heard"
    return "indeterminate"


def scan_id(iq: np.ndarray, fs: float, t0: float, key_on: float, text: str, wpm: float,
            tone_hz: float, tol_s: float = TIMING_TOL_S, wide_s: float = WIDE_S,
            other_keyed: list[tuple[float, float]] | None = None) -> dict | None:
    """The statistic for one ID: r(lag) on-tone and in every null bin over ``±tol_s``.

    Also the best on-tone r at lags OUTSIDE ``±tol_s`` but inside ``±wide_s`` (``r_outside``),
    for the timing sanity check: a strong keyed tone a few seconds from where the manifest puts
    it still correlates at r ~0.25 inside the window through the template's own sidelobes, so a
    window alone does not stop a mistimed tone being credited. Lags whose template span would
    overlap anything else keyed (``other_keyed``, UTC (on, off) pairs) are left out of it —
    our own data would otherwise feed the comparison.

    Returns None when the capture does not cover the ``±tol_s`` span. ``key_on`` is a UTC
    timestamp; ``t0`` the capture's start (same clock).
    """
    off = key_on - t0
    dur = sum(k for _on, k in _elements(text)) * 1.2 / wpm
    pad = 0.2
    if (off - tol_s - pad) * fs < 0 or (off + tol_s + dur + pad) * fs > iq.size:
        return None
    s0 = max(0, int(round((off - wide_s - pad) * fs)))
    s1 = min(iq.size, int(round((off + wide_s + dur + pad) * fs)))
    f, P, rate = power_grid(iq[s0:s1], fs)
    tmpl = _template(text, wpm, rate)
    # STFT frame k is centred at (k * hop + nper/2) / fs after s0; lag l <-> envelope index l.
    nper = max(int(round(fs / BIN_HZ)), 8)
    centre0 = s0 / fs + nper / 2 / fs
    lags_t = centre0 + np.arange(P.shape[1] - tmpl.size + 1) / rate - off   # offset per lag
    keep = np.abs(lags_t) <= tol_s
    if not keep.any():
        return None
    on_bin = int(np.argmin(np.abs(f - tone_hz)))
    null_bins = [j for j in range(f.size)
                 if abs(f[j] - tone_hz) >= NULL_GUARD_HZ and abs(f[j]) <= NULL_BAND_FRAC * fs]
    r_all = pearson_scan(P[on_bin], tmpl)
    outside = (np.abs(lags_t) > tol_s) & (np.abs(lags_t) <= wide_s)
    for k_on, k_off in (other_keyed or []):
        a, b = k_on - key_on - 0.5, k_off - key_on + 0.5       # relative to this ID's key-on
        outside &= (lags_t + dur < a) | (lags_t > b)
    r_null = np.stack([pearson_scan(P[j], tmpl)[keep] for j in null_bins])
    return {"offsets_s": lags_t[keep], "r_on": r_all[keep], "r_null": r_null,
            "r_outside": float(r_all[outside].max()) if outside.any() else float("-inf"),
            "rate": rate, "on_bin": on_bin}


def judge(r_on: np.ndarray, r_null: np.ndarray) -> dict:
    """Max over lags on-tone vs the per-bin max over the same lags off-tone."""
    i = int(np.argmax(r_on))
    null_max = r_null.max(axis=1)
    z, med, mad = _robust_z(float(r_on[i]), null_max)
    return {"i": i, "r": float(r_on[i]), "z": float(z), "null_median": med, "null_mad": mad,
            "null_rank": int((null_max >= r_on[i]).sum()), "null_n": int(null_max.size)}


def _snr_and_read(iq, fs, t0, key_on, offset_s, text, wpm, tone_hz):
    """Legacy readouts at the chosen lag: on/off-element tone power ratio and a Morse read."""
    tmpl = _template(text, wpm)
    a = int(round((key_on - t0 + offset_s) * fs))
    seg_iq = iq[max(0, a - int(0.5 * fs)): a + int((tmpl.size / ENV_FS + 0.5) * fs)]
    env = _envelope(seg_iq, fs, tone_hz)
    s = int(round(0.5 * ENV_FS)) if a - int(0.5 * fs) >= 0 else 0
    seg = env[s:s + tmpl.size]
    if seg.size < tmpl.size:
        return float("nan"), ""
    p_on, p_off = seg[tmpl > 0].mean(), seg[tmpl == 0].mean()
    snr = 10 * np.log10(max(p_on - p_off, 1e-30) / max(p_off, 1e-30))
    return float(snr), _morse_read(seg, wpm)


def detect(wav: Path, sid: dict, iq_fs: tuple[np.ndarray, float] | None = None,
           keyed: list[tuple[str, str]] | None = None) -> dict:
    """The CW-ID control for one capture: per-ID rows and one receiver-level verdict.

    ``keyed``: every (utc_key_on, utc_key_off) the session keyed (data blocks and IDs). Used
    only to keep our own key-downs out of the timing sanity check's outside-window search.
    """
    text, wpm, tone = sid["text"], float(sid["wpm"]), float(sid["tone_hz"])
    iq, fs = iq_fs if iq_fs is not None else _read_iq(wav)
    t0 = _t0(Path(wav))
    spans = [(_utc(a), _utc(b)) for a, b in (keyed or [])]
    rows, scans = [], []
    for k in sid.get("keyed", []):
        me = _utc(k["utc_key_on"])
        others = [(a, b) for a, b in spans if abs(a - me) > 0.5]
        sc = scan_id(iq, fs, t0, me, text, wpm, tone, other_keyed=others)
        if sc is None:
            rows.append({"position": k["position"], "status": "outside the recording",
                         "r": float("nan"), "z": float("nan"), "snr_db": float("nan"),
                         "verdict": "indeterminate", "heard": False})
            continue
        j = judge(sc["r_on"], sc["r_null"])
        off_s = float(sc["offsets_s"][j["i"]])
        snr, read = _snr_and_read(iq, fs, t0, _utc(k["utc_key_on"]), off_s, text, wpm, tone)
        v = verdict(j["z"], j["r"])
        mistimed = sc["r_outside"] >= max(R_MIN_HEARD, j["r"] + MISTIMED_MARGIN)
        sc["mistimed"] = mistimed
        if mistimed and v == "heard":
            v = "indeterminate"
        rows.append({"position": k["position"], "status": "measured",
                     "mistimed": bool(mistimed), "r_outside": (round(sc["r_outside"], 3)
                                                          if np.isfinite(sc["r_outside"]) else None),
                     "offset_s": round(off_s, 2), "r": round(j["r"], 3), "z": round(j["z"], 1),
                     "null_median": round(j["null_median"], 3),
                     "null_rank": j["null_rank"], "null_n": j["null_n"],
                     "snr_db": round(snr, 1), "decoded": read,
                     "verdict": v, "heard": v == "heard"})
        scans.append(sc)
    return {"ids": rows, "receiver": joint_verdict(scans)}


def joint_verdict(scans: list[dict]) -> dict:
    """All of a capture's IDs at ONE common offset — they share the recording's clock.

    Averages ``r`` across IDs at each common offset (on-tone and per null bin alike), so a
    pair of weak IDs that peak at the same offset adds up while two noise peaks at unrelated
    offsets do not.
    """
    if not scans:
        return {"n_ids": 0, "verdict": "not covered", "heard": False,
                "z": float("nan"), "r": float("nan"), "offset_s": None}
    n = min(s["r_on"].size for s in scans)
    # Offsets are on the same ~5 ms grid; align by index from the -tol edge.
    r_on = np.mean([s["r_on"][:n] for s in scans], axis=0)
    nb = min(s["r_null"].shape[0] for s in scans)
    r_null = np.mean([s["r_null"][:nb, :n] for s in scans], axis=0)
    j = judge(r_on, r_null)
    v = verdict(j["z"], j["r"])
    mistimed = any(s.get("mistimed") for s in scans)
    if mistimed and v == "heard":
        v = "indeterminate"                  # an ID peaked outside the timing window
    return {"n_ids": len(scans), "verdict": v, "heard": v == "heard", "mistimed": mistimed,
            "z": round(j["z"], 1), "r": round(j["r"], 3),
            "offset_s": round(float(scans[0]["offsets_s"][j["i"]]), 2)}


def detect_ids(wav: Path, sid: dict, keyed: list[tuple[str, str]] | None = None) -> list[dict]:
    """Per-ID rows only (compatibility)."""
    return detect(wav, sid, keyed=keyed)["ids"]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("session")
    args = ap.parse_args(argv)
    d = Path(args.session)
    m = _load_manifest(d / "manifest.json")
    sid = m["station_id"]
    keyed = [(b["utc_key_on"], b["utc_key_off"]) for b in m.get("blocks", [])
             if b.get("utc_key_on") and b.get("utc_key_off")]
    keyed += [(k["utc_key_on"], k["utc_key_off"]) for k in sid.get("keyed", [])
              if k.get("utc_key_off")]
    out = []
    for rx in sorted(p for p in d.iterdir() if p.is_dir()):
        wavs = sorted(rx.glob("*_iq.wav"), key=lambda p: p.stat().st_size)
        if not wavs or wavs[-1].stat().st_size < 10_000:
            print(f"{rx.name:<20} no capture")
            continue
        res = detect(wavs[-1], sid, keyed=keyed)
        for c in res["ids"]:
            if c["status"] != "measured":
                print(f"{rx.name:<20} {c['position']:<5} outside the recording")
                continue
            print(f"{rx.name:<20} {c['position']:<5} r {c['r']:.3f}  z {c['z']:6.1f}"
                  f"  tone {c['snr_db']:+6.1f} dB  timing {c['offset_s']:+.2f} s"
                  f"  read '{c['decoded']}'  {c['verdict']}")
        rv = res["receiver"]
        print(f"{rx.name:<20} ALL   z {rv['z']:6.1f}  -> {rv['verdict'].upper()}")
        out.append({"receiver": rx.name, **res})
    (d / "cw_id.json").write_text(json.dumps(out, indent=2))
    return 0


def _load_manifest(path):
    """The manifest with its rungs in v5 numbering (`active_sounding_plan.load_manifest`)."""
    import sys as _sys
    from pathlib import Path as _P
    _sys.path.insert(0, str(_P(__file__).resolve().parent))
    from active_sounding_plan import load_manifest
    return load_manifest(path)


if __name__ == "__main__":
    sys.exit(main())
