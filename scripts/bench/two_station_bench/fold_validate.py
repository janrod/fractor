"""Ground-truth the fold metric against the REAL decoder before trusting it on captures.

fold_null.py's SELFTEST failed: a two-ray at a=0.95, half-symbol delay -- the textbook
alias-cancelling channel -- scored a -0.01 dB T-spaced penalty. Two readings are possible and they
need separating before either is believed:

  (a) the metric cannot see aliased nulls at all, or
  (b) quoting the penalty at the BEST sampling phase is the wrong summary, because a T-spaced
      equalizer at its best tau dodges the null; the FSE's real advantage (Gitlin & Weinstein) is
      not having to FIND that phase.

The `T worst` column supports (b): it swings 4-6 dB on real captures while `T best` barely moves.

So this script builds ground truth from the shipped decoder instead of from theory. It sweeps
synthetic two-ray channels, decodes each with the symbol-spaced and T/2 receivers exactly as the
bench does, and -- on the same simulated capture -- fits the channel and scores the metric. A cell
where symbol-spaced FAILS and T/2 SUCCEEDS is a known-positive. The question the table answers:

    does any summary of the fold metric (best tau, worst tau, or the spread between them)
    separate the known-positive cells from the cells where both receivers decode?

If none does, the metric is dead as a discriminator and the FTX mechanism stays open. If one does,
that summary is the one to apply to the real captures -- and only that one.

Applying the two-ray in the real passband means a delay tau carries the carrier phase too:
H_bb(f) = 1 + a*exp(-j2pi*FC*tau)*exp(-j2pi*f*tau). The fit is taken from the simulated capture
rather than written analytically, so the whole pipeline (fit included) is what gets validated.

At 48 kHz and 2400 Bd there are exactly 20 samples/symbol, so these delays are integer samples.

RESULT (2026-09-12, 20 dB, 2 trials/cell): **the metric is dead as a discriminator -- do not reuse
it, and do not rebuild it.** The sweep produced only ONE known-positive cell (a=0.95, 0.75-symbol
delay) out of 17, and no summary separates that cell in the right direction: best-tau +0.09 dB,
worst-tau 3.05 dB BACKWARDS (the cell that breaks symbol-spaced is the LESS alias-damaged one),
spread likewise inverted. On the real FTX captures the same model predicts a -0.35 dB T-spaced
penalty where the real receiver scores 0/4 -- it predicts success where the hardware fails.
Most likely reason: these are INFINITE-length MMSE limits while the shipped equalizer runs 6 taps,
so everything finite-length -- which is where the real failure lives -- is washed out. The sweep is
also too coarse to be ground truth on its own (1 positive cell); widen it before drawing any
conclusion from a repeat. The open lead is eq_clean_twin: its LINEAR FIR twin reproduces the
failure, so a genie known-channel equalizer swept against LENGTH on that twin is the next probe.

Env: SNR_DB (default 20), TRIALS (default 2), RUNG (default 0). Touches no hardware.
"""
import os, sys
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
from pathlib import Path  # noqa: E402
sys.path.insert(0, str(next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())))
sys.path.insert(0, HERE)
import sinr_tools as T
from fold_null import fit_h, mmse_limits
from arq.phy import RungLink
from scripts.run_station_sim import make_hf_channel

FS = 48000
SPS = 20                                   # 48000 / 2400
SNR_DB = float(os.environ.get("SNR_DB", "20"))
TRIALS = int(os.environ.get("TRIALS", "2"))
RUNG = int(os.environ.get("RUNG", "0"))
CASES = ([(0.0, 0.0)]                                  # no echo: the control, delay is meaningless
         + [(a, d) for a in (0.5, 0.8, 0.95, 1.0) for d in (0.25, 0.5, 0.75, 1.0)])


def two_ray(x, a, delay_sym):
    d = int(round(delay_sym * SPS))
    y = np.array(x, float)
    if a and d:
        y[d:] += a * np.asarray(x, float)[:-d]
    return y


