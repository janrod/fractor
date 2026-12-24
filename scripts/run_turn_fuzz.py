#!/usr/bin/env python3
"""Protocol fuzz/conformance harness for the burst-mode turn protocol (Task 0.5).

The turn-timing layer once shipped untested because no harness consumed ``action.listen_s``
(``docs/archive/todo_from_review_2026-08-29.md`` WS0 meta-finding). This is the program's
*protocol* insurance policy: property tests over :class:`~arq.turn.TurnSession` **pairs**
under an adversarial frame-delivery channel, which generalizes the T3 silent-loss class
(``docs/reference/adversarial_review_2026-08-29.md``) beyond its single hand-written repro.
The WS1 re-review found a queue-length-scaling stale-ack bug (review issue 2) that a fuzzer
would have caught first; this harness makes that whole class visible.

**Fuzz at the FRAME level, not the audio level** (the brief). The PHY is proven separately
(``docs/RESULTS.md``); driving frames straight into ``on_burst`` is what makes tens of
thousands of seeded episodes cheap. The legitimate driving pattern is copied verbatim from
``arq/tests/test_turn.py`` (the ``run`` ping-pong plus the station's per-turn ``rechunk`` and
``rate_idx`` stamp), so a green episode is one the deployable would also run — the harness can
never green-light a flow the station does not.

The adversary is the whole point. Per turn it may **drop**, **duplicate**, **reorder**,
**truncate** and — the surface the M8 verbatim-replay stale-ack path lives on — **delay** a
frame: hold it one turn and deliver it stale (``docs/reference/prd_turn_protocol.md`` M8). Each
op is seeded and reproducible, so every violation shrinks to ``(scenario, seed)``.

Findings this harness has surfaced are written up in
``docs/reference/fuzz_findings_2026-08-29.md`` (severity, minimal seed, shrunk failure
sequence, suspected root cause with file:line) and pinned as ``xfail(strict)`` in the CI
corpus ``arq/tests/test_turn_fuzz.py``. **They are found, not fixed** — ``arq/turn.py`` is
owned elsewhere.

Four invariants are asserted every episode (the brief):

1. **No silent loss.** If both ends reach DONE with delivered data, the receiver's bytes are
   EXACTLY the sender's. A prefix is a violation too — there is no truncation signal on the
   wire today (``arq/frame.py`` has no such flag), so any DONE+DONE mismatch is a finding.
2. **No deadlock.** The session terminates inside the turn bound; retry budgets
   (``TurnConfig.max_burst_retries``) exist precisely to guarantee this.
3. **k coherence.** Every DATA frame's bits fit the block it flies in (``TurnAction.built_k``),
   so ``Frame.to_bits(built_k)`` never raises — the review T5 downshift-crash class.
4. **Teardown converges.** Both ends are CLOSED inside the bound (``TurnSession.
   session_closed``: DONE, or never established). ``done`` alone is unreachable whenever the
   CONNECT is nulled outright — a responder that never decoded one was never in a session and
   must not transmit to "give up" (``arq/turn.py`` ``_on_timeout``'s IDLE branch, the live
   2026-08-28 incident). ``session_closed`` is therefore weaker than ``done`` by exactly that
   one scenario, so invariant 5 pins the thing it stops asserting.
5. **A never-established responder never keys.** If the responder never adopted a session id,
   ``tx_frames == 0``. Without this, relaxing invariant 4 would let an IDLE responder keying
   unsolicited keepalives — the 2026-08-28 regression class — pass silently.

Usage::

    python scripts/run_turn_fuzz.py --seeds 2000            # sweep, print a violation table
    python scripts/run_turn_fuzz.py --seeds 5000 --scenario rechunk_delay
    python scripts/run_turn_fuzz.py --seeds 500 --verbose   # per-violation detail

No numpy-DSP is imported here, so the sweep is fast and needs no BLAS-thread pinning; the
CLAUDE.md rule still applies to anything that does, so it is set defensively at import.
"""

from __future__ import annotations

import argparse
import os

# Defensive per CLAUDE.md: pin BLAS threads before any numpy import, even though this
# harness does no DSP — a future addition that does must not fan out under multiprocessing.
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")

import sys
from collections import Counter
from dataclasses import dataclass, field, replace

import numpy as np

