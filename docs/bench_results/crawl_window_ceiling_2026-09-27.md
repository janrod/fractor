# The in-session streaming window loses crawl bursts — two receiver defects, fixed (2026-09-27)

Evidence class of every number here: **`passband-sim`** unless stated. Instrument:
`scripts/run_crawl_window_ceiling.py` — the station's own `build` → `AdaptiveLink.transmit` →
48 kHz card → `ccir_moderate` + 8 Hz dial offset → `RxTurn.receive_streaming`, in session, burst
at the turnaround, 24 paired seeds per point (identical fading, offset and noise in every arm).
Regression tests: `arq/tests/test_crawl_window_receive.py`.

## What prompted it

The A8 CW-ID work (branch `worktree-agent-a647f47043da8b4f5`, ec67361,
`station_id_tolerance_2026-09-27.md`) measured a rung-16 burst at the turnaround decoding
**5/24 at −8 dB@4k and 13/24 at 0 dB** (`passband-sim`) through the station chain, and 24/24
behind a CW ID. Its hypothesis: the carrier tracker cannot see a crawl carrier, the window runs
to its ceiling, and the ceiling cuts the 14.6 s frame.

## Reproduced, and the stated mechanism is wrong

Port of that harness on main (no CW ID), with every `_decode_span` call logged. Known-good
input first: at +20 dB@4k all arms 2/2, genie 2/2.

| rung 16, `steady` | shipped (`pre`) | whole-buffer | genie |
|---|---|---|---|
| −8 dB@4k | **6/24** | 24/24 | 24/24 |
| 0 dB@4k | **14/24** | 24/24 | 24/24 |

The sibling's 5/24 and 13/24 reproduce within one seed (the noise draws differ: no ID fade).

Falsifiers were written in the harness docstring before this sweep ran.

* **H_ceiling is dead.** On every lost seed the capture stopped **12.8–13.0 s after** the
  burst's last sample. Nothing was truncated at the tail.
* **H_onset is confirmed.** On every lost seed (18/18 at −8, 10/10 at 0) the decoded span
  started *inside* the burst, a median **4.9 s** (−8 dB) and **12.1 s** (0 dB) after its first
  sample. The span was anchored on a "confident" CFAR onset each time. Taking the whole buffer
  instead recovers every one (McNemar 0:18, p = 7.6e-06; 0:10, p = 0.002).

### Mechanism 1 — the onset detector is blind to the crawl family

