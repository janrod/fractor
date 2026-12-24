"""Acquisition gate + the three pre-work defect fixes (prd_acquisition_gate.md).

Numerical where it matters: the gate decisions here are made on real modulated frames and
real noise through the real receive path, not on mocks — a gate that "works" on synthetic
stand-ins is exactly the plausible-but-wrong outcome this repo's conventions forbid.
"""

from __future__ import annotations

import numpy as np
import pytest

from arq.frame import Frame, FrameType
from arq.link import AdaptiveLink
from arq.tests._report import report

GATE_K = 30.0       # provisional (mini-ROC: noise max ~20, -6 dB signal min ~70);
                    # the shipped value comes from the full ROC sweep
SEED = 20260828


def _noise(link, secs=2.0, seed=SEED):
    rng = np.random.default_rng(seed)
    return rng.standard_normal(int(secs * link.fs)) * 0.01


def _one_frame_audio(link, snr_scale=1.0, seed=SEED):
    """A real KEEPALIVE burst at the link's tx rung, in mild noise."""
    rng = np.random.default_rng(seed)
    f = Frame(type=FrameType.KEEPALIVE, session_id=7, seq=0, payload=b"")
    audio, _rung = link.transmit([f])
    pad = rng.standard_normal(int(0.25 * link.fs)) * 0.01
    return np.concatenate([pad, audio * snr_scale + rng.standard_normal(audio.size) * 0.01, pad])


@pytest.fixture(scope="module")
def gated_link():
    return AdaptiveLink(acq_gate_k=GATE_K)


def test_gate_skips_noise_window(gated_link):
    heard, snr, used = gated_link.receive(_noise(gated_link), 3, idle=True)
    assert all(h is None for h in heard)
    assert gated_link.gate_skips >= 1
    assert not np.isfinite(snr)


def test_gate_skip_also_skips_anchor_rescue(gated_link):
    # Force an rx-rung != anchor so the rescue *would* run if not gated.
    gated_link._reported_snr = 12.0
    assert gated_link.rx_rung != gated_link.anchor
    before = gated_link.anchor_rescues
    gated_link.receive(_noise(gated_link, seed=SEED + 1), 3, idle=True)
    assert gated_link.anchor_rescues == before, "gated window must not anchor-rescue"
    gated_link._reported_snr = None


def test_gate_passes_real_frame(gated_link):
    heard, snr, used = gated_link.receive(_one_frame_audio(gated_link), 1, idle=True)
    assert any(h is not None for h in heard), "gate dropped a cleanly decodable frame"
    assert heard[0].type is FrameType.KEEPALIVE


def test_gate_off_is_todays_path():
    link = AdaptiveLink()          # no gate
    heard, snr, used = link.receive(_noise(link, secs=1.0), 1, idle=True)
    assert link.gate_skips == 0
    assert all(h is None for h in heard)


def test_audit_runs_ungated_and_counts():
    link = AdaptiveLink(acq_gate_k=GATE_K, acq_gate_audit_n=1)   # every window audited
    link.receive(_noise(link, secs=1.0), 1, idle=True)
    assert link.gate_audits == 1
    assert link.gate_skips == 0            # audited windows bypass the gate
    assert link.gate_audit_wrong == 0      # nothing decodable was dropped


# ---- pre-work defect fixes ----------------------------------------------- #

def test_reported_snr_not_updated_by_silence():
    """Review F11: a silent window's noise-vs-noise SNR must not steer rx_rung."""
    link = AdaptiveLink()          # gate off — this is today's path
    assert link._reported_snr is None
    link.receive(_noise(link, secs=1.0, seed=SEED + 2), 1)
    assert link._reported_snr is None, "silence overwrote the reported SNR"


def test_chase_combiners_keyed_by_rung_and_slot():
    """Review F3: two rungs' failed looks at one slot must not share an accumulator."""

    class _Res:
        def __init__(self, n):
            self.bits = None
            self.channel_llr = np.zeros(n)

    link = AdaptiveLink()
    r_a, r_b = link.anchor, [r for r in link.rungs if r != link.anchor][0]
    n_a, n_b = link.link(r_a).code.n, link.link(r_b).code.n
    link._to_frame(_Res(n_a), 0, r_a)
    link._to_frame(_Res(n_b), 0, r_b)     # same slot, different rung: crashed pre-fix
    assert (r_a, 0) in link._combiners and (r_b, 0) in link._combiners
    assert len(link._combiners) == 2


def test_in_session_windows_are_never_window_gated():
    """Fading shrinks the S&C metric on real bursts (measured: ratio 23 at +6 dB on the
    fading sim vs an AWGN -6 dB minimum of 70), so the window gate is IDLE-only; an
    in-session (idle=False) noise window must run the full ungated path."""
    link = AdaptiveLink(acq_gate_k=GATE_K)
    link.receive(_noise(link, secs=1.0), 1, idle=False)
    assert link.gate_skips == 0


def test_detection_floor_margin_below_deepest_breakpoint():
    """CI margin test (prd_acquisition_gate.md §6.5, review F8): the shipped k must detect
    at (and below) the deepest live-ladder breakpoint — realised −3.23 dB@4k, see the
    PROBE_SNR4K_DB comment for why that is not the −8 dB §6.5 asks for — so a
    future deeper rung breaks this test instead of silently hitting the gate.

    The claim is a *distribution* claim, not a per-seed one: the ACQ_GATE_K_RECOMMENDED
    comment records that ~1 % of realizations at the design point still cross any k in the
    binding window (the CFAR statistic's own bounded tail), so a fixed handful of seeds is
    not "no flake" — it is a tail lottery. Frame v4 exposed this: the +1 header byte
    (docs/reference/prd_frame_v4.md §5.1) reshapes the probe frame's payload symbols, and
    under it seed 31_001 lands at ratio 28.7 (< k=30), a single draw from that documented
    ~3 % tail while the median margin is ~55 (huge). So this asserts the ROC's real shape
    over a wider deterministic seed set: the tail below k is bounded (a deeper rung would
    push the whole distribution down, not just nick the tail), and the median clears k with
    comfortable margin — the property that actually protects against a deeper rung silently
    hitting the gate."""
    from arq.link import ACQ_GATE_K_RECOMMENDED
    from channel_sim.awgn import snr4k_noise_var, tx_power

    link = AdaptiveLink()
    ol = link.link(link.anchor)
    f = Frame(type=FrameType.KEEPALIVE, session_id=7, seq=0, payload=b"")
    audio, _ = link.transmit([f])
    # The probe level, stated honestly (P1 item 1.2, engineering review 2026-09-05 R3).
    # §6.5's *intent* is "3 dB below the deepest live breakpoint" (anchor ~ -5 dB => -8 dB),
    # but the pre-P1 line converted with the symbol rate's 4000/2400 factor on 48 kHz REAL
    # audio and took the power across the keying silence, so this guard has always probed at
    # a realised -3.23 dB@4k on the active-power basis (-4.66 dB against the silence-diluted
    # power). The label is now what is injected: same physical noise, honest number.
    # Moving the probe to a TRUE -8 dB is a design change, not a defect fix -- no k in
    # prd_acquisition_gate.md §6's window passes there (interpolated signal min ~8.6 vs the
    # noise max 27.7), so the gate itself would have to move. Routed to the owner as an open
    # question (P1 D-5); no k is changed here.
    PROBE_SNR4K_DB = -3.23
    sig_p = tx_power(audio)   # ACTIVE power -- the keying silence must not dilute the reference
    sd = float(np.sqrt(snr4k_noise_var(sig_p, PROBE_SNR4K_DB, link.fs, band="real")))
    ratios = []
    for seed in range(100):
        rng = np.random.default_rng(31_000 + seed)
        pad = rng.standard_normal(int(1.0 * link.fs)) * sd
        y = np.concatenate([pad, audio + rng.standard_normal(audio.size) * sd, pad])
        _res, info = ol.receive_burst(y, 1, gate_k=None)
        ratios.append(info.metric / max(info.metric_median, 1e-12))
    ratios = np.asarray(ratios)
    below = int((ratios < ACQ_GATE_K_RECOMMENDED).sum())
    # The tail below k is bounded (~1–3 % at the design point, per the ACQ constant's ROC).
    # A deeper rung would push the whole distribution below k, blowing well past this bound.
    assert below <= 5, (
        f"{below}/100 detections at the probe point fell under k={ACQ_GATE_K_RECOMMENDED} "
        f"(min {ratios.min():.1f}) — the gate has become a ceiling, not a bounded tail")
    # The median must clear k with real margin — the guard against a silently deeper rung.
    # Measured median at the probe point is ~54 (≈1.8× k); require ≥1.5× so a deeper rung,
    # which would pull the median down toward k, trips this before the tail bound.
    assert float(np.median(ratios)) >= 1.5 * ACQ_GATE_K_RECOMMENDED, (
        f"median detection ratio {np.median(ratios):.1f} at the probe point has collapsed "
        f"toward k={ACQ_GATE_K_RECOMMENDED} — a deeper rung is hitting the gate")


