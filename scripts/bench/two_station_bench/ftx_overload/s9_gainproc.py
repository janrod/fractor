"""The gain process itself: g_r(t) = Re(y conj fit)/|fit|^2 on strong samples. Bandwidth (acf),
distribution (bimodal gating vs smooth), impulsiveness of the residual (top-1% power share)."""
from common import *
from s1_residual import lsfit, NT


def run(d, idx, t, which="rx"):
    rx_a, tx_a, bits = load(d, idx, t, which)
    rxd, lag, txb, cfo = prep(rx_a, tx_a)
    half = NT // 2; a, b = half, txb.size - half
    y = rxd[lag + a: lag + b]; n = y.size
    fit, e, h, sinr = lsfit(y, [design(txb, None, NT, a, b)])
    amp = np.abs(fit); strong = amp > np.quantile(amp, 0.6)
    g = y * np.conj(fit) / amp ** 2
    gr = np.real(g); gi = np.imag(g)
    # residual impulsiveness
    p = np.abs(e) ** 2; ps = np.sort(p)[::-1]
    share1 = ps[: n // 100].sum() / p.sum(); share10 = ps[: n // 10].sum() / p.sum()
    kurt = np.mean(p ** 2) / np.mean(p) ** 2
    # gain process stats on strong samples
    grs = gr[strong]; gis = gi[strong]
    qs = np.quantile(grs, [0.01, 0.05, 0.25, 0.5, 0.75, 0.95, 0.99])
    # acf of gr over all samples (masked mean-removed), lags in samples
    x = np.where(strong, gr - grs.mean(), 0.0); w = strong.astype(float)
    def acf(k):
        return np.sum(x[:-k] * x[k:]) / np.sum(w[:-k] * w[k:]) if k > 0 else np.sum(x * x) / np.sum(w)
    r0 = acf(0); ac = [acf(k) / r0 for k in (1, 2, 4, 8, 16, 32, 64)]
    # fraction of strong samples with |y|/|fit| < 0.5 (gating) and > 1.3
    ratio = np.abs(y[strong]) / amp[strong]
    s1 = f"{os.path.basename(d):22s} r{idx}_t{t} {which}: ls161 {sinr:5.1f} | residual top1% share {share1*100:4.1f}%  top10% {share10*100:4.1f}%  kurt {kurt:4.1f}"
    s2 = f" | g_r std {grs.std():.3f} (imag {gis.std():.3f}) pct1/5/25/50/75/95/99 " + "/".join(f"{v:+.2f}" for v in qs)
    s3 = " | acf@0.1/0.2/0.4/0.8/1.7/3.3/6.7ms " + "/".join(f"{v:.2f}" for v in ac)
    s4 = f" | |y|/|fit|<0.5: {np.mean(ratio < 0.5)*100:.1f}%  >1.3: {np.mean(ratio > 1.3)*100:.1f}%"
    print(s1 + s2 + s3 + s4)


if __name__ == "__main__":
    for j in [("/tmp/qam_eq_tx500_to_ftx1f", 0, 0), ("/tmp/qam_eq_tx500_to_ftx1f", 0, 1), ("/tmp/qam_eq_tx500_to_ftx1f", 0, 2),
              ("/tmp/qam_eq_tx500_to_ftx1f", 2, 0), ("/tmp/qam_eq_pa0", 0, 0),
              ("/tmp/qam_eq_tx500_to_ic7300", 0, 0), ("/tmp/qam_eq_ftx1f_to_tx500", 0, 0), ("/tmp/qam_eq_tx500_to_ftx1f", 0, 0, "air")]:
        run(*j)
