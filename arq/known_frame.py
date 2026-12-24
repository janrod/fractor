"""What the receiver already knows about the frame it is expecting — the link->PHY half.

Why it exists (docs/reference/prior_art_phy.md §4). A-priori decoding needs the decoder to
be *told* which bits it already knows, and that knowledge lives at the link layer, not in
the PHY: the PHY sees a ``k``-bit block, while the session knows which peer it is talking
to and what a frame in this block can and cannot say. This module is the one translation
between them — a block size and a session identity go in, a :class:`~fec.known_bits.KnownBits`
over the ``k``-bit block comes out.

**Nothing here changes the wire.** Every field below is already transmitted; the receiver
is only declining to re-learn what it can predict. A peer that ignores all of this
interoperates exactly as before.

Two tiers, and what makes each one *true* — which is the part that matters, because a
violated hard claim removes the true path from the trellis (``fec/convolutional.py``):

``structural`` — true of EVERY v4 frame that fits the block, whoever sent it and whatever
    state either end is in, plus ``rate_idx`` on a link the receiver names. Three fields
    by arithmetic:

    * ``version`` (4 bits): a build constant, ``arq.frame._VERSION`` = 10. A frame from a
      different version is dropped by the parser anyway.
    * the top bits of ``length`` (10 bits): ``Frame.to_bits(k)`` raises unless
      ``80 + 8·length + 16 ≤ k`` (the control header, the shortest), so ``length ≤ (k − 96) // 8`` and every
      bit above that bound's width is zero. On the 96-bit crawl block ``length = 0``: all ten bits.
    * the top bits of ``burst_len`` (6 bits): a robust rung carries one frame per key-down
      (``RungLink.max_burst_frames == 1``, ``transmit_burst`` refuses more), and the v4
      sender announces the burst's real count or 0 for unannounced, so ``burst_len ≤ 1``:
      five of six bits. This is the one structural claim that rests on a sender rule
      rather than on arithmetic, which is why it claims ``≤ 1`` and not ``== 1``.

    And one by construction of the transmitter, ``rate_idx`` (4 bits): :meth:`TurnSession.
    _frame` stamps the session's operating point, but :meth:`AdaptiveLink.transmit` REPLACES
    it on a copy of every frame it keys with the rung actually keyed — on the ladder path and
    the robust-control path alike (M7 review F, "so the wire record is honest") — and a frame
    decodes only on the link whose waveform keyed it. So on the link the receiver is decoding
    with, the field is the link's own rung. This is the one claim that was first excluded
    here on the session's stamp and then admitted on the transmitter's, and it is worth as
    much as the other 25 bits together, because it sits in the middle of the block
    (``known_bits_rung16_2026-09-27.md``). Pinned against the emitter in
    ``arq/tests/test_known_bits_link.py``.

``session`` — ``structural`` plus ``session_id`` (8 bits), true once a session exists: the
    initiator picks it and the responder adopts it from the CONNECT, after which
    :meth:`arq.turn.TurnSession.on_burst` **drops every frame carrying another id**. So
    forcing it costs nothing the session would have accepted — a foreign frame is lost
    either way — and it is only ever claimed in-session (:func:`certain_known_bits` takes
    ``session_id=None`` before one exists and claims the structural tier alone).

What is deliberately NOT claimed by the deployable, and why:

* ``type``, ``seq``, ``ack_seq``, ``flags``: predictable in some states (a scheduled
  retransmission, the next expected sequence) and wrong in others (a repeat, a lost ack).
  They are measured here only as GENIE arms — the upper bound the parked branch's 0.83 dB
  was — through :data:`FIELD_SETS`, never handed to the station.
* ``snr_q`` and the command (``cmd_rung``, ``cmd_count``, ``cmd_tier``): the peer's measurement and decision
  for the reverse path. "Never moved once"
  was measured between a frame and its retransmission in ``sim``; between two frames on a
  real path that moves 5–7 dB an hour it is a hypothesis with no confidence figure.

The cost side, and it is the reason the parked measurement was never taken. The CRC does not
protect a bit the decoder was told: a noise decode forced onto ``version == 10``,
``length = 0`` and our ``session_id`` passes exactly the three filters those fields provide
and is stopped by CRC-16 alone. That removes 4 + 10 + 8 = 22 bits of the 38-bit
rejection on the crawl block — quantified in :func:`crc_margin_bits` and measured in
``docs/bench_results/known_bits_rung16_2026-09-27.md``.
"""

