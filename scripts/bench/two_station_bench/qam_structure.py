"""Offline: WHAT is the FTX-1F's structured 16QAM impairment? (no radio, reads qam_diagnose.py captures)

Step 0 (2026-09-12) showed the FTX adds ~-20 dBc in-band distortion that is WORSE than Gaussian
noise of equal power (the clean AirSpy capture decodes 3/3 when noised down to the FTX's own
LS-SINR, the FTX capture fails). Three candidate structures, each measured here against the known
transmitted waveform, FTX vs AirSpy:

  1. time variation  -- LS-SINR vs number of fit blocks (1..24). A static channel gives a flat
     curve; slow gain/phase wander that a per-frame-static decoder cannot follow shows as SINR
     rising with more blocks. Plus the 10 ms complex-gain trajectory g(t): phase wander (deg rms,
     p-p, dominant frequency) and gain wander (dB rms). 16QAM's outer points sit +/-13.3 deg from
     their neighbours vs +/-22.5 deg for 8PSK -- twice the phase sensitivity.
  2. nonlinearity    -- AM/AM (gain vs input amplitude) and AM/PM (phase vs input amplitude).
  3. genie decode    -- remove the measured g(t) from the FTX capture and re-decode. If the
     corrected capture decodes where the raw one fails, the wander IS the mechanism, and a
     decision-directed phase/gain tracker in the receiver is the fix.

Usage (repo root):  python scripts/bench/two_station_bench/qam_structure.py [capture dir]
"""
import os, sys
import numpy as np
from scipy.signal import resample_poly
sys.path.insert(0, ".")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sinr_tools as T
from arq.phy import RungLink

D = sys.argv[1] if len(sys.argv) > 1 else "/tmp/qam_diag"
RUNG = int(os.environ.get("RUNG", "0"))
FSB = T.FS / T.DEC
NT = 41; HALF = NT // 2
W = 96                                       # 10 ms windows at 9.6 kHz (24 symbols)


def prep(rx_audio, tx_audio):
    """Align, derotate, band-limit (sinr_tools pipeline). Returns rxd (full), lag, txb."""
    rx = T.to_baseband(rx_audio); tx = T._trim(T.to_baseband(tx_audio))
    lag = T._xcorr_lag(np.abs(rx) - np.abs(rx).mean(), np.abs(tx) - np.abs(tx).mean())
    seg = rx[lag: lag + tx.size]; txs = tx[: seg.size]
    f = T._cfo_fft(seg * np.conj(txs), FSB)
    rxd = T._band(rx * np.exp(-2j * np.pi * f * np.arange(rx.size) / FSB)); txb = T._band(tx)
    lo = max(0, lag - 40); lag = lo + T._xcorr_lag(rxd[lo: lag + txb.size + 40], txb)
    return rxd, lag, txb, f


def fit_blocks(seg, txb, nb):
    """LS-SINR with the burst split into nb independently fitted blocks. The residual is
    DOF-corrected (x n/(n-NT)): an NT-tap fit to a short block soaks up noise, which would
    otherwise make 'more blocks' look better even on a perfectly static channel -- faking the
    very time-variation signature this sweep looks for. Blocks shorter than 2*NT are skipped."""
    edges = np.linspace(0, seg.size, nb + 1).astype(int); S = E = 0.0; cnt = 0
    for a, b in zip(edges[:-1], edges[1:]):
        a2, b2 = max(a, HALF), min(b, seg.size - HALF)
        n = b2 - a2
        if n < 2 * NT: continue
        A = np.stack([txb[a2 - HALF + k: b2 - HALF + k] for k in range(NT)], axis=1)
        y = seg[a2:b2]; h, *_ = np.linalg.lstsq(A, y, rcond=None); r = y - A @ h
        S += np.sum(np.abs(A @ h) ** 2); E += np.sum(np.abs(r) ** 2) * n / (n - NT); cnt += n
    if cnt == 0 or E <= 0:
        return float("nan")
    return 10 * np.log10(S / E) + 10 * np.log10((T.FIT_HI - T.FIT_LO) / T.REF_BW)


def single_fit(seg, txb):
    A = np.stack([txb[HALF + k - HALF: seg.size - HALF + k - HALF] for k in range(NT)], axis=1)
    y = seg[HALF: seg.size - HALF]; h, *_ = np.linalg.lstsq(A, y, rcond=None)
    return y, A @ h


