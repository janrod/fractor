# PRD — the test harnesses, designed as one layer (BACKLOG 4e)

**Status: Approved 2026-11-25** (owner, the gate's questions: one wiring with an injected clock and a lockstep stack-sim;
protosim retired once lockstep lands; all three Fractor improvements, each kept only if it beats the plain copy; the
falsifier bar of §5). Research: [`prior_art_harnesses_2026-11-25.md`](prior_art_harnesses_2026-11-25.md). Nothing here is
built.

## 1. The layer's job and today's failure

The harnesses answer "does the deployable do this?" before the radios do: `channel_sim/`, protosim (`arq/protosim.py`),
the passband-sim chain harnesses, stack-sim (`scripts/stacksim/`), the offline replay tools and the bench scorers. They
run the real `TurnSession` and `AdaptiveLink`, but the station's run loop and wiring are copied by hand into
`arq/wallclock_sim.py` (`:2635`, "COPIED VERBATIM ... cannot drift", untested), `run_station_sim.py` and protosim, where
most recorded drifts sit (research Part B: 27 drifts and instrument defects); protosim keys a burst cap of 8 where the
station keys 16 and models a receiver deleted at `f39759f`; the default tie checks 8 of the station's 67 options;
stack-sim runs in real time only, so load voids runs; run validity is left to each scorer (two skipped it); and
`channel_sim` has never been cross-checked against another simulator.

## 2. Baseline copied (the control arm)

1. **The production code under test, one wiring** (Mercury compiles its production `arq_fsm.c` and `carousel.c` into its
   simulator, `tests/Makefile:142-143`): every harness builds the stack through the station's own builder (the daemon of
   the station design, [PRD](prd_station_ops_2026-11-25.md)); the hand-copied wirings are deleted.
2. **An injected clock and a lockstep mode** (Mercury's state machine never reads a clock, `virtual_clock.h:7-12`, and its
   socksim has a lockstep mode where a run depends only on the seed and the binaries): stack-sim gains a lockstep mode for
   logic and goodput, deterministic per seed; real time stays for timing and CPU questions.
3. **The channel simulator validated against a reference** (Mercury against PathSim to ±0.2 dB; WSJT-X on ITU-R F.1487
   channels), at F.1487's test lengths (continuous fading, not one-frame key-downs).
4. **protosim retired** once lockstep stack-sim reproduces its known results at acceptable speed (owner 2026-11-25:
   retire by deletion); until then its defaults are the station's.

## 2a. Where Fractor improves on the baseline

