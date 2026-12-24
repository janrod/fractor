"""The single PHY entry point: a ladder rung in, a radio-ready link out.

These tests exist because the alternative cost this project real money. Every caller that
wanted to put a waveform on the air used to wire one up by hand, and the deployed station
ended up flying a BPSK link that was not on the ladder at all -- 693.5 bps against rung 3's
803 bps, the same modulation and code with different framing, so every simulated goodput
number read ~16% optimistic against the thing that actually flew. ``RungLink`` makes that
class of mistake unrepresentable: there is one way to build a transmitter, and it is
indexed by the ladder.
"""

from __future__ import annotations

import numpy as np
import pytest

from arq.airtime import CostModel
from arq.phy import (
    ANCHOR_RUNG,
    MAX_FRAME_AIRTIME_S,
    MAX_ROBUST_FRAME_AIRTIME_S,
    RETIRED_FROM_SELECTION,
    RungLink,
    rung_airtime_s,
    selectable_rungs,
    session_rungs,
)
from arq.rate_control import DEFAULT_LADDER
from radio.tnc import make_hf_channel

# The coherent rungs only -- the ones this test's burst-through-channel legs exercise. The
# robust crawl rungs (4/5/6) are single-frame, own-acquisition FSK; they get their own legs.
# Every turbo rung in the ladder, retired-from-selection ones included: a retired rung stays on
# the wire (a peer may still key it), so its waveform must still fly.
COHERENT = [i for i, p in enumerate(DEFAULT_LADDER) if p.mode == "turbo"]
ROBUST = [i for i, p in enumerate(DEFAULT_LADDER) if p.mode == "robust"]


def test_selectable_rungs_excludes_the_unkeyable_floor():
    """Rate selection must not be able to open a session on an hour-long frame.

    The deepest floor rung is 0.19 bps, so one 972-bit block keys the transmitter for
    5184 s. Rate control bootstraps at the *most robust* point, so an unbounded controller
    opens every CONNECT there -- the defect the live stations dodged by pinning the rung and
    disabling adaptation, which is also why it was never measured
    (docs/reference/prd_turn_protocol.md §9). Bounding by airtime removes it by construction.
    """
    sel = set(selectable_rungs())
    assert sel, "some rung must be usable"
    # Each admitted rung fits its OWN mode's cap (coherent/floor 15 s, robust 64 s), priced
    # from its emitter-truth airtime; each excluded rung exceeds its cap. The cap is per-mode,
    # so the test is per-mode too (prd_robust_mode.md §4.2).
    for i in sel:
        cap = (MAX_ROBUST_FRAME_AIRTIME_S if DEFAULT_LADDER[i].mode == "robust"
               else MAX_FRAME_AIRTIME_S)
        assert rung_airtime_s(i) <= cap
    # The coherent rungs are all usable; the robust crawl rungs are usable under the 64 s cap
    # (the mode-scoping admits rung 4 as a robust rung, not by slipping under the 15 s coherent
    # number); the reserved indices (the deleted floor family) are never offered.
    assert sel == {i for i, p in enumerate(DEFAULT_LADDER)
                   if p.mode in ("turbo", "robust")} - RETIRED_FROM_SELECTION
    assert not any(DEFAULT_LADDER[i].mode == "floor" for i in sel), \
        "no floor rung may be live-selectable"
    # Rung 4 (14.6 s) is admitted as a ROBUST rung, not because it sneaks under the coherent
    # cap: it is a robust rung and lives under the 64 s cap by identity.
    assert 4 in sel and DEFAULT_LADDER[4].mode == "robust"


