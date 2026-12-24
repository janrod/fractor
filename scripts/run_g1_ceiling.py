#!/usr/bin/env python3
"""G1 gap decomposition: each coherent rung's fading-channel ceiling beside its measured floors.

Why this exists
---------------
G1 divides a rung's ``info_bps`` by AWGN capacity at its FER <= 0.10 crossing on a fading channel
(``run_g1_scoring.py``). No system reaches AWGN capacity there: a codeword spanning few coherence
times is in outage in a deep fade whatever its code. This instrument computes that outage ceiling
per rung, so the G1 shortfall splits into what the channel costs a perfect system and what this
receiver and code lose on top. BACKLOG "Later": the coherent rungs' gap decomposition. Method and
decision rule: ``docs/bench_results/g1_ceiling_decomposition_2026-10-22.md`` (written first).

The ceiling
-----------
One realisation is one codeword: ``RungLink.burst_frame_period_s`` (emitter truth, the block with
its pilots) of ``channel_sim``'s two-path equal-power Watterson taps, drawn from
``gaussian_doppler_process`` -- the generator every FER surface uses -- scaled to total mean power
1 (the transmit-power SNR convention, ``channel_sim.awgn.tx_power``). Its Gaussian-input mutual
information, flat over the rung's -26 dB bandwidth ``B``, is
``B * mean_{t,f} log2(1 + snr_B |H(t,f)|^2)``. Each realisation has one SNR at which that equals
``info_bps`` (it is monotone); the ceiling ``S_out`` is the 90th percentile of those SNRs, i.e.
the SNR@4k above which at most 10% of codewords are in outage. No receiver can declare a FER <= 0.10
floor below it at this rate, block length and channel.

Self-test (``--self-test``): a flat unit channel reproduces the Shannon minimum to 0.05 dB, and a
static single Rayleigh tap reproduces the closed form ``S_sh + 10 log10(-1/ln 0.9)`` = +9.77 dB to
0.3 dB (which also checks the generator's E|g|^2 = 1).

Usage
-----
    python scripts/run_g1_ceiling.py --self-test
    python scripts/run_g1_ceiling.py [--n 8000] [--seed 1]
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from channel_sim import gaussian_doppler_process, get_profile  # noqa: E402
from arq.phy import RungLink  # noqa: E402
from modem.passband import SHIPPED_SYMBOL_RATE as SYMBOL_RATE  # noqa: E402
from run_g1_scoring import G1_FRACTION, capacity_bps, score, snr_for_fraction  # noqa: E402

OUTAGE = 0.10
N_FREQ = 64            # frequency bins across B; the 1 ms notch period is 1000 Hz, so ~24 bins/notch
TAP_RATE_HZ = 20.0     # tap sampling rate: 40x the fastest Doppler scored here (moderate 0.5 Hz)


def own_regime(name: str) -> str:
    return "good" if "-good-" in name else "moderate"


def draw_taps(profile: str, span_s: float, n: int, rng):
    """The tap processes for ``n`` codewords of ``span_s``: a list of (delay_s, power, g[n, n_t]),
    total mean power 1. ``profile`` is a ``channel_sim`` profile name, or ``"awgn"`` (H = 1) or
    ``"rayleigh_static"`` (one tap, spread 0) for the self-test."""
    n_t = max(2, int(math.ceil(span_s * TAP_RATE_HZ)) + 1)
    if profile == "awgn":
        return [(0.0, 1.0, np.ones((n, n_t), dtype=complex))]
    if profile == "rayleigh_static":
        taps = [(0.0, 1.0, 0.0)]
    else:
        p = get_profile(profile)
        lin = np.array([10 ** (t.gain_db / 10) for t in p.taps])
        lin = lin / lin.sum()
        taps = [(t.delay_s, w, t.doppler_spread_hz) for t, w in zip(p.taps, lin)]
    return [(delay, w, np.stack([gaussian_doppler_process(n_t, TAP_RATE_HZ, spread, rng=rng)
                                  for _ in range(n)])) for delay, w, spread in taps]


def gains_on(taps, band_hz: float) -> np.ndarray:
    """|H(t, f)|^2 on N_FREQ bins across ``band_hz``, shape (n, n_t * N_FREQ)."""
    f = (np.arange(N_FREQ) + 0.5) / N_FREQ * band_hz - band_hz / 2
    H = sum(math.sqrt(w) * g[:, :, None] * np.exp(-2j * np.pi * f * d)[None, None, :]
            for d, w, g in taps)
    return (np.abs(H) ** 2).reshape(H.shape[0], -1)


# ---- input alphabets ---------------------------------------------------------------------- #
# "gauss": Gaussian input, flat over the rung's -26 dB bandwidth B -- the G1 denominator's own
# assumption, so on AWGN it reproduces the Shannon minimum G1 is written against.
# A constellation name: that constellation's coded-modulation capacity per symbol at the 2000 Bd
# symbol rate, averaged over the Nyquist band's bins. Per-bin averaging is the multicarrier form of
# the bound; for a single carrier with an ideal turbo equalizer it is an approximation (finite
# alphabets over ISI do not average exactly per frequency), stated as such in the record.
_CM_GRID_DB = np.arange(-25.0, 50.01, 0.25)
_CM_CACHE: dict = {}


def _points(name: str) -> np.ndarray:
    if name == "bpsk":
        c = np.array([1.0, -1.0], dtype=complex)
    elif name == "qpsk":
        c = np.array([1 + 1j, 1 - 1j, -1 + 1j, -1 - 1j])
    elif name.endswith("psk"):
        m = int(name[:-3])
        c = np.exp(2j * np.pi * np.arange(m) / m)
    else:
        m = int(name[:-3]); r = int(round(math.sqrt(m)))
        a = np.arange(r) * 2 - (r - 1)
        c = (a[:, None] + 1j * a[None, :]).ravel()
    return c / np.sqrt(np.mean(np.abs(c) ** 2))


def cm_table(name: str, n_mc: int | None = None, seed: int = 11) -> np.ndarray:
    """Coded-modulation capacity (bits/symbol) of ``name`` on complex AWGN over ``_CM_GRID_DB``
    (Es/N0), by Monte Carlo with a fixed seed."""
    c = _points(name)
    m = len(c)
    # Sample count scaled so every alphabet costs the same: the low-SNR end is a small capacity
    # read as a difference of two O(1) terms, and 20 000 draws left QPSK 9% off at -15 dB.
    n_mc = n_mc or min(400_000, 3_200_000 // m)
    if (name, n_mc, seed) in _CM_CACHE:
        return _CM_CACHE[name, n_mc, seed]
    rng = np.random.default_rng(seed)
    x = c[rng.integers(0, m, n_mc)]
    z = (rng.standard_normal(n_mc) + 1j * rng.standard_normal(n_mc)) / math.sqrt(2)
    out = []
    for esn0_db in _CM_GRID_DB:
        s = 10 ** (-esn0_db / 20)                    # noise std per complex dimension pair
        y = x + s * z
        d = -(np.abs(y[:, None] - c[None, :]) ** 2 - np.abs(s * z)[:, None] ** 2) / s ** 2
        mx = d.max(axis=1, keepdims=True)
        out.append(math.log2(m) - np.mean((mx[:, 0] + np.log(np.exp(d - mx).sum(axis=1))) / math.log(2)))
    _CM_CACHE[name, n_mc, seed] = np.maximum(np.array(out), 0.0)
    return _CM_CACHE[name, n_mc, seed]


def threshold_snr4k(gains: np.ndarray, rate_bps: float, bw_hz: float, alphabet: str = "gauss") -> np.ndarray:
    """Per realisation, the SNR@4k at which its MI equals ``rate_bps`` (bisection; MI is monotone)."""
    lo = np.full(gains.shape[0], -40.0)
    hi = np.full(gains.shape[0], 80.0)
    if alphabet != "gauss":
        tab = cm_table(alphabet)
        lin_tab = 10 ** (_CM_GRID_DB / 10)
        to_es = 4000.0 / SYMBOL_RATE                 # Es/N0 = SNR@4k * 4000 / Rs
    for _ in range(50):
        mid = 0.5 * (lo + hi)
        if alphabet == "gauss":
            snr_b = 10 ** ((mid + 10 * math.log10(4000.0 / bw_hz)) / 10)
            mi = bw_hz * np.log2(1 + snr_b[:, None] * gains).mean(axis=1)
        else:
            es = 10 ** (mid / 10)[:, None] * to_es * gains
            mi = SYMBOL_RATE * np.interp(es, lin_tab, tab, left=0.0, right=tab[-1]).mean(axis=1)
        short = mi < rate_bps
        lo = np.where(short, mid, lo)
        hi = np.where(short, hi, mid)
    return 0.5 * (lo + hi)


def _quantile(s: np.ndarray):
    """(S_out, lo95, hi95): the 1 - OUTAGE quantile with an order-statistic 95% interval."""
    s = np.sort(s); n = len(s)
    q = 1 - OUTAGE
    half = 1.96 * math.sqrt(n * q * (1 - q))
    i, lo, hi = (int(round(n * q)) - 1, int(math.floor(n * q - half)) - 1, int(math.ceil(n * q + half)) - 1)
    return float(s[i]), float(s[max(lo, 0)]), float(s[min(hi, n - 1)])


def ceilings(profile, span_s, rate_bps, bw_hz, n, rng, constellation=None):
    """{"gauss": (S_out, lo, hi)[, "cm": ...]} over the same ``n`` codeword realisations."""
    acc = {"gauss": []} | ({"cm": []} if constellation else {})
    for i in range(0, n, 1000):                       # chunks bound memory on the 3 s blocks
        taps = draw_taps(profile, span_s, min(1000, n - i), rng)
        acc["gauss"].append(threshold_snr4k(gains_on(taps, bw_hz), rate_bps, bw_hz))
        if constellation:
            acc["cm"].append(threshold_snr4k(gains_on(taps, SYMBOL_RATE), rate_bps, bw_hz, constellation))
    return {k: _quantile(np.concatenate(v)) for k, v in acc.items()}


def ceiling(profile, span_s, rate_bps, bw_hz, n, rng):
    return ceilings(profile, span_s, rate_bps, bw_hz, n, rng)["gauss"]


def shannon_min(rate_bps, bw_hz):
    return 10 * math.log10((2 ** (rate_bps / bw_hz) - 1) * bw_hz / 4000)


def self_test(n=4000, seed=7) -> int:
    rng = np.random.default_rng(seed)
    fails = []
    for rate, bw in ((1746.6, 2648.0), (344.2, 2648.0), (4628.6, 2648.0)):
        sh = shannon_min(rate, bw)
        a = ceiling("awgn", 1.0, rate, bw, 64, rng)[0]
        r = ceiling("rayleigh_static", 1.0, rate, bw, n, rng)[0]
        want_r = sh + 10 * math.log10(-1 / math.log(1 - OUTAGE))
        ok_a, ok_r = abs(a - sh) <= 0.05, abs(r - want_r) <= 0.3
        print(f"  rate {rate:7.1f}: flat {a:+6.2f} vs Shannon {sh:+6.2f} {'ok' if ok_a else 'FAIL'};"
              f"  static Rayleigh {r:+6.2f} vs closed form {want_r:+6.2f} {'ok' if ok_r else 'FAIL'}")
        ok_a or fails.append(f"flat {rate}")
        ok_r or fails.append(f"rayleigh {rate}")
    # Coded-modulation tables: QPSK is two BPSKs at half the energy each, CM(QPSK, x) =
    # 2 CM(BPSK, x - 3.01 dB); every alphabet saturates at log2 M and meets Gaussian at low SNR.
    g = _CM_GRID_DB
    q = cm_table("qpsk"); bp = np.interp(g - 10 * math.log10(2), g, cm_table("bpsk"))
    err = np.max(np.abs(q - 2 * bp)[(g > -15) & (g < 40)])
    print(f"  CM: QPSK vs 2 x BPSK(-3 dB) max |err| {err:.3f} bit  {'ok' if err < 0.03 else 'FAIL'}")
    err < 0.03 or fails.append("cm qpsk/bpsk")
    for name, m in (("bpsk", 2), ("qpsk", 4), ("8psk", 8), ("16qam", 16), ("64qam", 64)):
        t = cm_table(name)
        sat = abs(t[-1] - math.log2(m))
        low = abs(np.interp(-15.0, g, t) - math.log2(1 + 10 ** -1.5)) / math.log2(1 + 10 ** -1.5)
        ok = sat < 0.01 and (low < 0.05 or name == "bpsk")   # real BPSK keeps half the dimensions
        print(f"  CM {name}: saturates {t[-1]:.3f} of {math.log2(m):.0f}, low-SNR rel err {low:.3f}  "
              f"{'ok' if ok else 'FAIL'}")
        ok or fails.append(f"cm {name}")
    print("SELF-TEST", "PASS" if not fails else f"FAIL: {fails}")
    return 0 if not fails else 1


def decompose(n: int, seed: int) -> list[dict]:
    rng = np.random.default_rng(seed)
    out = []
    scored = {ch: {r["idx"]: r for r in score(ch) if r["family"] != "robust"}
              for ch in ("good", "moderate")}
    for idx in sorted(scored["good"], key=lambda i: -scored["good"][i]["rate"]):
        link = RungLink(idx)
        const = link.plan.turbo_config.constellation
        for ch in ("good", "moderate"):
            r = scored[ch][idx]
            span = link.burst_frame_period_s
            c = ceilings(ch, span, r["rate"], r["bw"], n, rng, const)
            sh = shannon_min(r["rate"], r["bw"])
            sh_cm = ceilings("awgn", span, r["rate"], r["bw"], 8, rng, const)["cm"][0]
            row = dict(idx=idx, name=r["name"], const=const, channel=ch, own=(ch == own_regime(r["name"])),
                       rate=r["rate"], bw=r["bw"], span=span, s_sh=sh, s_out=c["gauss"][0],
                       ci=c["gauss"][1:], s_sh_cm=sh_cm, s_out_cm=c["cm"][0], ci_cm=c["cm"][1:],
                       floor=r["floor"], censor=r["censor"], awgn=r["awgn"], awgn_censor=r["awgn_censor"],
                       genie=r["genie"], snr30=snr_for_fraction(r["rate"], r["bw"], G1_FRACTION),
                       pct_ideal=100 * r["rate"] / capacity_bps(c["gauss"][0], r["bw"]),
                       pct_ideal_cm=100 * r["rate"] / capacity_bps(c["cm"][0], r["bw"]))
            row["chan_loss"] = row["s_out"] - sh
            row["chan_loss_cm"] = row["s_out_cm"] - sh_cm
            for tag, s_sh, s_out in (("", sh, row["s_out"]), ("_cm", sh_cm, row["s_out_cm"])):
                row["L_a" + tag] = (r["awgn"] - s_sh) if r["awgn"] is not None else None
                row["L_f" + tag] = (r["floor"] - s_out) if r["floor"] is not None else None
                row["E" + tag] = (row["L_f" + tag] - row["L_a" + tag]) \
                    if None not in (row["L_f" + tag], row["L_a" + tag]) else None
            # A censored AWGN floor ("<= x") bounds L_a above, so E is a LOWER bound; a censored
            # fading floor bounds L_f above, so E is an UPPER bound; both, and E is unknown.
            row["E_bound"] = {(True, False): ">=", (False, True): "<=", (True, True): "?"}.get(
                (r["awgn_censor"] == "<=", r["censor"] == "<="), "")
            row["short30"] = (r["floor"] - row["snr30"]) if r["floor"] is not None else None
            out.append(row)
    return out


def verdict(r, tag="") -> str:
    """The pre-registered rule (record, "The decision rule"), on E (tag "") or E_cm (tag "_cm")."""
    E, b = r["E" + tag], r["E_bound"]
    if r["pct_ideal" + tag] < 100 * G1_FRACTION:
        return "cannot meet 30%"
    if r["short30"] is not None and r["short30"] <= 0:
        return "meets 30%"
    if E is None or b == "?":
        return "unknown (censored)"
    lever = E >= 2.0 and E >= r["short30"]
    none = E < 1.0
    if b == ">=":                                     # true E is at least this
        return "lever" if lever else "unknown (E lower bound)"
    if b == "<=":
        return "no lever" if none else "unknown (E upper bound)"
    return "lever" if lever else "no lever" if none else "between"


def _f(x, fmt="{:+.1f}", censor=""):
    if x is None:
        return "—"
    return ({"<=": "≤ ", ">=": "≥ ", "?": "? "}.get(censor, "")) + fmt.format(x)


def render(rows, own_only=False) -> str:
    cols = ["rung", "const", "regime", "info bps", "block s", "short of 30%",
            "Shannon min", "ceiling (Gauss)", "channel loss", "ideal % C",
            "CM min", "ceiling (CM)", "channel loss CM", "ideal % C CM",
            "AWGN floor", "fading floor", "genie-timed", "L_a", "L_f", "E", "L_a CM", "L_f CM", "E CM",
            "rule on E", "rule on E CM"]
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for r in rows:
        if own_only and not r["own"]:
            continue
        reg = r["channel"] + (" (own)" if r["own"] else "")
        eb = r["E_bound"]
        lines.append("| " + " | ".join([
            str(r["idx"]), r["const"], reg, f"{r['rate']:.0f}", f"{r['span']:.2f}",
            "met" if r["short30"] is not None and r["short30"] <= 0 else _f(r["short30"], "{:.1f}"),
            f"{r['s_sh']:+.1f}", f"{r['s_out']:+.1f} ({r['ci'][0]:+.1f}…{r['ci'][1]:+.1f})",
            f"{r['chan_loss']:.1f}", f"{r['pct_ideal']:.1f}%",
            f"{r['s_sh_cm']:+.1f}", f"{r['s_out_cm']:+.1f} ({r['ci_cm'][0]:+.1f}…{r['ci_cm'][1]:+.1f})",
            f"{r['chan_loss_cm']:.1f}", f"{r['pct_ideal_cm']:.1f}%",
            _f(r["awgn"], censor=r["awgn_censor"]), _f(r["floor"], censor=r["censor"]), _f(r["genie"]),
            _f(r["L_a"], "{:.1f}", r["awgn_censor"]), _f(r["L_f"], "{:.1f}", r["censor"]),
            _f(r["E"], "{:+.1f}", eb), _f(r["L_a_cm"], "{:.1f}", r["awgn_censor"]),
            _f(r["L_f_cm"], "{:.1f}", r["censor"]), _f(r["E_cm"], "{:+.1f}", eb),
            verdict(r) if r["own"] else "(off-regime)", verdict(r, "_cm") if r["own"] else "(off-regime)",
        ]) + " |")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--n", type=int, default=8000, help="codeword realisations per rung and channel")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--own-only", action="store_true", help="only each rung's own regime")
    a = ap.parse_args(argv)
    if a.self_test:
        return self_test()
    print(render(decompose(a.n, a.seed), a.own_only))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
