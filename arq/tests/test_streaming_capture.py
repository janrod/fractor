"""Tests for the WS2 streaming-capture contract (PRD §6 stage 2.3).

Three things are pinned here, all numerically (CLAUDE.md — never a bare "it ran"):

1. **The contract, on BOTH shipped backends** — the mock (``radio.streaming``) and the sim
   (``arq.wallclock_sim``). A single parametrised suite asserts the invariants the receiver above
   the contract relies on: ``read_new`` returns only *new* audio and may be empty; the reads
   stitch (in order, no sample dropped or repeated) to the same span a full-window record holds;
   ``elapsed_s`` is monotone from 0; ``stop`` returns the full contiguous capture. The causality
   bar (a read at time ``t`` sees only audio whose transmit fired before ``t``) is asserted on the
   sim backend, where a virtual clock makes "before ``t``" precise.

2. **The sim backend's incremental path is noisy and self-consistent** (2.3 stage review,
   must-fix 2) — ``read_new`` carries the band-floor AWGN (position-indexed, seeded once at
   ``start``), ``stop`` is sample-identical to the concatenation of the increments, a silent
   stretch carries the floor (never zeros), the noise is reproducible per run and statistically
   matches the blocking path's level (though never sample-identical — the recorded PRD §6
   stage-2.4 caveat), and a retroactive emission under the drained prefix fails loud. The T1
   reproduction stays byte-identical because the full-window ``RadioChannel.capture`` path is
   untouched — `WallClockSim.run()` never touches this backend at stage 2.3.

3. **The model-vs-implementation parity test** (PRD §4, the
   ``test_cost_model_burst_structure_matches_what_the_phy_transmits`` precedent): the ``CpuModel``
   must charge exactly what the streaming pipeline invokes per poll — one ``acq_detect`` pass per
   poll and one per-frame decode per frame — under the PRD's single-threaded poll-loop placement
   model. Written against the contract now; it hardens against the live pipeline in 2.4.
"""

from __future__ import annotations

import numpy as np
import pytest

from arq.wallclock_sim import (
    CpuModel,
    M4_PER_SLOT_S,
    RadioChannel,
    WallClockStreamingCapture,
)
from radio.streaming import (
    MockStreamingCapture,
    ScriptedEmission,
    StreamingCapture,
)

FS = 8000.0


# --------------------------------------------------------------------------- #
# Backend factories — each returns (capture, advance_fn, full_span_audio_fn).
# ``advance_fn(t)`` sets the backend's clock to ``t`` seconds since start;
# ``full_span_fn(t)`` returns what a full clean record of [0, t) should hold.
# --------------------------------------------------------------------------- #
def _mock_backend():
    """A mock backend scripting: silence, a 0.5 s tone at t=0.4, silence, a tone at t=2.0."""
    tone = np.ones(int(FS * 0.5))
    ems = [ScriptedEmission(0.4, tone.copy()), ScriptedEmission(2.0, 2.0 * tone.copy())]
    cap = MockStreamingCapture(fs=FS, emissions=ems, duration_s=3.0)

    def advance(t):
        cap.advance_to(t)

    def full_span(t):
        # The mock's own buffer, sliced to [0, t) — the ground truth it slices from.
        n = min(cap._n_total, int(round(t * FS)))
        return cap._buf[:n].copy()

    return cap, advance, full_span


def _sim_backend():
    """A sim backend over a RadioChannel with two scripted emissions (no HF pass: clean sum)."""
    ch = RadioChannel(FS, snr4k_db=None, cfo_hz=0.0, seed=1)   # None -> clean sum, exact compares
    tone = np.ones(int(FS * 0.5))
    ch.emit("responder", 0.4, tone.copy())
    ch.emit("responder", 2.0, 2.0 * tone.copy())
    clock = {"t": 0.0}
    cap = WallClockStreamingCapture(ch, "initiator", t0=0.0, now=lambda: clock["t"])

    def advance(t):
        clock["t"] = max(clock["t"], t)

    def full_span(t):
        audio, _ = ch.capture_clean("initiator", 0.0, max(1e-9, t))
        return audio

    return cap, advance, full_span


