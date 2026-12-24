"""The compact deep DATA frame (W-v5 item 3, `arq.frame`; `prd_wire_v5_2026-10-13.md`)."""
from __future__ import annotations

import itertools

import numpy as np
import pytest

from arq.frame import (COMPACT_COUNTS, COUNT_CODES, quantize_snr, COMPACT_HEADER_BITS, COMPACT_K, COMPACT_MAX_PAYLOAD, COMPACT_REPORT_BITS,
                       COMPACT_VERSION,
                       SNR_UNKNOWN, Frame, FrameType, max_data_payload_bytes,
                       session_crc_init)
from arq.known_frame import compact_known_bits


def _data(n: int, **kw) -> Frame:
    return Frame(type=FrameType.DATA, payload=bytes(range(65, 65 + n)), **kw)


def test_five_payload_bytes_and_the_command_in_the_96_bit_block_against_none():
    """The 2026-10-19 re-scope: 5 bytes and an 8-bit byte (v8's report, frame v9's command). Version 7's 16-bit offset leaves two tail bits, and
    the acceptability window (`COMPACT_WINDOW`) carries the check they no longer can (`test_data_unit_bytes.py`)."""
    assert COMPACT_MAX_PAYLOAD == 5
    assert max_data_payload_bytes(COMPACT_K, compact=True) == 5
    assert max_data_payload_bytes(COMPACT_K, compact=False) == Frame.max_payload_bytes(96) == 0
    # every other block keeps the full layout's arithmetic, compact or not
    assert max_data_payload_bytes(972, compact=True) == Frame.max_payload_bytes(972) == 108
    # 30 header + 8 command + 40 payload + 16 CRC = 94: two tail bits
    assert COMPACT_HEADER_BITS + COMPACT_REPORT_BITS + 8 * COMPACT_MAX_PAYLOAD + 16 == COMPACT_K - 2


@pytest.mark.parametrize("n", range(COMPACT_MAX_PAYLOAD + 1))
def test_round_trip_every_length_and_flag(n):
    for seq, sid, flags in itertools.product((0, 1, 127, 255), (0, 1, 0x5A, 255),
                                            itertools.product((False, True), repeat=4)):
        mf, comp, eot, sc = flags
        f = _data(n, seq=seq, session_id=sid, more_fragments=mf, compressed=comp,
                  end_of_turn=eot, stream_complete=sc, cmd_rung=(seq * 7 + n) % 16, cmd_tier=(seq + sid) % 4,
                  cmd_count=COUNT_CODES.index(COMPACT_COUNTS[(sid + n) % 4]), snr_q=quantize_snr(-20.0))
        bits = f.to_compact_bits()
        assert bits.size == COMPACT_K
        g = Frame.from_bits(bits, session_id=sid)
        assert isinstance(g, Frame) and g.compact
        assert (g.type, g.seq, g.payload, g.session_id) == (FrameType.DATA, seq, f.payload, sid)
        assert (g.more_fragments, g.compressed, g.end_of_turn, g.stream_complete) == flags
        assert (g.cmd_rung, g.cmd_tier, g.cmd_count) == (f.cmd_rung, f.cmd_tier, f.cmd_count)   # the whole command
        # the fields the layout drops come back as their documented placeholders; the report is absent
        assert (g.ack_seq, g.burst_len, g.more_queued, g.snr_q) == (0, 1, False, SNR_UNKNOWN)


def test_a_count_outside_the_compact_codes_is_refused_not_masked():
    """The link stamps a compact frame's count already rounded up, so both ends record the command that flies."""
    for code, n in enumerate(COUNT_CODES):
        f = _data(1, session_id=3, cmd_count=code)
        if n in COMPACT_COUNTS:
            assert Frame.from_bits(f.to_compact_bits(), session_id=3).cmd_count == code
        else:
            with pytest.raises(ValueError):
                f.to_compact_bits()


def test_the_version_nibble_names_the_layout():
    bits = _data(3, seq=9, session_id=4).to_compact_bits()
    assert int("".join(map(str, bits[:4])), 2) == COMPACT_VERSION
    v4 = Frame(type=FrameType.ACK, seq=3, session_id=4).to_bits(COMPACT_K)
    assert Frame.from_bits(v4, session_id=4).type is FrameType.ACK     # v4 parse unchanged


def test_a_foreign_or_missing_session_rejects():
    bits = _data(5, seq=200, session_id=0x5A).to_compact_bits()
    assert Frame.from_bits(bits, session_id=0x5B) is None
    assert Frame.from_bits(bits) is None            # no session, no seed, no frame
    assert session_crc_init(0) == 0xFFFF
    assert len({session_crc_init(s) for s in range(256)}) == 256


def test_structural_rejections():
    good = _data(2, seq=5, session_id=7).to_compact_bits()
    tail = good.copy()
    tail[-1] = 1                                     # a tail bit set
    assert Frame.from_bits(tail, session_id=7) is None
    for reserved in ((1, 1, 0), (1, 1, 1)):                       # lengths 6 and 7 are reserved
        bad = good.copy()
        bad[COMPACT_HEADER_BITS - 3:COMPACT_HEADER_BITS] = reserved
        assert Frame.from_bits(bad, session_id=7) is None
    ack = good.copy()
    ack[4:7] = [0, 1, 1]                             # type ACK in a compact header
    assert Frame.from_bits(ack, session_id=7) is None
    assert Frame.from_bits(np.concatenate([good, np.zeros(8, dtype=int)]), session_id=7) is None