from __future__ import annotations

import math

import numpy as np

from fec.known_bits import KnownBits

from .frame import MIN_HEADER_BITS, _CRC_BITS, _VERSION, Frame, FrameType

__all__ = ["FIELD_BITS", "FIELD_SETS", "certain_known_bits", "crc_margin_bits",
           "known_header_bits", "structural_known_bits"]

#: Each header field's ``(offset, width)`` in **block-bit** coordinates — index 0 is the first bit
#: ``Frame.to_bits`` emits, so a field's most significant bit is at its LOWEST block index. Every claimed field sits
#: in the 56-bit prefix all types share (v7, `prd_data_unit_2026-10-11.md` §6.3), so the claims hold whatever the
#: type; ``seq`` and ``ack_seq`` are DATA's positions (genie arms only). Asserted against the emitter bit-for-bit in
#: ``arq/tests/test_known_frame.py`` (CLAUDE.md: the model and the implementation must assert against each other).
FIELD_BITS: dict[str, tuple[int, int]] = {
    "version": (0, 4),
    "type": (4, 3),
    "rate_idx": (7, 4),
    "snr_q": (11, 7),
    "cmd_rung": (18, 4),
    "cmd_count": (22, 3),
    "cmd_tier": (25, 2),
    "session_id": (27, 8),
    "flags": (35, 5),
    "burst_len": (40, 6),
    "length": (46, 10),
    "seq": (56, 16),
    "ack_seq": (72, 16),
}

#: Named GENIE claims for the measurement harness, weakest first; each names a whole field
#: taken from the frame the receiver expects. ``static`` and ``session`` are the parked
#: branch's sets, kept so its 2026-09-23 numbers stay reproducible; ``header`` is the
#: upper bound. None of these is what the deployable claims — see the module docstring.
FIELD_SETS: dict[str, tuple[str, ...]] = {
    "none": (),
    "static": ("version", "session_id", "rate_idx"),
    "session": ("version", "session_id", "rate_idx", "ack_seq", "snr_q", "cmd_rung"),
    "header": tuple(FIELD_BITS),
}

#: The largest single-frame burst a robust rung ever announces (``max_burst_frames == 1``),
#: so ``burst_len`` ∈ {0 (unannounced), 1}.
_ROBUST_MAX_BURST_LEN = 1


def _field_positions(name: str) -> np.ndarray:
    off, width = FIELD_BITS[name]
    return np.arange(off, off + width, dtype=np.int64)


def _top_zero_positions(name: str, max_value: int) -> np.ndarray:
    """Block positions of the bits of ``name`` that are zero for every value ≤ ``max_value``.

    A field of width ``W`` holding ``v ≤ max_value`` needs ``ceil(log2(max_value + 1))``
    low bits; the ``W − that`` bits above them are zero. MSB-first packing puts those at
    the field's lowest block indices.
    """
    off, width = FIELD_BITS[name]
    if max_value < 0:
        raise ValueError(f"{name}: no value fits")
    needed = 0 if max_value == 0 else int(math.ceil(math.log2(max_value + 1)))
    if needed > width:
        raise ValueError(f"{name}: {max_value} does not fit {width} bits")
    return np.arange(off, off + width - needed, dtype=np.int64)