def test_gate_escalation_detects_connect_under_carrier():
    """A steady carrier floors the CFAR ratio to ~1 (self-similar at every lag), which
    made the gate deaf to CONNECTs sharing the channel with any birdie. The escalation
    ladder subtracts spectral lines and re-detects — measured 20/20 at C/S −10…+10 dB.
    C/S ≥ +20 dB (SIR −20, undecodable regardless) stays gated by design."""
    from arq.link import ACQ_GATE_K_RECOMMENDED

    link = AdaptiveLink()
    ol = link.link(link.anchor)
    f = Frame(type=FrameType.CONNECT, session_id=7, seq=0, payload=b"")
    audio, _ = link.transmit([f])
    sig_rms = float(np.sqrt(np.mean(audio ** 2)))
    for cs_db, seed in ((-10, 1), (0, 2), (6, 3), (10, 4)):
        rng = np.random.default_rng(71_000 + seed)
        pad = rng.standard_normal(int(1.0 * link.fs)) * 0.01
        y = np.concatenate([pad, audio + rng.standard_normal(audio.size) * 0.01, pad])
        amp = sig_rms * np.sqrt(2) * 10 ** (cs_db / 20)
        y = y + amp * np.sin(2 * np.pi * rng.uniform(400, 2600) * np.arange(y.size) / link.fs)
        res, info = ol.receive_burst(y, 1, gate_k=ACQ_GATE_K_RECOMMENDED)
        assert not info.gated, f"gated a CONNECT under a C/S {cs_db:+d} dB carrier"
    # and a carrier-squatted EMPTY channel is still (correctly) gated
    rng = np.random.default_rng(72_000)
    n = rng.standard_normal(int(3.0 * link.fs)) * 0.01
    n = n + 0.05 * np.sin(2 * np.pi * 900 * np.arange(n.size) / link.fs)
    _res, info = ol.receive_burst(n, 1, gate_k=ACQ_GATE_K_RECOMMENDED)
    assert info.gated, "carrier-only window passed the gate"


def test_control_frames_fly_at_the_anchor_and_survive_the_handshake_hole():
    """M7 + review C: the live wiring feeds each end its OWN forward measurement, so a
    responder that measured a +12.7 dB CONNECT used to answer CONNECT_ACK at the rung for
    +12.7 while the fresh initiator listened at the anchor with no upward rescue — the
    handshake failed at healthy SNR (the first field session decoded 0 CONNECT_ACKs).
    Anchor-pinned control closes the hole unilaterally."""
    responder = AdaptiveLink()
    responder._peer_snr = 12.7                  # the live station's wiring after a CONNECT
    ack = Frame(type=FrameType.CONNECT_ACK, session_id=9, end_of_turn=True)
    audio, rung = responder.transmit([ack])
    assert rung == responder.anchor, "CONNECT_ACK left the anchor"
    # `transmit` stamps a COPY (todo 2.5(d)), so the assertion moves to where it always
    # mattered: the rung on the WIRE. The caller's own frame is left alone
    # (test_chase_transfer.py::test_transmit_does_not_mutate_the_callers_frame).
    assert ack.rate_idx == 0, "transmit mutated the caller's frame"

    initiator = AdaptiveLink()                  # fresh: expects at the anchor
    rng = np.random.default_rng(81_000)
    y = audio + rng.standard_normal(audio.size) * 0.02
    heard, _snr, _used = initiator.receive(y, 1, expect_control=True)
    got = [h for h in heard if h is not None]
    assert got and got[0].type is FrameType.CONNECT_ACK
    assert got[0].rate_idx == responder.anchor, "rate_idx not stamped with the keyed rung"


def test_mixed_control_data_burst_is_rejected():
    """M7 review D: no emitter builds one today; keep it that way loudly."""
    link = AdaptiveLink()
    frames = [Frame(type=FrameType.DATA, seq=0, payload=b"x"),
              Frame(type=FrameType.DISCONNECT, end_of_turn=True)]
    with pytest.raises(ValueError):
        link.transmit(frames)


# ---- burst-k transition hole: transmit must fly at the block it was cut at ---- #

def test_transmit_ignoring_built_k_crashes_on_a_downshift():
    """Review 2026-08-29 (station burst-k transition hole): the deployed loop builds a burst
    at one k, then ``on_peer_report`` may move ``tx_rung`` across the 972↔1458 block boundary
    before the next turn transmits it. Encoding a 1458-cut frame at a k=972 rung raises inside
    ``Frame.to_bits`` — the live crash serve() loses the session on. With ``built_k`` omitted
    that path is still reachable, which is what makes passing ``built_k`` load-bearing."""
    link = AdaptiveLink()
    report(link, 1.0, 0.3)     # a k=972 rung (rung 3; +4...+16 dB now fly rungs 11/12, k=3888)
    assert link.link(link.tx_rung).k == 972
    frame = Frame(type=FrameType.DATA, seq=0,
                  payload=bytes(Frame.max_payload_bytes(1458)))
    with pytest.raises(ValueError):
        link.transmit([frame])                        # no built_k → encodes at k=972


def test_transmit_refuses_a_burst_cut_for_another_rung():
    """A DATA burst keys ``tx_rung``, and its ``built_k`` must be that rung's block. v5 retargeted a
    stale-k burst to a rung carrying its old k (with a k per robust rung that was the anchor, the
    derived geometry's livelock); since v7 the burst is cut again first (`refit_for_rung`), so a
    mismatch reaching ``transmit`` is a caller defect and raises rather than flying the wrong rung."""
    on3 = AdaptiveLink()
    report(on3, 1.0, 0.3)           # TX on rung 3, k=972
    assert on3.link(on3.tx_rung).k == 972
    f = Frame(type=FrameType.DATA, seq=0, payload=bytes(Frame.max_payload_bytes(3888)))
    with pytest.raises(ValueError, match="refit_for_rung"):
        on3.transmit([f], built_k=3888)


