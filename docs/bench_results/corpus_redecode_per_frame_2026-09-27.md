# The on-air corpus re-decoded per frame

**Evidence class:** `real-HF`. Every keyed session under `results/active_sounding/` (67 with a
`decodes.json` when this ran; 60 keyed at least one block) re-decoded with the per-frame scorer
of `15b6971`. Diffed block by block against the stored `decodes.json` (kept beside each as
`decodes_v1.json`) and against the pre-fix decoder re-run today. Aggregated by
`scripts/validation_table.py`, which now reports blocks, frames and receiver-sessions side by
side.

## What was wrong

Before `15b6971`, `decode_sounding_session.py` called `receive_burst(audio, 1)` once per keyed
block. A coherent block decoded only its first frame. A robust block is `repeats` separate
key-downs, and it was scored by whichever frame the single acquisition locked onto. Every
published decode count and rate was therefore a count of blocks with *one tried frame*.

## Integrity checks, before any number

* **No drift.** Re-running the pre-fix decoder today reproduces every stored block outcome
  (0 differences across 844 attempted blocks). Every change below is the scorer, not the
  receiver chain.
* **The published counts reproduce exactly** from the stored files: rung 16 58/244, 19 25/178,
  18 8/27, 17 5/28, 7 4/40, 8 1/88, 20 2/16, 21 3/19 over the 63-session corpus.
* **The published 9:0 (p = 0.0039) pairing in `rung19_floor_2026-09-23.md` does not reproduce**
  from those same files. Paired per (session, receiver, drive) they give 24:3; paired per
  (session, receiver) they give 17:0. Its unit was never recorded. Both alternatives are more
  significant than 9:0, so the conclusion it supported is not weakened. The figure itself cannot
  be regenerated, though.

## Three defects the re-decode exposed

1. **Two blocks stopped decoding, and they are threshold effects, not a regression in kind.**
   `20260922T215927Z loganlake_bc` rung 16 (drive 0.35) and `20260923T001042Z daegu` rung 16
   (drive 0.05). The second is the old rung-16 depth record, −16.4 dB@4k. In both, the per-frame
   window acquires within 2–5 ms of where the whole-block acquisition did. The decode then flips
   with that shift: daegu's frame 1 decodes at a ±1.0 s window margin and fails at ±0.5 s and
   ±2.0 s. A third case lost a frame inside a still-decoding block (`104319Z taiwan` rung 20,
   frame 1). **Scorer jitter, measured.** Re-scoring every robust multi-repeat block at margins
   0.25/0.5/1.0/2.0 s plus the old whole-block pass moves rung 16 between 156 and 158 frames,
   rung 19 not at all (67), and rung 20 between 3 and 5, with 7 frames in the union. A 96-bit
   exact match cannot be chance, so a frame decoded under *any* variant is real evidence. The
   right scorer is the union. The ±0.25 s margin loses frames outright, which puts the capture
   clock's offset at a few hundred ms. **Fix for `decode_block` (not applied here — the
   coordinator's file):** keep the per-window pass, and also try ±1.0 s and ±2.0 s windows and
   the whole-block `receive_burst(audio, 1)`, OR-ing the matched frame indices.
2. **Thirty attempts were never in the recording.** `block_audio` computes
   `lo = max(0, offset)`, so a block keyed *before* the recording started is clamped to sample 0
   and decoded from the wrong minutes. The coverage check measures slice length, not whether
   the slice is the keyed window, so it passes. Thirty blocks (28 in the 63-session corpus) were
   scored `no_decode` when they should have been `window_outside_recording`. Examples:
   `20260923T101736Z newzealand_9212km` (all four rungs, keyed 170–430 s before its recording
   began) and `20260923T113919Z france_9996km`, whose only file was recorded three hours after
   the session. None of the 30 decoded, so only denominators move. **Fix:** in `block_audio`,
   return `(None, msgs)` when the recording covers less than `MIN_COVERAGE` of
   `[key_on, key_on + airtime]` itself, not of the guarded slice. The corrected columns below
   apply exactly that rule.
