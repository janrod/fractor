"""Fractionally-spaced (T/2) receive path for the QAM turbo link.

Wires :mod:`modem.turbo_eq_fs` into the real :class:`modem.turbo_qam.QAMTurboLink` frame: same
code, puncturing, interleaver, pilots, QAM soft-IC and decoder — only the equalizer front end
changes from symbol-spaced to T/2. The transmitter RRC-shapes to 2 samples/symbol; the channel
is applied at ``2·baud``; the receiver splits the stream into two symbol-spaced polyphase
branches and equalizes them jointly, so the demodulator is insensitive to where the channel's
delay falls on the symbol grid (see :mod:`modem.turbo_eq_fs` and docs/reference/comparison.md).

The functions take a ``QAMTurboLink`` and reuse its state, so this module adds a receive mode
without touching the symbol-spaced path. The symbol-spaced equalizer can be run on the *same*
2× waveform by taking its centre branch alone — that is the fair head-to-head (identical
physical channel, pulse shaping and noise; only the second polyphase phase differs).
"""

from __future__ import annotations


import numpy as np

from modem.channel_est import estimate_channel_ls
from modem.reference_bpsk import root_raised_cosine
from modem.turbo_eq_fs import equalize_time_varying_fs
from modem.turbo_qam import FALLBACK_NOISE_FRACTION
from modem.turbo_qam import QAMTurboLink, QAMTurboResult
import modem.decode_budget as decode_budget

SPS = 2          # samples per symbol on the oversampled path (T/2)
SPAN = 8         # RRC half-span in symbols
BETA = 0.35      # roll-off (matches the shipped waveform)


def transmit_2x(link: QAMTurboLink, message, beta: float = BETA):
    """``message`` -> (2×-oversampled RRC waveform, meta, filter group delay in samples)."""
    stream, meta = link.modulate(message)
    rrc = root_raised_cosine(SPS, SPAN, beta)
    up = np.zeros(stream.size * SPS, dtype=complex)
    up[::SPS] = stream
    waveform = np.convolve(up, rrc)
    return waveform, meta, SPAN * SPS


def to_branches(r2x, n_sym: int, filt_delay: int):
    """Two symbol-spaced polyphase phases from the 2× stream, both causal in x[n].

    The centre phase samples the symbol peak; the second is taken a half-symbol *earlier*
    (``-1`` sample) so it depends on x[n], x[n-1], ... rather than the future x[n+1], which a
    causal channel estimate could not represent (the alignment lesson from the proof).
    """
    base = filt_delay + SPS * np.arange(n_sym)
    return np.asarray(r2x)[base], np.asarray(r2x)[base - 1]


def _interp_channel_fs(link, y0, y1, meta, n, lead: int | None = None):
    """Per-branch LS channel snapshots at each pilot cluster, interpolated across the frame.

    ``lead`` is the per-frame tap lead the adaptive path hands in; ``None`` reads
    ``cfg.tap_lead`` (mirrors :meth:`QAMTurboLink._interp_channel`)."""
    cfg = link.cfg
    P = cfg.tap_lead if lead is None else int(lead)
    known, kval = meta["known"], meta["kval"]
    idx = np.where(known)[0]
    runs = np.split(idx, np.where(np.diff(idx) != 1)[0] + 1)
    need = link._min_run_for(cfg.n_taps)
    centres, s0, s1 = [], [], []
    for run in runs:
        if len(run) < need:
            continue
        h0 = estimate_channel_ls(y0[run], kval[run], cfg.n_taps, ridge=cfg.ridge,
                                 lead=P)
        h1 = estimate_channel_ls(y1[run], kval[run], cfg.n_taps, ridge=cfg.ridge,
                                 lead=P)
        if not (np.all(np.isfinite(h0)) and np.all(np.isfinite(h1))):
            continue
        centres.append(run.mean())
        s0.append(h0)
        s1.append(h1)
    if not s0:
        raise ValueError("no training run long enough for T/2 channel estimation")
    centres = np.array(centres)
    xs = np.arange(n)

    def interp(snaps):
        snaps = np.array(snaps)
        out = np.zeros((n, cfg.n_taps), dtype=complex)
        for l in range(cfg.n_taps):
            out[:, l] = (np.interp(xs, centres, snaps[:, l].real)
                         + 1j * np.interp(xs, centres, snaps[:, l].imag))
        return out

    return interp(s0), interp(s1)