# Allow `python scripts/run_turn_fuzz.py` from the repo root without an install.
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from arq.frame import COMPACT_K, Frame, FrameType  # noqa: E402
from arq.rate_control import DEFAULT_LADDER  # noqa: E402
from arq.turn import TurnConfig, TurnRole, TurnSession  # noqa: E402

# The only two block sizes that actually occur on the ladder: rung 0 carries k=1458, every
# other coherent rung k=972 (arq/rate_control.DEFAULT_LADDER). The re-cut path exists to reach
# rung 0's larger block (docs/archive/STATUS_2026-10-06.md), so a faithful rechunk fuzz drives exactly this pair.
K_SMALL = 972
K_BIG = 1458


def k_of_rate(rate_idx: int) -> int:
    """Map a ladder rung to its PHY block size, as the station injects into ``TurnConfig``.

    The receiver's re-chunk guard keys off ``k_of_rate`` to decide whether a rung change
    re-cut the payload (``arq/turn.py`` ``k_of_rate`` field). Feeding the real ladder here is
    what makes the fuzz faithful to what the deployable does.
    """
    if 0 <= rate_idx < len(DEFAULT_LADDER):
        return DEFAULT_LADDER[rate_idx].block_bits or K_SMALL
    # RAISE on an off-ladder rung, exactly as the deployable does: the station injects
    # ``lambda r: link.link(r).k`` and ``RungLink.__init__`` raises ``IndexError`` for a
    # rate_idx outside the ladder. Returning a lenient K_SMALL here would have hidden todo
    # 2.4 (a CRC-valid frame from a longer-ladder peer crashing ``on_burst``) from the fuzz,
    # which is the opposite of what this function's faithfulness note promises.
    raise IndexError(f"rate_idx {rate_idx} outside the {len(DEFAULT_LADDER)}-rung ladder")


def _rung_for_k(k: int) -> int:
    """The rung whose block size is ``k`` — what the station stamps on a burst it just cut.

    The station stamps every frame's ``rate_idx`` with the rung whose ``k`` matches the cut
    (``arq/tests/test_turn.py`` ``rung_for``/``_stamp``), and the receiver's ooo-clear fires
    only on a k-crossing rung change. Stamping faithfully is load-bearing: an unstamped burst
    would suppress the receiver's ooo-drop and fabricate a "bug" the deployable never hits.
    """
    return {K_BIG: 0, 3888: 11, 96: 4}.get(int(k), 3)


# --------------------------------------------------------------------------- #
# The delivery adversary
# --------------------------------------------------------------------------- #
@dataclass
class Adversary:
    """Per-turn frame-delivery corruption, driven by one seeded RNG (reproducible).

    Consumes one burst (a :class:`~arq.turn.TurnAction`'s frames) per call and returns the
    ``heard`` list the peer's ``on_burst`` sees. A dropped frame simply vanishes (exactly what
    a failed-CRC reception looks like to the ARQ layer — ``Frame.from_bits`` returns ``None``);
    the harness never mutates a frame's *contents*, because a real channel either delivers a
    frame bit-intact (CRC passes) or not at all.

    The six ops, each independently probable:

    * **drop** — the frame is lost (the T3/T1 class).
    * **duplicate** — the frame is delivered twice (a retransmit the peer already had).
    * **reorder** — two delivered positions are swapped (out-of-order arrival).
    * **truncate** — the tail of the burst is cut (a key-down clipped mid-burst / a fade).
    * **delay** — the frame is *held one turn and delivered stale* next turn. This is the M8
      verbatim-replay stale-ack surface (``docs/reference/prd_turn_protocol.md`` M8): a cached
      ack_seq arriving a turn late is exactly what stresses the stale-ack guard (an ack behind
      the sender's frontier retires nothing).
    * **foreign_rung** — the frame arrives naming a rung ABOVE this build's ladder (19..31).
      This is NOT channel corruption and does not break the rule above: ``rate_idx`` is a
      5-bit wire field (``arq/frame.py:37-39``) and the ladder has 19 rungs, so a station
      running a longer ladder emits a perfectly CRC-valid frame this build cannot price
      (todo 2.4 / R17). The op replaces the delivered frame with a ``dataclasses.replace``
      **copy**, so the sender's ``_data_cache`` — and therefore M8's bit-identical replay —
      is untouched.
    """

    rng: np.random.Generator
    p_drop: float = 0.0
    p_dup: float = 0.0
    p_reorder: float = 0.0
    p_truncate: float = 0.0
    p_delay: float = 0.0
    p_foreign_rung: float = 0.0
    _held: list[Frame] = field(default_factory=list)

    def deliver(self, frames: list[Frame]) -> list[Frame | None]:
        out: list[Frame] = []
        # Release anything held from a previous turn first — it arrives stale, oldest first.
        if self._held:
            out.extend(self._held)
            self._held = []
        for f in frames:
            if self.rng.random() < self.p_drop:
                continue
            if self.rng.random() < self.p_delay:
                self._held.append(f)   # deliver it stale on the next turn
                continue
            out.append(f)
            if self.rng.random() < self.p_dup:
                out.append(f)
        # Truncate: drop a suffix of what would be delivered this turn (a clipped key-down).
        if len(out) > 1 and self.rng.random() < self.p_truncate:
            cut = int(self.rng.integers(1, len(out) + 1))
            out = out[:cut]
        # Reorder: swap two delivered positions.
        if len(out) > 1 and self.rng.random() < self.p_reorder:
            i, j = (int(x) for x in self.rng.integers(0, len(out), size=2))
            out[i], out[j] = out[j], out[i]
        # A CRC-valid frame from a longer-ladder peer. Copy, never mutate: the sender still
        # holds the original in its `_data_cache` and must be able to replay it verbatim.
        if self.p_foreign_rung:
            out = [replace(f, rate_idx=int(self.rng.integers(19, 32)))
                   if self.rng.random() < self.p_foreign_rung else f
                   for f in out]
        return list(out)


