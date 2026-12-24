"""Receive-side integrity rules (owner gate 2026-09-28, items 3(b) and 3(c)).

`docs/bench_results/integrity_2026-09-28.md`.

(b) A coherent frame whose LDPC decoder did not converge is not handed to the frame parser,
    whatever its CRC-16 says; a Chase-combined look is held to the same rule. The paired PHY
    measurement (no correct decode lost, rungs 0-3) is `scripts/run_converged_gate.py`; these
    tests pin the RULE on the one site every receive path shares, `AdaptiveLink._to_frame`.
(c) The `--known-bits` prior is not applied while the session is IDLE: no session exists, and
    the claim would switch off the parser's version/length gates on the idle null.
"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np

from arq.frame import Frame, FrameType
from arq.link import AdaptiveLink
from arq.phy import RungLink, RungRx, decoder_converged


def _frame_bits(k: int = 972) -> tuple[Frame, np.ndarray]:
    f = Frame(type=FrameType.DATA, seq=3, ack_seq=1, rate_idx=3, session_id=7,
              end_of_turn=True, burst_len=1, payload=b"integrity")
    return f, f.to_bits(k)


# ---- (b) the converged gate ----------------------------------------------------------------- #

def test_decoder_converged_reads_the_flag_and_admits_a_stand_in():
    assert decoder_converged(RungRx(bits=None, converged=True))
    assert not decoder_converged(RungRx(bits=None, converged=False))
    assert decoder_converged(SimpleNamespace(bits=None)), "a test stand-in is admitted"


def test_a_crc_valid_unconverged_decode_is_not_handed_up():
    """The exact false-accept shape: bits that parse and pass CRC-16, from a decoder that did
    not converge. Gated -> no frame, counted; ungated (the paired before) -> the frame."""
    f, bits = _frame_bits()
    res = RungRx(bits=bits, converged=False, channel_llr=None)
    gated = AdaptiveLink()
    assert gated._to_frame(res, 0, 3) is None
    assert gated.unconverged_drops == 1
    before = AdaptiveLink(require_converged=False)
    got = before._to_frame(res, 0, 3)
    assert isinstance(got, Frame) and got.payload == f.payload
    assert before.unconverged_drops == 0


def test_a_converged_decode_is_unchanged():
    f, bits = _frame_bits()
    link = AdaptiveLink()
    got = link._to_frame(RungRx(bits=bits, converged=True), 0, 3)
    assert isinstance(got, Frame) and got.payload == f.payload
    assert link.unconverged_drops == 0



def test_a_peer_on_another_frame_version_is_recorded_not_delivered(monkeypatch):
    """W-v5 B3: a converged, CRC-valid frame from an un-upgraded peer is no frame for us, but the
    link records the peer's version so the station can say why nothing is heard. Built by hand
    in v5's 72-bit layout, which v7 cannot emit."""
    from arq.frame import _crc16
    val = (5 << 68) | (int(FrameType.ACK) << 65) | (7 << 49) | (1 << 20) | (1 << 10)
    body = val.to_bytes(9, "big")
    raw = np.unpackbits(np.frombuffer(body + _crc16(body).to_bytes(2, "big"), dtype=np.uint8))
    bits = np.zeros(972, dtype=np.uint8)
    bits[:raw.size] = raw
    link = AdaptiveLink()
    assert link.peer_version_mismatch is None
    assert link._to_frame(RungRx(bits=bits, converged=True), 0, 3) is None
    assert link.peer_version_mismatch == 5
    _, ours = _frame_bits()
    assert isinstance(AdaptiveLink()._to_frame(RungRx(bits=ours, converged=True), 0, 3), Frame)

def test_an_unconverged_look_still_feeds_chase():
    """Dropping the bits must not drop the look: it is a failed reception, which is exactly
    what Chase accumulates."""
    link = AdaptiveLink()
    n = link.link(3).code.n
    llr = np.full(n, 0.01)
    f, bits = _frame_bits()
    link._to_frame(RungRx(bits=bits, converged=False, channel_llr=llr), 0, 3)
    assert (3, 0) in link._combiners


def test_a_chase_combine_must_converge_too(monkeypatch):
    """A combined sum whose decoder did not reach a codeword is not parsed, even if its hard
    decisions happen to be a CRC-valid frame; with the rule withdrawn it is (the before)."""
    from fec.harq import ChaseCombiner
    f, bits = _frame_bits()
    for require, expect_frame in ((True, False), (False, True)):
        link = AdaptiveLink(require_converged=require)
        code = link.link(3).code
        cw = np.asarray(code.encode(bits)).astype(int)

        def fake_add(self, tag, channel_llr, _cw=cw):
            self.combines += 1
            return SimpleNamespace(bits=_cw, success=False)
        monkeypatch.setattr(ChaseCombiner, "add", fake_add)
        res = RungRx(bits=None, converged=False, channel_llr=np.zeros(code.n))
        got = link._to_frame(res, 0, 3)
        assert isinstance(got, Frame) is expect_frame, (require, got)
        assert (link.unconverged_drops == 1) is require


def test_every_family_sets_converged_where_it_has_no_syndrome():
    """The gate is a no-op for the robust family by construction: `RungLink` reports
    converged=True on every reception that returns bits. Pinned so a family that ever returns
    bits with converged=False is noticed rather than silently gated off."""
    import inspect
    src = inspect.getsource(RungLink._receive_robust)
    assert "converged=True" in src


# ---- (c) known_bits off while IDLE ----------------------------------------------------------- #

def _recording(monkeypatch):
    seen: list = []

    def fake_receive_burst(self, audio, n_frames=1, gate_k=None, fs=None, known=None):
        seen.append((self.rate_idx, known))
        return [RungRx(bits=None) for _ in range(max(1, int(n_frames)))], None
    monkeypatch.setattr(RungLink, "receive_burst", fake_receive_burst)
    return seen


def test_no_claim_is_made_on_an_idle_window(monkeypatch):
    """An IDLE responder with robust establishment scans the robust CONNECT candidates, and
    with `known_bits="structural"` it used to claim on every one of them. Now: none."""
    seen = _recording(monkeypatch)
    link = AdaptiveLink(known_bits="structural", robust_control=True)
    link.receive(np.zeros(4000), 1, idle=True)
    robust = [(r, k) for r, k in seen if r in (4, 5, 6, 7)]
    assert robust, "the idle scan must have tried a robust candidate"
    assert all(k is None for _r, k in robust)
    assert link.known_bits_idle_skips >= len(robust)
    assert link.known_bits_decodes == 0


def test_the_claim_returns_once_a_session_exists(monkeypatch):
    """The positive control: the same link, a non-idle window, claims as before."""
    seen = _recording(monkeypatch)
    link = AdaptiveLink(known_bits="structural", robust_control=True)
    link.receive(np.zeros(4000), 1, idle=True)
    seen.clear()
    link.receive(np.zeros(4000), 1, idle=False)
    ctl = link._robust_ctl_link(6, 232)
    assert link.known_for(ctl) is not None, "in session the structural claim is made"
    before = link.known_bits_decodes    # the default last-resort short pass is itself a claimed decode
    link._receive_robust(ctl, np.zeros(4000))
    assert seen and seen[-1][1] is not None
    assert link.known_bits_decodes == before + 1