BACKENDS = {"mock": _mock_backend, "sim": _sim_backend}


# --------------------------------------------------------------------------- #
# 1. THE CONTRACT — asserted identically on both backends.
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("backend", list(BACKENDS))
def test_backend_satisfies_the_streaming_capture_protocol(backend):
    """Both shipped backends structurally satisfy :class:`StreamingCapture` (runtime Protocol)."""
    cap, _adv, _full = BACKENDS[backend]()
    assert isinstance(cap, StreamingCapture)
    for name in ("start", "read_new", "elapsed_s", "stop"):
        assert callable(getattr(cap, name))


@pytest.mark.parametrize("backend", list(BACKENDS))
def test_read_new_returns_only_new_audio_and_stitches_to_the_full_record(backend):
    """The core contract: concatenated ``read_new`` chunks == the full-span record, in order.

    No sample repeated or dropped. Polls are taken at a few clock points; the concatenation of
    every non-empty chunk must equal a full clean record of [0, elapsed). This is the invariant
    the streaming receiver relies on to hand ``receive_burst`` the detected burst.
    """
    cap, advance, full_span = BACKENDS[backend]()
    cap.start()
    chunks = []
    for t in (0.0, 0.2, 0.5, 0.9, 1.5, 2.3, 3.0):
        advance(t)
        chunks.append(cap.read_new())
    stitched = np.concatenate(chunks) if any(c.size for c in chunks) else np.zeros(0)
    truth = full_span(cap.elapsed_s())
    assert stitched.size == truth.size, f"{backend}: stitched {stitched.size} != truth {truth.size}"
    assert np.allclose(stitched, truth), f"{backend}: reads do not stitch to the full record"


@pytest.mark.parametrize("backend", list(BACKENDS))
def test_read_new_may_be_empty_before_new_audio_arrives(backend):
    """A poll that finds no new sample returns an empty array — a normal result (PRD §3.3).

    Immediately after ``start`` (clock at 0) and again after a read with no clock advance, the
    read must be a length-0 array, not None and not a raise. The receiver polls in a loop and
    must tolerate this.
    """
    cap, advance, _full = BACKENDS[backend]()
    cap.start()
    first = cap.read_new()
    assert isinstance(first, np.ndarray) and first.size == 0     # nothing captured yet
    advance(0.5)
    got = cap.read_new()
    assert got.size > 0                                          # audio now available
    again = cap.read_new()                                       # no advance -> no new audio
    assert isinstance(again, np.ndarray) and again.size == 0


@pytest.mark.parametrize("backend", list(BACKENDS))
def test_elapsed_s_is_monotone_from_zero(backend):
    """``elapsed_s`` starts at 0 and never decreases as the clock advances."""
    cap, advance, _full = BACKENDS[backend]()
    cap.start()
    assert cap.elapsed_s() == pytest.approx(0.0)
    last = 0.0
    for t in (0.3, 0.3, 1.0, 2.5):
        advance(t)
        e = cap.elapsed_s()
        assert e >= last - 1e-9
        last = e
    assert cap.elapsed_s() == pytest.approx(2.5, abs=1e-6)


@pytest.mark.parametrize("backend", list(BACKENDS))
def test_stop_returns_the_full_contiguous_capture(backend):
    """``stop`` returns the whole [start, stop) span — equal to the stitched reads' span.

    Drain part of the stream, then ``stop``: the returned record's length is the full elapsed
    span (drained + undrained), and for the clean backends it equals the ground-truth record.
    """
    cap, advance, full_span = BACKENDS[backend]()
    cap.start()
    advance(0.9)
    _partial = cap.read_new()          # drain the first 0.9 s
    advance(2.0)                        # more audio arrives, left undrained
    full = cap.stop()
    truth = full_span(cap.elapsed_s())
    assert full.size == truth.size
    assert np.allclose(full, truth), f"{backend}: stop() is not the full contiguous record"


