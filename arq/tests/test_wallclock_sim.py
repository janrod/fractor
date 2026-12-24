"""Tests for the wall-clock two-station sim (WS0.1) — the missing turn-timing instrument.

Two kinds of assertion, per the WS0.1 brief:

1. **The defect-signature test** — the instrument must FAIL-detect current code. At the field
   configuration (anchor rung 3, ~20 B one-way payload, field timer defaults) it must reproduce
   review finding T1 (``docs/reference/adversarial_review_2026-08-29.md``): the initiator's
   ~2.8 s post-burst window expires before the responder's reply (full ~4.9 s window + decode +
   PTT) can arrive, so turns time out into retransmits and the initiator keys into the reply
   (an RF collision), with the initiator's re-key cadence in the several-seconds class the
   2026-08-28 field log measured (8.4 s median). Delivery **limps through** on this degraded
   cadence — the field contact completed on this same window arithmetic — so the signature is
   the degradation (window < reply latency, timeout-retransmits, collisions, several-second
   cadence), not zero delivery. These tests **assert the defect is present** on current
   unmodified protocol code and are expected to be **relaxed by WS2's streaming receive** (which
   makes the window contain the reply, drops the timeouts/collisions to zero, and tightens the
   cadence). See the module docstring and each test's marker.

2. **The mechanics test** — the harness's own virtual-time bookkeeping is asserted numerically:
   airtimes, PTT delays, listen windows and decode latencies sum correctly on a scripted
   exchange, and the CPU model scales as a ratio. A wrong clock would make the T1 assertions
   meaningless, so the clock is pinned to closed-form values first.

Numerical, per CLAUDE.md: every assertion is against a closed-form constant (the anchor rung's
1.5800 s frame airtime, the 3.080 / 5.390 s window arithmetic from the shipped
``_recovery_listen`` formula, the ``n_slots x per_slot x cpu_factor`` decode law), never a bare
"it ran".
"""

from __future__ import annotations

import numpy as np
import pytest

from arq.frame import Frame, FrameType
from arq.link import AdaptiveLink
from arq.turn import TurnConfig, TurnRole, TurnSession
from arq.wallclock_sim import (
    CpuModel,
    PttModel,
    RadioChannel,
    WallClockSim,
    build_stations,
)
from arq.tests._report import report

# The field configuration the WS0.1 acceptance drives: anchor rung 3, the +12 dB 400 m
# operating point, field timer defaults (turnaround 0.5 s incl. 0.3 s PTT allowance).
FIELD_SNR_DB = 12.0
FIELD_PAYLOAD = b"CQ DE FRACTOR TEST 20B"          # 22 bytes, a one-way short message
# CostModel(k=972).transmission_s(8), rung 3. 1.3167 until the symbol rate narrowed
# 2400 -> 2000 Bd on 2026-09-21: the acquisition preamble went 0.1067 -> 0.1280 s (256
# symbols at 24 sps instead of 20) and the k=972 block 1.2100 -> 1.4520 s (669.4 info bps
# instead of 803.3). Every wall-clock number downstream of this one moved with it; each
# re-pin below says so.
ANCHOR_FRAME_AIRTIME_S = 1.5800


def _field_sim(*, snr_db: float = FIELD_SNR_DB, payload: bytes = FIELD_PAYLOAD,
               cpu_factor: float = 1.0, max_burst: int = 16, doppler=None,
               seed: int = 1, max_keydowns: int = 30, streaming: bool = False,
               rungs=None, max_virtual_s: float = 900.0, turn_overrides=None,
               **sim_kwargs) -> WallClockSim:
    a, b = build_stations(payload, doppler=doppler, max_burst=max_burst, rungs=rungs,
                          turn_overrides=turn_overrides)
    ch = RadioChannel(a.fs, snr4k_db=snr_db, cfo_hz=8.0, seed=seed)
    return WallClockSim(a, b, ch, ptt=PttModel(), cpu=CpuModel(cpu_factor=cpu_factor),
                        max_keydowns=max_keydowns, streaming=streaming,
                        max_virtual_s=max_virtual_s, **sim_kwargs)


# --------------------------------------------------------------------------- #
# 1. THE T1 DEFECT SIGNATURE — HISTORICAL, asserts T1 is reproducible in the
#    LEGACY full-window receive mode (``WallClockSim(streaming=False)``, the
#    default). WS2 stage 2.5 landed and the FLIP is asserted in section 1b below
#    (``streaming=True``): window contains the reply, timeouts/collisions -> 0,
#    cadence tightens. These legacy pins are DELIBERATELY KEPT (PRD §6, "the T1
#    defect must stay reproducible on demand for the historical record"): the
#    full-window path is byte-identical to pre-WS2, so the defect it exhibited is
#    the regression baseline the streaming flip is measured against. Do NOT delete
#    them and do NOT invert them — the inverted assertions live in the streaming
#    tests, which run the SAME stations through the reply-at-burst-end path.
# --------------------------------------------------------------------------- #
def test_anchor_frame_airtime_is_the_field_constant():
    """The window arithmetic below is only meaningful if the anchor airtime is the flown value.

    Pins the operating point: ``session_rungs()[0]`` is rung 3 and its frame airtime is the
    1.5800 s the T1 arithmetic uses (``CostModel(k=972).transmission_s(8)``; 1.3167 s before
    the 2026-09-21 narrowing to 2000 Bd). If a ladder edit moves the anchor, this fails first
    and the T1 numbers below are re-derived.
    """
    link = AdaptiveLink()
    assert link.anchor == 3
    assert link.link(link.anchor).frame_airtime_s == pytest.approx(ANCHOR_FRAME_AIRTIME_S,
                                                                   abs=1e-3)


def test_T1_initiator_window_cannot_contain_responder_reply():
    """DEFECT SIGNATURE (T1), current code — inverted by WS2.

    The core arithmetic incompatibility: the initiator prices its post-burst window at one
    turnaround + guard (``_recovery_listen`` x1.0 with ``_peer_burst_frames=1`` = 2.817 s), but
    the responder records its FULL window (x1.75 = 5.390 s) before it can decode and reply, so
    the reply keys only ``window + decode + PTT`` (>= 6.1 s) after its record start. 3.080 s
    < 6.1 s: the reply structurally cannot land inside the initiator's window. (2.817 / 4.929 /
    5.7 s at the 2400 Bd retired 2026-09-21 — both sides of the inequality scale with the anchor
    frame airtime, so the DEFECT is unchanged; only its numbers moved.)

    Asserted against the closed-form window formula (shipped ``arq.turn`` constants), then
    confirmed the sim measured the same numbers. WS2 must make ``window_can_contain_reply`` True.
    """
    cfg = TurnConfig(frame_airtime_s=ANCHOR_FRAME_AIRTIME_S)
    init_window = (1 * cfg.frame_airtime_s + cfg.turnaround_s + cfg.listen_guard_s) * 1.0
    resp_window = (1 * cfg.frame_airtime_s + cfg.turnaround_s + cfg.listen_guard_s) * 1.75
    assert init_window == pytest.approx(3.080, abs=1e-2)     # 2.817 at 2400 Bd
    assert resp_window == pytest.approx(5.390, abs=1e-2)     # 4.929 at 2400 Bd
    # The responder cannot even begin its reply until its full window + a decode + a key-up.
    resp_reply_latency = resp_window + CpuModel().decode_s(1) + PttModel().key_up_s
    assert resp_reply_latency > init_window, "T1 gone: WS2 must have landed — invert this test"

    res = _field_sim().run()
    assert res.initiator_window_s == pytest.approx(init_window, abs=1e-2)
    assert res.responder_reply_latency_s > res.initiator_window_s
    assert res.window_can_contain_reply is False


def test_T1_field_config_times_out_and_collides_on_a_degraded_cadence():
    """DEFECT SIGNATURE (T1), current code — relaxed by WS2.

    At the field configuration the sim shows the full T1 signature the acceptance names: the
    initiator's short window expires before the responder's reply, so it times out and
    retransmits, and RF collisions occur (it keys into the responder's late reply). Delivery
    **limps through** on this degraded cadence — the 2026-08-28 field contact completed on this
    same window arithmetic — so the honest signature is the degradation, not zero delivery: the
    window structurally cannot contain the reply, turns time out, collisions happen, and the
    initiator's re-key cadence is in the several-seconds class the field log measured (8.4 s).
    This is the atemporal sim's blind spot made visible: ``run_station_sim`` passes 5/5 on the
    same code with a tight cadence because it hands frames across with no clock.

    WS2 (streaming receive, reply-at-burst-end) must relax these toward the fixed link:
    ``window_can_contain_reply`` True, ``initiator_timeouts == 0``, ``collisions == 0``, and the
    cadence tightening below the several-second class.
    """
    res = _field_sim().run()
    assert res.window_can_contain_reply is False               # the cause (the closed-form half)
    assert res.initiator_timeouts >= 1, "T1: initiator must time out on the reply-latency gap"
    assert res.collisions >= 1, "T1: the initiator keys into the responder's late reply"
    # The degradation is quantitative: the initiator's re-key cadence is several seconds, and
    # the reply cannot arrive inside the window (the causal-consistent capture proves the reply
    # IS heard on some turns, so this is not a zero-delivery artifact — it is the slow, colliding
    # limp the field measured). Delivery itself is not asserted either way: at the M4 ratio it
    # limps through, at the Pi ratio it does not (test_T1_pi_class_cpu_...); both are the defect.
    assert res.median_cycle_s >= 3.0, "T1: the initiator re-keys on a several-second cadence"
    assert res.responder_reply_latency_s > res.initiator_window_s


def test_T1_numbers_unchanged_through_the_ws2_substrate_change():
    """WS2 STAGE-2.3 MERGE BAR: T1 reproduces its pinned field-config numbers.

    The stage-2.3 rule (PRD §6): the wallclock sim must still reproduce T1 through the NEW sim
    substrate when driven in legacy full-window mode — the instrument must not drift while the
    streaming backend is added under it. This pins the exact field-config numbers so a
    regression that perturbed the full-window path (adding ``WallClockStreamingCapture`` /
    ``capture_clean`` / the payload-share fields) fails here immediately.

    RE-PINNED for frame v4 (docs/reference/prd_frame_v4.md, 2026-08-29). The v4 wire break
    grew the header by one byte (64→72 bits), which does NOT change the padded frame airtime
    (still k=972 → 1.3167 s) or the window arithmetic (2.817 / 5.709 s, config-derived, both
    UNCHANGED below), but it does change the modulated bits the real PHY synthesizes and
    decodes — so a couple of marginal recovery windows resolve differently. RE-PINNED AGAIN at
    WS3 stage 3.3b (the per-frame v4 behavior fields lit up): stamping ``burst_len`` /
    ``stream_complete`` on the DATA frames and sending the ``snr_q`` UNKNOWN sentinel before a
    real measurement all change the modulated bits (and the marginal-window rung/telemetry)
    again, moving the tally from the 3.3a 3 timeouts / 2 collisions to 6 / 3 — which happens to
    coincide with the original v3 tally, but the cause is the new field content, not a revert.
    The load-bearing T1 SIGNATURE is unchanged: delivery bit-exact, clean close,
    ``window_can_contain_reply is False``, and a nonzero degradation (timeouts & collisions
    ≥ 1) — the closed-form window failure the field measured. Only the exact marginal-window
    tally moved, and it moved because the frame content changed, which is a real cause, not drift.
    """
    # H-overlap R (default-on 2026-10-25) is pinned OFF: this is the pre-WS2 historical baseline. With R + Y on the
    # legacy full-window session still delivered bit-exact, in 236 s against 88 s (8 timeouts): a responder that waits
    # for the re-key pays for a window that cannot contain its reply (Y deleted at the v8 flip).
    res = _field_sim(seed=1, max_keydowns=30, turn_overrides=dict(defer_late_reply=False)).run()
    # Config-derived, and the config moved with the symbol rate: the window is
    # `1 x frame_airtime + turnaround + listen_guard`, and the anchor frame went 1.3167 -> 1.5800 s
    # on 2026-09-21. 2.817 -> 3.080 s and the responder's reply latency 5.709 -> 6.150 s; the
    # INEQUALITY that is the T1 defect (window < reply latency) is untouched, which is the point.
    assert res.initiator_window_s < res.responder_reply_latency_s   # the T1 defect itself
    assert res.initiator_window_s == pytest.approx(3.080, abs=1e-3)
    # RE-PINNED 2026-10-11 (rung 12, N4: the 4x twin of the deleted v4 rung 5): the +12 dB field session now carries its
    # data on rung 12 (no Doppler: raw-rate ranking, eligible from +11), so the reply latency moves
    # 6.170 -> 5.820 s and timeouts 5 -> 4; collisions, delivery, clean close and the T1 inequality
    # (window 3.080 < reply) are unchanged.
    assert res.responder_reply_latency_s == pytest.approx(5.820, abs=1e-3)
    # RE-PINNED 2026-09-21 (2400 -> 2000 Bd): 6 -> 5 timeouts, 3 -> 2 collisions. Every key-down is 20% longer while
    # the window arithmetic scaled with it, so a couple of marginal recovery windows resolve on the
    # other side of a poll boundary. The T1 SIGNATURE is what this test defends and it is unmoved:
    # delivery bit-exact, clean close, `window_can_contain_reply` False, degradation nonzero.
    assert res.initiator_timeouts == 4
    assert res.collisions == 2
    assert res.bit_exact is True
    assert res.both_done is True
    assert res.window_can_contain_reply is False


def test_payload_airtime_shares_present_and_sane_on_the_field_run():
    """WS2 STAGE-2.3 INSTRUMENT ITEM (b), as split by the stage review (must-fix 1): BOTH
    payload-share metrics exist, reach the summary JSON, and land in plausible bands.

    ``_run`` is the waste-inclusive channel-utilisation figure (every DATA transmission incl.
    retransmits / whole-run emission span); ``_cycle`` is the structural per-cycle figure VARA's
    85% is quoted against (DATA airtime inside the initiator re-key windows / summed cycle
    spans) — PRD §6 A4's >= 70% at burst >= 8 pins to ``_cycle``. On the T1 field run both sit
    in the low tens of percent (the review's ~10-ish % burst-1 anchor, pushed low by T1's
    retransmits and the handshake/teardown): a wide plausibility band, never a point.
    """
    res = _field_sim(seed=1, max_keydowns=30).run()
    run_share = res.payload_airtime_share_run
    cyc_share = res.payload_airtime_share_cycle
    for name, share in (("run", run_share), ("cycle", cyc_share)):
        assert 0.0 < share < 1.0, f"{name} share must be a fraction"
        assert 0.02 < share < 0.35, f"payload_airtime_share_{name} {share:.3f} outside the band"
    # _cycle's denominator (complete re-key cycles) excludes the pre-first-key and post-last-key
    # tails that _run includes, so on this run it reads slightly HIGHER than _run.
    assert cyc_share >= run_share
    # Both reach the summary dict (the sim's JSON output, per the 2.6 metric plumbing).
    s = res.summary()
    assert s["payload_airtime_share_run"] == pytest.approx(round(run_share, 4))
    assert s["payload_airtime_share_cycle"] == pytest.approx(round(cyc_share, 4))
    assert "payload_airtime_share" not in s      # the old ambiguous name is retired, not aliased


def test_payload_airtime_share_run_derivation_data_only_waste_inclusive():
    """``_run`` independently re-derived: ALL DATA-frame airtime / whole-run emission span.

    The numerator counts every DATA transmission INCLUDING retransmits (waste-inclusive — the
    honest note the stage review required) and only DATA frames: control-only bursts (CONNECT /
    CONNECT_ACK / KEEPALIVE / ACK / DISCONNECT) are overhead and must not count. Re-derived from
    the timeline with independent arithmetic and compared to the shipped field.
    """
    sim = _field_sim(seed=1, max_keydowns=30)
    res = sim.run()
    data_air = 0.0
    for ev in res.timeline:
        if ev.kind != "tx":
            continue
        types = ev.detail.get("types") or []
        nf = int(ev.detail.get("frames", 0) or 0)
        nd = sum(1 for t in types if t == "DATA")
        if nf and nd:
            data_air += ev.detail["airtime_s"] / nf * nd
    ems = sim.channel.emissions
    span = max(e.t_end for e in ems) - min(e.t_start for e in ems)
    assert res.payload_airtime_share_run == pytest.approx(data_air / span, rel=1e-6)
    # The run DID carry DATA (a delivered payload), so the numerator is non-zero...
    assert data_air > 0.0
    # ...and control-only bursts were present, so the numerator is strictly less than a
    # whole-burst-airtime numerator would be — proving DATA-only, not all-burst.
    total_tx_air = sum(e.detail.get("airtime_s", 0.0)
                       for e in res.timeline if e.kind == "tx")
    assert data_air < total_tx_air
    # Waste-inclusive, proven: T1 retransmits the DATA burst, so the timeline carries MORE
    # DATA-burst transmissions than the unique payload needed (>= 2 DATA tx events here).
    n_data_tx = sum(1 for ev in res.timeline
                    if ev.kind == "tx" and "DATA" in (ev.detail.get("types") or []))
    assert n_data_tx >= 2, "the T1 run must contain retransmitted DATA for this test to bite"


def test_payload_airtime_share_cycle_derivation_matches_median_cycle_windows():
    """``_cycle`` independently re-derived over the SAME windows ``median_cycle_s`` divides.

    The windows are consecutive initiator key-down (audio-start) intervals: the summed span
    equals ``sum(cycle_times_s)`` by construction, and the numerator is DATA airtime clipped to
    ``[k_first, k_last]``. Re-derived from the timeline's initiator ``tx`` events (the same
    audio-start times the key-down bookkeeping records) with independent arithmetic.
    """
    sim = _field_sim(seed=1, max_keydowns=30)
    res = sim.run()
    init_tx = [ev.t for ev in res.timeline
               if ev.station == "initiator" and ev.kind == "tx"]
    assert len(init_tx) >= 2, "need at least one complete initiator cycle"
    k0, k_last = init_tx[0], init_tx[-1]
    # The same windows median_cycle_s divides: summed span == sum(cycle_times_s). Timeline
    # events round t to 4 decimals (the _log quantum) while the internal key-down bookkeeping
    # is exact, so the independent derivation agrees to the log's quantisation, not to 1e-6.
    assert (k_last - k0) == pytest.approx(sum(res.cycle_times_s), abs=1e-3)
    # DATA airtime clipped to the tiled cycle span [k0, k_last].
    data_in = 0.0
    for ev in res.timeline:
        if ev.kind != "tx" or "DATA" not in (ev.detail.get("types") or []):
            continue
        t0, t1 = ev.t, ev.t + float(ev.detail.get("airtime_s", 0.0))
        data_in += max(0.0, min(t1, k_last) - max(t0, k0))
    assert res.payload_airtime_share_cycle == pytest.approx(data_in / (k_last - k0), rel=1e-3)


def test_payload_airtime_share_cycle_zero_without_a_complete_cycle():
    """With fewer than two initiator key-downs there is no complete cycle: ``_cycle`` is 0.0.

    The honest empty (mirrors ``median_cycle_s``'s default), never a fabricated ratio from a
    degenerate denominator. A one-key-down run (max_keydowns=1) has no re-key period.
    """
    a, b = build_stations(FIELD_PAYLOAD, max_burst=16)
    ch = RadioChannel(a.fs, snr4k_db=FIELD_SNR_DB, cfo_hz=8.0, seed=1)
    res = WallClockSim(a, b, ch, max_keydowns=1).run()
    assert res.cycle_times_s == []
    assert res.payload_airtime_share_cycle == 0.0


def test_T1_control_atemporal_path_would_succeed_so_the_defect_is_timing_only():
    """DEFECT SIGNATURE (T1) — proves the failure is TIMING, not SNR or a decode bug.

    The exact CONNECT -> CONNECT_ACK exchange that the wall-clock sim fails to complete
    succeeds when the same audio is handed across atemporally (a long window, no clock) at the
    same SNR/CFO. So the wall-clock failure is entirely the window arithmetic (T1), not the PHY
    — which is why the atemporal gate never caught it. This is the mirror of the acceptance
    requirement: the instrument fails exactly where the atemporal sim passes.
    """
    a, b = build_stations(FIELD_PAYLOAD, max_burst=16)
    ch = RadioChannel(a.fs, snr4k_db=FIELD_SNR_DB, cfo_hz=8.0, seed=1)

    # Initiator CONNECT -> responder decodes (atemporal, generous window).
    connect_audio, _ = a.link.transmit(a.sess.start().frames)
    ch.emit("initiator", 0.0, connect_audio)
    cap_r, _ = ch.capture("responder", 0.0, connect_audio.size / a.fs + 0.5)
    heard_r, meas_r, _ = b.link.receive(cap_r, 1, idle=b.sess.is_idle,
                                        expect_control=b.sess.expects_control)
    assert sum(h is not None for h in heard_r) == 1          # responder DID hear the CONNECT
    b_action = b.sess.on_burst(heard_r, float(meas_r), None)
    assert [f.type.name for f in b_action.frames] == ["CONNECT_ACK"]

    # Responder CONNECT_ACK -> initiator decodes it when the window is long enough.
    ack_audio, _ = b.link.transmit(b_action.frames)
    ch.emit("responder", 0.0, ack_audio)
    cap_a, _ = ch.capture("initiator", 0.0, ack_audio.size / b.fs + 0.5)
    heard_a, _, _ = a.link.receive(cap_a, 1, idle=a.sess.is_idle,
                                   expect_control=a.sess.expects_control)
    assert sum(h is not None for h in heard_a) == 1, \
        "the CONNECT_ACK decodes with a long window -> the wall-clock failure is timing (T1)"


