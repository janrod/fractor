"""Why does a T-spaced equalizer fail into the FTX-1F when its channel is SHORT? (offline)

The puzzle after the 2026-09-12 sweep: at a clean level the tx500 -> ftx1f path fits as a SHORT
channel (41 -> 161 tap gain +0.37 dB, LESS than the ftx1f -> tx500 path that works), yet a
symbol-spaced equalizer fails 16QAM rung 0 at 0/4 at any span and any SNR, while T/2 at the shipped
6 taps gets 4/4. Dispersion cannot explain that, and static sampling phase was falsified directly
(eq_phase.py). The remaining textbook mechanism (Gitlin & Weinstein, BSTJ 1981) is the ALIAS.

At 2400 Bd with RRC rolloff 0.35 the signal is ~3240 Hz wide, WIDER than the 2400 Hz symbol rate, so
symbol-rate sampling folds the band onto itself. The two receivers fold differently. Writing P for
the RRC transmit pulse and H for the measured radio channel:

    T/2 (FSE)   S_fs(f)    = sum_k |P H|^2 (f - k/T)                    ENERGY fold, cannot cancel
    T-spaced    S_T(f,tau) = |sum_k (RC H)(f-k/T) e^{-j2pi(f-k/T)tau}|^2  COHERENT fold, can cancel

An FSE samples fast enough to synthesise the optimal receive filter, so its aliases add in energy.
A T-spaced receiver matched-filters (P* , giving RC = |P|^2) and then samples at the symbol rate, so
its aliases add in amplitude and can subtract. Where they cancel there is a zero of the FOLDED
channel: un-invertible at any tap count, not rescued by SNR. That predicts precisely what the bench
measured -- an error floor, span buying nothing, T/2 fixing it at 6 taps.

Both are scored by the same bounded quantity, the infinite-length linear MMSE limit

    J = T * integral_{-1/2T}^{1/2T} N0 / (N0 + S(f)) df ,   SNR_unbiased = 1/J - 1

finite even at a perfect null (a null contributes N0/N0 = 1, not infinity). The T-spaced side is
swept over sampling phase tau and quoted at its BEST tau, so any gap is structural rather than a
timing error. On a flat channel both folds are Nyquist-flat (sum_k RC(f-k/T) = 1), so the penalty is
zero by construction -- that is what SELFTEST=1 checks before any real capture is believed.

TWO BROKEN ATTEMPTS, recorded so they are not repeated:
  1. Scoring `min |H|` on a dense grid reported ~-83 dB nulls for BOTH directions, including the one
     that decodes 48/48. Invalid: H is the FFT of a 161-tap LS fit, any length-161 FIR has 160 zeros,
     and the one nearest the unit circle sets the minimum -- it measures the fit and the grid, not
     the channel. Integrate against noise; never take a minimum.
  2. Folding H WITHOUT the transmit pulse. The LS fit maps the already-pulse-shaped waveform to the
     received one, so the folded object is P*H, and outside +-1620 Hz a bare H is unconstrained noise
     that then contaminates the sum.

The channel is fitted against the KNOWN transmitted waveform, so this is a genie bound: an upper
limit on what any pilot-based estimator could see. The fit keeps the full to_baseband bandwidth
rather than sinr_tools' 150-3050 Hz window, which would clip the +-1620 Hz edges that do the folding.

Env: DIRS (comma-separated run_direction.py OUTDIRs), RUNG (default 0), NTAPS (default 161),
SNR_DB (default 20), SELFTEST=1 to validate the metric on synthetic channels instead.
Touches no hardware.
"""
import os, sys, glob, json
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
from pathlib import Path  # noqa: E402
sys.path.insert(0, str(next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())))
sys.path.insert(0, HERE)
import sinr_tools as T

BAUD = 2400.0
BETA = 0.35                      # RRC rolloff of the shipped waveform
RUNG = int(os.environ.get("RUNG", "0"))
NTAPS = int(os.environ.get("NTAPS", "161"))
SNR_DB = float(os.environ.get("SNR_DB", "20"))
NTAU = 33