@pytest.mark.parametrize("rate_idx", COHERENT)
def test_every_coherent_rung_flies_through_one_interface(rate_idx):
    """Build, transmit a burst, receive it back bit-exact -- for every rung, one API.

    A 3-frame burst rather than a single frame, because the burst is what a key-down
    actually carries and a single-frame path can hide a per-frame timing bug.
    """
    link = RungLink(rate_idx)
    rng = np.random.default_rng(_v4(rate_idx))
    msgs = [rng.integers(0, 2, link.k) for _ in range(3)]

    audio = link.transmit_burst(msgs)
    channel = make_hf_channel(link.fs, cfo_hz=8.0, snr4k_db=30.0, seed=1)
    results, info = link.receive_burst(channel(audio), len(msgs))

    assert info is not None
    assert len(results) == len(msgs)
    for got, sent in zip(results, msgs):
        assert got.bits is not None, f"rung {link.name} lost a frame"
        assert np.array_equal(got.bits, sent)


@pytest.mark.parametrize("rate_idx", COHERENT)
def test_every_rung_measures_snr_and_exposes_channel_llr(rate_idx):
    """The two things the link layer needs from the PHY and used to fabricate or miss.

    ``snr4k_db`` is what a station should report to its peer; the deployed station reported
    a hardcoded 10.0 dB instead, which went on the wire and into the field log. It is only
    measurable if the transmission is bracketed by keying silence -- ``OTALink`` emits none
    of its own, so ``RungLink`` adds it (also the physically right thing for a PTT chain).

    ``channel_llr`` is the first-iteration channel observation Chase combining sums across
    retransmissions. It was absent on the deployed link, so the station's combiner was never
    called and ``--no-chase`` was a no-op.
    """
    link = RungLink(rate_idx)
    msg = np.random.default_rng(_v4(rate_idx) + 100).integers(0, 2, link.k)
    channel = make_hf_channel(link.fs, cfo_hz=8.0, snr4k_db=30.0, seed=2)
    results, _ = link.receive_burst(channel(link.transmit_burst([msg])), 1)

    got = results[0]
    assert np.isfinite(got.snr4k_db), "no noise gap -> the peer would be told nothing real"
    assert abs(got.snr4k_db - 30.0) < 3.0, f"measured {got.snr4k_db:+.1f} against a true +30"
    assert got.channel_llr is not None and np.all(np.isfinite(got.channel_llr))


def test_a_hopeless_reception_is_a_miss_not_an_exception():
    """Acquisition failing is ordinary on a half-duplex link; the ARQ layer must see a miss.

    On the anchor. Until rung 15 this read ``COHERENT[-1]`` (rung 13); rungs 0 and 15 hand pure noise
    back as unconverged bits (``converged=False``, which the converged gate drops), so the last
    coherent index was never the point."""
    link = RungLink(ANCHOR_RUNG)
    noise = np.random.default_rng(0).standard_normal(int(link.fs))
    results, _info = link.receive_burst(noise, 2)
    assert len(results) == 2
    assert all(r.bits is None or not np.isnan(r.snr4k_db) for r in results)


def test_transmit_rejects_a_frame_of_the_wrong_size():
    """A rung's k is the ARQ layer's padding contract; a mismatch is a caller bug."""
    link = RungLink(COHERENT[-1])
    with pytest.raises(ValueError):
        link.transmit_burst([np.zeros(link.k - 1, dtype=int)])


def test_the_ladder_is_the_only_way_to_name_a_waveform():
    """No rung may exist that RungLink cannot build, and none outside the ladder.

    Every rung carries exactly ONE PHY config (turbo XOR robust), so its family — and therefore
    its build branch — is unambiguous. RungLink builds every one, refuses a reserved index (a
    ``rate_idx`` held for a deleted rung), and rejects any index off the ladder.
    """
    for i, plan in enumerate(DEFAULT_LADDER):
        configs = [plan.turbo_config, plan.robust_config]
        if plan.mode == "reserved":
            assert not any(configs), plan.name
            with pytest.raises(ValueError):
                RungLink(i)
            continue
        assert sum(c is not None for c in configs) == 1, plan.name
        RungLink(i)  # every rung builds through the one interface
    with pytest.raises(IndexError):
        RungLink(len(DEFAULT_LADDER))
    with pytest.raises(IndexError):
        RungLink(-1)


