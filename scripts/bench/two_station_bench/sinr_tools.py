"""Distortion-aware link quality for bench captures.

`OTALink`'s `snr4k_db` is gap-based: noise from the silence before the burst, signal from
inside it. Anything a receiver adds *on top of the burst* -- compression, in-burst leveling,
spur/intermod products, reciprocal-mixing pedestal -- is counted as signal, so a chain can
report +20 dB while its real SINR is far lower. That blind spot is why the 2026-09-11 FTX-1F
16QAM failures looked like "+20 dB and still failing".

`ls_sinr` measures against the KNOWN transmitted waveform: downconvert both to complex
baseband, align (envelope correlation, CFO-invariant), remove the carrier offset (FFT of
rx*conj(tx)), fit a linear FIR  rx ~= h * tx  per block, and split the received power into
    S = |h*tx|^2          everything a linear equalizer can undo (filter skirts, group delay)
    E = |rx - h*tx|^2     noise + everything it cannot (nonlinearity, spurs, time-varying gain)
and compares E with the gap noise N in the same band. D = E - N is the in-band distortion the
gap estimate never sees. Figures are quoted on the 4 kHz convention so they sit beside
`snr4k_db`.

Evidence class of whatever it is fed; the helper itself is validated in sim (`__main__`).
"""
from __future__ import annotations
import numpy as np
from scipy.signal import firwin, lfilter, resample_poly

FC, FS = 1500.0, 48000.0
DEC = 5                        # 48 kHz -> 9.6 kHz complex baseband (4 samples/symbol)
BB_HZ = 1750.0                 # 1500 +/- 1750 Hz covers the 0-3120 Hz RRC skirts
REF_BW = 4000.0
FIT_LO, FIT_HI = 150.0, 3050.0  # audio band the fit is scored on (clear of the DC fold)
_LPF = firwin(401, BB_HZ, fs=FS)
_FSB = FS / DEC
_BPF = (firwin(301, (FIT_HI - FIT_LO) / 2, fs=_FSB)
        * np.exp(2j * np.pi * ((FIT_HI + FIT_LO) / 2 - FC) * (np.arange(301) - 150) / _FSB))


def _band(z: np.ndarray) -> np.ndarray:
    """Complex band-pass on the 9.6 kHz baseband: audio FIT_LO..FIT_HI, zero-phase ('same')."""
    return np.convolve(z, _BPF, mode="same")


def to_baseband(x: np.ndarray, fs: float = FS) -> np.ndarray:
    x = np.asarray(x, float)
    if fs != FS:
        x = resample_poly(x, int(FS), int(fs))
    n = np.arange(x.size)
    z = lfilter(_LPF, 1, x * np.exp(-2j * np.pi * FC * n / FS))
    return z[200::DEC]                           # drop the FIR's group delay


def _trim(z: np.ndarray, rel: float = 1e-3) -> np.ndarray:
    """Strip the leading/trailing silence ONLY (never interior samples)."""
    idx = np.flatnonzero(np.abs(z) > rel * np.abs(z).max())
    return z[idx[0]: idx[-1] + 1]


def _xcorr_lag(a: np.ndarray, b: np.ndarray) -> int:
    n = 1 << int(np.ceil(np.log2(a.size + b.size)))
    c = np.fft.ifft(np.fft.fft(a, n) * np.conj(np.fft.fft(b, n)))
    return int(np.argmax(np.abs(c[: a.size])))


def _cfo_fft(p: np.ndarray, fsb: float, span: float = 200.0) -> float:
    n = 1 << 21
    P = np.abs(np.fft.fft(p, n)); f = np.fft.fftfreq(n, 1 / fsb)
    m = np.abs(f) <= span
    k = np.flatnonzero(m)[np.argmax(P[m])]
    if 0 < k < n - 1:                            # parabolic refine
        a, b, c = P[k - 1], P[k], P[k + 1]
        d = 0.5 * (a - c) / (a - 2 * b + c + 1e-30)
        return float((k + d) * fsb / n if f[k] >= 0 else (k + d - n) * fsb / n)
    return float(f[k])


