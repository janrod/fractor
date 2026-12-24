"""Round 3: pre- or post-filter compression? Kernel shape? What is left after the best model?"""
from common import *
from s1_residual import lsfit, NT
from scipy.signal import welch

PCT = [0.5, 0.8, 0.9, 0.95, 0.98, 0.99, 0.995, 0.999]


def amam(x, y, pct=PCT):
    """Complex gain of y re x per amplitude-of-x percentile band, normalised to the 20..50% band."""
    a = np.abs(x); q = np.quantile(a, [0.2] + pct + [1.0])
    ref_m = (a >= q[0]) & (a < np.quantile(a, 0.5))
    g0 = np.vdot(x[ref_m], y[ref_m]) / np.vdot(x[ref_m], x[ref_m])
    out = []
    for lo, hi in zip(q[1:-1], q[2:]):
        m = (a >= lo) & (a < hi)
        g = np.vdot(x[m], y[m]) / np.vdot(x[m], x[m]) / g0
        out.append((20 * np.log10(abs(g)), np.degrees(np.angle(g))))
    return out


def np_nl(x, y, nb=40):
    """Nonparametric memoryless complex gain table g(|x|); returns g applied to x."""
    a = np.abs(x); q = np.quantile(a, np.linspace(0, 1, nb + 1)); z = x.copy()
    for lo, hi in zip(q[:-1], q[1:]):
        m = (a >= lo) & (a <= hi)
        z[m] = x[m] * (np.vdot(x[m], y[m]) / np.vdot(x[m], x[m]))
    return z