1. **Validation on our own recordings.** Fractor holds what Mercury's tests do not: `RF-bench` and `real-HF` recordings of
   its own waveform (the 20 m corpus, the weak legs' dumps). The channel and radio models are checked against those
   frame outcomes, not only against a reference simulator.
2. **A radio audio-chain model**: the SSB filter, ALC and clipping, AGC, fitted to the bench captures (codec2's `ch` has a
   filter and a clipper on by default; Fractor's simulators carry none, which F.1487 asks for).
3. **One scorer, validity built in**: one in-repo scorer that will not score a void run (late blocks, underruns, no
   key-down), replacing the three dated bench-scorer copies and the per-script re-derivations.

## 3. What it deletes

The copied station wiring in `wallclock_sim.py`, `run_station_sim.py` and protosim; protosim itself after lockstep; the
out-of-repo scorer copies.

## 4. Cost

Lockstep needs the stack's clock reads to go through one injected clock (the receiver, the turn layer, the station loop);
a large mechanical change, and the real-time path must stay byte-identical when the clock is the wall clock. The radio
chain model is a new simulator component whose fit is itself evidence and needs its own known-good check.

## 5. Falsifiers (gated 2026-11-25; written in full before any build)

1. **One wiring**: a test fails if any harness constructs the stack except through the station's builder.
2. **Lockstep against real time**: on the phase C grid, lockstep and real-time stack-sim agree within seed noise
   (per-cell medians within the cell's own seed spread).
3. **The channel**: `channel_sim` matches a reference (PathSim or the F.1487 figures) within ±0.2 dB, and reproduces the
   recorded bench and real-HF frame outcomes it is replayed against.
4. **Known-good first, enforced**: every harness run decodes a known-good input before its numbers are written, and the
   runner refuses otherwise.

## 6. Build step 1, one wiring: falsifiers in full (written 2026-11-25 night, before the code)

The wiring is `arq/stack.py`: `StackSettings` (every setting the stack build reads, with the station's defaults and a
comment each; the schema the station's config file will be generated from, [PRD](prd_station_ops_2026-11-25.md) §2a) and
`build_stack(settings, ...)`, the one function that builds an `AdaptiveLink`, its `TurnConfig` and its `TurnSession` and
wires them together. `station_v0_03.build(args)` maps its arguments to `StackSettings` and calls it;
`wallclock_sim.build_stations` calls it for both ends. Settings where a harness deliberately differs from the station
(T/2 off so the sims and the published corpus stay unchanged, `LESSONS.md`; robust control off by default; known bits
modelled by protosim's PHY model) are declared in one register, `arq.stack.HARNESS_DIFFERENCES`, each with its reason.

1. **No copied wiring.** An AST test fails if any non-test module outside `arq/stack.py` constructs a `TurnConfig` and an
   `AdaptiveLink` together, except a named allowlist of FSM-only research instruments, each with its reason (they never
   claim to model the station); adding a module to the list is a reviewed change.
2. **The station is unchanged.** For the station's default arguments and every argument `build` reads, varied one at a
   time, the `TurnConfig` and the link's constructor settings and wired attributes built through `build_stack` equal what
   the pre-change `build` produced (pinned by value in the test); the station's dry run (mock loopback) delivers as before.
3. **No silent difference.** The settings `build_stations` passes differ from the station's defaults exactly by the
   entries of `HARNESS_DIFFERENCES`; a new difference fails the test until it is declared with a reason.
4. **Harness changes are measured, not assumed.** Where `build_stations` gains wiring it lacked (whatever the station
   wires that the copy did not), the harness tests that move are listed in the commit with the cause of each move, and
   protosim's acceptance (`scripts/run_acceptance.py`) re-run on the bench-b before the step is called done.

## 7. Build step 2, one scorer: falsifiers in full (written 2026-11-25 night, before the code)

The runner (`scripts/stacksim/run.py`) writes each run's validity into its `summary.json` (`valid`, `void_reasons`: a
late block, an underrun, no key-down), and one module, `scripts/stacksim/score.py`, scores grids: paired ratios against a
reference arm (F3: geomean, per-cell median and minimum, bit-exactness), receive CPU per audio second (F5), overlaps over
1 s, silent-window overruns, void runs per arm, pairs missing a valid run. The scratch scorers (`b3_score.py` and its
copies) retire.

1. **Validity is the run's, not the scorer's**: a run with a late block, an underrun or no key-down is written
   `valid: false` with its reasons, and the scorer never scores it (it is listed, not counted), checked on fixtures with
   each void reason.
2. **Known-good first**: on the bench-b's phase C directory the scorer reproduces the B5 trace record's grid for arm R
   against main N (F3 geomean 0.982, cells below 0.95 wgnm2 and wgn0, F5 0.675) to three decimals, the numbers the
   scratch scorer produced.
3. **A summary without the validity fields** (every run before this step) is scored by re-deriving validity from its
   fields, never assumed valid.

## 8. Build step 3, lockstep stack-sim: the plan and its falsifiers (written 2026-11-26 night, before any code)

**What lockstep means here.** The medium advances a block only when every station's main thread is waiting on it:
for audio past a sample (its capture's `advance`), for a play to finish (`sd.wait`), or for a time to pass (a sleep).
A station that is computing holds the medium still, so a decode costs no medium time: logic and goodput with an
infinitely fast CPU, deterministic per seed (Mercury's socksim lockstep, §2 item 2). Real time stays the mode for CPU
and timing questions.

**What has to change** (an inventory of the station process's clocks, 2026-11-26):
- the medium (`stacksim/medium.py`): a lockstep mode, where each station sends `WAIT <until>` and the clock steps to
  the earliest wait instead of to the wall clock;
- the stand-in `sounddevice` (`stacksim/netsd.py`): its capture, play and wait report their waits, and its clock (the
  medium's sample count) becomes the station process's monotonic time;
- the station shim (`scripts/stacksim/station.py`): `time.monotonic`, `time.time` and `time.sleep` in the station's
  modules (`station_v0_03`, `radio.streaming`, `radio.hardware`'s keying path) read and wait on that clock. CPU
  accounting (`process_time`, `thread_time`, `perf_counter` for costs) stays real;
- already lockstep-safe: the receiver (its detect budget charges a modelled cost, `_detect_pass_cost_s`, and its windows
  run on the capture's sample clock) and the turn layer (an injected `clock`);
- left on wall time, outside the session's decisions: the PTT watchdog's bound, the PTT guard's heartbeat, rigctld.
  A virtual key-down runs faster than its wall bound, never slower.

**Falsifiers (in full before any code):**
1. **Deterministic**: the same seed run twice in lockstep gives byte-identical medium key-down logs and identical
   delivery, on three cells (wgn20, mpg10, wgn0).
2. **Agrees with real time**: on the phase C grid, seed 1, each cell's lockstep goodput lies within that cell's
   real-time seed spread (three real-time seeds), and the delivered bytes are bit-exact in both.
3. **Faster than real time**: a wgn0 3 kB session in lockstep finishes in less wall time than in real time on the same
   machine. That is the point of the mode, and a mode that cannot beat real time has failed it.
4. **No station change**: the station's code is unchanged; every substitution lives in the shim and the stand-in
   (the stack-sim rule: "nothing inside the station"), and step 1's golden still holds.

First build and its falsifiers (1, 3 and 4 held; 2 not yet tested): [record](../bench_results/lockstep_2026-11-26.md).

## 9. Lockstep's turnaround model: the design and its falsifier (2026-11-26 05:45, before the code)

Owner 2026-11-26: lockstep keeps the card's stated latency, gains a modelled turnaround from the bench's measured one,
the real-time harness's card is fixed to match, and falsifier 2 is re-registered against that (DECISIONS).

**What the bench measured** (`c_turn_bench_2026-10-17.md`, `RF-bench`): a reply's latency, the peer burst's end to the
replier keyed, splits into resolve, decode, window close and PTT on: 0.106 + 0.055 + 0.081 + 0.003 s (IC-7300 on the M2
Max) and 0.178 + 0.290 + 0.498 + 0.065 s (FTX-1F on the M1 Pro). The radio's CAT keying is the smallest part; the rest is
the receiver's own computation, which lockstep today gives free. Its CPU charge (`STACKSIM_LOCKSTEP_CPU=1`) changed
nothing on wgn20 (`lockstep_2026-11-26.md`): it lengthens a later sleep, but a play keyed straight after a decode starts
from the station's unadvanced clock.

**The design.**
1. *The card, both modes.* A play's header carries its start as the card states it (now + `OUTPUT_LATENCY_S`, or after
   the previous play); the real-time medium holds the play until then, as lockstep already does. Real time stops keying
   audio 0.21 s before the station believes it does.
2. *Computation takes medium time, in lockstep.* A station's main thread waits on the medium for the time its work
   takes, at two points: after each span decode (the decode queue's seam, `arq/decode_queue.py`: the rung's decode cost
   from the per-rung cost table of a named machine, `scripts/rung_cost_table.py`'s JSON, per slot decoded), and before
   each key-down, the rest of the bench's reply latency (window close and PTT on), a per-station constant. Deterministic:
   both are functions of what was decoded and keyed, not of this machine's clock. The real-time harness pays the same
   work in wall time and needs no model.
3. *Defaults.* The modelled machine is the one the real-time reference runs on; the key-down constant is the bench's
   window close plus PTT on for the IC-7300 pairing (0.084 s), named in the run's summary with the machine.

**Falsifier 2, re-registered.** On the phase C grid, seeds 1-3, 3000 B: real-time stack-sim with the fixed card on the
Mac mini, against lockstep modelling the Mac mini (its cost table, `rung_cost_table_2026-11-25_m2pro.json`). Wrong if,
on any cell, the lockstep median of the three seeds lies outside the real-time seeds' [min, max], or any run is not
bit-exact, as written in §8. Also wrong if lockstep is no longer deterministic within one machine (a cell run twice
differs), or no longer faster than real time.