def test_refit_for_rung_recuts_a_stale_k_burst_for_the_keying_rung():
    """The ladder moved between the build and the key: the burst is cut again at the keying rung's
    block and flies there, its frames stamped with the rung keyed on a copy (M7, todo 2.5(d)).
    A matching ``built_k`` and ``built_k=0`` control leave the rule untouched."""
    from arq.link import refit_for_rung
    from arq.turn import TurnRole, TurnSession

    sess = TurnSession(TurnRole.INITIATOR, data=bytes(range(256)) * 20, session_id=7, k=1458,
                       compress=False)
    sess.on_burst([Frame(type=FrameType.CONNECT_ACK, session_id=7, end_of_turn=True)])
    action = sess._send_turn()
    assert action.built_k == 1458
    down = AdaptiveLink()
    report(down, 1.0, 0.3)         # the ladder moved to a k=972 rung
    assert down.link(down.tx_rung).k == 972
    action = refit_for_rung(down, sess, action)
    assert action.built_k == 972 and sess.k == 972
    frames = [f for f in action.frames if f.type is FrameType.DATA]
    assert frames and all(len(f.payload) <= Frame.max_payload_bytes(972) for f in frames)
    _a, r = down.transmit(action.frames, built_k=action.built_k)
    assert r == down.tx_rung and down.link(r).k == 972
    assert frames[0].rate_idx == 0, "transmit mutated the caller's frame"

    steady = AdaptiveLink()
    report(steady, 20.0, 0.3)
    _a, r = steady.transmit([Frame(type=FrameType.DATA, seq=0, payload=b"x")], built_k=1458)
    assert r == steady.tx_rung == 0
    ctl = AdaptiveLink()
    report(ctl, 20.0, 0.3)
    _a, r = ctl.transmit([Frame(type=FrameType.DISCONNECT, end_of_turn=True)], built_k=0)
    assert r == ctl.anchor


def test_rescue_success_drops_foreign_rung_combiners():
    """M7 review A′: a decode success at rung R proves the burst's waveform; accumulators
    at other rungs hold wrong-waveform LLRs and would pin the IDLE gate belt open."""

    class _Res:
        def __init__(self, n):
            self.bits = None
            self.channel_llr = np.zeros(n)

    link = AdaptiveLink()
    other = [r for r in link.rungs if r != link.anchor][0]
    link._to_frame(_Res(link.link(other).code.n), 0, other)     # poison at wrong rung
    assert (other, 0) in link._combiners
    link._drop_foreign_combiners(link.anchor)
    assert (other, 0) not in link._combiners


# ---- 1.7: chase-feed threshold follows --acq-gate ------------------------- #

def test_chase_feed_threshold_follows_acq_gate_k():
    """Task 1.7 (review §Chase, link.py:313): the station's --acq-gate must move the Chase
    *feed* test, not only the window gate. The feed threshold is compared against the CFAR
    ratio; with an operator-set ``acq_gate_k`` below the module recommendation, a look whose
    ratio sits between the two constants must be *fed* (accumulated), because the operator
    chose the looser gate. Pre-fix the feed test hardcoded ACQ_GATE_K_RECOMMENDED and this
    look was silently dropped from the combiner."""
    from arq.link import ACQ_GATE_K_RECOMMENDED

    k_low = ACQ_GATE_K_RECOMMENDED - 10.0     # operator picked a looser gate
    ratio_between = ACQ_GATE_K_RECOMMENDED - 5.0

    class _Info:
        gated = False
        metric = 1.0
        metric_median = 1.0
        cfar_ratio = ratio_between
        frame_start = -1

    class _FakeLink:
        def __init__(self, real, n):
            self.code = real.code           # real LDPC code — ChaseCombiner needs H, n
            self.fs = real.fs
            self.ota = real.ota
            # The combiner reads the rung's own decoder settings (todo 2.5(d)), so a stand-in
            # link must carry them too.
            self.decoder_iters = real.decoder_iters
            self.decoder_alpha = real.decoder_alpha
            self._n = n

        def receive_burst(self, audio, n_frames, gate_k=None, burst_len_of=None):
            n = self._n

            class _Res:  # a failed look carrying LLRs — the Chase-feed candidate
                bits = None
                channel_llr = np.zeros(n)
                snr4k_db = float("nan")
            return [_Res()], _Info()

    link = AdaptiveLink(acq_gate_k=k_low)
    real = link.link(link.anchor)
    n = real.code.n
    link._links[link.anchor] = _FakeLink(real, n)

    before = len(link._combiners)
    link._decode_at(link.anchor, np.zeros(100), 1)
    assert len(link._combiners) == before + 1, (
        "a ratio above the operator's acq_gate_k was not fed to Chase — the feed test "
        "ignored --acq-gate and used the module constant")


# ---- 1.8: combiner domain enforcement under SACK renumbering -------------- #

def test_out_of_order_sack_clears_slot_accumulators():
    """Task 1.8 (review §Chase, link.py:95): the (rung, slot) key assumes a retransmitted
    burst restarts at the receiver's next-expected sequence. An out-of-order SACK breaks
    that: post-WS1 the peer keeps the SACKed chunks queued (no-renege) but SUPPRESSES them
    from its next burst, so the still-owed chunks slide down into the low slots — slot 0's
    occupant changes, summing the looks cross-corrupts the combine (the review's s1+s3
    cross-sum). When this end transmits an ack that carries out-of-order SACK bits, the
    accumulators must be dropped."""

    class _Res:
        def __init__(self, n):
            self.bits = None
            self.channel_llr = np.zeros(n)

    link = AdaptiveLink()
    r = link.anchor
    # Two held looks, as if slot 0 (s1) and slot 1 (s3) each failed once.
    link._to_frame(_Res(link.link(r).code.n), 0, r)
    link._to_frame(_Res(link.link(r).code.n), 1, r)
    assert link._combiners, "precondition: accumulators present"

    # This end now sends a KEEPALIVE ack whose SACK bitmap is non-zero: it acknowledges
    # frames received past the cumulative-ack hole, so the peer will suppress those chunks
    # and reshuffle its next burst (no-renege: suppressed, not retired). The seq field
    # carries the SACK bitmap for a non-DATA frame (TurnSession._frame).
    ack = Frame(type=FrameType.KEEPALIVE, session_id=7, ack_seq=2, seq=0b101,
                end_of_turn=True)
    link.transmit([ack])
    assert not link._combiners, (
        "out-of-order SACK renumbers the peer's queue — stale slot accumulators would "
        "cross-sum different codewords and must be cleared")


