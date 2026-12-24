"""Blind receiver-side fix: a Volterra post-compensator y -> fit trained on a DECODABLE burst
(rung v4-1, whose bits the receiver has after decoding), applied feed-forward to rung-0 captures.
    y_corr = y + FIR0(y) + sum_p FIR_p(y |y|^(p-1)),  p = 3,5,7   (taps K each)
Train on r1_t0 (+ r1_t1); apply to r0_t0..t3, pa10, pa0, r2_t0..t3. Report LS-SINR and decode."""
from common import *
from s1_residual import lsfit, NT
from s2_genie import decoder, nerr
from scipy.signal import resample_poly

K = int(os.environ.get("K", "21"))
ORDERS = (3, 5, 7)


def basis(z):
    """Volterra columns on the raw baseband z (not band-limited): identity-lag FIR + odd orders."""
    hk = K // 2
    cols = []
    for p in (1,) + ORDERS:
        v = z * np.abs(z) ** (p - 1)
        vp = np.pad(v, (hk, hk))
        cols.append(np.stack([vp[k: k + z.size] for k in range(K)], axis=1))
    return np.concatenate(cols, axis=1)


def train(pairs):
    A = []; Y = []
    for d, idx, t in pairs:
        rx_a, tx_a, bits = load(d, idx, t, "rx")
        rxd, lag, txb, cfo = prep(rx_a, tx_a)
        half = NT // 2; a, b = half, txb.size - half
        y = rxd[lag + a: lag + b]
        fit, e, h, sinr = lsfit(y, [design(txb, None, NT, a, b)])
        # the compensator works on the raw (unbanded, derotated) baseband so it can be applied blind;
        # target = band-limited linear part + the out-of-band content of y (leave it alone)
        z = T.to_baseband(rx_a) * np.exp(-2j * np.pi * cfo * np.arange(rxd.size) / FSB)
        zs = z[lag + a: lag + b]
        target = fit + (zs - y)          # replace the in-band part by the linear fit, keep the rest
        A.append(basis(zs)); Y.append(target)
    A = np.concatenate(A); Y = np.concatenate(Y)
    # scale normalisation so the polynomial columns are conditioned
    s = np.sqrt(np.mean(np.abs(A) ** 2, axis=0)); A = A / s
    w, *_ = np.linalg.lstsq(A, Y, rcond=None)
    return w / s


def apply(rx_a, w):
    z = T.to_baseband(rx_a)
    zc = basis(z) @ w
    z48 = resample_poly(zc, T.DEC, 1); nn = np.arange(z48.size)
    return 2 * np.real(z48 * np.exp(2j * np.pi * T.FC * nn / T.FS))


if __name__ == "__main__":
    train_pairs = [("/tmp/qam_eq_tx500_to_ftx1f", 1, t) for t in range(4)] + [("/tmp/qam_eq_tx500_to_ftx1f", 2, t) for t in range(4)]
    w = train(train_pairs)
    print(f"post-compensator K={K} orders {ORDERS}, trained on {train_pairs}")
    decs = {}
    tests = [("/tmp/qam_eq_tx500_to_ftx1f", 0, t) for t in range(4)] + [("/tmp/qam_eq_pa10", 0, 0), ("/tmp/qam_eq_pa10", 0, 1),
             ("/tmp/qam_eq_pa0", 0, 0), ("/tmp/qam_eq_pa0", 0, 1)] + [("/tmp/qam_eq_tx500_to_ftx1f", 2, t) for t in range(4)] + \
            [("/tmp/qam_eq_tx500_to_ftx1f", 1, 2), ("/tmp/qam_eq_tx500_to_ftx1f", 1, 3)]
    tot_raw = tot_c = 0
    for d, idx, t in tests:
        if idx not in decs:
            decs[idx] = (decoder(idx, True, 20), decoder(idx, False, 6))
        rx_a, tx_a, bits = load(d, idx, t, "rx")
        xc = apply(rx_a, w)
        s_raw = T.ls_sinr(rx_a, tx_a, ntaps=NT, nblocks=1)["sinr4k_db"]; s_c = T.ls_sinr(xc, tx_a, ntaps=NT, nblocks=1)["sinr4k_db"]
        dT2, dSS = decs[idx]
        er, ec = nerr(dT2(rx_a)[0], bits), nerr(dT2(xc)[0], bits)
        er6, ec6 = nerr(dSS(rx_a)[0], bits), nerr(dSS(xc)[0], bits)
        tot_raw += (er == 0); tot_c += (ec == 0)
        print(f"  {os.path.basename(d):22s} r{idx}_t{t}: LS-SINR {s_raw:5.1f} -> {s_c:5.1f} ({s_c - s_raw:+.2f})   T2n20 raw {er:4d}e -> comp {ec:4d}e   ship-n6 raw {er6:4d}e -> comp {ec6:4d}e", flush=True)
    print(f"bit-exact T2n20: raw {tot_raw}/{len(tests)} -> compensated {tot_c}/{len(tests)}")
