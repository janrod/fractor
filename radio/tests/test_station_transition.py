"""The station's burst-k transition hole: a burst cut at one block size must never be
handed to the encoder at a rung whose block is a different size.

Why this file exists (adversarial review 2026-08-29, station burst-k transition hole).
The deployed loop (:mod:`scripts.stations.station_v0_03`, mirrored by
:mod:`scripts.run_station_sim`) builds a burst at the session's applied ``k``, then
``AdaptiveLink.on_peer_report`` may move ``tx_rung`` across the 972↔1458 block boundary
(rung 0 carries k=1458; rungs 1-3 share k=972) before the NEXT turn transmits the
already-built frames (under v5 the session's re-cut also waited for an ack-synced safe point,
so ``sess.k`` lagged ``link.tx_k`` for several turns). Two failure modes result:

* **Downshift off rung 0** — a 1458-cut chunk encoded at a k=972 rung is a
  :meth:`arq.frame.Frame.to_bits` ValueError: a live-station CRASH that ``serve()`` logs as
  "session error" and loses the session. Newly reachable precisely because the WS1 rechunk
  fix makes rung 0 actually fly.
* **Upshift onto rung 0** — a 972-cut chunk padded to 1458 flies silently under-filled at a
  rung the receiver may not predict.

The fix then: :meth:`arq.link.AdaptiveLink.transmit` took ``built_k`` (``TurnAction.built_k``)
and retargeted a stale-k burst to a rung carrying it. Since v7 (byte offsets, 2026-11-09) the
burst is cut again for the keying rung (:func:`arq.link.refit_for_rung`), and ``transmit``
refuses a mismatch. These tests drive
two full ``TurnSession`` + ``AdaptiveLink`` ends through a real HF audio channel — the
reviewers' repro shape — and assert no crash, bit-exact delivery, and that the deferred
re-cut converges.

Numerical, not "does it run": delivery is asserted bit-exact against the source payload and
the block a burst flies at is asserted equal to the block it was cut at, so a
plausible-but-wrong pad/truncate cannot pass.
"""

from __future__ import annotations

import os

# Pin BLAS threads before NumPy imports (CLAUDE.md, measurement discipline) — these tests run
# a real modem through an HF channel and would otherwise fan out threads inside the worker.
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np  # noqa: E402
import pytest  # noqa: E402

from arq.frame import Frame, FrameType  # noqa: E402
from arq.link import AdaptiveLink, refit_for_rung  # noqa: E402
from arq.phy import resample_rational  # noqa: E402
from arq.rate_control import DEFAULT_LADDER  # noqa: E402
from arq.turn import TurnConfig, TurnRole, TurnSession  # noqa: E402
from radio.tnc import make_hf_channel  # noqa: E402
from arq.tests._report import report


# ---- unit: transmit() picks the rung whose block matches built_k -------------- #

def test_transmit_without_built_k_crashes_on_a_downshift_1458_cut_at_972():
    """The bug, made explicit: a 1458-cut DATA frame handed to a link whose ``tx_rung`` has
    moved to a k=972 rung raises inside ``Frame.to_bits`` — the live crash. This is the
    failing-then-green anchor for the whole file: with ``built_k`` omitted the crash path is
    still reachable, so the station-side fix (passing ``built_k``) is load-bearing."""
    link = AdaptiveLink()
    report(link, 1.0, 0.3)          # -> a k=972 rung (rung 3; from +4 to +16 dB the long-frame rungs 11/12 fly)
    assert link.link(link.tx_rung).k == 972
    # A DATA frame cut at rung 0's block (k=1458): its payload exceeds a 972 block.
    frame = Frame(type=FrameType.DATA, seq=0,
                  payload=bytes(Frame.max_payload_bytes(1458)))
    with pytest.raises(ValueError):
        link.transmit([frame])                 # no built_k: encodes at tx_rung's k=972