def rrc_mag(f):
    """|P(f)| of the root-raised-cosine, rolloff BETA at BAUD. Phase is linear, hence absorbed by
    the tau sweep, so magnitude alone is sufficient here."""
    a = np.abs(f)
    lo, hi = (1 - BETA) * BAUD / 2, (1 + BETA) * BAUD / 2
    rc = np.where(a <= lo, 1.0,
                  np.where(a >= hi, 0.0,
                           0.5 * (1 + np.cos(np.pi * (a - lo) / (hi - lo)))))
    return np.sqrt(rc)


def fit_h(rx_audio, tx_audio, ntaps=NTAPS):
    """LS channel estimate h (complex baseband, 9.6 kHz) of rx against the known tx."""
    rx = T.to_baseband(rx_audio)
    tx = T._trim(T.to_baseband(tx_audio))
    fsb = T.FS / T.DEC
    lag = T._xcorr_lag(np.abs(rx) - np.abs(rx).mean(), np.abs(tx) - np.abs(tx).mean())
    seg = rx[lag: lag + tx.size]
    f = T._cfo_fft(seg * np.conj(tx[: seg.size]), fsb)
    rxd = rx * np.exp(-2j * np.pi * f * np.arange(rx.size) / fsb)
    lo = max(0, lag - 40)
    lag = lo + T._xcorr_lag(rxd[lo: lag + tx.size + 40], tx)
    seg = rxd[lag: lag + tx.size]
    txs = tx[: seg.size]
    half = ntaps // 2
    a2, b2 = half, seg.size - half
    A = np.stack([txs[a2 - half + k: b2 - half + k] for k in range(ntaps)], axis=1)
    h, *_ = np.linalg.lstsq(A, seg[a2:b2], rcond=None)
    return h


def mmse_limits(Hf, snr_db=SNR_DB):
    """(SNR_fs, best SNR_T, worst SNR_T) in dB. `Hf` maps frequency (Hz) -> complex channel gain."""
    f0 = np.linspace(-BAUD / 2, BAUD / 2, 1201, endpoint=False)
    ks = (-1, 0, 1)                      # +-2400 Hz already reaches past the +-1620 Hz occupancy
    fk = {k: f0 + k * BAUD for k in ks}
    P = {k: rrc_mag(fk[k]) for k in ks}
    H = {k: Hf(fk[k]) for k in ks}

    s_fs = sum((P[k] * np.abs(H[k])) ** 2 for k in ks)          # energy fold (FSE)
    scale = 1.0 / np.mean(s_fs)                                  # T * integral == mean on this grid
    n0 = 10 ** (-snr_db / 10.0)

    def snr_of(s):
        j = float(np.mean(n0 / (n0 + s)))
        return 10 * np.log10(max(1.0 / j - 1.0, 1e-12))

    taus = []
    for tau in np.linspace(0.0, 1.0 / BAUD, NTAU, endpoint=False):
        acc = sum(P[k] ** 2 * H[k] * np.exp(-2j * np.pi * fk[k] * tau) for k in ks)  # RC*H, coherent
        taus.append(snr_of(np.abs(acc) ** 2 * scale))
    return snr_of(s_fs * scale), max(taus), min(taus)


