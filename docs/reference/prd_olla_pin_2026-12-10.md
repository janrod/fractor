# The OLLA pin: let clean delivery raise a negative offset, one step per window where it is unidentifiable

Status: merged to `main` 2026-12-11 (owner, "merge both"). Before: OP1–OP3 hold and B1's T1 fires on MPP 15 (2026-12-10 night, [record](../bench_results/olla_pin_rerun_2026-12-10.md)); the fix staged on `merge/night-1210`. Before: falsifiers registered 2026-12-10 20:55, before any run; build on `fix/olla-pin`; the merge and B1's landing are
the owner's. Gate: DECISIONS 2026-12-10, "The OLLA pin: fix it on `main` first, then re-run Step 2b" (owner, from
options). A defect fix: it restores the loop's stated intent ("a non-delivering rung is escapable", "rests at zero
rather than inventing a correction"), which one direction of the rule broke.

## 1. What is broken

`RateController.observe` (`arq/rate_control.py`) moves the outer-loop offset once per frame. Where the offset is
identifiable (one step of SNR lowers the priced row's FER, the waterfall) it moves both ways, `+step·p` on a
delivered frame and `−step·(1−p)` on a lost one. Where it is not (the row is flat, or no row prices the point: the
Doppler unknown or above 0.5 Hz, where no coherent rung has a row), a delivered frame **rests** and a lost one still
steps down `step·(1 − fallback)`, 0.45 dB at the 0.10 fallback. The rest was must-fix 1 of the 2026-09-07 adversarial
review: a clean frame there must not push the offset *above* zero. It also stopped clean frames from lifting a
*negative* offset, so off the waterfall the loop can only move down and the leak (0.4% a frame) is the only way back.

`feed_outer_loop` (`arq/link.py`) bills a window as the burst's announced length less the frames decoded, each frame
one `observe` call, so one faded window can bill 25 losses at once.

Measured (`stack-sim`, [Step 2b record](../bench_results/fast_fading_step2b_2026-12-10.md), MPP 15 seed 8,
byte-identical replay): one faded rung-2 window billed 25 losses at 0.8 Hz and drove the offset from −1.2 dB to its
−10 dB cap; every later burst delivered all its frames on rungs 3 and 13, and the offset climbed by the leak alone to
−7.3 dB over 200 s while the receiver measured +11 to +16 dB. G9″ read 0.473× `main` on that seed and T1 fired on
MPP 15 (1.102× against 1.15). The same one-way loop is pinned as a finding on a static path:
`test_on_the_chain_surface_the_offset_rests_near_minus_three_db` (the top rung's chain row flattens at 2–3% FER, so the
loop rests near −3 dB at +30 dB), whose docstring asks that a fix to it come with this gate. BACKLOG 4l found the
same shape through a missing Doppler (2026-11-26: "the loop only backs off and never steps up").

## 2. What the incumbents do (the research step)

- **Mercury** (`open-source`, `mercuryv2` at `dee652f3`, 2026-10-10, the last tree with its stop-and-wait OLLA, read
  2026-12-10; the branch has been carousel-only since `6d8d2ccb`): `arq_olla_update` (`arq_protocol.c:289`) moves the
  offset `+0.43` dB on a first-try success and `−1.0` dB on a failure (target first-try FER 0.30,
  `ARQ_OLLA_STEP_UP_DB = DOWN·T/(1−T)`), clamped to [−20, +3] dB (`arq_protocol.h:426–450`). No rest and no leak.
  Its header says the offset is held down after a failing mode "until clean delivery at the lower mode raises it
  again". One update per first-try frame, and in stop-and-wait one frame is one ACK cycle.
- **VARA** (closed; `prior_art_arq.md`): ACK2 / ACK3, one go-faster or go-slower per cycle.
- **PACTOR** (closed; `prior_art_arq.md`): speed-level counters stepped per cycle (CS4/CS5).

Every incumbent updates once per ACK cycle, and every one lets clean delivery climb back.

## 3. The change

Baseline copied: Mercury's two-sided update where the offset cannot be identified, and the incumbents' one update per
cycle. Improvement kept: the frame-weighted update on the waterfall (unchanged), and no positive offset invented
off it (must-fix 1 stands, where Mercury allows +3 dB).

1. **Recovery.** Where the offset is not identifiable, a delivered frame lifts a negative offset by
   `step · olla_target_fer` (0.05 dB), never past zero; at or above zero it rests as today. A lost frame is unchanged.
   At the fallback target the two balance at FER 0.10, Mercury's arithmetic at Fractor's target.
2. **One step per window.** Where the offset is not identifiable at the window's first frame, the window's net move
   (frames and leak) is clipped to `±olla_step_db` (0.5 dB). On the waterfall a window still moves frame by frame.
3. **An instrument** (ungated): the station's `rx` log record carries `olla_db`, the offset after the window.

No wire, ladder or constant changes. Two pinned findings flip and are re-pinned in the same commit:
`test_on_the_chain_surface_the_offset_rests_near_minus_three_db` (now near zero) and
`test_an_error_floor_deepens_the_resting_offset` (a floor at the target rests; one well above it backs off).

Cost side: a rung that keeps failing off the waterfall is escaped at 0.5 dB a window instead of up to 0.45 dB a frame,
so the dead-rung ledger and the S2 fade walk carry more of a sudden collapse; a session whose report reads high off
the waterfall stays over-priced longer. OP1 is the measurement that would show either.

## 4. Falsifiers (registered before any run)

Lockstep `stack-sim` on the Mac mini, four lanes, one `.env`, the research tree `3139c972` with the fix
cherry-picked; Step 2b's cells, payloads, caps and driver: WGN 5/10/15/20/30 at seeds 1 and 5–8, MPG `good` and MPP
`poor` 5–20 and MPP 15/20 at 3 kB at seeds 1–8. Arms: M′ (`main` with the fix, switches off) and G′ (G9″ with the
fix). Old `main` is Step 2a″'s and Step 2b's runs on the same machine (`c_main`, `x_main`).

| id | the measurement | fires when |
|---|---|---|
| OP1 | M′ against old `main`, each cell summed over its seeds | any cell below 0.97×, or the geometric mean over the 15 cells below 0.99× |
| OP2 | every M′ and G′ run | any run invalid, not bit-exact, or capped |
| OP3 | G′ against M′ on MPP 15 seed 8 (the traced seed) | below 0.80× (it read 0.473× before the fix) |
| T1–T3 | B1's PRD §7.1 by its letter, G′ against M′, seeds 1–8 summed | T1: MPP 15 or MPP 20 below 1.15×; T2: any cell below 0.95×; T3 is OP2 |

If OP1 fires the fix does not merge as built and the firing cell is traced first. If OP1–OP3 hold and T1–T3 fire,
B1's landing call gets the reading as it is; the bars do not move.

Unit tests (`sim`, in the same commit as the code): after a window billing 25 losses of 27 at 0.8 Hz the offset moves
at most 0.5 dB; from −1 dB, four clean 9-frame windows at 0.8 Hz bring it above −0.5 dB; a clean run from zero at an
unpriceable point stays at zero (must-fix 1).