@pytest.mark.parametrize("snr, built_k", [(1.0, 1458), (20.0, 972)])
def test_transmit_refuses_a_stale_k_burst_either_way(snr, built_k):
    """Downshift off rung 0 (a 1458-cut burst, ``tx_rung`` k=972) and upshift onto it (a 972-cut
    burst, ``tx_rung`` rung 0): v5 retargeted the burst to a rung carrying its cut; since v7 it is
    cut again before the key (:func:`arq.link.refit_for_rung`, the drive loops below), so a stale k
    reaching ``transmit`` is a caller's error and raises, rather than flying a wrong rung."""
    link = AdaptiveLink()
    report(link, snr, 0.3)
    assert link.link(link.tx_rung).k != built_k
    frame = Frame(type=FrameType.DATA, seq=0, payload=bytes(Frame.max_payload_bytes(built_k)))
    with pytest.raises(ValueError, match="re-cut it first"):
        link.transmit([frame], built_k=built_k)


def test_transmit_built_k_matching_tx_rung_is_unchanged():
    """Steady state: when ``built_k`` equals the current TX rung's block there is no
    transition, so the rung is exactly ``tx_rung`` — the fix must not perturb the common case."""
    link = AdaptiveLink()
    report(link, 20.0, 0.3)         # rung 0, k=1458
    frame = Frame(type=FrameType.DATA, seq=0, payload=bytes(80))
    _audio, rung = link.transmit([frame], built_k=1458)
    assert rung == link.tx_rung == 0


def test_transmit_built_k_zero_preserves_the_control_anchor_rule():
    """A control-only / IDLE burst carries ``built_k=0`` (no ladder-cut payload). The
    anchor-family pin must be untouched: a DISCONNECT rides the anchor regardless of
    ``tx_rung``, exactly as before the fix."""
    link = AdaptiveLink()
    report(link, 20.0, 0.3)
    ctl = Frame(type=FrameType.DISCONNECT, end_of_turn=True)
    _audio, rung = link.transmit([ctl], built_k=0)
    assert rung == link.anchor
    assert ctl.rate_idx == 0, "transmit mutated the caller's frame (todo 2.5(d))"


# ---- end-to-end: the reviewers' repro shape through a real audio channel ------ #