`StreamingReceiver` localizes the onset with the **anchor's coherent Schmidl-Cox**
(`_ota()._detect`). Its own constructor says so ("the split-baud robust waveform has its own
acquisition"). A split-baud preamble does not register on that metric. So in a crawl window the
first sub-window whose CFAR crosses `onset_k = 30` is noise or burst content. The prior window
opens at `reply_at − 1.0 s`, and the burst starts at the turnaround, so that first crossing
almost always lands inside the burst. `_detected_span` then cuts from there, after the crawl
preamble, and the burst is lost.

The carrier tracker being blind is real but secondary: `energy_up` was `None` on every seed at
−8 and 0 dB. That is why no energy edge pulled the span back, and why every window ran to its
ceiling. It explains the CW-ID arm's 24/24 — the tone gave the tracker an edge, the energy bound
moved the span earlier, and it contained the preamble. It also explains the sibling's `silent`
arm (14/24): with 5.8 s of noise in front, the first false crossing more often lands before the
burst.

R5's contract (module docstring) is that a localization miss "degrades to today's cost, never to
a lost burst". A detector that cannot see the family being received violates that.

### Mechanism 2 — the window after a rate command is priced for the previous rung

Tracing the harness's own clean handshake found a second defect: for rungs 17/18/19 the clean
handshake itself **raised** `RuntimeError: streaming capture span exceeded max_span_s = 24.4s`.
The responder had just commanded rung 19 and listened with `listen_s = 5.39 s` — rung 8's
price — for a 25.56 s frame.

`d6fddb9` made `_listen_for` cover the rung we COMMANDED (`sess.commanded_frame_airtime_s`, set
by `absorb_window`). Two orderings defeat it for exactly the window it was built for:

1. `absorb_window` calls `sess.advance()` — which freezes `listen_s` into the `TurnAction` —
   before it sets `commanded_frame_airtime_s`.
2. The command itself is only recorded when the report is **keyed**
   (`AdaptiveLink.transmit` → `_note_report` → `rx_rung`), after `advance`.

So every window that follows a rate command is priced for the previous command. Its test
(`test_listen_ceiling_covers_the_commanded_rung.py`) checks the arithmetic and the bridge, never
the action's `listen_s` — a guard aimed at the wrong object.

Consequences: with the tracker blind (low SNR) the ceiling closes at 5.39 s and the burst is cut.
With the tracker holding the carrier (a clean or strong burst) the ceiling defers and the capture
overruns its arena (`max_span_s = max(listen_s, max_burst_s) + listen_s + 4` = 24.4 s),
`StreamingReceiver` raises, and `live()` has no handler around `receive_streaming`.

Falsifier H_first, written before the multi-rung sweep: dead if the `first`-scenario losses are
not ceiling stops before the burst's end, or if the commanded-rung floor alone does not remove
them; controls — `ceil` identical to `pre` seed for seed in `steady`, and all arms identical on
rung 8.

## Affected rungs — floor + 3 dB, both scenarios

`steady`: the responder has already heard the rung (ceiling priced for it). `first`: the first
DATA burst after its report commanded the rung. `pre` = receiver before this change; `onset` /
`ceil` = one fix each; `fixed` = both. 24 paired seeds per cell.

| scenario | rung | SNR@4k | frame | ceiling (`listen_s`) | pre | onset | ceil | fixed | genie | pre:fixed discordant | McNemar p |
|---|---|---|---|---|---|---|---|---|---|---|---|
| steady | 8 | +3 | 1.99 s | 5.39 s | 19 | 19 | 19 | 19 | 19 | 0:0 | 1 |
| steady | 16 | −8 | 14.60 s | 28.18 s | **6** | 24 | 6 | 24 | 24 | 0:18 | 7.6e-06 |
| steady | 16 | 0 | 14.60 s | 28.18 s | **14** | 24 | 14 | 24 | 24 | 0:10 | 0.002 |
| steady | 17 | −12 | 27.08 s | 50.02 s | **1** | 24 | 1 | 24 | 24 | 0:23 | 2.4e-07 |
| steady | 18 | −17 | 45.80 s | 82.78 s | **4** | 24 | 4 | 24 | 24 | 0:20 | 1.9e-06 |
| steady | 19 | −8 | 25.56 s | 47.36 s | **1** | 24 | 1 | 24 | 24 | 0:23 | 2.4e-07 |
| steady | 20 | +1 | 13.26 s | 25.84 s | **11** | 24 | 11 | 24 | 24 | 0:13 | 2.4e-04 |
| steady | 21 | −4 | 18.16 s | 34.41 s | **5** | 24 | 5 | 24 | 24 | 0:19 | 3.8e-06 |
| first | 8 | +3 | 1.99 s | 5.39 s | 19 | 19 | 19 | 19 | 19 | 0:0 | 1 |
| first | 16 | −8 | 14.60 s | **5.39 s** | **0** | 0 | 7 | 24 | 24 | 0:24 | 1.2e-07 |
| first | 16 | 0 | 14.60 s | **5.39 s** | **0** | 0 | 17 | 24 | 24 | 0:24 | 1.2e-07 |
| first | 17 | −12 | 27.08 s | **5.39 s** | **0** | 0 | 3 | 24 | 24 | 0:24 | 1.2e-07 |
| first | 18 | −17 | 45.80 s | **5.39 s** | **0** | 0 | 4 | 24 | 24 | 0:24 | 1.2e-07 |
| first | 19 | −8 | 25.56 s | **5.39 s** | **0** | 0 | 3 | 24 | 24 | 0:24 | 1.2e-07 |
| first | 20 | +1 | 13.26 s | **5.39 s** | **0** | 0 | 11 | 24 | 24 | 0:24 | 1.2e-07 |
| first | 21 | −4 | 18.16 s | **5.39 s** | **0** | 0 | 6 | 24 | 24 | 0:24 | 1.2e-07 |

Read it this way:

* **Every crawl rung is affected, 16 through 21; the coherent anchor is not.** At floor + 3 dB
  the shipped receiver delivered 1–14 of 24 in steady state and **0 of 24** on the first burst
  after a command. The fixed receiver delivers 24/24 everywhere the genie does.
* **The falsifiers did not fire.** In `first`, all 168 `pre` losses were ceiling stops before
  the burst's end — a median 8.5–41.0 s early. `ceil` alone is identical to `pre` on every
  `steady` seed (0 discordant, 7 points). Rung 8 is identical across all four receiver arms on
  every seed in both scenarios. Both fixes are needed in `first`: `ceil` alone reaches only
  3–17/24, because the onset defect remains once the window is long enough to hold the burst.
* **No window raised** in this sweep: under fading at these SNRs the tracker never held the
  carrier past the arena. The overrun needs a steady carrier; it reproduces in a clean
  handshake and is pinned in `test_a_strong_rung_19_frame_after_the_command_no_longer_overruns_the_arena`.

## The fix (defect fix — restores stated intent; no wire, ladder or turn-timing change)

Both in `arq/streaming_rx.py`, both receiver-only, both with a `False` switch kept for the paired
A/B (`robust_onset_blind`, `commanded_ceiling`, default `True`).

1. **`StreamingReceiver._onset_is_blind()`**: when any rung in the window's decode plan
   (`AdaptiveLink.rx_pass_plan`, the passes `receive` is about to run) is a robust rung, the
   coherent onset is not used and the span takes R5(b)'s whole-buffer fallback (idle: the
   carrier edge, as before). A coherent-only plan is untouched.