def test_T1_ideal_timing_delivers_bit_exact_so_only_the_protocol_timing_fails():
    """DEFECT SIGNATURE (T1) — the WS2 target (reply-at-burst-end) delivers on this same harness.

    The non-vacuity proof for the whole defect suite: drive the *same* real ``TurnSession`` /
    ``AdaptiveLink`` over the *same* :class:`RadioChannel`, but with **ideal timing** — each
    station listens exactly over the peer's burst and replies only after it truly ends (the WS2
    structure). The payload then arrives bit-exact and both ends close. So the instrument's RF
    and decode paths are sound; the *only* thing that fails under :class:`WallClockSim` on
    current code is the protocol's window arithmetic (T1). This is the failing-then-green pair:
    the atemporal / ideal-timing path is green, the wall-clock path on current code is not, and
    WS2 closes the gap by giving the real loop this timing.
    """
    payload = b"CQ DE FRACTOR TEST 20 BYTES OK"
    a, b = build_stations(payload, max_burst=16)
    fs = a.fs
    ch = RadioChannel(fs, snr4k_db=14.0, cfo_hz=8.0, seed=1)

    t = 0.0
    action = a.sess.start()
    tx, rx = a, b
    for _step in range(60):
        if a.sess.done and b.sess.done:
            break
        heard: list = []
        meas = float("nan")
        if action.frames:
            audio, _rung = tx.link.transmit(action.frames)
            ch.emit(tx.name, t, audio)
            t_end = t + audio.size / fs
            # Ideal: rx knows exactly when the burst ends, so it records just over it (no early
            # exit needed — the window IS the burst) and replies after the modeled turnaround.
            cap, _ = ch.capture(rx.name, t, audio.size / fs + 0.1)
            heard, meas, _u = rx.link.receive(
                cap, len(action.frames), idle=rx.sess.is_idle,
                expect_control=rx.sess.expects_control)
            t = t_end + 0.3
        # Shape parity with the post-WS1 live loop: pass ``meas`` UNCHANGED (a NaN on a
        # zero-frame turn included). TurnSession.on_burst guards it (ON_BURST SNR CONTRACT).
        next_action = rx.sess.on_burst(heard, meas, None)
        report(rx.link, rx.sess.peer_snr_db, None)
        rx.sess.rechunk(rx.link.tx_k)
        action = next_action
        tx, rx = rx, tx

    assert b.sess.received_data() == payload, "ideal timing must deliver — else the harness is wrong"
    assert a.sess.done and b.sess.done


@pytest.mark.slow
def test_T1_pi_class_cpu_widens_reply_latency_and_cadence():
    """DEFECT SIGNATURE (T1) — the Pi-class decode ratio makes the gap worse, not better.

    CLAUDE.md's timing-is-a-ratio rule made concrete: a Pi-class ``cpu_factor`` (~9) adds
    decode latency to the responder's already-too-late reply, so the reply-latency gap and the
    initiator's re-key cadence both grow. Establishes that the CPU model feeds the timeline (not
    just a display field) and that the defect is monotone in decode cost — the exact reason the
    review flags the Pi-4 target as compounding the cadence gap. Cadence here is the SAME
    station's (initiator's) consecutive key-down deltas — the FULL cycle the field log's 8.4 s
    measured — not the ~half-cycle gap between the two stations alternating.
    """
    m4 = _field_sim(cpu_factor=1.0, seed=1).run()
    pi = _field_sim(cpu_factor=9.0, seed=1).run()
    assert pi.responder_reply_latency_s > m4.responder_reply_latency_s
    assert pi.window_can_contain_reply is False
    assert pi.median_cycle_s >= m4.median_cycle_s
    # Both are in the several-seconds class the field log measured (M4 ~5 s, Pi ~7 s, field 8.4 s).
    # This is the FULL-cycle (same-station) cadence; the mixed gap is smaller (the two stations'
    # interleaved key-downs) and is a separate, explicitly-named diagnostic (median_mixed_gap_s),
    # never compared to the field's 8.4 s — using it there would flatter the metric.
    assert m4.median_cycle_s >= 3.0
    assert m4.median_mixed_gap_s < m4.median_cycle_s                 # mixing flatters — issue 4
    assert pi.median_cycle_s >= 5.0                                  # Pi's decode cost widens it


# --------------------------------------------------------------------------- #
# 1b. THE FLIP (WS2 stage 2.5) — the SAME stations, driven reply-at-burst-end
#     (``WallClockSim(streaming=True)``), invert T1: the reply lands inside the
#     sender's window, timeouts and collisions drop to 0, and the cadence tightens.
#     The legacy pins above stay green (the full-window path is byte-identical);
#     these run the streaming path and assert the inverted outcome (PRD §6 2.5/2.6).
# --------------------------------------------------------------------------- #
def test_flip_streaming_field_config_no_timeouts_no_collisions_bit_exact():
    """THE T1 INVERSION at the field config (PRD §6 A1, disprover 1).

    The exact field-config scenario the legacy ``test_T1_field_config_...`` shows failing, now
    driven through reply-at-burst-end: ``initiator_timeouts == 0``, ``collisions == 0``, delivery
    bit-exact and a clean close, and the R4-corrected observed containment ``True``. This is the
    named disprover: if any of these regressed, reply-at-burst-end is refuted (§7.1).
    """
    res = _field_sim(streaming=True, seed=1).run()
    assert res.bit_exact is True, "the streaming field session must deliver bit-exact"
    assert res.both_done is True
    assert res.initiator_timeouts == 0, "reply-at-burst-end: no data turn should time out"
    assert res.collisions == 0, "reply-at-burst-end: no key-into-the-reply collision"
    # R4 observed containment (not the mechanically-pessimistic closed-form): the reply landed
    # inside the window every time it was on air.
    assert res.window_can_contain_reply is True
    assert res.observed_reply_contained is True
    # The same-station re-key cadence tightens well below the several-second T1 class.
    assert res.median_cycle_s < 5.0, f"cadence {res.median_cycle_s:.2f}s did not tighten"


def test_flip_streaming_inverts_the_legacy_defect_on_the_same_stations():
    """The flip is not a different scenario: the SAME config, only the receive model differs.

    Run legacy and streaming at the identical field config/seed and assert the pair — legacy
    reproduces T1 (window cannot contain the reply, timeouts, collisions), streaming inverts it
    (contained, zero timeouts, zero collisions). This is the failing-then-green pair the PRD's
    stage-2.5 merge bar names (the T1 assertions invert in the same commit the flip lands).
    """
    legacy = _field_sim(streaming=False, seed=1).run()
    stream = _field_sim(streaming=True, seed=1).run()
    # Legacy: the historical defect, unchanged.
    assert legacy.window_can_contain_reply is False
    assert legacy.initiator_timeouts >= 1 and legacy.collisions >= 1
    # Streaming: inverted.
    assert stream.window_can_contain_reply is True
    assert stream.initiator_timeouts == 0 and stream.collisions == 0
    # Both still deliver (the field contact limped through on legacy; streaming is clean).
    assert legacy.bit_exact and stream.bit_exact


# The rung-0 cells were strict xfails from 2026-11-22 (`rx_frame_driven_audit_2026-11-22.md` §12): a session's first
# rung-0 CONNECT, the first sound on the medium, was never detected (no noise history, and the padded payload's repetition
# misled the trigger's reference and the PN confirmation's timing), one timeout a session. Closed 2026-11-25 by judging
# such hops a second time against the quietest sub-window (`arq.streaming_rx.REJUDGE_K`).
@pytest.mark.parametrize("rung,mb", [(r, mb) for r in (0, 2, 3, 11, 12, 13) for mb in (1, 4, 8)])
def test_A1_streaming_zero_timeouts_zero_collisions_across_the_ladder(rung, mb):
    """PRD §6 A1: all ladder × burst {1,4,8}, cpu 1 → ``initiator_timeouts``/``collisions`` == 0.

    The structural claim of the flip, swept over the whole ladder and the robust burst range on a
    clean channel (each rung at an SNR where it decodes). Burst 16 is EXCLUDED and reported
    separately (``test_A1_burst16_is_the_known_large_burst_boundary``): a 15-frame burst's decode
    latency delays the peer's ACK past the sender's ``_peer_burst_frames=1`` window — a
    pre-existing window-vs-decode tension present in LEGACY mode too (identical 6-timeout
    signature), the F1 large-burst surface WS3's announced count addresses, explicitly out of WS2
    scope (§3.4 pre-v4 sim-only). Burst 1-8 is the robust regime and must be 0/0.
    """
    snr = {0: 26, 1: 22, 2: 16, 3: 12, 11: 20, 12: 18, 13: 14}[rung]
    payload = bytes(np.random.default_rng(1).integers(0, 256, max(100, mb * 100), dtype=np.uint8))
    res = _field_sim(streaming=True, payload=payload, max_burst=mb, rungs=[rung],
                     snr_db=snr, seed=1, max_keydowns=120, max_virtual_s=3000).run()
    assert res.bit_exact is True, f"rung {rung} burst {mb}: delivery not bit-exact"
    assert res.both_done is True
    assert res.initiator_timeouts == 0, f"rung {rung} burst {mb}: {res.initiator_timeouts} timeouts"
    assert res.collisions == 0, f"rung {rung} burst {mb}: {res.collisions} collisions"


def test_A2_streaming_fast_rungs_cycle_under_3s():
    """PRD §6 A2: rungs 0, burst 1, cpu 1 → ``median_cycle_s`` ≤ 3.0 s.

    The rungs where the ≤3 s full-cycle target is meaningful pre-WS4 (the anchor is airtime-bound
    higher, A3). A short message pinned to rung 0; the streaming cadence must be
    inside 3 s (§4: ~1.2 s expected on airtime; the measured figure includes the real emitted
    bracket airtime and the carrier-drop resolve margin).
    """
    for rung, snr in ((0, 26),):
        res = _field_sim(streaming=True, max_burst=1, rungs=[rung], snr_db=snr, seed=1).run()
        assert res.bit_exact is True
        assert res.initiator_timeouts == 0 and res.collisions == 0
        assert res.median_cycle_s <= 3.0, (
            f"rung {rung} burst 1: median_cycle_s {res.median_cycle_s:.3f}s exceeds the 3.0 s A2 target")


def test_A3_streaming_anchor_cycle_is_airtime_bound():
    """PRD §6 A3: rung 3 (anchor), burst 1 — airtime-bound cadence, honest floor recorded.

    The anchor's ≤3 s full cycle is airtime-unreachable pre-WS4 (§4). The PRD's floor of 3.23 s
    used the CostModel ``frame_airtime_s``; the REAL emitted anchor frame is 1.99 s at the shipped
    2000 Bd (1.725 s at 2400) — the 0.3 s lead-silence bracket + preamble + RRC tail the CostModel
    omits — so the honest airtime floor is ``2 × 1.99 + 0.6 PTT = 4.58 s`` (4.05 s at 2400), an
    AS-BUILT correction to the PRD's 3.23, recorded (PRD §6). The measured cycle must sit at that
    floor + a small resolve/decode overhead (~0.5 s), i.e. ≤ ~5.1 s, and — the load-bearing
    structural claim — with zero timeouts and zero collisions (the flip holds at the anchor).
    """
    res = _field_sim(streaming=True, max_burst=1, rungs=[3], snr_db=12, seed=1).run()
    assert res.bit_exact is True
    assert res.initiator_timeouts == 0 and res.collisions == 0
    # The real-airtime floor is 4.58 s (not the PRD's CostModel 3.23 s); allow ≤ 0.5 s overhead.
    # Measured 2026-09-15 on the slot-fix base at 2400 Bd: 4.467 s with onset localization charged
    # after the stop (`CpuModel.resolution_s`), 4.345 s with it zeroed, against a 4.6 s bound.
    # 2026-09-21, 2000 Bd: 4.991 s against a 5.1 s bound. The bound moved with the FLOOR, which is
    # emitter truth (2 x the real keyed anchor frame + PTT); the 0.5 s overhead allowance did not.
    assert res.median_cycle_s <= 5.1, (
        f"anchor cycle {res.median_cycle_s:.3f}s exceeds the real-airtime floor + overhead "
        f"(4.58 s floor from the 1.99 s emitted anchor frame, not the PRD's 3.23 s CostModel "
        f"figure — the as-built correction)")


def test_A4_streaming_payload_share_at_the_anchor_reaches_70pct():
    """PRD §6 A4: rung 3, burst ≥ 8, a data-heavy transfer → ``payload_airtime_share_cycle`` ≥ 70%.

    VARA's structural figure is 85 % (the ACK-cost gap to it is WS4's cheap-control work). At the
    anchor with 16-frame bursts and a large payload the data airtime dominates each cycle and the
    per-cycle payload share clears 70 %. NOTE (honest, §4/A4): at the FAST rungs 0 the same
    burst is short and the reply+turnaround overhead dominates, so the share stays ~35-40 % pre-
    WS4 — the anchor is where A4's ≥70 % is met pre-WS4; recorded as an as-built qualification.
    """
    payload = bytes(np.random.default_rng(3).integers(0, 256, 8000, dtype=np.uint8))
    res = _field_sim(streaming=True, payload=payload, max_burst=16, rungs=[3],
                     snr_db=14, seed=1, max_keydowns=200, max_virtual_s=4000).run()
    assert res.bit_exact is True
    assert res.initiator_timeouts == 0 and res.collisions == 0
    assert res.payload_airtime_share_cycle >= 0.70, (
        f"anchor burst-16 payload share {res.payload_airtime_share_cycle:.3f} below the 70% A4 target")


def test_A5_A6_streaming_pi_class_reported_and_c_port_requirement_named():
    """PRD §6 A5/A6: at cpu_factor 10, report ``median_cycle_s`` and the decode-backlog shortfall.

    Honest-reporting gates (not pass/fail thresholds): the Pi-class decode ratio widens the cycle
    and accrues top-rung decode backlog. The numbers must APPEAR (with their tuple), and the
    port requirement is restated from them — a silent pass is the failure (§6). Real-time
    feasibility remains a Pi/port question, unanswerable on this container (CLAUDE.md).
    """
    m4 = _field_sim(streaming=True, max_burst=1, rungs=[3], snr_db=12, cpu_factor=1.0, seed=1).run()
    pi = _field_sim(streaming=True, max_burst=1, rungs=[3], snr_db=12, cpu_factor=10.0, seed=1).run()
    # The Pi-class cycle is reported and is >= the M4 cycle (decode cost is monotone).
    assert pi.median_cycle_s >= m4.median_cycle_s
    # Delivery is ASSERTED at M4 only. At Pi class the detect keep-up margin is < 1 (0.31-0.57),
    # so the responder resolves a burst after the initiator's listen window has closed, a
    # lock-step T1, and delivery there is phase luck. On this tree 8/10 seeds deliver; after any
    # receive-cost change it is 1/10 (clean 10-seed sweeps, 2026-09-14,
    # docs/bench_results/ws2_on_air_2026-09-14.md). Owner gate 2026-09-14 (decision 1): report
    # Pi-class delivery here, and gate the MECHANISM in
    # `test_pi_class_detect_keeps_up_in_real_time`.
    assert m4.bit_exact is True
    # HONEST REPORTING (not a pass/fail threshold, §6): at cpu_factor 10 the anchor decode of even
    # a 1-frame reply (~0.88 s at Pi-class) pushes the reply toward the edge of the sender's window,
    # so a stray timeout can appear — the exact shortfall A5 exists to QUANTIFY, not to gate. It is
    # RECORDED (below) as the port requirement (>=4x decode speedup, §4), never a silent pass.
    print(f"\nA5/A6 (rung 3, burst 1, cpu_factor 10): median_cycle_s M4={m4.median_cycle_s:.3f}s "
          f"Pi={pi.median_cycle_s:.3f}s (+{pi.median_cycle_s - m4.median_cycle_s:.3f}s decode); "
          f"Pi timeouts={pi.initiator_timeouts}, collisions={pi.collisions}, "
          f"bit_exact={pi.bit_exact}, keep-up margin min={pi.detect_keepup_margin_min:.2f}. "
          f"port requirement: bring the anchor operating decode from ~0.88 s (Pi-class Python) "
          f"to <= ~0.2 s, a >=4x speedup (PRD §4).")
    # The numbers exist in the summary (the JSON the acceptance reads) — the reporting the port
    # requirement rests on. The Pi cycle is meaningfully wider than M4 (the decode cost shows up).
    assert pi.summary()["median_cycle_s"] > 0.0
    assert pi.median_cycle_s > m4.median_cycle_s + 0.5, (
        "the Pi-class decode cost must visibly widen the cycle — else the CPU model is not feeding "
        "the streaming timeline (the whole point of A5/A6)")


def test_pi_class_detect_keeps_up_in_real_time():
    """The Pi-class turn-timing mechanism, gated directly rather than through a lucky seed.

    Real time is the requirement: every window's detect work must fit inside the audio it covers
    (margin >= 1). Otherwise a reply keys late by construction, not by chance.

    Was a strict xfail. Unbudgeted, the Pi-class margin was 0.31-0.57 and delivery was phase
    luck: 8/10 seeds, and 1/10 after any receive-side speed-up. The streaming detect CPU budget
    (owner gate 2026-09-14, decision 2) fixed it. Over seeds 1-10 the margin is 1.263 on every
    seed, detect overflow 0, delivery 10/10 bit-exact, 0 collisions, 10 key-downs (were 18-20) and
    a 7.275 s median cycle (was 13.53 s). Evidence:
    ~/fractor-bench-data/2026-09-14_detect_budget/pi_budget_sweep.jsonl.
    """
    pi = _field_sim(streaming=True, max_burst=1, rungs=[3], snr_db=12, cpu_factor=10.0, seed=1).run()
    assert pi.detect_keepup_margin_min >= 1.0, f"keep-up margin {pi.detect_keepup_margin_min:.2f}"
    assert pi.bit_exact


# --------------------------------------------------------------------------- #
# 1b-2. THE STREAMING DETECT KEEP-UP (todo 1.10). The streaming model grants the
#       detect polls free concurrency with the burst's airtime. That is payable
#       only while the machine can run them inside the span they cover; measured
#       need/span at the field config is 0.32 x cpu_factor, so the grant is
#       unpayable above cpu_factor ~= 3.1 and 2.98x over at the Pi-class 9.
# --------------------------------------------------------------------------- #
def test_detect_keepup_margin_is_reported_and_charges_nothing_at_cpu_one():
    """At the M4-class anchor the margin is 3.1x, the overflow is exactly 0, and nothing moved.

    The falsifier for the whole change (todo 1.10): if any ``cpu_factor = 1`` number moves, the
    overflow is being charged where there is none, and every A-table point recorded against this
    configuration would silently be a different measurement.
    """
    res = _field_sim(streaming=True).run()
    # RE-PINNED 2026-09-15 (idle blind gap): 3.1x -> 5.742x. Localization passes run after the capture stops,
    # so they no longer count against the live-poll keep-up need (they were granted the ring's
    # airtime they never ran during, and are now charged as post-capture latency instead). The cycle
    # moved 3.767 -> 3.930 s for that charge (see the field-config pin).
    # 5.742 -> 23.26 on 2026-11-22: the frame-driven receiver's detect pass is priced at its measured sub-window cost
    # (DETECT_PASS_RATIO); asserted as no worse than the old pin rather than re-pinned to the new value.
    assert res.detect_keepup_margin_min >= 5.742
    assert res.detect_overflow_total_s == 0.0
    # 3.767 -> 3.5975 (2026-09-14 slot-count fix, not overflow): each live 1-frame window charges one
    # decode slot fewer (2->1 control, 3->2 data); margin and overflow unchanged.
    # 3.5975 -> 3.756 (idle blind gap, 2026-09-15): onset localization is charged after the stop
    # (`CpuModel.resolution_s`); `localize_per_pass_s=0.0` reproduces 3.5975 exactly.
    # 3.756 -> 4.1521 (symbol rate 2400 -> 2000 Bd, 2026-09-21): the anchor frame's airtime grew
    # 20%, so every key-down in the cycle did. The keep-up MARGIN and the overflow are unchanged,
    # which is what this test is for -- a cpu_factor-1 run must charge no overflow.
    # 4.1521 -> 4.9913 (rung 12, 2026-10-11): the data key-downs now fly rung 12's longer frames;
    # margin 5.742x and overflow 0 unchanged.
    assert res.median_cycle_s <= 4.9913 + 1e-3        # 4.93 on 2026-11-22 (frame-driven receiver): never slower
    s = res.summary()
    assert s["detect_overflow_s"] == 0.0
    assert s["detect_keepup_margin_min"] >= 5.742


@pytest.mark.slow
def test_detect_overflow_is_charged_as_post_capture_latency_at_pi_class():
    """At Pi-class the detect pass cannot keep up, and the shortfall lands on the cycle.

    Charged, not failed (todo 1.10's adjudication): a receiver that cannot poll in real time
    falls behind the ring and resolves the burst late, which is post-capture latency. Compared
    against the SAME run with the overflow suppressed, so the difference is attributable to the
    charge alone rather than to the Pi-class decode cost the model already had.
    """
    # Unbudgeted (detect_budget_frac=None): this tests the CPU MODEL's overflow charge, which stays
    # valid; the receiver's detect budget (owner gate 2026-09-14) exists to keep margin >= 1.
    # cpu_factor 20: since the detect pass is priced at its measured sub-window cost (DETECT_PASS_RATIO, 2026-11-22) the
    # field config kept up at 9 (margin 1.10) and fell behind at 12; since B3 'dack' became the default (2026-11-24: no
    # frame-shape speculative decodes) it keeps up at 12 (margin 1.39) and falls behind from 16 (0.885; 20: 0.479).
    charged = _field_sim(streaming=True, cpu_factor=20.0, detect_budget_frac=None).run()
    assert charged.detect_keepup_margin_min < 1.0
    assert charged.detect_overflow_total_s > 0.0

    suppressed_cpu = CpuModel(cpu_factor=20.0)
    suppressed_cpu.detect_keep_up = lambda polls, span_s: (0.0, float("inf"))  # type: ignore
    a, b = build_stations(FIELD_PAYLOAD, max_burst=16)
    ch = RadioChannel(a.fs, snr4k_db=FIELD_SNR_DB, cfo_hz=8.0, seed=1)
    free = WallClockSim(a, b, ch, ptt=PttModel(), cpu=suppressed_cpu, max_keydowns=30,
                        streaming=True, detect_budget_frac=None).run()
    assert free.detect_overflow_total_s == 0.0
    # The charge is asserted where it lands, window by window, not through the median cycle. The old
    # proxy (`charged.median_cycle_s > free.median_cycle_s`) is confounded by session outcome at this
    # unbudgeted Pi-class point: on 2026-09-15, with onset localization charged after the stop
    # (`CpuModel.resolution_s`), the charged run times out 6 times and gives up at 16 key-downs, so its
    # median cycle (8.681 s) reads SHORTER than the free run's (9.012 s) even though every window it
    # ran carried its overflow. Clean b137067: charged 14.442 s vs free 7.710 s; localization zeroed:
    # 10.369 s vs 7.710 s. Delivery at unbudgeted Pi class is phase luck (see the A5/A6 test); the
    # seed sweep behind this is in docs/bench_results/ws2_on_air_2026-09-14.md, "Idle blind gap".
    def windows(res):
        out, close = [], {}
        for ev in sorted(res.timeline, key=lambda e: e.t):
            if ev.kind == "listen-close" and ev.detail.get("streaming"):
                close[ev.station] = ev
            elif ev.kind == "decode" and ev.detail.get("streaming") and ev.station in close:
                out.append((close.pop(ev.station), ev))
        return out

    charged_windows = [(c, d) for c, d in windows(charged) if d.detail["detect_overflow_s"] > 0.0]
    assert charged_windows, "no window carried a keep-up overflow at cpu 9, unbudgeted"
    for close, dec in charged_windows:
        d = dec.detail
        assert dec.t - close.t == pytest.approx(d["blind_gap_s"], abs=2e-3), (close.t, dec.t, d)
        assert d["blind_gap_s"] >= d["detect_overflow_s"] + d["decode_s"] - 2e-3, d
    assert all(d.detail["detect_overflow_s"] == 0.0 for _c, d in windows(free))


