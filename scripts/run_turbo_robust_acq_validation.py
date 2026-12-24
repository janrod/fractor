#!/usr/bin/env python3
"""Deep-SNR tone-preamble acquisition for the coherent turbo mode.

Validates :class:`~modem.turbo_robust_acq.RobustAcqOTALink`: the floor mode's
tone-preamble acquisition ported onto the turbo frame, so the coherent link can
*synchronize* far below the SNR at which Schmidl-Cox on a BPSK preamble gives up.

Two probes, both over the real 48 kHz passband chain with a dial-offset CFO and a
short (1 ms) two-ray stable multipath:

  1. Acquisition wall. At a deep SNR@4kHz, compare CFO recovery by Schmidl-Cox
     (OTALink's front-end) vs the tone-preamble acquirer. Schmidl-Cox's normalized
     metric stops finding the preamble below ~-5 dB; the tone preamble locates its
     pattern well under the noise floor and still returns CFO to ~1 Hz.

  2. Decode floor. Run the full RobustAcqOTALink chain (tone acquisition -> wide PN
     fine-timing -> fine-CFO refinement -> turbo decode) across SNR and spread
     factor, reporting frames closed. With sync solved, the floor is set by the
     turbo equalizer/channel estimator, not acquisition: spread-8 (~100 bps) closes
     to a few dB SNR@4kHz, spread-32 (~27 bps) a few dB deeper.

This is the coherent *slow/short-delay* mode's over-the-air front-end. It does NOT
make turbo reach -20 dB or survive fast fading over an 8.8 ms spread -- that is the
CSI-bootstrap wall the non-coherent floor mode owns (docs/archive/floor_mode_rethink.md).

Usage:
    python scripts/run_turbo_robust_acq_validation.py
        [--spreads 8 32] [--snrs 6 2 -2] [--cfo 15] [--frames 4] [--delay-ms 1.0]
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import numpy as np
from scipy.signal import hilbert

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from channel_sim.watterson import ChannelProfile, WattersonChannel, WattersonTap
from fec.bp_decoder import BPDecoder
from fec.interleaver import Interleaver
from fec.ldpc import LDPCCode
from modem.acquisition import estimate_cfo_timing
from modem.otalink import OTALink, OTALinkConfig
from modem.passband import PassbandModem
from modem.turbo_link import TurboLink, TurboLinkConfig
from modem.turbo_robust_acq import RobustAcqConfig, RobustAcqOTALink


def build(spread: int) -> RobustAcqOTALink:
    code = LDPCCode.from_802_11n("1/2")
    il = Interleaver(code.n, seed=1)
    dec = BPDecoder(code.H, max_iter=30, alpha=0.8)
    db = spread * max(1, round(48 / spread))
    turbo = TurboLink(
        code, il, dec,
        TurboLinkConfig(n_taps=24, n_turbo=6, spread_factor=spread, data_block=db),
    )
    ota = OTALink(turbo, PassbandModem(), OTALinkConfig(ls=16, m=16))
    return RobustAcqOTALink(ota, RobustAcqConfig())


def channel(audio, fs, cfo_hz, snr4k_db, clean, seed, delay_s):
    prof = ChannelProfile("p", (WattersonTap(0.0, 0.0, 0.1), WattersonTap(delay_s, 0.0, 0.1)))
    faded = np.real(
        WattersonChannel(prof, fs=fs, rng=np.random.default_rng(700 + seed)).apply(hilbert(audio))
    )
    t = np.arange(faded.size)
    shifted = np.real(hilbert(faded) * np.exp(2j * np.pi * cfo_hz * t / fs))
    rng = np.random.default_rng(9000 + seed)
    nvar = (np.mean(clean ** 2) / 10 ** (snr4k_db / 10)) * (fs / 2.0) / 4000.0
    return shifted + np.sqrt(nvar) * rng.standard_normal(shifted.size)


def probe_acquisition(link: RobustAcqOTALink, cfo: float, snrs, frames, delay_s):
    """Schmidl-Cox vs tone-preamble CFO recovery at deep SNR."""
    ota, pm = link.ota, link.pm
    print(f"\n[1] Acquisition wall (CFO recovery) | CFO {cfo:+.0f} Hz | {frames} frames")
    print(f"    {'SNR@4k':>7} | {'Schmidl-Cox':>18} | {'tone preamble':>18}")
    for snr in snrs:
        sc_ok = tp_ok = 0
        for f in range(frames):
            rng = np.random.default_rng(200 + f)
            msg = rng.integers(0, 2, 972)
            tx, _ = link.transmit(msg)
            audio = np.concatenate([np.zeros(4000), tx])
            audio = channel(audio, link.fs, cfo, snr, tx, f, delay_s)
            # Schmidl-Cox on the turbo audio (skip the tone preamble region).
            turbo_audio = audio[link.preamble_samples:]
            t = np.arange(turbo_audio.size)
            bb = turbo_audio * (2.0 * np.exp(-2j * np.pi * pm.carrier_hz * t / link.fs))
            mf0 = np.convolve(bb, pm.rrc)
            acq = estimate_cfo_timing(mf0, ota.cfg.ls * pm.sps, ota.cfg.m, link.fs)
            sc_ok += int(abs(acq.cfo_hz - cfo) < 3.0)
            # Tone-preamble acquirer.
            r = link._acq.acquire(hilbert(audio))
            tp_ok += int(abs(r.cfo_hz - cfo) < 3.0)
        print(f"    {snr:+6.0f} | {sc_ok:>10}/{frames:<7} | {tp_ok:>10}/{frames:<7}")


def probe_decode(link: RobustAcqOTALink, spread, cfo, snrs, frames, delay_s):
    bps = link.ota.turbo.code.k * link.pm.symbol_rate / \
        link.ota.transmit(np.zeros(link.ota.turbo.code.k, int))[1]["n"]
    print(f"\n[2] Decode floor | spread={spread} ({bps:.0f} bps) | CFO {cfo:+.0f} | {frames} frames")
    for snr in snrs:
        ok = acq = 0
        t0 = time.time()
        for f in range(frames):
            rng = np.random.default_rng(200 + f)
            msg = rng.integers(0, 2, link.ota.turbo.code.k)
            tx, meta = link.transmit(msg)
            audio = np.concatenate([np.zeros(4000), tx])
            audio = channel(audio, link.fs, cfo, snr, tx, f, delay_s)
            try:
                res, info = link.receive(audio, meta, true_message=msg)
                ok += int(res.converged and np.array_equal(res.message_bits, msg))
                acq += int(abs(info.cfo_hz - cfo) < 3.0)
            except Exception:
                pass
        print(f"    snr@4k={snr:+.0f}: {ok}/{frames} closed, {acq}/{frames} acquired  "
              f"[{time.time() - t0:.0f}s]", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--spreads", type=int, nargs="+", default=[8, 32])
    ap.add_argument("--snrs", type=float, nargs="+", default=[6, 2, -2])
    ap.add_argument("--acq-snrs", type=float, nargs="+", default=[-2, -6, -10, -14])
    ap.add_argument("--cfo", type=float, default=15.0)
    ap.add_argument("--frames", type=int, default=4)
    ap.add_argument("--delay-ms", type=float, default=1.0)
    a = ap.parse_args()
    delay_s = a.delay_ms * 1e-3

    print("=" * 68)
    print("Turbo mode + deep-SNR tone-preamble acquisition (1 ms stable multipath)")
    print("=" * 68)
    link8 = build(8)
    probe_acquisition(link8, a.cfo, a.acq_snrs, a.frames, delay_s)
    for spread in a.spreads:
        link = link8 if spread == 8 else build(spread)
        probe_decode(link, spread, a.cfo, a.snrs, a.frames, delay_s)


if __name__ == "__main__":
    main()