def test_read_before_start_raises():
    """Reading before ``start`` is a programming error, not a silent empty read."""
    cap, _adv, _full = _mock_backend()
    with pytest.raises(RuntimeError):
        cap.read_new()
    sim, _adv2, _full2 = _sim_backend()
    with pytest.raises(RuntimeError):
        sim.read_new()


# --------------------------------------------------------------------------- #
# 2. CAUSALITY + channel faithfulness — the sim backend specifically.
# --------------------------------------------------------------------------- #
def test_sim_causality_read_never_sees_audio_past_the_virtual_clock():
    """A read at virtual time ``t`` sees only emissions whose airtime is before ``t``.

    The WS0.1 review's causality bar (PRD §3.2), the same rule the full-window scheduler enforces.
    A responder emission starting at t=2.0 must be invisible to every read taken while the clock
    is < 2.0, and become visible only once the clock passes it — never leaked early even though
    the emission is already on the channel object.
    """
    ch = RadioChannel(FS, snr4k_db=None, cfo_hz=0.0, seed=1)
    ch.emit("responder", 2.0, np.ones(int(FS * 0.5)))          # future emission, already placed
    clock = {"t": 0.0}
    cap = WallClockStreamingCapture(ch, "initiator", t0=0.0, now=lambda: clock["t"])
    cap.start()
    clock["t"] = 1.5                                            # before the emission
    early = cap.read_new()
    assert early.size == int(round(1.5 * FS))
    assert np.allclose(early, 0.0), "an emission at t=2.0 leaked into a read at t=1.5 (causality)"
    clock["t"] = 2.6                                            # now past the emission's start
    late = cap.read_new()
    assert late.size > 0
    assert float(np.sum(np.abs(late))) > 0.0, "the emission must appear once the clock passes it"


def _noisy_sim(seed: int = 1):
    """A sim backend over a REAL noisy channel (snr4k 12 dB): emission at 0.3 s, 1 s tone."""
    ch = RadioChannel(FS, snr4k_db=12.0, cfo_hz=8.0, seed=seed)
    ch.emit("responder", 0.3, np.sin(2 * np.pi * 1500 * np.arange(int(FS * 1.0)) / FS))
    clock = {"t": 0.0}
    cap = WallClockStreamingCapture(ch, "initiator", t0=0.0, now=lambda: clock["t"])
    return ch, cap, clock


def test_sim_incremental_reads_stitch_sample_identical_with_stop():
    """MUST-FIX 2 contract: ``stop()`` == the concatenation of the noisy increments, EXACTLY.

    With a real noisy channel (band floor at 12 dB@4k), reads taken at several clock points plus
    the undrained tail must reproduce ``stop()`` sample-for-sample (``array_equal``, not
    ``allclose``): the noise is position-indexed and seeded once at ``start``, so a sample is
    drawn exactly once and never re-drawn. This is the property that makes the detector's polled
    view and the decoder's assembled record the SAME audio.
    """
    _ch, cap, clock = _noisy_sim()
    cap.start()
    chunks = []
    for t in (0.2, 0.5, 0.9):                    # drain part of the stream...
        clock["t"] = t
        chunks.append(cap.read_new())
    clock["t"] = 1.6                             # ...leave [0.9, 1.6) undrained for stop()
    full = cap.stop()
    stitched = np.concatenate(chunks)
    assert full.size == int(round(1.6 * FS))
    assert np.array_equal(full[:stitched.size], stitched), \
        "stop() must be sample-identical to the already-returned increments (no re-draw)"
    # The noise is REAL: the pre-emission stretch [0, 0.3) is not silent — it carries the floor.
    pre = full[:int(FS * 0.25)]
    assert float(np.sqrt(np.mean(pre ** 2))) > 0.0


