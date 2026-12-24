#!/usr/bin/env python3
"""Where does a SHORT split-baud frame stop working, and does its preamble have to be L192?

A7 records the IR-HARQ blocker as "a short-payload PHY" and prices it as a design gate. The
waveform underneath the ladder already takes an arbitrary `message_len` and an arbitrary
`preamble_len`; what refuses a short frame is a GUARD in `arq.phy.RungLink.transmit_burst`
(`if m.size != self.k: raise`). So the question is not whether a short frame can be built but
how deep it works and what preamble it needs.

Falsifier, written before the sweep (CLAUDE.md design discipline). The design's whole bet is
MIL-STD's rule that preamble length tracks payload length. If a short frame at L48 does not hold
rung 7's declared -11.0 dB floor at a rate within noise of the full L192 frame, the preamble
cannot be shortened for short payloads, the airtime claim collapses to the L192 rows (which are
worth ~1x and buy nothing), and this route is dead. Second falsifier: if decode-given-acquisition
is worse for the short frame than the full frame at the same SNR, short blocks are losing coding
gain and the convolutional-payload assumption needs revisiting.

Channel: `ccir_moderate`, the channel the ladder DECLARES on. Not AWGN -- P11's L48 result and
rung 7's floor are both moderate numbers and an AWGN sweep would grade a channel the link never
runs on.
"""
import os
for v in ("OMP_NUM_THREADS","OPENBLAS_NUM_THREADS","MKL_NUM_THREADS"): os.environ[v]="1"
import sys, dataclasses
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from functools import partial

import numpy as np
from modem.split_baud import SplitBaudLink, rung_config
from channel_sim.profiles import compose, dial_offset_hz, make_profile

CFO_HZ = 8.0     # the crawl surface's own dial offset, so these numbers are comparable to it


def _channel(fs, snr, seed):
    """Exactly `scripts/run_crawl_fer_surface.py::_channel` for a fading profile -- same
    constructor, same single_shot, same dial offset -- so a threshold here is comparable with
    the surface the ladder selects on rather than a second, subtly different channel."""
    base = make_profile("ccir_moderate", fs, snr4k_db=snr, seed=seed, single_shot=True)
    return compose(base, partial(dial_offset_hz, fs=fs, offset_hz=CFO_HZ))

BASE = rung_config(7)
ARMS = [(972,192,"full frame, shipped"), (972,48,"full frame, L48"),
        (135,192,"IR increment, L192"), (135,48,"IR increment, L48"),
        (61,192,"control frame, L192"), (61,48,"control frame, L48")]
SNRS = (-8.0,-10.0,-11.0,-12.0,-14.0,-16.0)
N = 24

def run(cfg, snr, seed):
    link = SplitBaudLink(cfg)
    rng = np.random.default_rng(seed)
    bits = rng.integers(0, 2, cfg.message_len)
    a = link.transmit(bits)
    noisy = _channel(float(cfg.fs), float(snr), seed)(a)
    try:
        out = link.receive(noisy)
    except Exception:
        return False
    got = out[0] if isinstance(out, tuple) else out
    return bool(got is not None and len(got) == len(bits) and np.array_equal(got, bits))

print(f"ccir_moderate, {N} seeds/point, rung 7 geometry (m=32, payload_baud 34.19)")
hdr = "".join(f"{s:>8.0f}" for s in SNRS)
print(f"{'arm':<24}{'airtime':>8}{hdr}")
for msg, pre, label in ARMS:
    cfg = dataclasses.replace(BASE, message_len=msg, preamble_len=pre)
    air = SplitBaudLink(cfg).total_airtime_s
    row = []
    for snr in SNRS:
        ok = sum(run(cfg, snr, 4000 + 97 * i + int(snr)) for i in range(N))
        row.append(f"{ok}/{N}")
    print(f"{label:<24}{air:>7.2f}s" + "".join(f"{c:>8}" for c in row))