def _run_transition_session(force_transition, *, payload, doppler=0.3, snr4k=20.0,
                            cfo=8.0, seed=1, max_burst=4, max_steps=240):
    """Drive two full stations through an HF audio channel, exactly as the deployed loop does
    (build burst -> transmit at ``built_k`` -> on_peer_report -> rechunk), and let
    ``force_transition`` push the initiator across the 972<->1458 block boundary mid-transfer.

    ``force_transition(a_link, b_link, A, action, state)`` is called on every one of A's turns
    just after ``on_burst`` builds A's next action and before A's ``rechunk``; ``state`` is a
    mutable dict the callback threads. It receives BOTH links deliberately: the genie
    ``on_peer_report`` and every decoded window overwrite ``_peer_snr`` / ``_reported_snr``
    with the real channel's ~20 dB one turn later, so a single-shot force evaporates and the
    session never leaves the happy path (measured: 0 missed windows, 14/14 post-drop rung-0
    flights decoded first-try under the old single-shot shape). A callback that wants a
    transition to STICK must re-force on every call; the A-turn cadence is sufficient because
    every ``a_link`` transmit and every ``b_link`` receive happens at least one A-turn after
    the overwrite.

    Instrumented for the recovery chain, causally ordered in ``state["events"]``:

    * ``("miss", step)`` — a DATA flight from A that B decoded NOTHING of (the window the
      wrong-rung prediction loses);
    * ``("robust_ka", step)`` — B transmitted a recovery KEEPALIVE (``Frame.robust``, rides
      the anchor);
    * ``("recut", step)`` — A's deferred re-cut landed (``A.k`` crossed 1458 -> 972).

    Within one loop step the transmit-phase events are appended before the on_burst-phase
    recut, so list order is causal order even for same-step events.

    This is the station's own call order (station_v0_03.live / run_station_sim.run_session):
    the burst is built one turn and transmitted the next, so a mid-turn rung move lands the
    already-built frames on a possibly-different rung — the exact hole under test.
    """
    a_link, b_link = AdaptiveLink(), AdaptiveLink()
    # Mirror the station's post-R1 shape: audio leaves at the KEYED rung's rate and the
    # receiver captures at `capture_fs` (the ladder maximum), so the channel — the medium —
    # is applied once at the capture rate. A mirror that kept one `fs = a_link.fs` would stop
    # being a mirror the moment the station stopped having one rate
    # (docs/reference/engineering_review_2026-09-05 R1).
    cap_fs = a_link.capture_fs
    airtime = a_link.link(a_link.anchor).frame_airtime_s
    cfg = TurnConfig(frame_airtime_s=airtime, max_burst_frames=max_burst,
                     adaptive_burst=False, k_of_rate=lambda r: a_link.link(r).k,
                     airtime_of_rate=a_link.rung_worst_frame_airtime_s)
    A = TurnSession(TurnRole.INITIATOR, data=payload, session_id=42, k=a_link.k,
                    config=cfg, compress=False)
    B = TurnSession(TurnRole.RESPONDER, session_id=42, k=b_link.k, config=cfg,
                    compress=False)
    # Seed the initiator onto rung 0 so its first DATA burst is cut at k=1458.
    report(a_link, snr4k, doppler)
    channel = make_hf_channel(cap_fs, cfo_hz=cfo, snr4k_db=snr4k, seed=seed)

    action, tx, rx = A.start(), (A, a_link), (B, b_link)
    state = {"a_k_trace": [], "flown": [], "events": []}
    prev_a_k = A.k
    steps = 0
    for steps in range(max_steps):
        if A.done and B.done:
            break
        heard: list = []
        if action.frames:
            is_data = any(f.type is FrameType.DATA for f in action.frames)
            if tx[0] is B and any(f.type is FrameType.KEEPALIVE and f.robust
                                  for f in action.frames):
                state["events"].append(("robust_ka", steps))
            action = refit_for_rung(tx[1], tx[0], action)      # the station's key site (v7: cut again)
            is_data = any(f.type is FrameType.DATA for f in action.frames)
            audio, rung = tx[1].transmit(action.frames, built_k=action.built_k)
            if tx[0] is A and is_data:
                # Record what block a DATA burst was cut at vs the block it flew at: the fix's
                # invariant is these are equal (no truncate, no pad).
                state["flown"].append((action.built_k, tx[1].link(rung).k, rung))
            on_air = resample_rational(audio, tx[1].link(rung).fs, cap_fs)
            got, snr, _ = rx[1].receive(channel(on_air), len(action.frames),
                                        idle=rx[0].is_idle,
                                        expect_control=rx[0].expects_control, fs=cap_fs)
            heard = got
            if tx[0] is A and is_data and not any(h is not None for h in got):
                state["events"].append(("miss", steps))
        # The station passes the measured SNR unchanged; None/NaN windows carry no report.
        # (This passed a literal 0.0 until WS2.y. That was inert while `rx_rung` came from the
        # decode measurement; since the receiver's expectation IS its keyed report, a fabricated
        # 0.0 would command rung 4 while the genie above fed the sender the real SNR.)
        action = rx[0].on_burst(heard, snr if heard else float("nan"), doppler)
        # Rate adaptation consumes the peer's WIRE report of our path, as the station does
        # (`arq.link.after_decode`). Until 2026-10-11 this fed the sender the receiver's raw
        # measurement, a genie the station never has: at a rung boundary the raw 9.28 dB and the
        # half-dB wire value 9.5 pick different rungs, the sender flew rung v4-7 while the receiver
        # listened on 6/8, and a session at +9.5 dB closed with 0 B (both sides gave up).
        rx[1].on_peer_report(rx[0].peer_snr_db, rx[0].peer_command)      # frame v9: the command on the wire
        if rx[0] is A:
            if prev_a_k == 1458 and A.k == 972:
                state["events"].append(("recut", steps))
            prev_a_k = A.k
            force_transition(a_link, b_link, A, action, state)
            state["a_k_trace"].append(A.k)
        rx[0].rechunk(rx[1].tx_k, rx[1].tx_max_burst_frames, rx[1].tx_frame_airtime_s)
        tx, rx = rx, tx

    delivered = B.received_data()
    return {
        "delivered": delivered,
        "bit_exact": delivered == payload,
        "done": A.done and B.done,
        "steps": steps,
        "a_k_trace": state["a_k_trace"],
        "flown": state["flown"],
        "events": state["events"],
    }