def test_an_unchanged_ack_keeps_accumulators():
    """Task 1.8 companion, RESTATED for the widened trigger (todo 2.5(c)).

    The trigger is now "our acknowledgement state CHANGED", not "SACK bits are set". A
    cumulative advance does renumber the peer's queue — the still-owed chunks slide down —
    so it clears, which is the whole point of widening (it closes the contiguous-run-longer-
    than-SACK_WIDTH case, where the frontier moves and the bitmap stays empty). What must
    NOT clear is a REPEAT that proves nothing moved: that is the deep-SNR / total-loss
    regime where Chase is the only thing delivering, and clearing there would kill the
    feature the test was written to protect.
    """

    class _Res:
        def __init__(self, n):
            self.bits = None
            self.channel_llr = np.zeros(n)

    link = AdaptiveLink()
    r = link.anchor
    n = link.link(r).code.n
    ack = Frame(type=FrameType.KEEPALIVE, session_id=7, ack_seq=3, seq=0,
                end_of_turn=True)     # seq == 0: no out-of-order holes

    # A frontier that MOVED (0 -> 3) reshuffles the peer's queue: the slot keys are suspect.
    link._to_frame(_Res(n), 0, r)
    assert (r, 0) in link._combiners
    link.transmit([ack])
    assert (r, 0) not in link._combiners, "a frontier advance must retire slot keys"
    assert link.chase_evictions == 1

    # The same ack again: nothing moved, so a live accumulator must survive.
    link._to_frame(_Res(n), 0, r)
    assert (r, 0) in link._combiners
    link.transmit([ack])
    assert (r, 0) in link._combiners, \
        "an unchanged ack dropped live accumulators — Chase is defeated wholesale"
    assert link.chase_evictions == 1


# ---- 1.12: rate-operand symmetry across the wire quantization ------------- #

def _measure_and_store(link, snr):
    """Drive the SNR-store path AdaptiveLink._decode_at uses on a decoded window, with a
    fake link+result so the test is pure arithmetic (no modem run). Exercises the exact
    ``self._reported_snr = ...`` assignment under test at link.py:328."""

    good = Frame(type=FrameType.KEEPALIVE, session_id=7, seq=0, payload=b"")

    class _Res:
        bits = good.to_bits(link.link(link.anchor).k)   # a real, CRC-valid frame
        channel_llr = None
        snr4k_db = float(snr)

    class _Info:
        gated = False
        metric = 1.0
        metric_median = 1.0
        cfar_ratio = 1e9
        frame_start = -1

    class _FakeLink:
        def __init__(self, real):
            self.code = real.code
            self.fs = real.fs
            self.ota = real.ota

        def receive_burst(self, audio, n_frames, gate_k=None, burst_len_of=None):
            return [_Res()], _Info()

    real = link.link(link.anchor)
    link._links[link.anchor] = _FakeLink(real)
    link._decode_at(link.anchor, np.zeros(100), 1)


def test_reported_snr_is_stored_dequantized_for_rung_symmetry():
    """Task 1.12 (review §held-up, link.py:328): rx_rung prediction must evaluate the same
    operand the peer selected on — the dequantized wire value, not the raw float. A raw SNR
    within half a quantization step of a rung boundary rounds to a wire value on the other
    side of the boundary, so tx_rung (peer's view, from the wire value) and rx_rung (our
    prediction, from the stored measurement) split persistently. Sweep a boundary-adjacent
    band and assert zero splits; the store must round-trip through the wire quantization."""
    from arq.frame import dequantize_snr, quantize_snr

    # Find rung boundaries in the swept band, then probe SNRs straddling each by < 0.25 dB.
    probe = AdaptiveLink()
    boundaries = []
    prev = probe._rung_for(-2.0)
    x = -2.0
    while x < 22.0:
        cur = probe._rung_for(x)
        if cur != prev:
            boundaries.append(x)
        prev = cur
        x += 0.05
    assert boundaries, "no rung boundary found in the swept band — widen the probe"

    # WS2.y: the expectation is no longer stored at decode time — it is recorded in `transmit`
    # from the report byte actually keyed, so the quantization is applied by construction. Key a
    # real report and let the peer select from the same wire byte.
    for b in boundaries:
        for delta in np.arange(-0.24, 0.25, 0.03):
            snr = float(b + delta)
            link = AdaptiveLink()
            f = Frame(type=FrameType.KEEPALIVE, session_id=7, end_of_turn=True, snr_q=quantize_snr(snr))
            link.transmit([f], built_k=0)
            # Frame v9: the peer keys the command the keyed frame carries (mapped from its quantized report).
            link.on_peer_report(dequantize_snr(f.snr_q), link.command_for(f.snr_q, f.report_doppler_q))
            assert link.tx_rung == link.rx_rung, (
                f"tx/rx rung split at boundary {b:.2f}+{delta:.2f}: "
                f"tx={link.tx_rung} rx={link.rx_rung} "
                f"(stored={link._reported_snr}, wire={link._peer_snr})")


# ---- Stage-4.5c: nit-2 (anchor_bits robust to a robust anchor) ------------ #

def test_nit2_anchor_bits_reads_the_actual_anchor_block_not_a_hardcoded_972():
    """Nit-2 (prd_robust_mode.md review): `AdaptiveLink.k` / `anchor_bits` must read the anchor's
    ACTUAL block, so a robust-anchored session (k=96) computes correctly instead of assuming the
    coherent k=972. A cold-start session still anchors coherent (972 by construction), but a
    session pinned to a robust rung anchors at k=96 — the latent miscompute the review flagged."""
    coherent = AdaptiveLink()
    assert coherent.k == coherent.anchor_bits == 972       # coherent anchor, by construction
    assert coherent.k == coherent.link(coherent.anchor).k
    robust = AdaptiveLink(rungs=[4, 5, 6], adaptive=False)
    assert robust.anchor == 4                              # shallow crawl anchor (cold-start rule)
    assert robust.k == robust.anchor_bits == robust.link(4).k == 448, (     # rung 4's DATA block since v8
        "anchor_bits assumed k=972 — a robust-anchored session miscomputes its block")


# ---- Stage-4.5c: robust control routing (option-1) ------------------------ #

def test_healthy_session_keeps_control_on_the_coherent_anchor_m7_unchanged():
    """M7 must NOT regress for the session's control: with robust_control off (default) every control frame rides the
    coherent anchor; with it on, the call is robust (4b, `prd_connection_setup_2026-11-25.md` §2 item 1), and once
    the peer has commanded a healthy +12 dB path the session's control rides the anchor again -- the opening's robust
    latch does not outlive the first command."""
    link = AdaptiveLink()
    for ftype in (FrameType.CONNECT, FrameType.CONNECT_ACK, FrameType.ACK, FrameType.DISCONNECT):
        _a, rung = link.transmit([Frame(type=ftype, session_id=9, end_of_turn=True)])
        assert rung == link.anchor, f"{ftype.name} left the coherent anchor without robust control -- M7 regressed"
    link = AdaptiveLink(robust_control=True)
    _a, rung = link.transmit([Frame(type=FrameType.CONNECT, session_id=9, payload=b"\x00" * 6, end_of_turn=True)])
    assert rung == 7, f"the call did not open on the robust family's first tier: got {rung}"
    assert link._route_control_robust(), "the caller does not listen for the robust CONNECT_ACK"
    _commanded(link, 12.0)                                 # the peer's first command: a healthy path
    for ftype in (FrameType.ACK, FrameType.DISCONNECT):
        _a, rung = link.transmit([Frame(type=ftype, session_id=9, end_of_turn=True)])
        assert rung == link.anchor, f"{ftype.name} left the anchor after a healthy command -- the latch outlived it"


def test_robust_control_needs_the_capability_negotiated():
    """The `robust_control` capability is the switch: without it, even a below-floor path keeps
    control coherent (a v4-without-robust peer degrades gracefully, §3 Duty A)."""
    link = AdaptiveLink()                                  # capability OFF
    link._peer_snr = -18.0                                 # deep path
    _a, rung = link.transmit([Frame(type=FrameType.CONNECT, session_id=9, payload=b"\x00" * 6,
                                    end_of_turn=True)])
    assert rung == link.anchor, "routed robustly without the capability negotiated"