def test_sim_silent_window_read_incrementally_carries_band_floor_not_zeros():
    """MUST-FIX 2 noise-floor sanity: a silent stretch polled incrementally carries the floor.

    A detector polled over ``read_new`` must run against the band's noise statistics, not
    dead zeros (else it sees effectively infinite SNR and the 2.4 ROC bar is unmeasurable).
    After an emission has set the reference power, a disjoint silent window read incrementally
    must have rms at the same 4 kHz-referenced floor the blocking path injects — compared here
    against a blocking silent capture's rms (same law, so same level within tolerance).
    """
    ch = RadioChannel(FS, snr4k_db=12.0, cfo_hz=8.0, seed=1)
    ch.emit("responder", 10.0, 0.5 * np.sin(2 * np.pi * 1000 * np.arange(int(FS * 1.0)) / FS))
    clock = {"t": 0.0}
    cap = WallClockStreamingCapture(ch, "initiator", t0=0.0, now=lambda: clock["t"])
    cap.start()
    clock["t"] = 1.0                                   # [0, 1): disjoint from the emission
    inc = cap.read_new()
    assert inc.size == int(FS * 1.0)
    inc_rms = float(np.sqrt(np.mean(inc ** 2)))
    assert inc_rms > 0.0, "silent stretch must carry the band floor, not zeros"
    # Same level as the blocking path's silent-window floor (same sigma law): within 20%.
    blocking, heard = ch.capture("initiator", 0.0, 1.0)
    assert heard == []
    blk_rms = float(np.sqrt(np.mean(blocking ** 2)))
    assert inc_rms == pytest.approx(blk_rms, rel=0.2)
    # Before ANY emission ever set a reference, the stream is honestly silent (both paths).
    ch2 = RadioChannel(FS, snr4k_db=12.0, cfo_hz=8.0, seed=1)
    cap2 = WallClockStreamingCapture(ch2, "initiator", t0=0.0, now=lambda: clock["t"])
    cap2.start()
    assert np.allclose(cap2.read_new(), 0.0)


def test_sim_noise_is_deterministic_per_run_and_statistically_matches_blocking():
    """The stream's noise is reproducible (seeded once at start) and at the blocking level.

    Two identical runs draw identical noise (CLAUDE.md: irreproducible = hypothesis). And the
    RECORDED caveat (PRD §6 stage 2.4): streaming vs blocking noise is *statistically identical
    but not sample-identical* — asserted both ways: rms within tolerance, samples different.
    """
    def one_run():
        _ch, cap, clock = _noisy_sim()
        cap.start()
        clock["t"] = 1.6
        return cap.stop()

    a, b = one_run(), one_run()
    assert np.array_equal(a, b), "same seed/timeline must reproduce the identical stream"

    # Statistically identical to a blocking capture of the same span, not sample-identical.
    ch_blk = RadioChannel(FS, snr4k_db=12.0, cfo_hz=8.0, seed=1)
    ch_blk.emit("responder", 0.3, np.sin(2 * np.pi * 1500 * np.arange(int(FS * 1.0)) / FS))
    blk, _ = ch_blk.capture("initiator", 0.0, 1.6)
    assert a.size == blk.size
    assert not np.array_equal(a, blk), "per-stream vs per-capture seeding: never sample-identical"
    a_rms = float(np.sqrt(np.mean(a ** 2)))
    b_rms = float(np.sqrt(np.mean(blk ** 2)))
    assert a_rms == pytest.approx(b_rms, rel=0.25), \
        "streaming noise level must match the blocking path's statistically"


