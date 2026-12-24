#!/usr/bin/env python3
"""Golden vectors for the robust family's payload decoder, `fec.convolutional.ConvCode.decode_soft` (soft Viterbi
on a zero-terminated feed-forward code, with the a-priori known-bit claims the deployable passes; unchanged since
2026-09-26).

Recorded from real decodes on the shipped ladder (rungs 4, 7, 14 at a few SNRs, the station's default
`known_bits="crawl"` path), each with its code (K, generators), its channel LLRs and its known-bit claim (mask,
values, confidence with inf for a hard claim). Viterbi is comparisons and sums of ±LLR, so the decoded bits must match
exactly. Writes ``rust/vectors/conv/``.

    OMP_NUM_THREADS=1 ./.venv/bin/python rust/tools/dump_conv_vectors.py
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
OUT = REPO / "rust" / "vectors" / "conv"


def main() -> int:
    import fec.convolutional as cv
    from arq.link import AdaptiveLink
    from arq.frame import Frame, FrameType
    OUT.mkdir(parents=True, exist_ok=True)
    man = {"layout": "llr (f64 n); then if known: mask (u8 k), values (u8 k), conf (f64 k, inf = hard); "
                     "then the decoded bits (u8 k)", "cases": {}}
    rec, orig = [], cv.ConvCode.decode_soft

    def wrap(self, llr, known=None):
        out = orig(self, llr, known)
        rec.append((self.K, self.polys, np.asarray(llr, float).copy(), known, np.asarray(out).copy()))
        return out
    cv.ConvCode.decode_soft = wrap
    try:
        for rung, snrs in ((4, (-9.0, -12.0)), (7, (-8.0, -11.0)), (14, (-11.0, -14.0))):
            for snr in snrs:
                tx = AdaptiveLink()
                link = tx.link(rung)
                f = Frame(type=FrameType.DATA, rate_idx=rung, session_id=7, seq=3, burst_len=1, end_of_turn=True,
                          payload=bytes(range(max(0, (link.k - 96) // 8 if link.k > 96 else 1))))
                audio = link.transmit_burst([tx._frame_bits(f, link.k)])   # as v5 keys it: compact DATA on 96 bits
                rng = np.random.default_rng(int(1000 + rung * 10 - snr))
                sig = np.sqrt(np.mean(audio ** 2) / 10 ** (snr / 10) * (link.fs / 2 / 4000))
                y = np.concatenate([np.zeros(int(link.fs)), audio, np.zeros(int(link.fs))])
                rx = AdaptiveLink(known_bits="crawl")
                rx.expected_session_id = 7
                n_before = len(rec)
                rx._decode_at(rung, y + sig * rng.standard_normal(y.size), 1)
                for j, (K, polys, llr, known, out) in enumerate(rec[n_before:n_before + 3]):
                    key = f"r{rung}_{int(-snr)}dB_{j}"
                    with open(OUT / f"{key}.bin", "wb") as fh:
                        fh.write(llr.astype("<f8").tobytes())
                        has_known = known is not None and not known.is_empty()
                        if has_known:
                            fh.write(np.asarray(known.mask, np.uint8).tobytes())
                            fh.write(np.asarray(known.values, np.uint8).tobytes())
                            fh.write(np.asarray(known.llr, "<f8").tobytes())
                        fh.write(out.astype(np.uint8).tobytes())
                    man["cases"][key] = {"K": int(K), "polys": [int(p) for p in polys], "n_llr": int(llr.size),
                                         "k": int(out.size), "has_known": bool(has_known),
                                         "n_hard": int(np.sum(np.isinf(known.llr))) if has_known else 0}
                    print(key, man["cases"][key])
        # Derived: the first rung-7 input with mixed claims (10% soft at confidence 3, 5% hard), so the soft-prior
        # path the shipped crawl claim never takes is covered too.
        from fec.known_bits import KnownBits
        K, polys, llr, _known, _out = next(r for r in rec if r[2].size == 2940)
        code = cv.ConvCode(K, polys)
        k = llr.size // code.n - code.m
        prng = np.random.default_rng(77)
        pos = prng.choice(k, int(0.15 * k), replace=False)
        vals = prng.integers(0, 2, pos.size)
        conf = np.where(np.arange(pos.size) < int(0.05 * k), np.inf, 3.0)
        known = KnownBits.from_positions(k, pos, vals, conf)
        out = orig(code, llr, known)
        key = "derived_soft_and_hard"
        with open(OUT / f"{key}.bin", "wb") as fh:
            fh.write(llr.astype("<f8").tobytes())
            fh.write(np.asarray(known.mask, np.uint8).tobytes()); fh.write(np.asarray(known.values, np.uint8).tobytes())
            fh.write(np.asarray(known.llr, "<f8").tobytes()); fh.write(np.asarray(out).astype(np.uint8).tobytes())
        man["cases"][key] = {"K": int(K), "polys": [int(p) for p in polys], "n_llr": int(llr.size), "k": int(k),
                             "has_known": True, "n_hard": int(np.sum(np.isinf(known.llr)))}
        print(key, man["cases"][key])
    finally:
        cv.ConvCode.decode_soft = orig
    (OUT / "manifest.json").write_text(json.dumps(man, indent=1) + "\n")
    print("wrote", OUT, len(man["cases"]), "cases")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