def _commanded(link, snr):
    """Steer the sender's control as its peer does (frame v9, one decider per direction): the command the peer's
    receiver keys for a measurement of ``snr`` dB@4k, its tier H-ctl's rule; ``None`` is no command."""
    from arq.frame import DOPPLER_UNKNOWN, quantize_snr
    link._peer_cmd = None if snr is None else link.command_for(quantize_snr(snr), DOPPLER_UNKNOWN)

def test_below_floor_snr_routes_control_onto_the_robust_waveform():
    """The fallback trigger, half 1 (§8.4 note 1): a reported SNR below the coherent floor
    (−5 dB@4k) routes control onto the robust waveform even without the engaged latch —
    the path is already sub-coherent-floor, so control must be the most robust thing on the wire."""
    link = AdaptiveLink(robust_control=True)
    _commanded(link, -18.0)                                # below the −5 dB coherent floor
    # CONNECT -> the H-ctl ladder, one tier deeper per attempt and rung 6 (the only routing
    # clearing −17/−20) last (W-v5 B4); a CONNECT_ACK with no CONNECT heard -> rung 6.
    rungs = [link.transmit([Frame(type=FrameType.CONNECT, session_id=9, payload=b"\x00" * 6,
                                  end_of_turn=True)])[1] for _ in range(4)]
    assert rungs == [7, 5, 6, 6], f"CONNECT tiers {rungs}"
    _a, rung = link.transmit([Frame(type=FrameType.CONNECT_ACK, session_id=9, payload=b"\x00" * 6,
                                    end_of_turn=True)])
    assert rung == 6, f"CONNECT_ACK not routed to rung-6: got {rung}"
    # Lean control between −17 and −5 -> rung-5 (b50 R3 clears −17).
    _commanded(link, -12.0)
    _a, rung = link.transmit([Frame(type=FrameType.ACK, session_id=9, ack_seq=3,
                                    end_of_turn=True)])
    assert rung == 5, f"lean ACK at −12 not on rung-5: got {rung}"
    # Lean control below −17 -> rung-6 (rung-5 b50 only reaches −17).
    _commanded(link, -20.0)
    _a, rung = link.transmit([Frame(type=FrameType.DISCONNECT, session_id=9, end_of_turn=True)])
    assert rung == 6, f"lean DISCONNECT at −20 not on rung-6: got {rung}"


def test_the_call_escalates_one_tier_per_unanswered_connect_before_any_report():
    """4b §2 item 2: with no peer report yet (`_peer_snr` None) the first CONNECT is rung 7's robust frame, and each
    unanswered call goes one H-ctl tier deeper (7, 5, 6), rung 6 repeated; nothing waits for a coherent attempt."""
    link = AdaptiveLink(robust_control=True)
    assert link._peer_snr is None                          # no report yet (fresh CONNECT)
    rungs = [link.transmit([Frame(type=FrameType.CONNECT, session_id=9, payload=b"\x00" * 6,
                                  end_of_turn=True)])[1] for _ in range(4)]
    assert rungs == [7, 5, 6, 6], f"CONNECT tiers {rungs}"


def test_robust_control_not_available_on_a_coherent_only_ladder():
    """Graceful degradation: a session pinned to a coherent-only rung subset (no rung 6) keeps
    control coherent even with the capability set and the fallback engaged — there is no robust
    rung to route onto (the append-only ladder's interop guarantee)."""
    link = AdaptiveLink(robust_control=True, rungs=[3, 11, 0], adaptive=False)
    link.engage_robust_establishment()
    link._peer_snr = -18.0
    _a, rung = link.transmit([Frame(type=FrameType.CONNECT, session_id=9, end_of_turn=True)])
    assert rung == link.anchor == 3, "routed robustly with no robust rung on the ladder"


def _deepest_tier(link: AdaptiveLink) -> None:
    """Engage robust establishment and advance the H-ctl CONNECT ladder (W-v5 B4) to its last
    tier, rung 6's 232-bit geometry: the deep CONNECT these tests pin, reached on the third
    attempt after rung 7's and rung 5's."""
    link.engage_robust_establishment()
    link._connect_attempts = len(link._connect_tiers()) - 1


def test_robust_connect_round_trips_bit_exact_at_minus_17_and_minus_20():
    """The establishment-at-depth core: a CONNECT keyed onto the robust waveform decodes
    bit-exact through the real HF channel at −17 AND −20 dB@4k (option-1 routing, §7.3).
    This is the per-waveform floor the wall-clock sim then holds end-to-end."""
    from radio.tnc import make_hf_channel

    tx = AdaptiveLink(robust_control=True)
    _deepest_tier(tx)
    conn = Frame(type=FrameType.CONNECT, session_id=42, payload=b"\x00" * 12, end_of_turn=True)
    audio, rung = tx.transmit([conn])
    assert rung == 6
    # The robust waveform runs at fs=4000 (the coherent anchor's fs is 48000 — the two families
    # genuinely run at different sample rates); the channel must match the robust link's fs, not
    # the coherent anchor's, or the AWGN/CFO calibration is applied to the wrong rate.
    robust_fs = tx._robust_ctl_link(6, 232).fs
    for snr in (-17.0, -20.0):
        oks = 0
        for seed in range(8):
            ch = make_hf_channel(robust_fs, cfo_hz=0.0, snr4k_db=snr, seed=seed + 900)
            rx = AdaptiveLink(robust_control=True)
            rx.engage_robust_establishment()
            heard, _s, used = rx.receive(ch(audio), 1, expect_control=True)
            got = [h for h in heard if h is not None]
            if got and got[0].type is FrameType.CONNECT and used == 6:
                oks += 1
        # A clean-margin waveform floor: 8/8 measured; require the strong majority so a genuine
        # regression (not a single tail draw) trips it (CLAUDE.md: sweep, don't sample).
        assert oks >= 7, f"robust CONNECT decoded {oks}/8 at {snr} dB — establishment floor lost"


def test_idle_responder_decodes_a_robustly_routed_connect():
    """A responder waiting for the deep CONNECT is IDLE (not `expect_control`), yet a robust-
    engaged responder is precisely waiting for a robustly-routed CONNECT, so `receive(idle=True)`
    must decode it on the robust waveform — the receive-side symmetry of the routing."""
    from radio.tnc import make_hf_channel

    tx = AdaptiveLink(robust_control=True)
    _deepest_tier(tx)
    conn = Frame(type=FrameType.CONNECT, session_id=42, payload=b"\x00" * 6, end_of_turn=True)
    audio, _r = tx.transmit([conn])
    robust_fs = tx._robust_ctl_link(6, 232).fs      # fs=4000, not the coherent anchor's 48000
    ch = make_hf_channel(robust_fs, cfo_hz=0.0, snr4k_db=-17.0, seed=901)
    rx = AdaptiveLink(robust_control=True)
    rx.engage_robust_establishment()          # a responder that fell to the deep path
    heard, _s, used = rx.receive(ch(audio), 1, idle=True)
    got = [h for h in heard if h is not None]
    assert got and got[0].type is FrameType.CONNECT and used == 6, (
        "an IDLE robust-engaged responder did not decode the robustly-routed CONNECT")


