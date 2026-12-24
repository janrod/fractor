"""Receiver-side fix candidate: a memoryless expander G(|y|) that undoes the FTX's envelope
compression. Derived from ONE burst against the known TX (post-filter view), then applied blind
to the other bursts (no TX knowledge at apply time). Report LS-SINR before/after and decode."""
from common import *
from s1_residual import lsfit, NT
from s2_genie import decoder, rebuild, nerr
from scipy.signal import resample_poly

NB = 24


def fit_expander(d, idx, t):
    rx_a, tx_a, bits = load(d, idx, t, "rx")
    rxd, lag, txb, cfo = prep(rx_a, tx_a)
    half = NT // 2; a, b = half, txb.size - half
    y = rxd[lag + a: lag + b]
    fit, e, h, sinr = lsfit(y, [design(txb, None, NT, a, b)])
    # gain table on |y| (what a receiver can see): fit ~= G(|y|) * y, per quantile bin of |y|
    ay = np.abs(y); q = np.quantile(ay, np.linspace(0, 1, NB + 1))
    centres = []; G = []
    for lo, hi in zip(q[:-1], q[1:]):
        m = (ay >= lo) & (ay <= hi)
        g = np.vdot(y[m], fit[m]) / np.vdot(y[m], y[m])
        centres.append(np.sqrt(np.mean(ay[m] ** 2))); G.append(g)
    G = np.array(G); centres = np.array(centres)
    # normalise so the low bins are gain 1 (only the SHAPE matters; scale is absorbed downstream)
    G = G / np.mean(G[:4])
    return centres, G


def apply_expander(rx_a, centres, G):
    """Apply G(|y|) in complex baseband (full-band, no band-limit) and rebuild 48 kHz audio."""
    z = T.to_baseband(rx_a)
    az = np.abs(z)
    # scale centres to this capture's amplitude statistics (same radio & level -> same quantiles)
    g = np.interp(az, centres, np.real(G), left=np.real(G[0]), right=np.real(G[-1]))
    zc = z * g
    z48 = resample_poly(zc, T.DEC, 1); nn = np.arange(z48.size)
    return 2 * np.real(z48 * np.exp(2j * np.pi * T.FC * nn / T.FS))


def poly_expand(rx_a, coefs):
    z = T.to_baseband(rx_a); az = np.abs(z) / np.abs(z).max()
    zc = z * (1 + sum(c * az ** (2 * k) for k, c in enumerate(coefs, start=1)))
    z48 = resample_poly(zc, T.DEC, 1); nn = np.arange(z48.size)
    return 2 * np.real(z48 * np.exp(2j * np.pi * T.FC * nn / T.FS))


if __name__ == "__main__":
    src = ("/tmp/qam_eq_tx500_to_ftx1f", 0, 0)
    centres, G = fit_expander(*src)
    print("expander from r0_t0: |y| centre (re max) -> gain dB / deg:")
    print("   " + " ".join(f"{c/centres[-1]:.2f}:{20*np.log10(abs(g)):+.2f}/{np.degrees(np.angle(g)):+.1f}" for c, g in zip(centres, G)))
    # also from r0_t2 to see stability of the table
    c2, G2 = fit_expander("/tmp/qam_eq_tx500_to_ftx1f", 0, 2)
    print("expander from r0_t2 gain dB: " + " ".join(f"{20*np.log10(abs(g)):+.2f}" for g in G2))
    sets = [("/tmp/qam_eq_tx500_to_ftx1f", 0, t) for t in range(4)] + [("/tmp/qam_eq_pa10", 0, 0), ("/tmp/qam_eq_pa0", 0, 0)] + \
           [("/tmp/qam_eq_tx500_to_ftx1f", 1, t) for t in range(4)]
    decs = {0: decoder(0), 1: decoder(1)}
    for d, idx, t in sets:
        rx_a, tx_a, bits = load(d, idx, t, "rx")
        xc = apply_expander(rx_a, centres, G)
        s_raw = T.ls_sinr(rx_a, tx_a, ntaps=NT, nblocks=1)["sinr4k_db"]
        s_exp = T.ls_sinr(xc, tx_a, ntaps=NT, nblocks=1)["sinr4k_db"]
        dec = decs[idx]
        e_raw = nerr(dec(rx_a)[0], bits); e_exp = nerr(dec(xc)[0], bits)
        # genie: subtract the fitted post-filter nonlinear part (Wiener poly x41) from this capture
        rxd, lag, txb, cfo = prep(rx_a, tx_a)
        half = NT // 2; a, b = half, txb.size - half; y = rxd[lag + a: lag + b]
        lin = design(txb, None, NT, a, b); fit, e, h, s0 = lsfit(y, [lin])
        cols = [lin] + [design(np.pad(fit * np.abs(fit) ** (p - 1), (half, half)), None, 41, a, b) for p in (3, 5, 7)]
        fit2, e2, h2, s2 = lsfit(y, cols)
        nl_part = fit2 - lin @ h2[:NT]
        e_gen = nerr(dec(rebuild(rxd, lag, a, y - nl_part))[0], bits)
        print(f"{os.path.basename(d):22s} r{idx}_t{t}: LS-SINR raw {s_raw:5.1f} -> expander {s_exp:5.1f} ({s_exp - s_raw:+.2f});"
              f" decode raw {e_raw:4d}e  expander {e_exp:4d}e  | genie NL-subtract (model {s2 - s0:+.2f} dB) {e_gen:4d}e", flush=True)
