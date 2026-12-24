"""Step 0: reproduce the logged LS-SINR numbers so the regenerated TX is trusted."""
from common import *

SETS = {"FTX": "/tmp/qam_eq_tx500_to_ftx1f", "IC7300": "/tmp/qam_eq_tx500_to_ic7300",
        "TX500rx": "/tmp/qam_eq_ftx1f_to_tx500"}
for tag, d in SETS.items():
    for idx, t in [(0, 0), (2, 0)]:
        for which in ("rx", "air"):
            rx, tx, bits = load(d, idx, t, which)
            r41 = T.ls_sinr(rx, tx, ntaps=41, nblocks=6)
            r161 = T.ls_sinr(rx, tx, ntaps=161, nblocks=6)
            print(f"{tag:8s} r{idx}_t{t} {which:3s}: gap {r41['snr4k_gap_db']:5.1f}  ls41 {r41['sinr4k_db']:5.1f}"
                  f"  ls161 {r161['sinr4k_db']:5.1f}  dist41 {r41['dist_dbc']:6.1f} dBc  cfo {r41['cfo_hz']:+7.2f}"
                  f"  rxpk {np.abs(rx).max():.3f}")
