# PRD — A5: declare the measured turnaround in CONNECT

**Status: shipped default-on 2026-10-19** (owner GO); F1–F3 passed on the bench 2026-10-18 ([record](../bench_results/a5_declared_turnaround_bench_2026-10-18.md)); `--no-declare-turnaround` turns it off. (owner: "build behind a flag"; `--declare-turnaround`,
`radio/turnaround_memory.py`). F4 holds by construction, because protosim declares nothing. F1–F3 wait
on the bench. One deviation is stated in the module: with fewer than 10 recorded turns nothing is
declared (the start-up self-measurement needs a keyed rig). Was: Draft, gated GO in principle (owner,
2026-10-06, audit A5). Parent:
[`link_layer_divergence_audit_2026-10-06.md`](link_layer_divergence_audit_2026-10-06.md) item A5.

## Problem, measured

The turnaround slot is a constant, `TurnConfig.turnaround_s = 0.5`, exchanged in CONNECT; a
mismatched pair adopts the slower value. Neither end declares what it actually needs. On the
2026-10-06 bench (`RF-bench`, IC-7300 ↔ FTX-1F, `bench_gate11_2026-10-05.md`) the reply latency
against that 0.5 s slot was:

| run | initiator median / worst | over slot | responder median / worst | over slot |
|---|---|---|---|---|
| A5 (opt3) | 0.569 / 0.704 s | 15/30 | — | — |
| A6 (pre-opt3) | 0.623 / 0.823 s | 21/27 | — | — |
| A2 (2026-10-05) | 0.411 / 0.923 s | 16/39 | 0.945 / 23.5 s* | 20/25 |

\* the worst responder figure is a listen/recovery window, not a decode.

So the declared slot is routinely wrong by 0.1–0.5 s, and the peer's listen ceiling is built on it.

## What the incumbents do

* **ARDOP measures and reports once.** Its connection acknowledgement carries one byte (sent
  three times) giving the leader length the receiver actually needed; both stations converge on the
  shortest their keying chains tolerate, and the cycle is then **fixed** for the session.
* **VARA** times automatically and guarantees 100 ms for PTT. **PACTOR** fixes a 1.25 s cycle and
  sizes everything to it. **Mercury** publishes measured constants (400 ms channel guard).
* None of them adapts the turnaround **during** a session. This repo built a runtime-adaptive
  turnaround and reverted it the same day for exactly that reason (`CLAUDE.md` "Design
  discipline"; `test_the_slot_is_a_session_constant`). `--adaptive-reply` (RFC 6298 widening of
  the listen window) is the same shape and stays opt-in.

## Solution

Copy ARDOP: **measure, declare once, then hold.**

1. The station keeps its own measured reply latency — the p90 of `reply_latency_s` over its recent
   sessions (the `turn_timing` record it already writes) — in a small local state file beside the
   log, never on the wire except as below.
2. A station with no history measures once at start-up: one receive-and-build of a synthetic burst
   on its own receiver plus its rig's measured PTT-on latency (both already timed per turn).
3. CONNECT declares that value, rounded **up** to the wire's 10 ms step and capped at the existing
   2.55 s field (`--turnaround` still overrides). The pair adopts the slower, as today, and holds it
   for the session.

**No wire change**: the CONNECT turnaround field already exists. **Cost:** a slower station gets
a slot that matches it instead of a 0.5 s fiction, so the peer's listen ceiling widens by the real
difference (up to ~0.5 s per turn on today's bench) — the price of not timing out on its replies.

## Review — falsifiers, written before any build

* **F1** — on the bench, turns over the slot fall from 15–21 of ~30 to ≤ 2 of 30, with no rise in
  initiator timeouts or collisions.
* **F2** — the median cycle does not grow by more than the declared increase (the slot only
  stops lying; it must not invite slack).
* **F3** — a station whose history is reset still declares a value within 20% of its next measured
  p90 (the start-up measurement is representative).
* **F4** — protosim's standing matrix is unchanged at the default 0.5 s (the sim declares nothing).

## Gate

The owner approved A5 in principle; this note re-scopes it from "turn on `--adaptive-reply`" (an
outlier) to ARDOP's declare-once. Build on the owner's go; the bench answers F1–F3.
