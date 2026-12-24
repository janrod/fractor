#!/usr/bin/env python3
"""Full over-the-air chain: bits -> real audio -> channel -> decode.

Exercises `modem/otalink.py` (`OTALink`) — the whole two-radio path wired as one
object (docs/archive/acquisition_progress.md §"Done — full OTA integration"): a TurboLink
frame is turned into the real SSB-passband audio the FTX-1F would transmit, run
through an audio-rate multipath, a real carrier-frequency offset (what a dial /
TCXO mismatch between two radios does), and real AWGN at a target SNR@4kHz, then
acquired (coarse Schmidl-Cox timing + CFO, de-rotate, fine timing on the frame's
own unique PN preamble), decimated, and turbo-decoded.

Unlike the symbol-rate monkey sweep, SNR here is a *measured* quantity on real
audio in the 4 kHz reference band (via the passband chain), the exact convention
PACTOR-4 is quoted in. This is the sim-side validation of the two-radio test
before any radio is connected.

Usage:
    python scripts/run_ota_validation.py [--snr 8] [--echo-ms 1.0] [--cfos -45 0 30]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
from scipy.signal import hilbert

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fec.bp_decoder import BPDecoder
from fec.interleaver import Interleaver
from fec.ldpc import LDPCCode
from modem.otalink import OTALink, OTALinkConfig
from modem.passband import PassbandModem
from modem.turbo_link import TurboLink, TurboLinkConfig


def ssb_freq_shift(audio: np.ndarray, cfo_hz: float, fs: float) -> np.ndarray:
    """A faithful real-passband CFO: frequency-shift the analytic signal."""
    if cfo_hz == 0.0:
        return audio
    t = np.arange(audio.size)
    return np.real(hilbert(audio) * np.exp(2j * np.pi * cfo_hz * t / fs))


def build_link(seed: int = 1) -> tuple[OTALink, LDPCCode]:
    code = LDPCCode.from_802_11n("1/2")
    il = Interleaver(code.n, seed=seed)
    dec = BPDecoder(code.H, max_iter=20, alpha=0.8)
    turbo = TurboLink(code, il, dec, TurboLinkConfig(n_taps=8, n_turbo=8))
    return OTALink(turbo, PassbandModem(), OTALinkConfig(ls=16, m=16)), code


def run_one(ota: OTALink, code: LDPCCode, snr4k_db: float, echo_ms: float,
            cfo_hz: float, rng: np.random.Generator) -> dict:
    pm = ota.pm
    msg = rng.integers(0, 2, code.k)
    clean, meta = ota.transmit(msg)

    # Leading silence gap: unknown frame start + a noise floor to read SNR off.
    audio = np.concatenate([np.zeros(6000), clean])
    if echo_ms > 0:  # static 2-ray multipath at audio rate
        d = int(round(echo_ms * 1e-3 * pm.audio_fs))
        h = np.zeros(d + 1)
        h[0], h[d] = 1.0, 0.5
        audio = np.convolve(audio, h)
    audio = ssb_freq_shift(audio, cfo_hz, pm.audio_fs)

    s = np.mean(clean**2)  # AWGN at target SNR in the 4 kHz reference band
    sigma2 = (s / 10 ** (snr4k_db / 10)) * (pm.audio_fs / 2.0) / 4000.0
    audio = audio + np.sqrt(sigma2) * rng.standard_normal(audio.size)

    res, info = ota.receive(audio, meta, true_message=msg)
    return {
        "cfo_true": cfo_hz,
        "cfo_est": info.cfo_hz,
        "snr_est": info.snr4k_db,
        "ber": float(np.mean(res.message_bits != msg)),
        "converged": res.converged,
        "iters": res.iterations,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--snr", type=float, default=8.0, help="SNR @ 4 kHz (dB)")
    ap.add_argument("--echo-ms", type=float, default=1.0, help="2-ray echo delay (ms)")
    ap.add_argument("--cfos", type=float, nargs="+", default=[-45.0, 0.0, 30.0],
                    help="carrier-frequency offsets to test (Hz)")
    args = ap.parse_args()

    ota, code = build_link()
    rng = np.random.default_rng(2)

    print(f"Full OTA chain  |  SNR@4kHz = {args.snr:.1f} dB  |  "
          f"echo = {args.echo_ms:.1f} ms  |  code = 802.11n rate-1/2 N={code.n}")
    print(f"{'CFO true':>9} {'CFO est':>9} {'SNR est':>8} {'BER':>8} {'iters':>6}  status")
    print("-" * 57)
    for cfo in args.cfos:
        r = run_one(ota, code, args.snr, args.echo_ms, cfo, rng)
        status = "OK" if r["converged"] and r["ber"] == 0.0 else "FAIL"
        print(f"{r['cfo_true']:>+9.1f} {r['cfo_est']:>+9.2f} {r['snr_est']:>8.2f} "
              f"{r['ber']:>8.2e} {r['iters']:>6d}  {status}")


if __name__ == "__main__":
    main()
