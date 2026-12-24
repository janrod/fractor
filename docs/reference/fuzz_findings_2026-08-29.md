# Turn-protocol fuzz findings — 2026-08-29

Ledger for Task 0.5 (`todo_from_review_2026-08-29.md`): the protocol fuzz/conformance
harness for `arq/turn.py`. The harness (`scripts/run_turn_fuzz.py`, CI corpus
`arq/tests/test_turn_fuzz.py`) runs seeded two-station episodes over two real `TurnSession`
objects with a per-turn delivery adversary — drop / duplicate / reorder / truncate, and
**delay** (hold a frame one turn, deliver it stale: the M8 verbatim-replay stale-ack
surface, `prd_turn_protocol.md` M8). Frame-level, no audio, so thousands of seeds sweep
cheaply. It checks the four invariants of the brief every episode:

1. **No silent loss** — both ends DONE ⇒ receiver bytes == sender bytes (no truncation
   signal exists on the wire, so any DONE+DONE mismatch is a finding).
2. **No deadlock** — terminates inside the turn bound.
3. **k coherence** — every DATA frame's bits fit `TurnAction.built_k`.
4. **Teardown converges** — both ends reach a terminal state.

**Status: F2 fixed (2026-08-29, two stages); F1 FIXED (2026-08-29, frame v4 `stream_complete`,
WS3 stage 3.3b).** `arq/turn.py` was owned elsewhere; the findings were pinned as
`xfail(strict=True)` so the suite stayed green while they stayed visible. **F2's fix landed**
in two stages the same day: the currency-gated ack safe point, then — after the full-suite gate
showed the gate alone deadlocked the downshift-off-rung-0 transition recovery — the quiet-probe
escape (both in the F2 section below). Its two pins are now plain regression guards asserting the
corruption class is absent. **F1's fix landed** with the frame-v4 wire break it was gated behind:
the `stream_complete` completion bit (`docs/reference/prd_frame_v4.md` §2.5). Its two pins are now
plain regression guards asserting the truncation is *detected* (`delivery_complete is False`), not
silent. See the F1 section below for the mechanism and evidence.

## Sweep summary

Pre-fix baseline: 2000/scenario (16000 episodes). Only invariant 1 (silent loss) was ever
violated; invariants 2, 3 and 4 held across every episode and every scenario. The F2 column
below shows the **post-fix** re-run of the two F2-bearing scenarios at 2000 seeds each — every
`silent_loss_corrupt` episode is gone; the sole `rechunk` residual is the F1 already noted at
seed 825.

| Scenario        | seeds | pre-fix violations | class (first seed)                | post-fix |
|-----------------|------:|-------------------:|-----------------------------------|---------:|
| basic           |  2000 |                  0 | — (tripwire, must stay clean)     |  0 (verified) |
| seq_wrap        |  2000 |                  0 | — (crosses mod-256 seq wrap)      |  0 (verified) |
| compress        |  2000 |                  0 | — (compression path)              |  0 (verified) |
| adaptive        |  2000 |                  3 | `silent_loss_prefix` (98) — F1    |  (F1 only) |
| rechunk         |  2000 |                169 | `silent_loss_corrupt` (2) — F2; also 1× F1 (825) | **1** (F1 @825; **0 F2**) |
| rechunk_delay   |  2000 |                617 | `silent_loss_corrupt` (0) — F2    | **0** (**0 F2**) |
| heavy_loss      |  2000 |                155 | `silent_loss_prefix` (43) — F1    |  (F1 only) |
| torture         |  2000 |                 32 | `silent_loss_prefix` (71) — F1    |  19/1000 F1 (0 F2) |

Two distinct findings. Both were silent data loss with both ends closing DONE. **Both are now
fixed** — F2 by the currency-gated safe point + quiet-probe escape, F1 by the v4
`stream_complete` completion bit. The `silent_loss_prefix` column above is the byte-level class
the harness still records on a hopeless channel (the bytes ARE a prefix); post-fix that prefix is
*detected* at the session level (`delivery_complete is False`), verified over 8000 episodes to
track whole-message delivery exactly with zero false-complete / zero false-incomplete (F1 section).

---

## F1 — silent truncation on retry exhaustion — FIXED 2026-08-29 (frame v4 `stream_complete`)