def ls_sinr(rx_audio, tx_audio, rx_fs=FS, tx_fs=FS, ntaps=41, nblocks=6, noise_audio=None):
    """Return dict(sinr4k_db, snr4k_gap_db, dist_dbc, cfo_hz) for one burst."""
    rx = to_baseband(rx_audio, rx_fs)
    tx = _trim(to_baseband(tx_audio, tx_fs))
    fsb = FS / DEC
    # coarse lag on the envelope (CFO-invariant), then CFO, then coherent lag refine
    lag = _xcorr_lag(np.abs(rx) - np.abs(rx).mean(), np.abs(tx) - np.abs(tx).mean())
    seg = rx[lag: lag + tx.size]; txs = tx[: seg.size]
    f = _cfo_fft(seg * np.conj(txs), fsb)
    rot = np.exp(-2j * np.pi * f * np.arange(rx.size) / fsb)
    # Fit only the audio band FIT_LO..FIT_HI. An SSB receiver demodulating with an uncorrected
    # offset folds the skirt below |cfo| Hz over DC (a mirror image no linear fit can model);
    # the far skirts are noise-dominated anyway. rx (after derotation), tx and the noise all
    # pass the same band so S, E and N stay comparable.
    rxd = _band(rx * rot); tx = _band(tx)
    lo = max(0, lag - 40); win = rxd[lo: lag + tx.size + 40]
    lag = lo + _xcorr_lag(win, tx)
    seg = rxd[lag: lag + tx.size]; txs = tx[: seg.size]
    half = ntaps // 2
    S = E = 0.0; cnt = 0
    edges = np.linspace(0, seg.size, nblocks + 1).astype(int)
    for a, b in zip(edges[:-1], edges[1:]):
        a2, b2 = max(a, half), min(b, seg.size - half)
        if b2 - a2 < 4 * ntaps:
            continue
        A = np.stack([txs[a2 - half + k: b2 - half + k] for k in range(ntaps)], axis=1)
        y = seg[a2:b2]
        h, *_ = np.linalg.lstsq(A, y, rcond=None)
        fit = A @ h
        S += np.sum(np.abs(fit) ** 2); E += np.sum(np.abs(y - fit) ** 2); cnt += y.size
    Ps, Pe = S / cnt, E / cnt
    if noise_audio is not None:
        nz = _band(to_baseband(noise_audio, rx_fs))[200:-200]
    else:
        nz = _band(rx)[200: max(200, lag - 200)]
    Pn = float(np.mean(np.abs(nz) ** 2)) if nz.size > 256 else np.nan
    to4k = 10 * np.log10((FIT_HI - FIT_LO) / REF_BW)   # in-band ratio -> 4 kHz convention
    out = dict(sinr4k_db=10 * np.log10(Ps / Pe) + to4k, cfo_hz=f,
               snr4k_gap_db=np.nan, dist_dbc=np.nan)
    if np.isfinite(Pn):
        out["snr4k_gap_db"] = 10 * np.log10(Ps / Pn) + to4k
        out["dist_dbc"] = 10 * np.log10(max(Pe - Pn, 1e-30) / Ps)
    return out


def add_noise_to_sinr(audio, tx_audio, target_sinr4k_db, fs=FS, rng=None):
    """SNR-matched control: add real white noise to a clean capture until its LS-SINR (4 kHz
    convention) equals target. One-shot from the measured S and E, then one correction pass."""
    rng = rng or np.random.default_rng(0)
    x = np.asarray(audio, float)
    to4k = 10 * np.log10((FIT_HI - FIT_LO) / REF_BW)
    for _ in range(3):
        r = ls_sinr(x, tx_audio, rx_fs=fs)
        cur = r["sinr4k_db"]
        if cur <= target_sinr4k_db + 0.2:
            break
        bb = _band(to_baseband(x, fs))
        ps_pe = 10 ** ((cur - to4k) / 10)                  # Ps/Pe in the scoring band
        p_tot = np.mean(np.abs(bb[np.abs(bb) > 0.1 * np.abs(bb).max()]) ** 2)
        pe = p_tot / (1 + ps_pe); ps = p_tot - pe
        need = ps / 10 ** ((target_sinr4k_db - to4k) / 10) - pe
        # real white noise of variance s^2 lands s^2*(FIT_HI-FIT_LO)/FS in the scoring band
        sigma = np.sqrt(max(need, 0) * FS / (FIT_HI - FIT_LO))
        x = x + sigma * rng.standard_normal(x.size)
    return x


if __name__ == "__main__":   # sim validation: gap-SNR vs LS-SINR under known impairments
    import sys
    sys.path.insert(0, ".")
    from arq.phy import RungLink
    from scripts.run_station_sim import make_hf_channel
    from scipy.signal import butter, sosfilt
    rng = np.random.default_rng(1)
    rl = RungLink(0)
    w = np.asarray(rl.transmit_burst([rng.integers(0, 2, rl.k).tolist()]), float)
    lp = butter(3, 3200, 'lowpass', fs=FS, output='sos'); hp = butter(3, 100, 'highpass', fs=FS, output='sos')
    def comp(x):
        r = np.sqrt(np.mean(x ** 2)); return np.tanh(3 * x / r) * r / 3
    pad = np.zeros(24000)
    for name, fn in [("clean", lambda x: x),
                     ("LCUT100+HCUT3200 (linear)", lambda x: sosfilt(lp, sosfilt(hp, x))),
                     ("tanh compression x3 (nonlinear)", comp)]:
        ch = make_hf_channel(FS, cfo_hz=-37.0, snr4k_db=20.0, seed=3)
        y = fn(np.asarray(ch(np.concatenate([pad, w, pad])), float))
        r = ls_sinr(y, w)
        res, info = RungLink(0).receive_burst(y, 1, fs=FS)
        print(f"{name:32s} gap {r['snr4k_gap_db']:5.1f}  LS-SINR {r['sinr4k_db']:5.1f}  "
              f"dist {r['dist_dbc']:6.1f} dBc  cfo {r['cfo_hz']:6.2f}  otalink {info.snr4k_db:5.1f}")
    ch = make_hf_channel(FS, cfo_hz=-37.0, snr4k_db=40.0, seed=4)
    y40 = np.asarray(ch(np.concatenate([pad, w, pad])), float)
    y12 = add_noise_to_sinr(y40, w, 12.0)
    print(f"add_noise_to_sinr 40 -> target 12: measured {ls_sinr(y12, w)['sinr4k_db']:5.1f}")