2. **`commanded_listen_floor_s(link, sess)`**: in session, the window's ceiling is at least one
   frame of `rx_rung` plus the turnaround and `listen_guard_s` — the terms `_listen_for` prices,
   read at capture time, when the command is known. Applied in `capture_burst`, and in the
   station's `--legacy-rx` record (`station_v0_03.py`), which had the same under-pricing.
   One frame, not a burst: a robust rung carries one frame per burst, and a coherent burst is
   visible to the tracker, which holds the ceiling open while its carrier is up.

`arq/turn.py` is **not** edited. The root cause of mechanism 2 is ordering in `absorb_window` and
the transmit-time recording of the command; fixing it there would re-price the action, which
touches the turn protocol and the T1 window arithmetic. The receiver-side floor closes the
defect without that. Moving the fix to its root is recorded as an option below.

Costs, measured:

* **Receive CPU** in a crawl window rises by the whole-buffer decode versus a trimmed one —
  bounded by R5(b), the path every non-confident window already takes. Not timed here (a ratio
  on this machine bounds nothing for the Pi).
* **Latency in `first`**: the fixed window closes a median **0.85–0.98 s** after the burst ends
  (it now resolves at the commanded floor), against 5.4 s total before — which was a loss.

## Not fixed: every crawl turn waits for its ceiling (design, options only)

With the tracker blind, nothing triggers a speculative decode, so a crawl window resolves only
at its ceiling. In `steady`, the fixed receiver decodes 24/24 but closes a median
**+11.97 s (rung 20), +12.95 (16), +15.67 (21), +21.20 (19), +22.36 (17) and +36.36 s (18)**
after the burst ends. The responder's recovery ceiling is 1.75× its priced burst by design (the
seize asymmetry, `TurnSession._recovery_listen`), so the reply keys roughly 0.75 of a frame late
on every crawl turn. That roughly doubles the crawl turn cycle. The pre-fix receiver had the
same latency, and lost the burst as well.

Options (owner gate — turn timing and burst-end detection are design):