def test_robust_control_burst_must_be_single_frame():
    """The robust waveform is floor-family — one frame per key-down — so a multi-frame robust
    control burst is a caller defect and is rejected loudly, never silently truncated."""
    link = AdaptiveLink(robust_control=True)
    link.engage_robust_establishment()
    frames = [Frame(type=FrameType.ACK, session_id=9, end_of_turn=False),
              Frame(type=FrameType.ACK, session_id=9, end_of_turn=True)]
    with pytest.raises(ValueError):
        link.transmit(frames)


# --------------------------------------------------------------------------- #
# todo 0.7 (R1, docs/reference/engineering_review_2026-09-05): an IDLE responder
# must be able to HEAR a robustly-routed CONNECT it was never told to expect, and
# latch on that evidence. Before this, both halves of the gate were unreachable
# for a cold responder: `_route_control_robust()` needs either the engaged latch
# (which only the initiator's own failed-CONNECT counter sets) or a `_peer_snr`
# report (which requires having already decoded the peer). The station's
# --robust-establish was therefore one-directional and deep establishment could
# only work if a human engaged both ends by hand.
# --------------------------------------------------------------------------- #

def _robust_connect_audio(session_id=42, payload=b"\x00" * 6):
    """A CONNECT keyed onto the rung-6 (b25 R3) deep waveform, and its sample rate."""
    tx = AdaptiveLink(robust_control=True)
    _deepest_tier(tx)
    conn = Frame(type=FrameType.CONNECT, session_id=session_id, payload=payload,
                 end_of_turn=True)
    audio, rung = tx.transmit([conn])
    assert rung == 6
    return audio, tx._robust_ctl_link(6, 232).fs


def test_an_idle_responder_hears_a_robust_connect_without_being_engaged():
    """No manual ``engage_robust_establishment()`` anywhere on the receiver.

    This is 0.7's whole content. A responder that has heard nothing has no SNR report and no
    latch, so the old ``_route_control_robust()`` gate answered False on every IDLE window and
    the deep CONNECT being keyed at it was never even attempted. The new condition is
    AVAILABILITY -- the operator asked for robust control and rung 6 is on this ladder --
    which is a fact the responder knows before it has heard anything.
    """
    from radio.tnc import make_hf_channel

    audio, robust_fs = _robust_connect_audio()
    ch = make_hf_channel(robust_fs, cfo_hz=0.0, snr4k_db=-17.0, seed=903)
    rx = AdaptiveLink(robust_control=True)          # capability only; NOT engaged
    assert rx.robust_engaged is False
    heard, _s, used = rx.receive(ch(audio), 1, idle=True)
    got = [h for h in heard if h is not None]
    assert got and got[0].type is FrameType.CONNECT and used == 6, (
        "an un-engaged IDLE responder did not hear the robustly-routed CONNECT")


def test_hearing_a_robust_connect_engages_the_responder():
    """The latch is evidence-triggered: the decode itself engages the deep path.

    A responder that heard a rung-6 CONNECT has direct evidence the path is deep, and its
    CONNECT_ACK must go back the same way -- a coherent answer to a deep CONNECT is a reply the
    peer cannot hear. The alternative the todo proposed (latch after N silent IDLE windows)
    needs a constant to tune, cannot tell a deep peer from an empty frequency, and pays a
    27-95 s robust CONNECT_ACK for every false latch.
    """
    from radio.tnc import make_hf_channel

    audio, robust_fs = _robust_connect_audio()
    ch = make_hf_channel(robust_fs, cfo_hz=0.0, snr4k_db=-17.0, seed=903)
    rx = AdaptiveLink(robust_control=True)
    heard, _s, _u = rx.receive(ch(audio), 1, idle=True)
    assert any(h is not None for h in heard), "setup: the CONNECT did not decode"
    assert rx.robust_engaged is True, "the decode did not latch robust establishment"
    _ack_audio, ack_rung = rx.transmit(
        [Frame(type=FrameType.CONNECT_ACK, session_id=42, payload=b"\x00" * 6,
               end_of_turn=True)])
    assert ack_rung == 6, f"CONNECT_ACK answered on rung {ack_rung}, not the deep rung 6"


def test_a_coherent_session_never_engages_robust_routing():
    """M7 non-regression: the healthy path must not pay the crawl tax.

    An IDLE robust-CAPABLE station that hears a *coherent* CONNECT ends un-engaged and answers
    at the anchor. The new IDLE scan runs first and costs one failed robust acquisition
    (~0.1 s per candidate), but it must not change the outcome -- if a coherent CONNECT could
    latch the deep path, every healthy session would answer at 27-95 s per control frame.
    """
    from radio.tnc import make_hf_channel

    tx = AdaptiveLink()          # a caller without robust control keys a coherent CONNECT (a capable one calls robust, 4b)
    conn = Frame(type=FrameType.CONNECT, session_id=42, payload=b"\x00" * 6, end_of_turn=True)
    audio, rung = tx.transmit([conn])
    assert rung == tx.anchor == 3, "setup: the CONNECT did not fly coherently"
    ch = make_hf_channel(tx.link(3).fs, cfo_hz=4.0, snr4k_db=6.0, seed=904)
    rx = AdaptiveLink(robust_control=True)
    heard, _s, used = rx.receive(ch(audio), 1, idle=True)
    got = [h for h in heard if h is not None]
    assert got and got[0].type is FrameType.CONNECT and used == 3
    assert rx.robust_engaged is False, "a coherent CONNECT latched the deep path"
    _a, ack_rung = rx.transmit(
        [Frame(type=FrameType.CONNECT_ACK, session_id=42, payload=b"\x00" * 6,
               end_of_turn=True)])
    assert ack_rung == 3, f"a healthy session answered on rung {ack_rung}, not the anchor"


def test_robust_scan_does_not_false_trigger_on_noise():
    """200 noise-only IDLE windows: zero frames, and the latch stays off.

    What this BOUNDS, not proves. A false robust frame needs a CRC-16 collision on one of the
    three candidates AND its own acquisition to fire, so the analytic ceiling is
    3 x 2^-16 ~= 4.6e-5 per window and the true rate is lower; 200 windows cannot resolve
    that, and no cheap test can. What 200 windows do resolve is a *systematic* false trigger --
    a decoder that hallucinates on noise at a percent-level rate, which is the failure that
    would matter.

    The cost of a false frame, and why it is worth bounding at all: the robust scan runs
    BEFORE the coherent path in :meth:`AdaptiveLink.receive`, so a false frame does not merely
    waste 0.3 s -- it CONSUMES the window, and a coherent CONNECT arriving in it is never
    attempted. The price of a miss is one retried CONNECT; the price of a false hit is a
    silently-dropped real one.
    """
    rx = AdaptiveLink(robust_control=True)
    fs = rx._robust_ctl_link(6, 232).fs
    rng = np.random.default_rng(20260905)
    n = int(1.5 * fs)
    false_frames = 0
    for _ in range(200):
        heard, _s, _u = rx.receive(rng.standard_normal(n) * 0.01, 1, idle=True)
        false_frames += sum(h is not None for h in heard)
    assert false_frames == 0, f"{false_frames}/200 noise windows produced a frame"
    assert rx.robust_engaged is False, "noise latched robust establishment"