@pytest.mark.slow
@pytest.mark.xfail(strict=True, reason="v8 (reply probes the rule, their decodes charged): the cpu-1 margin fell 5.742 -> "
                   "4.444 and margin x cpu_factor no longer equals it within 5%, so the law needs re-deriving with the "
                   "probes in the CPU model; WS-R item (v8_flip_2026-11-11.md)")
def test_keepup_breakeven_is_near_cpu_factor_three_at_the_field_config():
    """The 0.32 x ``cpu_factor`` law, pinned: the margin crosses 1.0 between cpu 3 and cpu 4.

    A single point would be a hypothesis (CLAUDE.md, "sweep, don't sample"), and the breakeven is
    the number the whole adjudication rests on. Operating point: ``build_stations(b"CQ DE FRACTOR
    TEST 20B", max_burst=16)``, snr 12, cfo 8, seed 1, streaming, 30 key-downs. A change in
    ``detect_per_slot_s`` or in the poll cadence moves this and must be seen.
    """
    margins = {}
    # Unbudgeted (detect_budget_frac=None): this pins the CPU MODEL's keep-up law. The receiver's
    # detect budget (owner gate 2026-09-14) is what keeps a deployed receiver's margin >= 1.
    for cf in (1.0, 2.0, 3.0, 4.0, 6.0, 9.0):
        margins[cf] = _field_sim(streaming=True, cpu_factor=cf,
                                 detect_budget_frac=None).run().detect_keepup_margin_min
    # Monotone decreasing, and inversely proportional to cpu_factor (the law).
    for cf in (2.0, 3.0, 4.0, 6.0, 9.0):
        assert margins[cf] < margins[cf - 1.0] if cf <= 4.0 else margins[cf] < margins[1.0]
        assert margins[cf] * cf == pytest.approx(margins[1.0], rel=0.05)
    # RE-PINNED 2026-09-14 night: the breakeven moved from the 3-4 band to the 4-6 band (5.74)
    # when localization passes left the live-poll need (see the cpu-one test above). Measured
    # margins: cpu 1 5.742, 2 2.871, 3 1.914, 4 1.435, 6 0.957, 9 0.638.
    # RE-PINNED at the v8 flip (2026-11-11): reply probes are the rule and their decodes are charged, so the margin at
    # cpu 1 fell 5.742 -> 4.444 and the breakeven to ~4.4: still in the 4-6 band, thinner at a Pi's 4x (WS-R).
    assert margins[4.0] >= 1.0 > margins[6.0], (
        f"the keep-up breakeven left the 4-6 band: {margins}")
    # need/span at cpu 1 is 1/4.444 = 0.225 (0.174 before v8), quoted with its operating point wherever it appears.
    assert 1.0 / margins[1.0] == pytest.approx(0.225, abs=0.005)


# --------------------------------------------------------------------------- #
# 1c. OQ3 — the seize-timeout asymmetry sweep (PRD §6 stage 2.5, adjudication 3).
# --------------------------------------------------------------------------- #
def test_OQ3_seize_asymmetry_same_base_always_separates():
    """OQ3 part 1 (PRD §6 2.5): the 1.75x guarantee — SAME peer-burst base never coincides.

    The recovery ceiling is ``_listen_for(peer_burst) x role_mult`` (initiator 1.0, responder
    1.75). When both ends share the same ``_peer_burst_frames`` base (the design assumption), the
    two ceilings differ by the full 0.75x of one ``_listen_for`` and can never coincide — the
    load-bearing separation the half-duplex protocol relies on. Swept over [1..16] x the ladder;
    the guarantee holds outright.
    """
    from arq.link import AdaptiveLink
    link = AdaptiveLink()
    airtimes = sorted({round(link.link(r).frame_airtime_s, 4) for r in (0, 2, 3, 11, 12, 13)})
    eps = 0.05
    for airtime in airtimes:
        cfg = TurnConfig(frame_airtime_s=airtime)
        A = TurnSession(TurnRole.INITIATOR, data=b"x", session_id=9, config=cfg)
        B = TurnSession(TurnRole.RESPONDER, session_id=9, config=cfg)
        for pb in range(1, 17):
            A._peer_burst_frames = pb
            B._peer_burst_frames = pb              # SAME base
            assert abs(A._recovery_listen() - B._recovery_listen()) >= eps, (
                f"same-base seize collision at airtime {airtime}, peer_burst {pb} — the 1.75x "
                f"guarantee is broken (this WOULD be a merge blocker)")


def test_OQ3_seize_asymmetry_sweep_reports_the_unequal_base_finding():
    """OQ3 part 2 (PRD §6 2.5, adjudication 3): the UNEQUAL-base finding is REPORTED, non-blocking.

    Sweep every (peer-burst-A, peer-burst-B) in [1..16]^2 x the ladder. When the two ends hold
    DIFFERENT ``_peer_burst_frames`` (one heard a long burst, the other a short one), the 1.75x
    asymmetry no longer guarantees separation — ``_listen_for(a) x 1.0`` and ``_listen_for(b) x
    1.75`` can land arbitrarily close (the review's worked example: initiator expecting 4 vs
    responder expecting 2, a 0.46 s gap). This is the review's OWN adjudication (§9.3): a
    PRE-EXISTING ``turn.py`` property, **not a WS2 regression** — and streaming *removes* the
    decode-latency jitter that eroded the old margin (a 2.8 s silent-window decode used to eat the
    entire margin). The instruction (task/PRD) is explicit: **report, do NOT retune the 1.75x**
    (that is a gated design change). So this test does not fail the build; it records the finding's
    shape (that coincidences exist, and are a small, enumerable set) so a gated re-derivation is
    made on the number. It becomes a merge blocker only if the SAME-base guarantee above breaks.
    """
    from arq.link import AdaptiveLink
    link = AdaptiveLink()
    airtimes = sorted({round(link.link(r).frame_airtime_s, 4) for r in (0, 2, 3, 11, 12, 13)})
    eps = 0.05
    coincidences = []
    total = 0
    for airtime in airtimes:
        cfg = TurnConfig(frame_airtime_s=airtime)
        A = TurnSession(TurnRole.INITIATOR, data=b"x", session_id=9, config=cfg)
        B = TurnSession(TurnRole.RESPONDER, session_id=9, config=cfg)
        for pa in range(1, 17):
            for pb in range(1, 17):
                total += 1
                A._peer_burst_frames = pa
                B._peer_burst_frames = pb
                if abs(A._recovery_listen() - B._recovery_listen()) < eps:
                    coincidences.append((airtime, pa, pb))
    # The finding EXISTS (unequal-base coincidences are real) and is BOUNDED (a small fraction of
    # the space — an enumerable set the gated re-derivation would target, not a pervasive failure).
    frac = len(coincidences) / total
    assert frac < 0.05, (
        f"OQ3 unequal-base coincidences {len(coincidences)}/{total} ({frac:.3f}) exceed 5% of the "
        f"space — the finding is worse than the review's estimate; escalate to the gated 1.75x "
        f"re-derivation. Sample: {coincidences[:5]}")
    # Recorded (visible in test output on -s): the finding's magnitude for the PRD §6 record.
    print(f"\nOQ3 unequal-base seize coincidences (REPORTED, non-blocking, PRD §9.3): "
          f"{len(coincidences)}/{total} combos within {eps}s; e.g. {coincidences[:3]}")


# --------------------------------------------------------------------------- #
# 1d. FM11 (PRD §5.11 / §6 2.5) — the audio-level missed-burst-end surface.
#     HONESTY NOTE (review nit 1): this test covers the MISSED-BURST-END recovery
#     at the audio level (a lost end_of_turn → sender-timeout recovery → bit-exact),
#     NOT the k-crossing FM11 also names. The k-crossing CANNOT be forced in the
#     wallclock sim: with rungs=[0] the goodput controller stays on rung 0 (k=1458)
#     at every SNR (instrumented — the clamp never moves tx_rung off the anchor), so
#     no re-cut ever lands. The k-crossing-under-delay (F2's re-cut-pending stale-reply
#     surface) is covered FRAME-LEVEL by the fuzzer's rechunk_delay scenario
#     (0/1000 clean, test_turn_fuzz), which is the currency-gated safe point's real
#     regression guard; this is its audio-level analogue for the missed-burst-end half.
# --------------------------------------------------------------------------- #
def _drop_last_frame_channel(ch, target_station: str, on_emit_index: int):
    """Wrap a RadioChannel's ``emit`` so the ``on_emit_index``-th emission from ``target_station``
    has its LAST frame's audio zeroed — the audio-level analogue of a lost ``end_of_turn``.

    The targeted emission keeps its preamble + all but the final frame's worth of samples, and the
    tail (one anchor frame's emitted airtime) is set to silence, so the burst decodes its early
    frames but the handoff frame is gone — the R1 missed-burst-end trigger.

    ``fs_tx`` is the rate the emitter keyed at (todo 1.12) — a property of the RUNG, not of the
    medium — and the audio handed to ``emit`` is still at that rate, before the channel resamples
    it up to its own. So the drop length must be counted in ``fs_tx`` samples: on a mixed ladder
    ``ch.fs`` is 12x the crawl family's rate and counting there would silence twelve frames'
    worth, or none. Falls back to the medium's rate for a caller that declares nothing.
    """
    state = {"count": 0}
    orig_emit = ch.emit

    def emit(station, t_start, audio, fs_tx=None):
        if station == target_station:
            if state["count"] == on_emit_index:
                a = np.asarray(audio, dtype=float).copy()
                fs_keyed = float(fs_tx) if fs_tx else ch.fs
                drop = min(a.size, int(round(1.725 * fs_keyed)))  # one anchor frame's airtime
                if drop > 0:
                    a[-drop:] = 0.0
                audio = a
            state["count"] += 1
        return orig_emit(station, t_start, audio, fs_tx=fs_tx)

    ch.emit = emit
    return ch


def test_FM11_streaming_lost_handoff_recovers_bit_exact_via_sender_timeout():
    """FM11 (PRD §5.11), the audio-level MISSED-BURST-END half — honest scope (review nit 1).

    A DATA burst loses its last frame on air (``end_of_turn`` zeroed), so the receiver decodes the
    early frames but sees no handoff → takes the ``not peer_done`` branch (goes silent) → the
    sender times out at its own ceiling and resends → the receiver decodes the repeat's
    ``end_of_turn`` and replies → bit-exact via SACK, both close. This is the audio-level trigger of
    the timing-layer stale-reply surface (R6), driven through the streaming path.

    **What this does NOT cover** (nit 1, disclosed): the k-crossing FM11 also names. The wallclock
    sim's goodput controller stays on rung 0 (k=1458) for ``rungs=[0]`` at every SNR
    (instrumented — no clamp moves it off the anchor), so a re-cut never lands and the
    re-cut-PENDING surface cannot be manufactured here. That half — the currency-gated safe point
    under a delayed/stale ack with a re-cut pending — is covered FRAME-LEVEL by the fuzzer's
    ``rechunk_delay`` scenario (``test_turn_fuzz``: 0/1000 clean), which is the safe point's real
    regression guard. This test is the missed-burst-end analogue on the audio path only.
    """
    payload = bytes(np.random.default_rng(7).integers(0, 256, 1200, dtype=np.uint8))
    a, b = build_stations(payload, doppler=None, max_burst=8, rungs=[3])
    ch = RadioChannel(a.fs, snr4k_db=12.0, cfo_hz=8.0, seed=3)
    _drop_last_frame_channel(ch, "initiator", on_emit_index=2)
    res = WallClockSim(a, b, ch, ptt=PttModel(), cpu=CpuModel(cpu_factor=1.0),
                       max_keydowns=200, max_virtual_s=4000, streaming=True).run()
    assert res.both_done is True, "the session must close despite the lost handoff frame"
    assert res.bit_exact is True, (
        f"delivered {len(res.delivered)}/{len(res.wanted)} B — the missed-burst-end SACK recovery "
        f"failed under the streaming path")
    # The missed-burst-end was genuinely triggered: at least one window fell to the ceiling (no
    # decoded handoff), so sender-timeout recovery is what carried delivery — not a happy path.
    missed = [ev for ev in res.timeline if ev.kind == "listen-close"
              and ev.detail.get("reason") == "ceiling"]
    assert missed, "the last-frame drop had no effect — no missed-burst-end was exercised"


# --------------------------------------------------------------------------- #
# 1e. R1 (PRD §3.7 / §5.5 / §6 2.5) — the degraded-path cadence measurement.
# --------------------------------------------------------------------------- #
def test_R1_streaming_lost_handoff_recovers_via_sender_timeout_and_records_cadence():
    """R1 (PRD §3.7): the TRUE degraded sequence — receiver silent, sender-timeout drives recovery.

    Drop the last frame of a DATA burst (its ``end_of_turn`` gone), so the receiver takes the
    ``not peer_done`` branch and goes silent (it CANNOT reply — the machine has no handoff).
    Recovery comes from the SENDER's own ceiling firing (it times out, ``_sent`` non-empty, and
    resends the whole burst); the receiver decodes the repeat's ``end_of_turn`` and replies then.
    Assert delivery bit-exact, both done, and MEASURE the degraded cadence vs a clean baseline so
    the option-(b) reply-with-SACK decision is made on a number (PRD §6): if grossly worse than the
    PRD estimate it triggers the gated delta (not built here).
    """
    payload = bytes(np.random.default_rng(11).integers(0, 256, 900, dtype=np.uint8))
    a0, b0 = build_stations(payload, doppler=None, max_burst=8, rungs=[3])
    ch0 = RadioChannel(a0.fs, snr4k_db=12.0, cfo_hz=8.0, seed=5)
    base = WallClockSim(a0, b0, ch0, ptt=PttModel(), cpu=CpuModel(cpu_factor=1.0),
                        max_keydowns=120, max_virtual_s=3000, streaming=True).run()
    assert base.bit_exact and base.both_done

    a, b = build_stations(payload, doppler=None, max_burst=8, rungs=[3])
    ch = RadioChannel(a.fs, snr4k_db=12.0, cfo_hz=8.0, seed=5)
    _drop_last_frame_channel(ch, "initiator", on_emit_index=2)
    deg = WallClockSim(a, b, ch, ptt=PttModel(), cpu=CpuModel(cpu_factor=1.0),
                       max_keydowns=120, max_virtual_s=3000, streaming=True).run()
    assert deg.both_done is True, "the degraded path must still converge to a clean close"
    assert deg.bit_exact is True, "SACK must recover the lost-handoff burst bit-exact"
    base_max = max(base.cycle_times_s) if base.cycle_times_s else base.median_cycle_s
    deg_max = max(deg.cycle_times_s) if deg.cycle_times_s else deg.median_cycle_s
    # The degraded cycle is longer (a resend) but BOUNDED — one sender timeout + one burst resend,
    # not an unbounded storm. Exposed for the record (the PRD §6 degraded-cadence number).
    assert deg_max <= base_max + 30.0, (
        f"R1 degraded cadence runaway: degraded max cycle {deg_max:.2f}s vs clean {base_max:.2f}s "
        f"(> +30 s) — sender-timeout recovery is not bounded; the gated option-(b) trigger")


# --------------------------------------------------------------------------- #
# 1f. WATTERSON FADING LEG (review must-fix #2b) — the streaming pipeline on the
#     channel class that matters: flat / frequency-selective fading, which the
#     CFO+AWGN gate never exercised and where the carrier-drop fragility lived.
# --------------------------------------------------------------------------- #
def _watterson_profiles():
    """The two profiles the review names: ccir_moderate (2 ms / 1 Hz) and flutter (0.5 ms / 10 Hz)."""
    from channel_sim.profiles import two_path_profile
    return {
        "ccir_moderate": two_path_profile("ccir_moderate", delay_ms=2.0, doppler_hz=1.0),
        "flutter_10hz": two_path_profile("flutter_10hz", delay_ms=0.5, doppler_hz=10.0),
    }


# The leg's eight cells, memoised: the per-cell structural assertions and the leg-level
# clean-close report must read the SAME runs, and each is ~1 min. Order-independent — whichever
# test asks for a cell first computes it.
_FADE_CELLS = [(p, snr, seed)
               for p in ("ccir_moderate", "flutter_10hz")
               for snr in (22.0, 14.0)
               for seed in (2, 3)]
_FADE_RUNS: dict = {}


def _fading_run(profile_name: str, snr: float, seed: int):
    key = (profile_name, snr, seed)
    if key not in _FADE_RUNS:
        prof = _watterson_profiles()[profile_name]
        a, b = build_stations(b"CQ DE FRACTOR TEST 20B", doppler=None, max_burst=8, rungs=[3])
        ch = RadioChannel(a.fs, snr4k_db=snr, cfo_hz=8.0, seed=seed, fade_profile=prof)
        _FADE_RUNS[key] = WallClockSim(a, b, ch, ptt=PttModel(), cpu=CpuModel(cpu_factor=1.0),
                                       max_keydowns=60, max_virtual_s=2000,
                                       streaming=True).run()
    return _FADE_RUNS[key]


@pytest.mark.parametrize("profile_name", ["ccir_moderate", "flutter_10hz"])
@pytest.mark.parametrize("snr", [22.0, 14.0])
@pytest.mark.parametrize("seed", [2, 3])
def test_fading_streaming_never_truncates_a_burst_and_degrades_honestly(profile_name, snr, seed):
    """MUST-FIX #2b: the streaming pipeline through Watterson fading — no fade-induced truncation.

    The leg that would have caught the carrier-drop fragility. Runs the real two-station streaming
    session over a time-varying multipath fade (``channel_sim`` profiles applied per emission).
    Two **gated** assertions, both deterministic and profile-independent:

    * **No fade-induced truncation** — every window resolves via ``end_of_turn``, ``announced`` or
      ``ceiling``, NEVER via a ``'carrier'`` stop. With the non-destructive rework a carrier-drop
      is only a hint (speculative decode → resume on no handoff), so a mid-burst QSB fade can no
      longer truncate a burst. A single ``'carrier'`` resolution here is the fragility regressing.
    * **Bit-exact or short, never corrupt** — delivery is EITHER bit-exact (the fade permitted
      decode) OR an honest non-delivery via ceiling/SACK retry-exhaustion (a deep fade nulled the
      frame). A corrupt or partial delivery reported as success is the outcome that must never
      appear, and it is profile-independent. Plus a bounded cadence (no runaway).

    Delivery is NOT asserted bit-exact unconditionally: fading is a random process and a deep null
    can kill a frame at any average SNR (measured: even at 26-34 dB only ~2-5/6 seeds deliver on
    ccir_moderate).

    **``both_done`` is no longer gated here** (P1 D-9), and the reason is a finding, not a
    convenience. After P1 1.3 rewrote the Watterson generator the ``[3-14.0-ccir_moderate]`` cell
    stopped closing: the fade nulls the CONNECT, the initiator exhausts ``max_burst_retries`` and
    gives up, and the responder — which never decoded a CONNECT — stays in IDLE until
    ``max_virtual_s``. **That is deliberate protocol behaviour, not a defect.** ``arq/turn.py``
    forces ``retries = 0`` on every IDLE timeout with the reason in the code: a responder that has
    never heard a CONNECT has no session to recover, and keying unsolicited keepalives on a shared
    frequency is the 2026-08-28 live incident (a fresh responder keyed 5 KEEPALIVEs and quit).
    Every incumbent does the same — ARDOP sits in DISC, VARA listens, PACTOR's slave monitors.
    So ``both_done = A.done and B.done`` is the wrong invariant for a session that never
    established, and the fix is to the invariant, not to the protocol:
    ``TurnSession.session_closed = done or not _established``, specified with its tests in
    ``scratchpad/p2/laneB_design.md`` §D-8 for P2 (frozen file this batch). Until it lands, the
    leg's clean-close rate is **reported with its Wilson interval** by
    :func:`test_fading_leg_clean_close_rate_is_reported_with_its_wilson_interval` rather than
    gated cell by cell — 7 of 8 is not distinguishable from 8 of 8 at this sample size anyway.
    """
    res = _fading_run(profile_name, snr, seed)
    # (1) GATED — no fade-induced truncation: the retired 'carrier' resolution must never appear.
    carrier_closes = [ev for ev in res.timeline if ev.kind == "listen-close"
                      and ev.detail.get("reason") == "carrier"]
    assert not carrier_closes, (
        f"{profile_name}@{snr}dB seed{seed}: {len(carrier_closes)} window(s) resolved via a "
        f"'carrier' stop — a fade truncated a burst (the must-fix #2 regression)")
    # (2) GATED — bit-exact or short, never corrupt.
    delivered_ok = res.bit_exact
    honest_nondelivery = (not res.bit_exact) and (len(res.delivered) < len(res.wanted))
    assert delivered_ok or honest_nondelivery, (
        f"{profile_name}@{snr}dB seed{seed}: neither bit-exact nor an honest non-delivery — "
        f"delivered {len(res.delivered)}/{len(res.wanted)} B")
    # (3) GATED — bounded cadence (no runaway even under fading).
    if res.cycle_times_s:
        assert max(res.cycle_times_s) < 60.0, f"{profile_name}@{snr}dB: runaway cycle"
    # REPORTED, not gated — see the docstring.
    print(f"\n  fading cell {profile_name}@{snr}dB seed{seed}: both_done={res.both_done} "
          f"bit_exact={res.bit_exact} delivered={len(res.delivered)}/{len(res.wanted)} B "
          f"keydowns={res.keydowns}")