- **Status:** FIXED (`arq/turn.py` + `arq/frame.py` v4, 2026-08-29, WS3 stage 3.3b). The wire
  now carries a completion signal: `flags` bit4 `stream_complete`, set by the sender ONLY on the
  frame carrying the final chunk of the message (the last byte of the stream) AND the burst
  handoff. The receiver's `TurnSession.delivery_complete` verdict is True **iff** it decoded that
  marker and delivered it IN ORDER. A DONE reached by retry exhaustion never built the marker, so
  the receiver reports **incomplete** — the truncation is *detected*, not silent. The two pins are
  converted from `xfail(strict)` to plain regression guards asserting the detection.
- **Severity (pre-fix):** high (silent data loss; application cannot detect it). Now: the loss on
  a hopeless channel still happens (the retry budget is the intended bound on retransmission), but
  it is no longer *silent* — `delivery_complete` reports it, which is what F1 was ever about.
- **Invariant:** 1 (no silent loss), sub-class `silent_loss_prefix` — the delivered bytes
  are a correct *prefix* of the message. Note: the byte-level harness (`scripts/run_turn_fuzz.py`,
  fuzz-program-owned) still *records* `silent_loss_prefix` because the bytes are still a prefix on
  a channel that cannot deliver; the fix is at the SESSION level (the receiver now knows), which
  the harness's byte-only `EpisodeResult` cannot express. The regression pins assert the
  session-level verdict directly.
- **Minimal seed:** `heavy_loss` seed **43** → delivered a prefix (**880/1500 B** post-v4; the
  count shifted from the pre-fix 888/1500 because the v4 header is +1 byte, reshuffling chunk
  boundaries), both DONE, and now `B.delivery_complete is False`. Also reproduced independently at
  `torture`/71, `adaptive`/98, `rechunk`/825 — it is **not** scenario-specific; any scenario with
  a tight enough retry budget and a long enough consecutive-drop run hits it, and all are now
  detected.
- **Failure sequence (shrunk):**
  1. A transfer is in progress; the adversary drops enough consecutive bursts (or their
     acks) that A's per-turn `retries` counter climbs without a delivery to reset it.
  2. `retries` exceeds `max_burst_retries` inside `_on_timeout`; A sets `state = DONE` and
     returns `done=True` (`arq/turn.py:693-695`) **with chunks still in `_tx_queue`**.
  3. B, having only a prefix and hearing nothing further, drains its own retry budget and
     also times out to DONE.
  4. Both ends DONE; B's reassembled buffer is a correct but truncated prefix; no wire
     field says so, so the loss is silent.
- **Root cause (pre-fix):** `_on_timeout` gave up (`arq/turn.py`) on the *transmit* side
  without any completion signal on the wire, and the frame format (`arq/frame.py`) had no
  "final byte count / stream length" field the receiver could check its reassembled length
  against. The retry budget is the intended bound on retransmission (that is its whole reason
  for existing, `TurnConfig.max_burst_retries` doc), but the *design* had no way to distinguish
  "gave up mid-stream" from "delivered everything" — the session closed clean either way. This
  was the invariant-1 gap the brief predicted: "no truncation signal exists today". A fix was a
  wire/design change (a completion field), so it was **gated** for the v4 wire break, not a
  defect fix.
- **Fix (landed 2026-08-29):** the v4 `stream_complete` bit closes it (§8-C of the PRD chose the
  per-message completion bit over a total-length-at-CONNECT, which the sender does not always know,
  and over a new frame type, for which the 3-bit `FrameType` space is full). Sender: `_build_burst`
  sets `stream_complete` on the frame whose chunk is the message's final one (`_final_chunk_idx`,
  tracked across re-cuts) AND the burst handoff. Keyed off the final chunk index, **not**
  `remaining_after==0`: a SACK-held chunk (already at the peer, held past a hole) sits in the queue
  and would inflate `remaining_after`, suppressing the marker on a transfer that IS complete once
  the held chunk drains. Receiver: `_rx_stream_complete` flips True when the marker frame is
  decoded and delivered IN ORDER (a marker held past a hole waits for `_drain_ooo`), reset on a
  fresh CONNECT. `TurnSession.delivery_complete` exposes the verdict; the station's honest exit
  (WS6.4) reads it. If the final frame is lost outright the receiver is genuinely missing that
  chunk and correctly stays incomplete — never a false-complete.
