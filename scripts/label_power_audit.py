"""Instrument (BACKLOG 2m, 2026-12-01): the SNR label's signal power against the gap estimator's signal window, per rung.

`channel_sim.awgn.tx_power` averages |x|^2 over samples with |x| > 1e-9 to leave out a keyed frame's lead and trail
silence. A waveform with exact zeros INSIDE the keyed span loses those samples too, so its label power reads high and
every simulated frame of it runs below its label. This prints, per coherent rung, the label power, the power over
the gap estimator's own signal window (`modem.otalink.OTALink._snr_estimates`: from 4 symbols past the onset to the
end of preamble plus stream), the share of exact zeros inside the keyed span, and the inflation that share implies.
Usage: python scripts/label_power_audit.py [rung ...]   (default: every coherent rung).
"""
from __future__ import annotations

import math
import sys

import numpy as np

from arq.frame import Frame, FrameType
from arq.phy import RungLink
from arq.rate_control import DEFAULT_LADDER
from channel_sim.awgn import tx_power


def audit(rung: int) -> dict | None:
    rl = RungLink(rung)
    ota = getattr(rl, "ota", None)
    if ota is None or not hasattr(ota, "pm") or DEFAULT_LADDER[rung].mode == "robust":
        return None
    pm, sps = ota.pm, ota.pm.sps
    f = Frame(type=FrameType.DATA, session_id=1, end_of_turn=True, burst_len=1, rate_idx=rung, payload=b"z" * 40)
    x = np.asarray(rl.transmit_burst([f.to_bits(rl.k)]), float)
    lead = int(round(ota.cfg.lead_silence_s * pm.audio_fs))
    n = int(rl._meta["n"])
    lo, hi = lead + 4 * sps, min(x.size, lead + (ota.preamble_symbols + n) * sps)
    keyed = np.flatnonzero(np.abs(x) > 1e-9)
    span = x[keyed[0]:keyed[-1] + 1]
    zeros = float(np.mean(np.abs(span) <= 1e-9))
    return dict(rung=rung, label_db=10 * math.log10(tx_power(x)), window_db=10 * math.log10(float(np.mean(x[lo:hi] ** 2))),
                span_db=10 * math.log10(float(np.mean(span ** 2))), zero_share=zeros,
                implied_db=-10 * math.log10(1.0 - zeros))


if __name__ == "__main__":
    from arq.rate_control import live_rate_idx
    rungs = [int(a) for a in sys.argv[1:]] or live_rate_idx()
    print("rung  label dB  window dB  window-label  span-label  zeros in span  implied")
    for r in rungs:
        a = audit(r)
        if a is None:
            continue
        print(f"{a['rung']:4d}  {a['label_db']:+8.3f}  {a['window_db']:+9.3f}  {a['window_db'] - a['label_db']:+12.3f}"
              f"  {a['span_db'] - a['label_db']:+10.3f}  {100 * a['zero_share']:12.2f}%  {a['implied_db']:+7.3f}")