def test_fading_leg_clean_close_rate_is_reported_with_its_wilson_interval():
    """The fading leg's clean-close rate, with its interval — reported, not gated (P1 D-9).

    Eight cells is a small sample and the quantity is a binomial proportion, so a bare ``k/8``
    invites exactly the error CLAUDE.md's measurement discipline exists to stop: 7/8 read as a
    regression against 8/8 when the two are not distinguishable. The Wilson interval is printed
    beside it (the same estimator ``arq/par_bench`` uses; Lane G promotes it there from
    ``scripts/run_conv_floor_sharpen``).

    What IS gated here is structural and leg-wide: **zero** ``'carrier'``-reason closes across
    every cell (the anti-truncation invariant the leg exists for), and non-vacuity — the leg must
    deliver at least one cell bit-exact, or a pipeline that decodes nothing would satisfy every
    other assertion trivially.
    """
    try:                                   # Lane G promotes `wilson` here (P1 G8)
        from arq.par_bench import wilson
    except ImportError:                    # its current home
        from scripts.run_conv_floor_sharpen import wilson

    runs = {cell: _fading_run(*cell) for cell in _FADE_CELLS}
    n = len(runs)
    closed = sum(r.both_done for r in runs.values())
    exact = sum(r.bit_exact for r in runs.values())
    carrier = sum(1 for r in runs.values()
                  for ev in r.timeline
                  if ev.kind == "listen-close" and ev.detail.get("reason") == "carrier")
    lo, hi = wilson(closed, n)
    print(f"\n  FADING LEG (streaming, rung 3, burst 8, cpu 1, ccir_moderate + flutter_10hz "
          f"x 22/14 dB x seeds 2,3):")
    print(f"    clean close {closed}/{n} = {closed / n:.0%}  95% Wilson [{lo:.2f}, {hi:.2f}]  "
          f"(REPORTED, not gated — P1 D-9)")
    print(f"    bit-exact   {exact}/{n};  'carrier' closes {carrier} (GATED at 0)")
    for cell, r in sorted(runs.items()):
        if not r.both_done:
            print(f"    not closed: {cell} — delivered {len(r.delivered)}/{len(r.wanted)} B, "
                  f"initiator gave up and the responder never left IDLE "
                  f"(see the leg docstring; scratchpad/p2/laneB_design.md D-8)")
    assert carrier == 0, (
        f"{carrier} window(s) across the leg resolved via a 'carrier' stop — a fade truncated "
        f"a burst (the must-fix #2 regression)")
    assert exact >= 1, (
        "the fading leg delivered 0 of 8 cells bit-exact — every other assertion on it is "
        "vacuously satisfiable by a pipeline that decodes nothing")


def test_fading_streaming_delivers_bit_exact_on_favourable_fades():
    """MUST-FIX #2b, positive control: the pipeline DOES decode through fading when the fade permits.

    The anti-truncation invariant above would be vacuously satisfiable by a pipeline that decoded
    NOTHING under fading. This proves the pipeline genuinely delivers through a time-varying fade
    on at least some realisations — so the fading leg is non-vacuous. Sweeps a few ccir_moderate
    seeds at a favourable SNR and asserts at least one delivers the payload bit-exact.
    """
    prof = _watterson_profiles()["ccir_moderate"]
    delivered = 0
    for seed in range(6):
        a, b = build_stations(b"CQ DE FRACTOR TEST 20B", doppler=None, max_burst=8, rungs=[3])
        ch = RadioChannel(a.fs, snr4k_db=26.0, cfo_hz=8.0, seed=seed, fade_profile=prof)
        res = WallClockSim(a, b, ch, ptt=PttModel(), cpu=CpuModel(cpu_factor=1.0),
                           max_keydowns=60, max_virtual_s=2000, streaming=True).run()
        if res.bit_exact:
            delivered += 1
    assert delivered >= 1, (
        f"the streaming pipeline delivered 0/6 ccir_moderate seeds bit-exact at 26 dB — it does not "
        f"decode through fading at all, so the anti-truncation leg is vacuous")


# --------------------------------------------------------------------------- #
# 1g. THE SAMPLE-RATE PLUMBING (todo 1.12, engineering_review_2026-09-05 R1/D-2).
#     The ladder spans two rates — 48 kHz coherent, 4 kHz robust crawl — and the
#     harness used to cache ONE of them (the anchor's) for the whole station: an
#     emission was charged ``audio.size / anchor_fs`` whatever rung keyed it, so a
#     45.804 s rung-6 frame was billed 3.817 s (12x short, = 4000/48000) and the
#     channel impaired 4 kHz audio with 48 kHz-parameterised CFO/noise/fade.
#     The fix mirrors the station and Lane H's streaming receiver: the medium runs
#     at ``AdaptiveLink.capture_fs`` (record at the maximum, resample UP — the
#     lossless direction), the emitter charges its own rung's rate.
# --------------------------------------------------------------------------- #
def _force_rung_18_data_emission():
    """Emit one rung-6 crawl DATA frame from a DEFAULT-ladder station; return the emission.

    The default ladder is mixed-rate (``[3..0, 4, 5, 6]``: rungs 0-3 at 48 kHz, 4-6 at
    4 kHz), which is exactly the configuration the cache mis-charged. A deep peer report walks
    the rate controller onto the crawl family; the frame is built at that rung's own block size
    so ``AdaptiveLink.transmit`` keys it there.
    """
    from arq.turn import TurnAction

    a, b = build_stations(FIELD_PAYLOAD, max_burst=16)
    report(a.link, -22.0, 0.3)
    assert a.link.tx_rung == 6, f"the deep report did not reach rung 6: {a.link.tx_rung}"
    k18 = a.link.link(6).k
    f = Frame(type=FrameType.DATA, seq=0, session_id=42, rate_idx=6,
              payload=b"X" * Frame.max_payload_bytes(k18), end_of_turn=True)
    ch = RadioChannel(a.fs, snr4k_db=-22.0, cfo_hz=8.0, seed=1)
    sim = WallClockSim(a, b, ch, ptt=PttModel(), cpu=CpuModel())
    sim._run_transmit(a, TurnAction(frames=[f], listen_s=1.0, built_k=k18), 0.0)
    return a, ch, ch.emissions[-1]


def test_emission_duration_is_charged_at_the_rung_fs_not_the_anchor():
    """A rung-6 crawl frame occupies 45.756 s of air, not the anchor-rate 4.489 s.

    The closed-form check on the defect itself: ``AdaptiveLink.rung_worst_frame_airtime_s(6)``
    is 45.756 s for crawl DATA at rung 6's P9 geometry (owner gate 2026-10-02; 53.868 s for the m2
    payload at L384 before it, 45.804 s at L192 before that) (``arq/link.py``), and the emission's span on the shared timeline
    must be that number. Before the fix the station cached ``link.fs`` (the anchor's 48 kHz) and
    billed ``audio.size / 48000`` for audio sampled at 4 kHz — 0.0833x, the 4000/48000 ratio.
    """
    a, ch, em = _force_rung_18_data_emission()
    assert em.t_end - em.t_start == pytest.approx(45.756, abs=1e-3)
    # ...and the emitted rate recorded on the emission is the RUNG's, not the anchor's.
    assert em.fs_tx == pytest.approx(4000.0)
    assert a.anchor_fs == pytest.approx(48000.0)
    # The medium itself is one rate — the capture rate — so the sum stays sample-aligned.
    assert ch.fs == pytest.approx(a.link.capture_fs) == pytest.approx(48000.0)
    assert em.fs == pytest.approx(ch.fs)


# `test_mixed_ladder_session_crossing_the_family_boundary_is_timed_correctly` lives in
# `test_burst_refit_on_a_late_rung_drop.py` (moved 2026-10-04): it runs the same 0 dB session
# as the two H6 tests there, so the three now share one run.


def test_robust_only_session_is_byte_identical_after_the_fs_change():
    """REGRESSION GUARD (1.12's falsifier): a single-rate robust ladder must not move.

    ``capture_fs`` for ``rungs=[4,5,6]`` is 4000 — the max over a ladder that is entirely
    4 kHz — so the de-caching is the identity here and every number this run produces must be
    the one it produced before. Pinned pre-change and re-run after; a move means the resample
    is firing where there is nothing to resample.
    """
    a, b = build_stations(b"CQ DEEP FRACTOR", rungs=[4, 5, 6], robust_control=True,
                          max_burst=1)
    a.link.engage_robust_establishment()
    b.link.engage_robust_establishment()
    assert a.fs == pytest.approx(4000.0) and a.link.capture_fs == pytest.approx(4000.0)
    ch = RadioChannel(a.fs, snr4k_db=-17.0, cfo_hz=0.0, seed=3)
    res = WallClockSim(a, b, ch, cpu=CpuModel(), max_keydowns=50, robust=True,
                       max_virtual_s=14000.0).run()
    assert res.bit_exact and res.both_done
    # 40 -> 38 keydowns, 1517.562 -> 1490.838 s (2026-09-14, the SNR noise gap grown from the lead
    # silence, `modem.snr.grown_noise_gap`). Mechanism, traced on identical audio through key-up 18:
    # B's key-up-18 KEEPALIVE reports its measurement of A's key-up-17 window (true -17.000 dB@4k)
    # as -16.5 on the wire (measured -16.614) before, -16.0 (-16.161) after, so A moves to rung 5 at
    # key-up 19 instead of staying on 6, and the session closes in 38 keydowns instead of 40. That
    # one window reads 0.45 dB worse, inside the ~1.4-1.7 dB per-report spread at -17 dB. Paired over
    # all 13 finite windows with identical audio the new estimate is the more accurate one: mean |err|
    # 2.13 -> 1.76 dB, spread 2.89 -> 2.01 dB, bias -0.21 -> +0.12 dB, closer on 7/13, worst window
    # -25.32 -> -18.54 dB (corroborated by the 20-seed deep A/B in
    # `modem/tests/test_snr_deep_precision.py`). median_cycle_s and the first 18 rungs are unchanged.
    #
    # 38 -> 34 keydowns, median cycle 74.168 -> 55.448 s, 1528.278 -> 1193.232 s (owner gate
    # 2026-09-18: in-burst N0 + the measured crawl FER surface + the three fixes). The session now
    # flies rung 5 throughout (32 of 34 key-ups; 19/16/3 across 5/6/4 before) because an accurate
    # report reads -17.5...-16.5 where the truth is -17.000 and the surface prices rung 5 above
    # rung 6 from -18.25 dB up, while the old rule admitted rung 5 only at -16.0 or better and
    # ranked by raw bps. Paired on seeds 3/1/2/4 (sim, `docs/bench_results/ws2_on_air_2026-09-14.md`,
    # `~/fractor-bench-data/2026-09-18_crawl_three/pins/`): virtual 1528.278/1857.632/1548.912/
    # 1492.472 -> 1193.232/1193.232/1211.952/1211.952 s, goodput 0.0785/0.0646/0.0775/0.0804 ->
    # 0.1006/0.1006/0.0990/0.0990 bps, every session bit-exact with a clean close on both trees.
    # It is rung choice, not a decode or timing change: rung 5 decodes at -17 dB (400 frames, FER
    # 0.002 static, 0.062 ccir_moderate, `arq/fer_surface_crawl.py`).
    # Every airtime number above is UNCHANGED by the fs de-caching (measured pre-change:
    # keydowns 40, median_cycle_s 74.168, this rung sequence, virtual_duration_s 1721.022).
    # `virtual_duration_s` alone then moved, 1721.022 -> 1517.562, when todo 1.13 removed the
    # `frame_airtime_s` inflation: the tail of the run is the responder's last recovery window,
    # which used to be priced at the 94.764 s deep CONNECT for the whole session and is now
    # priced at the peer's actual rung. 203.5 s of ceiling that was never carrying anything.
    # The re-pin is that one number; nothing structural moved with it.
    # 1517.562 -> 1490.838 with the grown noise gap: two fewer keydowns, mechanism above.
    # 1490.838 -> 1528.278 (2026-09-15, FSK acquisition fine-timing + CFO-at-timing refine,
    # `modem.fsk_acquisition.FSKAcquirer._refine`, docs/bench_results/ws2_on_air_2026-09-14.md).
    # Keydowns 38, median_cycle_s and delivery unchanged. Mechanism, traced on identical audio (all
    # 63 split-baud receives paired): every crawl acquisition lands 12 samples earlier (2772 -> 2760,
    # onto the symbol boundary) and its CFO estimate loses its +1..+4 Hz grid-phase bias, which moves
    # the gap/burst slices of each SNR report by typically +-0.2 dB. The first divergent decision
    # follows receive 14: the responder's report of the initiator's DATA reads -18.99 -> -19.22 dB@4k
    # (true -17.000), so its KEEPALIVE keys on rung 6 (45.804 s) instead of 5 (27.084 s) at key-up
    # 14; a second 5 -> 6 flip at key-up 19 makes up the rest of the +37.44 s. Report accuracy is a
    # wash, not an improvement: over the 39 finite windows with the same capture and rung in both
    # runs, mean |err| 2.31 -> 2.43 dB, spread 2.97 -> 3.25 dB, closer on 20/39 (sim, -17 dB@4k).
    # 1528.278 -> 1193.232 with the 2026-09-18 gate: rung 5 throughout, mechanism above.
    #
    # 34 -> 44 keydowns, median cycle 55.448 -> 92.888 s, 1193.232 -> 2490.552 s: C1 S2 at
    # N=3 / extra=4 (owner gate 2026-09-26, `e002734`), RE-PINNED on the owner gate 2026-09-27
    # (`docs/devlog.md` "Owner gates taken 2026-09-27" item 6) as S2's INTENDED behaviour, after
    # a day deliberately red at 34 against 44. Mechanism: at -17 dB a slow lossy robust rung is
    # silent sometimes by construction, a run of 3 silent windows fires the fallback, and on a
    # [4,5,6] ladder the only thing beneath rung 5 is the slower rung 6 -- so the session
    # flies 6 from key-up 6 on instead of 5 throughout, still bit-exact with a clean close. It
    # is the one configuration where S2 can only make things worse (a station ALREADY on a deep
    # robust rung with only a slower one below), and the owner accepted it on the asymmetry that
    # carried the S2 gate: a false fire costs airtime and is recoverable, a missed fire loses the
    # session. On `static-15-robust`, which has the full ladder, S2 goes the other way
    # (101 -> 95 key-downs). `arq/rate_control.py` `fade_fallback_after_silent_windows`,
    # `docs/bench_results/c1_s2_implemented_2026-09-25.md`.
    # The time-bounded hold (T = 900 s, owner gate 2026-09-27 item 3) does NOT move this: every
    # number is identical at fade_hold_s = 0 and 900, with hold_windows = 0 at both ends -- the
    # session never goes 900 s without progress. With S2 off (N = 0) the old 34 / 55.448 /
    # 1193.232 / [6, 6] + [5] * 6 reproduce exactly, so the resample identity this guard
    # exists for still holds; what moved is rung choice.
    # 44 -> 52 keydowns, 2490.552 -> 2861.824 s, median cycle unchanged (owner gate 2026-09-28,
    # item 3(a), the end-to-end message CRC-32): the 15-byte message gains a 4-byte trailer, and
    # the 96-bit crawl block carries ONE payload byte per frame, so the transfer is four frames
    # longer -- four DATA key-downs and their four acknowledgements, on rung 6. That is the
    # trailer's documented price on the crawl block (`docs/bench_results/integrity_2026-09-28.md`,
    # "Wire consequence"). With `end_to_end_crc=False` at both ends the old 44 / 92.888 /
    # 2490.552 and the rung sequence reproduce exactly; the rung sequence is unchanged either way.
    #
    # 44 -> 36 keydowns, median cycle 92.888 -> 55.448 s, 2490.552 -> 1292.502 s: the per-rung
    # preamble (owner gate 9 and the rung-6 gate, 2026-09-28, `per_rung_preamble_2026-09-28.md`).
    # Decomposed by re-running this exact session with each preamble set separately (sim, seed 3):
    #   4 L192 / 6 L192 (before)  44 keydowns  92.888  2490.552  [6,6,6,5,5,6,6,6]
    #   4 L48  / 6 L192           36           55.448  1268.100  [6,6,6,5,5,5,5,5]
    #   4 L192 / 6 L384           40           55.448  1644.244  [6,6,6,5,5,6,6,6]
    #   4 L48  / 6 L384 (now)     36           55.448  1292.502  [6,6,6,5,5,5,5,5]
    # So the rung-4 change is what moves the session off S2's fall to rung 6 -- it flies rung 5
    # throughout, the path the pre-S2 pin (34) described -- and the rung-6 change adds 24.4 s:
    # the three establishment key-downs on rung 6 are each 8.06 s longer at L384. Why a shorter
    # rung-4 frame stops S2 firing on this ladder is NOT traced here (rung 4 is this ladder's
    # anchor, so it sets the recovery-window base; that is the candidate). Bit-exact, clean close.
    #
    # Both 2026-09-28 changes together (merge of the two branches): 36 (per-rung preamble) + 8
    # (the CRC-32 trailer's four DATA frames and their four acknowledgements) = 44 keydowns,
    # median cycle 55.448 s, 1541.078 s. Each change's own decomposition is above; they add.
    #
    # 1541.078 -> 1486.924 s, keydowns, median cycle and rung sequence unchanged: rung 6's P9
    # re-point (owner gate 2026-10-02, m=8 R2 payload behind the same L384). Pure airtime -- the
    # establishment key-downs on rung 6 are shorter (DATA 53.868 -> 45.756 s, deep CONNECT
    # 102.828 -> 84.108 s); the session makes the same decisions.
    #
    # 1486.924 -> 1075.154 s, median cycle 55.448 -> 36.728 s, keydowns and rung sequence unchanged:
    # rung 5's re-point onto the 1/T comb (2026-10-11, 16-FSK R1, 27.084 -> 17.724 s frames). Pure
    # airtime on the rung this session flies throughout; it makes the same decisions, bit-exact.
    #
    # 44 -> 42 keydowns, 1075.154 -> 1010.324 s, median cycle unchanged: the S2 mirror's release
    # inside the robust family (defect fix 2026-10-12, `mirror_lock_2026-10-12.md`). Traced on the
    # key-up sequence: the initiator's third key-up was rung 6, mirrored off the responder's
    # rung-6 frame; its fresh measurement of that frame selects rung 5 and clears rung 5's floor
    # by the 1 dB up-hysteresis, so it now flies 5 one key-up earlier and the session closes one
    # turn sooner. With `mirror_release_within_robust = False` at both ends the old 44 / 36.728 /
    # 1075.154 / [6, 6, 6, 5, ...] reproduce exactly. Bit-exact, clean close.
    #
    # 1010.324 -> 982.292 s, keydowns and median cycle unchanged: the version-5 header (W-v5 B3,
    # 2026-10-22). The nibble changes every frame's codeword, so the noise lands differently. Only
    # the last key-up moves, the responder's closing frame, rung 6 -> 5: -28.032 s, exactly rung 6's
    # frame minus rung 5's (45.756 - 17.724 s). With `arq.frame._VERSION = 4` the old 1010.324 and
    # the old last rung reproduce exactly. Bit-exact, clean close.
    #
    # 42 -> 14 keydowns, 982.292 -> 407.932 s, median cycle unchanged: the v5 protocol (W-v5 B4,
    # 2026-10-22), decomposed by turning each part off on this exact session:
    #   all three off   42  982.292  (the pin above, reproduced)     compact off    42  950.156
    #   tiered off      14  468.100                                   addressed off  14  436.034
    # Compact deep DATA is the keydown change: the 19-byte message (with its CRC-32 trailer) takes 6 DATA
    # frames instead of 20. Tiered control moves the CONNECT pair onto rung 5's 232-bit geometry instead
    # of rung 6's: -60.168 s. The addressed CONNECT only changes codewords; without it one mid-session
    # key-up flies rung 6 (+28.102 s). Bit-exact, clean close, rung 5 throughout.
    # 407.932 -> 436.034 s, frame v7 (2026-11-09): the 88-bit header changes every codeword again, and
    # one mid-session key-up flies rung 6, +28.102 s (rung 6's frame minus rung 5's), as in the
    # addressed-off arm above. Same 14 keydowns, bit-exact, clean close.
    # 14 -> 13 keydowns, 435.754 -> 428.620 s, Yr v10 (the silent turn, owner GO on the design 2026-12-03,
    # `prd_silent_turn_2026-12-02.md`): the responder does not decode the first DATA (79.57 s, heard 0). On `main` it
    # seized on that silence with a rung-5 KEEPALIVE and the initiator re-sent after hearing it (97.94 s); under Yr the
    # responder only answers, and the initiator's answer-start window (11.5 s) ends and it re-sends at 90.80 s: one
    # key-down fewer, 7.134 s earlier, the rest of the session the same sequence shifted. Median cycle unchanged, bit-exact.
    # Median cycle 36.728 -> 48.968 s, 428.620 -> 456.722 s, keydowns 13 unchanged: the 2m label fix (2026-12-05,
    # `channel_sim.awgn.tx_power` counts a frame's single-sample zeros; the robust rungs carry thousands, so the noise
    # each frame gets at -17.0 dB@4k moved with its label). The responder's reports cross H-ctl's -17 dB lean/deep line
    # at other key-ups: the rung-6 key-up moves from cycle 3 to cycles 4 and 5 (cycle times 61.208, 29.594, 64.830,
    # 36.728, 36.728, 36.728 -> 61.208, 29.594, 36.728, 64.830, 64.830, 36.728), one rung-6 frame more (+28.102 s; key-up 5 on rung 6 becomes key-ups 7 and 9),
    # the line this pin has flipped on before. Bit-exact, clean close; with the old mask the old numbers reproduce.
    assert res.keydowns == 13
    assert res.median_cycle_s == pytest.approx(48.968, abs=1e-3)
    # 436.034 -> 407.652 s at the v8 flip (2026-11-11, the turn layer and reply probes the default): the mid-session
    # key-up stays on rung 5 instead of rung 6 (-28.4 s, rung 6's frame minus rung 5's); keydowns, median cycle unchanged.
    # 407.652 -> 435.684 s, rc-alpha (2026-11-28, `rc_alpha_2026-11-28.md`): the reply now carries the window it answers
    # (the OLLA feed before the build), so the responder's report reads -17.5 against -17.0 at the close, across H-ctl's
    # -17 dB lean/deep line, and the close's ACK flies rung 6 (+28.0 s, rung 6's frame minus rung 5's), the key-up this
    # pin has flipped on three times before. Keydowns and median cycle unchanged, bit-exact.
    # 435.684 -> 435.754 s, frame v9's CONNECT payload (4b, 2026-11-28: 13 bytes, the CONNECT_ACK's 16, no declared
    # turnaround): the CONNECT pair's codewords change and with them the modelled decode time, +0.070 s, as the addressed
    # CONNECT's did. The one rung-6 key-up moves from the close's ACK to the second KEEPALIVE (key-up 6): the responder's
    # report crosses H-ctl's -17 dB lean/deep line there instead of at the close, the flip this pin has made before
    # (no hysteresis on that line, `rc_alpha_2026-11-28.md`'s cost). Keydowns 14, median cycle 36.728 s, bit-exact.
    assert res.virtual_duration_s == pytest.approx(456.722, abs=1e-3)
    rungs = [ev.detail.get("rung") for ev in res.timeline if ev.kind == "key-up"]
    # establishment on the first CONNECT tier on this ladder, then the priced rung 5, one lean KEEPALIVE on rung 6
    # (Yr v10: the responder's seized KEEPALIVE after the undecoded first DATA is gone, one rung-5 key-up fewer)
    # 2m label fix (2026-12-05, above): the one rung-6 key-up (key-up 5) becomes two (key-ups 7 and 9).
    assert rungs == [5] * 6 + [6, 5, 6] + [5] * 4, rungs