#: Largest condition number of ``Aᴴ·A`` a block is solved through the normal equations at; the solution's
#: relative error is about ``cond(Aᴴ·A)·eps``, ≤ 2e-10 here. Worse-conditioned blocks take the SVD.
_DD_NORMAL_COND_MAX = 1e6


def _wls_blocks(A, Y):
    """Least squares ``min ‖A·g − Y‖`` for a stack of systems, the solution ``np.linalg.lstsq(…, rcond=None)`` gives.

    Replaces a Python loop of small ``lstsq`` calls (2026-11-06, WS-R algorithms first). A well-conditioned block
    (``cond(Aᴴ·A) < _DD_NORMAL_COND_MAX``, the decision-directed case: the columns are shifted soft symbols) is
    solved through its ``N × N`` normal equations, 15x cheaper than its SVD; any other block takes one stacked
    SVD with lstsq's own rank rule (a singular value at or below ``eps·max(M, N)`` times the largest counts as
    zero), which is lstsq's minimum-norm solution. ``A`` is ``(B, M, N)``, ``Y`` is ``(B, M, K)``; returns
    ``(B, N, K)``."""
    AH = np.conj(np.swapaxes(A, 1, 2))
    G = AH @ A
    lam = np.linalg.eigvalsh(G)
    well = lam[:, 0] > lam[:, -1] / _DD_NORMAL_COND_MAX
    out = np.empty((A.shape[0], A.shape[2], Y.shape[2]), dtype=complex)
    if np.any(well):
        out[well] = np.linalg.solve(G[well], AH[well] @ Y[well])
    if not np.all(well):
        bad = ~well
        U, sv, Vh = np.linalg.svd(A[bad], full_matrices=False)
        cut = np.finfo(float).eps * max(A.shape[1], A.shape[2]) * sv[:, :1]
        inv = np.where(sv > cut, 1.0 / np.where(sv > cut, sv, 1.0), 0.0)
        out[bad] = np.conj(np.swapaxes(Vh, 1, 2)) @ (inv[:, :, None] * (np.conj(np.swapaxes(U, 1, 2)) @ Y[bad]))
    return out