def test_anchor_rescue_survives_a_cross_family_misprediction():
    """The rescue path (``arq/link.py`` ``receive``: retry at the anchor) across 48 kHz/4 kHz.

    This is the measurement that justifies ``capture_fs`` (R1 / D-2). ``rx_rung`` flips from
    the coherent anchor to the rung-4 crawl at the +1.0 dB@4k crossover, and a report within
    half a quantization step of it lands the two ends on different families -- exactly where
    prediction is least reliable. A station that recorded at ``rx_rung``'s 4 kHz would have a
    2 kHz Nyquist, so the coherent burst the peer actually keyed (occupying -120..3120 Hz)
    would be irreversibly aliased away: the rescue could not decode it, no rung
    re-prediction could, and neither could an offline re-run of the dumped window.

    Recorded at ``capture_fs``, one recording carries both possibilities: the wrong-family
    first attempt fails, the anchor retry decodes, and ``anchor_rescues`` counts it.
    """
    from arq.rate_control import DEFAULT_LADDER
    from radio.tnc import make_hf_channel

    tx = AdaptiveLink()
    f = Frame(type=FrameType.KEEPALIVE, session_id=7, seq=0, payload=b"")
    audio, rung = tx.transmit([f])
    assert rung == tx.anchor == 3

    rx = AdaptiveLink()
    # Just under the coherent family's crossover -> a 4 kHz robust rung. DERIVED, not typed: it
    # was 0.0 dB@4k while rung 3 was the deepest coherent rung (floor 0.0 + margin 1.0); rung 10
    # (2026-10-08, BACKLOG P-mid) moved the crossover below it, and a typed 0.0 now predicts a
    # coherent rung -- correctly, and no longer the scenario this test is about.
    coherent_cross = min(DEFAULT_LADDER[r].snr_floor_db for r in rx.rungs
                         if DEFAULT_LADDER[r].mode == "turbo") + rx._ctl.margin_db
    rx._reported_snr = coherent_cross - 1.0
    # The PROPERTY is cross-family, not a rung number: the receiver predicts a 4 kHz
    # split-baud rung while the peer keys the 48 kHz coherent anchor. Which one it predicts
    # moved when rung 7 was appended (2026-09-22) -- at 0.0 dB@4k the controller now returns
    # rung 7, because rung 3's floor+margin is +1.0 and rung 7 delivers 3.7x rung 4 at the
    # same depth. Pinning the index here would fail on every future mid-ladder rung while the
    # scenario it tests is unchanged.
    assert DEFAULT_LADDER[rx.rx_rung].mode == "robust", (
        f"expected a cross-family prediction, got rung {rx.rx_rung} "
        f"({DEFAULT_LADDER[rx.rx_rung].mode})")
    assert rx.link(rx.rx_rung).fs == 4000.0
    assert rx.capture_fs == 48000.0

    ch = make_hf_channel(rx.capture_fs, cfo_hz=4.0, snr4k_db=8.0, seed=905)
    rec = ch(audio)                            # ONE recording, at the capture rate
    before = rx.anchor_rescues
    heard, _snr, used = rx.receive(rec, 1, fs=rx.capture_fs)
    got = [h for h in heard if h is not None]
    assert got and got[0].type is FrameType.KEEPALIVE, (
        "the cross-family rescue lost the burst")
    assert used == 3, f"decoded at rung {used}, not the anchor"
    assert rx.anchor_rescues == before + 1, "the rescue path was not the one that fired"


def test_a_window_that_decodes_nothing_reports_no_snr_not_a_fabricated_one():
    """SNR contract at the source (`arq/link.py` receive): when no frame of ours decodes,
    `receive` returns NaN, not the SNR it measured on the rung it tried. A finite SNR from a
    failed decode is garbage under cross-fs -- a 4 kHz crawl burst scored on the 48 kHz coherent
    rung reads ~10.8 dB off -- and would drive the rate loop the wrong way (the runaway the
    cold-start re-cut fix surfaced; the fix returns NaN so on_burst and on_peer_report ignore it).
    """
    link = AdaptiveLink()
    heard, snr, used = link.receive(_noise(link, secs=1.0), 1, idle=False)
    assert all(h is None for h in heard), "pure noise must decode nothing"
    assert np.isnan(snr), f"a window that decoded nothing must report NaN, got {snr:+.2f}"


def test_observe_delivery_is_a_noop_before_any_decoded_window():
    """Receive-side OLLA feed (WS2.y): `observe_delivery` corrects the rung the last DECODED burst
    arrived at; before any window has decoded there is no rung and no measurement, so it must not
    touch the offset. (Pre-WS2.y the no-op condition was "no DATA burst transmitted yet".)"""
    link = AdaptiveLink()
    assert link._last_rx_rung is None
    off = link.observe_delivery(0, 5)
    assert off == link.olla_offset_db == 0.0


def test_observe_delivery_corrects_the_decoded_receive_point():
    """After a decode records the rung and its measured SNR, a run of losses (frames of the
    announced burst we did not decode) drives the offset down in every regime, and on a rung the
    surface prices on its waterfall SLOPE a run of decodes drives it back up. +8 dB@4k at Doppler
    0.1 Hz is 8-PSK, on-slope, so both directions are exercisable. The rung/SNR a real decode
    stores (`_decode_at`) are set directly: this pins the control law, not the PHY."""
    link = AdaptiveLink()
    report(link, 8.0, 0.1)                      # the Doppler operand the report map uses
    link._last_rx_rung, link._last_rx_snr = link._rung_for(8.0), 8.0
    base = link.olla_offset_db
    link.observe_delivery(0, 8)                        # eight frames of the burst lost
    assert link.olla_offset_db < base, "losses must back the reported SNR off"
    down = link.olla_offset_db
    link.observe_delivery(8, 0)                        # eight decodes on an on-slope rung
    assert link.olla_offset_db > down, "decodes on a priceable on-slope rung recover the offset"


def test_the_outer_loop_never_moves_our_own_transmit_rung():
    """WS2.y, the defect's root: our OLLA offset must reach the peer only through the SNR we
    report. `tx_rung` maps the peer's wire report with NO offset of ours, so an offset of any size
    leaves it where the report alone puts it — the rule that makes `rx_rung == peer.tx_rung`."""
    link = AdaptiveLink()
    report(link, 12.0, 0.3)
    base = link.tx_rung
    for off in (-10.0, -3.0, 3.0, 10.0):
        link._ctl.snr_offset_db = off
        assert link.tx_rung == base, f"offset {off:+} moved our own TX rung"


def test_silence_counts_for_s2_but_no_longer_moves_the_report():
    """Rate control revision 3 step 2, the narrower form (owner 2026-11-27, ported 2026-11-29 for BACKLOG 2s): a silent
    window still counts toward S2's walk, but the report does not step down; the dead-rung ledger does that job."""
    link = AdaptiveLink()
    before = link.olla_offset_db
    for _ in range(5):
        link.observe_silence()
    assert link.olla_offset_db == pytest.approx(before)
    assert link.silence_steps == 5