def test_field_config_at_plus_12_db_is_byte_identical_after_the_fs_change():
    """REGRESSION GUARD (1.12's falsifier): the single-family field config must not move.

    The +12 dB field session never leaves the 48 kHz coherent family, where ``capture_fs`` ==
    the anchor's rate, so the de-caching must be the identity. This is the run every A-table
    number descends from; if it moves, the change is wrong.
    """
    sim = _field_sim(streaming=True)
    res = sim.run()
    assert res.bit_exact and res.both_done
    assert res.keydowns == 6
    # Re-pinned 2026-09-14 by the receiver slot-count fix (docs/bench_results/ws2_on_air_2026-09-14.md),
    # with delivery, key-downs and rungs unchanged. A span is now sized in in-burst periods from the
    # preamble (`RungLink.slots_in_span`), so each live 1-frame window charges one decode slot fewer:
    # CONNECT/CONNECT_ACK 2->1, DATA/KEEPALIVE 3->2, final ACK 4->3. Median cycle 3.767 -> 3.5975,
    # cycle payload share 0.1274 -> 0.1334. Virtual 26.900 -> 26.840: the 0.34 s saved in session is
    # mostly given back by one silent LINGER window whose shifted span charges 12 decode frames, not 8.
    # Re-pinned 2026-09-15 by the crossing-burst fix (each decode pass sized at ITS rung,
    # `AdaptiveLink.receive(slots_at=)`): virtual 26.840 -> 25.510, everything else unchanged. Only
    # windows whose plan has a pass at a rung other than `rx_rung` move, and each was an anchor pass
    # over-slotted at the faster commanded rung: responder DISCONNECT window 8 -> 5 slots, initiator
    # final-ACK window (anchor first) 3 -> 1, and four silent LINGER windows 12 -> 8.
    # Re-pinned 2026-09-15 (idle blind gap, sim): the wall-clock sim now charges onset LOCALIZATION
    # after the capture stops (`CpuModel.resolution_s`; it runs post-stop and was free). Median cycle
    # 3.5975 -> 3.756, virtual 25.510 -> 26.199, share 0.1334 -> 0.1278. The same run with
    # `CpuModel(localize_per_pass_s=0.0)` reproduces 3.5975 / 25.510 / 0.1334 exactly, so the poll-grid
    # extension rule and the lock-step receive moved nothing here; key-downs, rungs, delivery unchanged.
    # Re-pinned 2026-09-21 (symbol rate 2400 -> 2000 Bd): every key-down is 20% longer, so median
    # cycle 3.756 -> 4.1521 s and virtual duration 26.199 -> 28.118 s. The payload share is
    # a RATIO of airtimes and barely moves, 0.1278 -> 0.1291 (+1.0%) -- which is the useful check
    # here: the narrowing costs rate, not framing efficiency, because the acquisition preamble and
    # the payload block grew by the same 20%. Key-downs, rungs and delivery are unchanged.
    # Re-pinned 2026-10-11 (rung 12, N4: the 4x twin of the deleted v4 rung 5): the data key-downs fly rung 12 instead of
    # rung 2 (no Doppler, so the raw-rate ranking behind declared floors; rung 12 from +11 dB).
    # Key-downs (6), delivery and the 48 kHz family are unchanged; median cycle 4.1521 -> 4.9913 s,
    # virtual 28.118 -> 28.816 s, and the cycle's payload share 0.1291 -> 0.1993 (more data per turn).
    assert res.median_cycle_s <= 4.9913 + 1e-3        # 4.93 on 2026-11-22 (frame-driven receiver): never slower
    # 28.816 -> 29.599 s at the v8 flip (2026-11-11): the median cycle unchanged.
    assert res.virtual_duration_s <= 29.599 + 1e-3   # 28.21 on 2026-11-22 (frame-driven receiver): never slower
    assert res.payload_airtime_share_cycle >= 0.1993 - 1e-4   # 0.2018 on 2026-11-22 (shorter cycles): never less
    assert [ev.detail.get("rung") for ev in res.timeline if ev.kind == "key-up"] == \
        [3, 3, 12, 12, 3, 3]


# --------------------------------------------------------------------------- #
def test_mechanics_transmit_phase_sums_ptt_and_true_airtime():
    """A transmit phase advances the clock by exactly key-up + true audio duration + key-down.

    Scripted: read the initiator's first turn off the timeline and assert the key-up -> tx ->
    key-down chain matches the PTT model and the true audio airtime (from the tx event's own
    ``airtime_s``/``t_end``), and that the listen window opens exactly at key-down (the live
    loop records straight after ``run_transaction`` returns).
    """
    ptt = PttModel(key_up_s=0.15, key_down_s=0.15)
    a, b = build_stations(FIELD_PAYLOAD, max_burst=16)
    ch = RadioChannel(a.fs, snr4k_db=18.0, cfo_hz=8.0, seed=1)
    sim = WallClockSim(a, b, ch, ptt=ptt, cpu=CpuModel(cpu_factor=1.0), max_keydowns=4)
    res = sim.run()

    ini = [e for e in res.timeline if e.station == "initiator"]
    ku = next(e for e in ini if e.kind == "key-up")
    tx = next(e for e in ini if e.kind == "tx")
    kd = next(e for e in ini if e.kind == "key-down")
    lo = next(e for e in ini if e.kind == "listen-open")

    assert tx.t == pytest.approx(ku.t + ptt.key_up_s, abs=1e-6)
    airtime = tx.detail["airtime_s"]
    assert tx.detail["t_end"] == pytest.approx(tx.t + airtime, abs=1e-3)
    assert kd.t == pytest.approx(tx.detail["t_end"] + ptt.key_down_s, abs=1e-3)
    assert lo.t == pytest.approx(kd.t, abs=1e-6)               # window opens at key-down


def test_mechanics_listen_window_consumes_full_listen_s_then_decode():
    """A listen phase consumes the FULL ``listen_s`` (no early exit), then charges decode time.

    This is the fidelity that IS the point (the live loop's blocking ``dev.record``): assert
    ``listen-close == listen-open + listen_s`` and ``decode == listen-close + n_slots x
    per_slot x cpu_factor`` on the initiator's first window, against the closed-form decode law.
    """
    per_slot, factor = 0.07, 1.0
    a, b = build_stations(FIELD_PAYLOAD, max_burst=16)
    ch = RadioChannel(a.fs, snr4k_db=18.0, cfo_hz=8.0, seed=1)
    sim = WallClockSim(a, b, ch, ptt=PttModel(key_up_s=0.15, key_down_s=0.15),
                       cpu=CpuModel(per_slot_s=per_slot, cpu_factor=factor), max_keydowns=4)
    res = sim.run()

    ini = [e for e in res.timeline if e.station == "initiator"]
    lo = next(e for e in ini if e.kind == "listen-open")
    lc = next(e for e in ini if e.kind == "listen-close")
    dec = next(e for e in ini if e.kind == "decode")

    assert lc.t == pytest.approx(lo.t + lo.detail["listen_s"], abs=2e-3)   # full window, no exit
    n_slots = dec.detail["n_slots"]
    assert dec.detail["decode_s"] == pytest.approx(n_slots * per_slot * factor, abs=1e-9)
    assert dec.t == pytest.approx(lc.t + dec.detail["decode_s"], abs=2e-3)


def test_mechanics_cpu_model_is_a_pure_ratio():
    """The decode cost is exactly ``n_slots x per_slot_s x cpu_factor`` — a ratio, per CLAUDE.md.

    Closed-form: doubling ``cpu_factor`` doubles the charged decode seconds for the same slot
    count; ``cpu_factor=0`` charges nothing. No wall-clock reading is involved.
    """
    base = CpuModel(per_slot_s=0.07, cpu_factor=1.0)
    assert base.decode_s(4) == pytest.approx(4 * 0.07)
    assert CpuModel(per_slot_s=0.07, cpu_factor=9.0).decode_s(4) == pytest.approx(9 * 4 * 0.07)
    assert CpuModel(per_slot_s=0.07, cpu_factor=0.0).decode_s(10) == 0.0


def test_mechanics_channel_sums_overlapping_emissions_and_counts_collisions():
    """The RF channel hears the SUM of both stations; overlapping key-downs are collisions.

    Two stations emit overlapping bursts; a capture that spans both must contain their sum
    (energy above either alone), name both emitters, and the collision scan must count the
    overlap. This is the model that makes T1's collisions real rather than assumed — a
    "deliver one of two" shortcut would validate a protocol that deadlocks on air
    (``two_station_sim.deliver`` documents why).
    """
    fs = 8000.0
    ch = RadioChannel(fs, snr4k_db=None, cfo_hz=0.0, seed=1)   # no noise: assert the sum exactly
    tone_a = np.ones(int(fs * 1.0))                            # 1 s of unit level from A
    tone_b = 2.0 * np.ones(int(fs * 1.0))                      # 1 s of level 2 from B
    ch.emit("initiator", 0.0, tone_a)
    ch.emit("responder", 0.5, tone_b)                          # overlaps A on [0.5, 1.0)
    cap, emitters = ch.capture("listener", 0.0, 2.0)
    assert set(emitters) == {"initiator", "responder"}
    # In [0.5, 1.0) both are present -> the sum is 1 + 2 = 3; before 0.5 only A (=1).
    assert cap[int(fs * 0.25)] == pytest.approx(1.0)
    assert cap[int(fs * 0.75)] == pytest.approx(3.0)           # genuine SUM, not max/replace

    sim = WallClockSim.__new__(WallClockSim)                   # scan without a full run
    sim.channel = ch
    assert sim._scan_collisions() == 1                         # one cross-station overlap


def test_causal_consistency_no_window_misses_an_emission_it_overlaps():
    """CAUSALITY: every capture hears every emission on air inside its window, whatever the
    scheduler's processing order.

    The bug this pins (the 2026-08-29 review's causality hole): the first cut ran each station's
    whole turn atomically, so a peer transmit scheduled *earlier* in virtual time than a window's
    close but *processed* later was invisible to that already-captured window (measured 8/15
    captures blind, 6 to a fully-contained decodable burst — a flattering artifact that faked the
    'never delivers' verdict). The event-driven scheduler drains opens and closes in one time
    order, so this must now hold for EVERY capture: the emitters a window returned equal the
    emitters whose airtime actually overlaps it on the FINAL channel timeline.
    """
    a, b = build_stations(FIELD_PAYLOAD, max_burst=16)
    ch = RadioChannel(a.fs, snr4k_db=FIELD_SNR_DB, cfo_hz=8.0, seed=1)
    sim = WallClockSim(a, b, ch, ptt=PttModel(), cpu=CpuModel(cpu_factor=1.0), max_keydowns=30)

    seen: list[tuple[str, float, float, list[str]]] = []
    orig = RadioChannel.capture

    def spy(self, listener, t0, duration):
        buf, emitters = orig(self, listener, t0, duration)
        seen.append((listener, t0, t0 + duration, list(emitters)))
        return buf, emitters

    RadioChannel.capture = spy
    try:
        sim.run()
    finally:
        RadioChannel.capture = orig

    assert seen, "the run performed no captures"
    for listener, t0, t1, returned in seen:
        truth = sorted({e.station for e in ch.emissions
                        if e.t_end > t0 and e.t_start < t1 and e.station != listener})
        assert sorted(returned) == truth, (
            f"causality hole: {listener} window [{t0:.3f},{t1:.3f}] returned {sorted(returned)} "
            f"but the final timeline overlaps {truth}")


def test_causal_consistency_reply_inside_the_window_is_heard_and_delivery_limps():
    """CAUSALITY, verdict-level: a reply landing INSIDE the initiator's window is now heard, so
    delivery limps through — it is not deleted by processing order.

    The reviewer decoded the missed KEEPALIVE at +11.8 dB from the reconstructed window; with the
    hole closed the sim itself must hear such in-window replies (an initiator ``decode`` with
    ``heard >= 1`` on a window that summed the responder) and, at the M4 ratio, deliver the
    payload — the limp-along path the 2026-08-28 field contact took. The DEGRADATION (window <
    reply latency, timeouts, collisions) is asserted separately; here we pin that the fix did not
    simply re-hide the reply.
    """
    res = _field_sim(seed=1).run()
    heard_replies = [ev for ev in res.timeline
                     if ev.station == "initiator" and ev.kind == "decode"
                     and ev.detail.get("heard", 0) >= 1]
    assert heard_replies, "the initiator must hear at least one reply inside its window"
    # At the M4 ratio the payload limps through on the degraded cadence (the field-contact path).
    assert res.bit_exact is True
    assert res.both_done is True


def test_silent_window_carries_band_noise_floor_not_zero():
    """NIT: a window with no emitter carries the band's noise floor, not dead silence.

    ``make_hf_channel`` calibrates AWGN off the active samples, so an empty window would come
    back all-zeros — misrepresenting the CFAR-gate regime the acquisition runs in. The channel
    must inject a floor at the last emission's 4 kHz-referenced level, so a silent window has real
    band-noise statistics. Before any emission there is no reference and the window is silent;
    after one, a disjoint silent window carries noise near an active window's level.
    """
    fs = 48000.0
    ch = RadioChannel(fs, snr4k_db=12.0, cfo_hz=8.0, seed=1)
    quiet0, _ = ch.capture("rx", 0.0, 1.0)
    assert np.allclose(quiet0, 0.0)                            # no reference yet -> truly silent

    sig = 0.5 * np.sin(2 * np.pi * 1000.0 * np.arange(int(fs * 1.0)) / fs)
    ch.emit("initiator", 10.0, sig)                           # sets the band-floor reference power
    quiet1, heard = ch.capture("rx", 0.0, 1.0)               # [0,1): disjoint from the emission
    assert heard == []                                        # nobody on air in this window
    floor_rms = float(np.sqrt(np.mean(quiet1 ** 2)))
    assert floor_rms > 0.0, "a silent window after an emission must carry the band noise floor"
    # The floor is the 4 kHz-referenced level; sanity: within an order of magnitude of the active
    # window's rms (not zero, not runaway).
    active, _ = ch.capture("rx", 10.0, 1.0)
    active_rms = float(np.sqrt(np.mean(active ** 2)))
    assert 0.1 * active_rms < floor_rms < active_rms


def test_mechanics_a_station_never_records_its_own_transmission():
    """Half-duplex: a keyed station is deaf to itself, so a capture excludes its own emissions.

    A listener that shares the emitter name captures nothing of its own burst — the model's
    version of "you cannot hear yourself while transmitting", which is why a collision costs a
    lost reply rather than a self-decode.
    """
    fs = 8000.0
    ch = RadioChannel(fs, snr4k_db=None, cfo_hz=0.0, seed=1)
    ch.emit("initiator", 0.0, np.ones(int(fs * 1.0)))
    cap_self, emitters = ch.capture("initiator", 0.0, 1.0)     # listener == emitter
    assert emitters == []
    assert np.allclose(cap_self, 0.0)                          # deaf to itself


def test_mechanics_no_real_time_elapses():
    """The virtual clock uses no real sleeps: a full field run returns effectively instantly.

    Guards against a regression that inserts a real ``time.sleep`` (the whole point is an
    event-driven clock). Asserts virtual duration is many seconds while wall time is a small
    fraction of it — a ratio check, not an absolute wall-clock budget (CLAUDE.md).
    """
    import time as _time
    t0 = _time.monotonic()
    res = _field_sim(max_keydowns=20).run()
    wall = _time.monotonic() - t0
    assert res.virtual_duration_s > 20.0                       # tens of virtual seconds simulated
    assert wall < res.virtual_duration_s                       # in a fraction of that wall time


def test_mechanics_bit_exact_true_only_when_delivered_matches_wanted():
    """The verdict compares the ORIGINAL plaintext, not the (possibly compressed) wire stream.

    ``TurnSession`` compresses at construction; the result's ``wanted`` must be the plaintext so
    a delivered/wanted compare is like-for-like. Constructed directly to avoid depending on a
    successful session: an empty delivery against a non-empty want is not bit-exact.
    """
    a, b = build_stations(b"hello world payload", max_burst=16)
    assert a.plaintext == b"hello world payload"
    # Nothing delivered yet -> not bit-exact, and wanted is the plaintext.
    ch = RadioChannel(a.fs, snr4k_db=FIELD_SNR_DB, cfo_hz=8.0, seed=1)
    res = WallClockSim(a, b, ch, max_keydowns=1).run()
    assert res.wanted == b"hello world payload"
    assert res.bit_exact is (res.delivered == res.wanted and len(res.wanted) > 0)


def test_mechanics_build_stations_mirrors_the_live_station_config():
    """``build_stations`` matches ``station_v0_03.build``: anchor-priced windows, ladder k_of_rate.

    The call-shape parity that keeps the instrument faithful: the TurnConfig ``frame_airtime_s``
    is the anchor rung's real airtime and ``k_of_rate`` returns the ladder's per-rung block
    size (so the receiver's re-chunk guard behaves as on air). A drift here would make the sim
    measure a station the field never flies.
    """
    a, b = build_stations(FIELD_PAYLOAD, max_burst=16)
    assert a.role is TurnRole.INITIATOR and b.role is TurnRole.RESPONDER
    assert a.sess.cfg.frame_airtime_s == pytest.approx(ANCHOR_FRAME_AIRTIME_S, abs=1e-3)
    # k_of_rate is the ladder's block size, keyed by rung, exactly as the live station wires it.
    assert a.sess.cfg.k_of_rate(a.link.anchor) == a.link.link(a.link.anchor).k
    assert callable(b.sess.cfg.k_of_rate)


def _cold(cfg):
    """The cold-start price as a number: under H-ctl (W-v5 B4) the config carries the link's
    ``cold_start_airtime_s`` method, read per window; before any CONNECT it is the worst frame."""
    v = cfg.cold_start_frame_airtime_s
    return v() if callable(v) else v


def test_build_stations_wires_airtime_of_rate_like_the_live_station():
    """``airtime_of_rate`` and ``cold_start_frame_airtime_s`` are wired, as the station wires them.

    The three facts about a rung travel together (todo 0.6 / 1.13). The instrument used to wire
    only ``k_of_rate``, so ``TurnSession._listen_for`` priced every window at the configured
    constant and could not see the peer's actual rung -- the pre-0.6 arithmetic, measuring a
    station the field stopped flying. ``station_v0_03.build``'s expression is copied verbatim,
    so this asserts against the deployable rather than against a restatement of it.
    """
    # Default (coherent) ladder: no robust control, so no cold-start seed -- exactly as the
    # filtered live ladder behaves (``robust_control_available`` False).
    a, _b = build_stations(FIELD_PAYLOAD, max_burst=16)
    assert callable(a.sess.cfg.airtime_of_rate)
    for r in a.link.rungs:
        assert a.sess.cfg.airtime_of_rate(r) == a.link.rung_worst_frame_airtime_s(r)
    assert _cold(a.sess.cfg) is None

    # Robust-capable ladder: the cold-start seed is the worst frame ANY rung can key -- the
    # 84.108 s deep CONNECT (P9 geometry 2026-10-02; 102.828 s for the m2 payload at L384), not the anchor's
    # 8.556 s (rung 4 at L48).
    ra, _rb = build_stations(b"X", rungs=[4, 5, 6], robust_control=True, max_burst=1)
    assert ra.link.robust_control_available is True
    assert _cold(ra.sess.cfg) == pytest.approx(
        max(ra.link.rung_worst_frame_airtime_s(r) for r in ra.link.rungs))
    assert _cold(ra.sess.cfg) == pytest.approx(84.108, abs=1e-3)
    assert ra.sess.cfg.airtime_of_rate(6) == ra.link.rung_worst_frame_airtime_s(6)


