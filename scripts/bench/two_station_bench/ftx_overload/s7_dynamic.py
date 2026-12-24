"""Round 4: fluctuation-driven gain? (a) AM/AM on ABSOLUTE amplitude, preamble vs data;
(b) 3-parameter peak-limiter model (threshold, attack, release) driven by |fit| and by |y|;
(c) per-sub-band vs broadband time-varying real gain (NR-like per-bin gain vs one limiter gain)."""
from common import *
from s1_residual import lsfit, NT
from scipy.signal import firwin


def amam_abs(x, y, edges):
    out = []
    a = np.abs(x)
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = (a >= lo) & (a < hi)
        if m.sum() < 30:
            out.append((np.nan, m.sum())); continue
        g = np.vdot(x[m], y[m]) / np.vdot(x[m], x[m]); out.append((20 * np.log10(abs(g)), m.sum()))
    return out


def peak_det(env, att, rel):
    """One-pole peak detector: fast attack (att samples), slow release (rel samples)."""
    out = np.empty_like(env); p = env[0]
    ca = np.exp(-1 / max(att, 1e-6)); cr = np.exp(-1 / max(rel, 1e-6))
    for i, v in enumerate(env):
        p = ca * p + (1 - ca) * v if v > p else cr * p + (1 - cr) * v
        out[i] = p
    return out


def limiter_search(y, fit, drive):
    """Grid search: y ~= fit * g(t), g = min(1, thr/pk(t))^slope  -> best residual gain (3-4 params)."""
    base = np.mean(np.abs(y - fit) ** 2); best = (0, None)
    env = np.abs(drive); ref = np.sqrt(np.mean(env ** 2))
    for att in (0.5, 2, 6):
        for rel in (0.5, 4, 10, 25, 60):
            pk = peak_det(env, att, rel) / ref
            for thr in (0.5, 0.8, 1.0, 1.3, 1.6, 2.0):
                for slope in (0.15, 0.3, 0.5, 0.8, 1.0):
                    g = np.minimum(1.0, (thr / np.maximum(pk, 1e-9)) ** slope)
                    # allow an overall complex gain refit
                    c = np.vdot(fit * g, y) / np.vdot(fit * g, fit * g)
                    r = np.mean(np.abs(y - c * fit * g) ** 2)
                    gain = db(base) - db(r)
                    if gain > best[0]:
                        best = (gain, (att, rel, thr, slope))
    return best


def subband_gain(y, fit, W, nb):
    """Per-window real gain, one broadband vs one per sub-band. Returns (gain_bb_db, gain_sb_db), DOF-corrected."""
    n = y.size; nw = n // W
    lo, hi = T.FIT_LO - T.FC, T.FIT_HI - T.FC
    edges = np.linspace(lo, hi, nb + 1)
    taps = 301
    def bp(z, a, b):
        h = firwin(taps, (b - a) / 2, fs=FSB) * np.exp(2j * np.pi * (a + b) / 2 * (np.arange(taps) - taps // 2) / FSB)
        return np.convolve(z, h, mode="same")
    e0 = y - fit
    yc = y[: nw * W].reshape(nw, W); fc = fit[: nw * W].reshape(nw, W)
    gr = np.real(np.sum(np.conj(fc) * yc, axis=1)) / np.sum(np.abs(fc) ** 2, axis=1)
    e_bb = (yc - fc * gr[:, None]).ravel()
    e_sb = np.zeros(nw * W, complex)
    for a, b in zip(edges[:-1], edges[1:]):
        ys = bp(y, a, b)[: nw * W].reshape(nw, W); fs_ = bp(fit, a, b)[: nw * W].reshape(nw, W)
        g = np.real(np.sum(np.conj(fs_) * ys, axis=1)) / np.sum(np.abs(fs_) ** 2, axis=1)
        e_sb += (ys - fs_ * g[:, None]).ravel()
    # the sub-band filters do not sum exactly to the band-limited y; reference by the same decomposition with g=1
    e_sb0 = np.zeros(nw * W, complex)
    for a, b in zip(edges[:-1], edges[1:]):
        e_sb0 += (bp(y, a, b) - bp(fit, a, b))[: nw * W]
    N = nw * W
    g_bb = db(np.mean(np.abs(e0[:N]) ** 2)) - db(np.mean(np.abs(e_bb) ** 2) * N / (N - nw))
    g_sb = db(np.mean(np.abs(e_sb0) ** 2)) - db(np.mean(np.abs(e_sb) ** 2) * N / (N - nb * nw))
    return g_bb, g_sb


def run(d, idx, t, which="rx"):
    rx_a, tx_a, bits = load(d, idx, t, which)
    rxd, lag, txb, cfo = prep(rx_a, tx_a)
    half = NT // 2; a, b = half, txb.size - half
    y = rxd[lag + a: lag + b]; n = y.size
    fit, e, h, sinr = lsfit(y, [design(txb, None, NT, a, b)])
    print(f"\n=== {os.path.basename(d)} r{idx}_t{t} {which}: ls161 {sinr:.1f} ===")
    pre = 256 * 4 - half
    amax = np.abs(fit).max(); edges = np.array([0, .2, .35, .5, .6, .7, .8, .9, 1.0]) * amax
    gp = amam_abs(fit[:pre], y[:pre], edges); gd = amam_abs(fit[pre:], y[pre:], edges)
    ref_p = gp[1][0]; ref_d = gd[1][0]
    print("  AM/AM abs amp (re max) preamble | data  (gain dB re 0.2-0.35 bin, n):")
    print("   " + "  ".join(f"{(lo+hi)/2/amax:.2f}: {g - ref_p:+5.2f}({c}) | {g2 - ref_d:+5.2f}({c2})" for (lo, hi), (g, c), (g2, c2) in zip(zip(edges[:-1], edges[1:]), gp, gd)))
    bl = limiter_search(y, fit, fit); by = limiter_search(y, fit, y)
    print(f"  limiter model on |fit|: {bl[0]:+.2f} dB (att,rel,thr,slope)={bl[1]}   on |y|: {by[0]:+.2f} dB {by[1]}")
    for W in (48, 96):
        gbb, gsb = subband_gain(y, fit, W, 6)
        print(f"  W={W} ({W/FSB*1e3:.0f} ms) real-gain removal: broadband {gbb:+.2f} dB   6 sub-bands {gsb:+.2f} dB")


if __name__ == "__main__":
    for j in [("/tmp/qam_eq_tx500_to_ftx1f", 0, 0), ("/tmp/qam_eq_tx500_to_ftx1f", 0, 2), ("/tmp/qam_eq_tx500_to_ftx1f", 2, 1),
              ("/tmp/qam_eq_tx500_to_ic7300", 0, 0), ("/tmp/qam_eq_ftx1f_to_tx500", 0, 0), ("/tmp/qam_eq_tx500_to_ftx1f", 0, 0, "air")]:
        run(*j)
