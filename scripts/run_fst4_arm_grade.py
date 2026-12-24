#!/usr/bin/env python3
"""Record `docs/bench_results/fst4_arm_grade_2026-10-12.md`. FST4-grade receiver for the sync-embedded arm: multi-symbol non-coherent detection (nsym 1, 2, 3
over continuous-phase GFSK with absolute-time references) + BP + OSD order 2, every candidate
validated by 23 check bits derived from the 77 information bits (FST4 carries a 24-bit CRC)."""
import os, sys, math, itertools
_R = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [_R, os.path.join(_R, 'scripts')]
import numpy as np
from scipy.special import logsumexp
import run_fst4_arm as F

NINFO, NCHK = 77, 23


def check_bits(info: np.ndarray) -> np.ndarray:
    """23 check bits of the 77 information bits: a fixed random GF(2) matrix (CRC stand-in)."""
    M = np.random.default_rng(0xC4C).integers(0, 2, (NCHK, NINFO))
    return (M @ info) & 1


def make_message(seed: int) -> np.ndarray:
    info = np.random.default_rng(7000 + seed).integers(0, 2, NINFO)
    return np.concatenate([info, check_bits(info)])


def valid(msg: np.ndarray) -> bool:
    return bool(np.array_equal(check_bits(msg[:NINFO]), msg[NINFO:NINFO + NCHK]))


# --- OSD -----------------------------------------------------------------------------------
_OSD = None


def _osd_setup():
    global _OSD
    if _OSD is None:
        c = F.code()
        _OSD = (c, np.asarray(c.G, dtype=np.uint8))
    return _OSD


def osd(llr: np.ndarray, order: int = 2):
    """Ordered-statistics decoding: best-correlated codeword over the most reliable basis with up
    to ``order`` flips, keeping only candidates whose check bits validate. -> message | None."""
    c, G = _osd_setup()
    k, n = G.shape
    perm = np.argsort(-np.abs(llr))
    Gp = G[:, perm].copy()
    piv_cols = []
    row = 0
    for col in range(n):
        if row == k:
            break
        r = np.nonzero(Gp[row:, col])[0]
        if r.size == 0:
            continue
        r = row + r[0]
        Gp[[row, r]] = Gp[[r, row]]
        others = np.nonzero(Gp[:, col])[0]
        others = others[others != row]
        Gp[others] ^= Gp[row]
        piv_cols.append(col); row += 1
    piv = np.array(piv_cols)
    lp = llr[perm]
    u0 = (lp[piv] < 0).astype(np.uint8)                 # hard decisions on the MRB
    c0 = (u0 @ Gp) & 1
    s = lp * (1 - 2 * c0.astype(float))                 # per-position agreement
    base = s.sum()
    a = (Gp * s[None, :]).sum(axis=1)                   # flipping row j changes the metric by -2 a_j
    cands = [(base, ())]
    cands += [(base - 2 * a[j], (j,)) for j in range(k)]
    if order >= 2:
        B = (Gp * s[None, :]) @ Gp.T.astype(float)
        idx = np.argsort(-(base - 2 * a))[:40]            # pairs among the 40 best single flips
        for i, j in itertools.combinations(idx, 2):
            cands.append((base - 2 * (a[i] + a[j] - 2 * B[i, j]), (i, j)))
    cands.sort(key=lambda t: -t[0])
    inv = np.argsort(perm)
    for _m, flips in cands[:400]:
        cw_p = c0.copy()
        for j in flips:
            cw_p ^= Gp[j]
        cw = cw_p[inv]
        msg = np.asarray(c.message_bits(cw)).astype(int)
        if valid(msg):
            return msg
    return None


# --- multi-symbol detection ----------------------------------------------------------------
def complex_corr(z, start, f, T, pos):
    sps = int(round(T * F.FS)); baud = 1.0 / T
    pos = np.asarray(pos)
    seg = z[start + sps * pos[:, None] + np.arange(sps)[None, :]]
    t_abs = (sps * pos[:, None] + np.arange(sps)[None, :]) / F.FS          # absolute time in the frame
    out = np.empty((pos.size, 4), complex)
    for m in range(4):
        out[:, m] = (seg * np.exp(-2j * np.pi * (f + m * baud) * t_abs)).sum(axis=1)
    return out


def llr_nsym(C: np.ndarray, nsym: int, N0: float, scale: float) -> np.ndarray:
    """Bit LLRs from joint detection of runs of ``nsym`` data symbols (within each 30-symbol run)."""
    nd = C.shape[0]
    llr = np.zeros(2 * nd)
    hyp = np.array(list(itertools.product(range(4), repeat=nsym)))                 # (4^n, n)
    gray_val = np.array([F.GRAY.index(t) for t in range(4)])                       # tone -> 2-bit value
    for g0 in range(0, nd, nsym):
        idx = np.arange(g0, min(g0 + nsym, nd))
        h = hyp[:, :idx.size] if idx.size < nsym else hyp
        h = np.unique(h, axis=0)
        s = np.abs(sum(C[idx[i], h[:, i]] for i in range(idx.size))) ** 2 / (idx.size * N0) * scale
        for i, kk in enumerate(idx):
            v = gray_val[h[:, i]]
            for b in (0, 1):
                bit = (v >> (1 - b)) & 1
                llr[2 * kk + b] = logsumexp(s[bit == 0]) - logsumexp(s[bit == 1])
    return llr


