"""Differential (non-coherent) DS-spread PSK — the mid-ladder family's second route.

PARKED: nothing on the station's import closure reaches this module, deliberately.
It is the Research step of WS-P/P1 (CLAUDE.md "Design discipline": *"Building a harness
to answer a question is the Research step"*) — the waveform exists so the −11…−1 dB@4k
hole could be **measured** instead of argued about. Putting a rung on
``arq.rate_control.DEFAULT_LADDER`` is a design change and needs an owner gate, and the
measurement that would justify asking for one says the opposite: this family **fails its
own kill gate** (``docs/bench_results/differential_midladder_2026-09-22.md``). Driven by
``scripts/run_differential_rungs.py``; registered ``parked`` in
``scripts/tests/reachability.py``.

Why this exists
---------------
``modem/`` had **no differential modulation at all** before this module, and both
incumbents use it below their coherent levels: PACTOR-4's robust levels are
DBPSK/DQPSK at spreading factor 16 (``results/incumbent_reference.json``,
``pactor4.phy.modes``) and VARA's levels 1-8 are differential PSK. That is the
prior art this copies (CLAUDE.md "Engineering stance — proven, but better").

The coherent alternative was built first and measured to fail: DS-spread *coherent*
BPSK on the turbo receiver (``scripts/run_midladder_rungs.py``) returns spreading's
full theoretical gain on AWGN (R=4 = 6.0 dB against 6.0 predicted) and only **44%**
of it on ``ccir_moderate``, capping at −1/−2/−4 dB@4k for R=2/4/8 — with up to 28%
of frames failing acquisition outright at R=8, −11 dB@4k. The residue is the
coherent receiver's dependence on a channel *estimate* carried through the fade;
synchronisation was fixed separately and is worth ~+5 dB on AWGN and zero on
moderate. **Differential detection needs no channel estimate**, which is the
hypothesis this module exists to test.

The improvement over the baseline
---------------------------------
PACTOR-4 and VARA slice their differential symbols and feed a convolutional or
LDPC decoder hard-ish decisions. Here the differential detector produces **soft
LLRs with a per-symbol amplitude weight**, so a deep fade contributes low-confidence
LLRs rather than confident wrong ones, and those LLRs go into the same 802.11n
rate-1/2 LDPC + BP decoder every coherent rung already carries. Nothing new is
invented on the coding side; only the mapping and detection layers are new.

The waveform
------------
::

    [ preamble_len PN chips (known, timing only) ][ ref symbol ][ K data symbols ]

Each symbol is ``R`` chips of a long PN spreading code multiplied by one unit-modulus
differential symbol ``d_s``:

* ``d_0 = +1`` — an explicit reference symbol, so the differential chain starts from
  something transmitted rather than something assumed.
* ``d_s = d_{s-1} · a_s`` — ``a_s`` carries the coded bits: ±1 (DBPSK, 1 bit/symbol)
  or Gray-mapped ``(±1 ± j)/√2`` (DQPSK, 2 bits/symbol).

There are **no pilot clusters**: a differential receiver has nothing to estimate, so
the pilot tax the coherent rungs pay (rungs v4-7/3 spend 28.9% of their symbols on
pilots, against VARA's 2%) disappears. ``pilot_len > 0`` is still accepted so the
question "do pilots buy anything here" can be measured rather than assumed.

The receiver, and why it needs no channel estimate
--------------------------------------------------
1. **Coherent despread inside a symbol.** ``z_l[s] = Σ_j y[sR+j]·pn[sR+j-l]`` for each
   RAKE finger delay ``l``. The unknown channel factors straight out: ``z_l[s] ≈ R·h_l·d_s``.
   This only requires ``h`` to be *constant over R chips* — 8 ms at R=16, against a
   0.5 Hz coherence time of hundreds of ms — never that it be *known*.
2. **Differential detection across symbols.** ``u_l[s] = z_l[s]·conj(z_l[s-1])`` has mean
   ``|R·h_l|²·a_s``: the channel appears as a positive real scale and cancels. It requires
   ``h`` constant over **two** symbols (16 ms at R=16) — still far inside coherence.
3. **RAKE combining.** Summing ``u_l`` over fingers weights each by ``|h_l|²``, which is
   maximal-ratio combining for this statistic and is obtained *without* estimating any
   ``h_l``. On a 2-ray path that is explicit delay diversity; on ``ccir_moderate``
   (1 ms = 2 chips at 2000 chips/s) the second ray is a real finger, not ISI to equalize.
4. **Soft output.** Gaussian-approximated LLR ``2·g[s]·Re(u[s])/v[s]``, with ``g`` the
   local despread signal power (a *magnitude*, tracked in a sliding window — no phase is
   ever estimated) and ``v`` the differential-product variance including the
   ``σ⁴/2`` noise×noise term that is the non-coherent penalty.

Order-of-magnitude: differential detection costs ~0.8 dB against ideal coherent when the
**pre-detection** SNR is high and much more when it is low (the squaring loss). That is
exactly why the despreading is done coherently *first*: at R=16 and SNR@4k −11 dB the
per-chip Es/N0 is −8 dB but the per-*symbol* Es/N0 handed to the differential detector is
+4 dB, where the squaring loss is ~1 dB rather than ~9 dB. Spreading here buys
detectability, not just processing gain.

What it gives up
----------------
No equalizer, so a delay spread wider than the RAKE's ``n_taps`` chips is lost, and at
``R=1`` (the unspread control) there is no despreading window at all and a 2-chip echo is
raw ISI. Eb/N0 is *conserved* by spreading, exactly as ``modem.robust_mode`` documents for
the coherent case — spreading moves the operating SNR, it does not move the code's
threshold.

Evidence class: ``sim`` / ``passband-sim``. Measured by
``scripts/run_differential_rungs.py``; nothing here has been on the air.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np

from .passband import SHIPPED_SYMBOL_RATE
from .robust_mode import pn_sequence
from .turbo_link import TurboLink, TurboLinkConfig, TurboLinkResult

__all__ = [
    "DifferentialLink",
    "DifferentialConfig",
    "differential_config",
    "BITS_PER_SYMBOL",
]

#: Coded bits carried by one differential symbol, per modulation.
BITS_PER_SYMBOL: dict[str, int] = {"dbpsk": 1, "dqpsk": 2}


@dataclass(frozen=True)
class DifferentialConfig:
    """Detector geometry — everything the *differential* receiver needs.

    The *frame* geometry (preamble length, spreading factor, chip rate, RAKE span)
    stays in :class:`~modem.turbo_link.TurboLinkConfig`, unchanged and shared, because
    :class:`~modem.otalink.OTALink` reads it directly (``turbo.cfg.preamble_len``) and
    the consolidation rule says a rung index goes in and a link comes out — not that a
    second parallel config dataclass appears (CLAUDE.md).

    Parameters
    ----------
    modulation:
        ``"dbpsk"`` (1 coded bit/symbol) or ``"dqpsk"`` (2, Gray-mapped).
    pi4:
        π/4-DQPSK: rotate every other symbol by π/4 so the trajectory never crosses the
        origin. Lowers PAPR, which on a peak-limited SSB PA is link margin. No effect on
        the detector (the rotation is removed with the differential product's known
        alternating offset), and no effect at all for DBPSK.
    rake_fingers:
        Maximum RAKE fingers combined. Fingers are drawn from delays ``0 .. n_taps-1``
        and **selected by despread power alone** — a magnitude, never a phase — so the
        "no channel estimate" property survives the selection.
    rake_threshold:
        Keep a finger only if its mean despread power clears this fraction of the
        strongest finger's. An empty finger contributes pure noise to the combined
        statistic, so admitting all of them costs SNR on a near-flat channel (the same
        mechanism ``TurboLinkConfig.auto_taps`` exists for).
    power_window:
        Sliding half-window, in **symbols**, for the local despread-power estimate that
        scales the LLRs. Size it well inside the coherence time: on a fading path a
        whole-frame average would hand a deep fade the same confidence as a peak, which
        is precisely the failure an LDPC decoder cannot recover from. ``None`` → the
        whole frame (correct only on a non-fading channel).
    """

    modulation: str = "dbpsk"
    pi4: bool = False
    rake_fingers: int = 4
    rake_threshold: float = 0.12
    power_window: int | None = 48

    def __post_init__(self):
        if self.modulation not in BITS_PER_SYMBOL:
            raise ValueError(f"modulation must be one of {sorted(BITS_PER_SYMBOL)}, "
                             f"got {self.modulation!r}")
        if self.rake_fingers < 1:
            raise ValueError("rake_fingers must be >= 1")


def differential_config(spread: int, *, preamble_len: int = 120, n_taps: int = 6,
                        chip_rate: float = SHIPPED_SYMBOL_RATE,
                        pilot_len: int = 0,
                        data_block_symbols: int = 96) -> TurboLinkConfig:
    """The frame geometry for one differential rung, as a :class:`TurboLinkConfig`.

    ``symbol_rate`` is the **chip** rate (spreading multiplies chips, not the chip rate),
    and it is :data:`modem.passband.SHIPPED_SYMBOL_RATE` — 2000 Bd, the rate the project
    transmits since the 2026-09-21 narrowing decision. ``pilot_len`` defaults to **0**:
    a differential receiver estimates nothing, so pilots buy nothing, and that is the
    point of the family.
    """
    if spread < 1 or (spread & (spread - 1)):
        raise ValueError(f"spread factor must be a power of two, got {spread}")
    return TurboLinkConfig(
        symbol_rate=float(chip_rate),
        spread_factor=int(spread),
        n_taps=int(n_taps),
        pilot_len=int(pilot_len),
        data_block=int(data_block_symbols) * int(spread),
        preamble_len=int(preamble_len),
    )


class DifferentialLink(TurboLink):
    """DS-spread differential PSK on the shipped LDPC + BP decoder.

    Subclasses :class:`~modem.turbo_link.TurboLink` and overrides exactly two methods —
    :meth:`modulate` and :meth:`demodulate`. Everything else (``_pn``, ``cfg``, the code
    /interleaver/decoder plumbing) is inherited, which is what lets
    :class:`~modem.otalink.OTALink` wrap this link **unchanged**: OTALink reads
    ``turbo.cfg.preamble_len``, calls ``turbo._pn(preamble_len, 0)`` for fine timing, and
    calls ``modulate``/``demodulate``. No new PHY, no new passband chain, no fork of the
    acquisition front end (the consolidation rule, CLAUDE.md).
    """

    def __init__(self, code, interleaver, decoder,
                 config: TurboLinkConfig | None = None,
                 diff: DifferentialConfig | None = None):
        super().__init__(code, interleaver, decoder, config)
        self.diff = diff or DifferentialConfig()
        self._bps = BITS_PER_SYMBOL[self.diff.modulation]
        if self.code.n % self._bps:
            raise ValueError(f"code length {self.code.n} is not a multiple of "
                             f"{self._bps} bits/symbol")
        self._n_sym = self.code.n // self._bps          # data symbols (ref excluded)
        self._pn_chips = pn_sequence((self._n_sym + 1) * self.cfg.spread_factor,
                                     self.cfg.spread_seed)

    # ------------------------------------------------------------------ #
    # Mapping
    # ------------------------------------------------------------------ #
    def _map(self, coded_bits: np.ndarray) -> np.ndarray:
        """Coded bits -> unit-modulus information symbols ``a_s`` (Gray for DQPSK)."""
        b = np.asarray(coded_bits, dtype=int)
        if self._bps == 1:
            return (1.0 - 2.0 * b).astype(complex)
        pairs = b.reshape(-1, 2)
        # Gray QPSK: each bit drives one axis independently, so a symbol error on one
        # axis costs one bit — the whole reason a per-axis soft output below is exact
        # rather than an approximation over four hypotheses.
        return ((1.0 - 2.0 * pairs[:, 0]) + 1j * (1.0 - 2.0 * pairs[:, 1])) / np.sqrt(2.0)

    def _pi4_ramp(self, n_sym: int) -> np.ndarray:
        """π/4 rotation applied to the transmitted chain, known to both ends."""
        if not (self.diff.pi4 and self._bps == 2):
            return np.ones(n_sym + 1, dtype=complex)
        return np.exp(1j * np.pi / 4.0 * np.arange(n_sym + 1))

    # ------------------------------------------------------------------ #
    def build_frame(self, chips: np.ndarray):
        """``[known PN preamble | spread differential chips]`` + the known-symbol mask.

        The preamble is the same non-repeating PN ``TurboLink`` puts at the head of every
        frame, because :meth:`modem.otalink.OTALink._fine_timing` correlates against
        exactly that to pin the frame start to a sample. It is *timing only* here — no
        channel estimate is taken from it.

        Optional pilot clusters (``cfg.pilot_len > 0``) are inserted every
        ``cfg.data_block`` chips. They are **not used by the detector**; they exist so an
        A/B can show what they buy, and so the sample-clock drift tracker
        (``OTALink._track_timing``) has more than one known run if a future test needs it.
        """
        cfg = self.cfg
        stream: list[complex] = []
        known: list[bool] = []
        kval: list[float] = []
        dpos: list[int] = []

        pre = self._pn(cfg.preamble_len, 0)
        stream += pre.tolist()
        known += [True] * cfg.preamble_len
        kval += pre.tolist()

        off = 1
        i = 0
        chips = np.asarray(chips, dtype=complex)
        while i < chips.size:
            if cfg.pilot_len:
                pil = self._pn(cfg.pilot_len, off)
                off += 1
                stream += pil.tolist()
                known += [True] * cfg.pilot_len
                kval += pil.tolist()
            for c in chips[i:i + cfg.data_block]:
                dpos.append(len(stream))
                stream.append(complex(c))
                known.append(False)
                kval.append(0.0)
            i += cfg.data_block

        return (np.array(stream, dtype=complex),
                np.array(known, dtype=bool),
                np.array(kval, dtype=float),
                np.array(dpos, dtype=int))

    def modulate(self, message: np.ndarray):
        """message -> (chip stream, frame metadata), same contract as ``TurboLink``."""
        ci = self.il.interleave(self.code.encode(message))
        a = self._map(ci)
        R = self.cfg.spread_factor
        # d_0 = +1 is transmitted as an explicit reference symbol: the chain starts from
        # something on the air, not from an assumption at the receiver.
        d = np.empty(self._n_sym + 1, dtype=complex)
        d[0] = 1.0 + 0j
        np.cumprod(a, out=d[1:])
        d *= self._pi4_ramp(self._n_sym)
        chips = np.repeat(d, R) * self._pn_chips
        stream, known, kval, dpos = self.build_frame(chips)
        meta = {"known": known, "kval": kval, "data_pos": dpos, "n": int(stream.size),
                "n_sym": int(self._n_sym), "spread": int(R),
                "modulation": self.diff.modulation}
        return stream, meta

    # ------------------------------------------------------------------ #
    # Detection
    # ------------------------------------------------------------------ #
    @property
    def n_fingers(self) -> int:
        """RAKE delays the correlator can actually resolve: ``min(n_taps, R)``.

        A DS correlator separates rays only inside its own window, so a spreading factor
        of ``R`` gives at most ``R`` resolvable delays. Taking ``n_taps`` regardless is
        not a conservative over-provision, it is wrong: at ``R = 1`` every shifted
        template has **identical** despread magnitude (one chip times ±1), so the power
        selector cannot tell an empty finger from the real one and the combiner sums
        noise — measured as a failed *noiseless* decode at R=1 before this bound was
        applied. It is also why the R=1 control is expected to lose a 2-chip echo
        outright: without a despreading window there is no delay diversity to have.
        """
        return max(1, min(self.cfg.n_taps, self.cfg.spread_factor))

    def _despread(self, y_data: np.ndarray, n_sym: int) -> np.ndarray:
        """RAKE bank: ``(n_fingers, n_sym+1)`` despread symbols, finger ``l`` at delay ``l``.

        A ray delayed by ``l`` chips carries the spreading code shifted by ``l``, so the
        matched correlation for that ray uses ``pn[m - l]``. The unknown ``h_l`` factors
        out of the correlation entirely; that is the whole trick.
        """
        R = self.cfg.spread_factor
        n_chips = (n_sym + 1) * R
        y = y_data[:n_chips]
        out = np.empty((self.n_fingers, n_sym + 1), dtype=complex)
        for l in range(self.n_fingers):
            t = np.zeros(n_chips)
            if l:
                t[l:] = self._pn_chips[:n_chips - l]
            else:
                t[:] = self._pn_chips[:n_chips]
            out[l] = (y * t).reshape(n_sym + 1, R).sum(axis=1)
        return out

    def _select_fingers(self, z: np.ndarray) -> np.ndarray:
        """Finger indices to combine, chosen on despread POWER — a magnitude, not a phase."""
        p = np.mean(np.abs(z) ** 2, axis=1)
        order = np.argsort(p)[::-1][: self.diff.rake_fingers]
        keep = order[p[order] >= self.diff.rake_threshold * p[order[0]]]
        return keep if keep.size else order[:1]

    def _noise_from_despread(self, y_data: np.ndarray, z: np.ndarray,
                             n_sym: int) -> float:
        """Per-chip noise variance from the despreading gain itself, no genie.

        With ``z_l = R·h_l·d + w``, ``E|z_l|² = R²|h_l|² + R·σ²`` and the raw received
        power is ``E|y|² = Σ_l |h_l|² + σ²``. Two equations, one unknown once the finger
        set is fixed::

            σ² = (P_y − Σ_l P_l / R²) / (1 − L/R)

        Strictly better than the coherent links' fallback, which is not an estimator at
        all — ``modem.turbo_qam.FALLBACK_NOISE_FRACTION`` hardwires ``0.1·mean|y|²``
        whatever the SNR. Degenerate for ``L ≥ R`` (no despreading gain to exploit), where
        it falls back to that same hardwired fraction and says so.
        """
        R = self.cfg.spread_factor
        L = z.shape[0]
        p_y = float(np.mean(np.abs(y_data[: (n_sym + 1) * R]) ** 2))
        p_l = float(np.sum(np.mean(np.abs(z) ** 2, axis=1)))
        denom = 1.0 - L / R
        if denom <= 0.05:
            from .turbo_qam import FALLBACK_NOISE_FRACTION
            return p_y * FALLBACK_NOISE_FRACTION
        est = (p_y - p_l / (R * R)) / denom
        return float(np.clip(est, 1e-12, p_y))

    @staticmethod
    def _sliding_mean(x: np.ndarray, half: int | None) -> np.ndarray:
        """Centred moving average over ``2·half+1`` samples (edge-truncated)."""
        if half is None or half <= 0 or x.size <= 2 * half:
            return np.full(x.shape, float(np.mean(x)))
        c = np.concatenate([[0.0], np.cumsum(x)])
        n = x.size
        lo = np.maximum(np.arange(n) - half, 0)
        hi = np.minimum(np.arange(n) + half + 1, n)
        return (c[hi] - c[lo]) / (hi - lo)

    def demodulate(self, y: np.ndarray, meta: dict, noise_var: float | None = None,
                   true_message=None) -> TurboLinkResult:
        """Chip-rate samples -> decoded message, with **no channel estimate anywhere**.

        Grep this method for a channel estimator and there is none: the only thing
        tracked is ``|z|²``, a power. Everything phase-like cancels in ``z_s·conj(z_{s-1})``.
        """
        cfg, R = self.cfg, self.cfg.spread_factor
        y = np.asarray(y, dtype=complex)
        dpos = np.asarray(meta["data_pos"], dtype=int)
        n_sym = int(meta["n_sym"])
        y_data = y[dpos]

        z = self._despread(y_data, n_sym)
        keep = self._select_fingers(z)
        z = z[keep]
        if noise_var is None:
            noise_var = self._noise_from_despread(y_data, z, n_sym)
        self._noise = float(noise_var)
        sigma_z2 = R * float(noise_var)          # despread noise power per finger

        # Local despread signal power per finger, noise-debiased. A magnitude only —
        # sized to a fraction of the coherence time so a deep fade gets low-confidence
        # LLRs rather than confident wrong ones.
        a2 = np.stack([
            np.maximum(self._sliding_mean(np.abs(zl) ** 2, self.diff.power_window)
                       - sigma_z2, 0.0)
            for zl in z
        ])

        u = z[:, 1:] * np.conj(z[:, :-1])        # (n_fingers, n_sym)
        if self.diff.pi4 and self._bps == 2:
            u = u * np.exp(-1j * np.pi / 4.0)    # undo the known alternating rotation
        u_sum = u.sum(axis=0)
        g = 0.5 * (a2[:, 1:] + a2[:, :-1]).sum(axis=0)          # E[Re u] scale
        v = (a2[:, 1:] * sigma_z2).sum(axis=0) + z.shape[0] * 0.5 * sigma_z2 ** 2
        v = np.maximum(v, 1e-30)

        if self._bps == 1:
            llr = 2.0 * g * np.real(u_sum) / v
        else:
            scale = 2.0 * (g / np.sqrt(2.0)) / v
            llr = np.empty(2 * n_sym)
            llr[0::2] = scale * np.real(u_sum)
            llr[1::2] = scale * np.imag(u_sum)
        # Guard the decoder against a pathological scale (an all-noise frame can make
        # `v` tiny). Saturation, not renormalisation: the relative weighting a fade
        # produces is the information the LDPC needs and must survive.
        llr = np.clip(llr, -50.0, 50.0)

        la_dec = self.il.deinterleave(llr)
        out = self.dec.decode(la_dec)
        res = TurboLinkResult(
            np.asarray(self.code.message_bits(out.bits)).astype(int),
            iterations=1,
            converged=bool(out.success),
            channel_llr=np.array(la_dec, dtype=float),
        )
        if true_message is not None:
            res.ber_history.append(float(np.mean(res.message_bits != true_message)))
        return res

    # ------------------------------------------------------------------ #
    # Geometry, for the harness and for any future ladder row
    # ------------------------------------------------------------------ #
    @property
    def frame_chips(self) -> int:
        """Chips in one modulated frame — emitter truth, not an arithmetic restatement."""
        return int(self.modulate(np.zeros(self.code.k, dtype=int))[0].size)

    @property
    def frame_seconds(self) -> float:
        """Modulated stream seconds per frame, acquisition preamble EXCLUDED (the
        convention every coherent rung's ``info_bps`` already uses)."""
        return self.frame_chips / self.cfg.symbol_rate

    @property
    def info_bps(self) -> float:
        """Net information bits per second of modulated stream."""
        return self.code.k / self.frame_seconds

    @property
    def known_symbol_fraction(self) -> float:
        """Fraction of in-frame chips spent on things that carry no information.

        The PN preamble, any pilot clusters, and the differential reference symbol. This
        is the number to put beside rungs v4-7/3's **28.9%** and VARA's ~2%: a differential
        receiver estimates nothing, so the only in-frame overhead left is timing.
        """
        _, meta = self.modulate(np.zeros(self.code.k, dtype=int))
        n = int(meta["n"])
        known = int(np.count_nonzero(meta["known"]))
        return (known + self.cfg.spread_factor) / n


def with_modulation(link: DifferentialLink, modulation: str) -> DifferentialLink:
    """A sibling link on the same code/interleaver/decoder with a different mapping."""
    return DifferentialLink(link.code, link.il, link.dec, link.cfg,
                            replace(link.diff, modulation=modulation))
