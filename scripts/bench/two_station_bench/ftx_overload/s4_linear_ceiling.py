"""Can the equalizer handle the FTX's LINEAR channel alone? e=0 genie at several spans."""
from common import *
from s1_residual import lsfit, NT
from s2_genie import decoder, rebuild, nerr

if __name__ == "__main__":
    d = "/tmp/qam_eq_tx500_to_ftx1f"; idx = 0
    decs = {lab: decoder(idx, frac, nt) for lab, frac, nt in [("T2n20", True, 20), ("T2n32", True, 32), ("T2n48", True, 48), ("SSn24", False, 24)]}
    for t in range(4):
        rx_a, tx_a, bits = load(d, idx, t, "rx")
        rxd, lag, txb, cfo = prep(rx_a, tx_a)
        half = NT // 2; a, b = half, txb.size - half
        y = rxd[lag + a: lag + b]
        fit, e, h, sinr = lsfit(y, [design(txb, None, NT, a, b)])
        row = [f"r{idx}_t{t}"]
        for lab, dec in decs.items():
            row.append(f"{lab}: raw {nerr(dec(rx_a)[0], bits)}e  e=0 {nerr(dec(rebuild(rxd, lag, a, fit))[0], bits)}e  e-3dB {nerr(dec(rebuild(rxd, lag, a, fit + e * 10 ** (-3 / 20)))[0], bits)}e")
        print("  |  ".join(row), flush=True)