def run(d, idx, t, which="rx"):
    rx_a, tx_a, bits = load(d, idx, t, which)
    rxd, lag, txb, cfo = prep(rx_a, tx_a)
    half = NT // 2; a, b = half, txb.size - half
    y = rxd[lag + a: lag + b]; n = y.size
    lin = design(txb, None, NT, a, b)
    fit, e, h, sinr = lsfit(y, [lin])
    E0 = np.mean(np.abs(e) ** 2)
    print(f"\n=== {os.path.basename(d)} r{idx}_t{t} {which}: ls161 {sinr:.1f}  rxpk {np.abs(rx_a).max():.3f} ===")
    # fine AM/AM of y re fit (post-filter view)
    print("  post-filter AM/AM (pct band -> gain dB / phase deg re 20-50%): " +
          " ".join(f"{p*100:g}%:{g:+.2f}/{ph:+.1f}" for p, (g, ph) in zip(PCT, amam(fit, y))))
    # Wiener two-step: memoryless NL on fit, refit linear, iterate
    z = fit.copy(); best_w = sinr
    for it in range(3):
        u = np_nl(z, y)
        # refit linear on top of NL(fit)? Wiener: y = NL(h*tx) -> refit h with y' = inverse... use gain-corrected y instead
        yc = y * (np.abs(z) / np.maximum(np.abs(u), 1e-12)) * np.exp(-1j * np.angle(u / np.maximum(z, 1e-12)))
        fit2, e2, h2, s2 = lsfit(yc, [lin]); z = fit2
        best_w = s2
    # Hammerstein two-step: memoryless NL on tx (pre-filter), then 161-tap linear
    txs = txb[a - half: b + half]  # the segment the design spans
    # estimate pre-filter signal via regularised deconvolution of y by h
    H = np.fft.fft(h, n); Y = np.fft.fft(y)
    lam = 0.05 * np.max(np.abs(H) ** 2)
    U = Y * np.conj(H) / (np.abs(H) ** 2 + lam)
    u = np.fft.ifft(U)
    # align u to the tx segment (design centre tap lag = half)
    xt = txb[a: b]
    k = T._xcorr_lag(u, xt); u = np.roll(u, -k)
    g_pre = amam(xt, u)
    print("  pre-filter  AM/AM (deconvolved u re tx):                     " +
          " ".join(f"{p*100:g}%:{g:+.2f}/{ph:+.1f}" for p, (g, ph) in zip(PCT, g_pre)))
    # Hammerstein fit: NL(tx) with polynomial orders 3,5,7 through 161 taps each (DOF-corrected)
    cols = [lin]
    for p in (3, 5, 7):
        cols.append(design(txb * np.abs(txb) ** (p - 1), None, NT, a, b))
    _, eh, _, s_h = lsfit(y, cols)
    cols_n = [lin] + [design((txb * np.abs(txb) ** (p - 1))[::-1], None, NT, a, b) for p in (3, 5, 7)]
    _, _, _, s_hn = lsfit(y, cols_n)
    # Wiener polynomial: fit*|fit|^(p-1), memoryless (3 params) + with memory 41 taps each
    colsw = [lin] + [fit[:, None] * np.abs(fit[:, None]) ** (p - 1) for p in (3, 5, 7)]
    _, ew, _, s_w = lsfit(y, colsw)
    colswm = [lin] + [design(np.pad(fit * np.abs(fit) ** (p - 1), (half, half)), None, 41, a, b) for p in (3, 5, 7)]
    _, ewm, _, s_wm = lsfit(y, colswm)
    print(f"  Hammerstein poly(3,5,7)x161: {s_h - sinr:+.2f} dB (null {s_hn - sinr:+.2f})   Wiener poly memoryless {s_w - sinr:+.2f}  Wiener poly x41 {s_wm - sinr:+.2f}   Wiener nonparam iter {best_w - sinr:+.2f}")
    # envelope-memory kernel (Wiener), fine lags
    ks = list(range(-24, 96, 2))
    envc = np.stack([fit * np.roll(np.abs(fit) ** 2, k) for k in ks], axis=1)
    fitk, ek, hk, sk = lsfit(y, [lin, envc])
    c = hk[NT:]; cn = np.abs(c) / np.abs(c).max()
    print(f"  Wiener env-memory kernel ({s_k:+.2f} dB): |c_k|/max at lags(ms): " if False else
          f"  env-memory kernel {sk - sinr:+.2f} dB; |c_k| re max at " +
          " ".join(f"{k/FSB*1e3:+.1f}ms:{v:.2f}" for k, v in zip(ks[::4], cn[::4])))
    # gain-error PSD after the best Wiener model (memoryless nonparam + env memory)
    for name, ee in (("linear only", e), ("after Hammerstein poly", eh), ("after Wiener env-memory", ek)):
        amp = np.abs(fit); thr = np.quantile(amp, 0.4)
        g = ee * np.conj(fit) / np.maximum(amp, 1e-9) ** 2; g[amp < thr] = 0
        f, Pr = welch(np.real(g), fs=FSB, nperseg=512); _, Pi = welch(np.imag(g), fs=FSB, nperseg=512)
        bands = [(0, 100), (100, 300), (300, 1000), (1000, 2000), (2000, 4800)]
        print(f"  gain-err PSD {name:24s} real/imag: " + "  ".join(
            f"{lo}-{hi}:{db(Pr[(f>=lo)&(f<hi)].mean()):5.1f}/{db(Pi[(f>=lo)&(f<hi)].mean()):5.1f}" for lo, hi in bands)
              + f"   residual {db(np.mean(np.abs(ee)**2)):.1f} dB")
    # amplitude-binned residual after env-memory model
    amp = np.abs(fit); q = np.quantile(amp, [0, .2, .4, .6, .8, .9, .95, .99, 1.0])
    print("  residual dB per |fit| bin, linear -> after env-memory: " + "  ".join(
        f"{db(np.mean(np.abs(e[(amp>=lo)&(amp<=hi)])**2)):.1f}->{db(np.mean(np.abs(ek[(amp>=lo)&(amp<=hi)])**2)):.1f}" for lo, hi in zip(q[:-1], q[1:])))
    return dict(sinr=sinr)


if __name__ == "__main__":
    jobs = [("/tmp/qam_eq_tx500_to_ftx1f", 0, t, "rx") for t in range(4)] + \
           [("/tmp/qam_eq_pa10", 0, 0, "rx"), ("/tmp/qam_eq_pa0", 0, 0, "rx"), ("/tmp/qam_eq_w2400", 2, 0, "rx"),
            ("/tmp/qam_eq_tx500_to_ic7300", 0, 0, "rx"), ("/tmp/qam_eq_ftx1f_to_tx500", 0, 0, "rx"),
            ("/tmp/qam_eq_tx500_to_ftx1f", 0, 0, "air")]
    for j in jobs:
        run(*j)
