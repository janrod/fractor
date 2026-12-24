"""Audio-domain knee: residual power vs instantaneous |audio| of the linear prediction, at 48 kHz.
A fixed-level clipper shows a break at its threshold; a smooth compressor does not."""
from common import *
from s1_residual import lsfit, NT
from scipy.signal import resample_poly

EDGES = np.array([0, .05, .10, .15, .20, .25, .28, .30, .32, .34, .36, .38, .40, .45])


def run(d, idx, t, which="rx"):
    rx_a, tx_a, bits = load(d, idx, t, which)
    rxd, lag, txb, cfo = prep(rx_a, tx_a)
    half = NT // 2; a, b = half, txb.size - half
    y = rxd[lag + a: lag + b]
    fit, e, h, sinr = lsfit(y, [design(txb, None, NT, a, b)])
    # rebuild the linear prediction and the residual as 48 kHz real audio (same derotation frame)
    def up(z):
        z48 = resample_poly(z, T.DEC, 1); nn = np.arange(z48.size)
        return 2 * np.real(z48 * np.exp(2j * np.pi * (T.FC + cfo) * nn / T.FS))
    fa = up(fit); ea = up(e)
    # the band-limited fit under-represents the true audio peak slightly; report relative to its own max too
    scale = np.abs(rx_a).max() / np.abs(fa + ea).max()
    fa *= scale; ea *= scale
    rows = []
    for lo, hi in zip(EDGES[:-1], EDGES[1:]):
        m = (np.abs(fa) >= lo) & (np.abs(fa) < hi)
        rows.append((lo, hi, m.sum(), db(np.mean(ea[m] ** 2)) if m.sum() > 50 else np.nan,
                     np.mean(np.sign(fa[m]) * ea[m]) / np.mean(np.abs(fa[m])) if m.sum() > 50 else np.nan))
    print(f"\n{os.path.basename(d)} r{idx}_t{t} {which}: ls161 {sinr:.1f}, audio peak {np.abs(rx_a).max():.3f}; residual power (dB) and mean radial error (re |fit|) per |fit_audio| bin:")
    print("   " + "  ".join(f"{lo:.2f}-{hi:.2f}:{r:6.1f}({g:+.3f},{n})" for lo, hi, n, r, g in rows))


if __name__ == "__main__":
    for j in [("/tmp/qam_eq_tx500_to_ftx1f", 0, 0), ("/tmp/qam_eq_tx500_to_ftx1f", 0, 2), ("/tmp/qam_eq_pa0", 0, 1),
              ("/tmp/qam_eq_ftx1f_to_tx500", 0, 0), ("/tmp/qam_eq_tx500_to_ic7300", 0, 0)]:
        run(*j)
