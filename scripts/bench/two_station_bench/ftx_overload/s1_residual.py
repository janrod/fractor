"""Residual-structure battery on one capture: what is left after the best linear fit?

For each capture: 161-tap single-block linear fit (DOF-corrected) -> residual e(t). Then:
  A  stationarity   : residual power per 10 ms window, preamble vs data, std over windows (dB)
  B  amplitude dep. : residual power vs |fit| decile (multiplicative -> rises ~|fit|^2; additive -> flat)
  C  derivative dep.: corr of |e|^2 with |fit|^2 vs |fit'|^2 (timing jitter rides the derivative)
  D  PSD shape      : residual PSD vs signal PSD vs gap-noise PSD across 150..3050 Hz
  E  spectral line  : peak/median of residual PSD at fine resolution
  F  widely-linear  : add conj(tx) taps  -> delta SINR (DOF-corrected)  [+ null control]
  G  nonlinear      : add audio-domain 2nd-order (|tx|^2, tx^2) and 3rd-order (tx|tx|^2) taps
  H  long-lag echo  : xcorr of residual with tx over +/-150 ms, peak in dB re residual
  I  clock ppm      : LS-SINR after resampling rx by +/- ppm
  J  per-window gain: complex-gain trajectory (5 ms) after the 161-tap fit; SINR after removing it
"""
from common import *
from scipy.signal import resample_poly, welch

NT = 161


def basis_from_audio(audio48, ntaps, trim_idx, lag_shift=0):
    z = T.to_baseband(audio48)[trim_idx[0]: trim_idx[1] + 1]
    return T._band(z)


def lsfit(y, cols):
    A = np.concatenate(cols, axis=1); p = A.shape[1]; n = y.size
    h, *_ = np.linalg.lstsq(A, y, rcond=None)
    fit = A @ h; e = y - fit
    S = np.sum(np.abs(fit) ** 2) / n; E = np.sum(np.abs(e) ** 2) / n * n / (n - p)
    return fit, e, h, 10 * np.log10(S / E) + to4k()