# =========================================================================== #
# Robust crawl rungs (4/5/6) — the split-baud family on the ladder (Stage 4.5b).
# =========================================================================== #
def test_robust_rungs_are_appended_not_reordered():
    """rate_idx is a 5-bit wire field: the crawl rungs APPEND at 4/5/6, nothing at 0–15
    moves. This is the append-only invariant that keeps a v0.05 station decoding a v0.04
    station's rate_idx (docs/archive/STATUS_2026-10-06.md, prd_robust_mode.md §9-A)."""
    assert ROBUST == [4, 5, 6, 7, 8, 9, 14], \
        ("the split-baud rungs must be exactly indices 4/5/6 (crawl) + 7 (mid-ladder) "
         "+ 8/9 (P6b mid-ladder, appended 2026-09-23 on an owner gate) + 14 (the deep data "
         "rung, appended 2026-10-14 on an owner gate). APPENDED, never inserted: every index "
         "keeps its meaning on the wire.")
    assert all(DEFAULT_LADDER[i].mode == "robust" for i in ROBUST)
    # 5-bit field: 25 rungs after the P-mid append (rung 10) and the N4 4x-codeword twins of
    # rung v4-4 (rung 11, 2026-10-10), rung v4-5 (rung 12, 2026-10-11) and rung v4-7 (rung 13, 2026-10-12), all
    # coherent, the deep data rung (14, robust, 2026-10-14) and the 64-QAM top rung (15, coherent,
    # 2026-10-18); 4 free indices.
    assert len(DEFAULT_LADDER) == 16
    assert all(DEFAULT_LADDER[i].mode == "turbo" for i in (10, 11, 12, 13, 15))
    assert len(DEFAULT_LADDER) <= 32


@pytest.mark.parametrize("rate_idx", ROBUST)
def test_robust_rate_idx_round_trips_on_the_v4_wire(rate_idx):
    """rate_idx 4/5/6 pack and unpack through the 5-bit v4 header field unchanged — the
    append stays in-band, no wire break (prd_robust_mode.md §9-A, prd_frame_v4.md §2.2)."""
    from arq.frame import Frame, FrameType
    f = Frame(type=FrameType.DATA, rate_idx=rate_idx, seq=7, payload=b"x")
    g = Frame.from_bits(f.to_bits(972))
    assert isinstance(g, Frame) and g.rate_idx == rate_idx


@pytest.mark.parametrize("rate_idx", ROBUST)
def test_robust_rung_airtime_matches_emitter(rate_idx):
    """FD1 model-vs-emitter cross-assert (CLAUDE.md; prd_robust_mode.md §8.3).

    A robust rung's declared airtime MUST be the emitter-truth SplitBaudLink.total_airtime_s
    — the actual split-baud preamble + payload + silence off the modulator — never a CostModel
    guess that cannot see the two-baud waveform. This is the exact class of drift CLAUDE.md's
    measurement discipline exists to catch: two codebases describing one burst with no test
    between them. The airtime a rung declares is the airtime it emits.
    """
    from modem.split_baud import SplitBaudLink

    link = RungLink(rate_idx)
    emitter = SplitBaudLink(DEFAULT_LADDER[rate_idx].robust_config)
    # frame_airtime_s == the emitter's total_airtime_s (exact — same object math).
    assert link.frame_airtime_s == pytest.approx(emitter.total_airtime_s, abs=1e-9)
    # And the phy helper agrees (it is what the airtime cap prices).
    assert rung_airtime_s(rate_idx) == pytest.approx(emitter.total_airtime_s, abs=1e-9)
    # The declared airtime equals the ACTUAL emitted sample count / fs — the emitter truth.
    msg = np.zeros(link.k, dtype=int)
    audio = link.transmit_burst([msg])
    assert audio.size / link.fs == pytest.approx(link.frame_airtime_s, abs=1e-6)