def _two_k972_reports(doppler: float) -> tuple[float, float]:
    """Two reported SNRs that command two DISTINCT k=972 rungs, deepest second.

    B decodes at its last two commanded rungs, so flushing the k=1458 rung 0 out of that
    window needs two different k=972 rungs pushed through in order. The mapping from a
    reported SNR to a rung runs through the shipped FER surface and moves whenever that
    surface is re-measured, so it is read from `AdaptiveLink` here instead of being assumed.

    Raises rather than returning a best effort: if the ladder ever cannot offer two distinct
    k=972 rungs below rung 0, the downshift test cannot construct its scenario at all, and
    that must fail loudly rather than quietly prove nothing.
    """
    probe = AdaptiveLink()
    found: list[tuple[float, int]] = []
    for db in np.arange(12.0, -1.01, -0.5):
        report(probe, float(db), doppler)
        probe._reported_snr = float(db)
        rung = probe.rx_rung
        if (DEFAULT_LADDER[rung].block_bits or 972) != 972:
            continue
        if found and found[-1][1] == rung:
            continue
        found.append((float(db), rung))
        if len(found) == 2:
            return found[0][0], found[1][0]
    raise AssertionError(
        f"could not find two reported SNRs commanding distinct k=972 rungs at "
        f"doppler {doppler} Hz; got {found}. The downshift test cannot push rung 0 out of "
        f"B's last-two window, so it cannot exercise the recovery chain."
    )


def test_downshift_off_rung0_converges_bit_exact():
    """The MUST-FIX, end to end. (Under v5 this proved a RECOVERY chain; v7 removed the need for it.)

    The initiator opens on rung 0 (k=1458); mid-transfer, with data still queued, the path
    report collapses to 8 dB at BOTH ends of the agreement: ``a_link._peer_snr`` (A's TX rung
    choice) and ``b_link._reported_snr`` (B's RX rung prediction) are forced low and HELD
    there — re-forced every A-turn, because the genie report and every decoded window
    otherwise restore the real ~20 dB one turn later and the session never leaves the happy
    path (Fable re-review: the single-shot force produced 0 missed windows and 14/14 first-try
    rung-0 decodes, so the old assertions passed via an ordinary decoded-burst ack).

    With both ends forced, the already-built 1458-cut burst still flies at rung 0 (the
    ``built_k`` fix — without it, `to_bits` crashes), but B now genuinely predicts a k=972
    rung: its first try AND its anchor rescue are 972-family waveforms, so the rung-0 flight
    is MISSED. That triggers the chain this test exists to prove, asserted in causal order:

    1. at least one missed window (the rung-0 flight B could not decode), then
    2. a robust KEEPALIVE from B at the anchor (its timeout recovery), then
    3. A consumes its ack — the ack-synced safe point — and the deferred re-cut LANDS
       (``A.k`` 1458 -> 972), then
    4. the transfer completes bit-exact with a clean close, every DATA burst having flown at
       the block it was cut at.

    That was v5, which retargeted the stale burst and re-cut only at the safe point. Since v7 the
    burst is cut again for the keying rung at the key (:func:`arq.link.refit_for_rung`), so the
    first burst after the drop already flies a k=972 rung B predicts: the re-cut is recorded and
    no window is missed before it. Delivery bit-exact, a clean close, and every DATA burst flown
    at the block it was cut at are asserted as before."""
    payload = bytes(range(251)) * 40          # ~10 KB, many turns at max_burst=4

    # B decodes at its LAST TWO commanded rungs (WS2.y), so pushing rung 0 out of that window
    # takes TWO DISTINCT k=972 rungs. Which reported SNRs produce them is a property of the
    # shipped FER surface, not a constant — so they are DERIVED here rather than written down.
    #
    # They were written down once (+12 then +8 dB@4k, "rungs v4-2 then 3") and the C2 surface
    # regeneration of 2026-09-22 moved rung 0's reach down to +12: both values then commanded
    # rungs 0 and 1, rung 0 stayed in B's window, B decoded the rung-0 flight, and the test
    # went red saying so — "no missed window ... this test proved nothing new". It was right.
    # A test whose PRECONDITION is hardcoded against a measured surface stops testing what it
    # claims the moment that surface is re-measured.
    hi_db, lo_db = _two_k972_reports(doppler=0.3)

    def force_down(a_link, b_link, sess, action, state):
        # Trigger once a genuine 1458 DATA burst has been built with enough data left to need
        # more turns; then re-force BOTH ends every call so the drop survives the genie
        # report (a_link) and B's decoded-window overwrite (b_link).
        if not state.get("dropped") and sess.k == 1458 and sess.pending > 4:
            state["dropped"] = True
        if state.get("dropped"):
            report(a_link, lo_db, 0.3)        # A's TX rung -> a k=972 rung
            # Two distinct k=972 rungs, newest last, so neither of B's last two is rung 0.
            b_link._reported_snr = hi_db
            b_link._reported_snr = lo_db

    r = _run_transition_session(force_down, payload=payload)
    assert r["done"], f"session did not close cleanly (steps={r['steps']})"
    assert r["bit_exact"], (
        f"delivered {len(r['delivered'])}/{len(payload)} B, not bit-exact")
    # No burst flew at a block different from the one it was cut at.
    for built_k, flown_k, rung in r["flown"]:
        assert built_k == flown_k, (
            f"a burst cut at k={built_k} flew at rung {rung} (k={flown_k}) — "
            f"pad/truncate mismatch")
    # The downshift crossed the boundary (both blocks appear) and the re-cut landed.
    blocks = {flown_k for _b, flown_k, _r in r["flown"]}
    assert blocks == {972, 1458}, f"transition did not exercise both blocks: {blocks}"
    trace = r["a_k_trace"]
    i_drop = next(i for i, k in enumerate(trace) if k == 1458)
    assert 972 in trace[i_drop:], (
        "the deferred re-cut never landed — A.k stayed at 1458 after the downshift")
    # v7: the re-cut lands at the first key after the drop, before any window is missed (v5's
    # chain -- a missed rung-0 flight, B's robust KEEPALIVE, then the safe-point re-cut -- is gone).
    events = r["events"]
    kinds = [k for k, _s in events]
    assert "recut" in kinds, f"re-cut event never recorded: {events}"
    assert "miss" not in kinds[:kinds.index("recut")], f"a stale-k burst flew before the re-cut: {events}"


