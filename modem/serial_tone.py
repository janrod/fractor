"""Serial-tone BPSK modem with training preamble + midambles + RLS-DFE.

This is the Phase 1 baseline modem (docs/design.md §7 Phase 1), in the
MIL-STD-188-110 / STANAG-4285 *style*: a single-carrier serial waveform where a
substantial fraction of the transmitted symbols are known training, kept there
so the RLS-DFE can stay locked onto a channel that is moving under it
(docs/design.md §4.2 — "roughly half the transmitted symbols are training").

Frame structure
---------------
    [ preamble (known) ] [ data | midamble | data | midamble | ... ]

with ``data_block`` unknown data symbols between each ``midamble_len``-symbol
known midamble. The preamble seeds equalizer convergence; the midambles are the
periodic re-training that lets the RLS-DFE track fading between them. Known
symbols are a fixed BPSK PN sequence (reproducible from a seed), so the receiver
regenerates them without side information.

Scope / honesty (docs/design.md §7 Phase 1)
-------------------------------------------
* This is **not** a bit-exact MIL-STD-188-110A waveform — the training patterns,
  symbol rate, and interleaver are not the standard's. It is the same *class* of
  serial-tone-plus-heavy-training design. Bit-exact compliance and the published
  MIL-STD-188-110A BER-curve match need the standard document and are still open
  (see docs/archive/phase1_progress.md).
* Symbol timing and carrier-frequency-offset acquisition (design.md §7 Phase
  1.3) are **not** implemented here — this offline baseline assumes symbol
  timing is known (TX and RX share the clock). Frame sync / CFO estimation from
  the preamble is the natural next Phase 1 step.
* Hard-decision DFE only. Soft output + turbo/LDPC + interleaving is Phase 2 and
  is where the low-SNR performance actually comes from.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .reference_bpsk import BPSKModem
from .rls_dfe import RLSDFE

__all__ = ["FrameConfig", "SerialToneModem", "DecodeResult"]


@dataclass(frozen=True)
class FrameConfig:
    """Training-frame geometry.

    The steady-state training fraction is
    ``midamble_len / (data_block + midamble_len)``; the default 8/16 = 50%
    mirrors the serial-tone convention (docs/design.md §4.2). Reduce it once the
    equalizer proves it can track with less (a Phase 1/2 study), trading
    overhead for throughput.
    """

    preamble_len: int = 200
    data_block: int = 8
    midamble_len: int = 8
    postamble_len: int = 20  # known flush symbols so trailing data clears the DFE
    pn_seed: int = 0xC0DE

    @property
    def training_fraction_steady(self) -> float:
        return self.midamble_len / (self.data_block + self.midamble_len)


@dataclass
class DecodeResult:
    data_bits: np.ndarray  # recovered data bits (data positions only)
    soft: np.ndarray  # equalizer soft outputs at data positions
    known_mask: np.ndarray  # per-symbol True where a known (training) symbol
    data_index: np.ndarray  # symbol-stream index of each data symbol


class SerialToneModem:
    """RRC-shaped serial-tone BPSK with framed training and an RLS-DFE.

    Parameters
    ----------
    modem:
        Underlying :class:`BPSKModem` providing RRC shaping / matched filter.
    frame:
        Training-frame geometry.
    equalizer:
        Configured :class:`RLSDFE`. A fresh copy of its parameters is used per
        decode (the equalizer holds no cross-call state).
    """

    def __init__(
        self,
        modem: BPSKModem | None = None,
        frame: FrameConfig | None = None,
        equalizer: RLSDFE | None = None,
    ) -> None:
        self.modem = modem or BPSKModem(sps=4, span=10, beta=0.35, symbol_rate=2400.0)
        self.frame = frame or FrameConfig()
        # lam=0.995 balances benign-channel misadjustment against fade tracking:
        # lam=1.0 matches AWGN theory but can't track fading; lam~0.97 tracks
        # fast fading but costs ~3-4 dB on a clean channel. Picking lam per
        # channel condition is really a speed-level decision (design.md §7
        # Phase 4.2) — 0.995 is a sane single-mode default.
        self.equalizer = equalizer or RLSDFE(
            n_ff=21, n_fb=8, lam=0.995, delta=1e-2, decision_delay=10
        )

    # ------------------------------------------------------------------ #
    def _preamble(self) -> np.ndarray:
        """Deterministic BPSK PN preamble (±1)."""
        rng = np.random.default_rng(self.frame.pn_seed)
        return (1 - 2 * rng.integers(0, 2, self.frame.preamble_len)).astype(float)

    def _training_pn(self, count: int) -> np.ndarray:
        """Continuous BPSK PN stream for all non-preamble known symbols.

        A single generator supplies every midamble and the postamble in order,
        so the receiver regenerates them by drawing the same ``count`` symbols
        and placing them at the known positions — no per-block bookkeeping.
        """
        rng = np.random.default_rng(self.frame.pn_seed + 1)
        return (1 - 2 * rng.integers(0, 2, count)).astype(float)

    def build_symbol_stream(
        self, data_bits: np.ndarray
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Interleave data with preamble + midambles + a postamble flush.

        Returns ``(symbols, known_mask, data_index)`` where ``symbols`` is the
        full ±1 stream, ``known_mask[i]`` is True for training symbols, and
        ``data_index`` gives the stream position of each data symbol in order.
        """
        data_syms = 1 - 2 * np.asarray(data_bits).astype(int)
        fc = self.frame

        # How many non-preamble known symbols total (midambles + postamble)?
        n_data = len(data_syms)
        n_blocks = int(np.ceil(n_data / fc.data_block))
        n_midambles = max(0, n_blocks - 1)  # midambles sit *between* data blocks
        n_known_tail = n_midambles * fc.midamble_len + fc.postamble_len
        pn = self._training_pn(n_known_tail)

        symbols: list[float] = []
        known: list[bool] = []
        data_pos: list[int] = []

        symbols.extend(self._preamble().tolist())
        known.extend([True] * fc.preamble_len)

        pn_i = 0
        i = 0
        while i < n_data:
            chunk = data_syms[i : i + fc.data_block]
            for s in chunk:
                data_pos.append(len(symbols))
                symbols.append(float(s))
                known.append(False)
            i += fc.data_block
            if i < n_data:  # midamble between blocks (not after the last)
                mid = pn[pn_i : pn_i + fc.midamble_len]
                pn_i += fc.midamble_len
                symbols.extend(mid.tolist())
                known.extend([True] * fc.midamble_len)

        # Postamble flush so the last data symbols clear the decision delay.
        post = pn[pn_i : pn_i + fc.postamble_len]
        symbols.extend(post.tolist())
        known.extend([True] * fc.postamble_len)

        return (
            np.array(symbols, dtype=float),
            np.array(known, dtype=bool),
            np.array(data_pos, dtype=int),
        )

    def modulate(self, data_bits: np.ndarray) -> tuple[np.ndarray, dict]:
        """Data bits -> transmit waveform + frame metadata for the receiver."""
        symbols, known_mask, data_index = self.build_symbol_stream(data_bits)
        tx = self.modem.modulate_symbols(symbols)
        meta = {
            "n_symbols": len(symbols),
            "known_mask": known_mask,
            "data_index": data_index,
        }
        return tx, meta

    def demodulate(self, rx: np.ndarray, meta: dict) -> DecodeResult:
        """Equalize a received frame and recover the data bits.

        Uses the known training symbols (reconstructed from the frame geometry)
        to drive the RLS-DFE at training positions and decision-directed
        adaptation elsewhere, then reads out the data-symbol decisions.
        """
        n_syms = meta["n_symbols"]
        known_mask = meta["known_mask"]
        data_index = meta["data_index"]

        fc = self.frame
        r = self.modem.matched_filter_symbols(rx, n_syms)

        # Rebuild the known-symbol training vector (NaN at data positions): the
        # preamble, then the continuous training PN placed in order at every
        # non-preamble known position (midambles + postamble).
        symbols_known = np.full(n_syms, np.nan)
        symbols_known[: fc.preamble_len] = self._preamble()
        tail_positions = np.where(known_mask)[0]
        tail_positions = tail_positions[tail_positions >= fc.preamble_len]
        symbols_known[tail_positions] = self._training_pn(len(tail_positions))

        res = self.equalizer.equalize(
            r, training=symbols_known, train_mask=known_mask
        )
        data_bits = res.bits[data_index]
        return DecodeResult(
            data_bits=data_bits,
            soft=res.soft[data_index],
            known_mask=known_mask,
            data_index=data_index,
        )
