"""Incremental-redundancy hybrid ARQ (IR-HARQ) — the soft form of PACTOR's Memory ARQ.

Plain ARQ retransmits a whole frame on a NAK. That is wasteful: if a rate-3/4 frame *almost*
decodes, resending all of it (or having pre-sent the full rate-1/2 code) throws away airtime.
IR-HARQ instead sends the codeword in **rate-compatible increments**: transmission 0 carries a
high-rate subset (systematic + a little parity); each later increment carries the *next* block
of parity, and the receiver **combines** all received LLRs and re-decodes at the now-lower
effective rate. So the code rate adapts to the channel automatically — a good channel decodes on
increment 0 at high throughput, a marginal one spends exactly the extra parity it needs and no
more. (PACTOR calls its version Memory ARQ; this is the soft-decision, incremental-parity form.)

Built on the project's systematic rate-1/2 QC-LDPC and the rate-compatible puncturing idea
(`fec/puncturer.py`): a fixed PN order over the parity bits defines the increments, so the
receiver reconstructs the layout from the schedule alone. Systematic bits are always in
increment 0 (the payload must go out first); parity is revealed in order. Repeated receptions of
the *same* bit Chase-combine (LLRs add); new increments fill new positions.

PARKED: the IR half only — ``IRScheme``/``IRReceiver`` are reached by nothing the station runs
— ``fec/tests/test_harq.py`` and ``scripts/run_harq_demo.py`` are the only callers in the repo
(reachability register ``ir_harq``; review 2026-09-05 R8 r9). ``ChaseCombiner`` in this same
module is **not** parked: ``arq/link.py:179,880`` construct and feed it on the deployed
waveform.

Why parked rather than wired: incremental redundancy shares Chase's unsolved prerequisite. A
retransmission has to be about the *same* codeword, and every Fractor frame carries live
``snr_q``/the command and a current ``ack_seq``/SACK, so a repeat differs from the original
(CLAUDE.md "Chase combining is fed but not yet effective on air";
``docs/reference/prd_turn_protocol.md`` M4). IR does NOT need a wire field
naming the increment (corrected 2026-09-24): increment sizes are distinct, so the index is
recoverable from how many coded bits arrived, and this module refuses a colliding schedule. Its
real blocker is keying a short increment cheaply, which A7's short-payload frame addresses
(`docs/reference/prd_short_payload_frame.md`). Unpark it once codeword identity is answered, and
flip the register row in the same diff.
"""

from __future__ import annotations

import numpy as np

__all__ = ["IRScheme", "IRReceiver", "ChaseCombiner"]


