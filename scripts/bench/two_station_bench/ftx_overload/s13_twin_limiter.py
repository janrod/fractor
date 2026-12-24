"""Limiter twin: FTX linear channel (161-tap h from r0_t0) -> 48 kHz audio -> audio-domain clipper /
limiter-with-release at a fixed level -> AWGN at the FTX gap floor -> identical analysis battery."""
from common import *
from s1_residual import lsfit, NT
from s3_mechanism import amam, PCT
from s7_dynamic import limiter_search, amam_abs
from s10_controls import signatures
from s11_oob import band_db, BANDS
from scipy.signal import resample_poly, welch

D = "/tmp/qam_eq_tx500_to_ftx1f"


def limiter_audio(x, thr, rel_samples, hard=False):
    """Audio-domain: hard clip at thr, or gain-limiter: g=min(1,thr/pk), pk = |x| peak-hold with release."""
    if hard:
        return np.clip(x, -thr, thr)
    pk = np.empty_like(x); p = 0.0; cr = np.exp(-1 / rel_samples)
    ax = np.abs(x)
    for i in range(x.size):
        p = ax[i] if ax[i] > p else cr * p
        pk[i] = p
    return x * np.minimum(1.0, thr / np.maximum(pk, 1e-12))


def battery(label, audio48, tx_a, bits, rng):
    rxd, lag, txb, cfo = prep(audio48, tx_a)
    half = NT // 2; a, b = half, txb.size - half
    y = rxd[lag + a: lag + b]; lin = design(txb, None, NT, a, b)
    fit, e, h, sinr = lsfit(y, [lin])
    signatures(y, fit, lin, label)
    pre = 256 * 4 - half; amax = np.abs(fit).max(); edges = np.array([0, .2, .35, .5, .6, .7, .8, .9, 1.0]) * amax
    gp = amam_abs(fit[:pre], y[:pre], edges); gd = amam_abs(fit[pre:], y[pre:], edges)
    print("      abs-amp AM/AM preamble|data: " + " ".join(f"{(lo+hi)/2/amax:.2f}:{g-gp[1][0]:+.2f}|{g2-gd[1][0]:+.2f}" for (lo, hi), (g, c), (g2, c2) in zip(zip(edges[:-1], edges[1:]), gp, gd) if c > 30 and c2 > 30))
    amp = np.abs(fit); strong = amp > np.quantile(amp, 0.6); g = np.real(y * np.conj(fit) / amp ** 2)
    x = np.where(strong, g - g[strong].mean(), 0.0); w = strong.astype(float)
    r0 = np.sum(x * x) / np.sum(w); ac = [np.sum(x[:-k] * x[k:]) / np.sum(w[:-k] * w[k:]) / r0 for k in (1, 2, 4, 8)]
    p = np.abs(e) ** 2
    lag48 = (lag + 200) * T.DEC; n48 = txb.size * T.DEC
    gap = audio48[int(0.05 * T.FS): lag48 - int(0.05 * T.FS)]; burst = audio48[lag48 + int(0.02 * T.FS): lag48 + n48 - int(0.02 * T.FS)]
    print(f"      g_r acf@0.1/0.2/0.4/0.8ms " + "/".join(f"{v:.2f}" for v in ac) + f"  residual kurt {np.mean(p**2)/np.mean(p)**2:.1f}"
          f"  | OOB gap/burst dB/Hz: " + " ".join(f"{lo//1000}-{hi//1000}k:{band_db(gap, lo, hi):5.0f}/{band_db(burst, lo, hi):5.0f}" for lo, hi in BANDS[:4])
          + f"  in-band {band_db(burst, 1000, 2000):5.0f}")


if __name__ == "__main__":
    rng = np.random.default_rng(11)
    rx_a, tx_a, bits = load(D, 0, 0, "rx")
    rxd, lag, txb, cfo = prep(rx_a, tx_a)
    half = NT // 2; a, b = half, txb.size - half
    y = rxd[lag + a: lag + b]; lin = design(txb, None, NT, a, b)
    fit, e, h, sinr = lsfit(y, [lin])
    print("FTX measured:")
    battery("FTX r0_t0", rx_a, tx_a, bits, rng)
    # linear twin audio: the fitted linear part (design is a correlation, so rebuild from lin @ h
    # inside the analysis frame exactly as the genie path does), zero elsewhere, back to 48 kHz
    z = np.zeros_like(rxd); z[lag + a: lag + a + fit.size] = fit
    z48 = resample_poly(z, T.DEC, 1); nn = np.arange(z48.size)
    lin48 = 2 * np.real(z48 * np.exp(2j * np.pi * T.FC * nn / T.FS))
    lin48 = lin48 / np.abs(lin48).max() * np.abs(rx_a).max()      # match the burst peak level
    # gap-noise: white audio noise at the level that reproduces the FTX's in-band gap floor
    nzg = T._band(rxd)[200: lag - 200]; Pn = np.mean(np.abs(nzg) ** 2)
    sigma = np.sqrt(Pn * T.FS / (T.FIT_HI - T.FIT_LO))
    def twin(fn):
        return fn(lin48) + sigma * rng.standard_normal(lin48.size)
    print("\nTwins (FTX linear channel + audio-domain nonlinearity + gap-level AWGN):")
    battery("twin linear only", twin(lambda x: x), tx_a, bits, rng)
    for thr in (0.36, 0.32, 0.28):
        battery(f"twin hard clip @ {thr:.2f}", twin(lambda x, t=thr: limiter_audio(x, t, 1, hard=True)), tx_a, bits, rng)
    for thr, rel_ms in ((0.32, 0.3), (0.32, 1.0), (0.28, 1.0), (0.28, 3.0)):
        battery(f"twin limiter @ {thr:.2f} rel {rel_ms} ms", twin(lambda x, t=thr, r=rel_ms: limiter_audio(x, t, r * 48)), tx_a, bits, rng)