def test_upshift_onto_rung0_delivers_without_loss():
    """The upshift path: the initiator opens on a k=972 rung and is pushed up onto rung 0
    (k=1458) mid-transfer. A burst already built at 972 must never pad into rung 0's block:
    v5 flew it on the anchor and re-cut at the ack-synced safe point; since v7 it is cut again
    for rung 0 at the key. Assert bit-exact delivery, a clean close, both blocks flown, and
    every burst flown at the block it was cut at, so the pad path was never taken."""
    payload = bytes(range(251)) * 40

    def force_up(link, sess, action, state):
        # Start the initiator low (a k=972 rung), held every A-turn against the measured report
        # (v7 re-cuts at once, so a single seed lasts one window), then raise it onto rung 0 once
        # a real 972 DATA burst has flown and data still remains.
        if not state.get("raised"):
            if sess.k == 972 and sess.pending > 4 and any(
                    b == 972 for b, _f, _r in state["flown"]):
                report(link, 20.0, 0.3)      # -> rung 0, k=1458
                state["raised"] = True
            else:
                report(link, 1.0, 0.3)

    # Open low: seed peer_snr for a k=972 rung before the first DATA burst.
    a_link, b_link = AdaptiveLink(), AdaptiveLink()
    # We reuse the harness but need the initiator to START on 972, so run a variant inline.
    cap_fs = a_link.capture_fs               # see _run_transition_session: the station's shape
    airtime = a_link.link(a_link.anchor).frame_airtime_s
    cfg = TurnConfig(frame_airtime_s=airtime, max_burst_frames=4, adaptive_burst=False,
                     k_of_rate=lambda r: a_link.link(r).k,
                     airtime_of_rate=a_link.rung_worst_frame_airtime_s)
    A = TurnSession(TurnRole.INITIATOR, data=payload, session_id=42, k=a_link.k,
                    config=cfg, compress=False)
    B = TurnSession(TurnRole.RESPONDER, session_id=42, k=b_link.k, config=cfg,
                    compress=False)
    report(a_link, 1.0, 0.3)                    # a k=972 rung (rung 3; +4 to +16 dB flies the k=3888 twins)
    channel = make_hf_channel(cap_fs, cfo_hz=8.0, snr4k_db=20.0, seed=1)
    action, tx, rx = A.start(), (A, a_link), (B, b_link)
    state = {"flown": [], "raised": False}
    for _step in range(240):
        if A.done and B.done:
            break
        heard: list = []
        if action.frames:
            is_data = any(f.type is FrameType.DATA for f in action.frames)
            action = refit_for_rung(tx[1], tx[0], action)      # the station's key site (v7: cut again)
            is_data = any(f.type is FrameType.DATA for f in action.frames)
            audio, rung = tx[1].transmit(action.frames, built_k=action.built_k)
            if tx[0] is A and is_data:
                state["flown"].append((action.built_k, tx[1].link(rung).k, rung))
            on_air = resample_rational(audio, tx[1].link(rung).fs, cap_fs)
            got, snr, _ = rx[1].receive(channel(on_air), len(action.frames),
                                        idle=rx[0].is_idle,
                                        expect_control=rx[0].expects_control, fs=cap_fs)
            heard = got
            report(tx[1], snr if np.isfinite(snr) else None, 0.3)
        action = rx[0].on_burst(heard, snr if heard else float("nan"), 0.3)   # real report (WS2.y)
        if rx[0] is A:
            force_up(a_link, A, action, state)
        rx[0].rechunk(rx[1].tx_k, rx[1].tx_max_burst_frames, rx[1].tx_frame_airtime_s)
        tx, rx = rx, tx

    delivered = B.received_data()
    assert A.done and B.done, "upshift session did not close cleanly"
    assert delivered == payload, (
        f"upshift lost data: {len(delivered)}/{len(payload)} B")
    for built_k, flown_k, rung in state["flown"]:
        assert built_k == flown_k, (
            f"upshift: a burst cut at k={built_k} flew at rung {rung} (k={flown_k})")
    assert {flown_k for _b, flown_k, _r in state["flown"]} >= {972, 1458}, (
        f"the upshift did not cross the boundary: {state['flown']}")