class IRScheme:
    """Rate-compatible increment layout for a systematic code.

    Parameters
    ----------
    code:
        A systematic LDPC code (needs ``n``, ``k``, ``info_cols``, ``parity_cols``).
    rates:
        Decreasing target rates, one per increment. ``rates[0]`` is the initial (highest)
        rate; the last should be ``k/n`` (the mother code) so full redundancy is reachable.
        Increment ``j`` brings the cumulative transmitted length to ``round(k/rates[j])``.
        The default starts at **2/3** rather than 3/4 because puncturing the rate-1/2 mother
        code past ~3/5 error-floors (docs/archive/floor_mode_rethink.md) — an increment-0 at 3/4 would
        rarely decode alone, wasting the probe.
    seed:
        PN seed for the parity transmission order (receiver reproduces it).
    """

    def __init__(self, code, rates=(2 / 3, 0.5), seed: int = 0x17A):
        self.code = code
        self.n, self.k = int(code.n), int(code.k)
        info = np.asarray(code.info_cols, dtype=int)
        parity = np.asarray(code.parity_cols, dtype=int)
        order = np.random.default_rng(seed).permutation(parity)  # parity reveal order
        rates = list(rates)
        if any(rates[i] <= rates[i + 1] for i in range(len(rates) - 1)):
            raise ValueError("rates must be strictly decreasing")
        # cumulative kept length after each increment
        kept_lens = [int(round(self.k / r)) for r in rates]
        if kept_lens[-1] > self.n or kept_lens[0] < self.k:
            raise ValueError("rates out of range for this code")
        # Adjacent rates that round to the same kept-length would give a size-0 increment
        # (an empty on-air burst); require each increment to add at least one bit.
        if any(kept_lens[i] <= kept_lens[i - 1] for i in range(1, len(kept_lens))):
            raise ValueError(
                f"rates {rates} round to non-increasing kept-lengths {kept_lens} at this "
                f"blocklength — space them farther apart (each increment needs >= 1 new bit)")
        self.increments: list[np.ndarray] = []
        prev = 0
        base = info  # increment 0 always carries the systematic bits
        for j, klen in enumerate(kept_lens):
            n_par = klen - self.k                      # parity bits by end of increment j
            new_par = order[prev:n_par]
            prev = n_par
            self.increments.append(np.concatenate([base, new_par]) if j == 0 else new_par)
        self.rates = rates
        # Increment SIZES must be distinct, because the size is what identifies an increment
        # to a receiver that has not decoded yet. `IRReceiver.add` already validates the LLR
        # count against `increments[j].size`, and `ir_harq_blocker_repriced_2026-09-24.md`
        # measured that a strictly-decreasing rate schedule gives distinct sizes on the
        # shipped code -- 7 increments came out [1080, 135, 174, 106, 125, 147, 177]. That is
        # a property of the chosen rates, NOT a guarantee: two rate steps can round to the
        # same increment length, and then two different increments are indistinguishable from
        # the air. A receiver would combine parity into the wrong codeword positions and only
        # the CRC would catch it, after the accumulator was already polluted.
        sizes = [inc.size for inc in self.increments]
        if len(set(sizes)) != len(sizes):
            dupes = sorted({z for z in sizes if sizes.count(z) > 1})
            raise ValueError(
                f"rates {rates} give increments of non-distinct sizes {sizes} (repeated: "
                f"{dupes}). The size is how a pre-decode receiver tells increments apart, so "
                f"two of the same length are ambiguous on the air — re-space the rates.")

    @property
    def n_increments(self) -> int:
        return len(self.increments)

    def transmit(self, codeword: np.ndarray, increment: int) -> np.ndarray:
        """Bits to send for ``increment`` (0-based): a slice of the full codeword."""
        cw = np.asarray(codeword)
        return cw[self.increments[increment]]


class IRReceiver:
    """Accumulates increment LLRs into the full codeword and decodes at the current rate.

    ``add(increment, llr)`` places (Chase-combining if repeated) the received per-bit LLRs of
    ``increment`` into the full-length buffer; :meth:`decode` runs belief propagation over the
    accumulated buffer (unreceived positions stay at 0 — the erasure prior). ``bits_seen``
    tracks airtime.
    """

    def __init__(self, scheme: IRScheme, decoder):
        self.scheme = scheme
        self.dec = decoder
        self.llr = np.zeros(scheme.n, dtype=float)
        self.bits_seen = 0

    def add(self, increment: int, llr: np.ndarray) -> None:
        idx = self.scheme.increments[increment]
        llr = np.asarray(llr, dtype=float)
        if llr.shape != idx.shape:  # a scalar would silently broadcast over the increment
            raise ValueError(
                f"increment {increment} carries {idx.size} bits; got {llr.size} LLRs")
        self.llr[idx] += llr  # += => Chase-combine on repeats, incremental fill on new bits
        self.bits_seen += idx.size

    def decode(self):
        out = self.dec.decode(self.llr)
        return out

    def reset(self) -> None:
        self.llr[:] = 0.0
        self.bits_seen = 0