def test_robust_rung_airtimes_are_the_measured_frontier():
    """The three crawl rungs emit the parity-probe frontier's airtimes (14.6/27.1/45.8 s,
    prd_robust_mode.md §4.1) at k=96 — the block the floors were measured on — except that rung
    4 keys an L48 preamble since owner gate 9 (2026-09-28), 14.6 -> 8.56 s
    (`per_rung_preamble_2026-09-28.md`); and since v8 rung 4 keys one slot-filling 448-bit DATA block, 29.676 s
    (`prd_turn_layer_2026-11-09.md` §3.3), its control frames the 96-bit block's 8.56 s."""
    crawl = [4, 5, 6]          # NOT rung 7 — it is mid-ladder, k=972, its own geometry
    got = {i: RungLink(i).frame_airtime_s for i in crawl}
    assert got[4] == pytest.approx(29.676, abs=0.05)
    assert RungLink(4, message_len=96).frame_airtime_s == pytest.approx(8.556, abs=0.05)
    assert got[5] == pytest.approx(17.724, abs=0.05)   # re-pointed onto the comb 2026-10-11 (was 27.084)
    # rung 6 keys L384 since owner gate 2026-09-28 (45.804 -> 53.868 s DATA, 94.764 -> 102.828 s deep CONNECT).
    assert got[6] == pytest.approx(45.756, abs=0.05)   # P9 re-point 2026-10-02 (was 53.868)
    assert RungLink(4).k == 448 and all(RungLink(i).k == 96 for i in (5, 6)), "crawl-DATA blocks (§4.1, v8)"
    # The mid-ladder rung carries real payload at its own measured airtime.
    assert RungLink(7).k == 972
    assert RungLink(7).frame_airtime_s == pytest.approx(25.56, abs=0.05)


@pytest.mark.parametrize("rate_idx", ROBUST)
def test_robust_rung_flies_through_the_one_interface(rate_idx):
    """Build, transmit, receive a crawl frame bit-exact — the same RungLink API as every
    other rung (the consolidation rule). A key-down is a train of up to 31 blocks behind one preamble (the turn layer,
    v8), and no channel LLR (Chase-on-crawl is gated, prd_robust_mode.md §6.2)."""
    link = RungLink(rate_idx)
    assert link.is_robust
    assert link.max_burst_frames == link.ROBUST_TRAIN_CAP == 31
    rng = np.random.default_rng(_v4(rate_idx))
    msg = rng.integers(0, 2, link.k)
    channel = make_hf_channel(link.fs, cfo_hz=8.0, snr4k_db=20.0, seed=1)
    results, info = link.receive_burst(channel(link.transmit_burst([msg])), 1)
    assert info is not None
    got = results[0]
    assert got.bits is not None and np.array_equal(got.bits, msg), "crawl frame not bit-exact"
    assert got.channel_llr is None, "the robust/floor family carries no channel LLR (§6.2)"
    assert np.isfinite(got.snr4k_db), "a real SNR must be measurable (own noise gap)"


def test_robust_rung_rejects_a_train_past_burst_lens_reach():
    """A train's blocks are announced by Burst Len's 5 bits, 1..31: a caller asking for more gets a clear error, not a
    silent lie (v8; before it, a robust key-down carried one frame)."""
    link = RungLink(4)
    with pytest.raises(ValueError):
        link.transmit_burst([np.zeros(link.k, dtype=int) for _ in range(32)])


