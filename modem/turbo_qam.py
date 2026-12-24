"""Higher-order coherent turbo modem — the throughput ladder above BPSK.

The BPSK :class:`~modem.turbo_link.TurboLink` is the mid-rate / robust coherent mode;
its floor-mode features (direct-sequence spreading, beachhead bootstrap, BEM/Kalman
trackers) exist for the deep-SNR *fast-fading* edge. The *speed* end of the ladder is a
different regime — high SNR, good/slow channels, where CSI is easy — so this is a
clean, focused link for it: the same validated MMSE soft-IC turbo equalizer
(:func:`~modem.turbo_eq.equalize_time_varying`) and the same LDPC, driving **QPSK /
8-PSK / 16-QAM** (2 / 3 / 4 bits per symbol, :mod:`modem.constellation`) to reach
PACTOR-4-class throughput where the channel allows it.

Chain (per :mod:`modem.turbo_link`, minus the floor-mode machinery):

    TX: message -> LDPC encode -> interleave (bits) -> group b bits -> map to complex
        symbols -> frame [preamble | (pilot | data-block)×… | pilot].
    RX turbo loop: pilot-LS channel + interpolation -> per iteration:
        equalize (soft-IC) -> equalized symbol estimate x̂, gain μ ->
        z = x̂/μ ≈ x + CN(0,(1−μ)/μ) -> constellation soft-demap -> bit LLRs ->
        deinterleave -> LDPC decode -> re-interleave extrinsic -> constellation
        soft symbols x̄ -> decision-directed channel re-estimate -> a priori for the
        next equalizer pass.

Pilots and preamble are BPSK ±1 PN (known symbols — good channel references regardless
of the data alphabet). The bit↔symbol bookkeeping is: interleave the coded *bits*, then
group each ``b`` consecutive interleaved bits into one data symbol; the demapper returns
those ``b`` bit LLRs in the same order, so a plain deinterleave restores coded-bit order.
"""

from __future__ import annotations

from dataclasses import dataclass

import functools

import numpy as np

from fec.wire_rng import wire_rng  # W-v5 B1: wire constants from frozen tables
import modem.decode_budget as decode_budget

from fec.bp_decoder import BPDecoder
from fec.interleaver import Interleaver
from fec.ldpc import LDPCCode
from fec.nr_ldpc import make_nr_code
from fec.puncturer import Puncturer
from fec.qc_ldpc import make_qc_ldpc

from .channel_est import estimate_channel_ls
from .constellation import get as get_constellation
from .turbo_eq import equalize_time_varying

__all__ = ["QAMTurboConfig", "QAMTurboLink", "QAMTurboResult", "build_qam_link"]


# Constructing a high-rate QC-LDPC is a few seconds of shift-search, so cache by rate.
_CODE_CACHE: dict[str, LDPCCode] = {}


