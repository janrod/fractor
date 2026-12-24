"""Controls: (a) synthetic twin = FTX 161-tap linear channel + AWGN at the FTX gap SNR, same pipeline;
(b) out-of-band floor in-burst vs gap (signal-dependent noise?); (c) h similarity across bursts and
e=0 decodes of t0 at other equalizer settings."""
from common import *
from s1_residual import lsfit, NT
from s3_mechanism import amam, PCT
from s7_dynamic import limiter_search
from s2_genie import decoder, rebuild, nerr
from scipy.signal import welch, lfilter

D = "/tmp/qam_eq_tx500_to_ftx1f"


def signatures(y, fit, lin, label):
    n = y.size; half = NT // 2
    e = y - fit
    amp = np.abs(fit); strong = amp > np.quantile(amp, 0.6)
    g = y * np.conj(fit) / amp ** 2
    colswm = [lin] + [design(np.pad(fit * np.abs(fit) ** (p - 1), (half, half)), None, 41, half, n + half) for p in (3, 5, 7)]
    _, _, _, s_wm = lsfit(y, colswm); _, _, _, s0 = lsfit(y, [lin])
    u = fit / np.maximum(amp, 1e-12); er = np.real(e * np.conj(u)); et = np.imag(e * np.conj(u))
    print(f"  {label:34s}: ls161 {s0:5.1f}  AM/AM " + " ".join(f"{p*100:g}%:{gg:+.2f}" for p, (gg, ph) in zip(PCT, amam(fit, y)))
          + f"  | g_r std {np.real(g[strong]).std():.3f} imag {np.imag(g[strong]).std():.3f}  rad-tan {db(np.mean(er**2)) - db(np.mean(et**2)):+.1f} dB"
          f"  | Wiener poly x41 {s_wm - s0:+.2f} dB  limiter {limiter_search(y, fit, fit)[0]:+.2f} dB  corr(|e|2,|fit|2) {np.corrcoef(np.abs(e)**2, amp**2)[0,1]:+.2f}")