def test_robust_rungs_admitted_under_the_robust_cap_only():
    """The mode-scoped cap: robust rungs 4/5/6 are selectable under the 64 s robust cap;
    at the 15 s coherent cap only rung 4 (14.6 s) would slip in by number, and the per-mode
    branch is what admits 5/6 (27/46 s) and keeps floor rungs out by identity (§4.2, §9-D)."""
    # All three under the robust cap.
    sel = set(selectable_rungs())
    assert set(ROBUST) <= sel
    # If the robust cap is dropped to the coherent 15 s, 4/5/6 fall out: their airtime exceeds 15 s (rung 4's 448-bit
    # DATA block is 29.7 s since v8). A robust rung is priced under whatever robust cap is passed.
    tight = set(selectable_rungs(max_robust_frame_airtime_s=15.0))
    assert 4 not in tight and 5 not in tight and 6 not in tight
    assert 4 in set(selectable_rungs(max_robust_frame_airtime_s=30.0))
    # A robust cap of 0 excludes all robust rungs; the coherent ladder is untouched.
    none_robust = set(selectable_rungs(max_robust_frame_airtime_s=0.0))
    assert not (set(ROBUST) & none_robust)
    assert {i for i in none_robust if DEFAULT_LADDER[i].mode == "turbo"} == \
        set(COHERENT) - RETIRED_FROM_SELECTION


def test_cold_start_opens_on_the_coherent_anchor_never_a_robust_rung():
    """CRITICAL cold-start ordering (prd_robust_mode.md §4.2 / §8.4 note 4, review attack 5).

    session_rungs() sorts naively by index reverse, so appending 4/5/6 would make
    session_rungs()[0] = rung 6 — a 45.8 s deep crawl frame. A session opens on
    session_rungs()[0] (AdaptiveLink.anchor), so a naive append opens EVERY cold start on a
    46 s key-down, breaking the sim and every establishment. The fix: the coherent anchor
    (most-robust COHERENT rung, rung 3) stays first; robust rungs are selectable at depth but
    never the cold-start default.
    """
    rungs = session_rungs()
    # The anchor is the coherent rung 3 — NOT a robust rung, NOT the deep 46 s hold rung.
    assert rungs[0] == 3
    assert DEFAULT_LADDER[rungs[0]].mode == "turbo"
    assert DEFAULT_LADDER[rungs[0]].name == "turbo-bpsk-803bps"
    # The robust crawl rungs are present (selectable at depth) but come AFTER every coherent
    # rung — a cold start never opens on one, and a fallback never drops onto the 46 s rung.
    assert set(ROBUST) <= set(rungs), "robust rungs must be selectable at depth"
    first_robust = next(j for j, i in enumerate(rungs) if DEFAULT_LADDER[i].mode == "robust")
    assert all(DEFAULT_LADDER[i].mode != "robust" for i in rungs[:first_robust])
    assert all(DEFAULT_LADDER[i].mode == "robust" for i in rungs[first_robust:])
    # The deepest crawl rung (6) is dead last — never the anchor a stalled session drops onto.
    assert rungs[-1] == 6
    # And the robust tail is ordered by DEPTH, not by index. Until 2026-09-22 session_rungs()
    # sorted it by index, which gave the right answer only because 4/5/6 were appended in
    # order of increasing depth. Rung 7 is a −11.0 dB rung at index 7: an index sort put the
    # SHALLOWEST crawl rung last and made it the stalled-session fallback. Pin the property.
    floors = [DEFAULT_LADDER[i].snr_floor_db for i in rungs[first_robust:]]
    assert floors == sorted(floors, reverse=True), \
        f"robust tail must run shallowest->deepest, got {floors}"


def test_adaptive_link_anchor_is_the_coherent_rung_after_the_robust_append():
    """The live link's anchor (where a session opens and falls back to) is rung 3, unchanged
    by the robust append — the property test_wallclock_sim pins, restated at the phy level so a
    ladder edit that moves it fails here too."""
    from arq.link import AdaptiveLink
    link = AdaptiveLink()
    assert link.anchor == 3
    assert DEFAULT_LADDER[link.anchor].mode == "turbo"


