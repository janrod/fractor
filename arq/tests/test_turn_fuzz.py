"""Fixed-seed conformance corpus for the burst-mode turn protocol (Task 0.5).

This is the CI-facing half of the protocol fuzz harness. The sweep engine lives in
``scripts/run_turn_fuzz.py`` (property tests over :class:`~arq.turn.TurnSession` pairs under an
adversarial frame-delivery channel — drop / duplicate / reorder / truncate / **delay-stale**);
here a small, deterministic corpus runs it fast (<30 s) so a regression in the state machine
trips the suite the moment it lands. It generalizes the T3 silent-loss class
(``docs/reference/adversarial_review_2026-08-29.md``) beyond its single hand-written repro; the
WS1 re-review found a queue-length-scaling stale-ack bug (issue 2) that this class of test
catches first.

The four invariants (``docs/archive/todo_from_review_2026-08-29.md`` 0.5), asserted per
episode by ``run_episode``: (1) no silent loss — both-DONE ⇒ receiver bytes == sender bytes,
prefix included (no truncation signal exists on the wire); (2) no deadlock — terminates inside
the turn bound; (3) k coherence — every DATA frame fits ``TurnAction.built_k``; (4) teardown
converges.

Two structure to this file:

* **Green tripwire** — the scenarios that are *clean* on current code (``basic``, ``seq_wrap``,
  ``compress``) run a corpus and assert zero violations. These must stay green; a new defect in
  the reassembly / ack / re-cut machinery breaks one of them.
* **Pinned findings — now BOTH FIXED, so the pins are plain regression guards** (they were
  ``xfail(strict=True)`` while ``arq/turn.py`` was owned elsewhere and the findings stayed
  visible-but-unfixed). F1 landed with the frame-v4 ``stream_complete`` wire break it was gated
  behind (WS3 stage 3.3b); F2 landed with the currency-gated safe point + quiet-probe escape.

Findings, both silent-loss (both fixed), detailed in ``docs/reference/fuzz_findings_2026-08-29.md``
(severity, minimal seed, shrunk failure sequence, root cause with file:line, the fix):

* **F1 — silent truncation on retry exhaustion. FIXED 2026-08-29 (frame v4 ``stream_complete``).**
  Under heavy loss the sender drains its ``max_burst_retries`` budget mid-transfer and goes DONE
  with chunks still queued; the receiver, holding only a prefix, also times out to DONE. Both ends
  DONE with a truncated prefix. Pre-v4 no wire field signalled it, so the loss was *silent*. The v4
  ``stream_complete`` bit (set only on the message's final frame) makes it *detected*:
  ``TurnSession.delivery_complete`` is True iff that marker was decoded in order, so a
  retry-exhaustion DONE reports incomplete. Verified over 8000 episodes: the verdict tracks
  whole-message delivery exactly (zero false-complete / false-incomplete). The pins assert the
  session-level detection (the byte-level ``silent_loss_prefix`` the harness records is unchanged —
  the bytes ARE still a prefix; the fix is that the receiver now knows).
* **F2 — byte-stream corruption when a re-cut lands across a stale ack. FIXED 2026-08-29.**
  On the rung-0 re-cut path (k 972→1458), a *delayed* (held-one-turn, delivered-stale)
  acknowledgement made the sender's ``_ack_synced`` safe point fire while the two ends disagreed
  on the delivered byte count; the re-cut then resumed the byte stream at a boundary the
  receiver never committed, corrupting from that point. The M8 verbatim-replay stale-ack surface
  (``docs/reference/prd_turn_protocol.md`` M8) generalized — absent on the single-k path (no
  re-cut) under the identical delay adversary. Fixed in ``arq/turn.py`` in two stages:
  currency-gating the safe point (a re-cut applies only for an ack covering the whole
  in-flight span, monotone), plus the QUIET-PROBE ESCAPE (the currency gate alone deadlocked
  the downshift-off-rung0 recovery, whose in-flight burst can never be acked): while blocked,
  the sender flies no data, so the receiver's frontier freezes and a frontier stable across
  ``recut_stall_turns`` quiet turns is provably current. Since v7 (2026-11-09) data is named by
  byte offset and every re-cut is safe, so the safe point, the probe and its threshold are
  deleted; the deep-delay corpus at the bottom of this file still attacks the re-cut with stale
  acks pipelined several turns deep. The two pins are plain regression guards, not xfail.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pytest

from arq.frame import Frame, FrameType
from arq.turn import TurnConfig, TurnRole, TurnSession
from scripts.run_turn_fuzz import (Adversary, EpisodeResult, K_BIG, K_SMALL, SCENARIOS,
                                   _rung_for_k, k_of_rate, make_payload, run_episode,
                                   run_scenario)


# --------------------------------------------------------------------------- #
# Green tripwire: scenarios clean on current code. A regression breaks these.
# Corpus sizes kept small so the whole file is well under the 30 s CI budget
# (seq_wrap is the pole at ~29 ms/episode — 40 seeds ≈ 1.2 s process_time).
# --------------------------------------------------------------------------- #
CLEAN_CORPUS = {
    "basic": 60,
    "seq_wrap": 40,
    "compress": 60,
    # A longer-ladder peer on the frequency (`Adversary.p_foreign_rung`, 5% of delivered
    # frames named a rung 7..31). Clean only since todo 2.4's guard landed: before it,
    # `k_of_rate` raised IndexError straight out of `on_burst`.
    "foreign": 40,
}


@pytest.mark.parametrize("scenario,seeds", sorted(CLEAN_CORPUS.items()))
def test_clean_scenarios_have_zero_violations(scenario, seeds):
    """The load-bearing property: over a seed corpus, none of the four invariants is violated.

    ``basic`` is mixed loss on a single-k transfer; ``seq_wrap`` crosses the mod-256 sequence
    wrap (>256 chunks) under correlated loss; ``compress`` drives the compression path. All
    three are silent-loss-free, deadlock-free and k-coherent on current ``arq/turn.py`` — this
    test pins that so a state-machine regression cannot pass unnoticed.
    """
    fails = run_scenario(scenario, seeds)
    assert not fails, (
        f"{scenario}: {len(fails)}/{seeds} episodes violated an invariant; "
        f"first: seed={fails[0].seed} {fails[0].violations}")


def test_no_deadlock_or_k_coherence_violation_anywhere():
    """Invariants 2, 3, 4 hold across EVERY scenario, including the buggy ones.

    The two findings are both silent-*loss* (invariant 1). Sessions still terminate inside the
    turn bound (no deadlock), every DATA frame still fits the block it flies in (k coherence),
    and teardown still converges (both ends reach DONE). This asserts that separately, so a
    future regression that turns a silent-loss into a *hang* or a ``to_bits`` crash is caught
    even while the silent-loss findings remain xfail'd. Small corpus per scenario for speed.

    ``idle_responder_keyed`` (invariant 5) joins the list with ``session_closed``: relaxing
    invariant 4 to "closed, or never established" is only safe paired with the assertion that
    a never-established responder never keyed — otherwise the 2026-08-28 incident (a fresh
    responder keying 5 unsolicited KEEPALIVEs) would now pass silently.
    """
    offenders = []
    for scenario in SCENARIOS:
        for res in (run_episode(seed, scenario=scenario, **SCENARIOS[scenario])
                    for seed in range(20)):
            for cls, detail in res.violations:
                if cls in ("no_deadlock", "no_teardown", "k_coherence",
                           "idle_responder_keyed"):
                    offenders.append((scenario, res.seed, cls, detail))
    assert not offenders, f"deadlock/k-coherence/teardown regression: {offenders[:5]}"


# --------------------------------------------------------------------------- #
# Pinned findings — both FIXED, so these are plain regression guards, not xfail. Each runs the
# exact minimal reproducing seed and asserts the finding's class is ABSENT (F2) or that the
# truncation is now DETECTED at the session level (F1). Historically both were ``xfail(strict)``
# so a still-open finding stayed visible while ``arq/turn.py`` was owned elsewhere; when a fix
# landed the strict-xfail flipped to a failure, forcing the marker's removal and leaving the
# passing regression guard. F2 landed first (currency gate + quiet-probe escape); F1 landed with
# the frame-v4 ``stream_complete`` wire break (WS3 stage 3.3b).
#
# ASSERT THE VIOLATION CLASS POSITIVELY (review of the predecessor's file). The load-bearing
# assertion in the F2 guards is ``_assert_finding_fixed(res, <class>)`` — the named class is
# ABSENT. The F1 guards additionally assert the SESSION-level verdict (``delivery_complete``),
# because the byte-level ``silent_loss_prefix`` class the harness records is unchanged on a
# hopeless channel (the bytes are still a prefix); F1's fix is that the receiver now *detects* it.
# --------------------------------------------------------------------------- #

def _classes(res) -> set[str]:
    return {c for c, _ in res.violations}


def _assert_finding_fixed(res, violation_class: str) -> None:
    """Assert the named violation class is ABSENT — the finding is fixed. A defect that MORPHED
    into a different class makes this pass too, which is correct: the pin for THIS class is now
    stale, and the morphed class surfaces as a fresh failure in the deadlock/k-coherence guard
    and the sweep.
    """
    assert violation_class not in _classes(res), (
        f"finding fixed or morphed: seed={res.seed} scenario={res.scenario} no longer records "
        f"'{violation_class}' (delivered {res.delivered}/{res.total}, both_done={res.both_done}, "
        f"classes now {_classes(res) or '∅'}) — remove this xfail and re-triage")


# --------------------------------------------------------------------------- #
# F1 — FIXED (arq/turn.py, frame v4 stream_complete, docs/reference/prd_frame_v4.md §2.5).
# The pins below WERE xfail(strict) while F1 was open (a truncated prefix closed both ends DONE
# with no wire signal). They are now plain regression guards: the sender sets `stream_complete`
# only on the truly final frame (last chunk + handoff), and the receiver's `delivery_complete`
# verdict is True IFF it decoded that marker in order. A retry-exhaustion DONE never built the
# marker, so the receiver now REPORTS the truncation (`delivery_complete is False`) instead of
# passing it as a silent success. The byte-level `silent_loss_prefix` class the harness records
# is unchanged (the bytes ARE still a prefix on a hopeless channel) — F1 was never that the
# prefix exists, it was that the loss was SILENT. These assert the detection at the session
# level, which is what the harness's byte-classification cannot see.
#
# The episode is re-driven locally (returning the B session) via the harness's own faithful
# loop — `run_episode` returns only bytes, not the sessions, so it cannot see the verdict.
# --------------------------------------------------------------------------- #

def _episode_sessions(seed: int, *, scenario: str, size: int, kind: str,
                      compress: bool = False, do_rechunk: bool = False,
                      doppler=None, adaptive_burst: bool = False,
                      max_burst_frames: int = 6, max_burst_retries: int = 8,
                      snr: float = 10.0, max_turns: int = 4000,
                      p_drop: float = 0.0, p_dup: float = 0.0, p_reorder: float = 0.0,
                      p_truncate: float = 0.0, p_delay: float = 0.0,
                      p_foreign_rung: float = 0.0
                      ) -> tuple[TurnSession, TurnSession, bytes]:
    """Drive one initiator/responder episode and return ``(A, B, payload)``.

    A faithful copy of ``scripts.run_turn_fuzz.run_episode``'s ping-pong (same seeds, same
    adversary, same per-A-turn rechunk cadence) so the reproduced episode is bit-identical to the
    harness's — but it returns the live sessions so a test can read ``B.delivery_complete``, the
    F1 detection the harness's byte-only ``EpisodeResult`` cannot expose.
    """
    rng = np.random.default_rng(seed)
    payload = make_payload(rng, kind, size)
    cfg = TurnConfig(frame_airtime_s=1.3, max_burst_frames=max_burst_frames,
                     adaptive_burst=adaptive_burst, max_burst_retries=max_burst_retries,
                     k_of_rate=k_of_rate)
    A = TurnSession(TurnRole.INITIATOR, data=payload, session_id=7, k=K_SMALL, config=cfg,
                    compress=compress)
    B = TurnSession(TurnRole.RESPONDER, session_id=7, k=K_SMALL, config=cfg, compress=compress)
    adv_ab = Adversary(np.random.default_rng(seed * 2 + 1),
                       p_drop, p_dup, p_reorder, p_truncate, p_delay, p_foreign_rung)
    adv_ba = Adversary(np.random.default_rng(seed * 2 + 2),
                       p_drop, p_dup, p_reorder, p_truncate, p_delay, p_foreign_rung)
    act = A.start()
    tx, rx = A, B
    for _turn in range(max_turns):
        if A.session_closed and B.session_closed:
            break
        if act.built_k:
            rung = _rung_for_k(act.built_k)
            for f in act.frames:
                if f.type is FrameType.DATA:
                    f.rate_idx = rung
        adv = adv_ab if tx is A else adv_ba
        heard = adv.deliver(act.frames)
        act = rx.on_burst(heard, snr, doppler)
        if do_rechunk and rx is A:
            A.rechunk(K_BIG)
        tx, rx = rx, tx
    return A, B, payload


def test_f1_retry_exhaustion_is_reported_incomplete_heavy_loss():
    """F1 FIXED: the heavy_loss seed-43 truncation is now DETECTED, not silent.

    The sender still exhausts its retry budget mid-transfer on this hopeless channel and both
    ends still close DONE with the receiver holding only a prefix (the byte-level
    ``silent_loss_prefix`` the harness records is unchanged — see the sweep). What changed: the
    receiver never decoded a ``stream_complete`` marker, so ``B.delivery_complete`` is False —
    the truncation is *reported*, which is exactly what F1 asked for.
    """
    # The harness still classifies the byte prefix (F1 was never about the prefix existing).
    res = run_episode(43, scenario="heavy_loss", **SCENARIOS["heavy_loss"])
    assert res.both_done and "silent_loss_prefix" in _classes(res), (
        "the hopeless channel still truncates to a prefix at both-DONE (expected); F1 is about "
        "that being SILENT, which the session-level verdict below now fixes")
    # The fix: the receiver DETECTS it.
    A, B, payload = _episode_sessions(43, scenario="heavy_loss", **SCENARIOS["heavy_loss"])
    got = B.received_data()
    assert A.done and B.done, "both ends still terminate (no deadlock)"
    assert payload.startswith(got) and got != payload, "the receiver holds a truncated prefix"
    assert not B.delivery_complete, (
        "F1: a retry-exhaustion truncation must report INCOMPLETE (no stream_complete decoded), "
        "not a silent DONE-with-mismatched-bytes")


def test_f1_retry_exhaustion_is_reported_incomplete_torture():
    """F1 FIXED under the every-op adversary (torture seed 71): the prefix is DETECTED."""
    res = run_episode(71, scenario="torture", **SCENARIOS["torture"])
    assert res.both_done and "silent_loss_prefix" in _classes(res), (
        "torture still truncates to a prefix at both-DONE (expected)")
    A, B, payload = _episode_sessions(71, scenario="torture", **SCENARIOS["torture"])
    got = B.received_data()
    assert A.done and B.done
    assert payload.startswith(got) and got != payload, "a truncated prefix"
    assert not B.delivery_complete, (
        "F1: the torture-channel truncation must report INCOMPLETE, not silent success")


def test_f1_clean_transfer_reports_complete_via_the_stream_complete_frame():
    """The other half of F1: a transfer that DOES fully deliver reports COMPLETE — and only
    because the ``stream_complete`` marker was decoded (§2.5).

    A gentle channel (the basic scenario's recoverable loss, adequate budget) delivers the whole
    payload; the receiver decoded the final frame's ``stream_complete``, so ``delivery_complete``
    is True. This is the positive control that the verdict is not simply "always incomplete".
    """
    A, B, payload = _episode_sessions(0, scenario="basic", **SCENARIOS["basic"])
    got = B.received_data()
    assert A.done and B.done
    assert got == payload, "the basic channel is recoverable — the whole message delivers"
    assert B.delivery_complete, (
        "a fully-delivered transfer must report COMPLETE, and only because the stream_complete "
        "marker was decoded on the final frame")


# F2 — FIXED (arq/turn.py, 2026-08-29): the ack safe point is now currency-gated. A re-cut
# applies only for an ack whose cumulative frontier reaches one-past the highest chunk ever
# sent (the peer has EVERYTHING sent so far) and is monotone; a wire-delayed / replayed stale
# ack retires normally but no longer enables the re-cut, so the k 972->1458 re-cut waits for a
# current ack instead of resuming behind the receiver. The two pins below were xfail(strict)
# while the bug lived; with the fix they are plain regression guards asserting the corruption
# class is ABSENT at the pinned seeds. A regression in the safe-point currency test corrupts
# these first. `docs/reference/fuzz_findings_2026-08-29.md` F2.

def test_f2_stale_ack_recut_delivers_clean_delay_only():
    """The F2 repro, now fixed: DELAY-only adversary on the re-cut path delivers all bytes.

    rechunk_delay seed 0 corrupted at byte 666 (2878/3000 B, both DONE) before the currency
    gate. Isolated to a delay-only adversary, so it proves the fix holds against the pure
    stale-ack trigger (no drop/dup/reorder/truncate). The corruption class must be absent AND
    the transfer must fully deliver — a fix that merely stopped delivering would also drop the
    class, so both are asserted.
    """
    res = run_episode(0, scenario="rechunk_delay", **SCENARIOS["rechunk_delay"])
    _assert_finding_fixed(res, "silent_loss_corrupt")
    assert res.both_done and res.delivered == res.total, (
        f"F2 fix should deliver in full: {res.delivered}/{res.total} B, "
        f"both_done={res.both_done}, classes {_classes(res) or '∅'}")


def test_f2_stale_ack_recut_delivers_clean_mixed_loss():
    """The same fix under the full mixed adversary (drop/dup/reorder/truncate/delay).

    rechunk seed 2 corrupted at byte 222 before the fix, proving F2 was not an artifact of the
    delay-only isolation. Now clean under every op at once.
    """
    res = run_episode(2, scenario="rechunk", **SCENARIOS["rechunk"])
    _assert_finding_fixed(res, "silent_loss_corrupt")
    assert res.both_done and res.delivered == res.total, (
        f"F2 fix should deliver in full: {res.delivered}/{res.total} B, "
        f"both_done={res.both_done}, classes {_classes(res) or '∅'}")


# --------------------------------------------------------------------------- #
# Control experiment: the SAME delay adversary on the SINGLE-K path (no re-cut) must NOT
# corrupt. This is the evidence that F2 is a re-cut defect, not a general reordering flaw in
# reassembly — and it must stay GREEN, so it is a real (not xfail) test.
# --------------------------------------------------------------------------- #
def test_single_k_path_survives_the_same_delay_adversary():
    """Delay-stale acks alone do not corrupt when there is no re-cut — F2 is scoped to rechunk.

    Runs the delay-only adversary (the F2 trigger) on a single-k transfer over a seed corpus.
    Zero corruption here, against 93/300 corruption on the re-cut path with the identical
    adversary, is what localizes the defect to the re-cut/stale-ack interaction rather than to
    out-of-order reassembly in general.
    """
    corrupt = []
    for seed in range(40):
        res = run_episode(seed, scenario="single_k_delay",
                          size=3000, kind="random", do_rechunk=False, p_delay=0.20)
        for cls, detail in res.violations:
            if cls == "silent_loss_corrupt":
                corrupt.append((seed, detail))
    assert not corrupt, f"delay-stale corrupted the single-k path (unexpected): {corrupt[:3]}"


# --------------------------------------------------------------------------- #
# Empty-payload edge: a zero-byte "transfer" must still open and close cleanly under loss.
# --------------------------------------------------------------------------- #
def test_empty_payload_session_closes_cleanly_under_loss():
    """A CONNECT/CONNECT_ACK/teardown-only session (no DATA) terminates on both ends.

    Payload size 0 exercises the control-only path: no DATA is ever built, so the whole episode
    is CONNECT → CONNECT_ACK → IDLE/DISCONNECT under loss. It must still converge to DONE at
    both ends inside the turn bound (invariants 2 and 4), with nothing to deliver.
    """
    for seed in range(20):
        res = run_episode(seed, scenario="empty", size=0, kind="empty",
                          p_drop=0.2, p_dup=0.1, p_reorder=0.15, p_truncate=0.1, p_delay=0.1)
        deadlock = [d for c, d in res.violations if c in ("no_deadlock", "no_teardown")]
        assert not deadlock, f"empty-payload session did not converge (seed {seed}): {deadlock}"


# --------------------------------------------------------------------------- #
# F2 — the DEEPER delay adversary against the re-cut.
#
# v5's blocked-re-cut escape trusted a frontier that stayed put across a data-quiet probe window
# of 2D+1 turns against a channel holding a frame D deep; v7 names data by byte offset, so a
# re-cut needs no window and an ack behind the sender's frontier retires nothing. These tests
# drive depth-2 and depth-3 adversaries (stale acks pipelined, one per window, long after the
# receiver state they describe has passed) and assert the F2 corruption class stays absent. The
# adversary lives here (not in scripts/run_turn_fuzz.py) because that file is owned by the fuzz
# program while this ownership extension covers only the fix and its regression guards.
# --------------------------------------------------------------------------- #

@dataclass
class DeepDelayAdversary(Adversary):
    """A delay adversary that holds several frames, each up to ``depth`` delivery calls.

    The base :class:`Adversary` holds at most one turn deep — every held frame is released
    at the next ``deliver``. This one assigns each delayed frame a seeded hold of 1..depth
    deliveries and can hold up to ``max_held`` frames simultaneously, so stale acks can be
    PIPELINED: delivered one per window, several windows in a row, long after the receiver
    state they describe has passed — exactly the shape that breaks any bare
    consecutive-same-frontier escape and that the quiet clock must survive.
    """

    depth: int = 2
    max_held: int = 3
    _pipe: list = field(default_factory=list)     # [frame, remaining deliveries]

    def deliver(self, frames):  # type: ignore[override]
        out: list[Frame] = []
        for entry in self._pipe:
            entry[1] -= 1
        out.extend(f for f, left in self._pipe if left <= 0)    # stale first, oldest first
        self._pipe = [e for e in self._pipe if e[1] > 0]
        for f in frames:
            if self.rng.random() < self.p_drop:
                continue
            if self.rng.random() < self.p_delay and len(self._pipe) < self.max_held:
                self._pipe.append([f, int(self.rng.integers(1, self.depth + 1))])
                continue
            out.append(f)
            if self.rng.random() < self.p_dup:
                out.append(f)
        if len(out) > 1 and self.rng.random() < self.p_truncate:
            out = out[:int(self.rng.integers(1, len(out) + 1))]
        if len(out) > 1 and self.rng.random() < self.p_reorder:
            i, j = (int(x) for x in self.rng.integers(0, len(out), size=2))
            out[i], out[j] = out[j], out[i]
        return list(out)


def run_deep_episode(seed: int, *, depth: int, size: int = 3000,
                     p_delay: float = 0.20, p_drop: float = 0.0, p_dup: float = 0.0,
                     p_reorder: float = 0.0, p_truncate: float = 0.0,
                     max_burst_retries: int = 16, max_turns: int = 4000) -> EpisodeResult:
    """One re-cut episode under the deep-delay adversary; mirrors ``run_episode``'s loop.

    The driving pattern is copied from ``scripts.run_turn_fuzz.run_episode`` (the station's
    ping-pong with per-A-turn ``rechunk`` and rung stamping) rather than imported, because
    that function hard-wires the base adversary; the loop is small and any drift between the
    two is caught by the shared invariant classification below. Budget 16 keeps F1's
    retry-exhaustion truncation out of the way — these episodes exist to attack the re-cut's
    frontier logic (F2's class), not the retry budget.
    """
    rng = np.random.default_rng(seed)
    payload = make_payload(rng, "random", size)
    cfg = TurnConfig(frame_airtime_s=1.3, max_burst_frames=6, adaptive_burst=False,
                     max_burst_retries=max_burst_retries, k_of_rate=k_of_rate)
    A = TurnSession(TurnRole.INITIATOR, data=payload, session_id=7, k=K_SMALL, config=cfg,
                    compress=False)
    B = TurnSession(TurnRole.RESPONDER, session_id=7, k=K_SMALL, config=cfg, compress=False)
    adv_ab = DeepDelayAdversary(np.random.default_rng(seed * 2 + 1), p_drop, p_dup,
                                p_reorder, p_truncate, p_delay, depth=depth)
    adv_ba = DeepDelayAdversary(np.random.default_rng(seed * 2 + 2), p_drop, p_dup,
                                p_reorder, p_truncate, p_delay, depth=depth)

    violations: list[tuple[str, str]] = []
    act = A.start()
    tx, rx = A, B
    turn = 0
    for turn in range(max_turns):
        if A.session_closed and B.session_closed:
            break
        if act.built_k:
            for f in act.frames:
                if f.type is FrameType.DATA:
                    try:
                        f.to_bits(act.built_k)
                    except ValueError as exc:
                        violations.append(("k_coherence", f"turn {turn}: {exc}"))
            rung = _rung_for_k(act.built_k)
            for f in act.frames:
                if f.type is FrameType.DATA:
                    f.rate_idx = rung
        adv = adv_ab if tx is A else adv_ba
        heard = adv.deliver(act.frames)
        act = rx.on_burst(heard, 10.0, None)
        if rx is A:
            A.rechunk(K_BIG)
        tx, rx = rx, tx
    else:
        violations.append(("no_deadlock", f"hit turn bound {max_turns}"))

    both_done = A.session_closed and B.session_closed
    got = B.received_data()
    # Invariant 1 gates on `done`, not `session_closed` (a never-established responder is
    # closed by definition; that is a failed connect, not a loss) -- P2 review must-fix 1.
    if A.done and B.done and got != payload:
        if payload.startswith(got):
            violations.append(("silent_loss_prefix",
                               f"delivered {len(got)}/{len(payload)} B (truncated)"))
        else:
            first = next((i for i in range(min(len(got), len(payload)))
                          if got[i] != payload[i]), min(len(got), len(payload)))
            violations.append(("silent_loss_corrupt",
                               f"delivered {len(got)}/{len(payload)} B, diverges at {first}"))
    if not both_done:
        violations.append(("no_teardown",
                           f"A.closed={A.session_closed} B.closed={B.session_closed} "
                           f"at turn {turn}"))
    # Invariant 5: the assertion that pays for invariant 4's relaxation to `session_closed`
    # (D-17: not optional) -- same block as scripts/run_turn_fuzz.py (P2 review must-fix 2).
    if not B._established and B.tx_frames > 0:
        violations.append(("idle_responder_keyed",
                           f"a responder that never established keyed {B.tx_frames} frames"))
    return EpisodeResult(seed=seed, scenario=f"deep_delay_d{depth}", turns=turn + 1,
                         both_done=both_done, delivered=len(got), total=len(payload),
                         violations=violations)


@pytest.mark.parametrize("depth", [2, 3])
def test_deep_delay_never_corrupts_a_recut(depth):
    """Delay-only re-cut episodes (the F2 trigger isolated) with acks pipelined up to ``depth``
    deliveries deep: the corruption class must be absent over the corpus, however the pipeline
    sequences the stale acks.
    """
    corrupt = [(r.seed, d) for r in (run_deep_episode(s, depth=depth) for s in range(40))
               for c, d in r.violations if c == "silent_loss_corrupt"]
    assert not corrupt, f"deep delay (depth {depth}) reopened F2: {corrupt[:3]}"


def test_deep_delay_with_mixed_loss_never_corrupts_a_recut():
    """Depth-2 delay plus drop/dup/reorder/truncate: drops hide the fresh acks while delay replays
    the stale ones. The corruption class must stay absent.
    """
    corrupt = [(r.seed, d)
               for r in (run_deep_episode(s, depth=2, p_drop=0.15,
                                          p_dup=0.10, p_reorder=0.15, p_truncate=0.05)
                         for s in range(40))
               for c, d in r.violations if c == "silent_loss_corrupt"]
    assert not corrupt, f"deep delay + mixed loss reopened F2: {corrupt[:3]}"