- **Not** a deadlock or a livelock: the session terminates well inside the turn bound; the
  bug was that terminating and delivering are not the same thing and nothing told them apart —
  now `delivery_complete` does.
- **Evidence (failing-then-green):** the two pins asserted the silent truncation before the fix
  (xfail(strict)); with the fix they assert `B.delivery_complete is False` on the seed-43/71
  truncations and a companion asserts a clean transfer sets the marker (`basic`/0 →
  `delivery_complete is True`). **Corpus verification, 1000 seeds/scenario (8000 episodes):** the
  session verdict `delivery_complete` tracks whole-message delivery **exactly** — 916/1000
  heavy_loss and 981/1000 torture full-deliver+complete, the remaining 84 and 19 report
  *incomplete* (the byte prefix the harness records), and **zero false-complete, zero
  false-incomplete** across all eight scenarios. The three clean tripwires stay 0-violation; no
  new silent-loss class appeared; F2's `silent_loss_corrupt` stays 0 on rechunk_delay.
- **Pins (now plain regression guards, no longer xfail):**
  `test_f1_retry_exhaustion_is_reported_incomplete_heavy_loss` (seed 43),
  `test_f1_retry_exhaustion_is_reported_incomplete_torture` (seed 71),
  `test_f1_clean_transfer_reports_complete_via_the_stream_complete_frame` (the positive control).

---

## F2 — byte-stream corruption when a re-cut lands across a stale ack — FIXED 2026-08-29

- **Status:** FIXED (`arq/turn.py`, 2026-08-29, two stages). Stage 1: the ack safe point is
  **currency-gated** — a re-cut applies only for an ack that proves the peer has *everything
  sent so far* and never regresses the delivered frontier. Stage 2 (same day, forced by a real
  collision the gate created with transition recovery): the **quiet-probe escape** — see the
  stage-2 subsection below. The two pins are converted from `xfail(strict)` to plain
  regression guards.
- **Severity:** high (silent *corruption*, not just truncation — the delivered bytes
  diverge mid-stream, so a receiver that trusted its CRC-clean frames still gets wrong data).
- **Invariant:** 1 (no silent loss), sub-class `silent_loss_corrupt` — the delivered bytes
  are **not** a prefix; they diverge at a byte in the middle.
- **Minimal seed:** `rechunk_delay` seed **0** → delivered **2878/3000 B**, first diverges
  at **byte 666** (chunk 6), both DONE, 24 turns. `rechunk_delay` is a **delay-only**
  adversary (no drop/dup/reorder/truncate), which isolates the trigger to the stale ack.
  Reproduced under the full mixed adversary at `rechunk`/2 (diverges at byte 222), proving
  it is not an artifact of the delay-only isolation.
- **Control:** the identical delay-only adversary on a **single-k** transfer (no re-cut)
  corrupts **0/40** seeds (`test_single_k_path_survives_the_same_delay_adversary`), against
  the re-cut path's ~93/300 with the same adversary. That localizes the defect to the
  **re-cut × stale-ack interaction**, not to out-of-order reassembly in general.
- **Failure sequence (shrunk, from seed 0):**
  1. Turn 1: A records the up-rung re-cut intent (`rechunk(1458)` → `_pending_k=1458`), but
     `_sent` is non-empty (a burst is in flight), so it defers; `_ack_synced` is False.
  2. B receives the first data, but a KEEPALIVE ack from B is **held by the delay adversary**
     — it does not reach A this turn.
  3. B keeps receiving and drains its out-of-order buffer, committing chunks past the hole
     at the **old** 111-byte boundaries; `B._rx_expected` advances (to 4 = 444 committed
     bytes at the moment the stale ack finally lands).
  4. Turn 3: the **stale** KEEPALIVE (`ack_seq=4`, cached from an earlier B state) is
     delivered late. It reaches `_consume_ack`; the ack is in-bounds by the high-water-mark
     guard, so it retires chunks and sets `_ack_synced = True` (`arq/turn.py:973`) —
     declaring an ack safe point **while the two ends do not actually agree on the delivered
     byte count** (the ack is stale).
  5. `_apply_pending_rechunk` (`arq/turn.py:974`, then again at the next `_build_burst`
     `:539`) fires: it re-cuts from `_epoch_start_byte = 444` into 243-byte (k=1458) chunks.
  6. But B had committed/held content at the old cut past 444; the new cut's byte spans no
     longer line up with what B is expecting, and the stream diverges at byte 666 (= 444
     re-cut boundary + the span B had already drained past it at old boundaries). Both ends
     eventually close DONE with a corrupt delivery.