3. **The CW-ID control has false negatives, so it cannot veto.** In `20260927T005105Z` the
   Philippines decoded rung 16 **4/4 frames** while its CW ID read "not heard" at both ends
   (z 0.1 / 1.6). Across the 16 receiver-sessions carrying an ID, 6 heard it. "Heard" is
   evidence of reception. "Not heard" is not evidence of silence.

A fourth, smaller one: the decoder stores `snr4k_inburst_db` only for the **first decoded
frame**. So a block's reported depth depends on which frame the scorer reached first. The same
frame (`104319Z taiwan2` rung 20, frame 1) reads −6.3 dB under the old window and −3.6 under the
new one. Recommend a per-frame `frames_snr4k` list.

## Per rung: old against new

The 63-session corpus of 2026-09-23 is what every published figure used.
"Window-corrected" drops the defect-2 blocks. "Union" is defect 1's scorer.

| rung | floor | blocks, published | blocks, per-frame | blocks, window-corrected | frames, per-frame | frames, window-corrected | frames, union (corrected) | rx-sessions old → new (corrected) |
|---|---|---|---|---|---|---|---|---|
| 0 | +12 | 0/24 | 0/24 | 0/23 | 0/72 | 0/69 | 0/69 | 0/17 → 0/17 |
| 1 | +16 | 0/9 | 0/9 | 0/9 | 0/27 | 0/27 | 0/27 | 0/3 → 0/3 |
| 2 | +12 | 0/19 | 0/19 | 0/19 | 0/57 | 0/57 | 0/57 | 0/13 → 0/13 |
| 3 | +6 | 0/13 | 0/13 | 0/13 | 0/52 | 0/52 | 0/52 | 0/7 → 0/7 |
| 4 | +3 | 0/48 | 0/48 | 0/45 | 0/163 | 0/148 | 0/148 | 0/39 → 0/39 |
| 5 | +12 | 0/9 | 0/9 | 0/9 | 0/27 | 0/27 | 0/27 | 0/3 → 0/3 |
| 6 | +8 | 0/19 | 0/19 | 0/19 | 0/57 | 0/57 | 0/57 | 0/13 → 0/13 |
| 7 | +2 | 4/40 (10%) | 4/40 | 4/38 (11%) | 28/367 (8%) | 28/358 (8%) | 28/358 | 4/32 → 4/32 |
| 8 | 0 | 1/88 (1%) | 1/88 | 1/84 (1%) | 4/482 (1%) | 4/466 (1%) | 4/466 | 1/70 → 1/70 |
| 9 | −18 | 0/11 | 0/11 | 0/9 | 0/11 | 0/9 | 0/9 | 0/9 → 0/9 |
| **16** | −11 | **58/244 (24%)** | 67/244 (27%) | **67/235 (29%)** | 156/613 (25%) | **156/590 (26%)** | 158/590 (27%) | 48/143 → **52/143** |
| 17 | −17 | 5/28 (18%) | 5/28 | 5/26 (19%) | 6/37 (16%) | 6/35 (17%) | 6/35 | 5/26 → 5/26 |
| 18 | −20 | 8/27 (30%) | 9/27 (33%) | 9/27 (33%) | 10/36 (28%) | 10/36 (28%) | 10/36 | 8/27 → 9/27 |
| **19** | −11 | **25/178 (14%)** | 30/178 (17%) | **30/175 (17%)** | 67/471 (14%) | **67/463 (14%)** | 67/463 | 19/82 → **22/82** |
| **20** | −2 | 2/16 (12%) | 3/16 (19%) | 3/15 (20%) | 4/32 (12%) | 4/30 (13%) | **7/30 (23%)** | 2/15 → 3/15 |
| **21** | −7 | **3/19 (16%)** | 9/19 (47%) | **9/18 (50%)** | 12/35 (34%) | **12/33 (36%)** | 12/33 | 3/18 → **9/18** |
| mid-100-m8 | — | 1/4 | 1/4 | 1/4 | 2/12 | 2/12 | 2/12 | 1/4 → 1/4 |
| mid-200-m8 | — | 1/4 | 1/4 | 1/4 | 3/12 | 3/12 | 3/12 | 1/4 → 1/4 |