def test_dark_windows_kill_the_commanded_rung_and_the_command_falls_slower():
    """BACKLOG 2s's mechanism (bench 2026-11-29 s333, protosim with rung 14 erased: `main` 0 of 8 sessions): a receiver
    that commanded a rung and hears nothing of it bills it one lost frame a window; after Mercury's run it is dead and
    the command names the best slower rung, where the report alone would keep commanding it."""
    from arq.frame import dequantize_snr, quantize_snr
    from arq.link import DeliveryFeed, feed_outer_loop, _feed_ledger
    from arq.rate_control import DEFAULT_LADDER

    class _Sess:
        ingested_frames: list = []
        clock = staticmethod(lambda: _Sess.now)
        now = 0.0

    link = AdaptiveLink(robust_control=True)
    snr_q = quantize_snr(-12.5)
    rung, _, _ = link.command_for(snr_q, 255)
    link._report_rungs.append(rung)                     # what this end commanded its peer
    feed, quiet = DeliveryFeed(), _Sess()
    for k in range(6):
        _Sess.now = 60.0 * (k + 1)
        feed_outer_loop(link, quiet, True, feed)
        _feed_ledger(link, quiet, True)
    assert rung in link._ledger.dead_set(_Sess.now)
    moved, _, _ = link.command_for(snr_q, 255)
    assert moved != rung and DEFAULT_LADDER[moved].info_bps < DEFAULT_LADDER[rung].info_bps
    assert link.olla_offset_db == pytest.approx(0.0)    # the report itself never moved


# ---- option A: the third anchor pass (owner gate 2026-09-14) ------------------------------- #

def _command_two_off_anchor_rungs(link) -> tuple[int, int]:
    """Put two wire reports on ``link`` that command two DISTINCT non-anchor rungs at the
    anchor's sample rate (the on-air shape: sessions 110/111 commanded 5 then 6 / 7). Returns
    ``rx_rungs`` afterwards. The SNRs are searched, not hard-coded, so a moved rung map fails the
    precondition loudly instead of silently testing a two-pass window."""
    from arq.frame import dequantize_snr, quantize_snr

    anchor_fs = link.link(link.anchor).fs
    chosen: list[int] = []
    for snr in np.arange(30.0, 0.0, -0.5):
        snr = dequantize_snr(quantize_snr(float(snr)))
        rung = link._rung_for(snr, link._path_doppler)
        if rung != link.anchor and link.link(rung).fs == anchor_fs and rung not in chosen:
            chosen.append(rung)
            link._reported_snr = snr
        if len(chosen) == 2:
            break
    assert len(chosen) == 2 and link.anchor not in link.rx_rungs, (chosen, link.rx_rungs)
    return link.rx_rungs


def test_third_anchor_pass_hears_a_disconnect_after_two_off_anchor_commands():
    """The 2026-09-14 on-air defect, on the real receive path.

    An ACTIVE responder whose last two distinct commands were both off the anchor received the
    initiator's DISCONNECT, which flies the anchor (M7), and decoded at neither commanded rung.
    Replayed offline on the saved session-111 window, rung v4-7 and rung v4-5 gave nothing and rung 3
    gave the DISCONNECT. Here the burst is a real anchor-rung DISCONNECT through the 48 kHz HF
    channel at +10 dB@4k: passes 1 and 2 must fail, the third anchor pass must deliver it, and
    the window must report three passes and one rescue.
    """
    from radio.tnc import make_hf_channel

    tx = AdaptiveLink()
    f = Frame(type=FrameType.DISCONNECT, session_id=7, seq=0, payload=b"")
    audio, rung = tx.transmit([f])
    assert rung == tx.anchor

    rx = AdaptiveLink()
    newest, prev = _command_two_off_anchor_rungs(rx)
    assert rx.rx_pass_plan() == (newest, prev, rx.anchor)

    rec = make_hf_channel(rx.capture_fs, cfo_hz=4.0, snr4k_db=10.0, seed=914)(audio)
    before = rx.anchor_rescues
    heard, snr, used = rx.receive(rec, 1, fs=rx.capture_fs)     # expect_control False: ACTIVE
    got = [h for h in heard if h is not None]
    assert got and got[0].type is FrameType.DISCONNECT, "the third pass did not hear the DISCONNECT"
    assert used == rx.anchor and rx.last_decode_rung == rx.anchor
    assert rx.last_decode_passes == 3
    assert rx.anchor_rescues == before + 1
    assert np.isfinite(snr)


def _stub_decode(link, monkeypatch, decodes_at: set[int]) -> list[int]:
    """Replace `_decode_at` with a recorder: a frame at ``decodes_at`` rungs, nothing elsewhere.
    Pins the pass-order control law and its cost, not the PHY."""
    calls: list[int] = []

    def fake(rung, audio, n_frames, gate_k=None, feed_chase=True):
        calls.append(rung)
        frame = Frame(type=FrameType.KEEPALIVE, session_id=7) if rung in decodes_at else None
        return [frame], (10.0 if frame else float("nan")), rung, None

    monkeypatch.setattr(link, "_decode_at", fake)
    return calls


@pytest.mark.parametrize("where, expect_calls, expect_rescue", [
    ("newest", 1, 0),      # decodes on pass 1: exactly one decode, the third pass costs nothing
    ("prev", 2, 1),        # the crossing burst: two decodes
    ("anchor", 3, 1),      # the control frame: the option-A pass
    ("none", 3, 0),        # a failed window pays one extra decode
])
def test_pass_plan_cost_with_two_off_anchor_commands(monkeypatch, where, expect_calls,
                                                     expect_rescue):
    link = AdaptiveLink()
    newest, prev = _command_two_off_anchor_rungs(link)
    target = {"newest": {newest}, "prev": {prev}, "anchor": {link.anchor}, "none": set()}[where]
    calls = _stub_decode(link, monkeypatch, target)
    heard, snr, used = link.receive(np.zeros(100), 1)
    assert calls == [newest, prev, link.anchor][:expect_calls]
    assert link.last_decode_passes == expect_calls
    assert link.anchor_rescues == expect_rescue
    assert any(h is not None for h in heard) == (where != "none")
    assert np.isnan(snr) == (where == "none")


def test_pass_plan_adds_no_pass_when_the_anchor_is_already_tried(monkeypatch):
    """A failed window where the anchor is already pass 1 or 2 runs exactly the passes it ran
    before option A: two with one off-anchor command, two for control (anchor first), one on a
    fresh link."""
    link = AdaptiveLink()
    link._reported_snr = 20.0
    r = link.rx_rung
    assert r != link.anchor and link.rx_rungs == (r, link.anchor)
    calls = _stub_decode(link, monkeypatch, set())
    link.receive(np.zeros(100), 1)
    assert calls == [r, link.anchor] and link.last_decode_passes == 2

    ctl = AdaptiveLink()
    newest, _prev = _command_two_off_anchor_rungs(ctl)
    calls = _stub_decode(ctl, monkeypatch, set())
    ctl.receive(np.zeros(100), 1, expect_control=True)
    assert calls == [ctl.anchor, newest] and ctl.last_decode_passes == 2

    fresh = AdaptiveLink()
    calls = _stub_decode(fresh, monkeypatch, set())
    fresh.receive(np.zeros(100), 1)
    assert calls == [fresh.anchor] and fresh.last_decode_passes == 1


def test_audited_window_walks_the_same_three_passes(monkeypatch):
    """`_receive_audited` duplicates the pass structure; it must run the same plan."""
    link = AdaptiveLink(acq_gate_k=GATE_K, acq_gate_audit_n=1)
    newest, prev = _command_two_off_anchor_rungs(link)
    calls = _stub_decode(link, monkeypatch, set())
    link.receive(np.zeros(100), 1, idle=True)
    assert link.gate_audits == 1
    assert calls == [newest, prev, link.anchor] and link.last_decode_passes == 3