def _hf(h, nfft=16384):
    """Fitted taps -> a callable H(f) over the 9.6 kHz baseband, as fold_null's main path builds."""
    fsb = T.FS / T.DEC
    Hg = np.fft.fftshift(np.fft.fft(h, nfft))
    fg = np.fft.fftshift(np.fft.fftfreq(nfft, 1 / fsb))
    return lambda f: (np.interp(f, fg, Hg.real, left=0.0, right=0.0)
                      + 1j * np.interp(f, fg, Hg.imag, left=0.0, right=0.0))


def decode(x, idx, bits, frac):
    rl = RungLink(idx, frac_spaced=frac)
    res, info = rl.receive_burst(np.asarray(x, float), 1, fs=rl.fs)
    b = res[0].bits if res and res[0] is not None else None
    if b is None:
        return "nf"
    ne = int(np.sum(np.asarray(b, int) != np.asarray(bits, int)))
    return "OK" if ne == 0 else f"{ne}e"


if __name__ == "__main__":
    pad = np.zeros(24000)
    print(f"rung {RUNG}, two-ray sweep at {SNR_DB:.0f} dB, {TRIALS} trials/cell")
    print("known-positive = symbol-spaced fails AND T/2 decodes. Metric columns are from the fit of")
    print("the same simulated capture, so the whole pipeline is under test.\n")
    print(f"{'a':>5} {'delay':>6} {'SS n6':>10} {'T2 n6':>10} {'T/2 dB':>8} {'Tbest':>8} "
          f"{'Tworst':>8} {'spread':>7}  verdict")
    rows = []
    for a, d in CASES:
        ss, t2, mets = [], [], []
        for t in range(TRIALS):
            rl = RungLink(RUNG)
            bits = np.random.default_rng(900 + 17 * t).integers(0, 2, rl.k).tolist()
            w = np.asarray(rl.transmit_burst([bits]), float)
            ch = make_hf_channel(FS, cfo_hz=0.0, snr4k_db=SNR_DB, seed=5 + t)
            y = np.asarray(ch(two_ray(np.concatenate([pad, w, pad]), a, d)), float)
            ss.append(decode(y, RUNG, bits, False) == "OK")
            t2.append(decode(y, RUNG, bits, True) == "OK")
            mets.append(mmse_limits(_hf(fit_h(y, w))))
        m = np.mean(np.array(mets), axis=0)
        pos = (sum(ss) == 0) and (sum(t2) == TRIALS)
        rows.append((a, d, sum(ss), sum(t2), m, pos))
        print(f"{a:>5.2f} {d:>6.2f} {sum(ss):>7}/{TRIALS} {sum(t2):>7}/{TRIALS} "
              f"{m[0]:>8.2f} {m[1]:>8.2f} {m[2]:>8.2f} {m[1]-m[2]:>7.2f}  "
              f"{'KNOWN-POSITIVE' if pos else ''}", flush=True)

    pos = [r for r in rows if r[5]]
    neg = [r for r in rows if not r[5] and r[2] == TRIALS and r[3] == TRIALS]
    print(f"\n{len(pos)} known-positive cells, {len(neg)} both-decode cells")
    if not pos:
        print("No cell broke symbol-spaced while T/2 survived -- this sweep produced no ground truth,")
        print("so the metric is still unvalidated. Widen the sweep before concluding anything.")
    elif neg:
        for lab, i in (("T best  ", 1), ("T worst ", 2)):
            p = np.mean([r[4][i] - r[4][0] for r in pos])
            n = np.mean([r[4][i] - r[4][0] for r in neg])
            print(f"  {lab} penalty: known-positive {p:+6.2f} dB vs both-decode {n:+6.2f} dB "
                  f"-> separation {p - n:+6.2f} dB")
        ps = np.mean([r[4][1] - r[4][2] for r in pos]); ns = np.mean([r[4][1] - r[4][2] for r in neg])
        print(f"  spread   : known-positive {ps:6.2f} dB vs both-decode {ns:6.2f} dB "
              f"-> separation {ps - ns:+6.2f} dB")
        print("\nA summary separating the two groups by >3 dB is usable on the real captures; one that")
        print("does not separate them is dead and should be recorded as dead, not quietly dropped.")