def test_t2_is_receiver_only_so_one_end_may_enable_it_alone():
    """A T/2 receiver and a symbol-spaced one must decode the *same* transmission.

    This is what makes the switch safe to flip on one station of a live link. If T/2 needed
    its own waveform it would be a new rung, a renumbered ``rate_idx``, and an interop break.
    """
    idx = COHERENT[-1]
    plain, t2 = RungLink(idx), RungLink(idx, frac_spaced=True)
    msg = np.random.default_rng(5).integers(0, 2, plain.k)
    audio = plain.transmit_burst([msg])
    assert np.array_equal(audio, t2.transmit_burst([msg])), "T/2 changed the transmitter"

    channel = make_hf_channel(plain.fs, cfo_hz=8.0, snr4k_db=30.0, seed=3)
    rx = channel(audio)
    for link in (plain, t2):
        results, _ = link.receive_burst(rx, 1)
        assert results[0].bits is not None and np.array_equal(results[0].bits, msg)


def test_every_live_ladder_rung_runs_at_the_capture_rate():
    """The invariant the live station's fs threading rests on (R1 / D-1, D-2).

    Two claims, and they are different claims:

    * The **flown** ladder (the default station's, anchor-rate-filtered) is single-rate --
      every rung on it runs at ``AdaptiveLink().fs``. That is what makes the ungated fs
      threading a no-op on the configuration Stage 1's 55/55 was measured in, and it is the
      property ``--allow-cross-fs`` opts out of.
    * The **whole** selectable ladder never exceeds ``capture_fs``. A capture at the maximum
      is therefore lossless for every rung -- the asymmetry that decides which rate to record
      at, since a 4 kHz capture (2 kHz Nyquist) irreversibly destroys the top half of a
      coherent burst occupying -120..3120 Hz while a 48 kHz capture costs the 300/420 Hz
      robust tones nothing.
    """
    from arq.link import AdaptiveLink

    live = AdaptiveLink()
    anchor_fs = RungLink(session_rungs()[0]).fs
    flown = [r for r in session_rungs() if RungLink(r).fs == anchor_fs]
    assert len(flown) < len(session_rungs()), "no cross-rate rung on the ladder to filter"
    for r in flown:
        assert RungLink(r).fs == live.fs, f"flown rung {r} is not at the anchor's rate"
    for r in session_rungs():
        assert RungLink(r).fs <= live.capture_fs, (
            f"rung {r} runs above capture_fs -- a capture would alias it away")
    assert live.capture_fs == max(RungLink(r).fs for r in live.rungs)


def test_receive_burst_refuses_audio_at_the_wrong_rate():
    """The tripwire for a hand-wired caller: a declared rate that is not this rung's.

    :meth:`arq.link.AdaptiveLink.receive` resamples per candidate rung, so this never fires
    from the consolidated path. It fires for the caller that builds its own PHY -- the class
    of defect that put a 693.5 bps BPSK link on the air, and, in R1's case, handed the
    anchor's 48000 to a 4 kHz robust rung, where the mismatch reads as silence at a 12x time
    scale rather than as an error. Declaring nothing (``fs=None``) stays the default.
    """
    link = RungLink(4)
    assert link.fs == 4000.0
    audio = np.zeros(int(2.0 * link.fs))
    with pytest.raises(ValueError) as exc:
        link.receive_burst(audio, 1, fs=48000)
    msg = str(exc.value)
    assert "48000" in msg and "4000" in msg, f"the error names neither rate: {msg}"
    # The rung's own rate, and no declaration at all, both pass straight through.
    link.receive_burst(audio, 1, fs=4000)
    link.receive_burst(audio, 1)


def test_the_chase_decoder_matches_the_rungs_own_decoder():
    """todo 2.5(d): `arq/link.py` built the Chase combiner's BPDecoder from re-typed literals
    (30/0.8) against `modem.turbo_qam.build_qam_link`'s 25/0.8 — two numbers for one decoder
    with nothing asserting between them. The rung now carries its own settings and the
    combiner reads them, so the two cannot drift."""
    from arq.phy import RungLink, session_rungs

    coherent = [r for r in session_rungs() if RungLink(r).plan.turbo_config is not None]
    assert coherent, "the session ladder must carry coherent rungs"
    for r in coherent:
        link = RungLink(r)
        assert link.decoder_iters == 25, f"rung {r}"
        assert link.decoder_alpha == 0.8, f"rung {r}"