def _selftest():
    """The metric must give ~0 penalty on a flat channel and a large one on an alias-cancelling two-ray."""
    print(f"SELFTEST at {SNR_DB:.0f} dB. Flat must read ~0 penalty (both folds are Nyquist-flat);")
    print("a two-ray with a half-symbol delay must read a large one.\n")
    print(f"{'channel':<34} {'T/2 dB':>8} {'T best':>8} {'penalty':>8}")
    cases = [("flat (H = 1)", lambda f: np.ones_like(f, dtype=complex))]
    for a, dly in ((0.95, 0.5), (0.7, 0.5), (0.95, 1.0)):
        cases.append((f"two-ray a={a} delay={dly} sym",
                      (lambda a_, d_: (lambda f: 1 + a_ * np.exp(-2j * np.pi * f * d_ / BAUD)))(a, dly)))
    cases.append(("pure delay 0.5 sym (all-pass)",
                  lambda f: np.exp(-2j * np.pi * f * 0.5 / BAUD)))
    out = {}
    for name, Hf in cases:
        fs_db, tb, tw = mmse_limits(Hf)
        out[name] = tb - fs_db
        print(f"{name:<34} {fs_db:>8.2f} {tb:>8.2f} {tb - fs_db:>8.2f}")
    flat = abs(out["flat (H = 1)"])
    deep = -out["two-ray a=0.95 delay=0.5 sym"]
    allp = abs(out["pure delay 0.5 sym (all-pass)"])
    print(f"\nflat penalty {flat:.2f} dB (want < 0.5)")
    print(f"all-pass delay penalty {allp:.2f} dB (want < 0.5: a pure delay is absorbed by tau)")
    print(f"alias-cancelling two-ray penalty {deep:.2f} dB (want > 3)")
    ok = flat < 0.5 and allp < 0.5 and deep > 3.0
    print("\nSELFTEST", "PASSED -- the metric discriminates; real captures can be read with it."
          if ok else "FAILED -- do NOT interpret real captures with this metric.")
    return 0 if ok else 1


if __name__ == "__main__":
    if os.environ.get("SELFTEST") == "1":
        sys.exit(_selftest())

    from arq.phy import RungLink
    fsb = T.FS / T.DEC
    dirs = os.environ["DIRS"].split(",")
    print(f"rung {RUNG}, {NTAPS}-tap genie channel fit, linear-MMSE limits at {SNR_DB:.0f} dB")
    print("T/2 folds |P H|^2 (cannot cancel); T-spaced folds RC*H coherently (can), shown at its")
    print("BEST sampling phase, so any gap is structural rather than a timing error.\n")
    print(f"{'direction':<22} {'t':>2} {'T/2 dB':>8} {'T best':>8} {'T worst':>8} {'penalty':>8}")
    summary = {}
    for d in dirs:
        peak = json.load(open(os.path.join(d, "direction_log.json")))["chosen_peak"]
        name = os.path.basename(d.rstrip("/"))
        rows = []
        for p in sorted(glob.glob(os.path.join(d, f"conf_r{RUNG}_t*_rx.npy"))):
            base = p[: -len("_rx.npy")]
            t = int(os.path.basename(base).split("_")[2][1:])
            bits = np.load(base + "_bits.npy").astype(int).tolist()
            ref = np.asarray(RungLink(RUNG).transmit_burst([bits]), float)
            ref = ref / np.abs(ref).max() * peak
            h = fit_h(np.load(p), ref)
            Hgrid = np.fft.fftshift(np.fft.fft(h, 16384))
            fgrid = np.fft.fftshift(np.fft.fftfreq(16384, 1 / fsb))
            Hf = (lambda Hg, fg: lambda f: (np.interp(f, fg, Hg.real, left=0.0, right=0.0)
                                            + 1j * np.interp(f, fg, Hg.imag, left=0.0, right=0.0))
                  )(Hgrid, fgrid)
            fs_db, tb, tw = mmse_limits(Hf)
            rows.append((fs_db, tb, tw))
            print(f"{name:<22} {t:>2} {fs_db:>8.2f} {tb:>8.2f} {tw:>8.2f} {tb - fs_db:>8.2f}", flush=True)
        if rows:
            summary[name] = np.mean(np.array(rows), axis=0)
    print("\nmean over bursts:")
    for k, v in summary.items():
        print(f"  {k:<22} T/2 {v[0]:6.2f} dB   T-spaced(best) {v[1]:6.2f} dB   penalty {v[1]-v[0]:+6.2f} dB")
    if len(summary) == 2:
        (ka, va), (kb, vb) = summary.items()
        print(f"\nT-spaced penalty, {ka} minus {kb}: {(va[1]-va[0]) - (vb[1]-vb[0]):+.2f} dB")
        print("PREDICTION: the direction whose symbol-spaced decode fails (tx500 -> ftx1f) carries a"
              "\nmuch larger T-spaced penalty. If both are alike and small, the aliased-null hypothesis"
              "\nis FALSIFIED and the mechanism remains unexplained -- record it as dead.")
