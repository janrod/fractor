#!/usr/bin/env python3
"""Step 0 of v5 item 2 (`prd_wire_v5_2026-10-13.md`): permuted information bits (P7-w).

Today the known-bit claims the receiver can actually make sit in the frame header, a contiguous
prefix of the block. 2026-09-23 measured, as a genie counterfactual, that spreading 72 known bits
through rung 4's 96-bit block was worth 3.00 dB against 0.83 dB contiguous
(`known_bits_2026-09-23.md`). This asks the deployable question. What does spreading buy for the
tiers the receiver can really claim (`structural`, 22 bits; `session`, 30 bits;
`arq.known_frame.certain_known_bits`)? And what does it cost in false accepts?

The permutation is simulated at the edges, which is exactly what a wire change would do. The
transmitter sends ``sent[P]``, a fixed pseudo-random permutation of the frame block, and the
receiver claims the same bits at their permuted positions and un-permutes after the trellis. The
waveform, code and receiver are unchanged.

Legs:
* ``gain`` (`passband-sim`, `run_known_bits_rung16.py`'s station chain). Each trial sends the
  frame plain and permuted through identically seeded channel draws (the same fade, noise and
  offset), and decodes each under off / structural / session claims.
* ``risk`` (`sim`, code-level, `risk_deep`'s shape). Gaussian noise LLRs through the 96-bit k9_r13
  trellis under each claim, plain and permuted, counting CRC-valid frames.

Falsifier, written in the PRD before the run: the permuted session claim must gain >= 1.5 dB on
rung 4 over the plain session claim's crossing, with the permuted false-accept rate within 2x of
the plain claim's. Otherwise item 2 leaves the v5 bundle.

    python scripts/run_p7w_permuted_step0.py gain --trials 256 --jobs 4 out_gain.json
    python scripts/run_p7w_permuted_step0.py risk --trials 400000 --jobs 4 out_risk.json
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import argparse  # noqa: E402
import json  # noqa: E402
import sys  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(_REPO), str(_REPO / "scripts")]

import run_known_bits_rung16 as H  # noqa: E402
from arq.frame import Frame  # noqa: E402
from fec.known_bits import KnownBits  # noqa: E402

TIERS = ("off", "structural", "session")
ARMS = tuple(f"{t}_{p}" for p in ("plain", "perm") for t in TIERS)


def perm(k: int) -> np.ndarray:
    """The fixed permutation of the k-bit block (a wire constant, were it shipped)."""
    return np.random.default_rng(0x9E3779B9 + k).permutation(k)


def permute_claim(kb: KnownBits | None, P: np.ndarray) -> KnownBits | None:
    if kb is None:
        return None
    return KnownBits(mask=kb.mask[P], values=kb.values[P], llr=kb.llr[P])


def unpermute(bits_t: np.ndarray, P: np.ndarray) -> np.ndarray:
    out = np.empty_like(bits_t)
    out[P] = bits_t
    return out


def gain_trial(job):
    rung, snr, i = job
    link = H._link(rung)
    k = link.k
    P = perm(k)
    seed = 90_000 + 100_003 * rung + 1_009 * i + int(round(snr * 10))
    frame = H.make_frame(k, rung, np.random.default_rng(seed))
    sent = np.asarray(frame.to_bits(k), dtype=int)
    out = {}
    for pname, tx_bits in (("plain", sent), ("perm", sent[P])):
        rng = np.random.default_rng(seed + 7)          # the same channel draw for both
        soft = H.chain_soft(rung, link.transmit_burst([tx_bits]), snr, rng)
        for t in TIERS:
            kb = H.claim_for(t, k, frame, rung)
            if pname == "perm":
                kb = permute_claim(kb, P)
            bits, _ = link.ota.decode_soft(soft, known=kb)
            bits = np.asarray(bits, dtype=int)
            if pname == "perm":
                bits = unpermute(bits, P)
            out[f"{t}_{pname}"] = H.classify(bits, sent)
    return rung, snr, i, out


def risk_chunk(job):
    from fec.convolutional import ConvCode
    seed, n = job
    code = ConvCode.named("k9_r13")
    k = 96
    P = perm(k)
    claims = {}
    for t in TIERS:
        kb = H.claim_for(t, k, None, 16)
        claims[f"{t}_plain"] = kb
        claims[f"{t}_perm"] = permute_claim(kb, P)
    rng = np.random.default_rng(seed)
    counts = {a: 0 for a in ARMS}
    n_llr = code.encoded_len(k)
    for _ in range(n):
        llr = rng.standard_normal(n_llr)
        for a in ARMS:
            bits = np.asarray(code.decode_soft(llr, known=claims[a]), dtype=int)
            if a.endswith("_perm"):
                bits = unpermute(bits, P)
            counts[a] += int(isinstance(Frame.from_bits(bits), Frame))
    return counts


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("leg", choices=("gain", "risk"))
    ap.add_argument("out")
    ap.add_argument("--trials", type=int, default=256)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--rungs", default="4")
    a = ap.parse_args()
    if a.leg == "gain":
        rungs = [int(r) for r in a.rungs.split(",")]
        jobs = [(r, s, i) for r in rungs for s in H.GRIDS[r] for i in range(a.trials)]
        rows = list(H.run_pool(jobs, gain_trial, a.jobs))
        Path(a.out).write_text(json.dumps([[r, s, i, o] for r, s, i, o in rows]))
        for r in rungs:
            print(f"rung {r}: FER per arm, and FER <= 0.10 crossing")
            for arm in ARMS:
                fer = {s: np.mean([o[arm] != "exact" for rr, s2, _i, o in rows if rr == r and s2 == s])
                       for s in H.GRIDS[r]}
                false = sum(o[arm].startswith("false") for rr, _s, _i, o in rows if rr == r)
                print(f"  {arm:<16} " + " ".join(f"{s:+.0f}:{fer[s]:.3f}" for s in H.GRIDS[r])
                      + f"   crossing {H.crossing_db(fer):+.2f}   false accepts {false}")
    else:
        per = max(1, a.trials // (8 * a.jobs))
        jobs = [(41_000 + j, min(per, a.trials - s)) for j, s in enumerate(range(0, a.trials, per))]
        tot = {x: 0 for x in ARMS}
        for c in H.run_pool(jobs, risk_chunk, a.jobs):
            for x in ARMS:
                tot[x] += c[x]
        Path(a.out).write_text(json.dumps({"trials": a.trials, "crc_valid": tot}))
        print(f"{a.trials} Gaussian-LLR decodes per arm of the 96-bit block: CRC-valid counts")
        for x in ARMS:
            print(f"  {x:<16} {tot[x]}")


if __name__ == "__main__":
    main()