def test_sim_retroactive_emission_fails_loud():
    """Nit (b): an emission appended under the already-drained prefix raises, never silent.

    The drained samples were handed to the caller; a scheduler that places an emission
    retroactively inside that span would make ``stop()`` disagree with history. The backend
    must fail loud (RuntimeError), not silently lose the prefix. An emission appended at or
    past the drained boundary stays legal (it lands in the undrained region).
    """
    ch = RadioChannel(FS, snr4k_db=None, cfo_hz=0.0, seed=1)
    ch.emit("responder", 0.1, np.ones(int(FS * 0.2)))          # history before start: legal
    clock = {"t": 0.0}
    cap = WallClockStreamingCapture(ch, "initiator", t0=0.0, now=lambda: clock["t"])
    cap.start()
    clock["t"] = 1.0
    _ = cap.read_new()                                          # drained through t=1.0
    ch.emit("responder", 2.0, np.ones(int(FS * 0.2)))          # future: legal
    clock["t"] = 1.5
    _ = cap.read_new()                                          # fine
    ch.emit("responder", 0.5, np.ones(int(FS * 0.2)))          # RETROACTIVE: under the prefix
    clock["t"] = 3.0
    with pytest.raises(RuntimeError, match="causality"):
        cap.read_new()


@pytest.mark.parametrize("backend", list(BACKENDS))
def test_stop_at_zero_elapsed_returns_empty_on_both_backends(backend):
    """Nit (a): the degenerate zero-elapsed ``stop()`` is an EMPTY array on every backend.

    A receiver that stops immediately (e.g. an aborted capture) must get a length-0 record on
    the mock and the sim alike — not a spurious 1-sample buffer from a ``max(1, ...)`` clamp.
    """
    cap, _adv, _full = BACKENDS[backend]()
    cap.start()
    out = cap.stop()
    assert isinstance(out, np.ndarray)
    assert out.size == 0, f"{backend}: stop() at zero elapsed must be empty, got {out.size}"


# --------------------------------------------------------------------------- #
# 3. THE MODEL-VS-IMPLEMENTATION PARITY TEST (PRD §4).
#    The CpuModel must charge exactly what the streaming poll loop invokes:
#    one acq_detect per poll + one per-frame decode per frame. Written against
#    the contract now; hardens against the live pipeline in 2.4.
# --------------------------------------------------------------------------- #
# Synthetic budget with the flat op cells the streaming pipeline needs to charge.
_STREAM_BUDGET = {
    "reference_op": "rung_8_decode_success_noiseless",
    "reference_process_s": {"min": 0.043, "median": 0.044, "max": 0.046},
    "reps": 5, "n_seeds": 8,
    "platform_note": "synthetic test fixture — not a real measurement",
    "python_version": "3.13",
    "timestamp_utc": "2026-08-29T00:00:00+00:00",
    "ratios": {
        "rung_8_decode_success_operating": {"rung": 8, "min": 1.23, "median": 1.2582,
                                             "max": 1.32, "operating_snr_db": 0.0,
                                             "n_seeds": 8, "n_success": 8},
        "rung_8_decode_success_noiseless": {"rung": 8, "min": 0.98, "median": 1.0, "max": 1.02,
                                            "operating_snr_db": None, "n_seeds": 1},
        "acq_detect": {"rung": None, "min": 0.2411, "median": 0.2488, "max": 0.254},
        "tone_sub_escalation": {"rung": None, "min": 1.9316, "median": 1.9577, "max": 2.0099},
    },
}


@pytest.fixture
def stream_budget(tmp_path):
    import json
    p = tmp_path / "cpu_budget_stream.json"
    p.write_text(json.dumps(_STREAM_BUDGET))
    return p


def _pipeline_poll_cost(detect_model: CpuModel, decode_model: CpuModel,
                        n_frames_this_poll: int) -> float:
    """The cost the PRD §4 poll loop charges for ONE poll of the streaming receiver.

    The stated placement model (PRD §4): a single-threaded poll loop; each poll runs one
    ``acq_detect`` pass over the ring's new audio, then decodes whatever frames have arrived
    since the last poll (incremental). Detect and decode serialize on the poll thread. So one
    poll costs: one detect pass + one per-frame decode for each frame that completed this poll.
    This function is the *model* side; the parity test asserts it is built only from the
    primitives the CpuModel exposes (``op='acq_detect'`` and per-frame ``decode_s(1)``), so the
    model cannot silently price a poll differently from what the pipeline will invoke.
    """
    detect = detect_model.decode_s(1)                     # one acq_detect pass (charged as 1 slot)
    decode = decode_model.decode_s(1) * max(0, n_frames_this_poll)
    return detect + decode