# --------------------------------------------------------------------------- #
# Payloads spanning the wrap, compressible and not
# --------------------------------------------------------------------------- #
def make_payload(rng: np.random.Generator, kind: str, size: int) -> bytes:
    """A payload of ``size`` bytes. ``compressible`` deflates hard, ``random`` not at all.

    Sizes up to ~30 kB span the mod-256 sequence wrap (>256 chunks at k=972's 111 B), which is
    where a content cache keyed by the wire seq silently corrupts (``arq/turn.py`` keys by
    absolute index for exactly this reason — review E).
    """
    if kind == "compressible":
        base = b"CQ DE FRACTOR BURST MODE FIELD TEST "
        return (base * (size // len(base) + 1))[:size]
    if kind == "empty":
        return b""
    return bytes(rng.integers(0, 256, size, dtype=np.uint8))


# --------------------------------------------------------------------------- #
# One episode
# --------------------------------------------------------------------------- #
@dataclass
class EpisodeResult:
    seed: int
    scenario: str
    turns: int
    both_done: bool
    delivered: int
    total: int
    violations: list[tuple[str, str]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.violations


# Scenario -> keyword overrides for run_episode. Each names a proven baseline behaviour to
# stress: clean loss (T1/T3), the re-cut path (T5 / STATUS rung-0), adaptive burst sizing
# (M4), compression, and the delay/stale-ack surface (M8). Loss rates are chosen to keep the
# turn bound generous; the fuzz asserts *correctness under* loss, not delivery *despite* it.
#
# CLEAN-vs-FINDING split, and why the retry budget differs. F1 (silent truncation on retry
# exhaustion) is a budget phenomenon: ANY scenario with enough consecutive drops will drain
# max_burst_retries mid-transfer and truncate. So the scenarios meant as the always-green
# tripwire (basic/seq_wrap/compress) carry an ADEQUATE budget (>= 16) — verified silent-loss-
# free over 2000 seeds — to isolate the "correctness under recoverable loss" property from F1.
# The scenarios meant to EXPOSE F1 (heavy_loss/torture/adaptive) keep a tight budget on purpose.
SCENARIOS: dict[str, dict] = {
    # Baseline mixed loss on a single-k transfer — the core no-silent-loss property. Budget 16
    # so an unlucky drop run does not become an F1 truncation (verified clean, 2000 seeds).
    "basic": dict(size=2000, kind="random", max_burst_retries=16,
                  p_drop=0.15, p_dup=0.10, p_reorder=0.15, p_truncate=0.05, p_delay=0.08),
    # Long transfer past the mod-256 seq wrap under a correlated loss pattern.
    "seq_wrap": dict(size=30000, kind="random", max_burst_frames=8, max_burst_retries=40,
                     p_drop=0.15, p_dup=0.05, p_reorder=0.10, p_truncate=0.05, p_delay=0.05),
    # Compressible prose through the compression path.
    "compress": dict(size=6000, kind="compressible", compress=True, max_burst_retries=16,
                     p_drop=0.15, p_dup=0.10, p_reorder=0.10, p_truncate=0.05, p_delay=0.08),
    # Adaptive burst sizing driven by a reported Doppler. Default budget (8) — exposes F1.
    "adaptive": dict(size=4000, kind="random", doppler=0.5, adaptive_burst=True,
                     p_drop=0.15, p_dup=0.10, p_reorder=0.10, p_truncate=0.05, p_delay=0.08),
    # The re-cut path (rung 0's k=1458): the station records rechunk intent every turn.
    "rechunk": dict(size=3000, kind="random", do_rechunk=True,
                    p_drop=0.15, p_dup=0.10, p_reorder=0.15, p_truncate=0.05, p_delay=0.08),
    # The M8 stale-ack surface, isolated: re-cut path with a DELAY-only adversary.
    "rechunk_delay": dict(size=3000, kind="random", do_rechunk=True, p_delay=0.20),
    # Heavy one-directional-ish loss: the retry-exhaustion / truncation regime (exposes F1).
    "heavy_loss": dict(size=1500, kind="random",
                       p_drop=0.35, p_dup=0.20, p_reorder=0.25, p_truncate=0.10, p_delay=0.15),
    # A pathological channel: every op at once, small payload, tight budget (exposes F1).
    "torture": dict(size=1200, kind="random", max_burst_retries=10,
                    p_drop=0.30, p_dup=0.25, p_reorder=0.30, p_truncate=0.20, p_delay=0.20),
    # A longer-ladder peer sharing the frequency: some frames name a rung this build cannot
    # price (todo 2.4 / R17). Ordinary loss underneath so the re-chunk guard is exercised
    # alongside it; the session must survive and still deliver, not raise out of `on_burst`.
    "foreign": dict(size=2000, kind="random", max_burst_retries=16, p_foreign_rung=0.05,
                    p_drop=0.15, p_dup=0.10, p_reorder=0.10, p_truncate=0.05, p_delay=0.05),
    # Re-cut churn: every initiator turn re-cuts to a block drawn from four (the anchor's 972, rung 0's 1458, the
    # twins' 3888, the crawl's 96), with data in flight, under basic's adversary. The byte unit's claim
    # (`prd_data_unit_2026-10-11.md` §6.4 F3); the chunk-index build defers each re-cut to a safe point.
    "recut_churn": dict(size=3000, kind="random", recut_ks=(972, 1458, 3888, 96), max_burst_retries=16,
                        p_drop=0.15, p_dup=0.10, p_reorder=0.15, p_truncate=0.05, p_delay=0.08),
}


def _as_parsed(f: Frame, rx: TurnSession) -> Frame | None:
    """``f`` as the link hands a compact frame to the session: parsed against ``rx``'s window, on the rung it flew."""
    g = Frame.from_bits(f.to_compact_bits(COMPACT_K), session_id=f.session_id, frontier=rx.rx_frontier % (1 << 16))
    if not isinstance(g, Frame):
        return None
    g.rate_idx = f.rate_idx
    return g


def run_episode(seed: int, *, scenario: str = "custom",
                size: int = 2000, kind: str = "random",
                compress: bool = False, do_rechunk: bool = False,
                recut_ks: tuple[int, ...] | None = None,
                doppler: float | None = None, adaptive_burst: bool = False,
                max_burst_frames: int = 6, max_burst_retries: int = 8,
                snr: float = 10.0, max_turns: int = 4000,
                p_drop: float = 0.0, p_dup: float = 0.0, p_reorder: float = 0.0,
                p_truncate: float = 0.0, p_delay: float = 0.0,
                p_foreign_rung: float = 0.0,
                verbose: bool = False) -> EpisodeResult:
    """Drive one initiator/responder pair through the adversary and check the invariants.

    The driving pattern is ``arq/tests/test_turn.py``'s ``run`` ping-pong, extended with the
    station's per-turn ``rechunk`` + ``rate_idx`` stamp so the ``do_rechunk`` scenario is
    faithful to the deployable (``docs/reference/adversarial_review_2026-08-29.md`` Tasks
    1.2/1.5). Returns an :class:`EpisodeResult`; ``violations`` is empty on a clean run.
    """
    rng = np.random.default_rng(seed)
    payload = make_payload(rng, kind, size)
    cfg = TurnConfig(frame_airtime_s=1.3, max_burst_frames=max_burst_frames,
                     adaptive_burst=adaptive_burst, max_burst_retries=max_burst_retries,
                     k_of_rate=k_of_rate)
    A = TurnSession(TurnRole.INITIATOR, data=payload, session_id=7, k=K_SMALL, config=cfg,
                    compress=compress)
    B = TurnSession(TurnRole.RESPONDER, session_id=7, k=K_SMALL, config=cfg, compress=compress)
    # Separate seeded adversaries per direction, both derived from the episode seed so the
    # whole episode is reproducible from one integer.
    adv_ab = Adversary(np.random.default_rng(seed * 2 + 1),
                       p_drop, p_dup, p_reorder, p_truncate, p_delay, p_foreign_rung)
    adv_ba = Adversary(np.random.default_rng(seed * 2 + 2),
                       p_drop, p_dup, p_reorder, p_truncate, p_delay, p_foreign_rung)

    violations: list[tuple[str, str]] = []
    keyed_compact: dict[int, Frame] = {}   # frames the link keys compact, by identity (kept alive so ids stay unique)
    act = A.start()
    tx, rx = A, B
    turn = 0
    for turn in range(max_turns):
        if A.session_closed and B.session_closed:
            break
        # k coherence (invariant 3): every DATA frame must serialise at the block it flies in.
        if act.built_k:
            for f in act.frames:
                if f.type is FrameType.DATA:
                    try:
                        if act.built_k == COMPACT_K:
                            f.to_compact_bits(act.built_k)   # the link keys a 96-bit DATA frame compact
                            keyed_compact[id(f)] = f
                        else:
                            f.to_bits(act.built_k)
                    except ValueError as exc:
                        violations.append(("k_coherence", f"turn {turn}: {exc}"))
        # Stamp rate_idx to the rung whose k matches this burst's cut, as the station does.
        if act.built_k:
            rung = _rung_for_k(act.built_k)
            for f in act.frames:
                if f.type is FrameType.DATA:
                    f.rate_idx = rung
        adv = adv_ab if tx is A else adv_ba
        heard = adv.deliver(act.frames)
        # A compact frame reaches the receiver as the link parses it: against the acceptability window
        # (`arq.frame.COMPACT_WINDOW`; outside it the frame is noise and never arrives), and without the Ack, Doppler
        # and burst fields the layout drops, so an ack it cannot carry is never consumed.
        heard = [_as_parsed(f, rx) if id(f) in keyed_compact else f for f in heard]
        heard = [f for f in heard if f is not None]
        act = rx.on_burst(heard, snr, doppler)
        # The station records the up-rung re-cut intent from its OWN loop, once per iteration,
        # right after its own on_burst (station_v0_03.py:503-512; test_turn.py:986). In this
        # ping-pong A calls on_burst exactly when it is the receiver, so gating on `rx is A`
        # reproduces the deployable's call cadence. Calling it unconditionally every turn is
        # NOT faithful — a single real station never runs rechunk during the peer's turn, and
        # doing so here masks the stale-ack re-cut hazard (finding F2) by handing A an extra
        # safe-point application the deployable does not get.
        if do_rechunk and rx is A:
            A.rechunk(K_BIG)
        if recut_ks and rx is A:
            A.rechunk(int(rng.choice(recut_ks)))
        tx, rx = rx, tx
    else:
        violations.append(("no_deadlock", f"hit turn bound {max_turns}"))

    both_done = A.session_closed and B.session_closed
    got = B.received_data()

    # Invariant 1: no silent loss. Both DONE with data => receiver bytes == sender bytes.
    # Gated on `done`, not `session_closed`: a responder that never established is
    # `session_closed` by definition and delivered nothing, which is a failed connect
    # (invariant 4 territory), not a silent loss (P2 review must-fix 1).
    if A.done and B.done and got != payload:
        if payload.startswith(got):
            violations.append(("silent_loss_prefix",
                               f"delivered {len(got)}/{len(payload)} B (truncated)"))
        else:
            first = next((i for i in range(min(len(got), len(payload)))
                          if got[i] != payload[i]), min(len(got), len(payload)))
            violations.append(("silent_loss_corrupt",
                               f"delivered {len(got)}/{len(payload)} B, "
                               f"first diverges at byte {first}"))
    # Invariant 4: teardown converges — both ends are CLOSED inside the bound.
    if not both_done:
        def _why(sess, name):
            if sess.session_closed:
                return f"{name}=closed"
            return (f"{name}=OPEN(state={sess.state.name}, "
                    f"established={sess._established}, done={sess.done})")
        violations.append(("no_teardown",
                           f"{_why(A, 'A')} {_why(B, 'B')} at turn {turn}"))
    # Invariant 5: a responder that never adopted a session id must never have keyed. This is
    # the assertion that pays for invariant 4's relaxation to `session_closed` — see the
    # module docstring. It is NOT optional.
    if not B._established and B.tx_frames > 0:
        violations.append(("idle_responder_keyed",
                           f"a responder that never established keyed {B.tx_frames} frames"))

    res = EpisodeResult(seed=seed, scenario=scenario, turns=turn + 1, both_done=both_done,
                        delivered=len(got), total=len(payload), violations=violations)
    if verbose and res.violations:
        for cls, detail in res.violations:
            print(f"    seed={seed} [{scenario}] {cls}: {detail}", file=sys.stderr)
    return res


def run_scenario(scenario: str, seeds: int, verbose: bool = False) -> list[EpisodeResult]:
    """Run ``seeds`` episodes of one named scenario; return the failing ones."""
    kw = SCENARIOS[scenario]
    fails: list[EpisodeResult] = []
    for seed in range(seeds):
        res = run_episode(seed, scenario=scenario, verbose=verbose, **kw)
        if not res.ok:
            fails.append(res)
    return fails


# --------------------------------------------------------------------------- #
# CLI: sweep + violation table
# --------------------------------------------------------------------------- #
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seeds", type=int, default=500,
                    help="episodes per scenario (default 500)")
    ap.add_argument("--scenario", choices=sorted(SCENARIOS), default=None,
                    help="one scenario only (default: all)")
    ap.add_argument("--verbose", action="store_true",
                    help="print every violation as it is found")
    args = ap.parse_args(argv)

    scenarios = [args.scenario] if args.scenario else list(SCENARIOS)
    print(f"# turn-protocol fuzz — {args.seeds} seeds/scenario over {len(scenarios)} scenarios")
    print(f"#   scenarios: {', '.join(scenarios)}\n")

    grand_fail = 0
    print(f"{'scenario':16s} {'episodes':>8s} {'clean':>7s} {'violations':>11s}  "
          f"classes / first reproducing seeds")
    print("-" * 100)
    for scenario in scenarios:
        fails = run_scenario(scenario, args.seeds, verbose=args.verbose)
        grand_fail += len(fails)
        classes = Counter(cls for r in fails for cls, _ in r.violations)
        # First reproducing seed per violation class, for a copy-paste repro.
        first_seed: dict[str, int] = {}
        for r in fails:
            for cls, _ in r.violations:
                first_seed.setdefault(cls, r.seed)
        clsdesc = ", ".join(f"{cls}×{n} (seed {first_seed[cls]})"
                            for cls, n in classes.most_common()) or "-"
        print(f"{scenario:16s} {args.seeds:8d} {args.seeds - len(fails):7d} "
              f"{len(fails):11d}  {clsdesc}")

    print("-" * 100)
    if grand_fail == 0:
        print(f"\nCLEAN: no invariant violations across "
              f"{args.seeds * len(scenarios)} episodes.")
    else:
        print(f"\n{grand_fail} episodes violated an invariant. Reproduce one with:")
        print("    from scripts.run_turn_fuzz import run_episode, SCENARIOS")
        print("    r = run_episode(<seed>, scenario='<scenario>', **SCENARIOS['<scenario>'])")
        print("    print(r.violations)")
    # A sweep that finds bugs is doing its job; exit nonzero so a CI gate can notice, but the
    # fixed-seed corpus in arq/tests/test_turn_fuzz.py is the enforced tripwire.
    return 1 if grand_fail else 0


if __name__ == "__main__":
    raise SystemExit(main())
