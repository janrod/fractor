"""Every FTX burst across every set: level vs impairment (OOB floor, LS-SINR, Wiener gain) and rung-0 decode."""
from common import *
from s1_residual import lsfit, NT
from s11_oob import band_db
from s2_genie import decoder, nerr

SETS = ["/tmp/qam_eq", "/tmp/qam_eq_tx500_to_ftx1f", "/tmp/qam_eq_pa10", "/tmp/qam_eq_pa0", "/tmp/qam_eq_w4000", "/tmp/qam_eq_w3000", "/tmp/qam_eq_w2400"]

if __name__ == "__main__":
    dec0 = decoder(0, True, 20)
    rows = []
    for d in SETS:
        for idx, t in caps(d):
            rx_a, tx_a, bits = load(d, idx, t, "rx")
            rxd, lag, txb, cfo = prep(rx_a, tx_a)
            half = NT // 2; a, b = half, txb.size - half
            y = rxd[lag + a: lag + b]; lin = design(txb, None, NT, a, b)
            fit, e, h, sinr = lsfit(y, [lin])
            colswm = [lin] + [design(np.pad(fit * np.abs(fit) ** (p - 1), (half, half)), None, 41, a, b) for p in (3, 5, 7)]
            _, _, _, s_wm = lsfit(y, colswm)
            lag48 = (lag + 200) * T.DEC; n48 = txb.size * T.DEC
            gap = rx_a[int(0.05 * T.FS): lag48 - int(0.05 * T.FS)]; burst = rx_a[lag48 + int(0.02 * T.FS): lag48 + n48 - int(0.02 * T.FS)]
            r = T.ls_sinr(rx_a, tx_a, ntaps=41, nblocks=6)
            frac33 = np.mean(np.abs(burst) > 0.33) * 100; p999 = np.quantile(np.abs(burst), 0.999)
            ne = nerr(dec0(rx_a)[0], bits) if idx == 0 else None
            rows.append((os.path.basename(d), idx, t, np.abs(rx_a).max(), p999, frac33, db(np.mean(burst ** 2)), r["snr4k_gap_db"], sinr, s_wm - sinr,
                         band_db(burst, 3300, 3900), band_db(burst, 3300, 3900) - band_db(burst, 1000, 2000), ne))
            print(f"  {rows[-1][0]:22s} r{idx}_t{t}: rxpk {rows[-1][3]:.3f} p99.9 {p999:.3f} >0.33: {frac33:5.2f}%  rms {rows[-1][6]:6.1f} dBFS  gap {r['snr4k_gap_db']:5.1f}  ls161 {sinr:5.1f}"
                  f"  WienerNL {s_wm - sinr:+.2f}  OOB {rows[-1][10]:6.1f} dB/Hz ({rows[-1][11]:+.1f} re in-band)" + (f"  T2n20 {ne}e" if ne is not None else ""), flush=True)
    print("\nsorted by burst rms:")
    for r in sorted(rows, key=lambda r: r[6]):
        print(f"  rms {r[6]:6.1f}  rxpk {r[3]:.3f}  >0.33 {r[5]:5.2f}%  ls161 {r[8]:5.1f}  OOB re in-band {r[11]:+5.1f}  {r[0]} r{r[1]}_t{r[2]}" + (f"  rung0 T2n20 {r[12]}e" if r[12] is not None else ""))
    x = np.array([r[6] for r in rows]); y1 = np.array([r[8] for r in rows]); y2 = np.array([r[11] for r in rows])
    print(f"corr(rms, ls161) {np.corrcoef(x, y1)[0,1]:+.2f}   corr(rms, OOB re in-band) {np.corrcoef(x, y2)[0,1]:+.2f}   slope ls161/dB {np.polyfit(x, y1, 1)[0]:+.2f}   slope OOB/dB {np.polyfit(x, y2, 1)[0]:+.2f}")
