"""SplitBaudLink — the productionized split-baud robust crawl/control waveform.

This is the shipped form of the RX-repaired ``SplitBaudOTALink`` that lived, as a
throwaway, in ``scripts/run_robust_mode_campaign.py`` (deleted 2026-10-11 with the floor family
it was built on; git keeps it). It is the waveform foundation
the robust-mode family (``docs/reference/prd_robust_mode.md`` §2/§4) is built on: a
**split-baud FSK acquisition preamble** in front of a **``k9_r13`` rate-1/3 low-baud
convolutional payload**, parameterized along the measured depth-vs-airtime frontier
into the three crawl rungs 4/5/6.

Why split-baud (the design, prd_robust_mode.md §2.1/§2.4)
--------------------------------------------------------
The FSK acquisition (``modem.fsk_acquisition``) needs a *long, low-baud*
preamble to reach depth (an L192 preamble at baud ≈24 holds detection to −17 dB@4k,
floor ≈−20/−21), but the payload wants a *higher* baud so a crawl frame stays
airtime-sane. A single-baud waveform cannot have both. The split-baud waveform runs
the preamble at its own low baud (own acquisition) and the payload at a configurable
higher baud (50 for rung-5, 25 for rung-6); the two are decoupled and each reaches
depth on its own. This is the "own deep split-baud FSK acquisition" improvement on
VARA's FSK-split control (prd_robust_mode.md §2.2 stance).

The two-baud timing handoff (the RX repair)
-------------------------------------------
The preamble at its own baud acquires ``(timing, CFO)``; the payload demod then takes
its **frame origin = preamble end** (``timing + preamble_samples``) and applies the
**CFO directly** (a CFO is a Hz offset, baud-independent, so it transfers between the
two bauds unchanged). The throwaway's original defect was the ``FSKAcquirer``'s
timing-grid *drift*: it hops ``hop = sps // hop_div`` samples and assumes ``wps =
sps // hop`` windows/symbol, so unless ``wps·hop == sps`` the per-symbol origin slips
and accumulates over the L-symbol preamble, smearing the correlation until a spurious
peak inside the short-baud payload wins (measured detect 0.0 everywhere). The fix
(:func:`_drift_free_pre_baud`) snaps the requested preamble baud to the nearest baud
whose ``sps`` is an exact multiple of the hop, so the timing grid is drift-free
(``acq_timing_grid_drift_samples == 0``). At fs=2000, pre-baud 24 snaps to sps=84
(84 = 4·21), a 0.19 Hz shift immaterial to the Doppler-smear physics. See
``parity_probe.json`` ``c5_rx_repair`` (drift 0 for every candidate).

Measured floors (own-acquisition, ccir_moderate, passband-sim)
--------------------------------------------------------------
From ``results/parity_probe.json`` (40 seeds, frontier) and
``results/control_frame_depth.json`` (100 seeds, the k96 DATA control column):

======  =======  ====  ==  ================  =========
rung    payload   baud  R   error-free floor  airtime
======  =======  ====  ==  ================  =========
16      k9_r13    50    1   −11 dB@4k         14.6 s
17      k9_r13    50    3   −17 dB@4k         27.1 s
18      k9_r13    25    3   −20 dB@4k         45.8 s
======  =======  ====  ==  ================  =========

These are 40/100-seed decision-grade floors, not the ≥100-seed *shipped* truth
(prd_robust_mode.md §7 sets the final ``snr_floor_db``); a caller must not read them
as final. Evidence class: ``passband-sim`` — this is a channel-sim result, never an
on-air one.

fs-invariance (the 4 kHz calibration discipline)
------------------------------------------------
The waveform is quoted in "dB @ 4 kHz": the FSK floor normalizes noise by ``fs/4000``
(:meth:`NoncoherentFSK.noise_var_for_snr4k`), so the same SNR@4k floor holds at any
``fs`` ≳ a few kHz. The probe ran at fs=2000 for tractable sweeps; the deployed floor
rungs run at fs=4000 (``arq/rate_control.py``). Both reach the same floor — confirmed
by ``test_split_baud.py``'s fs-invariance leg, not assumed.

Interface (so Stage-b can wire this into ``RungLink``)
------------------------------------------------------
Follows the shape of the deleted floor family's ``FloorOTALink``:

* ``transmit(message) -> np.ndarray``            — bits to real passband audio
* ``receive(audio) -> (message, SplitBaudRxInfo)`` — audio to decoded bits + sync
* ``acquire(audio) -> SplitBaudRxInfo``           — sync only (own preamble)
* ``message_bits`` / ``n_symbols`` / ``info_bps`` / ``preamble_samples`` — geometry
* ``noise_var_for_snr4k(snr4k_db, sp)``           — the 4 kHz noise calibration

It carries **no channel LLR** (the payload is a ConvFloorLink;
Chase-on-crawl is gated, prd_robust_mode.md §6.2), so a caller must not expect one.
Own-acquisition only — there is no genie path (CLAUDE.md).
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from functools import lru_cache

import numpy as np
from scipy.fft import next_fast_len
from scipy.signal import hilbert

from fec.known_bits import KnownBits

from .conv_floor_link import ConvFloorLink, ConvFloorLinkConfig
from .fsk_acquisition import FSKAcquirer, make_preamble_pattern
from .fsk_floor import NoncoherentFSK
from .fsk_passband import FSKPassband
from .snr import (SNR_REPORT_TOL_ROBUST_DB, estimate_snr4k_db, fsk_inburst_snr4k,
                  grown_noise_gap, min_report_gap_samples)

__all__ = [
    "SplitBaudConfig",
    "SplitBaudLink",
    "SplitBaudRxInfo",
    "SplitBaudSoft",
    "rung_config",
    "ROBUST_CRAWL_RUNGS",
]


# The split-baud waveform's fixed spectral/preamble geometry, matching the parity
# probe's `Candidate` defaults (f0=300, tone_spacing=120, m=2, L192 preamble at
# pre-baud 24, k9_r13 payload). These are the measured-floor operating point; a rung
# only varies the payload baud, the repetition, and the message length.
_PREAMBLE_SEED = 0xF10012      # the make_preamble_pattern default (the deleted floor family's seed)
_CFO_RANGE_HZ = 60.0           # ± CFO search span (the FSKAcquirer / ±60 Hz design)
_CFO_STEP_HZ = 2.5             # CFO grid step (parabolic-refined below)
_HOP_DIV = 4                   # FSKAcquirer timing windows/symbol (quarter-symbol)
# Coherence bound for the coherent fine-CFO stage (receiver-only; see the class
# docstring's "Why the CFO estimate needed a second stage"). Swept, not picked:
# docs/bench_results/splitbaud_fine_cfo_2026-09-22.md.
_FINE_CFO_BASELINE_S = 0.75
# The acquirer's edge-lock guard (receiver-only defect fix 2026-09-28; `FSKAcquirer`'s
# `min_energy_spread`): a candidate window whose median per-symbol energy is under this
# fraction of its mean holds the burst in only a few symbols and is not a preamble. 0.0 is the
# historical acquirer. Measured: per_rung_preamble_2026-09-28.md "The edge lock".
_ACQ_MIN_ENERGY_SPREAD = 0.25
#: Payload timing search window (``SplitBaudConfig.payload_timing_search``): how far EARLY and
#: late of the preamble-derived origin the payload may arrive through real radios. Measured
#: 2026-10-01: 1.5-3.5 ms early on IC-7300 -> AirSpy / FTX-1F; 5 ms leaves margin.
PAYLOAD_EARLY_MS = 5.0
PAYLOAD_LATE_MS = 1.0
#: Decision-directed coherent retry (`SplitBaudLink.dd_candidates`; B(ii), 2026-10-12): passes,
#: the channel-fit window, and the delay taps the fit spans across the tone comb. The prototype's
#: values as measured (`genie_phase_robust_2026-10-12.md`); untuned (rungs 5/6's ~7-8 Bd payloads
#: put only 2 symbols in the window and gain nothing).
DD_PASSES = 3
DD_WINDOW_S = 0.3
DD_DELAYS_S = np.arange(-1.0, 2.51, 0.5) * 1e-3
#: Segment re-timing (:meth:`SplitBaudLink.segment_retime_soft`, BACKLOG 2u D2): segment length, and the search step as a
#: fraction of a symbol. 4 s is the instrument's segment that showed the bench's slips (`r14_onair_losses_2026-11-29.md`).
SEGMENT_RETIME_S = 4.0
SEGMENT_RETIME_STEPS = 40


@lru_cache(maxsize=None)
def _noise_tone_share(m: int) -> tuple[float, float]:
    """Mean and standard deviation of one symbol's strongest-tone share on noise alone, for ``m`` tones (i.i.d.
    exponential energies), by a fixed-seed Monte Carlo of 200 000 symbols (`SplitBaudLink.payload_presence`)."""
    rng = np.random.default_rng(20261129)
    e = rng.exponential(size=(200_000, int(m)))
    share = e.max(axis=1) / e.sum(axis=1)
    return float(share.mean()), float(share.std())
#: A train block's residual CFO below this is left alone (`SplitBaudLink.dd_candidates`, ``track_cfo``): the block
#: then decodes exactly as today's.
DD_CFO_MIN_HZ = 0.05


def _drift_free_pre_baud(
    pre_baud: float, fs: float, hop_div: int = _HOP_DIV, search: int = 12,
) -> tuple[float, int, int]:
    """Snap ``pre_baud`` so the acquirer's timing grid does not drift.

    The :class:`~modem.fsk_acquisition.FSKAcquirer` hops ``hop = sps // hop_div``
    samples and steps ``wps = sps // hop`` windows per symbol; it is drift-free iff
    ``wps·hop == sps`` (i.e. ``sps`` is a multiple of ``hop``). Otherwise the
    per-symbol origin slips and accumulates over the L-symbol preamble, smearing the
    correlation until a spurious peak inside the short-baud payload wins — the
    throwaway's original ``detect=0.0`` defect (see the module docstring). Searches
    integer ``sps`` values near ``fs/pre_baud``, closest first, for the nearest whose
    rounded ``sps`` satisfies the condition, returning ``(baud, sps, hop)``. Falls
    back to the requested baud (drift present, flagged by the caller) if none found.

    This is the RX repair from ``scripts/run_robust_mode_campaign.py``, lifted
    verbatim so the productionized class reproduces its ``acq_drift == 0`` handoff.
    """
    want_sps = fs / pre_baud
    for d in range(0, search + 1):
        for sps in ({int(round(want_sps)) + d, int(round(want_sps)) - d}):
            if sps < 2 * hop_div:
                continue
            hop = sps // hop_div
            if hop >= 1 and sps % hop == 0:
                return fs / sps, sps, hop
    sps = int(round(want_sps))
    return pre_baud, sps, max(1, sps // hop_div)


@dataclass(frozen=True)
class SplitBaudConfig:
    """One split-baud robust-waveform operating point (one crawl rung).

    Parameters
    ----------
    message_len:
        Information bits per frame (``k``) — the ConvFloorLink payload dimension.
        The crawl DATA block is 96 bits (the parity probe's block); control frames
        ride the same waveform with a shorter payload (prd_robust_mode.md §3).
    payload_baud:
        Payload M-FSK baud (50 for rung-5, 25 for rung-6 — lower baud buys
        processing gain at more airtime, prd_robust_mode.md §2.1).
    repeat:
        Interleaved repetition factor R (time diversity over independent fades).
        R1 → R3 is what takes ``k9_r13`` from −11 to −17/−20 dB.
    conv_code:
        Payload convolutional code, a key into
        :data:`fec.convolutional.STANDARD_POLYS`. ``k9_r13`` (rate-1/3, K=9, dfree
        18) is the shipped choice — the parity probe's winner, 64× cheaper to decode
        than K=15 for a deeper floor (prd_robust_mode.md §2.1 lever 1).
    preamble_len:
        Acquisition preamble length in tone symbols (L192 primary; L96 for the
        shorter-airtime bootstrap variant). Longer = deeper detect floor.
    pre_baud:
        Requested preamble baud (24 Hz, the ±60 Hz L192 preamble design). Snapped to
        a drift-free baud at build time (:func:`_drift_free_pre_baud`).
    m, f0, tone_spacing:
        The M-FSK waveform (see :class:`NoncoherentFSK`). ``m=2`` (BFSK), f0=300,
        tone_spacing=120 — the parity-probe operating point. ``m`` sets the
        **preamble** order; the payload's order is :attr:`payload_m`.
    payload_m:
        Payload M-FSK order, ``None`` meaning "same as ``m``" — which is what every
        shipped crawl rung (16/17/18) is, so their waveform is bit-identical to the one
        measured in ``robust_crawl_floor_confirm.md``. Setting it decouples the payload's
        order from the **acquisition preamble's**, so a higher-rate payload can buy M-ary
        orthogonal signalling's energy efficiency (``fsk_floor`` module docstring: M-ary
        is "the natural throughput extension… a parameter hook") *without touching the
        preamble that carries this project's only `real-HF` evidence* (12 frames bit-exact
        to 8294 km, 2026-09-21). The preamble's pattern, baud, order and tones are
        unchanged by this field, and ``test_split_baud.py`` asserts both halves of that.

        PARKED: measured and passing its kill gate — 56.7 info-bps at a −10.0 dB@4k floor,
        FER 0.070 over 128 seeds on ``ccir_moderate``, own acquisition
        (``docs/bench_results/midladder_split_acq_2026-09-22.md``) — but **no rung on**
        ``arq.rate_control.DEFAULT_LADDER`` **sets it**, so nothing the station runs
        reaches it. The owner gated the *measurement*; the ladder append is a separate
        gate (CLAUDE.md "Research → Solution → Review → Gate → Code"). Driven by
        ``scripts/run_midladder_split_acq.py``; register row ``split_baud_mary_payload``.
        Un-park it in the commit that puts the rung on the ladder, which also has to teach
        :func:`rung_config` to read the code, the payload order and the message length
        from :data:`ROBUST_CRAWL_RUNGS` (it pins ``k9_r13`` and ``m=2`` today).
    payload_tone_spacing:
        Payload M-FSK tone spacing (Hz), ``None`` meaning "same as ``tone_spacing``" — which
        is what every shipped crawl rung is, so their waveform is bit-identical. It exists
        for the same reason as :attr:`payload_m` and is bound by the same wall: ``m`` tones
        from ``f0`` reach ``f0 + spacing·(m−1)``, so at the shipped 120 Hz the payload order
        caps at **m = 8** (top tone 1140 Hz) before Nyquist at ``fs = 4000``.

        The shipped 120 Hz is **2.1× wider than orthogonality needs** at the mid-ladder
        payload baud of 57.143: non-coherent M-FSK tones are orthogonal for
        ``spacing ≥ 1/T ≈ baud`` (``modem/fsk_floor.py``), and widening past that adds *no*
        per-bit diversity for energy detection because the wrong bins hold noise only
        (``floor_mode_rethink.md`` §review). Narrowing the **payload's** spacing to 1/T
        therefore buys tone-comb room for a higher order at **no measured cost** — paired
        over 7 SNRs at 128 seeds, narrowing m=8 from 120 to 57.143 Hz runs 52 vs 50 discordant
        (p = 0.92) and *widening* m=16 from 43 to 86 Hz runs 38 vs 43 (p = 0.66)
        (``docs/bench_results/mary_order_sweep_2026-09-22.md``) — and it must be the
        *payload's* alone, because ``tone_spacing`` is shared with the preamble that carries
        this project's only `real-HF` evidence.

        PARKED with :attr:`payload_m`: no rung on ``arq.rate_control.DEFAULT_LADDER`` sets
        it. Register row ``split_baud_payload_comb``.
    payload_f0:
        Payload lowest tone (Hz), ``None`` meaning "same as ``f0``" — which is what every
        shipped crawl rung is. It exists for one reason, and it is a **spectral** one rather
        than a geometric one.

        :class:`NoncoherentFSK` keys each symbol as ``exp(2*pi*j*f*t/fs)`` with ``t`` restarting
        at 0 every symbol, so the phase steps at each symbol boundary unless every tone
        completes a whole number of cycles in one symbol period — i.e. unless ``f0`` *and*
        ``tone_spacing`` are both integer multiples of ``1/T = fs/sps``. When they are not,
        the boundary step repeats at the baud rate and radiates a **ladder of discrete
        splatter lines at multiples of the baud**, far outside the tone comb, which is what
        actually sets this family's −26 dB occupied width. Measured
        (``docs/bench_results/mary_order_sweep_2026-09-22.md``): the m=8 narrow payload goes
        **1715.8 → 586.9 Hz at −26 dB** from snapping ``payload_f0`` alone, and the m=64 comb
        **3972.7 → 2150.4**, which is the difference between illegal and legal under 47 CFR
        §97.307's 2800 Hz cap. Nothing else moves: the tones stay orthogonal, the per-symbol
        energy is unchanged, and the shift is absorbed by the acquirer's CFO handoff.

        The shipped rungs cannot have it: at ``tone_spacing = 120`` and the crawl bauds,
        ``120·T`` is not an integer, so no ``f0`` makes them continuous — their splatter is
        irreducible without moving the comb.

        PARKED with :attr:`payload_m`. Register row ``split_baud_payload_f0``.
    fs:
        Sample rate (Hz). The waveform is fs-invariant in SNR@4k (module docstring);
        the probe ran fs=2000, the deployed floor rungs fs=4000.
    soft:
        FSK BICM demod metric (``"full"`` log-sum-exp or ``"maxlog"``); ``"full"``
        matches the floor-mode ladder.
    lead_silence_s, tail_silence_s:
        Keying gaps; the lead gap is also the receiver's noise-floor measurement
        window.
    fine_cfo_baseline_s:
        Coherence bound (seconds) on the receiver's coherent fine-CFO stage
        (:class:`~modem.fsk_acquisition.FSKAcquirer`); ``None`` disables it and
        restores the pre-2026-09-22 receiver. **Receiver-only** — the transmitted
        waveform does not depend on it, which is what
        ``test_fine_cfo_leaves_the_transmitted_burst_bit_identical`` asserts.
    acq_min_energy_spread:
        The acquirer's edge-lock guard (``FSKAcquirer.min_energy_spread``): reject a
        candidate preamble window whose median per-symbol energy is under this fraction of
        its mean. ``0.0`` restores the pre-2026-09-28 receiver. **Receiver-only.**
    payload_timing_search:
        Refine the payload's symbol timing before demodulating, over a window from
        ``PAYLOAD_EARLY_MS`` (5 ms) EARLY to ``PAYLOAD_LATE_MS`` (1 ms) late of the
        preamble-derived origin, each end capped at 90% / 10% of a payload symbol: the offset
        that maximises the payload's tone-energy concentration (each symbol's strongest tone
        over its total) wins. ``False`` inherits the preamble's timing, the pre-2026-10-01
        receiver. **Receiver-only.** Why (`RF-bench`, 2026-10-01): the preamble's tones sit at
        300/420 Hz, on the SSB passband's lower edge where group delay is largest, so through real
        radios the payload arrives ~1.5 ms (IC-7300 TX alone) to ~3.5 ms (IC-7300 -> FTX-1F)
        EARLY relative to the preamble -- outside rung 8's tolerance (5 ms symbols), which
        failed 4/4 at +17 dB and decoded 4/4 with the timing corrected. The window is one-sided
        and at most one symbol wide because the metric repeats every symbol: a symmetric window
        on a 5 ms symbol picks the wrong one.
    """

    message_len: int = 96
    payload_baud: float = 50.0
    repeat: int = 1
    conv_code: str = "k9_r13"
    preamble_len: int = 192
    pre_baud: float = 24.0
    m: int = 2
    payload_m: int | None = None
    payload_tone_spacing: float | None = None
    payload_f0: float | None = None
    f0: float = 300.0
    tone_spacing: float = 120.0
    fs: float = 4000.0
    soft: str = "full"
    lead_silence_s: float = 0.2
    tail_silence_s: float = 0.1
    fine_cfo_baseline_s: float | None = _FINE_CFO_BASELINE_S
    acq_min_energy_spread: float = _ACQ_MIN_ENERGY_SPREAD
    payload_timing_search: bool = False


@dataclass
class SplitBaudRxInfo:
    """What the receiver recovered about synchronization (own-acquisition).

    Mirrors the deleted floor family's ``FloorRxInfo`` so a ``RungLink`` consumer sees
    the same shape as the coherent/floor paths.
    """

    cfo_hz: float
    timing: int              # sample index of the preamble start
    metric: float            # acquisition correlation peak (matched/total fraction)
    snr4k_db: float = float("nan")          # gap method, before the burst
    snr4k_inburst_db: float = float("nan")  # inside the payload, on the decoded frame's tones


@dataclass
class SplitBaudSoft:
    """What :meth:`SplitBaudLink.receive_soft` recovers before the trellis runs: the combined
    coded-bit LLRs, the sync diagnostics, and the de-rotated record + payload origin the
    in-burst SNR estimator needs once a message is decoded. Decode it with
    :meth:`SplitBaudLink.decode_soft`, under any a-priori claim or none."""

    llr: np.ndarray
    info: SplitBaudRxInfo
    corrected: np.ndarray
    data_start: int
    noise_var: float = float("nan")   # the variance the LLRs were scaled with (real audio)


class SplitBaudLink:
    """The split-baud robust crawl/control waveform as a complete modem.

    Composes a low-baud FSK acquisition preamble (own tones + acquirer) in front of a
    :class:`~modem.conv_floor_link.ConvFloorLink` payload at a higher, configurable
    baud, and does the two-baud timing→CFO→payload-origin handoff on receive. See the
    module docstring for the design, the RX repair, and the measured floors.

    Why the CFO estimate gained a second stage (defect fix 2026-09-22)
    ------------------------------------------------------------------
    The acquirer's coarse metric is per-symbol tone energy, so its frequency resolution
    is the preamble symbol's matched-filter lobe — ~24 Hz at pre-baud 23.81 — while its
    grid step is 2.5 Hz, an order of magnitude finer than anything it can resolve. The
    accuracy follows the lobe: a standing **0.59–0.91 Hz** median error at every crawl
    rung's own floor. :attr:`SplitBaudConfig.fine_cfo_baseline_s` turns on a coherent
    dechirp against the known preamble, segmented at the coherence time and accumulated
    non-coherently (:meth:`~modem.fsk_acquisition.FSKAcquirer._fine_cfo`), which takes
    that to **0.045–0.060 Hz**. Receiver-only: the emitted burst is byte-for-byte what
    it was, and ``None`` restores the pre-fix receiver exactly.

    It buys **no decodes** — the crawl payload is 25–57 baud, so a residual under a
    hertz is a few percent of a tone lobe, and both arms decode alike from −60 to
    +60 Hz of dial offset (``docs/bench_results/splitbaud_fine_cfo_2026-09-22.md``).
    What it buys is an ``info.cfo_hz`` a caller can believe, and a far shorter tail:
    at rung 6's −20 dB floor the coarse stage's worst case is 54.9 Hz, the whole
    capture range.
    """

    def __init__(self, config: SplitBaudConfig | None = None):
        self.cfg = config or SplitBaudConfig()
        fs = self.cfg.fs

        # --- Payload: a ConvFloorLink at the payload baud (consumed as-is). ---
        # `payload_*`: the payload's order, tone comb and lowest tone, each defaulting to the
        # preamble's so every shipped rung is unchanged. The preamble below always uses
        # `cfg.m`, `cfg.f0` and `cfg.tone_spacing`.
        self.payload_m = int(self.cfg.payload_m or self.cfg.m)
        self.payload_tone_spacing = float(
            self.cfg.tone_spacing if self.cfg.payload_tone_spacing is None
            else self.cfg.payload_tone_spacing)
        self.payload_f0 = float(
            self.cfg.f0 if self.cfg.payload_f0 is None else self.cfg.payload_f0)
        self.payload = ConvFloorLink(ConvFloorLinkConfig(
            message_len=self.cfg.message_len, conv_code=self.cfg.conv_code,
            m=self.payload_m, baud=self.cfg.payload_baud, fs=fs, f0=self.payload_f0,
            tone_spacing=self.payload_tone_spacing, repeat=self.cfg.repeat,
            soft=self.cfg.soft,
        ))
        self.fsk = self.payload.fsk  # payload M-FSK (tones, sps, noise calibration)

        # --- Preamble: a dedicated low-baud FSK, snapped drift-free. ---
        pre_baud, _pre_sps, _hop = _drift_free_pre_baud(self.cfg.pre_baud, fs)
        self.requested_pre_baud = float(self.cfg.pre_baud)
        self.effective_pre_baud = float(pre_baud)
        self._pre_fsk = NoncoherentFSK(
            baud=pre_baud, fs=fs, f0=self.cfg.f0,
            tone_spacing=self.cfg.tone_spacing, m=self.cfg.m,
        )
        # Assert the handoff geometry is drift-free (CLAUDE.md: model asserts against
        # implementation). This is the RX-repair invariant; == 0 for a shipped rung.
        hop = max(1, self._pre_fsk.sps // _HOP_DIV)
        self.acq_timing_grid_drift_samples = (
            self._pre_fsk.sps - (self._pre_fsk.sps // hop) * hop
        )
        self.pattern = make_preamble_pattern(
            self.cfg.m, self.cfg.preamble_len, _PREAMBLE_SEED,
        )
        self.acq = FSKAcquirer(
            self._pre_fsk, self.pattern,
            cfo_range_hz=_CFO_RANGE_HZ, cfo_step_hz=_CFO_STEP_HZ, hop_div=_HOP_DIV,
            fine_cfo_baseline_s=self.cfg.fine_cfo_baseline_s,
            min_energy_spread=self.cfg.acq_min_energy_spread,
        )
        self._pre_tones = self._pre_fsk._tones[self.pattern].reshape(-1)

    # ------------------------------------------------------------------ #
    # Geometry (the RungLink-facing shape).
    # ------------------------------------------------------------------ #
    @property
    def message_bits(self) -> int:
        """Info bits per frame (``k``)."""
        return self.payload.message_bits

    @property
    def n_symbols(self) -> int:
        """Payload M-FSK symbols per frame."""
        return self.payload.n_symbols

    @property
    def info_bps(self) -> float:
        """Net payload information rate (bits/s); excludes preamble/silence overhead.

        This is the ConvFloorLink payload rate, matching the throwaway's
        ``airtime.info_bps``. The *effective* burst rate including the preamble and
        keying silence is lower — a caller sizing airtime should use
        :attr:`total_airtime_s`, the emitter-truth figure the FD1 cross-assert
        (prd_robust_mode.md §8.3) is built on.
        """
        return float(self.payload.info_bps)

    @property
    def preamble_samples(self) -> int:
        """Preamble length in samples (at the *preamble* baud, not the payload)."""
        return self.cfg.preamble_len * self._pre_fsk.sps

    @property
    def payload_samples(self) -> int:
        """Payload length in samples (at the payload baud)."""
        return self.payload.n_symbols * self.fsk.sps

    @property
    def total_airtime_s(self) -> float:
        """Emitted burst airtime (s): lead + preamble + payload + tail.

        Computed from the modulator's actual sample counts — the model asserts
        against the implementation (CLAUDE.md; prd_robust_mode.md §8.3 FD1). This is
        the number a rung's ``frame_airtime_s`` / airtime cap must use.
        """
        fs = self.cfg.fs
        return (self.cfg.lead_silence_s + self.cfg.tail_silence_s
                + self.preamble_samples / fs + self.payload_samples / fs)

    def noise_var_for_snr4k(self, snr4k_db: float, signal_power: float = 1.0) -> float:
        """Complex-baseband noise variance for a target SNR @ 4 kHz (payload FSK)."""
        return self.payload.noise_var_for_snr4k(snr4k_db, signal_power)

    # ------------------------------------------------------------------ #
    # TX / RX.
    # ------------------------------------------------------------------ #
    def transmit(self, message: np.ndarray) -> np.ndarray:
        """``k``-bit message -> keyed real passband audio.

        ``[lead silence | preamble tones (pre-baud) | payload tones (payload baud) |
        tail silence]``, scaled by √2 so ``Re(·)`` carries unit passband power (the
        floor-family convention). The preamble and payload are separate tone streams
        at different bauds, concatenated in the analytic domain before the real cast.
        """
        message = np.asarray(message, dtype=int)
        data = self.payload.modulate(message)
        burst = np.sqrt(2.0) * np.real(np.concatenate([self._pre_tones, data]))
        fs = self.cfg.fs
        lead = np.zeros(int(round(self.cfg.lead_silence_s * fs)))
        tail = np.zeros(int(round(self.cfg.tail_silence_s * fs)))
        return np.concatenate([lead, burst, tail])

    def transmit_train(self, messages) -> np.ndarray:
        """``N`` ``k``-bit messages behind ONE preamble -> keyed real passband audio (the turn layer's block train,
        `docs/reference/prd_turn_layer_2026-11-09.md` §3.3).

        ``[lead | preamble | payload 1 | ... | payload N | tail]``: the payloads follow at the payload period
        (:attr:`payload_samples`), so block ``j`` starts ``j × payload_samples`` after the preamble ends. One block is
        exactly :meth:`transmit`."""
        msgs = [np.asarray(m, dtype=int) for m in messages]
        if not msgs:
            raise ValueError("a train carries at least one block")
        data = np.concatenate([self.payload.modulate(m) for m in msgs])
        burst = np.sqrt(2.0) * np.real(np.concatenate([self._pre_tones, data]))
        fs = self.cfg.fs
        lead = np.zeros(int(round(self.cfg.lead_silence_s * fs)))
        tail = np.zeros(int(round(self.cfg.tail_silence_s * fs)))
        return np.concatenate([lead, burst, tail])

    def train_soft(self, first: "SplitBaudSoft", start: int) -> "SplitBaudSoft":
        """Block ``j`` of a train, demodulated at ``start`` from the acquisition :meth:`receive_soft` made for the
        first: the same de-rotated record, CFO and noise variance, no second preamble search."""
        nsamp = self.payload_samples
        rx = first.corrected[start:start + nsamp]
        if rx.size < nsamp:
            rx = np.concatenate([rx, np.zeros(nsamp - rx.size)])
        return SplitBaudSoft(llr=self.payload.coded_llr(rx, first.noise_var), info=first.info,
                             corrected=first.corrected, data_start=int(start), noise_var=first.noise_var)

    def track_offset(self, corrected: np.ndarray, start: int, window: int) -> int:
        """The timing metric's best offset within ``±window`` samples of a train block's chained origin.

        Tracks the two clocks' drift block by block (§3.3 of the turn-layer PRD). The window is the drift's physical
        bound, a few samples, never half a symbol: the metric repeats every symbol, so a wider search finds the alias
        a symbol away once the lag passes half of one (measured: rung 8 at +100 ppm, the fifth block 10.5 samples late
        of 20 went to −9). Within the bound a fade's wrong pick costs less than the decoder tolerates (it decodes a
        block 0.43 of a symbol late on a clean channel). Ties keep zero."""
        sps = int(self.fsk.sps)
        n_sym = int(self.payload.n_symbols)
        nsamp = n_sym * sps
        best, best_m = 0, -np.inf
        for off in sorted(range(-int(window), int(window) + 1), key=abs):
            a = start + off
            if a < 0:
                continue
            seg = corrected[a:a + nsamp]
            if seg.size < nsamp:
                seg = np.concatenate([seg, np.zeros(nsamp - seg.size, dtype=complex)])
            e = self.fsk.tone_energies(seg, n_sym)
            m = float(e.max(axis=1).sum() / (e.sum() + 1e-30))
            if m > best_m + 1e-12:
                best, best_m = off, m
        return best

    def retime_train_soft(self, soft: "SplitBaudSoft") -> "SplitBaudSoft | None":
        """A train block re-timed after a failed CRC: the shipped early window widened by half a symbol each way,
        because a later block's error is the clock's accumulated drift as well as the passband's group delay
        (§3.3). ``None`` when the search keeps the origin where it was."""
        sps = int(self.fsk.sps)
        off = self._payload_timing_offset(soft.corrected, soft.data_start, extra_samples=sps // 2)
        if off == 0:
            return None
        return self.train_soft(soft, soft.data_start + off)

    def acquire(self, audio: np.ndarray) -> SplitBaudRxInfo:
        """Recover ``(timing, CFO)`` from the low-baud tone preamble (own preamble)."""
        r = self.acq.acquire(_analytic(audio))
        return SplitBaudRxInfo(cfo_hz=r.cfo_hz, timing=r.timing, metric=r.metric)

    def receive(
        self, audio: np.ndarray, noise_var: float | None = None,
        known: KnownBits | None = None,
    ) -> tuple[np.ndarray, SplitBaudRxInfo]:
        """Recorded real audio -> ``(decoded k-bit message, sync diagnostics)``.

        The two-baud handoff (the RX repair): the preamble acquires ``(timing, CFO)``
        at *its* baud; the payload demod origin is the preamble end
        (``timing + preamble_samples``) and the CFO — a baud-independent Hz offset —
        is applied directly to de-rotate the whole record before slicing the payload
        at its own baud. Noise variance is measured from the lead-silence gap unless
        supplied. A frame that overruns the recording is zero-padded and decoded
        (a lost frame the link layer retransmits), not raised on.

        ``known`` is the link layer's a-priori knowledge of the ``k`` payload bits
        (:class:`fec.known_bits.KnownBits`), passed to the payload's trellis. It is
        receiver-side only — the transmitted burst is bit-identical with or without it —
        so it changes no wire format and needs no agreement with the peer
        (docs/reference/prior_art_phy.md §4). ``None`` is the shipped decode, bit-identical.

        This is :meth:`receive_soft` followed by :meth:`decode_soft`; the split exists so a
        paired measurement can demodulate once and decode under several claims.
        """
        return self.decode_soft(self.receive_soft(audio, noise_var), known=known)

    def receive_soft(
        self, audio: np.ndarray, noise_var: float | None = None,
    ) -> "SplitBaudSoft":
        """Everything :meth:`receive` does BEFORE the trellis: acquire, de-rotate, slice the
        payload, demodulate to combined coded-bit LLRs. Independent of any a-priori claim."""
        audio = np.asarray(audio, dtype=float)
        analytic = _analytic(audio)
        r = self.acq.acquire(analytic)
        info = SplitBaudRxInfo(cfo_hz=r.cfo_hz, timing=r.timing, metric=r.metric)
        info.snr4k_db = self._estimate_snr(audio, info.timing)
        corrected = _derotate_analytic(analytic, info.cfo_hz, self.cfg.fs)
        data_start = info.timing + self.preamble_samples
        nsamp = self.payload_samples
        if self.cfg.payload_timing_search:
            data_start += self._payload_timing_offset(corrected, data_start)
        if noise_var is None:
            noise_var = self._measure_noise(audio, info.timing)
        rx = corrected[data_start:data_start + nsamp]
        if rx.size < nsamp:
            rx = np.concatenate([rx, np.zeros(nsamp - rx.size)])
        return SplitBaudSoft(llr=self.payload.coded_llr(rx, noise_var), info=info,
                             corrected=corrected, data_start=data_start,
                             noise_var=float(noise_var))

    def decode_soft(
        self, soft: "SplitBaudSoft", known: KnownBits | None = None,
    ) -> tuple[np.ndarray, SplitBaudRxInfo]:
        """The trellis half of :meth:`receive`: decode the LLRs under ``known`` (or none) and
        measure the in-burst SNR on the decoded message's tones. Returns a fresh ``info`` per
        call so several claims decoded from one :class:`SplitBaudSoft` do not share state."""
        message = self.payload.decode_llr(soft.llr, known=known)
        return message, self.info_for(soft, message)

    def info_for(self, soft: "SplitBaudSoft", message: np.ndarray) -> SplitBaudRxInfo:
        """A fresh copy of ``soft``'s sync diagnostics with the in-burst SNR measured on the tones
        ``message`` re-encodes to (the decoded frame, whichever decoder produced it)."""
        info = replace(soft.info)
        # In-burst SNR on the tones the decoded message re-encodes to (:func:`modem.snr.
        # fsk_inburst_snr4k`); the link layer reports it only for a CRC-valid frame. The payload
        # decoder's variance is not taken from it: for M=2 the BICM LLR is linear in the tone
        # energies and soft Viterbi is scale-invariant, so no variance changes a crawl decode.
        r = fsk_inburst_snr4k(soft.corrected, soft.data_start,
                              self.payload.symbol_tones(message),
                              sps=self.fsk.sps, tone_hz=self.fsk.tone_hz, audio_fs=self.cfg.fs)
        info.snr4k_inburst_db = float("nan") if r is None else float(r.snr4k_db)
        return info

    def retime_soft(self, soft: "SplitBaudSoft", audio: np.ndarray,
                    noise_var: float | None = None) -> "SplitBaudSoft | None":
        """The same acquired frame, its payload re-timed by the timing search.

        Reuses ``soft``'s acquisition and de-rotation (no second preamble search) and returns
        the payload re-sliced at :meth:`_payload_timing_offset`'s choice, or ``None`` when that
        is where it already was. For a caller that decodes with the preamble's timing first
        and re-times only a frame that failed its CRC (``arq.phy.RungLink``), so a frame the
        shipped timing decodes is never touched (`RF-bench` 2026-10-01; see
        ``SplitBaudConfig.payload_timing_search``)."""
        off = self._payload_timing_offset(soft.corrected, soft.data_start)
        if off == 0:
            return None
        start = soft.data_start + off
        nsamp = self.payload_samples
        if noise_var is None:
            noise_var = self._measure_noise(np.asarray(audio, dtype=float), soft.info.timing)
        rx = soft.corrected[start:start + nsamp]
        if rx.size < nsamp:
            rx = np.concatenate([rx, np.zeros(nsamp - rx.size)])
        return SplitBaudSoft(llr=self.payload.coded_llr(rx, noise_var), info=soft.info,
                             corrected=soft.corrected, data_start=start,
                             noise_var=float(noise_var))

    def segment_retime_soft(self, soft: "SplitBaudSoft") -> "SplitBaudSoft | None":
        """The same acquired frame, its payload re-timed segment by segment (BACKLOG 2u D2, owner GO 2026-11-29).

        Continuous symbol timing, as every FSK modem tracks it (ARDOP's per-symbol timing, `design.md` §3.4), here as a
        retry: each :data:`SEGMENT_RETIME_S` segment is sliced at the offset, within half a symbol of the previous
        segment's, that maximises its strongest-tone share, so a capture slip mid-frame (the bench's 1024-sample drops:
        a third of rung 14's symbol, `r14_onair_losses_2026-11-29.md`) is followed instead of mistiming every later
        symbol. The metric repeats every symbol, so only a slip's sub-symbol part is recovered: rungs whose symbols are
        long against a slip (14, 4, 5, 6) gain, short-symbol rungs cannot. ``None`` when no segment moved."""
        corrected, start = soft.corrected, int(soft.data_start)
        sps = int(self.fsk.sps)
        n_sym = int(self.payload.n_symbols)
        seg = max(8, int(round(SEGMENT_RETIME_S * float(self.fsk.effective_baud))))
        step = max(1, sps // SEGMENT_RETIME_STEPS)
        half = sps // 2
        out = np.zeros(n_sym * sps, dtype=corrected.dtype)
        off, moved = 0, False
        for s0 in range(0, n_sym, seg):
            k = min(seg, n_sym - s0)
            base = start + s0 * sps
            best, best_m = off, -np.inf
            for d in sorted(range(-half, half + 1, step), key=abs):
                a = base + off + d
                if a < 0:
                    continue
                x = corrected[a:a + k * sps]
                if x.size < k * sps:
                    x = np.concatenate([x, np.zeros(k * sps - x.size, dtype=corrected.dtype)])
                e = self.fsk.tone_energies(x, k)
                m = float(e.max(axis=1).sum() / (e.sum() + 1e-30))
                if m > best_m + 1e-12:
                    best, best_m = off + d, m
            moved = moved or best != 0
            off = best
            a = base + off
            x = corrected[max(0, a):max(0, a) + k * sps]
            out[s0 * sps:s0 * sps + x.size] = x
        if not moved:
            return None
        # ``corrected`` is the re-sliced payload itself (``data_start`` 0), so :meth:`info_for` measures the in-burst SNR
        # on aligned symbols: on the original stream after a slip it read -21 dB@4k for a -12 dB frame.
        return SplitBaudSoft(llr=self.payload.coded_llr(out, soft.noise_var), info=soft.info,
                             corrected=out, data_start=0, noise_var=float(soft.noise_var))

    def dd_candidates(self, soft: "SplitBaudSoft", message: np.ndarray,
                      known: KnownBits | None = None, passes: int = DD_PASSES, track_cfo: bool = False):
        """Decision-directed coherent re-decodes of a frame: yields the message after each pass.

        Each pass re-encodes the current decision to its tones and fits the channel across the
        tone comb (:meth:`NoncoherentFSK.dd_channel`). It then re-detects coherently
        (:meth:`NoncoherentFSK.coherent_llr`) and runs the payload's own de-interleave, repeat
        combining and trellis. The first pass starts from ``message``, normally the shipped
        decode even when it failed its CRC.
        For a caller that accepts a candidate only on a valid frame CRC and stops there
        (``arq.phy.RungLink.robust_dd_retry``), so a frame the shipped decode delivers is never
        touched. As a drop-in decode it loses frames (22 of 786 on the real-HF corpus); as that
        fallback it gained 17% (`dd_robust_corpus_2026-10-12.md`).

        The matched filter runs on the analytic signal of the de-rotated record, so the noise of
        one output is ``2 * noise_var * sps``. ``noise_var`` is the soft's own, measured from the
        lead gap. A soft without one falls back to the in-burst off-tone bins."""
        fsk, pay = self.fsk, self.payload
        sps = fsk.sps
        ns = int(pay.n_symbols)
        seg = _analytic(soft.corrected)[soft.data_start:soft.data_start + ns * sps]
        if seg.size < ns * sps:
            seg = np.concatenate([seg, np.zeros(ns * sps - seg.size)])
        r = seg.reshape(ns, sps) @ fsk._ref.T
        if np.isfinite(soft.noise_var) and soft.noise_var > 0:
            n0 = 2.0 * soft.noise_var * sps
        else:
            e = np.abs(r) ** 2
            n0 = float((e.sum() - e.max(axis=1).sum()) / max(1, e.size - ns)) or 1.0
        dec = np.asarray(message, dtype=int)
        if track_cfo:
            r = self._remove_residual_cfo(r, pay.symbol_tones(dec)[:ns])
        for _ in range(int(passes)):
            h = fsk.dd_channel(r, pay.symbol_tones(dec)[:ns], DD_DELAYS_S, DD_WINDOW_S)
            dec = pay.decode_llr(pay.combine_tx_llr(fsk.coherent_llr(r, h, n0)), known=known)
            yield np.asarray(dec, dtype=int)

    def residual_cfo_hz(self, r: np.ndarray, tones: np.ndarray) -> float:
        """A block's residual CFO from the decision-directed channel fit (`docs/reference/prd_turn_layer_2026-11-09.md`
        §3.3, BACKLOG 2g): the fitted channel's phase advance between fits one window apart, summed over the tone comb.

        A train's later blocks inherit the preamble's CFO estimate, so a drifting offset (a ±1 Hz/min ramp is 0.9 Hz by
        the third 34-baud block of rung 7) is uncorrected there. The non-coherent first pass cannot see it; the coherent
        retry fits the channel over a 0.3 s box and loses it (1.7 rad across the box at 0.9 Hz), which is F1's
        later-block loss on the CFO-ramp arms. Unambiguous to ±1 / (2 · window), 1.7 Hz."""
        fsk = self.fsk
        h = fsk.dd_channel(r, tones, DD_DELAYS_S, DD_WINDOW_S)
        lag = max(1, int(round(DD_WINDOW_S * fsk.effective_baud)))
        if h.shape[0] <= lag:
            return 0.0
        q = np.sum(np.conj(h[:-lag]) * h[lag:])
        return float(np.angle(q) / (2.0 * np.pi * lag / fsk.effective_baud))

    def _remove_residual_cfo(self, r: np.ndarray, tones: np.ndarray) -> np.ndarray:
        """``r`` de-rotated by its residual CFO (:meth:`residual_cfo_hz`), or ``r`` unchanged below ``DD_CFO_MIN_HZ``."""
        df = self.residual_cfo_hz(r, tones)
        if abs(df) < DD_CFO_MIN_HZ:
            return r
        n = np.arange(r.shape[0])
        return r * np.exp(-2j * np.pi * df * n / self.fsk.effective_baud)[:, None]

    # ------------------------------------------------------------------ #
    def _payload_timing_offset(self, corrected: np.ndarray, data_start: int, extra_samples: int = 0) -> int:
        """Samples to add to the preamble-derived payload origin (see ``SplitBaudConfig.payload_timing_search``).
        ``extra_samples`` widens the window by that much each way (a train block, :meth:`retime_train_soft`).

        Non-coherent MFSK symbol timing: a misaligned symbol leaks energy into its neighbours'
        tones, so the fraction of each symbol's energy in its strongest tone peaks at the true
        timing. Summed over the whole payload, it needs no knowledge of the bits. Ties keep the
        offset nearest zero, so a flat metric (no signal) leaves the timing where it was."""
        fs = float(self.cfg.fs)
        sps = int(self.fsk.sps)
        lo = -min(int(round(PAYLOAD_EARLY_MS * fs / 1000.0)), int(0.9 * sps)) - int(extra_samples)
        hi = min(int(round(PAYLOAD_LATE_MS * fs / 1000.0)), int(0.1 * sps)) + int(extra_samples)
        step = max(1, sps // 40)
        n_sym = int(self.payload.n_symbols)
        nsamp = n_sym * self.fsk.sps
        best, best_m = 0, -np.inf
        for off in sorted(range(lo, hi + 1, step), key=abs):
            a = data_start + off
            if a < 0:
                continue
            seg = corrected[a:a + nsamp]
            if seg.size < nsamp:
                seg = np.concatenate([seg, np.zeros(nsamp - seg.size, dtype=complex)])
            e = self.fsk.tone_energies(seg, n_sym)
            m = float(e.max(axis=1).sum() / (e.sum() + 1e-30))
            if m > best_m + 1e-12:
                best, best_m = off, m
        return best

    def payload_presence(self, audio: np.ndarray) -> float:
        """How surely a payload of this link's geometry is on the air in ``audio``, whether or not it decodes: the
        z-score of its symbols' mean strongest-tone share (each symbol's largest tone energy over its total) against
        that share's distribution on noise alone, at the acquired timing (BACKLOG 2u D4).

        On noise the M tone energies of a symbol are i.i.d. exponential, so the share has a fixed mean and spread for
        each M (:func:`_noise_tone_share`); a payload concentrates each symbol's energy in one tone, at any timing
        error short of a whole symbol, so a frame a capture slip left undecodable still reads far above noise
        (`r14_onair_losses_2026-11-29.md`: rung 14 at -12 dB@4k, contrast 1.4-1.6 through its slips). About 0 on
        noise; the receiver's threshold is its caller's."""
        analytic = _analytic(np.asarray(audio, dtype=float))
        r = self.acq.acquire(analytic)
        corrected = _derotate_analytic(analytic, r.cfo_hz, self.cfg.fs)
        start = int(r.timing) + self.preamble_samples
        start += self._payload_timing_offset(corrected, start)
        n_sym = int(self.payload.n_symbols)
        nsamp = n_sym * self.fsk.sps
        seg = corrected[max(0, start):max(0, start) + nsamp]
        if seg.size < nsamp:
            seg = np.concatenate([seg, np.zeros(nsamp - seg.size, dtype=corrected.dtype)])
        e = self.fsk.tone_energies(seg, n_sym)
        tot = e.sum(axis=1)
        live = tot > 0
        if not live.any():
            return 0.0
        share = e[live].max(axis=1) / tot[live]
        mu, sd = _noise_tone_share(int(e.shape[1]))
        return float((share.mean() - mu) / (sd / np.sqrt(share.size)))

    def _measure_noise(self, audio: np.ndarray, timing: int) -> float:
        """Real-audio noise variance from the leading silence gap (noise only).

        The payload-baud ``sps`` sets the guard margins (the payload is what the
        variance scales), matching the floor family's noise measure. The gap is the lead
        silence this link transmits (``cfg.lead_silence_s``), grown backwards while it stays
        consistent with it (:func:`modem.snr.grown_noise_gap`): a previous burst's tail in a
        streaming span is not noise.
        """
        sps = self.fsk.sps
        gap = audio[grown_noise_gap(audio, timing, lead_silence_s=self.cfg.lead_silence_s,
                                    audio_fs=self.cfg.fs, edge_guard=sps,
                                    noise_band_hz=FSKPassband(self.fsk).occupied_bw_hz())]
        if gap.size < sps:
            return float(np.mean(audio ** 2)) or 1.0
        return float(np.mean(gap ** 2))

    def _estimate_snr(self, audio: np.ndarray, timing: int) -> float:
        """SNR @ 4 kHz from the leading gap vs a burst slice (accurate ≳ 0 dB only).

        Returns NaN when there is too little leading silence to trust the estimate —
        the guard a link-layer telemetry path needs (CLAUDE.md open question: the
        station must not report a fabricated SNR). The burst slice spans preamble +
        payload; the noise slice is the ``cfg.lead_silence_s`` lead this link transmits, grown
        backwards while consistent with it (:func:`modem.snr.grown_noise_gap`, preamble-symbol
        guard), so a detectable previous burst's tail in front of it is never counted as noise.
        """
        pre_sps = self._pre_fsk.sps
        pay_sps = self.fsk.sps
        if timing < 4 * pre_sps:
            return float("nan")
        burst_lo = timing + self.preamble_samples
        burst_hi = min(audio.size, burst_lo + self.payload_samples)
        if burst_hi - burst_lo < 4 * pay_sps:
            return float("nan")
        # N0 in the PAYLOAD tone band, not assumed flat to Nyquist (P2 2.11). The payload
        # baud is the higher of the two, so its band contains the preamble's; the burst
        # slice spans both. ~+1 dB at fs 4000 against +9.5 dB on the coherent rungs.
        band = FSKPassband(self.fsk).occupied_bw_hz()
        noise = grown_noise_gap(audio, timing, lead_silence_s=self.cfg.lead_silence_s,
                                audio_fs=self.cfg.fs, edge_guard=pre_sps, noise_band_hz=band)
        if noise.stop - noise.start < pre_sps:
            return float("nan")
        # A gap too short to support the report reports nothing (:func:`modem.snr.
        # min_report_gap_samples`, robust tolerance): 111-130 ms statistically, clamped to the 108 ms
        # guarded lead, so the recording must hold the whole 0.2 s lead. `_measure_noise` (the
        # demodulator's variance) is not gated.
        if noise.stop - noise.start < min_report_gap_samples(
                noise_band_hz=band, audio_fs=self.cfg.fs, tol_db=SNR_REPORT_TOL_ROBUST_DB,
                lead_silence_s=self.cfg.lead_silence_s, edge_guard=pre_sps):
            return float("nan")
        return estimate_snr4k_db(audio, noise, slice(burst_lo, burst_hi), self.cfg.fs,
                                 noise_band_hz=band)


# =========================================================================== #
# The shipped crawl rungs (prd_robust_mode.md §4.1) as named configs.
# =========================================================================== #
# rung -> waveform parameters and ``design_snr_db``: the SNR@4k each waveform was DESIGNED at
# (decision-grade parity-probe points; the preamble rule of gate 9 sizes the preamble there).
# It is not the rung's floor. The one floor per rung is the ladder's `snr_floor_db`
# (`arq.rate_control`), the measured FER <= 0.10 crossing (ladder consistency programme B,
# 2026-10-11); `modem` cannot import `arq`, so the two names keep the two facts apart.
ROBUST_CRAWL_RUNGS: dict[int, dict] = {
    # Rung 4's preamble is L48, not L192, since owner gate 9 (2026-09-28): "the preamble is
    # sized per rung -- the shortest with P(acquire) >= 0.98 at the rung's own declared floor".
    # Measured on the shipped receiver, ccir_moderate + 8 Hz, own acquisition, 640 pooled seeds at
    # -11.0 dB@4k: P(acquire) 0.991 (T7's noise-calibrated threshold) / 0.984 (timing within a
    # quarter preamble symbol), FER 0.048 against L192's 0.017 (paired 31:11, p = 0.003 -- a real
    # cost, still inside the floor's FER <= 0.10), key-down 14.604 -> 8.556 s (-41%), so 1.65x the
    # delivered frames per keyed second. On air (2026-09-27, 15 m) L48 tied L192 6/16 vs 4/16.
    # `docs/bench_results/per_rung_preamble_2026-09-28.md`. L192 stays flyable as "16-L192".
    4: {"payload_baud": 50.0, "repeat": 1, "preamble_len": 48,
         "design_snr_db": -11.0, "name": "robust-crawl-establish"},
    # Rung 5 re-pointed 2026-10-11 (ladder consistency programme step 5, adopted on its pre-written
    # falsifier): from the original 120 Hz phase-stepping BFSK payload (50 Bd, R3, 5.13 bps) to the
    # 1/T comb every other data rung flies -- 16-FSK at 4000/480 = 8.33 Bd, R1, phase-continuous
    # (f0 = 36/T = 300 Hz), behind the same L192 preamble: 10.26 bps, 17.72 s key-down. Measured
    # (`passband-sim`, ccir_moderate + 8 Hz, own acquisition, 128 paired seeds): FER 0.047 at -17.5
    # and 0.102 at -18.0 dB@4k against the old geometry's 0.156 / 0.227 (McNemar p = 0.007 / 0.014);
    # -26 dB width 619 Hz, rung 4's. `docs/bench_results/rung17_repoint_2026-10-11.md`. The old
    # geometry stays decodable for the corpus as "17-b50" (`scripts/arm_link.py`).
    5: {"payload_baud": 4000.0 / 480.0, "repeat": 1, "preamble_len": 192,
         "conv_code": "k9_r13", "payload_m": 16,
         "payload_tone_spacing": 4000.0 / 480.0, "payload_f0": 36 * 4000.0 / 480.0,
         "design_snr_db": -17.5, "name": "robust-crawl-deep"},
    # Rung 6's preamble is L384 since owner gate 2026-09-28 (the per-rung rule applied): its own
    # L192 acquires only 0.951 at its -20.0 dB floor (384 seeds), under the rule's 0.98; L384
    # acquires 1.000 and cuts FER 0.055 -> 0.013 (paired 5:21, p = 0.002). Key-down 45.804 ->
    # 53.868 s, still inside the 64 s robust cap; the 232-bit deep CONNECT on this rung grows
    # 94.764 -> 102.828 s. `per_rung_preamble_2026-09-28.md`. L192 flies as "18-L192".
    #
    # RE-POINTED 2026-10-02 (owner gate) at P9's like-for-like candidate
    # `pre-r18air-L384-m8-R2` (`p9_constant_airtime_2026-09-28.md`): the same 96-bit block, the
    # same L384 m=2 preamble (bit-identical), the same k9_r13 code -- the PAYLOAD changes from
    # m=2 R3 at 25 baud to m=8 R2 at 4000/564 = 7.09 baud (141 ms symbols), tones at exactly 1/T
    # and f0 = 43/T, so the comb is phase-continuous. passband-sim, ccir_moderate + 8 Hz, own
    # acquisition: FER 0.062 at -22.5 dB@4k over 128 seeds, where the m=2 R3 payload read 0.750;
    # key-down 53.87 -> 45.76 s; info rate 2.56 -> 3.27 bps; -26 dB width 423 -> 643 Hz (the
    # preamble's splatter). RF-bench 2026-10-01: 9/12 vs 6/12 at -21.8 dB
    # (`preamble_ab_bench_2026-10-01.md`). Re-pointed rather than appended: a deeper, faster
    # rung 10 would leave this one dominated and never selected (P8's rung-7 precedent). The
    # old geometry flies as "18-m2" for the on-air A/B; the 2026-09-21..28 rung-6 corpus is that
    # waveform, not this one.
    6: {"payload_baud": 4000.0 / 564.0, "repeat": 2, "preamble_len": 384,
         "conv_code": "k9_r13", "payload_m": 8,
         "payload_tone_spacing": 4000.0 / 564.0, "payload_f0": 43 * 4000.0 / 564.0,
         "design_snr_db": -22.5, "name": "robust-crawl-hold"},
    # --- WS-P mid-ladder rung, appended 2026-09-22 (measured:
    # docs/bench_results/midladder_split_acq_2026-09-22.md). SAME L192 m=2 preamble as
    # 16/17/18 -- the only component in this project with `real-HF` evidence, and it is
    # bit-identical here -- in front of a FASTER, M-ARY payload. 56.68 bps at a -10.0 dB@4k
    # floor on ccir_moderate, FER 0.070, own acquisition, 128 seeds. 3.7x rung 4 across
    # -6..-10 dB, which is the band VARA actually operates in (their real-world 180-600 bps
    # is levels 3-4 at -10.9/-7.7 dB).
    #
    # It is the first rung to set `conv_code` and `payload_m` rather than inherit them: the
    # winning lever was the payload's FSK ORDER (m=2 -> m=4 alone measured 4 dB at identical
    # code, block, rate and airtime), not any of payload_baud / conv_code / repeat /
    # message_len, all four of which were swept and all four of which failed the gate.
    7: {"payload_baud": 4000.0 / 117.0, "repeat": 1, "preamble_len": 192,
         "conv_code": "k9_r13", "payload_m": 32,
         "payload_tone_spacing": 4000.0 / 117.0, "payload_f0": 307.6923076923077,
         "design_snr_db": -11.0, "name": "robust-mid-57bps"},
    # --- WS-P mid-ladder rungs 8/9, APPENDED 2026-09-23 on an explicit owner gate.
    # These fill the ladder's largest structural hole: before them NOTHING sat between
    # rung 3 (669.4 bps, floor +0.0 dB@4k) and rung 7 (56.5, -11.0) -- an 11.8x rate
    # cliff across 11 dB, and the band every real path this campaign has flown lives in.
    #
    # Measured on the bench 2026-09-22 (`mid_ladder_mary_2026-09-22.md`) and then FLOWN
    # 2026-09-23 before this gate was taken: both decoded bit-exact at taiwan, 2068 km,
    # 21.080 MHz, in a session where rung 4 put the path at +1.1 dB@4k -- so mid-200-m8
    # landed ~3 dB above its -2.0 floor and mid-100-m8 ~8 dB above its -7.0, exactly as
    # the bench predicted. They share the L192 m=2 preamble with 16/17/18/19, which is
    # the only component in this project carrying `real-HF` evidence.
    #
    # APPENDED, never inserted: `Frame.rate_idx` is 5 bits of header indexing this list,
    # so every index 0-19 keeps its meaning and an older peer still decodes them
    # correctly. See test_ladder_order_is_pinned_because_rate_idx_travels_on_the_wire.
    8: {"payload_baud": 200.0, "repeat": 1, "preamble_len": 192,
         "conv_code": "k9_r13", "payload_m": 8,
         "payload_tone_spacing": 200.0, "payload_f0": 400.0,
         "design_snr_db": -2.0, "name": "robust-mid-198bps"},
    9: {"payload_baud": 100.0, "repeat": 1, "preamble_len": 192,
         "conv_code": "k9_r13", "payload_m": 8,
         "payload_tone_spacing": 100.0, "payload_f0": 300.0,
         "design_snr_db": -7.0, "name": "robust-mid-99bps"},
    # --- Rung 14, the deep data rung, APPENDED 2026-10-14 (owner gate; BACKLOG P9,
    # `prd_deep_data_2026-10-13.md`). Rung 7's waveform at HALF the keying rate: 32-FSK at
    # 4000/234 = 17.09 Bd, the tone spacing tracking it (1/T), f0 307.69 Hz = 18 whole cycles per
    # symbol, the same L192 preamble and k9_r13 code. FST4's construction (only the keying rate
    # changes) holds at k = 972: Step 0 measured the floor 3.12 dB below rung 7's (-15.27 dB@4k
    # with the DD retry on `moderate`, `sim`), carrying 20.7 bps of user payload in a 42.8 s
    # key-down, where rungs 4-6 carry about 1 byte per frame.
    14: {"payload_baud": 4000.0 / 234.0, "repeat": 1, "preamble_len": 192,
         "conv_code": "k9_r13", "payload_m": 32,
         "payload_tone_spacing": 4000.0 / 234.0, "payload_f0": 307.6923076923077,
         "design_snr_db": -14.4, "name": "robust-deep-28bps"},
}


def rung_config(
    rung: int, *, message_len: int = 96, fs: float = 4000.0,
    base: SplitBaudConfig | None = None,
) -> SplitBaudConfig:
    """Build the :class:`SplitBaudConfig` for a shipped crawl rung (16/17/18).

    ``rung`` selects the payload baud / repetition / preamble length from
    :data:`ROBUST_CRAWL_RUNGS` (the parity frontier). ``message_len`` and ``fs`` are
    the caller's (crawl DATA is 96 bits; the deployed floor rungs run fs=4000). Pass
    ``base`` to override the fixed waveform geometry (m/f0/tone_spacing/soft/silence).
    """
    if rung not in ROBUST_CRAWL_RUNGS:
        raise ValueError(
            f"unknown robust crawl rung {rung!r}; available: "
            f"{sorted(ROBUST_CRAWL_RUNGS)}"
        )
    spec = ROBUST_CRAWL_RUNGS[rung]
    cfg = base or SplitBaudConfig()
    # `conv_code` and `payload_m` are read FROM THE SPEC since 2026-09-22 rather than pinned.
    # They defaulted to k9_r13 and the preamble's own `m` while 16/17/18 were the only rungs,
    # and rung 7 is the first to vary the payload's FSK order -- which is the lever that
    # carried it (see the table above). The defaults below reproduce 16/17/18 EXACTLY, which
    # `modem/tests/test_split_baud.py` asserts byte-for-byte.
    return replace(
        cfg, message_len=message_len, fs=fs,
        payload_baud=spec["payload_baud"], repeat=spec["repeat"],
        preamble_len=spec["preamble_len"], pre_baud=24.0,
        conv_code=spec.get("conv_code", "k9_r13"),
        payload_m=spec.get("payload_m", cfg.payload_m),
        payload_tone_spacing=spec.get("payload_tone_spacing", cfg.payload_tone_spacing),
        payload_f0=spec.get("payload_f0", cfg.payload_f0),
    )


# =========================================================================== #
# Analytic-signal helpers (once shared with FloorOTALink; kept local so this module
# consumes only ConvFloorLink / FSKAcquirer from the modem core).
# =========================================================================== #
def _analytic(audio: np.ndarray) -> np.ndarray:
    """Analytic signal, Hilbert-FFT padded to a fast length (the floor family's convention).

    ``scipy.signal.hilbert`` FFTs at the exact length; a floor-mode burst is millions
    of samples with awkward factors, ~6× slower than padding to ``next_fast_len``.
    """
    x = np.asarray(audio, dtype=float)
    return hilbert(x, N=next_fast_len(x.size))[: x.size]


def _derotate_analytic(analytic: np.ndarray, cfo_hz: float, fs: float) -> np.ndarray:
    """Remove a real-passband CFO from a precomputed analytic signal.

    Multiply by ``exp(−j2π·cfo·t)`` and take the real part (the CFO-corrected real
    audio). A CFO is a Hz offset, so this is baud-independent — the same correction
    the preamble estimated applies unchanged to the payload (the two-baud handoff).
    """
    if cfo_hz == 0.0:
        return np.real(analytic)
    t = np.arange(analytic.size)
    return np.real(analytic * np.exp(-2j * np.pi * cfo_hz * t / fs))
