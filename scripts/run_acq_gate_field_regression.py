"""Field-IQ regression for the CFAR acquisition gate — prd_acquisition_gate.md §7.

Runs the real detector over the real 10 m contact capture (2026-08-28, HF+ Discovery,
768 kS/s): every real burst must clear the gate, the genuine 28 MHz band noise between
bursts must not, and — the leg with teeth — the real bursts re-embedded into the real noise
at −5/−6/−8 dB SNR@4k must still be detected. Synthetic ROC numbers do not override this.

Burst times are the IQ-aligned on-air timeline from
docs/bench_results/ota_10m_field_v03.md (seconds after 18:30:00 JST; capture starts 645 s).
"""

from __future__ import annotations

import os

os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

import argparse
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from radio.sdr_rx import sdr_iq_to_audio  # noqa: E402

from arq.link import AdaptiveLink  # noqa: E402
from channel_sim.awgn import measure_snr4k_real_from_powers  # noqa: E402

T0 = 645.0
SDR_FS = 768000.0
AFS = 48000.0
TUNE_HZ = -23.0     # measured dial offset (7300 decode); detector is CFO-immune anyway

# On-air timeline (start, dur, who). Overlapping pairs share a window.
BURSTS = [
    (655.68, 1.7, "INI CONNECT (faded)"), (662.84, 1.7, "INI CONNECT + RSP ACK"),
    (670.26, 1.0, "INI CONNECT"), (672.96, 1.0, "RSP KEEPALIVE"),
    (677.57, 0.8, "INI DATA"), (681.57, 0.8, "RSP KEEPALIVE"),
    (683.91, 1.0, "INI DATA"), (690.08, 1.6, "RSP+INI overlap"),
    (697.40, 1.0, "INI DATA"), (699.21, 1.0, "RSP KEEPALIVE"),
    (703.91, 0.8, "INI DISCONNECT"), (707.66, 0.8, "RSP KEEPALIVE"),
    (709.99, 0.8, "INI DISCONNECT"), (716.60, 1.0, "INI DISC + RSP KA"),
    (725.32, 0.8, "RSP KEEPALIVE"), (732.95, 1.0, "RSP KEEPALIVE"),
    (741.84, 1.0, "RSP KEEPALIVE"),
]
QUIET = [(646, 654), (658, 662), (665.5, 669.5), (674.5, 677), (678.9, 681),
         (685.5, 689.5), (692.2, 696.8), (700.7, 703.3), (705.2, 707.1),
         (711.3, 716.0), (718.1, 724.8), (726.6, 732.4), (734.5, 741.3), (743.3, 747.5)]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--iq", default="results/field_s2_400m/s2_400m_contact_645-748s.iq")
    ap.add_argument("--k", type=float, required=True, help="CFAR k under test (from the ROC)")
    ap.add_argument("--embed-snrs", nargs="*", type=float, default=[-5, -6, -8])
    args = ap.parse_args()

    iq = np.fromfile(args.iq, dtype=np.complex64)
    audio = sdr_iq_to_audio(iq, SDR_FS, AFS, tune_hz=TUNE_HZ, usb=True)
    link = AdaptiveLink()
    ol = link.link(link.anchor)

    def seg(t_a, t_b):
        return audio[int((t_a - T0) * AFS):int((t_b - T0) * AFS)]

    def ratio(x):
        _res, info = ol.receive_burst(x, 1, gate_k=None)
        return float(info.metric / max(info.metric_median, 1e-12))

    # ---- leg 1a: every real burst clears the gate --------------------------- #
    print(f"k = {args.k}")
    miss = 0
    for start, dur, who in BURSTS:
        r = ratio(seg(start - 1.0, start + dur + 1.0))
        ok = r >= args.k
        miss += not ok
        print(f"  burst {start:7.2f}s  ratio {r:9.1f}  {'PASS' if ok else '** MISS **'}  {who}")
    print(f"bursts: {len(BURSTS) - miss}/{len(BURSTS)} detected")

    # ---- leg 1b: real band noise stays below ------------------------------- #
    fa = n_windows = 0
    for a, b in QUIET:
        t = a
        while t + 4.0 <= b:
            r = ratio(seg(t, t + 4.0))
            n_windows += 1
            fa += r >= args.k
            t += 2.0
    print(f"quiet windows: {fa}/{n_windows} false alarms")

    # ---- leg 2: attenuated re-embedding ------------------------------------- #
    # Channel-band power via the detector's own downconverted energy: use rms in
    # the audio band as the working measure (both burst and noise pass the same path).
    def band_p(x):
        return float(np.mean(x ** 2))

    noise_ref = seg(718.1, 724.8)
    n_p = band_p(noise_ref)
    print("re-embedding real bursts into real noise:")
    for target in args.embed_snrs:
        det = tot = 0
        for start, dur, who in BURSTS:
            b = seg(start - 0.2, start + dur + 0.2)
            p = band_p(b) - n_p
            if p <= 0:
                continue
            # Real 48 kHz audio: the 4 kHz label converts with 4000/(fs/2), not
            # with the symbol rate's 4000/2400 (review 2026-09-05 R3, item 1.2 --
            # the pre-P1 form read 8.8 dB high on this capture). Single-sourced
            # with the injection dual in channel_sim.awgn.
            cur_snr = measure_snr4k_real_from_powers(p, n_p, AFS)
            scale = 10 ** ((target - cur_snr) / 20)
            for qi, (qa, qb) in enumerate(QUIET[:8]):
                host = seg(qa, min(qa + (b.size / AFS) + 2.0, qb)).copy()
                if host.size < b.size + int(1.0 * AFS):
                    continue
                at = int(0.5 * AFS)
                host[at:at + b.size] += b * scale
                tot += 1
                det += ratio(host) >= args.k
        rate = det / max(tot, 1)
        print(f"  {target:+.0f} dB: {det}/{tot} detected ({100 * rate:.1f}%)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
