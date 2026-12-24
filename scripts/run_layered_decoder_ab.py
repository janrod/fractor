#!/usr/bin/env python3
"""Layered (row-serial) normalized min-sum against the shipped flooding decoder (2026-10-11, `sim` /
`passband-sim`). Record: `docs/bench_results/layered_decoder_2026-10-12.md`. Not adopted, so the
decoder lives here as an instrument, not in `fec/` (CLAUDE.md: never keep superseded code runnable
in the product).

Legs:
    python scripts/run_layered_decoder_ab.py awgn            # code level, k=972 r1/2 (+ NR BG2)
    LAYERED=1 [LAYERED_ITERS=12] BLOCKS=256 SETS=twins,k972 \
        python scripts/run_layered_decoder_ab.py chain out.jsonl   # station chain, G1 harness cells
"""
import os
import sys
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[_v] = "1"
import json
from multiprocessing import Pool

import numpy as np

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [_REPO, os.path.join(_REPO, "scripts")]


class LayeredMinSum:
    """Normalized min-sum, layered: rows are grouped greedily into layers that share no variable
    and have equal degree (every QC base row is one), and each layer updates the posteriors in
    place before the next reads them -- half the iterations of flooding for the same FER on a QC
    code. Dense (checks x degree) blocks per layer: CPU parity with `fec.bp_decoder` in NumPy."""

    def __init__(self, H, max_iter=25, alpha=0.8):
        H = (np.asarray(H) & 1).astype(np.uint8)
        self.m, self.n = H.shape
        self.max_iter, self.alpha = int(max_iter), float(alpha)
        chk, var = np.nonzero(H)
        self.chk, self.var = chk.astype(np.intp), var.astype(np.intp)
        starts = np.searchsorted(chk, np.arange(self.m))
        deg = np.bincount(chk, minlength=self.m)
        layers, used = [], []
        for r in range(self.m):
            vs = set(var[starts[r]:starts[r] + deg[r]].tolist())
            for L, u in zip(layers, used):
                if deg[L[0]] == deg[r] and not (u & vs):
                    L.append(r); u |= vs; break
            else:
                layers.append([r]); used.append(set(vs))
        self.layers = []
        for L in layers:
            rows = np.array(sorted(L)); d = int(deg[rows[0]])
            E = starts[rows][:, None] + np.arange(d)[None, :]
            self.layers.append((E, var[E]))

    def decode(self, llr):
        from fec.bp_decoder import DecodeOutput
        llr = np.asarray(llr, float); post = llr.copy(); cv = np.zeros(self.chk.size)
        it, ok, bits = 0, False, (llr < 0).astype(np.uint8)
        for it in range(1, self.max_iter + 1):
            for E, V in self.layers:
                t = post[V] - cv[E]
                at = np.abs(t); r = np.arange(at.shape[0]); j = np.argmin(at, axis=1)
                m1 = at[r, j]; at[r, j] = np.inf
                m2 = at.min(axis=1); m2 = np.where(np.isinf(m2), 0.0, m2)
                s = np.where(t < 0, -1.0, 1.0)
                mag = np.broadcast_to(m1[:, None], t.shape).copy(); mag[r, j] = m2
                new = self.alpha * (np.prod(s, axis=1)[:, None] * s) * mag
                post[V] = t + new; cv[E] = new
            bits = (post < 0).astype(np.uint8)
            if not (np.bincount(self.chk[bits[self.var] == 1], minlength=self.m) & 1).any():
                ok = bool(np.all(np.isfinite(post))); break
        return DecodeOutput(bits=bits, llr=post, iterations=it, success=ok)


if os.environ.get("LAYERED") == "1":            # the chain leg's swap, in every pool worker
    import modem.turbo_qam as _tq

    class _Swap(LayeredMinSum):
        def __init__(self, H, max_iter=25, alpha=0.8, **_kw):
            super().__init__(H, int(os.environ.get("LAYERED_ITERS") or max_iter), alpha)
    _tq.BPDecoder = _Swap


def _awgn(args):
    code, ebn0, seed, n = args
    from fec.bp_decoder import BPDecoder
    from fec.nr_ldpc import make_nr_code
    from modem.turbo_qam import get_code
    if code == "shipped":
        H = get_code("1/2").H; tx = np.arange(H.shape[1])
    else:
        c = make_nr_code(972, 1944, graph=2); H, tx = c.H, c.tx_idx
    sig = np.sqrt(1 / (2 * 0.5 * 10 ** (ebn0 / 10))); rng = np.random.default_rng(seed)
    arms = {"flood25": BPDecoder(H, max_iter=25), "flood12": BPDecoder(H, max_iter=12),
            "layered25": LayeredMinSum(H, 25), "layered12": LayeredMinSum(H, 12)}
    err = dict.fromkeys(arms, 0)
    for _ in range(n):
        llr = np.zeros(H.shape[1]); llr[tx] = 2 * (1 + sig * rng.standard_normal(tx.size)) / sig ** 2
        for k, d in arms.items():
            o = d.decode(llr); err[k] += not (o.success and not o.bits.any())
    return code, ebn0, err, n


def main():
    leg = sys.argv[1]
    if leg == "awgn":
        jobs = [(c, e, 7000 + 100 * j + int(e * 8), 50) for c in ("shipped", "nr")
                for e in (1.25, 1.5, 1.75, 2.0) for j in range(8)]
        with Pool(int(os.environ.get("JOBS", "8"))) as P:
            rows = P.map(_awgn, jobs)
        agg = {}
        for c, e, err, n in rows:
            for k, v in err.items():
                a = agg.setdefault((c, e, k), [0, 0]); a[0] += v; a[1] += n
        for (c, e, k), (f, n) in sorted(agg.items()):
            print(f"{c:<8} Eb/N0 {e:4.2f} {k:<10} FER {f / n:.3f}")
        return
    import run_g1_chain_diversity as G
    sets = {"twins": [("r4_q7776", "good", s) for s in (3.0, 4.0, 5.0, 6.0, 7.0)]
            + [("r5_q7776", "moderate", s) for s in (8.0, 9.0, 10.0, 11.0, 12.0)],
            "k972": [("r8_ship", "moderate", s) for s in (-1.0, 0.0, 1.0, 2.0, 3.0)]
            + [("r7_ship", "moderate", s) for s in (3.0, 4.0, 5.0, 6.0)]
            + [("r6_ship", "moderate", s) for s in (7.0, 8.0, 9.0, 10.0)]}
    cells = [c for k in os.environ.get("SETS", "twins").split(",") for c in sets[k]]
    with Pool(int(os.environ.get("JOBS", "11")), maxtasksperchild=1) as pool, open(sys.argv[2], "w") as f:
        for res in pool.imap_unordered(G.cell, cells):
            res["layered"] = os.environ.get("LAYERED") == "1"
            res["iters"] = int(os.environ.get("LAYERED_ITERS") or 25)
            f.write(json.dumps(res) + "\n"); f.flush()


if __name__ == "__main__":
    main()