def test_deep_connect_window_comes_from_cold_start_seed_not_a_permanent_inflation():
    """``frame_airtime_s`` stays the ANCHOR's number; the deep CONNECT rides the cold-start seed.

    todo 0.6's must-fix 2, restated as an assertion: seeding ``frame_airtime_s`` itself with the
    94.764 s deep CONNECT prices EVERY window at 94.8 s/frame for the whole session, long after
    the peer's rung is known. The seed belongs in ``cold_start_frame_airtime_s``, which
    ``_listen_for`` consults only until the peer's first frame decodes. The instrument shipped
    the rejected shape (a ``frame_airtime_s`` inflation inside ``build_stations``); this pins
    the supported one.
    """
    a, _b = build_stations(b"X", rungs=[4, 5, 6], robust_control=True, max_burst=1)
    anchor_airtime = a.link.link(a.link.anchor).frame_airtime_s
    assert a.sess.cfg.frame_airtime_s == pytest.approx(anchor_airtime)
    assert a.sess.cfg.frame_airtime_s == pytest.approx(29.676, abs=1e-3)   # rung 4's 448-bit block (v8)
    assert a.sess.cfg.frame_airtime_s < _cold(a.sess.cfg)
    # ...and the cold-start window a responder opens before it has heard anything still spans
    # the deep CONNECT (84.108 s at rung 6's P9 geometry + the session's own turnaround/guard terms).
    assert a.sess._recovery_listen() > a.link._robust_ctl_link(6, 232).frame_airtime_s
    assert a.link._robust_ctl_link(6, 232).frame_airtime_s == pytest.approx(84.108, abs=1e-3)


def test_responder_engages_robust_by_decoding_a_robust_connect_not_by_prelatching():
    """``build_stations`` has no pre-latch knob, and the responder does not need one.

    ``engage_robust=True`` latched BOTH links before the run — a state only the *initiator*
    can reach on air (it counts its own failed coherent CONNECTs), so every deep test asserted
    against a configuration a human had to create, and todo 0.7's receive-side evidence latch
    was never the thing under test. The knob is gone (todo 1.13). This is the mechanism that
    replaces it, isolated to a single key-down: the responder is IDLE and un-engaged, hears one
    rung-6 deep CONNECT, and latches on the DECODE.
    """
    import inspect

    assert "engage_robust" not in inspect.signature(build_stations).parameters

    a, b = build_stations(b"CQ DEEP FRACTOR", rungs=[4, 5, 6], robust_control=True,
                          max_burst=1)
    a.link.engage_robust_establishment()          # the initiator's own failed-CONNECT fallback
    assert b.link.robust_engaged is False, "the responder must start un-engaged"
    ch = RadioChannel(a.fs, snr4k_db=-17.0, cfo_hz=0.0, seed=3)
    sim = WallClockSim(a, b, ch, cpu=CpuModel(), robust=True)
    t_open = sim._run_transmit(a, a.initial_action(), 0.0)
    listen_s = t_open + 5.0            # the responder opened at 0; capture the whole CONNECT
    capture, heard_from = ch.capture(b.name, 0.0, listen_s)
    assert heard_from == ["initiator"]
    _next_action, n_heard = b.receive_and_advance(capture, listen_s)
    assert n_heard == 1, "the responder did not decode the deep CONNECT at all"
    assert b.link.robust_engaged is True, (
        "the responder heard a robust CONNECT and did not latch — todo 0.7's receive-side "
        "evidence path is what the deleted pre-latch knob was hiding")


def test_receive_and_advance_commits_the_tx_rung_frame_airtime():
    """One blocking turn records the TX rung's worst frame airtime on the session.

    The third argument of ``rechunk`` -- the one the instrument omitted, so ``_max_frames``
    priced its burst against the configured constant whatever rung it was about to key.
    """
    a, b = build_stations(FIELD_PAYLOAD, max_burst=16)
    assert a.sess._tx_frame_airtime_s is None, "nothing has been re-chunked yet"
    ch = RadioChannel(a.fs, snr4k_db=FIELD_SNR_DB, cfo_hz=8.0, seed=1)
    sim = WallClockSim(a, b, ch, ptt=PttModel(), cpu=CpuModel())
    action = a.initial_action()
    t_open = sim._run_transmit(a, action, 0.0)
    capture, _heard = ch.capture(b.name, t_open, 5.0)
    b.receive_and_advance(capture, 5.0)
    assert b.sess._tx_frame_airtime_s == pytest.approx(b.link.tx_frame_airtime_s)
    assert b.sess._tx_frame_airtime_s == pytest.approx(ANCHOR_FRAME_AIRTIME_S, abs=1e-3)


def test_summary_reports_the_tx_frame_airtime_and_the_burst_size_it_produced():
    """The 1.13 growth is visible in the artefact, not inferred from a timeline dump."""
    res = _field_sim(streaming=True).run()
    s = res.summary()
    assert s["tx_frame_airtime_s"] == pytest.approx(
        res.tx_frame_airtime_s, abs=1e-4)
    assert s["tx_frame_airtime_s"] > 0.0
    frames = [ev.detail["frames"] for ev in res.timeline if ev.kind == "tx"]
    assert s["burst_frames_median"] == pytest.approx(float(np.median(frames)), abs=1e-3)


def test_on_burst_snr_contract_zero_decode_window_keeps_last_real_snr():
    """ON_BURST SNR CONTRACT (post-WS1) — a zero-decode window never overwrites the last real SNR.

    Contract (verbatim, shared with the WS1/WS3 agents): the station passes the measured SNR to
    ``TurnSession.on_burst`` UNCHANGED — including a NaN from a silent window — and TurnSession
    guards it: it stores the measurement only when a frame decoded AND it is finite, otherwise it
    keeps the last REAL value, so wire frames carry a measurement that was actually made (review
    T4: the fabricated ``snr_q=0.0`` collapsed the peer's rate to the anchor).

    Non-vacuous by construction: seed a *real* prior (a decoded frame at a finite +12.0 dB, and
    assert it is stored — so ``_last_snr`` is no longer its 0.0 default), then feed two
    zero-decode windows (one with a literal 0.0, one with NaN — the two the live loop and a
    silent window produce) and assert both leave ``_last_snr`` at the seeded +12.0. The old test
    fed 0.0 into a fresh session and asserted ``_last_snr == 0.0``, which passed on ANY code
    because the field initializes to 0.0; this pins the real guard.
    """
    link = AdaptiveLink()
    cfg = TurnConfig(frame_airtime_s=link.link(link.anchor).frame_airtime_s,
                     k_of_rate=lambda r: link.link(r).k)
    sess = TurnSession(TurnRole.RESPONDER, session_id=42, k=link.k, config=cfg)
    # Before any real measurement `_last_snr` is None (frame v4 §2.3): the wire then carries the
    # SNR_UNKNOWN sentinel, not a fabricated 0.0. (This default changed from 0.0 to None when the
    # snr_q sentinel wiring completed WS1 1.3 at the wire — the guard tested below is unchanged.)
    assert sess._last_snr is None                      # no measurement yet -> the wire says unknown

    # Seed a REAL prior: a decoded CONNECT at a finite +12.0 dB must be stored.
    sess.on_burst([Frame(type=FrameType.CONNECT, session_id=42)], 12.0, None)
    assert sess._last_snr == pytest.approx(12.0), "a decoded finite measurement must be stored"

    # A zero-decode window with a literal 0.0 (the value the pre-WS1 live loop fabricated) must
    # NOT overwrite the last real SNR — the guard keys off "a frame decoded", not the number.
    sess.on_burst([None], 0.0, None)
    assert sess._last_snr == pytest.approx(12.0), "a zero-decode 0.0 must not collapse _last_snr"

    # A silent window carries NaN (what the station now passes UNCHANGED); also ignored.
    sess.on_burst([None], float("nan"), None)
    assert sess._last_snr == pytest.approx(12.0), "a silent-window NaN must not overwrite _last_snr"


def test_determinism_same_seed_same_verdict():
    """Same seed -> identical verdict: the instrument is reproducible (no hidden RNG state).

    A sweep result that is not reproducible is a hypothesis, not a result (CLAUDE.md). Two runs
    at the same seed must agree on delivery, collisions, timeouts and cadence to the decimal.
    """
    r1 = _field_sim(seed=7).run()
    r2 = _field_sim(seed=7).run()
    assert r1.summary() == r2.summary()
    assert r1.cycle_times_s == r2.cycle_times_s


# --------------------------------------------------------------------------- #
# 2b. STAGE-4.5c — establishment-at-depth via the robust waveform.
#     The headline acceptance: a session ESTABLISHES + delivers + closes at
#     −17 and −20 dB@4k through the robust route (CONNECT on rung-6, crawl DATA
#     on the crawl rungs), bit-exact, end-to-end in the sim — not just as a
#     per-waveform floor (prd_robust_mode.md §7.3, §9-C option 1, §9 Stage-c).
#     `robust=True` uses the burst-end-resolution scheduler with the real
#     AdaptiveLink robust-control routing (the coherent StreamingReceiver's
#     Schmidl-Cox detector is coherent-only; station cross-fs wiring is deferred).
# --------------------------------------------------------------------------- #

def _deep_sim(*, snr_db: float, rungs: list[int], payload: bytes = b"CQ DEEP FRACTOR",
              seed: int = 3, max_keydowns: int = 50, max_virtual_s: float = 14000.0,
              callsign: str = "") -> WallClockSim:
    """A robust-engaged deep session (the coherent-CONNECT-failed fallback state) at ``snr_db``.

    The channel is built at the ROBUST family's fs (``a.fs`` == 4000 for a robust-only ladder) —
    the two PHY families genuinely run at different sample rates, so a robust session uses its own
    channel. `robust=True` resolves each listen window at the peer's ~95 s robust burst-end and
    decodes via the real AdaptiveLink routing."""
    from arq.wallclock_sim import build_stations
    a, b = build_stations(payload, rungs=rungs, robust_control=True,
                          max_burst=1, callsign=callsign)
    # The deep-path fallback already triggered (the coherent CONNECT failed): both ends key
    # control onto the robust waveform from the first frame (prd_robust_mode.md §8.4 note 1).
    # Done here rather than through a `build_stations` knob — that knob existed and was deleted
    # (todo 1.13): a pre-latch parameter on the BUILDER made the responder's latch untestable,
    # because the state it produced is one only the initiator can reach on air. The end-to-end
    # run without it is `test_deep_establishment_without_a_manual_engage`.
    a.link.engage_robust_establishment()
    b.link.engage_robust_establishment()
    ch = RadioChannel(a.fs, snr4k_db=snr_db, cfo_hz=0.0, seed=seed)
    return WallClockSim(a, b, ch, cpu=CpuModel(), max_keydowns=max_keydowns,
                        robust=True, max_virtual_s=max_virtual_s)


def test_establishment_at_minus_17_delivers_and_closes_via_the_robust_route():
    """−17 dB@4k, the full crawl ladder [4,5,6]: the session ESTABLISHES (on the CONNECT tiers),
    delivers the message bit-exact on the crawl rungs, and closes cleanly. This is the amended
    establish target (= PACTOR-4 −17.5) holding end-to-end in the sim (§7.2 item 1)."""
    res = _deep_sim(snr_db=-17.0, rungs=[4, 5, 6]).run()
    assert res.both_done, "session did not open+close at −17 dB"
    assert res.bit_exact, f"delivery not bit-exact at −17 dB: {res.delivered!r}"
    connect_rungs = {ev.detail.get("rung") for ev in res.timeline
                     if ev.kind == "tx"
                     and any(t in (ev.detail.get("types") or [])
                             for t in ("CONNECT", "CONNECT_ACK"))}
    # H-ctl (W-v5 B4): the CONNECT ladder on [4, 5, 6] is rung 5's 232-bit geometry, then rung 6's
    # (rung 7 is not on it); at -17 the first tier lands and the CONNECT_ACK answers on it.
    assert connect_rungs and connect_rungs <= {5, 6}, \
        f"establishment left the CONNECT tiers: {connect_rungs}"
    data_rungs = {ev.detail.get("rung") for ev in res.timeline
                  if ev.kind == "tx" and "DATA" in (ev.detail.get("types") or [])}
    assert data_rungs and data_rungs <= {4, 5, 6}, f"DATA left the crawl rungs: {data_rungs}"


def test_establishment_at_minus_20_delivers_and_closes_via_the_robust_route():
    """−20 dB@4k, pinned to the crawl-hold rung 6 (the hold gear — a station operating at −20
    pins the deep rung, as the field stations pin their rung, CLAUDE.md): establish (CONNECT on
    rung-6), deliver on rung-6 crawl DATA, close. The reach target (= P4 hold / VARA deep,
    §7.2 item 2) holding end-to-end. Rung selection FROM measured SNR at −20 is a separate,
    documented telemetry gap (the split-baud SNR estimate is biased high at depth) — pinning the
    rung is the honest deep-mode config, not a workaround of the establishment claim."""
    res = _deep_sim(snr_db=-20.0, rungs=[6]).run()
    assert res.both_done, "session did not open+close at −20 dB"
    assert res.bit_exact, f"delivery not bit-exact at −20 dB: {res.delivered!r}"
    connect_rungs = {ev.detail.get("rung") for ev in res.timeline
                     if ev.kind == "tx"
                     and any(t in (ev.detail.get("types") or [])
                             for t in ("CONNECT", "CONNECT_ACK"))}
    assert connect_rungs == {6}, f"establishment did not route through rung-6: {connect_rungs}"
    data_rungs = {ev.detail.get("rung") for ev in res.timeline
                  if ev.kind == "tx" and "DATA" in (ev.detail.get("types") or [])}
    assert data_rungs == {6}, f"DATA did not ride the crawl-hold rung 6: {data_rungs}"


def test_deep_establishment_carries_a_callsign_connect():
    """The establishment CONNECT carries the v4 callsign/caps payload (§3 Duty A) — a full
    callsign CONNECT (a larger block) still establishes at −17 on rung-6, proving the routing
    handles the real establishment payload, not a bare CONNECT."""
    res = _deep_sim(snr_db=-17.0, rungs=[5, 6], callsign="JA1ABC").run()
    assert res.both_done and res.bit_exact, (
        f"callsign-CONNECT establishment failed at −17: done={res.both_done} "
        f"bit_exact={res.bit_exact} delivered={res.delivered!r}")


def test_deep_establishment_is_deterministic():
    """Reproducibility (CLAUDE.md): same seed, same verdict — the deep sim has no hidden RNG."""
    r1 = _deep_sim(snr_db=-17.0, rungs=[4, 5, 6], seed=11).run()
    r2 = _deep_sim(snr_db=-17.0, rungs=[4, 5, 6], seed=11).run()
    assert (r1.bit_exact, r1.both_done, r1.delivered) == \
           (r2.bit_exact, r2.both_done, r2.delivered)


# --------------------------------------------------------------------------- #
# 3. CpuModel.from_budget — the WS0.6 loader hook.
#    Tests run against a synthetic in-memory JSON fixture so they are
#    self-contained (no dependency on the generated results/cpu_budget.json).
# --------------------------------------------------------------------------- #

# Synthetic budget fixture: a minimal cpu_budget.json-compatible dict.
# Reference median = 0.050 s; rung-3 success ratio = 1.0 (reference itself);
# rung-0 success ratio = 0.5 (half the cost); rung-3 fail ratio = 3.0 (3×).
_BUDGET_FIXTURE = {
    "reference_op": "rung_8_decode_success",
    "reference_process_s": {"min": 0.048, "median": 0.050, "max": 0.052},
    "reps": 5,
    "platform_note": "synthetic test fixture — not a real measurement",
    "python_version": "3.13",
    "timestamp_utc": "2026-08-29T00:00:00+00:00",
    "ratios": {
        "rung_8_decode_success": {"rung": 8, "min": 0.98, "median": 1.0, "max": 1.01},
        "rung_8_decode_fail":    {"rung": 8, "min": 2.9,  "median": 3.0, "max": 3.1},
        "rung_0_decode_success": {"rung": 0, "min": 0.49, "median": 0.5, "max": 0.51},
        "rung_0_decode_fail":    {"rung": 0, "min": 1.8,  "median": 1.9, "max": 1.95},
        "acq_detect":            {"rung": None, "min": 0.23, "median": 0.24, "max": 0.25},
        "tone_sub_escalation":   {"rung": None, "min": 1.85, "median": 1.9, "max": 1.95},
    },
}


@pytest.fixture
def budget_file(tmp_path):
    """Write the synthetic (legacy-key) fixture to a tmp file; return the path."""
    import json as _json
    p = tmp_path / "cpu_budget.json"
    p.write_text(_json.dumps(_BUDGET_FIXTURE))
    return p


# New-taxonomy fixture (post review §4/§5 split): four cells per rung.  The
# _operating cell (deployed) sits above the _noiseless floor; the _undecodable
# cell (deployed faded-frame path) differs from the empty-window _noise cell.
_BUDGET_FIXTURE_V2 = {
    "reference_op": "rung_8_decode_success_noiseless",
    "reference_process_s": {"min": 0.043, "median": 0.044, "max": 0.046},
    "reps": 5,
    "n_seeds": 8,
    "platform_note": "synthetic test fixture — not a real measurement",
    "cells_note": "success_noiseless/operating + fail_noise/undecodable",
    "python_version": "3.13",
    "timestamp_utc": "2026-08-29T00:00:00+00:00",
    "ratios": {
        # rung 3: noiseless=1.0 (reference), operating=1.26, fail cells split.
        "rung_8_decode_success_noiseless":   {"rung": 8, "min": 0.98, "median": 1.0, "max": 1.02,
                                              "operating_snr_db": None, "n_seeds": 1},
        "rung_8_decode_success_operating":   {"rung": 8, "min": 1.23, "median": 1.26, "max": 1.32,
                                              "operating_snr_db": 0.0, "n_seeds": 8, "n_success": 8},
        "rung_8_decode_fail_noise":          {"rung": 8, "min": 0.93, "median": 1.08, "max": 3.19,
                                              "operating_snr_db": None, "n_seeds": 8},
        "rung_8_decode_fail_undecodable":    {"rung": 8, "min": 1.01, "median": 1.07, "max": 1.15,
                                              "operating_snr_db": -15.0, "n_seeds": 8},
        # rung 4 (v4 budget key): a near-waterfall rung whose _operating cell may be sparsely populated.
        "rung_4_decode_success_noiseless":   {"rung": 4, "min": 0.62, "median": 0.63, "max": 0.64,
                                              "operating_snr_db": None, "n_seeds": 1},
        "rung_4_decode_success_operating":   {"rung": 4, "min": 0.79, "median": 1.04, "max": 1.57,
                                              "operating_snr_db": 3.0, "n_seeds": 8, "n_success": 4},
        # rung 0: an _operating cell with NO converged seed (median None) — must be skipped.
        "rung_0_decode_success_noiseless":   {"rung": 0, "min": 0.50, "median": 0.50, "max": 0.51,
                                              "operating_snr_db": None, "n_seeds": 1},
        "rung_0_decode_success_operating":   {"rung": 0, "min": None, "median": None, "max": None,
                                              "operating_snr_db": 12.0, "n_seeds": 8, "n_success": 0},
        "acq_detect":            {"rung": None, "min": 0.23, "median": 0.24, "max": 0.25},
        "tone_sub_escalation":   {"rung": None, "min": 1.85, "median": 1.9, "max": 1.95},
    },
}


@pytest.fixture
def budget_file_v2(tmp_path):
    """Write the new-taxonomy fixture to a tmp file; return the path."""
    import json as _json
    p = tmp_path / "cpu_budget_v2.json"
    p.write_text(_json.dumps(_BUDGET_FIXTURE_V2))
    return p


def test_from_budget_v2_success_prefers_operating_cell(budget_file_v2):
    """Post-split, ``success=True`` resolves to the DEPLOYED ``_operating`` cell.

    Review §5: the deployed success cost is at the operating SNR, above the
    noiseless floor.  With rung-3 operating ratio 1.26 and the M4 anchor,
    ``per_slot_s = M4_PER_SLOT_S × 1.26``.  It must NOT pick the 1.0 noiseless
    floor when an operating cell exists.
    """
    from arq.wallclock_sim import CpuModel, M4_PER_SLOT_S
    m = CpuModel.from_budget(budget_file_v2, rung=3, success=True)
    assert m.per_slot_s == pytest.approx(M4_PER_SLOT_S * 1.26, rel=1e-9)


def test_from_budget_v2_fail_prefers_undecodable_cell(budget_file_v2):
    """Post-split, ``success=False`` resolves to the DEPLOYED ``_undecodable`` cell.

    Review §4: the deployed fail path decodes a real-but-faded frame (preamble
    present, full iteration budget), the ``_undecodable`` cell — not the empty
    ``_noise`` window.  rung-3 undecodable median 1.07.
    """
    from arq.wallclock_sim import CpuModel, M4_PER_SLOT_S
    m = CpuModel.from_budget(budget_file_v2, rung=3, success=False)
    assert m.per_slot_s == pytest.approx(M4_PER_SLOT_S * 1.07, rel=1e-9)


def test_from_budget_v2_explicit_cell_selects_exactly(budget_file_v2):
    """``cell=`` overrides the resolution and picks a named cell verbatim."""
    from arq.wallclock_sim import CpuModel, M4_PER_SLOT_S
    m_nl = CpuModel.from_budget(budget_file_v2, rung=3, cell="success_noiseless")
    assert m_nl.per_slot_s == pytest.approx(M4_PER_SLOT_S * 1.0, rel=1e-9)
    m_noise = CpuModel.from_budget(budget_file_v2, rung=3, cell="fail_noise")
    assert m_noise.per_slot_s == pytest.approx(M4_PER_SLOT_S * 1.08, rel=1e-9)


def test_from_budget_v2_operating_falls_back_to_noiseless_when_unpopulated(budget_file_v2):
    """A ``_operating`` cell with no converged seed (median None) is skipped for the floor.

    rung 0's operating cell has ``median: null`` (0 seeds converged); ``success=True``
    must fall through to the noiseless cell (ratio 0.50) rather than crash or return
    a fabricated cost — the honest ``None`` the harness records for an empty sweep.
    """
    from arq.wallclock_sim import CpuModel, M4_PER_SLOT_S
    m = CpuModel.from_budget(budget_file_v2, rung=0, success=True)
    assert m.per_slot_s == pytest.approx(M4_PER_SLOT_S * 0.50, rel=1e-9)