def test_the_emitter_refuses_what_has_no_compact_layout():
    with pytest.raises(ValueError):
        Frame(type=FrameType.ACK).to_compact_bits()
    with pytest.raises(ValueError):
        _data(2).to_compact_bits(972)
    with pytest.raises(ValueError):
        _data(COMPACT_MAX_PAYLOAD + 1).to_compact_bits()


def test_the_compact_claim_is_the_version_and_the_type():
    kb = compact_known_bits(COMPACT_K)
    assert list(np.flatnonzero(kb.mask)) == list(range(7))
    assert np.all(np.isinf(kb.llr[:7]))
    with pytest.raises(ValueError):
        compact_known_bits(972)
    # the claimed values are what every compact frame carries, whatever its content
    for n, seq in ((0, 0), (4, 33), (5, 255)):
        bits = _data(n, seq=seq, session_id=12).to_compact_bits()
        assert list(bits[:7]) == list(kb.values[:7]) == [1, 0, 1, 1, 0, 1, 0]   # nibble 11 (v9), DATA


def test_the_session_reads_the_whole_command_from_a_compact_frame_and_keeps_the_report():
    """A one-way deep transfer is all compact DATA, and the data receiver needs the command for its KEEPALIVE rung and
    its control tier (one decider per direction, `docs/bench_results/v9_r3_step1_2026-11-26.md`, 2026-11-27). The
    compact frame carries no report, so the last full frame's stands, as information."""
    from arq.turn import TurnRole, TurnSession

    s = TurnSession(TurnRole.INITIATOR, b"", session_id=7)
    rep = Frame(type=FrameType.ACK, seq=0, session_id=7, snr_q=0x10, cmd_rung=7, cmd_count=0, cmd_tier=0)
    s.ingest([rep], -15.0, None)
    assert s._peer_snr == 8.0 and s._dack_rx_ref_cmd == (7, 0, 0)
    compact = Frame.from_bits(_data(1, seq=0, session_id=7, cmd_rung=14, cmd_tier=3, cmd_count=7).to_compact_bits(),
                              session_id=7)
    s.ingest([compact], -15.0, None)
    assert s.heard_from_peer                          # the compact frame was admitted ...
    assert s.peer_command == (14, 7, 3)               # ... its whole command read ...
    assert s._peer_snr == 8.0                         # ... and the full frame's report stands


def test_compact_frames_carry_a_deep_session_end_to_end():
    """Protosim, the v5 protocol at both ends: a robust session on the crawl rungs alone delivers
    bit-exact on compact frames, and the link keyed the compact layout."""
    import arq.protosim as ps

    sc = ps.Scenario.static("compact-e2e", -14.0, robust_control=True, payload_bytes=120,
                            rungs=(3, 4, 5, 6), max_virtual_s=3 * 3600.0,
                            progress_window_s=1800.0)
    r = ps.run_one(sc, 3)
    assert r["delivery_complete"] and r["bit_exact"]
    assert all(v["ok"] for v in r["invariants"].values())


class _ClaimLink:
    """A robust 96-bit link stand-in whose decode yields a frame only under the matching claim:
    the compact frame under the compact claim, the v4 frame under the v4 claim, noise otherwise."""

    is_robust = True
    k = COMPACT_K

    def __init__(self, rate_idx: int, frame_bits: np.ndarray, compact: bool):
        self.rate_idx = rate_idx
        self.frame_bits, self.compact, self.calls = frame_bits, compact, []

    def receive_burst(self, audio, n_frames=1, known=None):
        from types import SimpleNamespace

        from arq.phy import RungRx
        claimed_compact = known is not None and np.array_equal(
            np.flatnonzero(known.mask), np.arange(7))
        self.calls.append("compact" if claimed_compact else "v4")
        hit = claimed_compact == self.compact
        bits = self.frame_bits if hit else np.zeros(COMPACT_K, dtype=int)
        return [RungRx(bits=bits)], SimpleNamespace(gated=False)


def _deep_link():
    from arq.link import AdaptiveLink
    link = AdaptiveLink(known_bits="crawl")
    link.expected_session_id = 7
    link._rx_idle = False
    return link


def test_a_data_pass_claims_compact_first_and_falls_back_to_v4():
    link = _deep_link()
    comp = _ClaimLink(5, _data(5, seq=3, session_id=7).to_compact_bits(), compact=True)
    res, _ = link._receive_robust(comp, None, 1, data=True)
    assert comp.calls == ["compact"]                 # parsed first time: one decode
    assert Frame.from_bits(res[0].bits, session_id=7).compact
    ack = Frame(type=FrameType.DISCONNECT, rate_idx=5, session_id=7).to_bits(COMPACT_K)
    v4 = _ClaimLink(5, ack, compact=False)
    res, _ = link._receive_robust(v4, None, 1, data=True)
    assert v4.calls == ["compact", "v4"]             # a control frame in a data window still decodes
    assert Frame.from_bits(res[0].bits, session_id=7).type is FrameType.DISCONNECT


def test_a_control_candidate_keeps_the_v4_claim():
    link = _deep_link()
    ack = Frame(type=FrameType.ACK, rate_idx=5, session_id=7).to_bits(COMPACT_K)
    ctl = _ClaimLink(5, ack, compact=False)
    link._receive_robust(ctl, None, 1)               # data=False: a control candidate
    assert ctl.calls == ["v4"]
