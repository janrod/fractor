#!/usr/bin/env python3
"""Golden vectors for the robust family's preamble acquirer, `modem.fsk_acquisition.FSKAcquirer.acquire` (energy-
fraction correlation over a tone x CFO grid, the energy-spread guard, the exact-spacing timing refine, the parabolic CFO
refine and the coherent fine-CFO stage; unchanged since 2026-09-28).

Every robust rung shares one configuration (BFSK, sps 168, hop 42, +-60 Hz in 2.5 Hz steps, fine baseline 0.75 s,
spread 0.25); only the preamble length differs. To keep the comparison about the algorithm, the vectors carry what the
Python side computes with library routines a port would otherwise have to reproduce bit for bit: the matched-filter
grid (`np.exp`), the modulator's symbol waveforms, and the fine stage's FFT length (`scipy.fft.next_fast_len`).
Recorded from noisy decodes of rungs 4 (L48), 7 (L192) and 6 (L384). Timing is checked exactly, the CFO and metric
to a tolerance. Writes ``rust/vectors/fskacq/``.

    OMP_NUM_THREADS=1 ./.venv/bin/python rust/tools/dump_fskacq_vectors.py
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import json  # noqa: E402
import sys  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
OUT = REPO / "rust" / "vectors" / "fskacq"


def main() -> int:
    import modem.fsk_acquisition as fa
    from arq.phy import RungLink
    OUT.mkdir(parents=True, exist_ok=True)
    man = {"layout": "per rung: grid (complex128 m x n_cfo x sps), tones (complex128 m x sps), pattern (i32 L); "
                     "per case: rx (complex64 n, widened)", "rungs": {}, "cases": {}}
    rec, orig = [], fa.FSKAcquirer.acquire

    def wrap(self, rx):
        out = orig(self, rx)
        rec.append((self, np.asarray(rx).copy(), out))
        return out
    fa.FSKAcquirer.acquire = wrap
    try:
        for rung, snrs in ((4, (-6.0, -11.0)), (7, (-6.0, -11.0)), (6, (-14.0,))):
            link = RungLink(rung)
            a = link.ota.acq
            with open(OUT / f"r{rung}_tables.bin", "wb") as fh:
                fh.write(np.asarray(a._grid, "<c16").tobytes())
                fh.write(np.asarray(a.fsk._tones, "<c16").tobytes())
                fh.write(np.asarray(a.pattern, "<i4").tobytes())
            man["rungs"][str(rung)] = {"m": int(a.fsk.m), "n_cfo": int(a.cfos.size), "sps": int(a.sps), "hop": int(a.hop),
                                       "L": int(a.pattern.size), "cfo_step": float(a.cfos[1] - a.cfos[0]),
                                       "cfo_range": float(a.cfo_range_hz), "fs": float(a.fsk.fs),
                                       "min_energy_spread": float(a.min_energy_spread),
                                       "fine": a._fine_ref is not None,
                                       "fine_segments": int(getattr(a, "fine_segments", 0)),
                                       "fine_segment_symbols": int(getattr(a, "fine_segment_symbols", 0)),
                                       "fine_nfft": int(getattr(a, "_fine_nfft", 0))}
            for snr in snrs:
                rng = np.random.default_rng(int(500 + rung * 3 - snr))
                bits = rng.integers(0, 2, link.k)
                audio = link.transmit_burst([bits])
                sig = np.sqrt(np.mean(audio ** 2) / 10 ** (snr / 10) * (link.fs / 2 / 4000))
                y = np.concatenate([np.zeros(int(2 * link.fs)), audio, np.zeros(int(2 * link.fs))])
                n0 = len(rec)
                link.receive_burst(y + sig * rng.standard_normal(y.size), 1)
                for j, (acq, rx, out) in enumerate(rec[n0:n0 + 1]):
                    # A window from 4000 samples before the full call's timing through the preamble plus margin,
                    # stored as complex64 (widened exactly) and re-acquired: the reference is on exactly this input.
                    lo = max(0, int(out.timing) - 4000)
                    hi = min(rx.size, int(out.timing) + (acq.pattern.size + 4) * acq.sps)
                    rx = np.asarray(rx[lo:hi]).astype(np.complex64).astype(complex)
                    out = orig(acq, rx)
                    key = f"r{rung}_{int(-snr)}dB_{j}"
                    (OUT / f"{key}.bin").write_bytes(np.asarray(rx, "<c8").tobytes())
                    man["cases"][key] = {"rung": rung, "n": int(rx.size), "timing": int(out.timing),
                                         "cfo_hz": float(out.cfo_hz), "metric": float(out.metric)}
                    print(key, man["cases"][key])
    finally:
        fa.FSKAcquirer.acquire = orig
    (OUT / "manifest.json").write_text(json.dumps(man, indent=1) + "\n")
    print("wrote", OUT, len(man["cases"]), "cases")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