- **Suspected root cause:** the `_ack_synced` safe point (`arq/turn.py:349-391`,
  `887-974`) treats **any in-bound-plausible ack** as proof both ends agree on the delivered
  byte count, but a **delayed (stale) ack** is in-bounds yet does **not** prove agreement —
  it reflects an *earlier* receiver state. `_consume_ack` sets `_ack_synced = True` at
  `:911` and `:973` for such an ack, and `_apply_pending_rechunk` (`:363`, gated only on
  `_pending_k`, empty `_sent`, and `_ack_synced`) then re-cuts at a boundary the receiver
  has already moved past. The code's own docstring at `arq/turn.py:966-972` flags exactly
  this hazard as a KNOWN LIMIT — but scopes it to a *future bidirectional* transfer with
  piggybacked cached acks ("Safe in the deployed one-directional flow"). **The fuzzer shows
  it is reachable in the one-directional flow too**, via a network-delayed KEEPALIVE ack
  rather than a piggybacked one: the "mid-transfer acks are fresh-built KEEPALIVEs" premise
  holds at the *sender*, but a KEEPALIVE that is **delayed on the wire** arrives stale
  regardless of being freshly built. The M8 delay surface is the missing case in that
  KNOWN-LIMIT note.
- **Fix (landed 2026-08-29):** the ack safe point in `_consume_ack` is conditioned on the ack
  being *current*, not merely in-bounds. `_ack_synced` flips to True (enabling the re-cut) only
  when both hold, computed from the in-flight-bound mapping the stale-ack retirement guard
  (issue 2) already builds:
  - **currency** — the ack's cumulative frontier `cum_abs` reaches one-past the highest chunk
    ever put on air (`_max_sent_abs + 1`), i.e. it proves the peer has *everything sent so far*.
    Equivalently `fwd == in_flight_bound`. F2's ack fails it: `fwd=4` of `in_flight_bound=6`
    (chunks 4–5 sent but unproven), so the re-cut is refused and waits for the next ack, which
    covers the full burst and is current.
  - **monotonicity** — `cum_abs` is never below a frontier a prior ack proved
    (`_ack_frontier_abs`, in true absolute indices so it survives the mod-256 wrap and a
    re-cut's renumbering). Defence in depth against an out-of-order stale ack that looks current
    against a shrunken in-flight span.
  A stale-but-plausible ack still retires and suppresses normally (delivery is not lost); it
  simply does not enable the re-cut. Starvation is bounded by the same retry budgets as before —
  a fresh full-burst ack is current. The M8 sibling (a replayed DATA frame's cached `ack_seq`)
  fails the same currency test, so it is covered by the one gate.
- **Evidence (failing-then-green):** the two pins reproduced the corruption before the fix
  (rechunk_delay/0 → 2878/3000 B diverging at byte 666; rechunk/2 → byte 222); after the fix
  both deliver 3000/3000 B, both DONE (24 and 34 turns). Sweep, post-fix, 2000 seeds/scenario:
  `rechunk_delay` **0** violations (was 617, all F2); `rechunk` **1** (the F1 at seed 825; **0
  F2**, was 168 F2). `torture` at 1000 seeds: 19 `silent_loss_prefix` (F1), **0** F2. The three
  clean tripwires (`basic`, `seq_wrap`, `compress`) stay 0/2000. No new violation *class*
  appeared.
- **Pins (now plain regression guards, no longer xfail):**
  `test_f2_stale_ack_recut_delivers_clean_delay_only` (seed 0),
  `test_f2_stale_ack_recut_delivers_clean_mixed_loss` (seed 2) — each asserts the corruption
  class absent *and* full delivery, so a fix that merely stopped delivering would not pass.

### F2 stage 2 — the transition collision and the quiet-probe escape (2026-08-29, same day)

- **The collision the currency gate created:** the downshift-off-rung-0 recovery
  (`radio/tests/test_station_transition.py::test_downshift_off_rung0_converges_bit_exact`)
  *depended* on the re-cut landing off a non-current ack. In that chain the in-flight burst is
  cut at k=1458 and the receiver's rung prediction has moved to the 972 family — it
  structurally cannot decode those chunks, so **no ack can ever cover the in-flight span** and
  the currency gate deferred the re-cut forever. The sender re-flew undecodable rung-0 bursts
  to retry exhaustion: 444/10040 B delivered, an F1-shaped truncation manufactured by the F2
  fix. F2's constraint ("never re-cut without proof the peer has everything sent") and
  transition recovery ("the re-cut IS the escape from an undecodable-rung lock-in") were in
  direct conflict pre-frame-v4.
- **Escape rule evaluated and rejected:** *"after M consecutive same-frontier non-current
  acks, trust the frontier"* (bare count, data still flying). Unsound at **any** M: the
  receiver builds one same-frontier ack per stuck turn — arbitrarily many exist — and it can
  decode a re-flown burst right up to one delivery before a delayed stale ack lands. Directed
  depth-1 attack using only the modeled adversary's existing ops (delay + drop + reorder):
  B misses chunk 4 twice → builds two ack(4)s; the resend then lands (B → 6) while the
  delayed ack(4)s arrive in consecutive windows → an M=2 count fires at frontier 4 with B at
  6 → the same mid-stream corruption F2 named. Generalizes: depth-M delay defeats any fixed M.
- **Escape rule shipped — the QUIET-PROBE (`arq/turn.py`, `TurnConfig.recut_stall_turns`):**
  while a pending re-cut is blocked, the sender flies **no data** — `_build_burst` sends a
  robust KEEPALIVE probe instead (ARDOP's IDLE poll, the frame the protocol already sends
  when it has nothing sendable; re-flying a burst the peer repeatedly reports missing was
  waste regardless). The quiet is the soundness mechanism, not a courtesy: with nothing on
  the air the receiver's frontier **freezes** once the in-flight pipe flushes (≤ D delivery
  opportunities for a channel that can hold a frame D deep), and stale same-frontier acks die
  out within D more — so an ack consumed after **2D+1** continuous quiet turns was
  necessarily *built after the freeze*, and a frontier that has not advanced is the
  receiver's true position. The re-cut lands there; the unproven in-flight chunks need no
  rewind step because SACK no-renege never let them leave the queue. A frontier advance
  restarts the clock (the pipe demonstrably had not flushed — and the advance may reach
  currency, ending the probe early after one turn, which is the ordinary lost-ack case).
  Probe turns that consume an ack do not touch `retries` (only timeouts do — existing
  semantics), so the escape cannot lose a race with `max_burst_retries` on a channel that
  delivers acks; total silence still exhausts the budget as designed (F1's regime).
- **The 2D+1 law and the shipped default:** `recut_stall_turns = 3` = 2·1+1 is sound against
  the depth-1 delay the base scenarios model — itself a generous stand-in for a half-duplex
  HF channel that cannot store frames across listen windows at all. A *modeled* adversary
  holding acks 2–3 deliveries deep (`DeepDelayAdversary`, `arq/tests/test_turn_fuzz.py`) has
  a directed attack against threshold 3 by the same construction above; a deployment claiming
  resilience to depth-D ack replay must set `recut_stall_turns = 2D+1`. The deep-delay corpus
  enforces the law at the matched thresholds (depth 2 ↔ 5, depth 3 ↔ 7).
- **Stage-2 evidence (failing-then-green):** the transition test went red under the currency
  gate alone (444/10040 B, retry exhaustion) and is green with the escape — its causal
  assertions (miss → robust KEEPALIVE → re-cut → bit-exact, both blocks flown) intact and
  un-re-derived; the escape costs exactly `recut_stall_turns` probe turns. Sweeps, all
  post-escape (`silent_loss_corrupt` shown; every other fail is F1's `silent_loss_prefix`):

  | Run (threshold vs modeled depth)         | episodes | corrupt | note |
  |------------------------------------------|---------:|--------:|------|
  | `rechunk_delay` (D=1, stall 3 — matched) |     2000 |   **0** | 0 fails outright |
  | `rechunk` mixed (D=1, matched)           |     2000 |   **0** | 1 F1 (seed 825, pre-existing) |
  | `torture` (D=1, matched)                 |     1000 |   **0** | 19 F1 — identical to pre-escape |
  | tripwires `basic`/`seq_wrap`/`compress`  | 2000/1000/2000 | **0** | 0 fails outright |
  | deep D=2, stall 5 (matched, delay-only)  |     2000 |   **0** | 27 F1 (deep delay drains budgets) |
  | deep D=2, stall 5 (matched, mixed loss)  |     2000 |   **0** | 17 F1 |
  | deep D=3, stall 7 (matched, delay-only)  |     2000 |   **0** | 86 F1 |
  | deep D=2 vs stall 3 (BELOW the law)      |     2000 |   2 | law confirmed: first seed 468 |
  | deep D=3 vs stall 3 (BELOW the law)      |     2000 |  15 | first seed 134 |
  | deep D=3 mixed vs stall 3 (BELOW)        |     2000 |   9 | first seed 242 |

  The below-the-law rows are deliberate mismatch experiments, not shipped configurations:
  they measure that the 2D+1 bound is *tight* (attacks exist just under it), which is what
  makes the matched-threshold zeros meaningful rather than "the fuzzer didn't look hard
  enough". Causal check at seed 468: corrupt at stall 3 (diverges at byte 666), bit-exact
  3000/3000 at the matched stall 5 — same seed, same adversary, only the threshold moved.
- **Stage-2 guards:** `test_blocked_recut_probes_quiet_then_escapes_at_the_stable_frontier`
  (the transition deadlock at the protocol level: quiet asserted, escape after exactly
  `recut_stall_turns` turns, bit-exact), and
  `test_stale_frontier_acks_cannot_unlock_the_recut_while_data_flies` (the directed attack,
  pinned: in-flight same-frontier acks never unlock; the escape lands at the receiver's true
  frontier because nothing could move it) — both in `arq/tests/test_turn.py`. The deep-delay
  law corpus: `test_deep_delay_at_the_matched_threshold_never_corrupts` (depth 2 and 3),
  `test_deep_delay_with_mixed_loss_never_corrupts_at_matched_threshold`.

---

## What held (the negative results that matter)

- **No deadlock, ever** (invariant 2): across 16000 episodes not one hit the turn cap
  without terminating. The retry budgets bound the state machine as designed.
- **No k-incoherence, ever** (invariant 3): every DATA frame serialized at its `built_k`
  without raising, including across the k 972↔1458 re-cut under loss and delay. Tasks
  1.2/1.5 (SACK no-renege, re-cut at the ack safe point) hold under fuzz — the re-cut never
  produces a burst cut for one block that flies at another. (F2, now fixed, corrupted the
  *content* of a correctly-sized re-cut; it was never a sizing crash.)
- **Teardown converges, ever** (invariant 4): once the initiator reaches DONE the responder
  always reaches a terminal state within the linger bound. The 400 m field failure
  (unbudgeted teardown) does not recur under fuzz.
- **Clean scenarios stay clean** (the tripwire): `basic`, `seq_wrap` (crosses the mod-256
  wrap) and `compress` are silent-loss-free over 2000 seeds each. A regression in
  reassembly, the ack path, or the re-cut machinery breaks one of these first.

## Harness limitations (honesty for the next reader)

- **Frame-level, not audio.** A frame either decodes verbatim or is lost — the PHY-behind-CRC
  model. Real partial-frame corruption, acquisition-preamble failure, and timing/collision
  effects are out of scope here (WS0 0.1's wall-clock sim covers the timing/collision half).
- **The delay adversary holds at most one frame at a time and at most one turn deep.** That
  is enough to hit the M8 stale-ack surface (F2), but deeper reordering of acks across
  several turns is not exercised.
- **Contents are never mutated** (no bit-flips that pass CRC) — that cannot happen behind a
  16-bit CRC in practice at these frame sizes, so it is deliberately excluded.
- **F1's tight-budget scenarios choose the budget to *provoke* retry exhaustion.** The
  always-green tripwire scenarios carry an adequate budget (≥16) so that "correctness under
  recoverable loss" is tested separately from "gives up cleanly when the channel is
  hopeless" (F1). Both are real; the split keeps them from masking each other.