def test_parity_cpu_model_charges_detect_and_per_frame_decode(stream_budget):
    """PARITY (PRD §4): the model charges exactly one detect per poll + one decode per frame.

    The precedent is ``test_cost_model_burst_structure_matches_what_the_phy_transmits`` — the
    model and the code drifted once (``burst_s`` charged one preamble per burst while the station
    transmitted one per frame) and nothing caught it. Here the streaming pipeline's per-poll cost
    must be built from exactly two CpuModel primitives, each loaded from the budget file so the
    NUMBER is the measured one, not a hand-typed constant:

    * the detect pass = ``from_budget(op='acq_detect')`` scaled to the M4 anchor (0.2488 × 0.07);
    * the per-frame decode = ``from_budget(rung=8, success=True)`` per-slot cost (1.2582 × 0.07).

    A burst of N frames polled M times costs ``M × detect + N × decode`` — this asserts the model
    composes exactly that, so when 2.4 wires the live poll loop it charges what the model priced.
    """
    detect_model = CpuModel.from_budget(stream_budget, op="acq_detect")
    decode_model = CpuModel.from_budget(stream_budget, rung=3, success=True)

    # The primitives are the measured ratios × the M4 anchor — not a fabricated number.
    assert detect_model.per_slot_s == pytest.approx(M4_PER_SLOT_S * 0.2488, rel=1e-9)
    assert decode_model.per_slot_s == pytest.approx(M4_PER_SLOT_S * 1.2582, rel=1e-9)

    # One poll that completes 3 frames charges exactly one detect + three per-frame decodes.
    one_poll = _pipeline_poll_cost(detect_model, decode_model, n_frames_this_poll=3)
    expected = M4_PER_SLOT_S * 0.2488 + 3 * (M4_PER_SLOT_S * 1.2582)
    assert one_poll == pytest.approx(expected, rel=1e-9)

    # A burst of N frames over M polls: M detects + N decodes, and NEVER a whole-burst decode
    # charged after capture (the serialized-decode model R3 withdrew). Assert the composition.
    for n_frames, m_polls in ((1, 1), (8, 10), (16, 20)):
        # Distribute the N frames across the M polls (>=1 frame per completing poll).
        per = [1] * n_frames + [0] * (m_polls - n_frames if m_polls > n_frames else 0)
        per = per[:m_polls]
        # top up any missing frames onto the last poll so sum(per) == n_frames
        if sum(per) < n_frames:
            per[-1] += n_frames - sum(per)
        total = sum(_pipeline_poll_cost(detect_model, decode_model, k) for k in per)
        expect = m_polls * detect_model.decode_s(1) + n_frames * decode_model.decode_s(1)
        assert total == pytest.approx(expect, rel=1e-9), (
            f"n={n_frames}, m={m_polls}: model charged {total:.4f}, "
            f"pipeline invokes {expect:.4f} (detect+per-frame drift)")


