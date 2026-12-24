#!/usr/bin/env python3
"""P9's premise, tested the way FST4 actually builds its ladder: change ONLY the keying rate.

FST4 spans 23 dB of threshold at a flat 4.16-4.45 dB Eb/N0 and 24.9-26.6% of Shannon across seven
sequence lengths, and the construction is stated plainly in the prior art: *one waveform, one
code, one sync fraction; only the keying rate changes.* P9 prices ~6 dB of depth inside the
existing 64 s cap on that basis.

P10 measured that OUR family does NOT hold Eb/N0 as it slows -- 7.57 dB at 14 bps, 9.71 at 6.8,
10.86 at 4.1 -- so P9's 6 dB is currently priced against an efficiency the ladder does not keep.
But P10's slow arms buy depth with REPETITION (rungs 5/6 are short binary symbols repeated),
which is a different purchase from FST4's. Repetition adds redundancy; slowing the symbol clock
adds energy per symbol at constant redundancy and should cost no coding gain.

HYPOTHESIS: the efficiency loss P10 measured is a property of repetition, not of slowing down,
and holding code + block + order fixed while lowering only `payload_baud` will hold Eb/N0 roughly
flat the way FST4's does.

FALSIFIER, WRITTEN BEFORE THE SWEEP. If Eb/N0 at the FER <= 0.10 threshold degrades with falling
keying rate at the same slope P10 measured for the repetition ladder (~1.6 dB per halving), then
the mechanism is NOT repetition, the FST4 comparison does not transfer to this waveform, and
P9's ~6 dB is not available by this route. Stop, and say so. A partial result -- flat over one
halving and degrading after -- bounds how far the lever reaches and is also an answer.

Channel: `ccir_moderate`, the channel the ladder declares on. Eb/N0 = SNR@4k + 10log10(4000/Rb).
"""
import os
for v in ("OMP_NUM_THREADS","OPENBLAS_NUM_THREADS","MKL_NUM_THREADS"): os.environ[v]="1"
import sys, dataclasses, math
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from functools import partial

import numpy as np
from modem.split_baud import SplitBaudLink, rung_config
from channel_sim.profiles import compose, dial_offset_hz, make_profile

CFO_HZ = 8.0     # the crawl surface's own dial offset, so these numbers are comparable to it


def _channel(fs, snr, seed):
    """Exactly `scripts/run_crawl_fer_surface.py::_channel` for a fading profile, so a
    threshold here is comparable with the surface the ladder actually selects on."""
    base = make_profile("ccir_moderate", fs, snr4k_db=snr, seed=seed, single_shot=True)
    return compose(base, partial(dial_offset_hz, fs=fs, offset_hz=CFO_HZ))

# `rung_config(19)` returns message_len=96, which is NOT what rung 7 flies -- `RungLink(19).k`
# is 972 and the ladder's 25.56 s frame is the 972 one. Swept at 96 the baseline arm could not
# reach FER <= 0.10 anywhere, which is how this was caught: a harness whose baseline does not
# reproduce a known-good input is not measuring what it claims (CLAUDE.md, measurement
# discipline). Pinned to the shipped block here, and gated on reproducing -11.0 below.
BASE = dataclasses.replace(rung_config(7), message_len=972)
N = 16
MAX_AIRTIME_S = 64.0        # MAX_ROBUST_FRAME_AIRTIME_S -- the cap P9 is priced inside


def fer(cfg, snr, n=N):
    link = SplitBaudLink(cfg)
    bad = 0
    for i in range(n):
        rng = np.random.default_rng(7000 + 131 * i + int(round(snr * 10)))
        bits = rng.integers(0, 2, cfg.message_len)
        a = link.transmit(bits)
        noisy = _channel(float(cfg.fs), float(snr), 7000 + 131 * i + int(round(snr * 10)))(a)
        try:
            out = link.receive(noisy)
            got = out[0] if isinstance(out, tuple) else out
            ok = got is not None and len(got) == len(bits) and np.array_equal(got, bits)
        except Exception:
            ok = False
        bad += not ok
    return bad / n


# KNOWN-GOOD GATE. The shipped rung 7 crosses FER <= 0.10 at exactly -11.0 dB on this channel
# (`crawl_fer_mid_rungs_2026-09-25.md`, 512 seeds). If this harness cannot reproduce that within
# a grid step, nothing below it means anything and the run aborts rather than printing numbers.
_base_fer = {s: fer(BASE, s) for s in (-10.0, -11.0, -12.0)}
print(f"baseline check, shipped rung 7 (972 bits, L192): "
      + "  ".join(f"{k:+.0f}dB FER {v:.3f}" for k, v in _base_fer.items()))
if not (_base_fer[-11.0] <= 0.10 < _base_fer[-12.0] or _base_fer[-10.0] <= 0.10 < _base_fer[-11.0]):
    raise SystemExit("ABORT: baseline does not reproduce rung 7's -11.0 dB crossing; "
                     "the harness is not validated and its other rows are meaningless.")
print("baseline reproduces the published crossing -- proceeding\n")
print(f"ccir_moderate, {N} seeds/point, rung 7 geometry with ONLY payload_baud changing")
print(f"{'payload_baud':>13}{'info bps':>10}{'airtime':>9}{'FER<=0.10 at':>14}{'Eb/N0 dB':>10}")
div = 1
while True:
    baud = BASE.payload_baud / div
    cfg = dataclasses.replace(BASE, payload_baud=baud)
    link = SplitBaudLink(cfg)
    air = link.total_airtime_s
    if air > MAX_AIRTIME_S:
        print(f"{baud:>13.2f}  -- {air:.1f} s exceeds the {MAX_AIRTIME_S:.0f} s cap, stop")
        break
    rb = cfg.message_len / air            # delivered info bits per second of key-down
    # Walk down in 1 dB steps until FER exceeds 0.10; report the last passing point.
    thr = None
    snr = -8.0
    while snr >= -30.0:
        f = fer(cfg, snr)
        if f <= 0.10:
            thr = snr
            snr -= 1.0
        else:
            break
    if thr is None:
        print(f"{baud:>13.2f}{rb:>10.2f}{air:>8.1f}s{'never <=0.10':>14}{'-':>10}")
    else:
        ebn0 = thr + 10.0 * math.log10(4000.0 / rb)
        print(f"{baud:>13.2f}{rb:>10.2f}{air:>8.1f}s{thr:>13.1f} {ebn0:>9.2f}")
    div *= 2