Totals over the 63-session corpus: **108 → 130 decoded blocks, 292 decoded frames.** With the
four 2026-09-27 flights (67 sessions), rung 16 is 69/246 blocks and 161/618 frames
(window-corrected). The rest of that table is in the generated aggregate below.

**Roster attrition** (63-session corpus): 39/301 → **38/301** receiver-sessions captured nothing.
The one that moved is `france_9996km` in `113919Z`, whose directory later gained a file recorded
three hours after the session. So it is still attrition in substance. Blocks outside a recording
go from **19 → 47** once defect 2 is counted.

**Which unit is the rate.** For a robust rung the **frame** is the trial: each repeat is its own
key-down with its own preamble. For a coherent rung the frame is a trial *given* the burst's one
acquisition. The block is a "did anything get through" unit, and it rises with `repeats`, so it
is not comparable across rungs keyed with different repeat counts. The **receiver-session** is
the conservative "can this path carry this rung" unit. Quote frame rates, and give the block
rate only beside its repeat count.

## Every block that newly decodes

| session | receiver | rung | drive | frames | snr4k (first decoded frame) |
|---|---|---|---|---|---|
| 20260922T215927Z | adelaide | 19 | 0.35 | [1]/3 | −9.0 |
| 20260922T215927Z | fairbanks | 19 | 1.0 | [2]/3 | **−12.9** |
| 20260922T215927Z | fairbanks | 16 | 0.35 | [2]/3 | −13.1 |
| 20260922T215927Z | fairbanks2 | 19 | 1.0 | [2]/3 | **−13.0** |
| 20260922T215927Z | fairbanks2 | 16 | 0.35 | [2]/3 | −13.8 |
| 20260922T215927Z | norcal | 16 | 1.0 | [1,2]/3 | −10.9 |
| 20260922T215927Z | norcal | 16 | 0.35 | [2]/3 | −13.8 |
| 20260922T215927Z | philippines | 16 | 0.35 | [1,2]/3 | −9.9 |
| 20260922T225653Z | chelan_wa | 16 | 1.0 | [1]/3 | −14.0 |
| 20260922T231923Z | daegu | 19 | 0.1 | [0,2]/3 | −11.0 |
| 20260922T231923Z | philippines | 16 | 1.0 | [0,2]/3 | −14.4 |
| 20260922T235549Z | philippines | 16 | 0.12 | [1]/2 | −16.1 |
| 20260923T063009Z | philippines | 19 | 0.8 | [0,1,2]/4 | −9.5 |
| 20260923T064216Z | sweden_8352km | 16 | 0.8 | [0]/4 | −13.8 |
| 20260923T065945Z | philippines | 18 | 0.8 | [0]/2 | −3.5 |
| 20260923T073346Z | tokyo_gnss | 16 | 1.0 | [2]/3 | **−17.6** |
| 20260923T080847Z | taiwan | 16 | 1.0 | [0–4,6,7]/8 | −14.5 |
| 20260923T101736Z | taiwan | 21 | 1.0 | [0]/2 | −4.7 |
| 20260923T101736Z | taiwan2 | 21 | 1.0 | [0]/2 | −4.7 |
| 20260923T103021Z | taiwan | 21 | 1.0 | [0,1]/2 | −2.6 |
| 20260923T103651Z | taiwan2 | 20 | 1.0 | [1]/2 | −6.4 |
| 20260923T104319Z | taiwan2 | 21 | 1.0 | [1]/2 | −2.4 |
| 20260923T104950Z | taiwan | 21 | 1.0 | [1]/2 | +1.9 |
| 20260923T104950Z | taiwan2 | 21 | 1.0 | [0,1]/2 | −5.3 |
| 20260927T010518Z_15m_p11_midladder | taiwan | 16 | 1.0 | [1]/2 | −12.0 |

That is 25 blocks. **Stopped decoding: 2** (defect 1). The union scorer also recovers
`101736Z taiwan2` rung 20 [0] and `103651Z taiwan` rung 20 [1].