def trajectory(y, fit):
    n = y.size // W
    g = np.array([np.vdot(fit[i*W:(i+1)*W], y[i*W:(i+1)*W]) / np.vdot(fit[i*W:(i+1)*W], fit[i*W:(i+1)*W])
                  for i in range(n)])
    ph = np.degrees(np.unwrap(np.angle(g))); ph -= ph.mean()
    gd = 20 * np.log10(np.abs(g)); gd -= gd.mean()
    return g, ph, gd


def dominant(x, dt):
    if x.size < 8: return float("nan")
    X = np.abs(np.fft.rfft((x - x.mean()) * np.hanning(x.size), 8 * x.size)); f = np.fft.rfftfreq(8 * x.size, dt)
    return float(f[1:][np.argmax(X[1:])])


def am_curves(y, fit, nbins=8):
    a = np.abs(fit); q = np.quantile(a, np.linspace(0.05, 0.995, nbins + 1)); out = []
    for lo, hi in zip(q[:-1], q[1:]):
        m = (a >= lo) & (a < hi)
        r = np.vdot(fit[m], y[m]) / np.vdot(fit[m], fit[m])
        out.append((0.5 * (lo + hi) / a.max(), 20 * np.log10(abs(r)), np.degrees(np.angle(r))))
    g0, p0 = out[0][1], out[0][2]
    return [(x, g - g0, p - p0) for x, g, p in out]


def rebuild_audio(rxd, lag, y_corr, fs_out=48000.0):
    """Put a corrected baseband burst back into the full capture and return passband audio."""
    z = rxd.copy(); z[lag + HALF: lag + HALF + y_corr.size] = y_corr
    z48 = resample_poly(z, T.DEC, 1)
    n = np.arange(z48.size)
    return 2 * np.real(z48 * np.exp(2j * np.pi * T.FC * n / fs_out))


def decode(audio, frames):
    r = RungLink(RUNG); res, info = r.receive_burst(np.asarray(audio, float), 1, fs=r.fs)
    ok = res[0].bits is not None and np.array_equal(res[0].bits, np.asarray(frames[0], int))
    return ok, info.snr4k_db


if __name__ == "__main__":
    tx_ref = np.fromfile(os.path.join(D, "tx_ref.f32"), np.float32).astype(float)
    frames = [np.random.default_rng(0).integers(0, 2, RungLink(RUNG).k).tolist()]  # qam_diagnose's frame
    caps = {"AirSpy": np.load(os.path.join(D, "airspy_audio.npy")), "FTX": np.load(os.path.join(D, "ftx_audio.npy"))}
    res = {}
    for tag, x in caps.items():
        rxd, lag, txb, f = prep(x, tx_ref)
        seg = rxd[lag: lag + txb.size]
        curve = [(nb, fit_blocks(seg, txb, nb)) for nb in (1, 3, 6, 12, 24)]
        y, fit = single_fit(seg, txb)
        g, ph, gd = trajectory(y, fit)
        res[tag] = (rxd, lag, y, fit, g)
        print(f"\n== {tag} (cfo {f:+.2f} Hz, burst {seg.size / FSB:.2f} s) ==")
        print("  LS-SINR@4k vs fit blocks: " + "  ".join(f"{nb}:{s:5.1f}" for nb, s in curve))
        print(f"  phase wander (10 ms): rms {ph.std():5.2f} deg  p-p {np.ptp(ph):5.2f} deg  "
              f"dominant {dominant(ph, W / FSB):5.1f} Hz")
        print(f"  gain  wander (10 ms): rms {gd.std():5.2f} dB   p-p {np.ptp(gd):5.2f} dB  "
              f"dominant {dominant(gd, W / FSB):5.1f} Hz")
        print("  AM/AM & AM/PM (input amplitude re max -> gain dB, phase deg, re lowest bin):")
        for a, gdb, pdeg in am_curves(y, fit):
            print(f"     {a:4.2f}: {gdb:+6.2f} dB  {pdeg:+6.2f} deg")
    print("\n== genie decode: remove the measured 10 ms gain/phase trajectory, re-decode ==")
    for tag in caps:
        rxd, lag, y, fit, g = res[tag]
        t = (np.arange(g.size) + 0.5) * W; tt = np.arange(y.size)
        ph = np.interp(tt, t, np.unwrap(np.angle(g))); mag = np.interp(tt, t, np.abs(g))
        variants = {"rebuilt, uncorrected (pipeline control)": y,
                    "phase-corrected": y * np.exp(-1j * ph),
                    "phase+gain-corrected": y * np.exp(-1j * ph) / mag * mag.mean()}
        for name, yc in variants.items():
            ok, snr = decode(rebuild_audio(rxd, lag, yc), frames)
            print(f"  {tag:>6} {name:40s}: {'OK' if ok else 'FAIL'}  (snr4k {snr:5.1f})")
