#!/usr/bin/env python3
"""BACKLOG S-oob: does a tone keyed WITH our burst, outside our band, inflate the reported SNR? (`sim`)

`modem.snr.estimate_snr4k_db` band-limits the noise side only, so energy that appears with the burst
and not in the gap ahead of it counts as signal (T-sd: +34 dB on KiwiSDR captures, a neighbour at
+4.8 kHz). This puts a CW tone at +10 dB over our burst at several audio frequencies on rung 3
(T/2 receiver, true SNR +5 dB@4k, 12 frames each) and reads the station's report.

Result 2026-10-11: no bias at 2.8 and 3.5 kHz (+4.7 / +4.8 dB), +9 dB at 4.85 and 6 kHz -- the
receive chain filters the band up to ~3.5 kHz; above ~4 kHz counts. A rig's SSB filter (~3 kHz)
removes that before the sound card, so the station's exposure needs a filter wider than ~3.5 kHz.

    python scripts/run_snr_oob_exposure.py
"""
import os; os.environ["OMP_NUM_THREADS"]="1"
import sys; sys.path[:0]=['.','scripts']
import numpy as np
from arq.phy import RungLink
from channel_sim.awgn import add_snr4k_noise, tx_power
link = RungLink(3, frac_spaced=True); fs = float(link.fs)
rng = np.random.default_rng(5)
for tone_hz in (2800.0, 3500.0, 4845.0, 6000.0):
    for sir_db in (None, 10.0):          # tone power relative to our burst power
        rep=[]; dec=0
        for b in range(12):
            bits = rng.integers(0, 2, link.k); tx = link.transmit_burst([bits]); p = tx_power(tx)
            lead = int(1.0*fs); win = np.zeros(tx.size + 2*lead); win[lead:lead+tx.size] = tx
            if sir_db is not None:
                t = np.arange(tx.size)/fs
                win[lead:lead+tx.size] += np.sqrt(2*p*10**(sir_db/10))*np.cos(2*np.pi*tone_hz*t)
            noisy,_ = add_snr4k_noise(win, p, 5.0, fs, rng=rng)
            rx, info = link.receive_burst(noisy.astype(np.float32), 1)
            fr = rx[0] if rx else None
            if fr is not None and getattr(fr, "bits", None) is not None and np.array_equal(np.asarray(fr.bits)[:link.k], bits): dec+=1
            s = getattr(fr, "snr4k_db", np.nan) if fr is not None else np.nan
            rep.append(s)
        r=np.array(rep, float)
        print(f"tone {tone_hz:.0f} Hz, tone/burst {('none' if sir_db is None else f'{sir_db:+.0f} dB'):>8}: reported SNR median {np.nanmedian(r):+.1f} dB (true +5.0), decoded {dec}/12")