## Coherent multi-frame bursts

Every published burst reproduces exactly. One burst is new.

| session | receiver | rung | frames | decoded |
|---|---|---|---|---|
| 20260923T074315Z | philippines | 8 | 4/4 | [0,1,2,3] |
| 20260923T074315Z | philippines | 7 | 4/4 | [0,1,2,3] |
| 20260923T080847Z | taiwan | 7 | 8/8 | [0…7] |
| 20260923T083413Z | philippines | 7 | 12/16 | [0–7, 9–12], losing 8 and 13–15 |
| 20260923T084053Z | philippines | 7 | **4/16** | **[0, 4, 6, 7]**, new, previously counted as one block |

The new 4/16 is a second real-path partial burst, with losses spread through the burst rather
than clustered at its end. It adds evidence that frames fail individually (H5, the SACK
premise), and it does **not** reproduce the "losses cluster late" shape.

Robust repeats, frames per decoded block. Rung 16: 1/1 ×3, 1/2 ×6, 2/2 ×17, 1/3 ×8,
2/3 ×11, 3/3 ×12, 1/4 ×1, 4/4 ×8, 4/8, 7/8 and 8/8 ×1 each. Rung 19: 1/2 ×3, 2/2 ×8, 1/3 ×3,
2/3 ×4, 3/3 ×10, 3/4, 4/4. Rung 21: 1/2 ×6, 2/2 ×3. A decoded robust block is complete only
about half the time.

## Deepest decode per rung, and why it is a weak statistic

| rung | floor | old deepest | new deepest (first decoded frame) | per-frame deepest | where |
|---|---|---|---|---|---|
| 16 | −11.0 | −16.4 (−5.4) | **−17.6 (−6.6)** | −17.6 | `073346Z tokyo_gnss`, 1 frame of 3, scorer-unstable (decodes at ±0.5/±2.0 s, not ±1.0 s). Next deepest: **−16.9** `091917Z taiwan_bv3un`, 3/3 frames, stable |
| 17 | −17.0 | −18.4 (−1.4) | −18.4 | −18.4 | unchanged, single-frame block |
| 18 | −20.0 | −19.5 (+0.5) | −19.5 | −19.5 | unchanged |
| **19** | −11.0 | −10.2 (**+0.8**) | **−13.0 (−2.0)** | −13.0 | `215927Z fairbanks2` / `fairbanks` (−12.9), frame 2 of 3, stable across scorers; one site, two receiver channels |
| 20 | −2.0 | −6.3 (−4.3) | −6.4 (−4.4) | −6.4 | `103651Z taiwan2`, scorer-unstable |
| 21 | −7.0 | −6.8 (+0.2) | −6.3 (+0.7) | **−8.4 (−1.4)** | `103021Z taiwan` frame 1 |

**Within a block the in-burst estimate is noisy.** Across 83 robust blocks with two or more
decoded frames, the range of `snr4k_inburst_db` between frames keyed seconds apart has a median
of **3.1 dB**, a p90 of 7.1 and a maximum of 15.7. A "deepest decode" is the minimum over draws
of that estimate. Scoring more frames draws more times, so the record deepens mechanically. The
−16.4 → −17.6 move on rung 16 is therefore **not new depth evidence**. Rung 19's move is a
different kind: it goes from never below floor to 2.0 dB below it, on a frame the old scorer
never looked at.

## Paired statistics, re-run

McNemar exact, two-sided. All figures are window-corrected.

| comparison | unit | old | new (per-frame) | union |
|---|---|---|---|---|
| 16 vs 19, whole corpus | block (session, rx, drive) | 24:2, p = 1.1e-5 | **25:1, p = 8.1e-7** | 26:0, p = 3.0e-8 |
| 16 vs 19, whole corpus | frame j of each block | — | 48:5, p = 7.1e-10 | 49:4 |
| 16 vs 19, whole corpus | rx-session | 17:0, p = 1.5e-5 | 16:0, p = 3.1e-5 | — |
| 16 vs 19, P6b five runs | block | 5:0, p = 0.0625 (n = 15, not 16) | **5:0, p = 0.0625** | 5:0 |
| 16 vs 19, P6b five runs | frame | — | 10:0, p = 0.0020 | 10:0 |