def test_natural_peak_cap_is_the_coherent_familys_peak():
    """`NATURAL_PEAK_CAP` sits just above every coherent rung's natural peak (within 0.1 of the
    highest), and every robust rung keys above full scale at its own natural amplitude -- the clip
    the cap removes (2026-10-07)."""
    from arq.frame import Frame, FrameType
    from arq.link import AdaptiveLink
    from arq.phy import NATURAL_PEAK_CAP, cap_natural_drive
    from arq.rate_control import DEFAULT_LADDER
    link = AdaptiveLink(robust_control=True)
    coherent, robust = [], []
    for r in link.rungs:
        rl = link.link(r)
        f = Frame(type=FrameType.DATA, session_id=1, seq=0, payload=b"", end_of_turn=True)
        bits = [f.to_compact_bits(rl.k) if rl.k == 96 else f.to_bits(rl.k)]   # DATA on 96 bits is compact (v7)
        x = np.asarray(rl.transmit_burst(bits), float)
        (robust if DEFAULT_LADDER[r].mode == "robust" else coherent).append((r, x))
    top = max(float(np.max(np.abs(x))) for _r, x in coherent)
    assert top < NATURAL_PEAK_CAP < top + 0.1
    for _r, x in coherent:                           # coherent bursts are untouched
        assert cap_natural_drive(x) is x
    for _r, x in robust:                             # robust bursts clip unless capped
        assert float(np.max(np.abs(x))) > 1.0
        assert float(np.max(np.abs(cap_natural_drive(x)))) == pytest.approx(NATURAL_PEAK_CAP)


def test_keyed_reference_powers_match_the_modulator():
    """`KEYED_POWER_ANCHOR` / `KEYED_POWER_ROBUST` are what the station keys (no drive set, at the card's 48 kHz): every
    coherent rung and detected ACK within 0.35 dB of the anchor's, every robust rung within 0.1 dB of the robust one
    (BACKLOG 2aa). A modelled-drive simulator names one of them as its SNR label, so a waveform change that moves a
    family's keyed power must move the constant with it."""
    from arq.link import AdaptiveLink
    from arq.phy import KEYED_POWER_ANCHOR, KEYED_POWER_ROBUST, cap_natural_drive, resample_rational
    from modem.detected_ack import DESIGN_POINTS, DetectedAck

    def keyed(audio, fs):
        a = cap_natural_drive(np.asarray(audio, float))
        if abs(fs - 48000.0) > 1.0:
            a = resample_rational(a, fs, 48000.0)
        live = a[np.abs(a) > 1e-9]
        return float(np.mean(live ** 2))

    rng = np.random.default_rng(2)
    link = AdaptiveLink(robust_control=True)
    for r in range(len(DEFAULT_LADDER)):
        if DEFAULT_LADDER[r].mode == "reserved":
            continue
        rl = link.link(r)
        p = keyed(rl.transmit_burst([rng.integers(0, 2, rl.k)]), rl.fs)
        ref = KEYED_POWER_ROBUST if DEFAULT_LADDER[r].mode == "robust" else KEYED_POWER_ANCHOR
        tol = 0.1 if DEFAULT_LADDER[r].mode == "robust" else 0.35
        assert abs(10 * np.log10(p / ref)) < tol, (r, 10 * np.log10(p / ref))
    for _snr, chips in DESIGN_POINTS:
        d = DetectedAck(chips)
        assert abs(10 * np.log10(keyed(d.audio(1), d.pb.audio_fs) / KEYED_POWER_ANCHOR)) < 0.35, chips
    assert 10 * np.log10(KEYED_POWER_ROBUST / KEYED_POWER_ANCHOR) == pytest.approx(6.63, abs=0.05)


def _v4(rung):
    """The rung's v4 index: seeds drawn from it keep the inputs these runs used before the v5 renumbering."""
    from arq.rate_control import V4_RATE_IDX
    return V4_RATE_IDX.get(int(rung), int(rung))
