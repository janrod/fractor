# PRD — a detection decodes at every end the peer can key (plan phase B5)

**Status: Built and merged 2026-11-25** (falsifier 4 traced, [record](../bench_results/b5_trace_2026-11-25.md)). Approved 2026-11-25 as written (owner GO; build on `rx/frame-driven-step12`, falsifiers 1–3 offline first, then the bench-b grid and the weak re-fly at 28.580 MHz).** Research and falsifiers written before any build. Plan phase B5
([plan](frame_driven_completion_plan_2026-11-23.md)); owner 2026-11-25: fix before the merge.

## 1. The defect, traced

On the weak re-fly ([record](../bench_results/frame_driven_phaseE_refly_2026-11-25.md)), 3 of 95 replayed windows
resolve a robust control frame 7.8–31 s after it is off the air: s300 initiator window 10 (a KEEPALIVE), s301 initiator
window 5 (a KEEPALIVE), s304 responder window 6 (a DISCONNECT). Every replay with unlimited CPU is as late, so the cause is
the schedule, not the machine. The crawl detector run offline on each window's audio, with its trace on, detects every
one of the three frames at its true start (statistic 0.84–0.91 against the 0.63 threshold of the 192-symbol preamble):
the detector is not the limit. Three scheduling rules in `arq/streaming_rx.py` are:

| rule | where | what it does | which window |
|---|---|---|---|
| H-ceil (2026-10-19, default-on 2026-10-21) | `_expected_end_candidates` | an in-session window that does not expect control keeps only the commanded rung's geometry, so a control frame the peer keys instead (rung 5, 17.7 s) is decoded at the data rung's end | s301 (rung 14's 42.8 s end), s304 (rung 7's 25.6 s end) |
| a miss drops the detection | `crawl_sched.pop(ident)` after a failed span decode | the detection's remaining candidate ends are discarded with the first miss | s300 |
| same start, another length, in session | `_crawl_schedule` | a second detection at the same start (the nested 48/192/384-symbol correlators all fire on one preamble) is suppressed as a re-crossing; the best-scoring replacement (H-idle part 2) applies only to idle windows | s300 (L48 0.85 kept, L192 0.84 suppressed; the frame had a 192-symbol preamble) |

The `own` arm (B3 option B) decodes reply shapes from the predicted reply start; replayed on the same 95 windows it hears
the same frames as `dack`, cures 2 of the 3 (43.7 → 20.6 s, 26.5 → 20.5 s) and costs 1.66x the decode CPU (403 against
243 s), so it is not the fix.

## 2. Research: what the incumbents do

Every incumbent finds a frame's start from its own preamble and its end from the frame's known length
([prior art](prior_art_arq.md), "Nobody guesses at turnaround timing"; "How fast the incumbents answer"). ARDOP's leader
carries the frame type, so the receiver knows the length before the payload (`pflarue/ardop` `e27af04`,
`src/common/SoundInput.c`: after the frame sync the state is `AcquireFrameType`, line 955, decoded by
`Acquire4FSKFrameType()`, line 993, before the payload); Mercury decodes every chunk on always-on decoders. A Fractor robust preamble does not name the frame type: one
192-symbol preamble opens a rung-5 control frame (17.7 s), a rung-7 frame (25.6 s) or a rung-14 frame (42.8 s). So the
receiver cannot know the end from the preamble alone; the incumbents' rule, transposed, is to decode at each end the
peer can key, earliest first, until one decodes. H-ceil's own premise ("the known length of the mode the peer was told to
use") holds for DATA but not for the control frames a peer keys instead (KEEPALIVE, ACK, DISCONNECT on the control rung).

## 3. Solution

1. **The candidates a session can receive.** In an in-session window H-ceil keeps the commanded rung's geometry **and**
   every robust control geometry the peer can key into this window (`AdaptiveLink.reply_shape_entries`' `ctl` entries);
   it still drops the other data rungs' geometries, which was its purpose (gate 12's budget not spent on shorter data
   geometries while the commanded frame is on the air).
2. **A miss moves to the next end.** A failed span decode removes only that candidate; the detection's later ends stay
   scheduled, earliest first, inside `CRAWL_DETECT_MAX_DECODES`.
3. **Same start, another length.** In session as in idle, a detection of another preamble length within
   `SAME_START_S` of a scheduled one is the same preamble seen by a nested correlator: it is scheduled as its own
   detection, from its own start, not suppressed (corrected 2026-11-25, owner, `b13daa3`: merged into the first detection
   at that one's start, it decoded 0.45 s early whenever the first was an early provisional; stack-sim wgnm2 s1). Re-crossings away from the start stay suppressed
   (the 2026-10-06 measurement behind that rule is about payload re-crossings later in a long frame).

Baseline copied: decode at the known end of each frame the peer may key (every incumbent). The improvement: none
beyond restoring the rule; the cost is up to two extra robust decodes in a window where a control frame or a nested
correlator is in play, bounded by the existing cap. No wire change. It forecloses nothing. A new failure mode to watch:
an earlier control-geometry decode over a still-arriving data frame, which fails and costs one decode (no frame lost:
the data rung's end stays scheduled).

4. **Rule 4, added 2026-11-25 (owner, after falsifier 1's first read).** A detection that outscores a scheduled one of
   another preamble length by `OUTSCORE_MARGIN` (0.1) is its own burst in session as in idle (the 2026-11-11 rule, idle
   only until now): s300's false alarm (L384, 0.598 against 0.594) at 1.4 s held a 45.8 s span and suppressed the true
   L192 preamble at 13.7 s (0.839) inside it. Rules 1–3 cured s301 (43.7 → 18.7 s) and s304 (26.6 → 18.8 s) offline, each
   at its frame's off-air end; the falsifiers are unchanged.

## 4. Falsifiers (written before any build)

Offline read 2026-11-25 ([record](../bench_results/b5_offline_2026-11-25.md)): 1 holds, 2 fires as written on one gained frame (no window loses one), 3 holds (1.065x). Bench 2026-11-25 ([record](../bench_results/b5_bench_2026-11-25.md)): 5 holds (robust p95 0.33 s, no overlap). Falsifier 4, the bench-b grid, running.


1. **The three windows** (offline, the 2026-11-25 dumps, unlimited CPU): wrong if any of s300 init 10, s301 init 5, s304
   resp 6 resolves more than 2.0 s after its frame's end (the candidate end at which its frame first decodes).
2. **Nothing lost** (offline, the same 95 windows): wrong if any window hears fewer or different frames than the live
   receiver.
3. **CPU** (offline, the same windows): wrong if the summed span-decode CPU exceeds 1.25x the `dack` arm's (243 s, the
   2026-11-25 sweep).
4. **The grid** (stack-sim, the bench-b, the phase C grid, seeds 1–3, against main): F3 as registered (geomean ≥ 0.97,
   every cell's median ≥ 0.95, bit-exact) and F5 (receive CPU per audio second, geometric mean ≤ the `dack` candidate's
   0.713 of main + 0.05); wrong if either fails where the `dack` candidate passes it.
5. **The bench** (the weak leg, 28.580 MHz into the dummies, two sessions, every window dumped): wrong if F1's robust
   clause fails (median ≤ 1.0 s, p95 ≤ 2.0 s) or any overlap exceeds 1 s.
