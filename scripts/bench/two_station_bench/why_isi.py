"""Does delay-spread ISI (a filter's group delay) reproduce '16QAM dies / 8PSK
survives' at +18 dB? And does a wider equalizer or T/2 fractional spacing rescue
16QAM? If T/2 or wide taps rescue it, tomorrow's re-decode of the FTX capture is
a SOFTWARE fix (no radio change)."""
import numpy as np, sys
from dataclasses import replace
sys.path.insert(0, ".")
from arq.rate_control import DEFAULT_LADDER
from modem.otalink import OTALink, OTALinkConfig
from modem.passband import PassbandModem
from modem.turbo_qam import build_qam_link
from scripts.run_station_sim import make_hf_channel
rng = np.random.default_rng(77)

def make_ota(idx, n_taps, whiten=False):
    p = DEFAULT_LADDER[idx]; cfg = p.turbo_config
    if n_taps is not None: cfg = replace(cfg, n_taps=n_taps)
    link = build_qam_link(cfg)
    return OTALink(link, PassbandModem(), OTALinkConfig(ls=16, m=16, whiten_qrm=whiten)), link.code

def trial(idx, snr, echo_ms, n_taps, frac=False, n=8):
    ota, code = make_ota(idx, n_taps)
    ok = 0
    for _ in range(n):
        f = rng.integers(0, 2, code.k)
        wave, meta = ota.transmit(f)
        ch = make_hf_channel(ota.pm.audio_fs, cfo_hz=0.0, echo_ms=echo_ms, echo_gain=0.6,
                             snr4k_db=snr, seed=int(rng.integers(1e6)))
        noisy = np.asarray(ch(np.asarray(wave, float)), float)
        recv = ota.receive_burst_fs if frac else ota.receive_burst
        res, info = recv(noisy, meta, 1)
        b = None if res[0] is None else np.asarray(res[0].message_bits, int)
        if b is not None and np.array_equal(b, np.asarray(f, int)): ok += 1
    return ok, n

print("Echo/ISI sweep @ +18 dB, n_taps=6 (the shipping equalizer): does 16QAM die, 8PSK live?")
print(f"  {'echo_ms':>8} {'8PSK(r3)':>9} {'16QAM(r2)':>10}")
for e in [0.0, 0.2, 0.4, 0.8, 1.5, 3.0]:
    o3, n3 = trial(3, 18.0, e, 6); o2, n2 = trial(2, 18.0, e, 6)
    print(f"  {e:>8.1f} {f'{o3}/{n3}':>9} {f'{o2}/{n2}':>10}", flush=True)

print("\nAt echo=0.8 ms (16QAM-breaking?), does a WIDER equalizer or T/2 rescue 16QAM?")
print(f"  {'config':>16} {'16QAM(r2)':>10}")
for label, nt, fr in [("n_taps=6", 6, False), ("n_taps=12", 12, False),
                      ("n_taps=20", 20, False), ("T/2 n_taps=6", 6, True),
                      ("T/2 n_taps=12", 12, True)]:
    o2, n2 = trial(2, 18.0, 0.8, nt, frac=fr)
    print(f"  {label:>16} {f'{o2}/{n2}':>10}", flush=True)
