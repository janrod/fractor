"""Shared loaders for the FTX-1F residual investigation (offline only)."""
import os, sys, re
os.environ.setdefault("OMP_NUM_THREADS", "1"); os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
from pathlib import Path  # noqa: E402
sys.path.insert(0, str(next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())))
sys.path.insert(0, str(next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists()) / "scripts" / "bench" / "two_station_bench"))
import numpy as np
import sinr_tools as T
from arq.phy import RungLink

FSB = T.FS / T.DEC
_TX_CACHE = {}


def load(d, idx, t, which="rx"):
    """Return (rx_audio, tx_audio, bits). TX regenerated from bits, peak-normalised."""
    p = os.path.join(d, f"r{idx}_t{t}_bits.npy")
    bits = np.load(p).astype(int)
    key = (idx, bits.tobytes())
    if key not in _TX_CACHE:
        w = np.asarray(RungLink(idx).transmit_burst([bits.tolist()]), float)
        _TX_CACHE[key] = w / np.abs(w).max() * 0.45
    tx = _TX_CACHE[key]
    cands = [os.path.join(d, f"r{idx}_t{t}_{which}.npy")]
    if which == "rx":
        cands.append(os.path.join(d, f"r{idx}_t{t}_ftx.npy"))
    src = next(c for c in cands if os.path.exists(c))
    return np.load(src).astype(float), tx, bits


def prep(rx_audio, tx_audio):
    """sinr_tools pipeline: baseband, align, derotate CFO, band-limit. -> rxd, lag, txb, cfo."""
    rx = T.to_baseband(rx_audio); tx = T._trim(T.to_baseband(tx_audio))
    lag = T._xcorr_lag(np.abs(rx) - np.abs(rx).mean(), np.abs(tx) - np.abs(tx).mean())
    seg = rx[lag: lag + tx.size]; txs = tx[: seg.size]
    f = T._cfo_fft(seg * np.conj(txs), FSB)
    rxd = T._band(rx * np.exp(-2j * np.pi * f * np.arange(rx.size) / FSB)); txb = T._band(tx)
    lo = max(0, lag - 40); lag = lo + T._xcorr_lag(rxd[lo: lag + txb.size + 40], txb)
    return rxd, lag, txb, f


def design(txb, seg_len, ntaps, start, stop):  # seg_len unused
    """Regression matrix of ntaps lagged copies of txb covering seg[start:stop]."""
    half = ntaps // 2
    return np.stack([txb[start - half + k: stop - half + k] for k in range(ntaps)], axis=1)


def to4k():
    return 10 * np.log10((T.FIT_HI - T.FIT_LO) / T.REF_BW)


def db(x):
    return 10 * np.log10(np.maximum(x, 1e-30))


def caps(d):
    out = []
    for p in sorted(os.listdir(d)):
        m = re.match(r"r(\d+)_t(\d+)_bits\.npy", p)
        if m:
            out.append((int(m.group(1)), int(m.group(2))))
    return out
