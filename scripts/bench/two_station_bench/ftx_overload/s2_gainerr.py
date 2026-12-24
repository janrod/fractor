"""Round 2: is the residual a fast real gain modulation? Where in the chain?"""
from common import *
from s1_residual import lsfit, NT
from scipy.signal import welch


def run(d, idx, t, which="rx"):
    rx_a, tx_a, bits = load(d, idx, t, which)
    rxd, lag, txb, cfo = prep(rx_a, tx_a)
    half = NT // 2; a, b = half, txb.size - half
    y = rxd[lag + a: lag + b]; n = y.size
    lin = design(txb, None, NT, a, b)
    fit, e, h, sinr = lsfit(y, [lin])
    print(f"\n=== {os.path.basename(d)} r{idx}_t{t} {which}: ls161 {sinr:.1f} ===")
    # 1. per-sample gain error spectrum (samples with |fit| >= 40th pct)
    amp = np.abs(fit); thr = np.quantile(amp, 0.4)
    g = e * np.conj(fit) / np.maximum(amp, 1e-9) ** 2
    g[amp < thr] = 0  # gate (crude): zeros do not add power but widen the spectrum slightly
    w = (amp >= thr).mean()
    f, Pr = welch(np.real(g), fs=FSB, nperseg=512); _, Pi = welch(np.imag(g), fs=FSB, nperseg=512)
    bands = [(0, 50), (50, 200), (200, 500), (500, 1000), (1000, 2000), (2000, 4800)]
    print("  gain-err PSD (dB, real/imag) per modulation band: " + "  ".join(
        f"{lo}-{hi}:{db(Pr[(f>=lo)&(f<hi)].mean()):5.1f}/{db(Pi[(f>=lo)&(f<hi)].mean()):5.1f}" for lo, hi in bands))
    gr = np.real(g[amp >= thr]); gi = np.imag(g[amp >= thr])
    print(f"  gain-err rms: real {gr.std():.4f} ({20*np.log10(gr.std()):.1f} dB)  imag {gi.std():.4f}  mean real {gr.mean():+.4f}")
    # 1b. spectrum of the residual power envelope
    p = np.abs(e) ** 2; f2, Pp = welch(p - p.mean(), fs=FSB, nperseg=1024)
    m = (f2 > 20) & (f2 < 4800); k = np.argmax(Pp[m])
    print(f"  |e|^2 envelope spectrum peak/median {db(Pp[m][k]) - db(np.median(Pp[m])):.1f} dB at {f2[m][k]:.0f} Hz")
    # 2. residual power vs signal power cross-correlation over lags (+/- 20 ms)
    ps = np.abs(fit) ** 2; pe = p
    L = int(0.02 * FSB)
    cc = [np.corrcoef(pe[L:-L], ps[L + k:n - L + k])[0, 1] for k in range(-L, L + 1)]
    cc = np.array(cc); k0 = np.argmax(cc)
    print(f"  corr(|e|^2(t), |fit|^2(t+k)): peak {cc[k0]:+.3f} at k={(k0-L)/FSB*1e3:+.2f} ms;"
          f"  at -5ms {cc[L-48]:+.3f} -1ms {cc[L-10]:+.3f} 0 {cc[L]:+.3f} +1ms {cc[L+10]:+.3f} +5ms {cc[L+48]:+.3f} +10ms {cc[L+96]:+.3f}")
    # 3. envelope-memory models (DOF-corrected), with null controls
    def env_cols(base, envsrc, ks):
        return [np.stack([base * np.roll(np.abs(envsrc) ** 2, k) for k in ks], axis=1)]
    ks_post = list(range(-8, 0)) + list(range(0, 64, 2)) + list(range(64, 480, 16))   # -0.8 ms .. +50 ms
    _, _, _, s_w = lsfit(y, [lin] + env_cols(fit, fit, ks_post))
    _, _, _, s_w0 = lsfit(y, [lin] + env_cols(fit, fit, [0])) # memoryless 3rd
    rng = np.random.default_rng(1)
    _, _, _, s_wn = lsfit(y, [lin] + env_cols(fit, fit[::-1], ks_post))
    # Hammerstein version: tx(t)|tx(t-k)|^2 then the linear filter (approximate: 41 taps on each)
    print(f"  Wiener env-memory model (fit*|fit(t-k)|^2, {len(ks_post)} lags): {s_w - sinr:+.2f} dB  memoryless {s_w0 - sinr:+.2f}  null {s_wn - sinr:+.2f}")
    # 4. finer complex-gain / real-gain windows
    for W in (8, 16, 32):
        nw = n // W
        yc = y[: nw * W].reshape(nw, W); fc = fit[: nw * W].reshape(nw, W)
        gc = np.sum(np.conj(fc) * yc, axis=1) / np.sum(np.abs(fc) ** 2, axis=1)
        gr_ = np.real(gc)
        ec = (yc - fc * gc[:, None]).ravel(); er = (yc - fc * gr_[:, None]).ravel()
        e0 = (yc - fc).ravel()
        base = np.mean(np.abs(e0) ** 2)
        print(f"  W={W:2d} ({W/FSB*1e3:.1f} ms): complex-gain removal {db(base) - db(np.mean(np.abs(ec)**2) * nw*W/(nw*W - 2*nw)):+.2f} dB"
              f"   real-gain removal {db(base) - db(np.mean(np.abs(er)**2) * nw*W/(nw*W - nw)):+.2f} dB")
    # 5. longer linear fits
    for nt in (321, 481, 641):
        hh = nt // 2; aa, bb = hh, txb.size - hh
        _, _, _, s = lsfit(rxd[lag + aa: lag + bb], [design(txb, None, nt, aa, bb)])
        print(f"  linear {nt} taps: {s:.2f} dB (161: {sinr:.2f})")
    # 6. nonparametric memoryless AM/AM+AM/PM on the fit (Wiener), 40 bins
    q = np.quantile(amp, np.linspace(0, 1, 41)); yc = y.copy()
    for lo, hi in zip(q[:-1], q[1:]):
        m = (amp >= lo) & (amp <= hi)
        gg = np.vdot(fit[m], y[m]) / np.vdot(fit[m], fit[m]); yc[m] = y[m] / gg
    e2 = yc - fit
    print(f"  nonparametric AM/AM+PM (40 bins) on fit: {db(np.mean(np.abs(e)**2)) - db(np.mean(np.abs(e2)**2) * n/(n-80)):+.2f} dB")
    top = amp >= q[-3]
    gg = np.vdot(fit[top], y[top]) / np.vdot(fit[top], fit[top]); gm = np.vdot(fit[~top], y[~top]) / np.vdot(fit[~top], fit[~top])
    print(f"  top-5% complex gain re rest: {20*np.log10(abs(gg/gm)):+.2f} dB, {np.degrees(np.angle(gg/gm)):+.2f} deg")
    # 7. preamble vs data PAPR
    pre = 256 * 4 - half
    print(f"  PAPR fit: preamble {db(np.max(amp[:pre])**2) - db(np.mean(amp[:pre]**2)):.1f} dB  data {db(np.max(amp[pre:])**2) - db(np.mean(amp[pre:]**2)):.1f} dB;"
          f"  residual preamble {db(np.mean(np.abs(e[:pre])**2)):.1f} data {db(np.mean(np.abs(e[pre:])**2)):.1f}")
    # 8. raw-audio quantisation check
    x = rx_a[np.abs(rx_a) > 0]
    u = np.unique(np.round(x * 2 ** 24)); dif = np.diff(u); step = np.min(dif[dif > 0]) / 2 ** 24
    print(f"  raw audio: peak {np.abs(rx_a).max():.3f}  min step {step:.2e} (~{np.log2(1/step):.1f} bits)  distinct values {u.size}")


if __name__ == "__main__":
    for j in [("/tmp/qam_eq_tx500_to_ftx1f", 0, 0, "rx"), ("/tmp/qam_eq_tx500_to_ftx1f", 0, 3, "rx"),
              ("/tmp/qam_eq_tx500_to_ftx1f", 0, 0, "air"),
              ("/tmp/qam_eq_tx500_to_ic7300", 0, 0, "rx"), ("/tmp/qam_eq_ftx1f_to_tx500", 0, 0, "rx")]:
        run(*j)