def analyse(d, idx, t, which="rx", noise_audio=None, verbose=True):
    rx_a, tx_a, bits = load(d, idx, t, which)
    # trim indices on the tx baseband so every basis shares the frame
    ztx = T.to_baseband(tx_a); nz = np.flatnonzero(np.abs(ztx) > 1e-3 * np.abs(ztx).max())
    trim = (nz[0], nz[-1])
    rxd, lag, txb, cfo = prep(rx_a, tx_a)
    half = NT // 2
    a, b = half, txb.size - half
    y = rxd[lag + a: lag + b]
    lin = design(txb, None, NT, a, b)
    fit, e, h, sinr = lsfit(y, [lin])
    n = y.size
    out = dict(tag=f"{os.path.basename(d)} r{idx}_t{t} {which}", sinr161=sinr, cfo=cfo)
    # 41-tap for reference
    h41 = 41; a4, b4 = h41 // 2, txb.size - h41 // 2
    _, _, _, s41 = lsfit(rxd[lag + a4: lag + b4], [design(txb, None, h41, a4, b4)])
    out["sinr41"] = s41
    # gap noise
    nzg = T._band(rxd)[200: max(200, lag - 200)]
    Pn = np.mean(np.abs(nzg) ** 2)
    Ps = np.mean(np.abs(fit) ** 2); Pe = np.mean(np.abs(e) ** 2)
    out["gap"] = 10 * np.log10(Ps / Pn) + to4k()
    out["E_over_N_db"] = 10 * np.log10(Pe / Pn)
    # ---- A stationarity
    W = 48  # 5 ms
    nw = n // W
    pw = np.array([np.mean(np.abs(e[i * W:(i + 1) * W]) ** 2) for i in range(nw)])
    sw = np.array([np.mean(np.abs(fit[i * W:(i + 1) * W]) ** 2) for i in range(nw)])
    pre_n = 256 * 4 - half  # preamble = 256 symbols x 4 sps, minus the fit's leading trim
    out["res_pre_db"] = db(np.mean(np.abs(e[:pre_n]) ** 2)); out["res_dat_db"] = db(np.mean(np.abs(e[pre_n:]) ** 2))
    out["sig_pre_db"] = db(np.mean(np.abs(fit[:pre_n]) ** 2)); out["sig_dat_db"] = db(np.mean(np.abs(fit[pre_n:]) ** 2))
    out["res_win_std_db"] = np.std(db(pw)); out["res_win_p2p_db"] = np.ptp(db(pw))
    out["res_win_corr_sig"] = np.corrcoef(db(pw), db(sw))[0, 1]
    # ---- B amplitude dependence (per-sample)
    amp = np.abs(fit); q = np.quantile(amp, [0, .2, .4, .6, .8, .9, .95, .99, 1.0])
    rows = []
    for lo, hi in zip(q[:-1], q[1:]):
        m = (amp >= lo) & (amp <= hi)
        rows.append((np.sqrt(np.mean(amp[m] ** 2)) / amp.max(), db(np.mean(np.abs(e[m]) ** 2))))
    out["amp_bins"] = rows
    # radial / tangential split
    u = fit / np.maximum(amp, 1e-12); er = np.real(e * np.conj(u)); et = np.imag(e * np.conj(u))
    out["rad_tan_db"] = db(np.mean(er ** 2)) - db(np.mean(et ** 2))
    # ---- C derivative dependence
    dfit = np.gradient(fit)
    e2 = np.abs(e) ** 2
    out["corr_e2_fit2"] = np.corrcoef(e2, np.abs(fit) ** 2)[0, 1]
    out["corr_e2_dfit2"] = np.corrcoef(e2, np.abs(dfit) ** 2)[0, 1]
    # direct jitter regression: e ~ tau * fit'  per 5 ms window
    tau = np.array([np.vdot(dfit[i*W:(i+1)*W], e[i*W:(i+1)*W]) / np.vdot(dfit[i*W:(i+1)*W], dfit[i*W:(i+1)*W]) for i in range(nw)])
    ej = e.copy()
    for i in range(nw):
        ej[i*W:(i+1)*W] -= tau[i] * dfit[i*W:(i+1)*W]
    out["jitter_removed_gain_db"] = db(np.mean(np.abs(e) ** 2)) - db(np.mean(np.abs(ej) ** 2) * n / (n - nw))
    out["tau_rms_samples"] = np.sqrt(np.mean(np.abs(tau) ** 2))
    # ---- D PSD shape
    f, Pe_f = welch(e, fs=FSB, nperseg=256, return_onesided=False); f = np.fft.fftshift(f) + T.FC
    Pe_f = np.fft.fftshift(Pe_f)
    _, Ps_f = welch(fit, fs=FSB, nperseg=256, return_onesided=False); Ps_f = np.fft.fftshift(Ps_f)
    _, Pn_f = welch(nzg, fs=FSB, nperseg=256, return_onesided=False); Pn_f = np.fft.fftshift(Pn_f)
    edges = [150, 500, 1000, 1500, 2000, 2500, 3050]
    psd_rows = []
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = (f >= lo) & (f < hi)
        psd_rows.append((lo, hi, db(Ps_f[m].mean()) - db(Pe_f[m].mean()), db(Pe_f[m].mean()) - db(Pn_f[m].mean())))
    out["psd_rows"] = psd_rows
    # ---- E spectral line
    E_f = np.abs(np.fft.fft(e * np.hanning(n), 1 << 15)) ** 2
    ff = np.fft.fftfreq(1 << 15, 1 / FSB) + T.FC
    m = (ff > 150) & (ff < 3050)
    out["line_peak_over_median_db"] = db(E_f[m].max()) - db(np.median(E_f[m]))
    out["line_freq"] = ff[m][np.argmax(E_f[m])]
    # ---- F widely linear (+ null control: time-reversed conj basis)
    wl = design(np.conj(txb), None, NT, a, b)
    _, _, _, s_wl = lsfit(y, [lin, wl])
    rng = np.random.default_rng(0)
    nullb = design(np.conj(txb[::-1]), None, NT, a, b)
    _, _, _, s_null = lsfit(y, [lin, nullb])
    out["wl_gain_db"] = s_wl - sinr; out["null_gain_db"] = s_null - sinr
    # ---- G nonlinear terms in the receiver's audio frame
    nn = np.arange(tx_a.size)
    ztx_full = T.to_baseband(tx_a)
    # tx audio as received (shift by cfo): rebuild at 48k
    z48 = resample_poly(ztx_full, T.DEC, 1)
    n48 = np.arange(z48.size)
    txa_shift = 2 * np.real(z48 * np.exp(2j * np.pi * (T.FC + cfo) * n48 / T.FS))
    def nl_basis(x48):
        z = T.to_baseband(x48)
        z = z[: ztx_full.size]
        z = z * np.exp(-2j * np.pi * cfo * np.arange(z.size) / FSB)
        return T._band(z[trim[0]: trim[1] + 1])
    NL = 41
    def dsg(v):
        return design(v, None, NL, a, b)
    b2 = nl_basis(txa_shift ** 2); b3 = nl_basis(txa_shift ** 3); b5 = nl_basis(txa_shift ** 5)
    _, _, _, s2 = lsfit(y, [lin, dsg(b2)])
    _, _, _, s3 = lsfit(y, [lin, dsg(b3)])
    _, _, _, s35 = lsfit(y, [lin, dsg(b3), dsg(b5)])
    _, _, _, s235 = lsfit(y, [lin, dsg(b2), dsg(b3), dsg(b5)])
    _, _, _, snull2 = lsfit(y, [lin, dsg(nl_basis(txa_shift[::-1] ** 3))])
    out["nl2_gain_db"] = s2 - sinr; out["nl3_gain_db"] = s3 - sinr; out["nl35_gain_db"] = s35 - sinr
    out["nl235_gain_db"] = s235 - sinr; out["nl_null_gain_db"] = snull2 - sinr
    # ---- H long-lag echo: xcorr residual vs tx
    L = int(0.15 * FSB)
    cc = np.correlate(e, txb[a:b], mode="full")
    lags = np.arange(-(b - a) + 1, n)
    m = np.abs(lags) <= L
    ccn = np.abs(cc[m]) ** 2 / (np.sum(np.abs(e) ** 2) * np.sum(np.abs(txb[a:b]) ** 2))
    k = np.argmax(ccn)
    out["echo_peak_db"] = db(ccn[k]); out["echo_lag_ms"] = lags[m][k] / FSB * 1e3
    out["echo_median_db"] = db(np.median(ccn))
    # ---- I clock ppm
    res_ppm = []
    for ppm in (-300, -100, -30, 0, 30, 100, 300):
        rr = resample_poly(rx_a, 1000000 + ppm, 1000000) if ppm else rx_a
        r = T.ls_sinr(rr, tx_a, ntaps=NT, nblocks=1)
        res_ppm.append((ppm, r["sinr4k_db"]))
    out["ppm"] = res_ppm
    # ---- J per-window complex gain after 161-tap fit
    g = np.array([np.vdot(fit[i*W:(i+1)*W], y[i*W:(i+1)*W]) / np.vdot(fit[i*W:(i+1)*W], fit[i*W:(i+1)*W]) for i in range(nw)])
    ph = np.degrees(np.unwrap(np.angle(g))); ph -= ph.mean(); gd = 20 * np.log10(np.abs(g)); gd -= gd.mean()
    tt = np.arange(n); tc = (np.arange(nw) + 0.5) * W
    gi = np.interp(tt, tc, np.real(g)) + 1j * np.interp(tt, tc, np.imag(g))
    eg = y - fit * gi
    out["gain_traj_rms_db"] = gd.std(); out["phase_traj_rms_deg"] = ph.std()
    out["gain_removed_gain_db"] = db(np.mean(np.abs(e) ** 2)) - db(np.mean(np.abs(eg) ** 2) * n / (n - 2 * nw))
    # sliding-block short fit: 41 taps per 100 ms block
    out["sinr41_blocks"] = [(nb, T.ls_sinr(rx_a, tx_a, ntaps=41, nblocks=nb)["sinr4k_db"]) for nb in (1, 2, 4, 8)]
    if verbose:
        report(out)
    return out, dict(y=y, fit=fit, e=e, h=h, txb=txb, lag=lag, rxd=rxd)