def structural_known_bits(k: int, *, max_burst_len: int | None = _ROBUST_MAX_BURST_LEN,
                          confidence: float = np.inf) -> KnownBits:
    """The bits every v4 frame in a ``k``-bit block carries identically (the ``structural``
    tier of the module docstring): the version, the zero top bits of ``length``, and — for a
    single-frame-per-key-down family — the zero top bits of ``burst_len``.

    ``max_burst_len=None`` drops the burst claim (a caller decoding a coherent-family block,
    which this module does not serve today, would have no such bound).
    """
    k = int(k)
    if k < MIN_HEADER_BITS + _CRC_BITS:
        raise ValueError(f"a {k}-bit block cannot hold a v7 frame ({MIN_HEADER_BITS + _CRC_BITS} bits)")
    positions = [_field_positions("version")]
    values = [np.array([(_VERSION >> (3 - i)) & 1 for i in range(4)], dtype=np.int64)]
    # The longest payload ANY type can carry here: a control frame's header is shorter than DATA's.
    max_len = max(0, (k - MIN_HEADER_BITS - _CRC_BITS) // 8)
    pos = _top_zero_positions("length", max_len)
    positions.append(pos)
    values.append(np.zeros(pos.size, dtype=np.int64))
    if max_burst_len is not None:
        pos = _top_zero_positions("burst_len", int(max_burst_len))
        positions.append(pos)
        values.append(np.zeros(pos.size, dtype=np.int64))
    return KnownBits.from_positions(k, np.concatenate(positions), np.concatenate(values),
                                    confidence)


def compact_known_bits(k: int, confidence: float = np.inf) -> KnownBits:
    """What a decode may claim about a compact deep DATA frame (`arq.frame`, W-v5 item 3): its
    version nibble and its type (DATA). The rest of the 30-bit header varies frame to frame, and
    the session id rides the CRC seed rather than a bit position, so nothing else is claimable."""
    from .frame import COMPACT_K, COMPACT_VERSION
    if int(k) != COMPACT_K:
        raise ValueError(f"the compact layout is for the {COMPACT_K}-bit block, not {k}")
    pos = np.arange(0, 7, dtype=np.int64)
    vals = np.array([(COMPACT_VERSION >> (3 - i)) & 1 for i in range(4)]
                    + [(int(FrameType.DATA) >> (2 - i)) & 1 for i in range(3)], dtype=np.int64)
    return KnownBits.from_positions(int(k), pos, vals, confidence)


def certain_known_bits(k: int, *, rate_idx: int | None = None, session_id: int | None = None,
                       max_burst_len: int | None = _ROBUST_MAX_BURST_LEN,
                       confidence: float = np.inf) -> KnownBits:
    """What the deployable may claim about a frame in a ``k``-bit block.

    * the structural tier (:func:`structural_known_bits`), always;
    * ``rate_idx`` (4 bits) when the caller says which rung it is decoding on:
      :meth:`AdaptiveLink.transmit` stamps every frame it keys with the rung keyed, on both
      the ladder path and the robust-control path (``replace(f, rate_idx=rung)``, M7 review
      F: "so the wire record is honest"), and a frame decodes only on the link whose
      waveform keyed it, so on a robust link the field IS the rung. Pinned against the
      emitter in ``arq/tests/test_known_bits_link.py``. Unchecked by any parser or session
      filter, so it costs nothing on the CRC margin;
    * ``session_id`` (8 bits) when the session has one (``None`` before it exists — IDLE, or
      a responder that has not yet adopted a CONNECT's id).
    """
    kb = structural_known_bits(k, max_burst_len=max_burst_len, confidence=confidence)
    if rate_idx is not None:
        r = int(rate_idx)
        if not 0 <= r <= 0xF:
            raise ValueError(f"rate_idx {r} does not fit the 4-bit wire field")
        pos = _field_positions("rate_idx")
        vals = np.array([(r >> (3 - i)) & 1 for i in range(4)], dtype=np.int64)
        kb = kb.merged_with(KnownBits.from_positions(k, pos, vals, confidence))
    if session_id is None:
        return kb
    sid = int(session_id) & 0xFF
    pos = _field_positions("session_id")
    vals = np.array([(sid >> (7 - i)) & 1 for i in range(8)], dtype=np.int64)
    return kb.merged_with(KnownBits.from_positions(k, pos, vals, confidence))


def known_header_bits(
    expect: Frame, k: int, field_set: str = "session", *,
    include_padding: bool = False, confidence: float = np.inf,
) -> KnownBits:
    """A GENIE expectation for the measurement harness: the named whole fields of the frame
    the receiver believes is coming, as PHY-facing bits.

    Parameters
    ----------
    expect:
        The frame the receiver believes is coming. Only the fields named by ``field_set``
        are read, plus ``len(payload)`` when ``include_padding`` — the payload *content* is
        never claimed known, because it never is.
    k:
        The PHY block length (``SplitBaudLink.message_bits``).
    field_set:
        A key of :data:`FIELD_SETS`.
    include_padding:
        Also claim the zero padding after header+payload+CRC. Only legitimate when
        ``length`` is itself claimed (the ``header`` set), since the pad's extent is a
        function of it; raises otherwise rather than quietly claiming more than is known.
    """
    if field_set not in FIELD_SETS:
        raise ValueError(f"unknown field set {field_set!r}; have {sorted(FIELD_SETS)}")
    fields = FIELD_SETS[field_set]
    if include_padding and "length" not in fields:
        raise ValueError(
            "include_padding needs 'length' claimed — the pad's extent is a function of "
            "it, so claiming the pad without it asserts more than the receiver knows")
    bits = expect.to_bits(k)
    # FIELD_BITS gives DATA's tail (offset 16, ack 16); every other type carries SACK 8 then ack 16 (v7).
    table = FIELD_BITS if expect.type is FrameType.DATA else {**FIELD_BITS, "seq": (56, 8), "ack_seq": (64, 16)}
    positions: list[int] = []
    for name in fields:
        off, width = table[name]
        positions.extend(range(off, off + width))
    if include_padding:
        positions.extend(range(expect.frame_bits, k))
    if not positions:
        return KnownBits.empty(k)
    pos = np.asarray(sorted(positions), dtype=np.int64)
    return KnownBits.from_positions(k, pos, bits[pos], confidence)


def crc_margin_bits(k: int, *, session_id_claimed: bool,
                    max_burst_len: int | None = _ROBUST_MAX_BURST_LEN) -> dict[str, float]:
    """How many bits of rejection a random (noise-derived) decode faces on its way to
    session state, with and without the claim — the analytic side of the false-accept
    measurement.

    A random ``k``-bit block reaching :meth:`Frame.from_bits` is rejected by: the version
    nibble (``4`` of 16 → 4 bits), the ``length`` field fitting the block under the shortest
    (control) header (``(k − 96) // 8 + 1`` of 1024 values), and CRC-16 (16 bits); every ``type``
    codepoint is valid, so that field rejects nothing. It then reaches
    :meth:`TurnSession.on_burst`, which drops it unless ``session_id`` matches (8 bits).
    A claim pre-satisfies exactly the filters its forced bits feed: version and the length
    bound in the structural tier, the session id in the session tier. ``burst_len`` and
    ``rate_idx`` are not checked by either layer, so their claims cost no protection.

    Returns bits of protection ``{"parser": ..., "session": ..., "total": ...}`` for the
    two arms, as ``off`` / ``on`` sub-dicts, plus the per-decode acceptance probability
    each implies.
    """
    k = int(k)
    n_len = max(0, (k - MIN_HEADER_BITS - _CRC_BITS) // 8) + 1
    version_bits = 4.0
    length_bits = 10.0 - math.log2(n_len)
    crc_bits = float(_CRC_BITS)
    sid_bits = 8.0

    def arm(version_forced: bool, length_forced: bool, sid_forced: bool) -> dict[str, float]:
        parser = crc_bits + (0.0 if version_forced else version_bits) \
            + (0.0 if length_forced else length_bits)
        session = 0.0 if sid_forced else sid_bits
        total = parser + session
        return {"parser": parser, "session": session, "total": total,
                "p_crc_valid": 2.0 ** -parser, "p_session_hit": 2.0 ** -total}

    return {"off": arm(False, False, False),
            "on": arm(True, True, session_id_claimed),
            "claimed_bits": int(certain_known_bits(
                k, rate_idx=0, session_id=0 if session_id_claimed else None,
                max_burst_len=max_burst_len).count)}