def get_code(code_rate: str) -> LDPCCode:
    """The LDPC code for a rung's rate: 802.11n rate-1/2, else a purpose-built QC-LDPC.

    Higher rates come from :func:`fec.qc_ldpc.make_qc_ldpc` (a real high-rate code, not a
    punctured one — the SNR-efficient path to the speed ceiling, docs/archive/floor_mode_rethink.md).
    """
    if code_rate not in _CODE_CACHE:
        if code_rate in ("1/2", "12"):
            _CODE_CACHE[code_rate] = LDPCCode.from_802_11n("1/2")
        elif code_rate.startswith("nr-"):
            # 5G NR, "nr-<rate>[@k]" (k defaults to 972), rate-matched to k/rate transmitted
            # bits on the base graph TS 38.212 §7.2.2 picks (`fec.nr_ldpc`): rung 10's "nr-1/4"
            # at k = 972 is base graph 2, as it was built (BACKLOG P-mid).
            rate, _, k = code_rate[3:].partition("@")
            k = int(k) if k else 972
            num, den = (int(x) for x in rate.split("/"))
            _CODE_CACHE[code_rate] = make_nr_code(k, k * den // num)
        elif "@z" in code_rate:
            # "<rate>@z<lift>": the same QC construction at a longer lift (n = 24·z), BACKLOG N4's
            # longer codewords (`g1_chain_diversity_2026-10-10.md`; z = 324 is the 4x code).
            rate, _, z = code_rate.partition("@z")
            _CODE_CACHE[code_rate] = make_qc_ldpc(rate, z=int(z), seed=7)
        else:
            _CODE_CACHE[code_rate] = make_qc_ldpc(code_rate, seed=7)
    return _CODE_CACHE[code_rate]


def build_qam_link(config: "QAMTurboConfig", interleaver_seed: int = 1,
                   decoder_iters: int = 25, decoder_alpha: float = 0.8) -> "QAMTurboLink":
    """Build a :class:`QAMTurboLink` for ``config``, constructing the code from its rate.

    Convenience builder for the higher-order/high-rate ceiling rungs: it resolves
    ``config.code_rate`` to an LDPC code (cached), sizes the interleaver and decoder to
    it, and returns the ready link — so callers need not wire the FEC by hand.
    """
    code = get_code(config.code_rate)
    il = Interleaver(config.n_kept if config.n_kept else code.n, seed=interleaver_seed)
    dec = BPDecoder(code.H, max_iter=decoder_iters, alpha=decoder_alpha)
    return QAMTurboLink(code, il, dec, config)


# Fraction of the received mean power assumed to be noise when no caller supplies a
# noise variance — a hardwired 10 dB symbol-rate SNR, not a measurement. See
# ``QAMTurboLink._estimate_noise`` for how wrong it is across the ladder.
FALLBACK_NOISE_FRACTION = 0.1


@dataclass
class QAMTurboConfig:
    constellation: str = "qpsk"
    n_taps: int = 3
    pilot_len: int = 12
    data_block: int = 48
    preamble_len: int = 200
    pn_seed: int = 0xC0DE
    ridge: float = 1e-3
    n_turbo: int = 6
    half_window: int = 12
    eq_block: int = 16
    # dd_window is the *half*-window (in symbols) of the decision-directed soft-LS
    # integration, exactly as in TurboLinkConfig — the estimator spans 2*dd_window+1.
    dd_window: int = 64
    dd_tap_threshold: float = 0.0
    # R-eq prototype (top goal 3, 2026-10-10; default None = today): the span, in taps, of the
    # decision-directed re-estimate and of every equalizer pass after the first. Training is
    # limited to ``n_taps`` because least squares needs pilot runs of 2L - 1 symbols (20 / 12
    # today, so L <= 6 at 2000 Bd = 3.0 ms), but the DD fit integrates 2*dd_window + 1 data
    # symbols and can carry a 4-6 ms echo. Two equal paths 2.8-6 ms apart floor rungs v4-4/3 at
    # FER 0.17-0.26 even at +30 dB (`coherent_dispersion_sweep_2026-10-09.md`).
    dd_n_taps: int | None = None
    # ... and this many PRECURSOR lags on top (R-eq step 3): the timing anchors on the strongest
    # path, so an equal or weaker earlier path arrives up to ~12 symbols ahead (6 ms). The DD
    # passes fit lags ``-(P + dd_pre_taps) … dd_n_taps - 1`` and equalize with that lead.
    # Re-anchoring on the first arrival instead made the first pass equalize the weaker path and
    # failed 19 of 22 such frames at 6 ms (`prd_req_long_delay_2026-10-10.md`).
    dd_pre_taps: int = 0
    # Rate-compatible puncturing (the "higher code rate" speed lever). When set,
    # only ``n_kept`` of the ``code.n`` coded bits are transmitted (parity punctured,
    # systematic bits always kept), for an effective rate ``code.k / n_kept``. None =
    # the full rate-1/2 mother code.
    n_kept: int | None = None
    punct_seed: int = 0x5EED
    # LDPC code rate for the FEC: "1/2" (802.11n) or a higher rate ("2/3", "3/4", ...)
    # built as a purpose-built QC-LDPC (fec.qc_ldpc). Used by build_qam_link; a link
    # constructed directly with an explicit code ignores this. Higher rate = the SNR-
    # efficient path to the speed ceiling (16-QAM r=3/4 beats 64-QAM r=1/2).
    code_rate: str = "1/2"
    # Tap LEAD of the channel estimate, in symbols. The estimator fits lags
    # ``−tap_lead … n_taps−1−tap_lead`` instead of ``0 … n_taps−1``, so it can hold energy
    # arriving BEFORE the frame anchor. RECEIVER-ONLY and default 0 (= the strictly causal
    # fit every published result was measured with, bit-identical output), the same shape as
    # ``n_taps``.
    #
    # Why it exists: every CCIR profile in ``channel_sim`` is two equal-power taps, so
    # ``OTALink._fine_timing``'s PN-correlation argmax lands on the SECOND path about half
    # the time and anchors the frame late — measured at exactly the delay spread (1.00
    # symbol at 0.5 ms, 2.00 at 1 ms, 4.00 at 2 ms, 2000 Bd). A causal fit turns that into
    # interference it cannot represent at any ``n_taps``, and the decoder's tolerance is
    # correspondingly one-sided: −4…−1 symbols is 32/32 at every rung, +1 symbol is 0/32
    # (``docs/bench_results/timing_under_fading_2026-09-22.md``). A centre-referenced span is
    # the settled answer in this modem family (MIL-STD-188-110, STANAG 4285) — the baseline,
    # not an invention. It SPENDS span: a lead of P leaves n_taps−P taps for post-cursor
    # energy, which a real 8.8 ms delay spread wants.
    # ``docs/reference/prd_tap_alignment_2026-09-22.md`` §2 option A; moving this default is
    # a separate owner gate and has NOT been taken.
    tap_lead: int = 0
    # ADAPTIVE tap lead: choose the lead PER FRAME from the frame's own training symbols
    # instead of fixing it. ``0`` (the default) is off and the receiver is byte-identical to
    # the fixed-``tap_lead`` path above; ``P_max > 0`` makes :meth:`QAMTurboLink.select_tap_lead`
    # fit a WIDER window (lags ``−P_max … n_taps−1``) to every training run long enough to
    # determine it, and pick the lead ``P ∈ [0, P_max]`` whose ``n_taps``-wide sub-window
    # captures the most channel energy — the smallest such ``P`` within ``tap_lead_tol`` of
    # the maximum, so a clean single-path channel stays at ``P = 0`` (the shipped fit) and a
    # lead is only spent where the training symbols show energy BEFORE the anchor.
    #
    # Why per frame and not a default: a FIXED lead of 2 takes rung 3's `ccir_moderate`
    # floor 0.219 → 0.047 and is WORSE than none on `ccir_poor` (0.516 vs 0.281), because
    # `poor`'s echo is 4 symbols and a lead of 2 at 6 taps leaves it outside the span in
    # either anchoring (`docs/bench_results/tap_lead_column_2026-09-23.md`). The energy
    # rule resolves that from the frame's own preamble: anchored late it picks 4, anchored
    # early it picks 0. This is the reference-tap placement every MIL-STD-188-110 /
    # STANAG 4285 receiver does off its probe-derived channel estimate (the baseline);
    # the improvement is only that this waveform's preamble is long enough to fit the wide
    # window per frame. RECEIVER-ONLY, the same shape as ``tap_lead``; mutually exclusive
    # with a fixed ``tap_lead > 0``. Measured in
    # ``docs/bench_results/adaptive_alignment_2026-09-27.md``; the default is an owner gate.
    tap_lead_max: int = 0
    # With the adaptive lead on: decode at the shipped ``P = 0`` FIRST and try the selected
    # lead only when that fails to converge. Strictly no worse than shipped on any frame
    # (a frame shipped decodes is returned unchanged, bit for bit) at the cost of a second
    # turbo pass on the frames that fail — the "decode under two hypotheses, keep the one
    # the decoder accepts" shape FT8's sync-candidate list decoder uses. Costs receive CPU
    # only on failing frames; ``False`` decodes once at the selected lead.
    tap_lead_fallback: bool = False
    # LIST-DECODE over the alignment hypotheses (owner gate 11, 2026-09-28, the `fbAll` half
    # of `opt3`; `docs/bench_results/rung8_flutter_floor_2026-09-28.md`). With
    # ``tap_lead_fallback`` the second pass ran only at the lead the selector named, and
    # only when it named one ≥ 1 — but the selector's 60 ms LS fit reads no pre-cursor on
    # 4–9 frames per 256 on a 10 Hz `flutter` channel whose coherence time is 37 ms, returns
    # 0, and the fallback is never spent on exactly the late-anchored frames it exists for.
    # ``True`` makes a failed ``P = 0`` pass try EVERY lead ``1 … tap_lead_max`` in order
    # and keep the first the decoder accepts — FT8's sync-candidate list decoding — without
    # consulting the selector at all (it can only ever narrow the list). Strictly no worse
    # than the selected-lead fallback on any frame that shipped decodes (returned unchanged,
    # bit for bit), and on a double failure the ``P = 0`` result comes back so a Chase
    # combiner accumulates the same channel LLRs. Measured: rung 3 `flutter` 0.064 → 0.042
    # (28 won / 0 lost), 90/0 at the fading knees of rungs 0–3, 0/0 on AWGN, 1.00× median
    # receive CPU (the extra passes run only on frames that were failing). Needs
    # ``tap_lead_fallback``; ``False`` is the 2026-09-27 receiver.
    tap_lead_fallback_all: bool = False
    # Relative tolerance of the energy-capture rule: a smaller lead is preferred whenever
    # its captured energy is within this fraction of the best window's. Two things pull on
    # it. Noise in the wide-window estimate (per-tap ~0.1–0.7% of the main tap on a 60–120-
    # symbol fit down to the coherent rungs' floors) argues for a value above it, or a flat
    # channel spends span on nothing; a WEAK first path argues for a value below it, since a
    # pre-cursor at −17 dB that the causal fit cannot model is still fatal to 16-QAM r3/4.
    # Measured (`adaptive_alignment_2026-09-27.md` F5, fresh seed, 2304 paired frames): 0.05
    # → 0.02 is 30/0 against the 0.05 arm and never loses on any cell, 0.01 is 40/1; the
    # only cost is noise-triggered leads at rung 3's −2 dB AWGN cell (23/96 at 0.02, 38/96
    # at 0.01) that were measured free at 6 taps. 0.02 is the default on that evidence; the
    # main sweep in that document was run at 0.05 and is a lower bound for it.
    tap_lead_tol: float = 0.02

    def __post_init__(self):
        if not 0 <= self.tap_lead < self.n_taps:
            raise ValueError(
                f"tap_lead {self.tap_lead} outside [0, n_taps={self.n_taps}): a lead of P "
                f"spends P of the span, so it cannot reach or exceed the tap count")
        if not 0 <= self.tap_lead_max < self.n_taps:
            raise ValueError(
                f"tap_lead_max {self.tap_lead_max} outside [0, n_taps={self.n_taps}): the "
                f"largest selectable lead spends that much span, so it cannot reach or "
                f"exceed the tap count")
        if self.tap_lead_max and self.tap_lead:
            raise ValueError(
                f"tap_lead={self.tap_lead} and tap_lead_max={self.tap_lead_max} are mutually "
                f"exclusive: the adaptive rule chooses the lead per frame, so a fixed lead "
                f"underneath it would be silently overridden")
        if self.tap_lead_fallback and not self.tap_lead_max:
            raise ValueError(
                "tap_lead_fallback needs tap_lead_max > 0: there is no selected lead to fall "
                "back to")
        if self.tap_lead_fallback_all and not self.tap_lead_fallback:
            raise ValueError(
                "tap_lead_fallback_all needs tap_lead_fallback: it is the list-decoding form "
                "of the shipped-first fallback, not a third dispatch")
        if self.dd_n_taps is not None and self.dd_n_taps < self.n_taps:
            raise ValueError(f"dd_n_taps {self.dd_n_taps} < n_taps {self.n_taps}: the "
                             f"decision-directed span only ever widens the trained one")
        if not 0.0 < self.tap_lead_tol < 1.0:
            raise ValueError(f"tap_lead_tol {self.tap_lead_tol} outside (0, 1)")


@dataclass
class QAMTurboResult:
    message_bits: np.ndarray
    iterations: int
    converged: bool
    ber_history: list = None
    # Full-length channel LLRs from the FIRST turbo iteration — the pure channel
    # observation, before any decoder feedback has been mixed in. This is the quantity
    # that may be combined across retransmissions of the same codeword (fec.harq): adding
    # *posterior* LLRs would double-count the code constraints, so the first iteration is
    # the only correct place to take them from. ``None`` until demodulate() has run.
    channel_llr: np.ndarray = None
    # The decoded codeword when the decoder converged (else None), and the frame's data-aided Es/N0 measured from it
    # (:func:`inburst_esn0_db`, prd_coherent_inburst_snr_2026-11-23.md): the stream the codeword re-maps to refitted to
    # the received samples by the link's own per-block LS, the residual as noise. NaN until a converged demodulate().
    codeword: np.ndarray = None
    esn0_inburst_db: float = float("nan")
    # The measurement deferred: a zero-argument callable returning :func:`inburst_esn0_db` for this frame, set on a
    # converged frame; evaluated only for the frame a window reports (``arq.phy.RungRx.inburst_snr4k``), since eager
    # cost 1.6-4.6% of the T/2 coherent receive per frame on rungs 3/12/15 (falsifier 5's bar is 2%) and a window
    # reports one frame's value however many it decoded.
    inburst_fn: object = None

    def __post_init__(self):
        if self.ber_history is None:
            self.ber_history = []


#: Lags fitted before the link's first tap and after its last, for the in-burst noise estimate: acquisition can lock
#: to a later, stronger path, leaving the earlier one as a precursor, and a fit that misses a path counts it as noise
#: (the prototype's first sweep read 1-20 dB low on every fading cell with the link's own lag window;
#: `inburst_snr_proto_2026-11-23.md`).
INBURST_FIT_PRE = 4
INBURST_FIT_POST = 4
#: The order of each tap's time variation across its block window in the in-burst noise fit: 0 holds the channel
#: constant (the decoder's own fit, which read 1-20 dB low on fading), 1 a value plus a slope (S2 refit; its tails fired
#: S6 on `poor`, p90 1.09-1.31 dB), 2 adds a curvature (prd_coherent_inburst_snr_2026-11-23.md section 4.3).
INBURST_FIT_ORDER = 1


def _inburst_fit(y: np.ndarray, stream: np.ndarray, n: int, P: int, L: int, bwin: int) -> tuple[float, float] | None:
    """``(signal power, noise power)`` of one received branch against the transmitted ``stream``, by a first-order
    basis-expansion block fit (prd_coherent_inburst_snr_2026-11-23.md §4.1).

    The decoder's own block fit (``QAMTurboLink._dd_channel``) holds each tap constant over a block's ±``bwin``-row
    window; on a fast-fading channel the taps rotate across it (~0.4 rad over 64 ms at 1 Hz) and the fit's model error,
    about −20 dB below the signal, would be read as noise, capping the estimate near 20 dB. Here each tap is a value
    plus a slope (and, with :data:`INBURST_FIT_ORDER` 2, a curvature) in normalised time across its window, the
    standard basis expansion for a channel that varies within a block: (order + 1)·L parameters a block. Lags
    ``-P … L-1-P``; the blocks and windows are the decoder's, and each block's residual is read on its own rows.

    Unbiased by the hat matrix, not a blanket N/(N-p): a row's residual has variance sigma^2 (1 - h_rr) and its fit
    carries sigma^2 h_rr of noise, where h_rr is the row's leverage in its window's fit. The blanket factor over-corrected
    the central rows (lower leverage than a window's edges under a slope) and read rung 3 on AWGN 0.3 dB low.
    """
    lags = np.arange(-P, L - P)
    blocks = []
    for bs in range(0, n, bwin):
        centre = min(bs + bwin // 2, n - 1)
        lo, hi = max(L, centre - bwin), min(n - P, centre + bwin)
        own_lo, own_hi = max(L, bs), min(bs + bwin, n - P)
        if hi - lo >= (INBURST_FIT_ORDER + 1) * L + 1 and own_hi > own_lo:
            blocks.append((centre, lo, hi, own_lo, own_hi))
    if not blocks:
        return None
    res2 = fit2 = lev = free = 0.0
    count = 0
    by_rows: dict[int, list] = {}
    for b in blocks:
        by_rows.setdefault(b[2] - b[1], []).append(b)
    for m, group in by_rows.items():
        rows = np.array([b[1] for b in group])[:, None] + np.arange(m)[None, :]                 # (B, m)
        X = stream[rows[:, :, None] - lags[None, None, :]]                                    # (B, m, L)
        t = (rows - np.array([b[0] for b in group])[:, None]) / float(bwin)                 # (B, m)
        A = np.concatenate([X * (t ** q)[:, :, None] for q in range(INBURST_FIT_ORDER + 1)], axis=2)  # (B, m, pL)
        AH = np.conj(np.swapaxes(A, 1, 2))
        Ginv = np.linalg.pinv(AH @ A, hermitian=True)                                         # (B, 2L, 2L)
        g = (Ginv @ (AH @ y[rows][:, :, None]))[:, :, 0]                                       # (B, 2L)
        for (centre, _lo, _hi, own_lo, own_hi), gb, Gi in zip(group, g, Ginv):
            r = np.arange(own_lo, own_hi)
            Xr = stream[r[:, None] - lags[None, :]]
            tr = (r - centre) / float(bwin)
            Ar = np.concatenate([Xr * (tr ** q)[:, None] for q in range(INBURST_FIT_ORDER + 1)], axis=1)  # (k, pL)
            yhat = Ar @ gb
            h = np.real(np.sum((Ar @ Gi) * np.conj(Ar), axis=1))                             # leverage of each row
            res2 += float(np.sum(np.abs(y[r] - yhat) ** 2))
            fit2 += float(np.sum(np.abs(yhat) ** 2))
            lev += float(np.sum(h))
            free += float(np.sum(1.0 - h))
            count += r.size
    if count == 0 or free <= 0.0:
        return None
    noise = res2 / free                                   # sigma^2: E[sum |res|^2] = sigma^2 sum (1 - h)
    sig = (fit2 - noise * lev) / count                    # E[sum |yhat|^2] = sum |s|^2 + sigma^2 sum h
    return sig, noise


def inburst_esn0_db(link, ys, codeword, meta) -> float:
    """A converged frame's data-aided Es/N0, dB, in the symbol band (prd_coherent_inburst_snr_2026-11-23.md §2, §4.1).

    The decoded codeword re-maps to the transmitted stream (puncture, interleave, map, placed at the frame's data
    positions among its known preamble and pilots, ``meta``); each received branch (``ys``: one symbol-spaced branch,
    or the two T/2 branches of :mod:`modem.turbo_qam_fs`) is fitted to it by :func:`_inburst_fit`, the decoder's block
    layout with each tap a value plus a slope, over lags widened by :data:`INBURST_FIT_PRE` / :data:`INBURST_FIT_POST`
    (acquisition can lock to a later path, leaving the earlier one a precursor) with no tap threshold (a zeroed weak echo
    would count as noise). Of two branches the one carrying the most fitted power is taken, the on-time sample. True
    only if the codeword is the transmitted one, so a caller uses it only for a CRC-valid frame. NaN on any failure: a
    measurement must not take the receiver down."""
    try:
        cw = np.asarray(codeword, dtype=int)
        tx_bits = cw if link.punc is None else link.punc.puncture(cw)
        n = int(meta["n"])
        stream = np.array(meta["kval"], dtype=complex)
        stream[np.asarray(meta["data_pos"], dtype=int)] = link.cst.map(link.il.interleave(tx_bits))
        P = INBURST_FIT_PRE
        L = int(link.cfg.n_taps) + INBURST_FIT_POST + P
        branches = [np.asarray(y, dtype=complex)[:n] for y in ys]
        if any(b.size < n for b in branches) or stream.size < n:
            return float("nan")
        best = None
        for y in branches:
            fit = _inburst_fit(y, stream, n, P, L, int(link.cfg.dd_window))
            if fit is not None and fit[0] > 0.0 and fit[1] > 0.0 and (best is None or fit[0] > best[0]):
                best = fit
        return float("nan") if best is None else float(10.0 * np.log10(best[0] / best[1]))
    except Exception:  # noqa: BLE001 -- a measurement, never a decode failure
        return float("nan")


class QAMTurboLink:
    def __init__(self, code, interleaver, decoder, config: QAMTurboConfig | None = None):
        self.code = code
        self.dec = decoder
        self.cfg = config or QAMTurboConfig()
        self.cst = get_constellation(self.cfg.constellation)
        self.b = self.cst.bits_per_symbol
        # Puncturing: transmit n_kept of the n coded bits (parity dropped). The
        # interleaver spans the *transmitted* bits, so a punctured link uses its own
        # n_kept-sized interleaver (seeded from the passed one) rather than the n one.
        if self.cfg.n_kept is not None and self.cfg.n_kept != self.code.n:
            self.punc = Puncturer(code, self.cfg.n_kept, seed=self.cfg.punct_seed)
            self.n_tx = self.cfg.n_kept
            self.il = Interleaver(self.n_tx, seed=getattr(interleaver, "seed", 1))
        elif getattr(code, "tx_idx", None) is not None:
            # A code that carries its own rate matching (`fec.nr_ldpc`): send its `tx_idx`.
            self.punc = Puncturer.from_kept(code, code.tx_idx)
            self.n_tx = self.punc.n_kept
            self.il = Interleaver(self.n_tx, seed=getattr(interleaver, "seed", 1))
        else:
            self.punc = None
            self.n_tx = self.code.n
            self.il = interleaver
        if self.n_tx % self.b:
            raise ValueError(
                f"transmitted length {self.n_tx} not divisible by {self.b} bits/symbol")

    # ------------------------------------------------------------------ #
    def _pn(self, count: int, offset: int) -> np.ndarray:
        rng = wire_rng(self.cfg.pn_seed + offset)
        return (1 - 2 * rng.integers(0, 2, count)).astype(complex)

    def build_frame(self, data_syms: np.ndarray):
        cfg = self.cfg
        stream, known, kval, dpos = [], [], [], []
        off = 0
        pre = self._pn(cfg.preamble_len, off); off += 1
        stream += pre.tolist(); known += [True] * cfg.preamble_len; kval += pre.tolist()
        i = 0
        while i < len(data_syms):
            pil = self._pn(cfg.pilot_len, off); off += 1
            stream += pil.tolist(); known += [True] * cfg.pilot_len; kval += pil.tolist()
            for s in data_syms[i:i + cfg.data_block]:
                dpos.append(len(stream)); stream.append(complex(s))
                known.append(False); kval.append(0.0)
            i += cfg.data_block
        pil = self._pn(cfg.pilot_len, off)
        stream += pil.tolist(); known += [True] * cfg.pilot_len; kval += pil.tolist()
        return (np.array(stream, dtype=complex), np.array(known, dtype=bool),
                np.array(kval, dtype=complex), np.array(dpos, dtype=int))

    def _to_tx(self, v_full: np.ndarray) -> np.ndarray:
        """Full length-n coded vector -> transmitted (punctured) length-n_tx vector."""
        return v_full if self.punc is None else v_full[..., self.punc.kept_idx]

    def modulate(self, message: np.ndarray):
        cw = self.code.encode(message)
        tx_bits = cw if self.punc is None else self.punc.puncture(cw)  # length n_tx
        ci = self.il.interleave(tx_bits)  # interleaved transmitted coded bits
        data_syms = self.cst.map(ci)  # b consecutive bits -> one complex symbol
        stream, known, kval, dpos = self.build_frame(data_syms)
        return stream, {"known": known, "kval": kval, "data_pos": dpos, "n": len(stream)}

    def snapshot_period_symbols(self, meta) -> float:
        """The time between this frame's channel snapshots as the Doppler tracker must read them, in symbols: the
        frame's length over the pilot clusters :meth:`channel_snapshots` can estimate.

        The tracker stacks a burst's frames and lags them as if every snapshot were one period apart, across frame
        joins too, and a burst's frames sit back to back. The mean gap between cluster centres (what
        :meth:`channel_snapshots` returns, right within one frame) is not that period where the clusters are
        irregular: rung 0's gaps run 18-138 symbols and read the Doppler 8% low, B1's 5.8% low on the chain
        (`docs/bench_results/b1_stepA_doppler_spacing_2026-12-11.md`)."""
        known = np.asarray(meta["known"])
        idx = np.where(known)[0]
        runs = np.split(idx, np.where(np.diff(idx) != 1)[0] + 1)
        n = sum(1 for r in runs if len(r) >= self._min_run_for(self.cfg.n_taps))
        return float(known.size) / n if n else 0.0

    def channel_snapshots(self, y, meta):
        """Per-pilot-cluster channel tap estimates and their spacing (in symbols).

        Returns ``(snaps, dt_symbols)`` where ``snaps`` is ``(K, n_taps)`` — the channel
        sampled at each pilot/preamble cluster — and ``dt_symbols`` is the mean spacing
        between cluster centres. Feed to :func:`modem.doppler.estimate_doppler_spread_hz`
        (with ``dt_s = dt_symbols / baud``) so the receiver can measure the fading rate
        and unlock the good-channel rates (docs/archive/floor_mode_rethink.md "Pushing the
        ceiling"). The snapshots are the same ones the turbo loop's channel
        interpolation uses — no extra estimation.
        """
        cfg = self.cfg
        y = np.asarray(y, dtype=complex)
        known, kval = meta["known"], meta["kval"]
        idx = np.where(known)[0]
        runs = np.split(idx, np.where(np.diff(idx) != 1)[0] + 1)
        # The run-length test is the estimator's real requirement, 2L-1, not the stale
        # `n_taps + 2` heuristic — the two disagree for every L > 3, and this path was left on
        # the weak one after its sibling `_interp_channel` was fixed (see that docstring and
        # `_min_run_for`). A run one symbol short is underdetermined and `estimate_channel_ls`
        # returns NaN; one NaN row handed to the Doppler estimator (`modem.doppler`) flips the
        # fast-fading gate open on a channel we could not measure — the review's 1.10 poison.
        # Belt-and-braces isfinite filtering mirrors `_interp_channel`: a snapshot that came
        # back non-finite (e.g. a singular training matrix) must never reach the estimator.
        need = self._min_run_for(cfg.n_taps)
        centres, snaps = [], []
        for run in runs:
            if len(run) < need:
                continue
            h = estimate_channel_ls(y[run], kval[run], cfg.n_taps, ridge=cfg.ridge,
                                     lead=cfg.tap_lead)
            if not np.all(np.isfinite(h)):
                continue
            centres.append(run.mean())
            snaps.append(h)
        if len(centres) < 2:
            return np.zeros((0, cfg.n_taps), dtype=complex), 0.0
        dt = float(np.mean(np.diff(centres)))
        return np.array(snaps), dt

    # ------------------------------------------------------------------ #
    #: A training run of length ``m`` yields ``m - L + 1`` equations in ``L`` unknowns, so
    #: least squares needs ``m >= 2L - 1``. Anything shorter is underdetermined and
    #: :func:`estimate_channel_ls` returns NaN for it.
    @staticmethod
    def _min_run_for(n_taps: int) -> int:
        return 2 * n_taps - 1

    def select_tap_lead(self, y, meta) -> int:
        """Choose the channel estimate's tap lead for THIS frame from its training symbols.

        The energy-capture rule (the reference-tap placement of a probe-trained HF equalizer,
        MIL-STD-188-110 / STANAG 4285 — see ``QAMTurboConfig.tap_lead_max``): fit a window of
        ``W = n_taps + tap_lead_max`` taps over lags ``−tap_lead_max … n_taps−1`` to every
        training run long enough to determine it (``2W−1`` symbols, which the preamble always
        is), power-average ``|ĥ|²`` across those runs, and for each candidate lead
        ``P ∈ [0, tap_lead_max]`` sum the energy the receiver's own ``n_taps``-wide window
        ``−P … n_taps−1−P`` would hold. The lead returned is the SMALLEST ``P`` whose capture
        is within ``tap_lead_tol`` of the best — so a channel with no pre-cursor energy keeps
        the shipped ``P = 0`` and a span is only spent where the frame shows energy before
        its anchor.

        Why this and not the first significant arrival: at 6 taps a 4-symbol echo does not
        fit alongside a 4-symbol lead, and the rule has to know that. Energy capture prices
        the span directly — anchored on the echo it picks the lead that brings the first
        path in; anchored on the first path it keeps ``P = 0`` and the echo. A first-arrival
        rule would pick the lead in both cases and lose the echo in the second, which is the
        measured `ccir_poor` failure of the fixed lead.

        Returns ``cfg.tap_lead`` (0) when no run is long enough — the shipped fit — rather
        than guessing from an underdetermined window. Records the chosen lead and the wide
        energy profile on ``self._tap_lead_chosen`` / ``self._tap_lead_profile`` for the
        bench.
        """
        cfg = self.cfg
        L, Pmax = cfg.n_taps, cfg.tap_lead_max
        y = np.asarray(y, dtype=complex)
        known, kval = meta["known"], meta["kval"]
        idx = np.where(known)[0]
        runs = np.split(idx, np.where(np.diff(idx) != 1)[0] + 1)
        W = L + Pmax
        # Not the estimator's bare ``2W−1`` determinacy bound: a run that just determines
        # the window fits it with almost no averaging (a 20-symbol pilot run gives 11
        # equations for 10 taps) and its |ĥ|² is mostly amplified noise, which then biases
        # the capture upward at every lag. Four windows' worth of symbols gives ≥ 3W
        # equations per tap, and only the preamble passes it at the shipped geometries —
        # which is the training run the rule is meant to read.
        need = max(self._min_run_for(W), 4 * W)
        acc = np.zeros(W)
        n_runs = 0
        for run in runs:
            if len(run) < need:
                continue
            h = estimate_channel_ls(y[run], kval[run], W, ridge=cfg.ridge, lead=Pmax)
            if not np.all(np.isfinite(h)):
                continue
            acc += np.abs(h) ** 2
            n_runs += 1
        self._tap_lead_profile = acc / max(n_runs, 1)
        if n_runs == 0:
            self._tap_lead_chosen = int(cfg.tap_lead)
            return self._tap_lead_chosen
        # Window for lead P holds lags −P … L−1−P, i.e. profile indices Pmax−P … Pmax−P+L−1.
        captured = np.array([acc[Pmax - P:Pmax - P + L].sum() for P in range(Pmax + 1)])
        best = float(captured.max())
        ok = np.where(captured >= (1.0 - cfg.tap_lead_tol) * best)[0]
        self._tap_lead_chosen = int(ok[0]) if ok.size else 0
        return self._tap_lead_chosen

    def _interp_channel(self, y, kval, known, n, lead: int | None = None):
        """Per-training-cluster LS channel snapshots, interpolated across the frame.

        ``lead`` is the tap lead to fit with; ``None`` means ``cfg.tap_lead``. It is a
        parameter (rather than read from the config) only so the adaptive path can hand
        every stage of one frame the SAME per-frame lead — the one-config-field rule of
        ``test_tap_lead.py`` still holds for the fixed path, which never passes it.

        The length test is the estimator's actual requirement, ``2L - 1``, and it has to be:
        an earlier version asked for ``L + 2``, which is weaker for every ``L > 3``. A pilot
        run of 12 symbols then passed the test at ``n_taps`` 7-10, failed to solve, and
        `estimate_channel_ls` returned NaN — which `np.interp` spread across the whole frame,
        so the receiver produced noise. On a clean AWGN channel, at any SNR. It went unnoticed
        because the shipped geometries use 4 and 6 taps and nothing swept between them; the
        band it destroys is exactly where a longer delay spread would push you (the `poor`
        profile's 2 ms is ~4.8 symbols), i.e. straight into speed roadmap lever 3.
        """
        cfg = self.cfg
        P = cfg.tap_lead if lead is None else int(lead)
        idx = np.where(known)[0]
        runs = np.split(idx, np.where(np.diff(idx) != 1)[0] + 1)
        need = self._min_run_for(cfg.n_taps)
        centres, snaps = [], []
        for run in runs:
            if len(run) < need:
                continue
            h = estimate_channel_ls(y[run], kval[run], cfg.n_taps, ridge=cfg.ridge,
                                     lead=P)
            # Belt and braces: a snapshot that came back non-finite must never reach the
            # interpolator, where one NaN poisons every symbol of the frame.
            if not np.all(np.isfinite(h)):
                continue
            centres.append(run.mean())
            snaps.append(h)
        if not snaps:
            raise ValueError(
                f"no training run is long enough to estimate {cfg.n_taps} taps: needs "
                f"{need} known symbols in a row, longest run is "
                f"{max((len(r) for r in runs), default=0)}. Raise preamble_len/pilot_len or "
                f"lower n_taps — silently estimating fewer taps would misreport the channel.")
        centres = np.array(centres); snaps = np.array(snaps)
        hser = np.zeros((n, cfg.n_taps), dtype=complex)
        xs = np.arange(n)
        for l in range(cfg.n_taps):
            hser[:, l] = (np.interp(xs, centres, snaps[:, l].real)
                          + 1j * np.interp(xs, centres, snaps[:, l].imag))
        return hser

    def _dd_channel(self, y, xbar, n, lead: int | None = None, n_taps: int | None = None,
                    tap_threshold: float | None = None):
        """Decision-directed per-block weighted soft-LS channel estimate.

        Fits lags ``−P … L−1−P`` where ``P = cfg.tap_lead`` (0 = the strictly causal
        default, in which case ``range(-0, L-0)`` IS ``range(L)`` and the regressor matrix
        is byte-identical), or the per-frame ``lead`` the adaptive path hands in. Mirrors
        :meth:`modem.turbo_link.TurboLink._dd_channel`; the equalizer must be handed the
        SAME lead or the estimate is mis-indexed silently.
        """
        cfg = self.cfg
        P = cfg.tap_lead if lead is None else int(lead)
        # A widened span keeps its TAIL at lag ``n_taps - 1`` whatever the lead (lags
        # ``-P … n_taps-1``, width ``n_taps + P``): after a first-arrival re-anchor the echo sits
        # at a fixed positive lag, and a lead that slid the window would drop it (R-eq, 6 ms).
        L = cfg.n_taps if n_taps is None else int(n_taps) + P
        bwin = cfg.dd_window
        thr = cfg.dd_tap_threshold if tap_threshold is None else float(tap_threshold)
        hser = np.zeros((n, L), dtype=complex)
        for bs in range(0, n, bwin):
            centre = min(bs + bwin // 2, n - 1)
            # ``hi`` stops P short of the end: a led row reads xbar[row + P], one symbol
            # per lead into the future, and wrapping there would fit against the frame's
            # own head. ``lo`` already clears the most positive lag L−1−P for any P ≥ 0.
            lo, hi = max(L, centre - bwin), min(n - P, centre + bwin)
            rows = np.arange(lo, hi)
            if rows.size < L:
                hser[bs:min(bs + bwin, n)] = hser[max(0, bs - 1)]
                continue
            A = np.stack([xbar[rows - l] for l in range(-P, L - P)], axis=1)
            w = np.abs(xbar[rows]) + 1e-3
            h = np.linalg.lstsq(A * w[:, None], y[rows] * w, rcond=None)[0]
            if thr > 0.0:
                h = np.where(np.abs(h) >= thr * np.max(np.abs(h)), h, 0.0)
            hser[bs:min(bs + bwin, n)] = h[None, :]
        return hser

    @staticmethod
    def _estimate_noise(y, known, kval):
        """Last-resort noise variance when no caller supplied one.

        NOT an estimator: it hardwires ``FALLBACK_NOISE_FRACTION``, i.e. a fixed
        10 dB symbol-rate SNR, and is right only where the path happens to sit
        there. Measured against the value derived from the receiver's own
        measured SNR (rung 0, ccir_good): −6.9 dB at SNR@4k 0 dB, −1.2 dB at
        8 dB, +6.3 dB at 16 dB, +14.2 dB at 24 dB. The r1/2 LDPC absorbs an LLR
        scale error that large; a higher-rate code would not.
        """
        return float(np.mean(np.abs(y) ** 2)) * FALLBACK_NOISE_FRACTION

    # ------------------------------------------------------------------ #
    def demodulate(self, y, meta, noise_var=None, true_message=None,
                   genie_data_syms=None, genie_hser=None) -> QAMTurboResult:
        """Turbo-equalize and decode one frame (:meth:`_demodulate`), then, on a converged frame, attach its in-burst
        Es/N0, deferred (:func:`inburst_esn0_db`, ``QAMTurboResult.inburst_fn``). Decoding is unchanged: the estimate
        reads the result, it feeds nothing back."""
        res = self._demodulate(y, meta, noise_var, true_message, genie_data_syms, genie_hser)
        if getattr(res, "codeword", None) is not None and self.inburst_snr:
            res.inburst_fn = functools.partial(inburst_esn0_db, self, (y,), res.codeword, meta)
        return res

    #: Measure a converged frame's in-burst Es/N0 (prd_coherent_inburst_snr_2026-11-23.md; owner GO 2026-11-23).
    inburst_snr: bool = True

    def _demodulate(self, y, meta, noise_var=None, true_message=None,
                    genie_data_syms=None, genie_hser=None) -> QAMTurboResult:
        """Turbo-equalize and decode one frame.

        ``genie_data_syms`` (the true transmitted data symbols, length ``nd``) turns on
        the **data-aided channel-estimation bound** for diagnostics: the channel is
        re-estimated from the true symbols (perfect decisions) via the same LS estimator,
        instead of the decoder's soft decisions. Comparing FER with and without it
        isolates whether a residual outage is estimation-limited (the data-aided bound
        removes it) or a fundamental fade outage (it persists). Not used on a live link.

        With ``cfg.tap_lead_max > 0`` the tap lead is chosen per frame by
        :meth:`select_tap_lead` (and, with ``tap_lead_fallback``, tried only after the
        shipped ``P = 0`` pass fails); with ``tap_lead_fallback_all`` the failed ``P = 0``
        pass is followed by every lead ``1 … tap_lead_max`` in turn instead (list decoding,
        no selector). ``tap_lead_max = 0`` — the config's default — runs the one fixed-lead
        pass below and is byte-identical to the receiver before the switch existed. A genie
        channel is handed in already aligned, so the genie arms never select.
        """
        cfg = self.cfg
        y = np.asarray(y, dtype=complex)
        self._tap_lead_chosen = int(cfg.tap_lead)
        self._tap_lead_fallback_used = False
        if not cfg.tap_lead_max or genie_hser is not None:
            return self._demodulate_at(y, meta, noise_var, true_message, genie_data_syms,
                                       genie_hser, cfg.tap_lead)
        if cfg.tap_lead_fallback_all:
            # List decoding over the alignment hypotheses (gate 11): the shipped pass first,
            # then every lead in turn on a failure. The selector is not consulted — its only
            # power was to shorten this list, and on fast fading it shortens it to nothing.
            #
            # ``lead_list`` (set per slot by `OTALink`'s burst loops, 2026-10-05): ``"all"`` is the
            # list above; ``"first"`` runs only the shipped lead and DEFERS the rest; ``"alt"``
            # runs only the deferred leads. Why: a streaming receiver fails a decode constantly by
            # design (wrong-rung passes of its plan, empty slots past a burst), and the full list
            # turned every such failure into 1 + tap_lead_max turbo decodes -- a par_bench session
            # went 24 s -> >35 min. The burst loop spends the alternates only on a rung a decoded
            # slot has proven, or in a second sweep when nothing decoded at all.
            mode = getattr(self, "lead_list", "all")
            # Lead memory (2026-10-19, `lead_memory_2026-10-19.md`), mirrored in
            # `modem.turbo_qam_fs.demodulate_fs`: a lead that converged is tried first on the next
            # full-list frame; same candidates, different order.
            mem = getattr(self, "_lead_memory", None)
            use_mem = (mode in ("all", "first") and mem is not None and 1 <= mem <= cfg.tap_lead_max
                       and getattr(self, "lead_memory", True))
            if use_mem:
                resm = self._demodulate_at(y, meta, noise_var, true_message, genie_data_syms,
                                           genie_hser, mem)
                if resm.converged:
                    self._tap_lead_chosen = mem
                    self._tap_lead_fallback_used = True
                    return resm
            res0 = None
            if mode != "alt":
                res0 = self._demodulate_at(y, meta, noise_var, true_message, genie_data_syms,
                                           genie_hser, cfg.tap_lead)
                if res0.converged or mode == "first":
                    if res0.converged:
                        self._lead_memory = None
                    return res0
            res = res0
            for P in range(1, cfg.tap_lead_max + 1):
                if use_mem and P == mem:
                    continue                  # already tried first, above
                self._tap_lead_fallback_used = True
                res = self._demodulate_at(y, meta, noise_var, true_message, genie_data_syms,
                                          genie_hser, P)
                if res.converged:
                    self._tap_lead_chosen = P
                    self._lead_memory = P
                    return res
            self._tap_lead_chosen = int(cfg.tap_lead)
            return res0 if res0 is not None else res
        P = self.select_tap_lead(y, meta)
        if not cfg.tap_lead_fallback:
            return self._demodulate_at(y, meta, noise_var, true_message, genie_data_syms,
                                       genie_hser, P)
        # Shipped pass first. A frame it decodes comes back exactly as shipped would have
        # returned it; only a failure spends the second pass, and only if the selector
        # would change anything. On a double failure the SHIPPED result is returned so the
        # channel LLRs a Chase combiner accumulates are the ones it accumulates today.
        res0 = self._demodulate_at(y, meta, noise_var, true_message, genie_data_syms,
                                   genie_hser, cfg.tap_lead)
        if res0.converged or P == cfg.tap_lead:
            self._tap_lead_chosen = int(cfg.tap_lead)
            return res0
        res1 = self._demodulate_at(y, meta, noise_var, true_message, genie_data_syms,
                                   genie_hser, P)
        self._tap_lead_fallback_used = True
        if res1.converged:
            return res1
        self._tap_lead_chosen = int(cfg.tap_lead)
        return res0

    def _demodulate_at(self, y, meta, noise_var, true_message, genie_data_syms,
                       genie_hser, lead: int) -> QAMTurboResult:
        """One turbo pass at a fixed tap ``lead`` — the body :meth:`demodulate` had before
        the adaptive switch, with ``cfg.tap_lead`` replaced by the argument at the three
        sites that read it (training estimate, DD refinement, equalizer)."""
        cfg = self.cfg
        P = int(lead)
        known, kval, dpos = meta["known"], meta["kval"], meta["data_pos"]
        n = meta["n"]
        nd = dpos.size  # number of data symbols
        if noise_var is None:
            noise_var = self._estimate_noise(y, known, kval)

        fixed_channel = genie_data_syms is not None or genie_hser is not None
        if genie_hser is not None:
            # Perfect CSI: the caller supplies the channel directly (e.g. fit to the
            # noiseless faded signal) — no estimation error or noise at all.
            hser = np.asarray(genie_hser, dtype=complex)
        elif genie_data_syms is not None:
            # Best-case estimation: data-aided channel from the true symbols, held fixed.
            xbar_true = np.array(kval, dtype=complex)
            xbar_true[dpos] = np.asarray(genie_data_syms, dtype=complex)
            hser = self._dd_channel(y, xbar_true, n, lead=P)
        else:
            hser = self._interp_channel(y, kval, known, n, lead=P)
        P_eq = P   # the equalizer's lead; a widened DD span with precursors moves it
        la_bits = np.zeros(nd * self.b)  # a priori on the (interleaved) transmitted bits
        res = QAMTurboResult(np.zeros(self.code.k, dtype=int), 0, False)

        for it in range(1, cfg.n_turbo + 1):
            if not decode_budget.spend(dpos.size):
                break   # SP-3: the window's budget is spent; this frame fails and is Chase-held
            # soft symbol means for every stream position (pilots known, data from la)
            xbar = np.array(kval, dtype=complex)
            xbar_d, v_d = self.cst.soft_symbol(la_bits)
            xbar[dpos] = xbar_d
            # Residual variance per stream position. Pilots and the preamble are
            # KNOWN symbols, so their residual variance is exactly 0 — not the
            # ``1 − |kval|²`` the equalizer's own fallback would compute. Passing
            # ``v_in`` also stops that fallback applying the constant-modulus
            # shortcut to a QAM alphabet, where it is the wrong moment entirely.
            v = np.zeros(n)
            v[dpos] = v_d
            xhat, mu = equalize_time_varying(
                y, hser, noise_var, half_window=cfg.half_window, block=cfg.eq_block,
                xbar_in=xbar, v_in=v, return_estimate=True, tap_lead=P_eq)
            # equalized data symbols -> equivalent-AWGN observation -> soft-demap
            z = xhat[dpos] / mu[dpos]
            n0 = (1.0 - mu[dpos]) / mu[dpos]
            le_bits = self.cst.demap(z, n0, la_bits)  # extrinsic bit LLRs (n_tx,)
            la_dec_tx = self.il.deinterleave(le_bits)  # transmitted-bit order
            # depuncture: full-length channel LLRs (0 at punctured parity positions)
            la_dec = la_dec_tx if self.punc is None else self.punc.depuncture(la_dec_tx)
            if it == 1:
                # Pure channel observation (la_bits was still zero); see the field's note.
                res.channel_llr = np.array(la_dec, dtype=float)
            out = self.dec.decode(la_dec)
            res.message_bits = np.asarray(self.code.message_bits(out.bits)).astype(int)
            res.iterations = it
            res.converged = bool(out.success)
            res.codeword = np.asarray(out.bits, dtype=int) if out.success else None
            if true_message is not None:
                res.ber_history.append(float(np.mean(res.message_bits != true_message)))
            if out.success:
                break
            # decoder extrinsic -> a priori bits (interleaved) for equalizer + demap.
            # Restrict to transmitted positions (the demapper only sees those bits).
            ext_tx = self._to_tx(out.llr) - la_dec_tx
            la_bits = self.il.interleave(ext_tx)
            if fixed_channel:
                continue  # keep the fixed genie channel (diagnostic bound)
            # decision-directed channel refinement from soft data symbols
            post = self.il.interleave(self._to_tx(out.llr))  # transmitted a posteriori
            xbar_dd, _ = self.cst.soft_symbol(post)
            xbar_all = np.array(kval, dtype=complex)
            xbar_all[dpos] = xbar_dd
            if cfg.dd_n_taps is not None:
                P_eq = P + int(cfg.dd_pre_taps)
                hser = self._dd_channel(y, xbar_all, n, lead=P_eq, n_taps=cfg.dd_n_taps)
            else:
                hser = self._dd_channel(y, xbar_all, n, lead=P)
        return res

    @property
    def info_bits(self) -> int:
        return self.code.k

    def frame_symbols(self) -> int:
        """Total stream symbols per frame (for a bps calculation)."""
        return self.modulate(np.zeros(self.code.k, dtype=int))[1]["n"]