def receive(y, T, scale=1.0, nsyms=(1, 2, 3), use_osd=True):
    """FST4-grade decode: acquisition as `run_fst4_arm.receive`, then for each nsym BP then OSD."""
    from fec.bp_decoder import BPDecoder
    sps = int(round(T * F.FS)); hop = max(1, sps // 4); nfft = 4 * sps; baud = 1.0 / T
    n = np.arange(y.size) / F.FS
    z = y * np.exp(-2j * np.pi * (F.CARRIER_HZ - 12.0) * n)
    frames = (z.size - sps) // hop + 1
    idxm = np.arange(sps)[None, :] + hop * np.arange(frames)[:, None]
    P = np.abs(np.fft.fft(z[idxm], n=nfft, axis=1)) ** 2
    bin_hz = F.FS / nfft
    fbins = np.arange(int(round(-8.0 / bin_hz)), int(round(32.0 / bin_hz)) + 1) % nfft
    t_max = frames - 4 * (F.NN - 1) - 1
    if t_max < 1:
        return None
    best = (-np.inf, 0, 0)
    for t0 in range(0, t_max):
        S = P[t0 + 4 * F.SYNC_POS]
        num = S[np.arange(F.NS)[:, None], (fbins[None, :] + F.SYNC_TONES[:, None] * 4) % nfft].sum(axis=0)
        den = sum(S[:, (fbins + m * 4) % nfft] for m in range(4)).sum(axis=0) + 1e-30
        met = num / den; j = int(np.argmax(met))
        if met[j] > best[0]:
            best = (float(met[j]), t0, int(fbins[j]))
    _m, t0, fb = best
    f0 = (fb if fb < nfft // 2 else fb - nfft) * bin_hz
    best_f = (-np.inf, t0 * hop, f0)
    for dt in range(-hop, hop + 1, max(1, sps // 32)):
        st = t0 * hop + dt
        if st < 0 or st + F.NN * sps > z.size:
            continue
        for df in np.arange(-bin_hz, bin_hz + 1e-9, baud / 32):
            e = np.abs(complex_corr(z, st, f0 + df, T, F.SYNC_POS)) ** 2
            met = e[np.arange(F.NS), F.SYNC_TONES].sum() / (e.sum() + 1e-30)
            if met > best_f[0]:
                best_f = (met, st, f0 + df)
    _m, st, f = best_f
    C = complex_corr(z, st, f, T, F.DATA_POS)                          # (120, 4) complex
    N0 = float(np.median(np.abs(C) ** 2)) / math.log(2.0) + 1e-30
    c = F.code()
    dec = BPDecoder(c.H, max_iter=100, method="sumproduct")
    for ns in nsyms:
        llr = np.clip(llr_nsym(C, ns, N0, scale), -50, 50)
        out = dec.decode(llr)
        if out.success:
            msg = np.asarray(c.message_bits(out.bits)).astype(int)
            if valid(msg):
                return msg
        if use_osd:
            msg = osd(np.asarray(out.llr if out.llr is not None else llr), 2)
            if msg is None:
                msg = osd(llr, 2)
            if msg is not None:
                return msg
    return None


def trial(job):
    arm, chan, snr, seed, scale = job
    from channel_sim.awgn import add_snr4k_noise, tx_power
    T = F.ARMS[arm]; c = F.code()
    msg = make_message(seed)
    x = F.modulate(F.tones_for(c.encode(msg)), T)
    p = tx_power(x)
    win = np.concatenate([np.zeros(int(F.LEAD_S * F.FS)), x, np.zeros(int(F.TAIL_S * F.FS))])
    if chan == "awgn":
        y, _ = add_snr4k_noise(win, p, float(snr), F.FS, rng=np.random.default_rng(100 + seed))
    else:
        from run_per_rung_preamble import _channel
        y = _channel(float(snr), 100 + seed, F.FS)(win)
    got = receive(np.asarray(y, float), T, scale)
    return arm, chan, float(snr), int(seed), float(scale), int(got is not None and np.array_equal(got, msg))


def _job(a):
    return trial(a)


if __name__ == "__main__":
    # The 2026-10-12 leg: FST4-60, AWGN 50% decode and `moderate` FER <= 0.10, 32 seeds per point.
    import json
    from multiprocessing import Pool
    jobs = [("fst4-60", "awgn", s, sd, 1.0) for s in (-26.0, -26.5, -27.0, -27.5, -28.0) for sd in range(32)]
    jobs += [("fst4-60", "moderate", s, sd, 1.0) for s in (-25.0, -24.0, -23.0, -22.0, -21.0, -20.0)
             for sd in range(32)]
    with Pool(int(os.environ.get("JOBS", "11"))) as P:
        r = P.map(_job, jobs, chunksize=1)
    json.dump(r, open(sys.argv[1], "w"))
    for ch, lvl in (("awgn", 0.5), ("moderate", 0.10)):
        pts = sorted({x[2] for x in r if x[1] == ch})
        fer = [(s, 1 - sum(x[5] for x in r if x[1] == ch and x[2] == s) / 32) for s in pts]
        print(ch, " ".join(f"{s:+.1f}:{f:.2f}" for s, f in fer), "crossing", F.crossing(fer, lvl))
