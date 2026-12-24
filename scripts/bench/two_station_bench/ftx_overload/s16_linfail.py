"""Bursts that fail at high SINR: is it the linear channel + equalizer (fails at e=0) and what does acquisition report?"""
from common import *
from s1_residual import lsfit, NT
from s2_genie import decoder, rebuild, nerr
from dataclasses import replace
from arq.rate_control import DEFAULT_LADDER
from modem.otalink import OTALink, OTALinkConfig
from modem.passband import PassbandModem
from modem.turbo_qam import build_qam_link


def dec_info(idx, audio, frac=True, nt=20):
    cfg = replace(DEFAULT_LADDER[idx].turbo_config, n_taps=nt, n_turbo=8)
    link = build_qam_link(cfg); ota = OTALink(link, PassbandModem(), OTALinkConfig(ls=RungLink._OTA_LS, m=RungLink._OTA_M))
    res, info = (ota.receive_burst_fs if frac else ota.receive_burst)(np.asarray(audio, float), RungLink(idx)._meta, 1)
    r0 = res[0]; bb = None if r0 is None else getattr(r0, "message_bits", None)
    fields = {k: v for k, v in vars(info).items() if isinstance(v, (int, float, bool, np.floating, np.integer))} if info is not None else {}
    return bb, fields


if __name__ == "__main__":
    for d, idx, t in [("/tmp/qam_eq", 0, 3), ("/tmp/qam_eq", 0, 0), ("/tmp/qam_eq_tx500_to_ftx1f", 0, 0), ("/tmp/qam_eq_tx500_to_ftx1f", 0, 1)]:
        rx_a, tx_a, bits = load(d, idx, t, "rx")
        rxd, lag, txb, cfo = prep(rx_a, tx_a)
        half = NT // 2; a, b = half, txb.size - half
        y = rxd[lag + a: lag + b]; fit, e, h, sinr = lsfit(y, [design(txb, None, NT, a, b)])
        bb, info = dec_info(idx, rx_a)
        bb0, info0 = dec_info(idx, rebuild(rxd, lag, a, fit))
        bb6, _ = dec_info(idx, rebuild(rxd, lag, a, fit + e * 10 ** (-6 / 20)))
        keys = [k for k in info if any(s in k.lower() for s in ("cfo", "snr", "timing", "gate", "clock", "ppm", "peak", "metric", "doppler"))]
        print(f"{os.path.basename(d)} r{idx}_t{t}: ls161 {sinr:.1f}  raw {nerr(bb, bits)}e  e=0 {nerr(bb0, bits)}e  e-6dB {nerr(bb6, bits)}e   acq raw: " +
              ", ".join(f"{k}={float(info[k]):.3g}" for k in keys) + "   acq e=0: " + ", ".join(f"{k}={float(info0[k]):.3g}" for k in keys if k in info0), flush=True)
        # symbol-spaced n12 and T2 n12 on e=0 too
        for lab, frac, nt in [("SS n12", False, 12), ("T2 n12", True, 12), ("T2 n16", True, 16)]:
            b1, _ = dec_info(idx, rebuild(rxd, lag, a, fit), frac, nt)
            print(f"      e=0 {lab}: {nerr(b1, bits)}e")
