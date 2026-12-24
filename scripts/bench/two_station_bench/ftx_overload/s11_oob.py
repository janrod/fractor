"""Out-of-band floor: level dependence (tone steps), spectral extent (which stage), and whether it
follows the instantaneous envelope (multiplicative / regrowth) or the block level (scaled quantiser)."""
from common import *
from s5_tones import tone_steps
from scipy.signal import welch, firwin, lfilter, hilbert

FS = 48000.0
BANDS = [(3300, 3900), (4000, 5000), (5500, 7000), (8000, 11000), (12000, 16000), (18000, 23000)]


def band_db(x, lo, hi, nperseg=2048):
    f, P = welch(x, fs=FS, nperseg=nperseg); return db(np.median(P[(f > lo) & (f < hi)]))


if __name__ == "__main__":
    print("(1) tone steps: out-of-band floor (dB/Hz) vs tone level, FTX / IC7300 / TX500 rx")
    for tag, fn in [("TX500->FTX1F", "knee_ftx.npy"), ("TX500->IC7300", "knee_tx500_to_ic7300_rx.npy"), ("FTX1F->TX500", "knee_ftx1f_to_tx500_rx.npy")]:
        x = np.load(os.path.join("/tmp/qam_diag", fn)).astype(float)
        segs = tone_steps(x)
        gaps = np.concatenate([x[s1 + int(0.1 * FS): s1 + int(0.4 * FS)] for (s0, s1) in segs[:-1]])
        print(f"  {tag}: gap floor " + " ".join(f"{lo//100}-{hi//100}:{band_db(gaps, lo, hi):6.1f}" for lo, hi in BANDS[:4]))
        for (s0, s1) in segs:
            seg = x[s0:s1]; f, P = welch(seg, fs=FS, nperseg=4096)
            m = (f > 1300) & (f < 1700); tone = db(np.sum(P[m]) * (f[1] - f[0]))
            print(f"     tone {tone:6.1f} dB: " + " ".join(f"{band_db(seg, lo, hi):6.1f}" for lo, hi in BANDS[:4])
                  + f"   (floor 3300-3900 re tone: {band_db(seg, 3300, 3900) - tone:+.1f} dB/Hz)")
    print("\n(2) burst captures: spectral extent of the in-burst floor (dB/Hz), gap vs burst")
    for d, idx, t in [("/tmp/qam_eq_w4000", 2, 0), ("/tmp/qam_eq_tx500_to_ftx1f", 0, 0), ("/tmp/qam_eq_pa0", 0, 0), ("/tmp/qam_eq_tx500_to_ic7300", 0, 0), ("/tmp/qam_eq_ftx1f_to_tx500", 0, 0)]:
        rx_a, tx_a, bits = load(d, idx, t, "rx")
        rxd, lag, txb, cfo = prep(rx_a, tx_a)
        lag48 = (lag + 200) * T.DEC; n48 = txb.size * T.DEC
        gap = rx_a[int(0.05 * FS): lag48 - int(0.05 * FS)]
        burst = rx_a[lag48 + int(0.02 * FS): lag48 + n48 - int(0.02 * FS)]
        sig = band_db(burst, 1000, 2000)
        print(f"  {os.path.basename(d):22s} r{idx}_t{t} in-band sig {sig:6.1f}: " + "  ".join(
            f"{lo//1000}-{hi//1000}k: {band_db(gap, lo, hi):6.1f}/{band_db(burst, lo, hi):6.1f}" for lo, hi in BANDS))
    print("\n(3) FTX: does the out-of-band floor follow the instantaneous in-band envelope? (1 ms windows)")
    for d, idx, t in [("/tmp/qam_eq_w4000", 2, 0), ("/tmp/qam_eq_tx500_to_ftx1f", 0, 0), ("/tmp/qam_eq_tx500_to_ftx1f", 0, 2)]:
        rx_a, tx_a, bits = load(d, idx, t, "rx")
        rxd, lag, txb, cfo = prep(rx_a, tx_a)
        lag48 = (lag + 200) * T.DEC; n48 = txb.size * T.DEC
        burst = rx_a[lag48 + int(0.02 * FS): lag48 + n48 - int(0.02 * FS)]
        oob = lfilter(firwin(801, [3400, 4600], fs=FS, pass_zero=False), 1, burst)[800:]
        inb = lfilter(firwin(801, [300, 2900], fs=FS, pass_zero=False), 1, burst)[800:]
        W = 48  # 1 ms
        nw = oob.size // W
        po = np.array([np.mean(oob[i*W:(i+1)*W] ** 2) for i in range(nw)]); pi_ = np.array([np.mean(inb[i*W:(i+1)*W] ** 2) for i in range(nw)])
        c = np.corrcoef(db(po), db(pi_))[0, 1]
        # lagged correlation to see causality
        L = 10
        cc = [np.corrcoef(db(po[L:-L]), db(pi_[L + k: nw - L + k]))[0, 1] for k in range(-L, L + 1)]
        k0 = int(np.argmax(cc)) - L
        # ratio oob/inb dB vs inb level decile
        q = np.quantile(db(pi_), np.linspace(0, 1, 6)); rows = []
        for lo, hi in zip(q[:-1], q[1:]):
            m = (db(pi_) >= lo) & (db(pi_) <= hi); rows.append((0.5 * (lo + hi), db(np.mean(po[m])) - db(np.mean(pi_[m]))))
        print(f"  {os.path.basename(d):22s} r{idx}_t{t}: corr(oob 1ms power, in-band 1ms power) {c:+.2f} (peak {max(cc):+.2f} at {k0:+d} ms);"
              f"  oob/inb ratio by in-band quintile: " + " ".join(f"{a:.0f}dB:{r:+.1f}" for a, r in rows)
              + f"   preamble oob {db(np.mean(po[:1000//W*1]))-db(np.mean(pi_[:1000//W])):+.1f} vs data {db(np.mean(po[1200//W:]))-db(np.mean(pi_[1200//W:])):+.1f} dB")
    print("\n(4) is the in-burst floor white in time? oob 1 ms power: kurtosis and top-1% share")
    for d, idx, t in [("/tmp/qam_eq_w4000", 2, 0)]:
        rx_a, tx_a, bits = load(d, idx, t, "rx")
        rxd, lag, txb, cfo = prep(rx_a, tx_a)
        lag48 = (lag + 200) * T.DEC; n48 = txb.size * T.DEC
        burst = rx_a[lag48 + int(0.02 * FS): lag48 + n48 - int(0.02 * FS)]
        oob = lfilter(firwin(801, [3400, 4600], fs=FS, pass_zero=False), 1, burst)[800:]
        p = oob ** 2; ps = np.sort(p)[::-1]
        print(f"  sample-level kurtosis of oob {np.mean(p**2)/np.mean(p)**2:.1f} (Gaussian 3), top-1% share {ps[:p.size//100].sum()/p.sum()*100:.1f}% (Gaussian ~5%)")