if __name__ == "__main__":
    rng = np.random.default_rng(5)
    print("(a) synthetic twin through the identical pipeline")
    hs = {}
    for t in range(4):
        rx_a, tx_a, bits = load(D, 0, t, "rx")
        rxd, lag, txb, cfo = prep(rx_a, tx_a)
        half = NT // 2; a, b = half, txb.size - half
        y = rxd[lag + a: lag + b]; lin = design(txb, None, NT, a, b)
        fit, e, h, sinr = lsfit(y, [lin]); hs[t] = h
        if t == 0:
            signatures(y, fit, lin, "FTX r0_t0 measured")
            # twin: same linear channel, AWGN at the gap noise level (in-band), no nonlinearity
            nzg = T._band(rxd)[200: lag - 200]; Pn = np.mean(np.abs(nzg) ** 2)
            for k, scale in enumerate((1.0, 10 ** (0.5), 10 ** (1.0))):
                w = np.sqrt(Pn * scale / 2) * (rng.standard_normal(n := y.size) + 1j * rng.standard_normal(n))
                w = T._band(np.pad(w, 200))[200:-200]                        # same band shaping
                w *= np.sqrt(Pn * scale / np.mean(np.abs(w) ** 2))
                ysim = lin @ h + w
                fit_s, e_s, h_s, s_s = lsfit(ysim, [lin])
                signatures(ysim, fit_s, lin, f"twin: h(t0)+AWGN gap{10*np.log10(scale):+.0f} dB")
            # twin with a memoryless soft compressor (tanh on the envelope) to show what one looks like
            ylin = lin @ h; r = np.sqrt(np.mean(np.abs(ylin) ** 2))
            for k_ in (1.0, 1.5):
                env = np.abs(ylin); comp = np.tanh(k_ * env / r) / (k_ / r); ysim = comp * np.exp(1j * np.angle(ylin))
                w = np.sqrt(Pn / 2) * (rng.standard_normal(y.size) + 1j * rng.standard_normal(y.size)); w = T._band(np.pad(w, 200))[200:-200]
                ysim = T._band(np.pad(ysim, 200))[200:-200] + w
                fit_s, e_s, h_s, s_s = lsfit(ysim, [lin])
                signatures(ysim, fit_s, lin, f"twin: tanh env compressor k={k_}")
    print("(c) 161-tap h similarity across FTX rung-0 bursts (|<h_i,h_j>|/|h_i||h_j|):")
    for i in range(4):
        print("   t%d: " % i + " ".join(f"{abs(np.vdot(hs[i], hs[j])) / np.linalg.norm(hs[i]) / np.linalg.norm(hs[j]):.3f}" for j in range(4)))
    print("(b) out-of-band floor (dB/Hz) in-burst vs gap, 3300-3900 Hz and 30-120 Hz audio:")
    for d, idx, t in [("/tmp/qam_eq_w4000", 2, 0), ("/tmp/qam_eq_w4000", 2, 1), (D, 0, 0), ("/tmp/qam_eq_tx500_to_ic7300", 0, 0), ("/tmp/qam_eq_ftx1f_to_tx500", 0, 0)]:
        rx_a, tx_a, bits = load(d, idx, t, "rx")
        rxd, lag, txb, cfo = prep(rx_a, tx_a)
        lag48 = (lag + 200) * T.DEC  # approx position in the 48 kHz audio
        n48 = txb.size * T.DEC
        gap = rx_a[int(0.05 * T.FS): max(int(0.05 * T.FS) + 4096, lag48 - int(0.05 * T.FS))]
        burst = rx_a[lag48 + int(0.02 * T.FS): lag48 + n48 - int(0.02 * T.FS)]
        f, Pg = welch(gap, fs=T.FS, nperseg=2048); _, Pb = welch(burst, fs=T.FS, nperseg=2048)
        def bandmed(P, lo, hi): return db(np.median(P[(f > lo) & (f < hi)]))
        print(f"  {os.path.basename(d):22s} r{idx}_t{t}: 3300-3900: gap {bandmed(Pg,3300,3900):6.1f} burst {bandmed(Pb,3300,3900):6.1f} ({bandmed(Pb,3300,3900)-bandmed(Pg,3300,3900):+.1f})"
              f"   4000-5000: gap {bandmed(Pg,4000,5000):6.1f} burst {bandmed(Pb,4000,5000):6.1f} ({bandmed(Pb,4000,5000)-bandmed(Pg,4000,5000):+.1f})"
              f"   30-120: gap {bandmed(Pg,30,120):6.1f} burst {bandmed(Pb,30,120):6.1f} ({bandmed(Pb,30,120)-bandmed(Pg,30,120):+.1f})"
              f"   in-band 1000-2000: gap {bandmed(Pg,1000,2000):6.1f} burst {bandmed(Pb,1000,2000):6.1f}")
    print("(c2) e=0 genie decode of t0 / t1 at other equalizer settings:")
    for lab, frac, nt in [("SS n12", False, 12), ("SS n16", False, 16), ("T2 n12", True, 12), ("T2 n16", True, 16), ("T2 n20", True, 20)]:
        dec = decoder(0, frac, nt)
        row = []
        for t in (0, 1):
            rx_a, tx_a, bits = load(D, 0, t, "rx")
            rxd, lag, txb, cfo = prep(rx_a, tx_a)
            half = NT // 2; a, b = half, txb.size - half
            y = rxd[lag + a: lag + b]; fit, e, h, sinr = lsfit(y, [design(txb, None, NT, a, b)])
            row.append(f"t{t}: raw {nerr(dec(rx_a)[0], bits)}e  e=0 {nerr(dec(rebuild(rxd, lag, a, fit))[0], bits)}e  e-6dB {nerr(dec(rebuild(rxd, lag, a, fit + e * 10 ** (-6/20)))[0], bits)}e")
        print(f"  {lab}: " + "  |  ".join(row), flush=True)