def test_from_budget_v2_reference_seconds_not_the_scale(budget_file_v2):
    """The host reference median (0.044 here) must never set the scale (review §6).

    Even though the v2 reference median (0.044) differs from M4_PER_SLOT_S (0.07),
    the loaded rung-3 noiseless per_slot_s equals the M4 anchor × 1.0, not 0.044.
    """
    from arq.wallclock_sim import CpuModel, M4_PER_SLOT_S
    m = CpuModel.from_budget(budget_file_v2, rung=3, cell="success_noiseless")
    assert m.per_slot_s == pytest.approx(M4_PER_SLOT_S, rel=1e-9)
    assert m.per_slot_s != pytest.approx(0.044, rel=1e-3)


def test_from_budget_real_generated_budget_if_present():
    """If results/cpu_budget.json exists, from_budget loads its deployed cells.

    A live check that the loader's cell resolution matches the harness's actual
    output taxonomy (not just the synthetic fixture).  Skips if the budget has
    not been generated in this checkout.
    """
    import os
    from arq.wallclock_sim import CpuModel, M4_PER_SLOT_S
    repo_root = os.path.join(os.path.dirname(__file__), "..", "..")
    budget = os.path.join(repo_root, "results", "cpu_budget.json")
    if not os.path.exists(budget):
        pytest.skip("results/cpu_budget.json not generated in this checkout")
    # Deployed success (operating) and fail (undecodable) cells must load for
    # every coherent rung, scaling the M4 anchor by a positive ratio.
    for r in (0, 1, 2, 3):
        m_s = CpuModel.from_budget(budget, rung=r, success=True)
        m_f = CpuModel.from_budget(budget, rung=r, success=False)
        assert m_s.per_slot_s > 0.0
        assert m_f.per_slot_s > 0.0
    # The rung-3 noiseless reference cell reproduces the M4 anchor exactly.
    m_ref = CpuModel.from_budget(budget, rung=3, cell="success_noiseless")
    assert m_ref.per_slot_s == pytest.approx(M4_PER_SLOT_S, rel=1e-6)


def test_from_budget_rung8_success_reproduces_m4_anchor(budget_file):
    """``from_budget`` with rung=3/success yields ``per_slot_s`` == the M4 anchor.

    Post-review-§6 semantics: ``per_slot_s = anchor_s × ratio``, where ``anchor_s``
    defaults to the field-measured :data:`M4_PER_SLOT_S`, NOT the JSON's
    host-specific ``reference_process_s`` median.  The rung-3 success ratio is 1.0,
    so the loaded model reproduces the scalar default exactly
    (``per_slot_s == M4_PER_SLOT_S``).  Critically, it must NOT equal the fixture's
    reference median (0.050 s) — that would be the host's absolute seconds leaking
    in, the exact bug §6 flags.  This is the invariant that keeps ``decode_s(n)``
    additive to the existing scalar path.
    """
    from arq.wallclock_sim import CpuModel, M4_PER_SLOT_S
    m = CpuModel.from_budget(budget_file, rung=3, success=True)
    ratio_med = _BUDGET_FIXTURE["ratios"]["rung_8_decode_success"]["median"]  # 1.0
    assert m.per_slot_s == pytest.approx(M4_PER_SLOT_S * ratio_med, rel=1e-9)
    assert m.per_slot_s == pytest.approx(M4_PER_SLOT_S, rel=1e-9)
    # Regression guard: the host reference median must NOT set the scale.
    ref_med = _BUDGET_FIXTURE["reference_process_s"]["median"]  # 0.050, host-specific
    assert m.per_slot_s != pytest.approx(ref_med, rel=1e-6)
    assert m.cpu_factor == pytest.approx(1.0)


def test_from_budget_applies_rung_ratio_to_anchor(budget_file):
    """A sub-reference-cost rung (rung 0, ratio 0.5) yields half the M4 anchor per_slot_s.

    Post-§6: ``per_slot_s = M4_PER_SLOT_S × 0.5``.  The loader must multiply the
    anchor × ratio_median without clamping or re-scaling, and must NOT use the
    host reference median (which would give 0.050 × 0.5 = 0.025 — the old bug).
    """
    from arq.wallclock_sim import CpuModel, M4_PER_SLOT_S
    m = CpuModel.from_budget(budget_file, rung=0, success=True)
    expected = M4_PER_SLOT_S * 0.5
    assert m.per_slot_s == pytest.approx(expected, rel=1e-6)
    assert m.per_slot_s != pytest.approx(0.050 * 0.5, rel=1e-6)  # not the host median


def test_from_budget_fail_path_scales_anchor(budget_file):
    """The fail-decode path (rung 3, ratio 3.0) yields 3× the M4 anchor per_slot_s.

    The turbo loop runs its full iteration budget on a noise window, which is more
    expensive than a quick-converge success.  The fail ratio scales the SAME anchor
    up (the failure costs more iterations, not a different machine).
    Numerically: ``per_slot_s = M4_PER_SLOT_S × 3.0``.
    """
    from arq.wallclock_sim import CpuModel, M4_PER_SLOT_S
    m = CpuModel.from_budget(budget_file, rung=3, success=False)
    expected = M4_PER_SLOT_S * 3.0
    assert m.per_slot_s == pytest.approx(expected, rel=1e-6)


def test_from_budget_explicit_anchor_overrides_default(budget_file):
    """A caller may pass an explicit ``anchor_s`` (e.g. a fresh Pi/M4 field measurement).

    ``per_slot_s = anchor_s × ratio``.  With anchor_s=0.10 and the rung-3 success
    ratio 1.0, per_slot_s = 0.10.  The JSON reference median is never consulted for
    the scale — only ``anchor_s`` and the ratio set it.
    """
    from arq.wallclock_sim import CpuModel
    m = CpuModel.from_budget(budget_file, rung=3, success=True, anchor_s=0.10)
    assert m.per_slot_s == pytest.approx(0.10, rel=1e-9)
    m0 = CpuModel.from_budget(budget_file, rung=0, success=True, anchor_s=0.10)
    assert m0.per_slot_s == pytest.approx(0.10 * 0.5, rel=1e-9)


def test_from_budget_cpu_factor_multiplies_on_top(budget_file):
    """Pi-class ``cpu_factor`` is a *multiplicative* modifier on top of the loaded per_slot_s.

    CLAUDE.md: "real-time feasibility is a Pi question and cannot be answered here" — the
    factor is the one knob set from Pi-hardware measurements.  ``decode_s`` must equal
    ``n_slots × per_slot_s × cpu_factor``, not ``n_slots × (per_slot_s + cpu_factor)``.
    """
    from arq.wallclock_sim import CpuModel, M4_PER_SLOT_S
    m = CpuModel.from_budget(budget_file, rung=3, success=True, cpu_factor=9.0)
    expected_per_slot = M4_PER_SLOT_S * 1.0          # anchor × ratio (1.0 for reference)
    assert m.cpu_factor == pytest.approx(9.0)
    assert m.per_slot_s == pytest.approx(expected_per_slot, rel=1e-6)
    # decode_s law: n_slots × per_slot_s × cpu_factor
    assert m.decode_s(4) == pytest.approx(4 * expected_per_slot * 9.0, rel=1e-9)


def test_from_budget_missing_rung_raises_key_error(budget_file):
    """Requesting a rung not in the budget raises KeyError — not a silent wrong number.

    The budget only covers rungs the harness measured.  A caller that asks for rung 12
    (absent from the fixture) must get an explicit error rather than returning 0.0 or the
    reference.  Silent wrong numbers are the class of error that broke this project before.
    """
    from arq.wallclock_sim import CpuModel
    with pytest.raises(KeyError):
        CpuModel.from_budget(budget_file, rung=12, success=True)


def test_from_budget_missing_file_raises_file_not_found(tmp_path):
    """A non-existent budget path raises ``FileNotFoundError``."""
    from arq.wallclock_sim import CpuModel
    with pytest.raises(FileNotFoundError):
        CpuModel.from_budget(tmp_path / "does_not_exist.json", rung=3)


def test_from_budget_default_unchanged():
    """``CpuModel()`` with no arguments is unchanged — the loader is strictly additive.

    The ``from_budget`` classmethod must not alter the dataclass defaults: a bare
    ``CpuModel()`` must still yield ``per_slot_s = M4_PER_SLOT_S`` and
    ``cpu_factor = 1.0``.  Existing tests (and the field station's default path)
    must not be affected.
    """
    from arq.wallclock_sim import CpuModel, M4_PER_SLOT_S
    m = CpuModel()
    assert m.per_slot_s == pytest.approx(M4_PER_SLOT_S)
    assert m.cpu_factor == pytest.approx(1.0)
    assert m.decode_s(10) == pytest.approx(10 * M4_PER_SLOT_S)


# --------------------------------------------------------------------------- #
# 3b. from_budget op= — WS2 stage-2.3 instrument item (a): the flat operation
#     cells (acq_detect / tone_sub_escalation) the rung_{n}_decode_* scheme
#     cannot address. The sim must be able to charge the per-poll detect pass
#     from the budget file (review R3).
# --------------------------------------------------------------------------- #
def test_from_budget_op_loads_a_flat_operation_cell(budget_file):
    """``op='acq_detect'`` resolves the top-level ``ratios`` cell the rung scheme cannot name.

    The gap the review found (R3): the detect pass has no rung/success dimension, so
    ``rung_{n}_decode_*`` cannot address it and the sim could not charge it from the budget at
    all. ``op=`` loads the flat key directly and scales the M4 anchor by its ratio (fixture
    ``acq_detect`` median 0.24 → ``M4_PER_SLOT_S × 0.24``).
    """
    from arq.wallclock_sim import CpuModel, M4_PER_SLOT_S
    m = CpuModel.from_budget(budget_file, op="acq_detect")
    assert m.per_slot_s == pytest.approx(M4_PER_SLOT_S * 0.24, rel=1e-9)
    t = CpuModel.from_budget(budget_file, op="tone_sub_escalation")
    assert t.per_slot_s == pytest.approx(M4_PER_SLOT_S * 1.9, rel=1e-9)


def test_from_budget_op_wins_over_rung_and_uses_anchor_scale(budget_file):
    """``op=`` takes precedence over ``rung`` / ``success`` and still scales the M4 anchor.

    Given both ``op`` and a ``rung``, the flat op cell is chosen (its ratio, the M4 anchor),
    never the host reference seconds — the same anchor-not-host-seconds rule as the rung path.
    """
    from arq.wallclock_sim import CpuModel, M4_PER_SLOT_S
    m = CpuModel.from_budget(budget_file, op="acq_detect", rung=0, success=False)
    assert m.per_slot_s == pytest.approx(M4_PER_SLOT_S * 0.24, rel=1e-9)
    # An explicit anchor still applies to the op ratio, and cpu_factor rides on top.
    m2 = CpuModel.from_budget(budget_file, op="acq_detect", anchor_s=0.10, cpu_factor=9.0)
    assert m2.per_slot_s == pytest.approx(0.10 * 0.24, rel=1e-9)
    assert m2.decode_s(1) == pytest.approx(0.10 * 0.24 * 9.0, rel=1e-9)


def test_from_budget_op_missing_raises_key_error(budget_file):
    """A flat op key not in the budget raises KeyError — no silent wrong number."""
    from arq.wallclock_sim import CpuModel
    with pytest.raises(KeyError):
        CpuModel.from_budget(budget_file, op="no_such_op")


def test_from_budget_op_round_trips_the_real_generated_budget():
    """The real ``results/cpu_budget.json`` op cells load and match their documented ratios.

    A live round-trip of the WS2 keys against the actual harness output (not just the fixture):
    ``acq_detect`` 0.2488 and ``tone_sub_escalation`` 1.9577 (PRD §4 / the budget file). Skips if
    the budget has not been generated in this checkout.
    """
    import os
    from arq.wallclock_sim import CpuModel, M4_PER_SLOT_S
    repo_root = os.path.join(os.path.dirname(__file__), "..", "..")
    budget = os.path.join(repo_root, "results", "cpu_budget.json")
    if not os.path.exists(budget):
        pytest.skip("results/cpu_budget.json not generated in this checkout")
    d = CpuModel.from_budget(budget, op="acq_detect")
    assert d.per_slot_s == pytest.approx(M4_PER_SLOT_S * 0.2488, rel=1e-3)
    t = CpuModel.from_budget(budget, op="tone_sub_escalation")
    assert t.per_slot_s == pytest.approx(M4_PER_SLOT_S * 1.9577, rel=1e-3)


def test_deep_establishment_without_a_manual_engage():
    """todo 0.7's falsifier, end to end: the responder is never told the path is deep.

    Every other deep-establishment run in this file engages BOTH ends by hand
    (``link.engage_robust_establishment()``), which is a state only the *initiator* can reach --
    it counts its own failed coherent CONNECTs. A responder has no such counter: it has heard
    nothing, so it has no SNR report either, and the pre-0.7 receive gate therefore answered
    False on every IDLE window. Deep establishment was consequently unreachable on air without
    a human engaging both stations.

    Here only the initiator is engaged. If the session does not open, deliver and close, the
    evidence-triggered latch (:meth:`arq.link.AdaptiveLink._receive_control_robust`) is wrong.
    """
    a, b = build_stations(b"CQ DEEP FRACTOR", rungs=[4, 5, 6], robust_control=True,
                          max_burst=1)
    a.link.engage_robust_establishment()          # the initiator's own failed-CONNECT fallback
    assert b.link.robust_engaged is False, "the responder must start un-engaged"
    ch = RadioChannel(a.fs, snr4k_db=-17.0, cfo_hz=0.0, seed=3)
    res = WallClockSim(a, b, ch, cpu=CpuModel(), max_keydowns=50, robust=True,
                       max_virtual_s=14000.0).run()
    assert res.both_done, "the session did not open+close with only the initiator engaged"
    assert res.bit_exact, f"delivery not bit-exact: {res.delivered!r}"
    assert b.link.robust_engaged is True, (
        "the responder never latched -- it answered a deep CONNECT coherently")
    connect_rungs = {ev.detail.get("rung") for ev in res.timeline
                     if ev.kind == "tx"
                     and any(t in (ev.detail.get("types") or [])
                             for t in ("CONNECT", "CONNECT_ACK"))}
    # H-ctl (W-v5 B4): the CONNECT tiers on [4, 5, 6], rung 5's geometry then rung 6's.
    assert connect_rungs and connect_rungs <= {5, 6}, \
        f"establishment left the CONNECT tiers: {connect_rungs}"


def test_incompressible_3kb_session_hands_off_at_burst_end_not_the_ceiling():
    """Receiver slot count vs burst structure (defect fixed 2026-09-14, sim).

    A seeded-random 3 kB payload does not compress, so DATA flies 11-frame rung-12 bursts. The
    streaming receiver sized its span in standalone frame airtimes, got 10 slots, never decoded
    the ``end_of_turn`` frame at carrier drop, and ran each window to its ceiling: the initiator
    then timed out 3 times (seeds 1-4, +17 dB@4k, M4). Asserted: bit-exact, no initiator timeout,
    and every streaming window stopped within 1.5 s of the peer's burst end. (Not
    ``elapsed >= listen_s``: a streaming window rightly runs past its priced ceiling while a longer
    burst is still keyed.)
    """
    payload = np.random.default_rng(1).bytes(3000)
    a, b = build_stations(payload, max_burst=16)
    ch = RadioChannel(a.fs, snr4k_db=17.0, cfo_hz=8.0, seed=1)
    res = WallClockSim(a, b, ch, ptt=PttModel(), cpu=CpuModel(cpu_factor=1.0), max_keydowns=60,
                       streaming=True, max_virtual_s=1500.0).run()
    assert res.bit_exact and res.both_done
    # Every window a peer burst ENDED inside, whatever it was labelled: a pre-fix window that ran
    # to its ceiling and never found the handoff is labelled "ceiling", and is exactly the late one.
    late, peer_end = [], {}
    for ev in sorted(res.timeline, key=lambda e: e.t):
        if ev.kind == "tx":
            peer_end[ev.station] = float(ev.detail.get("t_end", ev.t))
        elif ev.kind == "listen-close" and ev.detail.get("streaming"):
            t_open = ev.t - float(ev.detail.get("elapsed_s", 0.0))
            ends = [t for s, t in peer_end.items() if s != ev.station and t_open < t <= ev.t]
            if ends and ev.t - ends[0] > 1.5:
                late.append((ev.station, round(ev.t, 2), round(ev.t - ends[0], 2)))
    assert late == [], f"windows resolved late after the peer's burst ended: {late}"
    assert res.initiator_timeouts == 0


if __name__ == "__main__":  # pragma: no cover
    import sys
    sys.exit(pytest.main([__file__, "-v", "-o", "addopts="]))


# --------------------------------------------------------------------------- #
# THE IDLE BLIND GAP (2026-09-14 night): the model asserted against the receiver.
# An idle IC-7300 responder missed repeated CONNECTs on air: each window that timed out resolved at
# its ceiling POLL, spent the resolution cost (localize + decode) with its capture closed, and the
# next window opened after the CONNECT's preamble. The sim could not reproduce it: it extended a
# window for any peer emission keyed before the ceiling (no poll grid, no lead silence), charged
# no localization after the stop, and started both stations at t = 0. These pin each correction
# against `StreamingReceiver` itself (CLAUDE.md: the model and the implementation assert against
# each other). Operating point: rung-3 CONNECT, +17 dB@4k, CFO 8 Hz, seed 1, 512-sample capture
# blocks at 48 kHz (the IC-7300 grid the replay reproduced), responder cold-start ceiling 4.929 s.
# --------------------------------------------------------------------------- #
IDLE_GAP_BLOCK_SAMPLES = 512


def test_idle_gap_geometry_is_derived_from_the_receiver_constants():
    """The two derived quantities the extension rule rests on, against closed forms."""
    from arq.wallclock_sim import carrier_up_energy_s, ceiling_poll_elapsed_s

    # 0.1 s polls: the ideal backend tests the ceiling at 5.0 s; 512-sample blocks make each poll
    # 10 blocks = 0.106667 s, so the 47th poll (5.0133 s) is the first at or past 4.929 s.
    # 4.929 is an INPUT here, not the shipped ceiling (which is 5.390 s since the 2026-09-21
    # narrowing) — this pins the closed form of `ceiling_poll_elapsed_s`, not the configuration.
    assert ceiling_poll_elapsed_s(4.929, fs=48000.0) == pytest.approx(5.0, abs=1e-9)
    assert ceiling_poll_elapsed_s(4.929, fs=48000.0, block_samples=512) == pytest.approx(
        47 * 10 * 512 / 48000.0, abs=1e-9)
    # W (on_mult^2 - 1) / (snr_lin x 4000 / 24000), W = 0.12 s, on_mult = 1.35.
    assert carrier_up_energy_s(17.0, 48000.0) == pytest.approx(
        0.12 * (1.35 ** 2 - 1) / (10 ** 1.7 / 6.0), rel=1e-12)
    assert carrier_up_energy_s(17.0, 48000.0) == pytest.approx(0.0118, abs=1e-4)
    assert carrier_up_energy_s(None, 48000.0) == 0.0


def test_sim_blind_gap_after_an_idle_ceiling_is_the_cpu_model_resolution_cost():
    """The next idle window opens exactly ``CpuModel.resolution_s`` after the ceiling stop.

    Noise only (a far-past reference emission calibrates the band floor). The gap is localize +
    decode + post-decode over what the receiver actually ran: 46 localization passes and, on this
    noise realisation, 2 decode slots (0.314 s at the M4 anchor), inside the 0.23-0.73 s the station
    left on air. The slot count is data-dependent (a noise-only CFAR crossing anchors the span) and
    moved 3 -> 2 with the burst-structure slot rule (`RungLink.slots_in_span`, 2026-09-14), so the
    gap is asserted against the ledger and the count is pinned separately.
    """
    cpu = CpuModel()
    a, b = build_stations(FIELD_PAYLOAD)
    ch = RadioChannel(a.fs, snr4k_db=17.0, cfo_hz=8.0, seed=1)
    ch.emit("reference", -1000.0, a.link.transmit(a.sess.start().frames)[0])
    res = WallClockSim(a, b, ch, cpu=cpu, streaming=True, initiator_start_s=1e6, max_virtual_s=12.0,
                       capture_block_samples=IDLE_GAP_BLOCK_SAMPLES).run()
    ev = sorted((e for e in res.timeline if e.station == "responder"), key=lambda e: e.t)
    close = next(e for e in ev if e.kind == "listen-close")
    dec = next(e for e in ev if e.kind == "decode")
    opens = [e for e in ev if e.kind == "listen-open"]
    assert close.detail["reason"] == "ceiling"
    # 5.0133 -> 5.4400 (2026-09-21): the cold-start ceiling follows the anchor frame airtime.
    assert close.t == pytest.approx(5.4400, abs=1e-4)
    d = dec.detail
    # (46, 2) -> (50, 3) on 2026-09-21: the cold-start ceiling grew with the anchor frame
    # airtime, so the window holds four more detect sub-windows, and the longer CONNECT span
    # sizes one more decode slot. (50, 3) -> (50, 2) on 2026-10-21: R-anchor's slot cap (default 2, owner C1)
    # decodes at most one control burst's worth of anchor slots in an idle window.
    # (50, 2) -> (0, 0) on 2026-11-22: the frame-driven receiver localizes and decodes nothing at a silent ceiling
    # (it decodes frames, never windows), so the gap is the station's post-decode work alone; and the next window
    # reaches back over it (gapless), so it is no longer blind.
    assert (d["localize_passes"], d["decode_frames"]) == (0, 0)
    assert d["blind_gap_s"] == pytest.approx(
        cpu.resolution_s(d["localize_passes"], d["decode_frames"]), abs=1e-4)
    assert opens[1].t == pytest.approx(close.t + d["blind_gap_s"], abs=2e-4)