def report(o):
    print(f"\n=== {o['tag']}  cfo {o['cfo']:+.1f} Hz ===")
    print(f"  gap {o['gap']:5.1f}  ls41 {o['sinr41']:5.1f}  ls161 {o['sinr161']:5.1f}   residual/gap-noise {o['E_over_N_db']:+5.1f} dB")
    print(f"  A stationarity: res preamble {o['res_pre_db']:6.1f} dB (sig {o['sig_pre_db']:6.1f})  data {o['res_dat_db']:6.1f} (sig {o['sig_dat_db']:6.1f});"
          f" 5 ms windows std {o['res_win_std_db']:4.2f} dB p2p {o['res_win_p2p_db']:4.1f} dB, corr(res,sig) {o['res_win_corr_sig']:+.2f}")
    print("  B residual dB vs |fit| bin (rms/max): " + "  ".join(f"{a:.2f}:{r:6.1f}" for a, r in o['amp_bins']) + f"   radial-tangential {o['rad_tan_db']:+.1f} dB")
    print(f"  C corr(|e|^2,|fit|^2) {o['corr_e2_fit2']:+.3f}  corr(|e|^2,|fit'|^2) {o['corr_e2_dfit2']:+.3f}  jitter-regression gain {o['jitter_removed_gain_db']:+.2f} dB (tau rms {o['tau_rms_samples']:.3f} samp)")
    print("  D PSD  band       S/E dB   E/N dB:  " + "  ".join(f"{lo}-{hi}:{se:5.1f}/{en:5.1f}" for lo, hi, se, en in o['psd_rows']))
    print(f"  E line: peak/median {o['line_peak_over_median_db']:5.1f} dB at {o['line_freq']:.1f} Hz")
    print(f"  F widely-linear gain {o['wl_gain_db']:+.2f} dB   (null control {o['null_gain_db']:+.2f})")
    print(f"  G nonlinear gain: 2nd {o['nl2_gain_db']:+.2f}  3rd {o['nl3_gain_db']:+.2f}  3+5 {o['nl35_gain_db']:+.2f}  2+3+5 {o['nl235_gain_db']:+.2f}  (null {o['nl_null_gain_db']:+.2f})")
    print(f"  H long-lag echo: peak {o['echo_peak_db']:6.1f} dB at {o['echo_lag_ms']:+.1f} ms (median {o['echo_median_db']:6.1f})")
    print("  I ppm: " + "  ".join(f"{p:+d}:{s:5.1f}" for p, s in o['ppm']))
    print(f"  J gain traj rms {o['gain_traj_rms_db']:.2f} dB, phase rms {o['phase_traj_rms_deg']:.2f} deg; removing 5 ms complex gain: {o['gain_removed_gain_db']:+.2f} dB;"
          f"  ls41 by blocks " + " ".join(f"{nb}:{s:.1f}" for nb, s in o['sinr41_blocks']))


if __name__ == "__main__":
    jobs = [("/tmp/qam_eq_tx500_to_ftx1f", 0, 0, "rx"), ("/tmp/qam_eq_tx500_to_ftx1f", 0, 1, "rx"),
            ("/tmp/qam_eq_tx500_to_ftx1f", 2, 0, "rx"), ("/tmp/qam_eq_tx500_to_ftx1f", 0, 0, "air"),
            ("/tmp/qam_eq_tx500_to_ic7300", 0, 0, "rx"), ("/tmp/qam_eq_ftx1f_to_tx500", 0, 0, "rx")]
    if len(sys.argv) > 1:
        jobs = [(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4] if len(sys.argv) > 4 else "rx")]
    for j in jobs:
        analyse(*j)
