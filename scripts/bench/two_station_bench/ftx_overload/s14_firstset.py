"""The first FTX capture set (/tmp/qam_eq): level, gap SNR, LS-SINR, OOB floor, decode."""
from common import *
from s1_residual import lsfit, NT
from s11_oob import band_db
from s2_genie import decoder, nerr
import json

if __name__ == "__main__":
    d = "/tmp/qam_eq"
    try:
        log = json.load(open(os.path.join(d, "eq_sweep_log.json")))
        print("log keys:", sorted(log[0].keys()))
        for r in log:
            print("  ", {k: r[k] for k in r if k in ("rung", "trial", "rx_snr", "ls41", "ls161", "T2 n20", "n6 ship", "T2 n12", "rxpk", "peak")})
    except Exception as ex:
        print("log:", ex)
    dec = decoder(0, True, 20)
    for idx, t in caps(d):
        rx_a, tx_a, bits = load(d, idx, t, "rx")
        rxd, lag, txb, cfo = prep(rx_a, tx_a)
        half = NT // 2; a, b = half, txb.size - half
        y = rxd[lag + a: lag + b]; fit, e, h, sinr = lsfit(y, [design(txb, None, NT, a, b)])
        r = T.ls_sinr(rx_a, tx_a, ntaps=41, nblocks=6)
        lag48 = (lag + 200) * T.DEC; n48 = txb.size * T.DEC
        gap = rx_a[int(0.05 * T.FS): lag48 - int(0.05 * T.FS)]; burst = rx_a[lag48 + int(0.02 * T.FS): lag48 + n48 - int(0.02 * T.FS)]
        ne = nerr(dec(rx_a)[0], bits) if idx == 0 else -9
        print(f"  r{idx}_t{t}: rxpk {np.abs(rx_a).max():.3f}  gap {r['snr4k_gap_db']:5.1f}  ls41 {r['sinr4k_db']:5.1f}  ls161 {sinr:5.1f}  cfo {cfo:+.1f}"
              f"  OOB 3.3-3.9k gap/burst {band_db(gap,3300,3900):6.1f}/{band_db(burst,3300,3900):6.1f}  in-band {band_db(burst,1000,2000):6.1f}"
              + (f"  T2n20 {ne}e" if idx == 0 else ""), flush=True)