def test_parity_hardens_against_the_live_2_4_pipeline_call_pattern(stream_budget):
    """PARITY, HARDENED (2.4): the model composes exactly what the LIVE pipeline invokes.

    The 2.3 test above priced the MODEL side (``_pipeline_poll_cost``) against a hand-composed
    poll distribution. Stage 2.4 lands the real pipeline (``arq.streaming_rx.StreamingReceiver``),
    which records its actual call pattern in a :class:`PollAccounting` ledger. This drives the
    real pipeline on a real burst and asserts the model's per-poll cost, summed over the ledger's
    *counted* detect polls and per-frame decodes, equals the ledger's own ``cost_s`` — so the
    model and the implementation charge the identical arithmetic against the SAME counts, closing
    the drift the ``test_cost_model_burst_structure_matches_what_the_phy_transmits`` precedent
    warns about (the model and code drifted once and nothing caught it).

    The composition is per-frame — ``detect_polls × detect + decode_frames × decode`` — never a
    single lumped burst charge; ``decode_frames`` equals the ``n_slots`` of the single ``receive``
    call times the decode passes it internally ran (one here — a clean burst at the expected
    rung; the anchor-rescue second pass is charged and tested in ``test_streaming_rx``).
    **Placement caveat (stage review):** the pipeline executes ONE ``receive()`` over the
    assembled span after capture ends; the cost ARITHMETIC matches PRD §4's incremental model,
    the decode PLACEMENT does not — 2.5's cycle/latency measurement must place the decode cost
    after capture until true incremental decode lands (``arq/streaming_rx.py`` module docstring,
    PRD §6).
    """
    from arq.link import AdaptiveLink
    from arq.streaming_rx import StreamingReceiver
    from arq.turn import TurnAction, TurnConfig, TurnRole, TurnSession
    from radio.streaming import MockStreamingCapture, ScriptedEmission

    detect_model = CpuModel.from_budget(stream_budget, op="acq_detect")
    decode_model = CpuModel.from_budget(stream_budget, rung=3, success=True)

    # A real 2-frame burst over the mock backend, driven by the real pipeline.
    link = AdaptiveLink()
    rl = link.link(link.anchor)
    rng = np.random.default_rng(5)
    audio = rl.transmit_burst([rng.integers(0, 2, rl.k).tolist() for _ in range(2)])
    dur = 0.5 + audio.size / rl.fs + 0.3
    cap = MockStreamingCapture(fs=rl.fs, emissions=[ScriptedEmission(0.5, audio)], duration_s=dur)
    cap.advance = lambda dt: cap.advance_to(cap.elapsed_s() + dt)
    cap.start()
    cfg = TurnConfig(frame_airtime_s=rl.frame_airtime_s, k_of_rate=lambda r: link.link(r).k)
    sess = TurnSession(TurnRole.RESPONDER, session_id=42, k=link.k, config=cfg)
    rx = StreamingReceiver(link, sess, poll_s=0.1)
    out = rx.receive_window(cap, TurnAction(frames=[], listen_s=dur))

    acct = rx.acct
    # The ledger counted a real call pattern: >=1 detect poll, exactly one receive() call.
    assert acct.detect_polls >= 1
    assert acct.decode_calls == 1
    # Single-pass case (clean burst, rx_rung == anchor): decode_frames == the receive n_slots,
    # per-frame composed — no lumped burst charge, no uncharged rescue pass.
    assert acct.rescue_passes == 0
    assert acct.decode_frames == rx._decode_slots(out.detected_span)

    # The model, summed over the ledger's OWN counts, equals the ledger's cost_s — same arithmetic.
    d1 = detect_model.decode_s(1)      # one acq_detect pass
    k1 = decode_model.decode_s(1)      # one per-frame decode
    model_total = acct.detect_polls * d1 + acct.decode_frames * k1
    assert acct.cost_s(d1, k1) == pytest.approx(model_total, rel=1e-12), (
        "the model composition must equal the pipeline ledger's own cost (no detect/decode drift)")


def test_parity_detect_pass_is_cheaper_than_a_decode(stream_budget):
    """Sanity on the parity primitives: a detect pass costs a fraction of a frame decode.

    ``acq_detect`` 0.2488 vs rung-3 operating 1.2582 — the detect is ~0.2× a decode (PRD §4:
    detect ≈ 0.017 s vs decode ≈ 0.088 s at M4). If this inverts, the poll loop's economics
    (empty air costs one detect, not a decode — the whole streaming saving) are mispriced.
    """
    detect = CpuModel.from_budget(stream_budget, op="acq_detect").decode_s(1)
    decode = CpuModel.from_budget(stream_budget, rung=3, success=True).decode_s(1)
    assert 0.0 < detect < decode
    assert detect / decode == pytest.approx(0.2488 / 1.2582, rel=1e-6)


if __name__ == "__main__":  # pragma: no cover
    import sys
    sys.exit(pytest.main([__file__, "-v", "-o", "addopts="]))