**The right unit for a paired rung comparison is the block pair at identical (session,
receiver, drive).** Same path, same commanded power, keyed back to back. Frames inside a block
share a path and a few minutes, so a frame-level McNemar counts correlated trials as independent
and overstates significance; quote it only as descriptive. The receiver-session unit is the
conservative bound.

## P6b's five-run series: the ordering claim changes

Sessions `101736Z`, `103021Z`, `103651Z`, `104319Z` and `104950Z`, rungs 16/19/20/21. The
published "16 opportunities each" is **15**: New Zealand's four blocks in `101736Z` were keyed
170–430 s before its recording began (defect 2).

| rung | floor | published | blocks, corrected | frames, corrected | frames, union |
|---|---|---|---|---|---|
| 16 | −11 | 13/16 (81.2%) | 13/15 (86.7%) | 24/30 (80.0%) | 24/30 |
| 19 | −11 | 8/16 (50.0%) | 8/15 (53.3%) | 14/30 (46.7%) | 14/30 |
| 21 | −7 | 3/16 (18.8%) | **9/15 (60.0%)** | **12/30 (40.0%)** | 12/30 |
| 20 | −2 | 2/16 (12.5%) | 3/15 (20.0%) | 4/30 (13.3%) | 7/30 (23.3%) |

At block level the ordering by floor depth **breaks**: rung 21 beats rung 19. At frame level it
survives, but rung 19 against rung 21 is 14/30 against 12/30, a tie within noise. What stands:
rung 16 first, rung 20 last. What falls: "orders exactly by floor depth". Rung 21 (−7 floor) did
as well as rung 19 (−11) on this path.

## The walk-back list

Each entry gives the old statement, the new number, and whether the conclusion changes.
Corrections are for the coordinator to apply; none were made here.

1. **`CLAUDE.md` A2, `docs/STATUS.md` l.118–121:** "rung 16 58/244, rung 19 25/178, rung 18
   8/27, rung 17 5/28, rung 7 4/40, rung 8 1/88". **New:** blocks 67/235, 30/175, 9/27, 5/26,
   4/38, 1/84; frames 156/590, 67/463, 10/36, 6/35, 28/358, 4/466. Conclusion unchanged in
   direction (16 > 19), but every rate was a floor. **Replace with:** *"decode rates
   (window-corrected, 63 sessions; frames, then blocks): rung 16 156/590 frames (26%), 67/235
   blocks; rung 19 67/463 (14%), 30/175; rung 18 10/36, 9/27; rung 17 6/35, 5/26; rung 7
   28/358, 4/38; rung 8 4/466, 1/84 (`corpus_redecode_per_frame_2026-09-27.md`)"*.
2. **Same sites:** "roster attrition 39/301 (13%)". **New:** 38/301, where the one change is a
   capture recorded after the session; and 47 blocks, not 19, fell outside a recording.
   Conclusion unchanged. Append *"and 47 keyed blocks fell outside a recording (28 had been
   scored as failures)"*.
3. **`CLAUDE.md` A2, `STATUS.md` l.121–125, `validation_table_regenerated_2026-09-23.md`,
   `two_station_bench_map_2026-09-24.md` l.68/120, `crawl_fer_mid_rungs_2026-09-25.md` l.74,
   `floors_are_declared_on_the_wrong_channel_2026-09-24.md` l.41, `validation_plan_2026-09-26.md`
   V01:** "rung 16's deepest decode is −16.4 dB@4k, 5.4 dB below its floor". **New:** the
   −16.4 frame is scorer-unstable (defect 1). The per-frame record is −17.6 (one frame,
   scorer-unstable); the deepest stable one is −16.9 (`091917Z taiwan_bv3un`, 3/3 frames).
   Conclusion unchanged: rung 16 decodes 5–6 dB below its declared floor. **Replace with**
   *"≈−17 dB@4k, 5–6 dB below its floor (deepest stable decode −16.9, 3/3 frames at
   taiwan_bv3un)"*, plus the caveat that the deepest decode is an extreme of a ±3 dB estimator.