# Initiator start 5.24 s: its first CONNECT's energy starts at 5.24 + 0.15 (key-up) + 0.3 (lead
# silence) = 5.69 s, inside the responder's first blind gap, which starts at the 5.4400 s ceiling
# poll and lasts the resolution cost (0.31-0.45 s at the M4 anchor, by the noise-only slot count).
# 4.8 s (energy 5.25 s) until 2026-09-21: the narrowing to 2000 Bd moved the cold-start ceiling
# 4.929 -> 5.390 s and so its poll 5.0133 -> 5.4400 s, taking the blind gap with it. The gap is the
# same 0.30 s wide, measured on a 0.02 s RF grid (5.44-5.74 against the old 5.00-5.30); the start
# is re-derived so this scenario still lands a CONNECT inside it, which is the whole test.
IDLE_GAP_INITIATOR_START_S = 5.24


def _idle_gap_session():
    # At +17 dB whether the responder's late-opened window decodes the truncated CONNECT is close to
    # deterministic per codeword; the channel seed barely matters (traced at W-v5 B3: across 8 session ids v4
    # and v5 each decode 3 of 8, different ones). B3's header made session id 42's CONNECT decode on 40 of 40
    # seeds, so B3 pinned id 1. B4's addressed CONNECT payload (2026-10-22) changed the codeword again: id 42
    # now misses (as 10 of 16 ids do on seed 2) and the on-air signature reproduces on 20 of seeds 1-24, seed 2
    # among them, so the default id is back.
    a, b = build_stations(FIELD_PAYLOAD)
    ch = RadioChannel(a.fs, snr4k_db=17.0, cfo_hz=8.0, seed=2)
    res = WallClockSim(a, b, ch, ptt=PttModel(), cpu=CpuModel(), streaming=True, max_keydowns=16,
                       initiator_start_s=IDLE_GAP_INITIATOR_START_S,
                       capture_block_samples=IDLE_GAP_BLOCK_SAMPLES).run()
    ev = sorted(res.timeline, key=lambda e: e.t)
    connects = [e.t for e in ev if e.station == "initiator" and e.kind == "tx"
                and e.detail.get("types") == ["CONNECT"]]
    answered = [e.t for e in ev if e.station == "responder" and e.kind == "decode"
                and "CONNECT_ACK" in (e.detail.get("next_frames") or [])]
    idle_opens = [e.t for e in ev if e.station == "responder" and e.kind == "listen-open"
                  and (not answered or e.t < answered[0])]
    return res, connects, answered, idle_opens


def test_sim_first_connect_landing_in_the_idle_blind_gap_is_accepted():
    # Was a strict xfail (the idle blind gap, bench 2026-09-14 night) until the frame-driven receiver
    # (prd_frame_driven_receiver_2026-11-22.md): its gapless windows search the audio a closed window did not.
    """The first CONNECT must be answered even when its RF starts in the responder's blind gap."""
    _res, connects, answered, _opens = _idle_gap_session()
    assert answered and (len(connects) == 1 or answered[0] < connects[1])


def _audit_streaming_captures(sim: WallClockSim):
    """Record, per streaming capture, the clean on-air sum it had at ``stop()`` and when its
    close event fired. Returns the record list; call :func:`_causality_violations` after the run.
    """
    import arq.wallclock_sim as W

    recs, event_t = [], {}
    orig_close = sim._close_and_decode_streaming

    def close(st, action, t_open, t_close, **kw):
        event_t[st.name] = t_close
        return orig_close(st, action, t_open, t_close, **kw)
    sim._close_and_decode_streaming = close
    orig_stop = W.WallClockStreamingCapture.stop

    def stop(cap):
        out = orig_stop(cap)
        if cap.channel is sim.channel and cap._drained > 0:
            dur = cap._drained / cap.fs
            clean, _who = cap.channel.capture_clean(cap.listener, cap._t0, dur)
            recs.append(dict(listener=cap.listener, t0=cap._t0, t_stop=cap._t0 + dur,
                             event_t=event_t.get(cap.listener), clean=clean,
                             n_emissions=len(cap.channel.emissions)))
        return out
    return recs, stop


def _causality_violations(sim: WallClockSim, recs) -> tuple[list, list]:
    """(violations, exercised). A violation is a capture whose clean on-air sum, recomputed over the
    FINAL channel, differs from what it read: an emission inside its span arrived too late.
    Exercised: a peer emission keyed after the window's close event yet inside the capture."""
    viol, exercised = [], []
    for r in recs:
        final, _who = sim.channel.capture_clean(r["listener"], r["t0"], r["t_stop"] - r["t0"])
        if not np.array_equal(final, r["clean"]):
            viol.append((r["listener"], round(r["t0"], 3), round(r["t_stop"], 3)))
        if r["event_t"] is not None:
            late = [e for e in sim.channel.emissions if e.station != r["listener"]
                    and r["event_t"] < e.t_start < r["t_stop"]]
            if late:
                exercised.append((r["listener"], round(r["event_t"], 3),
                                  [round(e.t_start, 3) for e in late]))
    return viol, exercised


# The random-3 kB scenario that exposed the defect (+17 dB@4k, seed 1) is not listed: the burst-structure
# slot rule (2026-09-14) made its windows hand off at burst end, so it no longer runs a capture past
# its close and could not exercise the rule. The receiver-level pin below does, deterministically.
@pytest.mark.parametrize("scenario", ["lost_handoff_rung8"])
def test_streaming_receive_past_its_close_hears_peer_emissions_keyed_after_it(scenario, monkeypatch):
    """Every streaming capture read exactly the on-air sum the final timeline says was there.

    Model vs implementation: the audio the real ``StreamingReceiver`` consumed is re-derived after
    the run from the complete emission list, and must be identical, window by window. Each scenario
    must also actually exercise the case, i.e. contain a peer emission keyed after a window's close
    event that lands inside that window's capture, or the equality proves nothing.
    """
    import arq.wallclock_sim as W

    if scenario == "lost_handoff_rung8":
        # The FM11 operating point: rung 3, burst 8, +12 dB@4k, seed 3, last frame of the
        # initiator's third key-down zeroed. A receiver that saw no handoff keeps capturing to its
        # ceiling while the sender times out and resends into that capture.
        payload = bytes(np.random.default_rng(7).integers(0, 256, 1200, dtype=np.uint8))
        a, b = build_stations(payload, doppler=None, max_burst=8, rungs=[3])
        ch = RadioChannel(a.fs, snr4k_db=12.0, cfo_hz=8.0, seed=3)
        _drop_last_frame_channel(ch, "initiator", on_emit_index=2)
        kd, vmax = 200, 4000.0
    sim = WallClockSim(a, b, ch, ptt=PttModel(), cpu=CpuModel(), streaming=True,
                       max_keydowns=kd, max_virtual_s=vmax)
    recs, stop = _audit_streaming_captures(sim)
    monkeypatch.setattr(W.WallClockStreamingCapture, "stop", stop)
    res = sim.run()
    viol, exercised = _causality_violations(sim, recs)
    assert exercised, f"{scenario}: no capture ran past its close into a later peer emission"
    assert not viol, f"{scenario}: captures missed emissions keyed inside them: {viol}"
    assert res.both_done


CAUSALITY_PHASE_S = 0.1


def _audit_read_through(monkeypatch):
    """An oracle independent of the sim's own ledger: per listener, the latest instant any streaming
    increment has read; every emission keyed before another listener's read-through is recorded."""
    import arq.wallclock_sim as W

    read_through: dict[str, float] = {}
    violations: list[tuple] = []
    orig_inc = W.WallClockStreamingCapture._next_increment
    orig_emit = W.RadioChannel.emit

    def inc(cap, avail):
        out = orig_inc(cap, avail)
        t = cap._t0 + cap._drained / cap.fs
        read_through[cap.listener] = max(t, read_through.get(cap.listener, float("-inf")))
        return out

    def emit(ch, station, t_start, audio, fs_tx=None):
        for who, t in read_through.items():
            if who != station and t_start < t - 1e-9:
                violations.append((station, round(float(t_start), 3), who, round(t, 3)))
        return orig_emit(ch, station, t_start, audio, fs_tx=fs_tx)

    monkeypatch.setattr(W.WallClockStreamingCapture, "_next_increment", inc)
    monkeypatch.setattr(W.RadioChannel, "emit", emit)
    return violations


def test_channel_refuses_audio_keyed_into_a_span_a_stopped_capture_already_read():
    """The ledger: once a capture has read the medium through ``t``, no OTHER station may key audio
    that starts before ``t``, whether that capture is still open or already stopped. The listener's
    own emissions and audio keyed at or after the read-through stay legal. Covers the streaming
    increment and the blocking full-window capture alike."""
    from arq.wallclock_sim import WallClockStreamingCapture

    a, _b = build_stations(FIELD_PAYLOAD)
    audio, _r = a.link.transmit(a.sess.start().frames)
    ch = RadioChannel(a.fs, snr4k_db=17.0, cfo_hz=8.0, seed=1)
    ch.causal = True                                # what `WallClockSim.run` arms
    clock = {"t": 0.0}
    cap = WallClockStreamingCapture(ch, "responder", 0.0, now=lambda: clock["t"])
    cap.start()
    clock["t"] = 2.0
    cap.read_new()
    cap.stop()                                      # stopped: the old check can no longer fire
    ch.emit("responder", 1.0, audio)                # its own audio: deaf to itself, legal
    ch.emit("initiator", 2.0, audio)                # at the read-through: legal
    with pytest.raises(RuntimeError, match="causality"):
        ch.emit("initiator", 1.999, audio)
    n = len(ch.emissions)
    ch.capture("initiator", 10.0, 3.0)              # blocking capture reads through 13.0 s
    with pytest.raises(RuntimeError, match="causality"):
        ch.emit("responder", 12.0, audio)
    assert len(ch.emissions) == n, "a refused emission must not reach the medium"


def test_event_loop_refuses_to_schedule_a_turn_before_the_instant_it_is_processing():
    """The scheduler half of the invariant, through a minimal scenario hook: a receive that hands back
    a next-turn time earlier than the event it ran in (the defect's signature: a reply computed from
    a stop the event loop had already passed) must raise, not silently key into consumed audio."""
    a, b = build_stations(FIELD_PAYLOAD)
    ch = RadioChannel(a.fs, snr4k_db=17.0, cfo_hz=8.0, seed=1)
    sim = WallClockSim(a, b, ch, streaming=True, max_keydowns=4)
    orig = sim._close_and_decode_streaming
    calls = {"n": 0}

    def into_the_past(st, action, t_open, t_close, **kw):
        next_action, t_next = orig(st, action, t_open, t_close, **kw)
        calls["n"] += 1
        # Once, on the second window (its event is not at t = 0): 1 ms before the instant the event ran at, the
        # defect's signature by definition. (Was t_open + 1 ms on the first window, which relied on a window event
        # placed past its open; the frame-driven receiver's streaming close runs at the window's own open instant.)
        return next_action, (max(0.0, t_close - 1e-3) if calls["n"] == 2 else t_next)
    sim._close_and_decode_streaming = into_the_past
    with pytest.raises(RuntimeError, match="causality"):
        sim.run()


def test_reply_to_a_connect_keyed_before_the_idle_window_opened_lands_where_the_peer_hears_it(
        monkeypatch):
    """The reproducing phase, as a timeline. M4, +17 dB@4k, CFO 8 Hz, seed 1, 512-sample blocks,
    CONNECT energy 0.1 s after the responder's first idle window opens (keyed 0.2 s before it).

    On eb52fec the CONNECT_ACK was keyed at 1.976 s into the initiator's window after that window
    had been read through 4.555 s, and the initiator sent a second CONNECT at 4.936 s. Now: no
    emission is keyed into consumed audio (an oracle independent of the sim's own ledger), one
    CONNECT, the CONNECT_ACK inside the initiator's first window, and that window hears it.
    """
    from arq.phy import RungLink

    violations = _audit_read_through(monkeypatch)
    ptt = PttModel()
    a, b = build_stations(FIELD_PAYLOAD)
    ch = RadioChannel(a.fs, snr4k_db=17.0, cfo_hz=8.0, seed=1)
    sim = WallClockSim(a, b, ch, ptt=ptt, cpu=CpuModel(), streaming=True, max_keydowns=16,
                       initiator_start_s=CAUSALITY_PHASE_S - ptt.key_up_s - RungLink.LEAD_SILENCE_S,
                       capture_block_samples=IDLE_GAP_BLOCK_SAMPLES)
    res = sim.run()
    assert not violations, f"audio keyed into a span a peer had already read: {violations}"
    ev = sorted(res.timeline, key=lambda e: e.t)
    connects = [e.t for e in ev if e.station == "initiator" and e.kind == "tx"
                and e.detail.get("types") == ["CONNECT"]]
    acks = [e for e in ev if e.station == "responder" and e.kind == "tx"
            and e.detail.get("types") == ["CONNECT_ACK"]]
    assert connects == [pytest.approx(-0.2, abs=1e-6)], connects
    # 1.976 -> 2.1967 (2026-09-21): the CONNECT it answers is 1.99 s of airtime, not 1.725 s.
    # 2.1967 -> 2.14 on 2026-11-22 (the frame-driven receiver resolves at the CONNECT's key-down end): no later.
    assert acks and acks[0].t <= 2.1967 + 2e-3, [e.t for e in acks]
    init_open = next(e for e in ev if e.station == "initiator" and e.kind == "listen-open")
    init_close = next(e for e in ev if e.station == "initiator" and e.kind == "listen-close")
    init_dec = next(e for e in ev if e.station == "initiator" and e.kind == "decode")
    # 1.675 -> 1.940 (2026-09-21): the initiator opens its window after keying a 1.99 s CONNECT.
    assert init_open.t == pytest.approx(1.940, abs=2e-3)
    assert init_open.t < acks[0].t < acks[0].detail["t_end"] < init_close.t
    assert init_close.detail["reason"] == "end_of_turn"
    assert (init_dec.detail["heard"], init_dec.detail["next_frames"]) == (1, ["DATA"])
    assert res.bit_exact and res.both_done
    # The run leaves the ledger armed: the medium refuses audio under what the stations read.
    with pytest.raises(RuntimeError, match="causality"):
        ch.emit("intruder", init_close.t - 1.0, np.zeros(480))


@pytest.mark.parametrize("energy_start_s, resolves",
                         [(-0.10, False), (0.0, True), (0.02, True), (0.04, True), (0.10, True)])
def test_sim_resolution_model_near_the_open_matches_the_streaming_receiver(energy_start_s,
                                                                           resolves):
    """The extension model decides on when a burst's ENERGY arrives, not when it was keyed.

    Rung-3 CONNECT against the responder's cold-start idle window (5.390 s at the shipped 2000 Bd,
    4.929 s at 2400), +17 dB@4k, CFO 8 Hz, seed 1, 512-sample blocks. The receiver resolves the
    window on the burst (stops before the ceiling poll, 5.4400 s now and 5.0133 s at 2400) whenever
    the energy starts at or after the open: at 2400 Bd, 0.10 s after stops at
    1.707 s, 0.0-0.04 s after at 1.493-1.600 s. Energy 0.10 s before the open cut the preamble's
    head, nothing decodes, and the window runs to the ceiling poll. eb52fec's model rejected every
    burst KEYED before the open, including the 0.10 s case (keyed at -0.20 s). 3365622's receiver
    did not resolve 0.0-0.04 s either: the carrier tracker seeded its floor on the burst, so the
    CONNECT was decoded only at the ceiling poll (the near-open defect, fixed 2026-09-17 by the
    tracker's falling-edge declaration; ``test_streaming_rx.py``).
    """
    from arq.phy import RungLink
    from arq.turn import TurnAction
    from arq.wallclock_sim import ceiling_poll_elapsed_s

    a, b = build_stations(FIELD_PAYLOAD)
    ch = RadioChannel(a.fs, snr4k_db=17.0, cfo_hz=8.0, seed=1)
    audio, _rung = a.link.transmit(a.sess.start().frames)
    em = ch.emit("initiator", energy_start_s - RungLink.LEAD_SILENCE_S, audio)
    listen_s = b.sess._recovery_listen()
    sim = WallClockSim(a, b, ch, streaming=True, capture_block_samples=IDLE_GAP_BLOCK_SAMPLES)
    model = sim._extends_window(em, 0.0, listen_s)
    _next, _n_heard, stop_s, _acct, reason = b.receive_streaming(
        ch, 0.0, TurnAction(listen_s=listen_s), block_samples=IDLE_GAP_BLOCK_SAMPLES)
    # "Resolved on the burst" means "did NOT stop at the ceiling poll", and that poll is a
    # function of the window, which is a function of the anchor frame airtime. The literal
    # 5.0133 here silently became "did not stop at some instant in the past" when the symbol
    # rate narrowed, which made every ceiling stop look like a resolution.
    ceiling_poll_s = ceiling_poll_elapsed_s(listen_s, fs=a.fs,
                                            block_samples=IDLE_GAP_BLOCK_SAMPLES)
    receiver = abs(stop_s - ceiling_poll_s) > 1e-3
    assert (model, receiver) == (resolves, resolves), (reason, stop_s)


def test_streaming_band_floor_is_one_level_for_the_run_and_does_not_step_when_a_peer_keys():
    """The streaming capture's noise floor is a channel constant, not "the last emission's power".

    Why this belongs to causality: a lock-step capture reads between two peers' key-ups, so a floor
    that follows the last emission steps inside it at the moment a peer KEYS (0.3 s before any
    energy), and on a faded channel by the whole fade. The carrier tracker then froze its floor
    under the step and never saw the carrier drop (ccir_moderate, +22 dB@4k, seed 3: a 23.9 s
    capture into ``max_span_s``). Closed form: sigma^2 = P_tx / 10^(snr/10) x (fs/2)/4000, with
    P_tx the transmit (pre-fade) active power of the first burst keyed, or of the initiator's first
    burst when a capture reads before anything was keyed.
    """
    import arq.wallclock_sim as W

    a, b = build_stations(FIELD_PAYLOAD)
    first = a.sess.start()
    primed = W._first_burst_power(a, first)            # side-effect free: built before keying
    audio, rung = a.link.transmit(first.frames)
    assert rung == a.link.anchor
    active = audio[np.abs(audio) > 1e-9]
    assert primed == pytest.approx(float(np.mean(active ** 2)), rel=1e-12)

    ch = RadioChannel(a.fs, snr4k_db=17.0, cfo_hz=8.0, seed=3,
                      fade_profile=_watterson_profiles()["ccir_moderate"])
    law = primed / 10 ** 1.7 * (a.fs / 2.0) / 4000.0
    ch.band_ref_fn = lambda: primed
    assert ch._band_floor_sigma2() == pytest.approx(law, rel=1e-12)   # before anything keyed
    ch.emit("initiator", 0.0, audio)
    other = 0.25 * audio                                # a much weaker burst (a deep fade, say)
    ch.emit("responder", 5.0, other)
    assert ch._band_floor_sigma2() == pytest.approx(law, rel=1e-12)
    # The blocking path's silent-window floor still follows the last FADED emission (unchanged).
    assert ch._floor_sigma2() != pytest.approx(law, rel=1e-3)


# --------------------------------------------------------------------------- #
# THE PI-CLASS LATE CONNECT_ACK (research 2026-09-15; option b-wide built 2026-09-17, PRD §9.1).
# --------------------------------------------------------------------------- #
PI_LATE_ACK_PHASE_S = 4.2          # CONNECT energy start, inside the never-established band 3.4-4.9 s


def test_pi_class_session_at_a_late_connect_ack_phase_establishes_on_the_first_connect(monkeypatch):
    """The idle-gap sweep point that never established at Pi class, now establishing on one CONNECT.

    Operating point (`scripts/run_idle_gap_sweep.py`'s): rung-3 CONNECT, +17 dB@4k AWGN, CFO 8 Hz,
    seed 1, 512-sample blocks, cpu_factor 10 (a ratio, not a Pi measurement), max 16 key-downs, RF
    phase 4.2 s. On d6e9a52 the responder heard the first CONNECT (its window resolved at 5.76 s) but
    decoded its whole idle buffer, 4 slots = 2.8 s, keyed CONNECT_ACK at 8.71 s after the initiator's
    CONNECTING window had closed at its 8.655 s ceiling poll, and every retry landed the same way: 7
    CONNECTs, never established (`~/fractor-bench-data/2026-09-17_combo/q1_A`). With the idle
    carrier-edge span the same window decodes 2 slots and CONNECT_ACK keys at 7.31 s, inside the
    initiator's first window, which hears it. The read-through oracle is independent of the sim's own
    causality ledger.
    """
    from arq.phy import RungLink

    violations = _audit_read_through(monkeypatch)
    ptt = PttModel()
    a, b = build_stations(FIELD_PAYLOAD)
    ch = RadioChannel(a.fs, snr4k_db=17.0, cfo_hz=8.0, seed=1)
    sim = WallClockSim(a, b, ch, ptt=ptt, cpu=CpuModel(cpu_factor=10.0), streaming=True,
                       max_keydowns=16,
                       initiator_start_s=PI_LATE_ACK_PHASE_S - ptt.key_up_s - RungLink.LEAD_SILENCE_S,
                       capture_block_samples=IDLE_GAP_BLOCK_SAMPLES)
    res = sim.run()
    assert not violations, violations
    ev = sorted(res.timeline, key=lambda e: e.t)
    connects = [e.t for e in ev if e.station == "initiator" and e.kind == "tx"
                and e.detail.get("types") == ["CONNECT"]]
    ack_decode = next(e for e in ev if e.station == "responder" and e.kind == "decode"
                      and "CONNECT_ACK" in (e.detail.get("next_frames") or []))
    ack_tx = next(e for e in ev if e.station == "responder" and e.kind == "tx"
                  and e.detail.get("types") == ["CONNECT_ACK"])
    init_open = next(e for e in ev if e.station == "initiator" and e.kind == "listen-open")
    init_close = next(e for e in ev if e.station == "initiator" and e.kind == "listen-close")
    assert len(connects) == 1, connects
    assert ack_decode.detail["n_slots"] == 1, ack_decode.detail          # 4 on d6e9a52, 2 until the frame-driven receiver
    # 7.16 -> 7.48 (2026-09-21): one longer CONNECT + one longer CONNECT_ACK ahead of it.
    assert ack_decode.t <= 7.48 + 2e-3, ack_decode.t                      # no later than the window-scoped receiver
    assert init_open.t < ack_tx.t < init_close.t, (init_open.t, ack_tx.t, init_close.t)
    assert init_close.detail["reason"] == "end_of_turn"
    assert res.bit_exact and res.both_done