def test_steady_state_no_transition_delivers_bit_exact():
    """The common case: a fixed path, no block-boundary crossing. Delivery must be bit-exact
    with a clean close and every burst flying at the block it was cut at — the fix must not
    perturb a session that never transitions."""
    payload = bytes(range(251)) * 16

    def no_op(a_link, b_link, sess, action, state):
        pass

    # Pin the initiator to a single k=972 rung for the whole session (no doppler -> good rungs
    # locked, so tx_rung stays put regardless of SNR). With no Doppler the selector admits a rung
    # at its floor + margin: rung 2 (k=972) from +9.5, rung 12 (k=3888, N4) from +10.7 since the
    # measured floors (programme B, 2026-10-11). +10.2 is mid-band. At exactly +9.5, the boundary
    # on the half-dB report grid, this session flew rung v4-7 and delivered 0 B until 2026-10-11: a
    # harness genie, not the station (see the next test).
    r = _run_transition_session(no_op, payload=payload, doppler=None, snr4k=10.2)
    assert r["done"], "steady-state session did not close"
    assert r["bit_exact"], (
        f"steady state lost data: {len(r['delivered'])}/{len(payload)} B")
    blocks = {flown_k for _b, flown_k, _r in r["flown"]}
    assert blocks == {972}, f"a steady session unexpectedly changed block: {blocks}"
    for built_k, flown_k, _rung in r["flown"]:
        assert built_k == flown_k


@pytest.mark.parametrize("snr4k", [9.5, 10.7])
def test_a_session_pinned_on_a_rung_boundary_delivers(snr4k):
    """Exactly on a switch-over on the half-dB report grid (+9.5: rung v4-7 -> 6; +10.7: rung 2 ->
    24), sender and receiver must pick the rung from the SAME number, the quantized wire report.

    Regression for 2026-10-11: the harness fed the sender the receiver's raw measurement (a genie
    the station never has; the station reads ``sess.peer_snr_db``, `arq.link.after_decode`). At
    +9.5 the raw 9.04-9.41 dB picked rung v4-7 while the receiver's half-dB report 9.5 commanded rung
    6, so it listened on 6/8, decoded none of 13 DATA bursts, and both sides gave up with 0 B.
    Station-faithful, 4 seeds each at +9.0 ... +11.0 deliver bit-exact."""
    payload = bytes(range(251)) * 16
    r = _run_transition_session(lambda *a: None, payload=payload, doppler=None, snr4k=snr4k)
    assert r["done"] and r["bit_exact"], (
        f"boundary session at {snr4k} dB: {len(r['delivered'])}/{len(payload)} B")

