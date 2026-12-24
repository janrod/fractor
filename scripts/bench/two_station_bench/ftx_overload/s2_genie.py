"""Genie decodes: how much of the FTX residual must go for rung 0 to decode (T/2 n20)?
Variants per capture: rebuilt control; residual scaled by -3/-6/-10 dB; residual removed (pure
161-tap linear channel + nothing); AirSpy capture noised to the FTX's LS-SINR (is 14.5 dB enough?)."""
from common import *
from s1_residual import lsfit, NT
from dataclasses import replace
from scipy.signal import resample_poly
from arq.rate_control import DEFAULT_LADDER
from modem.otalink import OTALink, OTALinkConfig
from modem.passband import PassbandModem
from modem.turbo_qam import build_qam_link


def decoder(idx, frac=True, nt=20):
    cfg = replace(DEFAULT_LADDER[idx].turbo_config, n_taps=nt, n_turbo=8)
    link = build_qam_link(cfg)
    ota = OTALink(link, PassbandModem(), OTALinkConfig(ls=RungLink._OTA_LS, m=RungLink._OTA_M))
    meta = RungLink(idx)._meta
    def dec(audio):
        res, info = (ota.receive_burst_fs if frac else ota.receive_burst)(np.asarray(audio, float), meta, 1)
        r0 = res[0]; bb = None if r0 is None else getattr(r0, "message_bits", None)
        return bb, getattr(info, "snr4k_db", float("nan"))
    return dec


def rebuild(rxd, lag, a, y_new):
    z = rxd.copy(); z[lag + a: lag + a + y_new.size] = y_new
    z48 = resample_poly(z, T.DEC, 1); nn = np.arange(z48.size)
    return 2 * np.real(z48 * np.exp(2j * np.pi * T.FC * nn / T.FS))


def nerr(bb, bits):
    return -1 if bb is None else int(np.sum(np.asarray(bb, int) != bits))


if __name__ == "__main__":
    d = "/tmp/qam_eq_tx500_to_ftx1f"
    idx = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    dec = decoder(idx)
    for t in range(4):
        rx_a, tx_a, bits = load(d, idx, t, "rx")
        rxd, lag, txb, cfo = prep(rx_a, tx_a)
        half = NT // 2; a, b = half, txb.size - half
        y = rxd[lag + a: lag + b]
        fit, e, h, sinr = lsfit(y, [design(txb, None, NT, a, b)])
        row = [f"r{idx}_t{t} ls161 {sinr:.1f}: raw {nerr(dec(rx_a)[0], bits)}e"]
        for name, yy in [("rebuilt", y), ("e-3dB", fit + e * 10 ** (-3 / 20)), ("e-6dB", fit + e * 10 ** (-6 / 20)),
                         ("e-10dB", fit + e * 10 ** (-10 / 20)), ("e=0", fit)]:
            bb, snr = dec(rebuild(rxd, lag, a, yy))
            row.append(f"{name} {nerr(bb, bits)}e")
        # AirSpy noised to the FTX's SINR, and to sinr-2, sinr+2
        air, _, _ = load(d, idx, t, "air")
        for tgt in (sinr - 2, sinr, sinr + 2):
            xn = T.add_noise_to_sinr(air, tx_a, tgt)
            bb, snr = dec(xn)
            row.append(f"air@{tgt:.1f} {nerr(bb, bits)}e")
        print("  ".join(row), flush=True)