class ChaseCombiner:
    """Keep failed receptions and combine them with the retransmission (PACTOR Memory-ARQ).

    Plain ARQ throws a failed frame away, so each retransmission is an independent shot at
    the same SNR. Chase combining instead *adds* the channel LLRs of the repeats: two
    receptions of one codeword are two noisy looks at the same thing, and summing them is
    worth ~3 dB. Because an LDPC waterfall is steep, that is the difference between a rung
    that never closes and one that always does — measured on the project's own rate-1/2
    code at Es/N0 −4 to −2.5 dB, plain retransmission of two copies still failed 97–100% of
    the time while combining the same two failed **0%** (``scripts/run_chase_validation.py``).

    Combine only the *channel* LLRs, never the decoder's posteriors: a posterior already has
    the code constraints folded in, so adding two of them counts the same parity checks
    twice and the decoder is then confidently wrong. :attr:`~modem.turbo_qam.QAMTurboResult`
    exposes ``channel_llr`` from the first turbo iteration for exactly this reason.

    Keyed by an arbitrary ``tag``. The link layer cannot key on a frame's sequence number —
    that lives inside the payload and is unreadable until the frame decodes — so it keys on
    the position the frame *should* occupy: with cumulative acknowledgement a retransmitted
    burst always restarts at the receiver's next-expected sequence, which makes burst index
    plus expected sequence an unambiguous name for "the same codeword again". This is the
    same trick PACTOR's fixed cycle gives it for free.

    This is the copied baseline. Incremental redundancy (:class:`IRScheme`) is strictly
    stronger — it sends *new* parity instead of repeats — but it needs the increment index
    signalled where the receiver can read it before decoding, which the frame header cannot
    do. That is why PACTOR and Mercury both ship Chase.
    """

    def __init__(self, decoder, n: int, max_tags: int = 64):
        self.dec = decoder
        self.n = int(n)
        self.max_tags = int(max_tags)
        self._acc: dict = {}
        self.combines = 0        # how many times a retransmission was actually combined

    def add(self, tag, channel_llr):
        """Accumulate ``channel_llr`` under ``tag`` and decode the running sum.

        Returns the decoder output for the accumulated evidence, so the first (single-shot)
        reception behaves exactly as an uncombined decode and every later one is strictly
        better informed.
        """
        llr = np.asarray(channel_llr, dtype=float)
        if llr.size != self.n:
            raise ValueError(f"expected {self.n} channel LLRs, got {llr.size}")
        prev = self._acc.get(tag)
        if prev is None:
            if len(self._acc) >= self.max_tags:
                self._acc.pop(next(iter(self._acc)))   # bound the memory; oldest goes first
            acc = llr.copy()
        else:
            acc = prev + llr
            self.combines += 1
        self._acc[tag] = acc
        return self.dec.decode(acc)

    def clear(self, tag) -> None:
        """Forget a codeword once it has been delivered, so its buffer is not reused."""
        self._acc.pop(tag, None)

    def retag(self, old, new) -> bool:
        """Move an accumulator from ``old`` to ``new``, keeping its evidence.

        The tag names *the position a codeword should occupy*, and with cumulative
        acknowledgement that position is **relative to the receiver's frontier** (see the class
        docstring). So when the frontier advances by ``d`` the same codeword legitimately moves
        from slot ``s`` to ``s - d``, and an accumulator that does not move with it is orphaned:
        the next ``add`` under the new tag starts from zero and the evidence is silently lost.

        Exists because the slot is carried in **two** places — the caller's own key *and* this
        tag — and moving only the outer one looks like it works while combining nothing.
        Returns whether anything moved. A collision keeps the existing entry rather than
        summing two codewords, which is the whole hazard this class exists to avoid.
        """
        if old == new or old not in self._acc or new in self._acc:
            return False
        self._acc[new] = self._acc.pop(old)
        return True

    def reset(self) -> None:
        self._acc.clear()
        self.combines = 0

    @property
    def held(self) -> int:
        return len(self._acc)
