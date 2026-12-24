# The frame-driven receiver: scorecard and completion plan (BACKLOG 2q, H-rx)

**Status: Done — merged 2026-11-25 (owner; [trace](../bench_results/b5_trace_2026-11-25.md)).** Adopted 2026-11-23 (owner: "plan the work, work the plan"; "we are not in a hurry … engineering
excellence").** The working plan to take the frame-driven receiver from today's candidate to a merge, and the one place
its state is read. The scorecard is updated whenever the candidate changes; evidence stays in the dated records it
links. PRDs: [`prd_frame_driven_receiver_2026-11-22.md`](prd_frame_driven_receiver_2026-11-22.md) (falsifiers F1–F8),
[`prd_coherent_inburst_snr_2026-11-23.md`](prd_coherent_inburst_snr_2026-11-23.md) (S1–S5).

## 1. What it is for, and what is already true

It started with the opening: **every bench session lost its first CONNECT** (0 of 30, 2026-11-21/22), because the
old receiver decoded a coherent CONNECT 4.9–20 s after it ended. On the strong bench path the rewrite fixed it at step
4 (s252–s261: first CONNECT 10 of 10 against main's 0 of 8, opening 5.05 s against 26.5 s) and step 5 (6 of 6, coherent
decode lag median 0.02 s, p95 0.12 s) ([record](../bench_results/frame_driven_bench_2026-11-22.md),
[record](../bench_results/frame_driven_bench_step5_2026-11-22.md)). Everything since has been making sure nothing else
regressed, and fixing what that surfaced. Two parts of the original problem are still open: the current candidate has
not been flown on the strong path, and on the weak path (leg B, below the coherent CONNECT's floor) the first CONNECT
fails on every build, main included.

**The candidate:** `rx/frame-driven-step11`: steps 0–10b, the coherent in-burst SNR as the fallback (first-order fit,
S6 fired on its tails, the owner's call), the followed-burst trigger fix, a confirmed frame's decode ahead of stale
speculative spans (`a2976b0`) and the overflow path that decodes what it keeps (2026-11-23 night,
[record](../bench_results/frame_driven_b1_traces_2026-11-23.md)).

## 2. The scorecard (2026-11-25)

**Where it stands (2026-11-25).** The merge bar is four items (owner 2026-11-25): F6's last cells (done, holds, `deep20` read as no worse than main), the weak-leg re-fly with every window dumped (flown; it found two defects, the first fixed in `79544c4` and re-flown, the second to be fixed before the merge, phase B5), the CM5 check (passes with a BACKLOG line, owner) and the merge itself (phase G). A fired check that main shares or that traces outside the receiver is a BACKLOG line, not a blocker (owner 2026-11-25). B4 is parked.

| id | falsifier (as registered) | latest evidence | on the candidate? | state |
|---|---|---|---|---|
| F1 | decode lag: median ≤ 1.0 s, p95 ≤ 2.0 s per family, ten 20 kB bench sessions | strong path (11-24, `dack`) holds; weak re-fly 11-25: candidate robust p95 4.07 s, max 25.45 s (36 windows); fixed `79544c4` median 0.30, p95 0.42, max 8.20 s (16); main p95 8.21 s ([record](../bench_results/frame_driven_phaseE_refly_2026-11-25.md)) | yes (`79544c4`) | holds on the fixed tree; the remaining tail (robust control frames the detector misses near the floor) is phase B5, before the merge |
| F2 | opening: ≥ 9 of 10 on the first CONNECT, median ≤ 30 s | strong path 10/10 (11-24); weak leg 0/6 on 11-25 (main 0/1) | yes | strong holds; weak fires on every build (§4 phase H, after the merge) |
| F3 | regression, re-registered 2026-11-23: paired, 6 seeds a cell, geomean ≥ 0.97, every cell's median ≥ 0.95, bit-exact | phase C on `b8771b4`, 66 pairs: geomean 0.992, all bit-exact; wgnm2 median 0.941 ([record](../bench_results/frame_driven_phaseC_grid_2026-11-24.md)) | yes | **fires** on wgnm2: the rung 8/10 upshift taken on 2 of 6 seeds against main's 5 of 6 (p = 0.24), the same SNR readings; the rate selector at a boundary (WS-C), not the receiver ([traced](../bench_results/frame_driven_phaseC_traces_2026-11-24.md)) |
| F4 | ourselves: no frame from our own key-down; no overlap > 1 s outside a named recovery | weak re-fly 11-25: candidate and fixed hold, main fires (4.55 s); phase C's one 2.35 s overlap (mpg5 s5) and B3's one (mpp10 s1, the slow final decode main shares) | yes | holds on the bench; the stack-sim overlaps are shared with main (BACKLOG) |
| F5 | CPU per second of audio ≤ main's, idle or in session | phase C, 66 pairs: geomean 0.815; mpg10 1.15, wgn0 1.20, mpg5 1.04 ([record](../bench_results/frame_driven_phaseC_grid_2026-11-24.md)) | yes | **fires** on three cells |
| F6 | deep (−15/−20 dB, 3 kB) and the fading campaign deliver; deep ≤ 1.1x main | bench-b 11-24/25, seeds 1–2: every cell delivers bit-exact but `deep20`, which no build delivers (main included); `deep15` 20.4 vs 20.0 bps | yes (`f01733c`) | holds (`deep20` as no worse than main, owner 2026-11-25) |
| F7 | coherent presence ≤ 1% misses at or above the floor; ≤ 1 false alarm/h | re-run on `b8771b4` (2026-11-24): worst cell at or above the floor 0.4% (`moderate` +2), no off-frame fires, 0 confirmations on 40 h of AWGN ([record](../bench_results/frame_driven_presence_b8771b4_2026-11-24.md)) | yes | holds |
| F8 | every mechanism of step 0's 58-row audit has a test or a stated reason | close-out 2026-11-23 night (audit §14): every row a named test or a reason, two defects found and fixed on the way (1.2); 5.5 open (silent windows still run behind real time on speculative decodes) | yes | **fires** on 5.5 until B3 |
| S1 | in-burst SNR vs gap on AWGN: median ±0.3 dB, p90 ≤ 1.0 dB | refit (`95f60cc`), seeds 9–16, both paths: +0.01…+0.21 dB | yes | holds |
| S2 | re-registered: fading median(in-burst) − median(gap) ±0.5 dB, p90 ≤ 2.5 dB, every cell | refit, seeds 9–16: fires on `moderate` rungs 0–2 (+0.56…+0.63 dB). Per-frame truth (noiseless rerun, `e3cc28c`): the gap estimate is within −0.03…+0.08 dB of truth, p90 ≤ 0.26; in-burst −0.17…+0.41, p90 ≤ 0.92; gap closer on 25 of 27 cells | yes | fired; per the registration the in-burst value becomes the fallback (gap withheld), owner's yes pending, with a fallback falsifier against truth on seeds 17–24 |
| S3 | missing reports ≤ 5% of windows with a coherent frame | offline replay: 13 of 13 recovered on 54 windows | no (prototype) | evidence favourable; owed on the built receiver |
| S4 | the grid: mpp15 s2 no longer below 0.95x main, no new cell fires | — | no | owed (with F3) |
| S5 | coherent receive CPU ≤ +2% | microbenchmark worst case (asked every frame) +7.5–8.9% on rungs 3/12, noise ~3%; lazy, once a window | yes | owed at session level |
| D1 | real-HF decode identity: the candidate decodes every frame main does (20 m corpus) | 80 / 80 station-arm frames, 62 / 62 bare, none lost or gained; gate 246 / 246 ([record](../bench_results/frame_driven_phaseD_realhf_2026-11-23.md)) | yes (kernels) | holds |
| D2 | real-HF in-burst SNR on frame 0 against the gap: median ±0.5 dB, p90 ≤ 1.0 dB | 17 frames: −0.83 dB, p90 3.37 dB; the gap a weak stand-in for truth on KiwiSDR captures | yes | **fires** (beside S6, the owner's fallback call) |
| G4 | real time on a Pi 5 | CM5 11-25: idle 11 of 11, max 0.327 of real time; in session (s298's windows at wall speed) median 0.290 on `79544c4`, one window 1.26x (the robust decoder on three undecodable frames) ([record](../bench_results/frame_driven_phaseF_cm5_2026-11-25.md)) | yes (`79544c4`) | passes for the merge with a BACKLOG line (owner 2026-11-25) |

## 3. How every measurement is taken (the rules this plan runs on)

- A falsifier is written before its run, and a re-registration is the owner's; a fired falsifier is reported as fired.
- A run counts only with zero late blocks, zero underruns and a key-down; void runs are listed, never scored.
- Comparisons are paired and back to back on one machine at matched power: candidate and main per seed, six seeds a
  cell. A single seed moves 20–41% on a timing shift alone.
- Every driver records the machine's power state (`pmset -g batt`, Low Power Mode) in its log header and refuses to
  start a CPU comparison on battery.
- One lane per machine; no analysis or tests on a machine running a lane; the Mac mini is for offline CPU work (its
  `coreaudiod` load voids real-time runs).
- Every new tool decodes a known-good input before its output is believed.
- The blast radius runs once, on the exact tree to merge, on an idle machine.

## 4. The plan

| phase | work | machine | needs the owner | exit |
|---|---|---|---|---|
| **A** | the in-burst estimate's first-order (value + slope) block fit; S1–S2 on seeds 9–16, both paths | laptop | — | S1–S2 hold, or the fallback use returns to the owner |
| **B1** | the open traces: F5's CPU (1.10x, matched); F4's s275 overlap; mpg10 s1's lost burst-tail frame; mpp15 s2's burst window held 0.9 s. Done: mpg5 (rung 13's floor at the cell's SNR, a WS-C item; not the receiver) | laptop (logs) | — | each a named cause, a fix with its test, or a stated reason |
| **B2** | F8: close step 0's audit against the candidate, row by row | — | — | every row a test or a reason |
| **B3** | silent windows behind real time on speculative decodes (audit 5.5): GO 2026-11-24 on B with C, A as the baseline ([PRD](prd_speculative_decode_bound_2026-11-23.md)); built on `rx/frame-driven-step12` behind `--shape-decode` (off). Offline over 491 dumped windows: no frame lost, silent fading decode CPU 0.41 (bar 0.5); A loses none either, 0.24 ([record](../bench_results/shape_decode_offline_2026-11-24.md)). Falsifier 4 on the bench-b (seeds 1–3, owner: the slower machine decides) **fires for both arms** on F5 and the 10 s overrun clause (`dack` also F3 on mpm10); against the base both cut CPU (0.795 / 0.713 of main) and overrun; each adds one overlap, the slow final decode (8–9 s on fading) exposed once the peer's window closes on time ([record](../bench_results/shape_decode_grid_2026-11-24.md)). Next: the owner's choice | laptop, bench-b | the choice of arm | falsifier 4 read for both arms |
| **B4** | the final decode bounded by the reply slot (the slow final decode under B3's one overlap, main's too; 8–9 s on fading on the bench-b, ~36 s on a Pi): SP-3's per-window turbo budget ported to the frame-driven receiver ([PRD](prd_final_decode_budget_2026-11-24.md); GO 2026-11-24, built behind a switch after the s285 trace; a merge blocker only if F shows it breaks real time) | bench-b, CM5 | — | falsifiers 1–5 of the PRD |
| **B5** | robust control frames the detector misses near the floor (the weak re-fly 2026-11-25: two KEEPALIVEs decodable 12 and 25 s into their windows heard 20–31 s later; `dack` keeps no decode at a control frame's end; main shares the class on this path, shorter): owner 2026-11-25, fix before the merge; traced to three inherited scheduling rules, not the detector ([PRD](prd_detection_schedule_2026-11-25.md), draft, gate pending), then code and a weak-leg re-fly | laptop, bench | the gate | the gated fix's falsifiers, then F1 on the weak leg |
| **C** | the formal stack-sim verification on the candidate: F3 (11 cells × 6 paired seeds), F5 from the same runs, F6 fading (16 cells, with a main arm) and deep (−15/−20 dB), F4 from every run, S3–S5 from harness runs | all three, matched power | — | every row holds, or a fire traced |
| **D** | real-HF replay: the recorded 20 m corpus through the candidate's receiver (decodes vs main's, in-burst vs gap SNR) | Mac mini | — | no decode lost against main; S1's agreement on real channels |
| **E** | the bench: F1–F2 strong path, ten 20 kB sessions (five each way) plus two main controls; the weak leg with both stations seeded to 2.5 s plus a main control; F4 throughout. **Strong path flown 2026-11-24** (`dack`): 10 of 10 bit-exact, first CONNECT 10 of 10 (main 0 of 2), F1 and F2 hold, F4 fires once (s285, a 10.4 s final decode, B4's target; its 24 of 25 failed slots traced to a 12.1 ms slip in the audio stream mid-burst that the receiver's rigid slot grid cannot follow, the side open, [trace](../bench_results/s285_trace_2026-11-24.md)) ([record](../bench_results/frame_driven_phaseE_bench_2026-11-24.md)); the weak leg flown 2026-11-24 (28.580 MHz, seeded 2.5 s): 5 of 5 delivered, F4 holds, F1 fires on three robust control frames decoded 8.1 s after their end, a trace owed ([record](../bench_results/frame_driven_phaseE_weak_2026-11-24.md)); **re-flown 2026-11-25 with every window dumped** (s298–s304, 7 of 7 delivered): defect 1 (the detected-ACK search re-searched the window) fixed in `79544c4` and re-flown (F1 holds, p95 0.42 s), defect 2 phase B5 ([record](../bench_results/frame_driven_phaseE_refly_2026-11-25.md)) | both rigs | the radios | F1–F2 hold on the candidate |
| **F** | G4: the Pi 5 real-time loop on the candidate; the Pi 4 for the record. **Run 2026-11-25 on the CM5**: idle holds; in session one window 1.26x on `79544c4`, passed for the merge with a BACKLOG line (owner) ([record](../bench_results/frame_driven_phaseF_cm5_2026-11-25.md)) | Pi 5, Pi 4 | power the Pis | the Pi 5 keeps up |
| **G** | the merge: blast radius once; RESULTS, ARCHITECTURE, BACKLOG, LESSONS; the release qualification lines touched | idle machine | the merge decision | merged |
| **H** | the weak-path opening (after the merge): how the incumbents connect below the coherent floor (ARDOP and VARA connect on their most robust mode), a PRD | — | the gate | PRD gated |

Order: A, then B1–B2 and C together (C's runs need no code change from B1–B2 unless a trace finds a defect, which
restarts C on the new candidate), D beside C, then E and F, then G. B3 and H are designed in parallel and land as
their own changes.