def _dd_channel_fs(link, y0, y1, xbar, n, lead: int | None = None, n_taps: int | None = None,
                   tap_threshold: float | None = None):
    """Decision-directed per-branch channel refinement (mirrors QAMTurboLink._dd_channel,
    including its widened long-delay span: ``n_taps`` given -> lags ``-lead … n_taps - 1``).

    Each ``dd_window``-symbol block fits both T/2 branches' taps by weighted least squares against the soft
    symbols, around the block centre; both branches share one system. Blocks with the same row count are
    solved together (:func:`_wls_blocks`); a block with fewer rows than taps keeps the previous block's fit."""
    cfg = link.cfg
    bwin = cfg.dd_window
    thr = cfg.dd_tap_threshold if tap_threshold is None else float(tap_threshold)
    # tap lead in symbols; 0 = the causal default, identical output. ``lead`` is the
    # per-frame value from the adaptive path, ``None`` the fixed config field.
    P = cfg.tap_lead if lead is None else int(lead)
    L = cfg.n_taps if n_taps is None else int(n_taps) + P
    h0 = np.zeros((n, L), dtype=complex)
    h1 = np.zeros((n, L), dtype=complex)
    lags = np.arange(-P, L - P)
    blocks = []                                        # (block start, lo, hi) of every block, in order
    for bs in range(0, n, bwin):
        centre = min(bs + bwin // 2, n - 1)
        blocks.append((bs, max(L, centre - bwin), min(n - P, centre + bwin)))
    fits = {}
    by_rows: dict[int, list] = {}
    for bs, lo, hi in blocks:
        if hi - lo >= L:
            by_rows.setdefault(hi - lo, []).append((bs, lo))
    for m, group in by_rows.items():
        rows = np.array([lo for _, lo in group])[:, None] + np.arange(m)[None, :]     # (B, m)
        A = xbar[rows[:, :, None] - lags[None, None, :]]                             # A[b, r, c] = x̄[row − lag]
        w = (np.abs(xbar[rows]) + 1e-3)[:, :, None]
        Y = np.stack([y0[rows], y1[rows]], axis=2) * w
        g = _wls_blocks(A * w, Y)                                                    # (B, L, 2)
        for (bs, _), gb in zip(group, g):
            fits[bs] = (gb[:, 0], gb[:, 1])
    for bs, lo, hi in blocks:
        end = min(bs + bwin, n)
        if bs not in fits:
            h0[bs:end] = h0[max(0, bs - 1)]
            h1[bs:end] = h1[max(0, bs - 1)]
            continue
        g0, g1 = fits[bs]
        if thr > 0.0:
            g0 = np.where(np.abs(g0) >= thr * np.max(np.abs(g0)), g0, 0.0)
            g1 = np.where(np.abs(g1) >= thr * np.max(np.abs(g1)), g1, 0.0)
        h0[bs:end] = g0[None, :]
        h1[bs:end] = g1[None, :]
    return h0, h1


def demodulate_fs(link: QAMTurboLink, y0, y1, meta, noise_var, true_message=None):
    """T/2 turbo equalize and decode (:func:`_demodulate_fs`), then, on a converged frame, attach its in-burst Es/N0
    from both branches, deferred (:func:`modem.turbo_qam.inburst_esn0_db`); decoding is unchanged."""
    res = _demodulate_fs(link, y0, y1, meta, noise_var, true_message=true_message)
    if getattr(res, "codeword", None) is not None and getattr(link, "inburst_snr", False):
        import functools  # noqa: PLC0415
        from .turbo_qam import inburst_esn0_db  # noqa: PLC0415
        res.inburst_fn = functools.partial(inburst_esn0_db, link, (y0, y1), res.codeword, meta)
    return res


def _demodulate_fs(link: QAMTurboLink, y0, y1, meta, noise_var, true_message=None):
    """Fractionally-spaced turbo equalize + decode — mirror of ``QAMTurboLink.demodulate``.

    Mirrors its adaptive-lead dispatch too: ``cfg.tap_lead_max > 0`` selects the lead per
    frame off the centre phase ``y0`` (:meth:`QAMTurboLink.select_tap_lead`), with the same
    shipped-first ``tap_lead_fallback`` shape and the same ``tap_lead_fallback_all`` list
    decode; ``0`` is the one fixed-lead pass and is byte-identical to the receiver before
    the switch existed."""
    cfg = link.cfg
    y0 = np.asarray(y0, dtype=complex)
    y1 = np.asarray(y1, dtype=complex)
    link._tap_lead_chosen = int(cfg.tap_lead)
    link._tap_lead_fallback_used = False
    if not cfg.tap_lead_max:
        return _demodulate_fs_at(link, y0, y1, meta, noise_var, true_message, cfg.tap_lead)
    if cfg.tap_lead_fallback_all:
        # The list-decoding fallback (gate 11), mirrored from ``QAMTurboLink.demodulate``:
        # shipped pass first, then every lead in turn on a failure, no selector.
        # ``link.lead_list`` as in ``QAMTurboLink.demodulate`` ("all" / "first" / "alt").
        mode = getattr(link, "lead_list", "all")
        # Lead memory (2026-10-19, `lead_memory_2026-10-19.md`): on a real rig path the shipped lead
        # failed 7 of 9 frames of one burst, each a full 8-iteration decode before lead 1 converged in 3,
        # so the burst decoded 3x slower than it needed to and the reply missed its window. A lead that
        # converged is tried FIRST on the next frame; the candidate set is unchanged (the same leads, in
        # a different order), so a frame that decodes today still decodes; a changed channel costs one
        # failed pass before the shipped order resumes.
        mem = getattr(link, "_lead_memory", None)
        # SP-1 (2026-10-19): the deferred `first` list (a rung not yet proven in this burst) tries the
        # remembered lead too, ahead of the shipped one, so a burst on a learned path is not left to fail
        # into the second sweep. The shipped lead still runs after it: `alt` sweeps only leads 1..max.
        if mode in ("all", "first") and mem is not None and 1 <= mem <= cfg.tap_lead_max and getattr(link, "lead_memory", True):
            resm = _demodulate_fs_at(link, y0, y1, meta, noise_var, true_message, mem)
            if resm.converged:
                link._tap_lead_chosen = mem
                link._tap_lead_fallback_used = True
                return resm
        res0 = None
        if mode != "alt":
            res0 = _demodulate_fs_at(link, y0, y1, meta, noise_var, true_message, cfg.tap_lead)
            if res0.converged or mode == "first":
                link._lead_memory = None if res0.converged else getattr(link, "_lead_memory", None)
                return res0
        res = res0
        for P in range(1, cfg.tap_lead_max + 1):
            if P == mem and mode in ("all", "first") and getattr(link, "lead_memory", True):
                continue                      # already tried first, above
            link._tap_lead_fallback_used = True
            res = _demodulate_fs_at(link, y0, y1, meta, noise_var, true_message, P)
            if res.converged:
                link._tap_lead_chosen = P
                link._lead_memory = P
                return res
        link._tap_lead_chosen = int(cfg.tap_lead)
        return res0 if res0 is not None else res
    P = link.select_tap_lead(y0, meta)
    if not cfg.tap_lead_fallback:
        return _demodulate_fs_at(link, y0, y1, meta, noise_var, true_message, P)
    res0 = _demodulate_fs_at(link, y0, y1, meta, noise_var, true_message, cfg.tap_lead)
    if res0.converged or P == cfg.tap_lead:
        link._tap_lead_chosen = int(cfg.tap_lead)
        return res0
    res1 = _demodulate_fs_at(link, y0, y1, meta, noise_var, true_message, P)
    link._tap_lead_fallback_used = True
    if res1.converged:
        return res1
    link._tap_lead_chosen = int(cfg.tap_lead)
    return res0


def _demodulate_fs_at(link: QAMTurboLink, y0, y1, meta, noise_var, true_message,
                      lead: int) -> QAMTurboResult:
    """One T/2 turbo pass at a fixed tap ``lead`` (the body ``demodulate_fs`` had before
    the adaptive switch, ``cfg.tap_lead`` replaced by the argument at its three sites)."""
    cfg = link.cfg
    P = int(lead)
    n = meta["n"]
    kval = meta["kval"]
    dpos = meta["data_pos"]
    known = meta["known"]
    nd = dpos.size
    if noise_var is None:
        # Last-resort fallback only — a hardwired 10 dB symbol-rate SNR, not an
        # estimator; see QAMTurboLink._estimate_noise for the measured error
        # across the ladder (−6.9 dB at SNR@4k 0, +14.2 dB at 24, rung 0).
        noise_var = float(np.mean(np.abs(y0) ** 2)) * FALLBACK_NOISE_FRACTION

    hser0, hser1 = _interp_channel_fs(link, y0, y1, meta, n, lead=P)
    P_eq = P   # the equalizer's lead; the long-delay DD span (`dd_pre_taps`) moves it
    la_bits = np.zeros(nd * link.b)
    res = QAMTurboResult(np.zeros(link.code.k, dtype=int), 0, False)

    for it in range(1, cfg.n_turbo + 1):
        if not decode_budget.spend(dpos.size):
            break   # SP-3: the window's budget is spent; this frame fails and is Chase-held
        xbar = np.array(kval, dtype=complex)
        xbar_d, v_d = link.cst.soft_symbol(la_bits)
        xbar[dpos] = xbar_d
        # Pilots and preamble are known, so their residual variance is exactly 0;
        # mirrors QAMTurboLink.demodulate.
        v = np.zeros(n)
        v[dpos] = v_d
        xhat, mu = equalize_time_varying_fs(
            [y0, y1], [hser0, hser1], noise_var,
            half_window=cfg.half_window, block=cfg.eq_block,
            xbar_in=xbar, v_in=v, return_estimate=True, tap_lead=P_eq)
        z = xhat[dpos] / mu[dpos]
        n0 = (1.0 - mu[dpos]) / mu[dpos]
        le_bits = link.cst.demap(z, n0, la_bits)
        la_dec_tx = link.il.deinterleave(le_bits)
        la_dec = la_dec_tx if link.punc is None else link.punc.depuncture(la_dec_tx)
        if it == 1:
            res.channel_llr = np.array(la_dec, dtype=float)
        out = link.dec.decode(la_dec)
        res.message_bits = np.asarray(link.code.message_bits(out.bits)).astype(int)
        res.codeword = np.asarray(out.bits, dtype=int) if out.success else None
        res.iterations = it
        res.converged = bool(out.success)
        if true_message is not None:
            res.ber_history.append(float(np.mean(res.message_bits != true_message)))
        if out.success:
            break
        ext_tx = link._to_tx(out.llr) - la_dec_tx
        la_bits = link.il.interleave(ext_tx)
        post = link.il.interleave(link._to_tx(out.llr))
        xbar_dd, _ = link.cst.soft_symbol(post)
        xbar_all = np.array(kval, dtype=complex)
        xbar_all[dpos] = xbar_dd
        if cfg.dd_n_taps is not None:
            P_eq = P + int(cfg.dd_pre_taps)
            hser0, hser1 = _dd_channel_fs(link, y0, y1, xbar_all, n, lead=P_eq,
                                          n_taps=cfg.dd_n_taps)
        else:
            hser0, hser1 = _dd_channel_fs(link, y0, y1, xbar_all, n, lead=P)
    return res