* **O1. A scheduled speculative decode at the expected burst end.** At `reply_at` + one
  `rx_rung` frame + tail guard, decode even with no carrier drop; resolve on `end_of_turn`.
  Baseline: the v4 announced-count stop already does this for coherent bursts; a robust burst
  is one frame, so the count is known. Cost: one extra decode per crawl window; a late-keying
  peer (PTT jitter > guard) falls through to today's ceiling. Needs `reply_at` as the anchor,
  not the blind tracker's `up_elapsed`.
* **O2. A crawl-family burst detector** (non-coherent tone-energy or the split-baud
  acquisition metric) feeding the carrier tracker and the onset. Restores both energy edge and
  localization for crawl windows. Cost: new detector, per-poll CPU on a Pi, and calibration
  against a noise control (T7's rule: the argmax always returns something).
* **O3. Fix mechanism 2 at its root.** Re-price the action after `transmit` records the
  command, or have `absorb_window` price from the report it is about to key. Makes the
  receiver-side floor redundant and reaches the legacy path by construction. Touches
  `arq/turn.py` (another agent's file) and the T1 arithmetic tests.
* **O4. Leave it.** Accept ~0.75 frame of reply latency per crawl turn.

## Did the simulators model any of this?

No — so every C/H verdict on crawl rungs was measured without both defects.

* **`arq/protosim.py`** replays a per-rung PER model with no audio. Its own docstring lists
  "the streaming receiver's carrier tracker" as not modelled. Neither the onset nor the
  ceiling is represented.
* **`arq/wallclock_sim.py`** never runs `StreamingReceiver` on crawl bursts. Its robust path
  (`robust=True`) closes at the scheduled peer burst end and decodes a full-window capture
  (`_close_and_decode_robust`). It accepts any emission that *starts* before the ceiling
  (`t_start < ceiling_close`) and extends to its end. That assumes the tracker the real
  receiver does not have at these SNRs.
* So the crawl-rung delivery figures in C1/S2, the anchor-pin work and A7's short-frame steps
  all assumed a receiver that decodes every crawl burst the PER model passes, on time. The real
  deployable, before this change, lost most of them at floor + 3 dB and all of the first ones.

## Could the on-air sessions have hit it?

Not the two-station bench sessions of 2026-09-14/15. Per their notes (the project memory's
`ws2-deployable-2026-09-14`, `megatest-2026-09-15-morning`, `fixA-retest-2026-09-14-night`),
they flew coherent rungs 0–8 at roughly +4 to +24 dB@4k. The station keeps only the anchor's
48 kHz rungs unless `--allow-cross-fs` is passed, so no crawl rung could be keyed there.

The one-way ionospheric corpus (rungs 16–21 to KiwiSDRs) never went through
`StreamingReceiver`. It was decoded offline by `decode_sounding_session.py`, so its decode
rates are unaffected.

**Who is affected:** any two-way session run with `--allow-cross-fs`. That is the only
configuration in which the deployable keys a crawl rung, and it is the one A3 and every robust
two-way plan assume. The defaults station (coherent-only ladder) is untouched: both fixes are
inert on a coherent plan.

## Tests

`arq/tests` (excluding `test_par_bench.py`) plus `scripts/tests/test_reachability.py`,
single-process, on this change: **1 failed, 1090 passed, 1 skipped, 13 xfailed** (exit 1). The
one failure is `test_robust_only_session_is_byte_identical_after_the_fs_change` (34 → 44
key-downs). It is the test CLAUDE.md T1 already records as deliberately red pending the owner
(S2), and it runs `WallClockSim(robust=True)`, which does not use `StreamingReceiver`.
No reachability row changes: both fixes live in `StreamingReceiver`, already `required`.

## Limits

* `sim` channel (`ccir_moderate`, 8 Hz), one SNR per rung (floor + 3), plus 0 dB on rung 16.
  Not swept down to the floor, where the genie itself starts to fail.
* One frame per burst on every crawl rung, which is what the ladder allows.
* The `first` scenario uses a two-rung ladder `[8, rung]`, so the "previous" price is always
  rung 8's. On the full ladder a command from, say, rung 20 to rung 19 is under-priced by less.
  It is still short whenever the new frame exceeds the old ceiling.
* The latency options were not measured.