4. **`CLAUDE.md` A2 ("rung 19 still the exception at +0.8"), `STATUS.md` l.122–125 ("rung 19 is
   the exception at +0.8, which is 1.9 dB of real difference"),
   `rung19_floor_2026-09-23.md` l.28–30 ("the only robust rung that has never decoded beneath
   its own declared floor"), `validation_plan_2026-09-26.md` V01:** **New:** rung 19 decoded at
   **−13.0 and −12.9 dB@4k, 2.0 dB below its floor** (`215927Z` fairbanks/fairbanks2, frame 2,
   stable across scorers). **The conclusion changes:** rung 19 is no longer the exception. Five
   of the six robust rungs have now decoded below their declared floors (16, 17, 19, 20, 21);
   rung 18 sits at +0.5.
   The "1.9 dB of real difference" explanation was built to account for an exception that no
   longer exists. The paired result (item 5) still stands.
5. **Rung 16 vs 19 pairing.** `rung19_floor_2026-09-23.md` "9:0 paired, p = 0.0039, 80
   paired opportunities"; `CLAUDE.md` A2 "Run C 9:1, p = 0.022" and "13 vs 8, discordant 5:0,
   p = 0.0625"; `crawl_fer_mid_rungs_2026-09-25.md` l.37/75, `rung19_floor_on_radios_2026-09-25.md`
   l.15/46, `validation_plan_2026-09-26.md` V02 (9:1). **New, block unit, whole corpus:**
   25:1, **p = 8.1e-7** (receiver-session 16:0, p = 3.1e-5). The 9:0 does not reproduce from
   the stored files under any unit tried. Run C was a hand-counted series and cannot be
   regenerated. The P6b 5:0 reproduces (p = 0.0625, n = 15). **Conclusion unchanged and
   stronger:** rung 16 beats rung 19 as deployed. **Replace** the 9:0 / 9:1 figures with *"25:1
   block pairs at identical (session, receiver, drive), McNemar exact p = 8e-7"*, and keep the
   as-deployed caveat (A4's 0.9 dB transmit deficit).
6. **P6b, `CLAUDE.md` l.65 and `RESULTS.md` l.209:** "16 opportunities each … order decode
   rate exactly by floor depth: 81.2 / 50.0 / 18.8 / 12.5%". **New:** 15 opportunities
   (defect 2). Frames 80.0 / 46.7 / 40.0 / 13.3%; blocks 86.7 / 53.3 / 60.0 / 20.0%. **The
   conclusion changes:** the order is not exact. Rung 16 is first and rung 20 last; rungs 19
   and 21 are indistinguishable. **Replace with:** *"decode rate per frame: rung 16 80.0%
   (24/30), rung 19 46.7% (14/30), rung 21 40.0% (12/30), rung 20 13.3% (4/30, 7/30 under the
   union scorer); 16 first and 20 last, 19 and 21 tied within noise"*.
7. **P6b / `RESULTS.md` l.209:** "rung 20 decoded at −5.2 and −6.3 dB, below its own −2.0
   floor, at two independent receivers". **New:** −6.4 (taiwan2) and −5.8 (taiwan) under the
   new scorer; −6.3/−5.2 were other frames' estimates in the same blocks. Conclusion
   unchanged.
8. **Multi-frame bursts:** `CLAUDE.md` G3 and H5, `STATUS.md` l.88/96/1048, `RESULTS.md`
   l.76, `burst_position_2026-09-23.md`, `coherent_ladder_on_radios_2026-09-24.md` l.80/83,
   `adaptive_alignment_2026-09-27.md`: 4/4, 4/4, 8/8, 12/16. **All reproduce exactly.** Add the
   new partial burst: rung 7 **4/16 [0, 4, 6, 7]** at the Philippines (`084053Z`). That
   strengthens "frames fail individually" and does not support "losses cluster at the end".
9. **`CLAUDE.md` A5:** "Settled 2026-09-23 at full power: local public Kiwis cannot receive
   this station at all", with the coherent rungs 0/15 there. **New:** in that same session
   (`073346Z`), local `tokyo_gnss` recovered one rung-16 frame **bit-exact** at −17.6 dB@4k (1 of
   3 frames, scorer-unstable). The coherent 0/15 stands. **The conclusion changes in wording:**
   local Kiwis can occasionally recover a crawl-rung frame at the bottom of its range; they
   cannot carry the coherent ladder.
10. **`CLAUDE.md` P11, `preamble_floor_per_rung_2026-09-24.md` l.53:** "58 on-air decodes".
    **New:** 67 blocks / 156 frames (63-session corpus), or 161 frames across all 67 sessions.
    Conclusion unchanged.
11. **`payload_bit_pricing_2026-09-27.md` l.121** ("58/244") and
    **`honest_pricing_2026-09-27.md` l.417** ("rung 8 at 1/88"). Replace with the frame
    figures from item 1. Rung 8 is 4/466 frames, all from the one 4/4 burst. No conclusion
    changes.
12. **`validation_table_regenerated_2026-09-23.md`.** Stamp it superseded by this doc. Its table,
    "19 blocks fell outside a recording", "rung 19 remains the exception at +0.8" and "rung 9
    0/10" (now 0/9 once two blocks outside a recording are dropped) all move.
13. **`CLAUDE.md` A2's hand counts** ("20 bit-exact decodes", "38", "44 decodes"). These are
    block counts from logs and predate the corpus. Leave them as history, and do not compare
    them with frame totals.

## Generated aggregate

`python scripts/validation_table.py --markdown`, run at the time of writing over 68 sessions.
It includes `20260927T015139Z_15m_p11_L192first`, written by the live session with the fixed
decoder. It is **not** window-corrected, because that needs the decoder fix of defect 2.

| rung | name | bps | floor | blocks dec/att | frames dec/att | rx-sessions dec/att | deepest decode | margin | rx |
|---|---|---|---|---|---|---|---|---|---|
| 7 | `turbo-qpsk-1523bps` | 1268.9 | +2.0 | 4/43 | 28/379 | 4/37 | -- | -- | 2 |
| 8 | `turbo-bpsk-803bps` | 669.4 | +0.0 | 1/91 | 4/494 | 1/77 | -- | -- | 1 |
| 16 | `robust-crawl-establish` | 15.4 | -11.0 | 69/256 | 161/643 | 54/161 | -17.6 | -6.6 | 15 |
| 17 | `robust-crawl-deep` | 5.1 | -17.0 | 5/28 | 6/37 | 5/28 | -18.4 | -1.4 | 4 |
| 18 | `robust-crawl-hold` | 2.6 | -20.0 | 9/27 | 10/36 | 9/27 | -19.5 | +0.5 | 6 |
| 19 | `robust-mid-57bps` | 56.5 | -11.0 | 30/178 | 67/471 | 22/83 | -13.0 | -2.0 | 7 |
| 20 | `robust-mid-198bps` | 198.4 | -2.0 | 3/23 | 4/52 | 3/23 | -6.4 | -4.4 | 2 |
| 21 | `robust-mid-99bps` | 99.2 | -7.0 | 9/23 | 12/43 | 9/23 | -6.3 | +0.7 | 2 |
| 16-L192 | `16-L192` | -- | -- | 1/4 | 1/12 | 1/4 | -15.1 | -- | 1 |
| 16-L48 | `16-L48` | -- | -- | 3/10 | 4/24 | 3/10 | -12.3 | -- | 2 |

Rungs 0–6 and 9 are all zero. Roster attrition is 49/328 receiver-sessions. CW-ID: 6/16
receiver-sessions heard it.

## Reproduction

The analysis scripts live in the session scratchpad and are described here, not committed:
`decode_old.py` (the pre-fix decoder, `15b6971^`), a per-margin re-scorer and a per-frame SNR
pass. Old outcomes are in `results/active_sounding/*/decodes_v1.json`. For
`20260927T010518Z_15m_p11_midladder`, whose stored file was already post-fix, "old" is the
pre-fix decoder's output.
