# PRD — rate control, designed as one layer (BACKLOG 4a)

**Status: Revision 3 approved 2026-11-26** (owner GO on §7: build from `main`'s selector, one element at a time). Revision 2 approved 2026-11-26 (owner GO on §6, after v9 step 1's F2 fired), then paused after its sim checks fired. Revision 1 approved 2026-11-25 (owner: GO on the Mercury baseline as the control arm, a rung command and frame count on the wire with the SNR as information, the S2 mirror and walk deleted under a falsifier, the falsifier bar of §5, and all four Fractor improvements of §2a, each kept only if it beats the plain copy). Earlier draft the same day. Owner 2026-11-25: rate control is designed once, after the receiver
merges, and the four alpha defects in it (2j, 2k, 2m, C-ref) are fixed as consequences of the design, not as patches.
Research: [`prior_art_rate_control_2026-11-25.md`](prior_art_rate_control_2026-11-25.md) (Part A the incumbents, Part B
today's 20 mechanisms, their departures and nine internal overlaps). Nothing here is built.

## 1. The layer's job and its one owner

Rate control decides, for each direction, the rung the next data turn keys, the rung control frames key, and the first
rung after connect, and it tells the other end. **Owner: the receiving end of each direction decides** (as today, and as
PACTOR, VARA and Mercury do). Today one decision has three writers into one wire number (OLLA, the U1c upshift and the
silence term all move the SNR report), three inputs pick the rung in a fade (the report, the S2 walk, the mirror) and
four rules pick the control rung (research B.3 items 1–4). The design gives each quantity one writer.

## 2. Baseline copied, and what Fractor keeps of its own

**Copied: Mercury's carousel selector** (`mercuryv2` `33efac4`, research A.4), the one incumbent with a published,
measured, multi-rung, multi-frame selector, with PACTOR's and ARDOP's count discipline:
1. **Per-rung measured delivery decides; the SNR only excludes and starts.** The decider keeps, per rung, decayed counts
   of frames asked and frames heard (Mercury: decay 0.8 a round). A rung's price is its measured goodput where it has
   evidence, the model where it has none.
2. **Silence is a lost round on the rung that was commanded**, never an offset on the whole ladder (Mercury; ARDOP does
   not move on silence at all).
3. **Steps need evidence.** Up: a probe one rung above (or to the SNR's start rung) only while the best rung delivers at
   least half its frames, then a confirming round. Down: a rung is dead after 4 consecutive lost frames, 2 near its
   floor; a dead rung is re-probed after 60 s, doubling (Mercury; PACTOR `MAXUp` 4 / `MAXDown` 6; ARDOP 2 NAKs).
4. **A turn is priced as it is keyed**: rate × delivery × airtime / (airtime + a fixed per-turn overhead), at the number
   of blocks the rung has earned (Mercury's round price).
5. **The first rung**: the SNR's start rung with a 5 dB margin, flown as a one-frame probe; a reading taken on another
   waveform family (a robust CONNECT) does not move the coherent estimate while a recent coherent reading exists
   (Mercury #501/#545).
6. **On the wire: the decided rung and the frame count, plus the SNR as information** (Mercury's POLL carries both).

**Kept, each with its evidence:** the measured FER surface as the prior for a rung without delivery evidence (the
goodput criterion beats error-free 1.67–2.06x, `sim`); the Doppler gate on rungs 0/1/11/15 (a latch in its place lost,
`sim`); H-ctl's depth tiers for control, now read from the decider's delivery ledger instead of a report threshold (1.2–
1.8x on deep 3 kB, `sim`); the 900 s fade hold as the one give-up clock while recovering (the completion curve,
`prd_time_bounded_hold.md`), with the other two clocks folded into it.

## 2a. Where Fractor improves on the baseline (owner 2026-11-25: "if we are just copying Mercury, what is the point")

The baseline (§2) is built first as the **control arm**. Each improvement is its own switch against it, kept only if it
beats the plain copy on stack-sim (§5 item 4), and deleted otherwise. Each uses something Fractor's receiver measures and
Mercury's does not.

1. **Decoder margin as step-up evidence.** A frame that decodes with large margin (LDPC iterations used, the post-decode
   data-aided SNR) is evidence of headroom; the ledger keeps margin beside delivery, so a climb needs fewer probe turns.
   Mercury counts delivered and lost only; PACTOR-II/III read a decoder metric (the average phase offset, research A.1).
2. **The measured channel, not SNR alone.** The equalizer's delay spread and the Doppler tracker's reading, measured on
   every burst, choose the FER surface's channel row for the prior and the exclusions; Mercury's thresholds are fitted on
   white noise (research A.4).
3. **Expected-value probes.** A probe runs when the surface's predicted delivery on the rung above, times its rate gain,
   beats the cost of the turn it risks; Mercury re-probes on a fixed clock (every 8 polls, doubling to 64).
4. **The command in the detected ACK.** The rung command rides the detected ACK's code space, so it is heard below the
   data floor (the detected ACK is a despread code, `modem/detected_ack.py`); Mercury's command rides a decoded control
   frame. A wire change, inside v9.

## 3. What it deletes, and how each defect falls out

| deleted (research B.1) | replaced by |
|---|---|
| OLLA's offset (#7), U1c (#8), the silence term (#9): three writers of the report | the delivery ledger (2.1, 2.2) |
| the stateless SNR-to-rung map as the decision (#3) | the selector on the ledger, the map kept as the prior |
| the S2 walk, the mirror and its three releases (#10, #11) | dead-rung rules (2.3); if no command arrives for N turns, the sender keys the robust floor (Mercury's floor fallback) |
| four control-rung rules (#13) | one: H-ctl's tier from the ledger |
| three give-up clocks (#19) | one |

- **2j (−13 dB fade sits on rung 7 at FER 0.69):** four lost frames kill rung 7; the ledger's next best is rung 14.
- **2k (a robust train priced as one frame):** a turn is priced as keyed (2.4).
- **2m (rung 3 reads 0.3 dB low, a session locks on rung 3):** measured delivery, not the SNR, ranks rung 3 against 13;
  the probe-and-confirm rule (2.3) replaces a stateless boundary.
- **C-ref (a robust CONNECT's report over-rates the first coherent pick):** the 5 dB margin, the one-frame probe and the
  family rule (2.5).

## 4. Cost

A wire change (the rung command and frame count; the family of the reading), so this rides the v9 bump (BACKLOG item 2)
and must be designed before v9 is cut. The largest rewrite since the turn layer: `arq/rate_control.py`, the report and
fade paths of `arq/link.py`, the burst sizing in `arq/turn.py`; protosim's rate model must follow (BACKLOG 4e) or
stack-sim alone measures it. It forecloses the shared-map determinism (both ends computing one rung from one number);
an explicit command replaces it, the incumbents' shape. New failure modes: a lost command (the floor fallback covers
it), a probe that costs a turn on a rung that fails (bounded by the confirm rule), ledger memory too long or too short
across a fade (Mercury's 0.8 a round is the baseline to start from).

## 5. Falsifiers (the shape the owner gated 2026-11-25; written in full before any build)

1. **No regression:** the phase C grid and the fading campaign on stack-sim (the bench-b, seeds 1–6, against the
   merged receiver on main): geomean ≥ 0.97, every cell's median ≥ 0.95, every run bit-exact.
2. **Each defect's own cell:** 2j's −13 dB fade leaves rung 7 within one fade-hold of the fade's start and carries data on
   a rung at FER ≤ 0.10; 2k's −6 dB `moderate` cell keys no run of more than 3 one-block robust turns and gains
   against the merged main; 2m's +6 dB recovery leaves rung 3 within 10 turns; C-ref's first coherent burst after a
   robust CONNECT is delivered on 10 of 10 bench sessions.
3. **The bench:** both legs (strong and weak, 28.580 MHz into the dummies) deliver bit-exact with no overlap > 1 s.
4. **The mirror's deletion:** wrong if 2j's −13 dB fade cell or the 1200 s blackout cell delivers less than today's arm
   (the S2 walk and mirror) on stack-sim.
5. **Each improvement against the control arm** (§2a): kept only if it beats the plain Mercury copy on the cells it
   targets (1 and 3: probe turns spent and time to the settled rung on the fading grid; 2: first-pick loss on the fading
   cells; 4: command delivery and recovery time on the deep-fade cells) and costs no cell more than 0.97x of the copy.

## 6. Revision 2 (proposed 2026-11-26): the measured surface decides until the ledger has evidence

**Why.** v9 step 1 built §2 as written; F2 fired on stack-sim phase C (59 pairs on three machines, geomean 0.484, every
cell 0.22-0.79 of `main`; [record](../bench_results/v9_step1_falsifiers_2026-11-26.md)). Traced: §2 copied Mercury's
distrust of its own channel model, which Mercury needs because it has none. Every rung earns its burst from one frame
(mpg10 seed 1: five bursts and 18 key-downs where `main` flew one 5-frame burst and 8), the start keeps a 5 dB margin over
floors that are already FER 0.10 crossings (deep cells open on the floor rung), and a rung within 3 dB of its floor has
a zero prior. Fractor has what Mercury lacks, FER surfaces measured per rung and channel, which `main`'s selector trusts.

**Kept from §2:** the receiver decides and the command rides the wire (§2 item 6); per-rung decayed delivery (item 1);
silence a lost round on the commanded rung (item 2); the dead-rung rules and their re-probe clock (item 3, down); the
family rule for the SNR (item 5's second half); the 90 s floor fallback; H-ctl's tiers on the honest report (owner
2026-11-26).

**Changed (each a §2a improvement brought into the baseline; the copy of §2 is the control arm that lost):**
1. **The start rung** is the surface's goodput argmax at the honest SNR (`RateController`'s selection, the receiver's
   Doppler and drive gates), as `main` picks it; no added margin, flown as an ordinary turn. (§2 item 5's 5 dB margin and
   one-frame probe deleted.)
2. **The count** is the full turn the surface prices (the turn layer's `n_max`, the coherence bound, the command's 31) on
   a rung whose surface delivery at the SNR is at least 0.90; Mercury's earned count applies only to a rung with measured
   losses (asked minus heard of at least one frame in its decayed counts). (§2 item 4's earned count from one frame
   deleted as the default.)
3. **The price of an unmeasured rung** is its surface delivery at the SNR, with no zero prior near the floor; a move to an
   unmeasured rung above the commanded one is a probe at the full count only where the surface predicts delivery of at
   least 0.90 and a goodput gain over the measured best (§2a item 3's expected-value probe, its simplest form). (§2's
   "within 3 dB must earn" rule and the fixed 8-round re-probe clock deleted; the dead-rung re-probe clock stays.)

**Falsifiers (written before the build; the bars of §5 unchanged):**
1. **F2 as registered** (`v9_step1_falsifiers_2026-11-26.md`): phase C first on all three machines, then the fading
   campaign, every cell's median at least 0.95 of `main`, the geomean at least 0.97, every run bit-exact.
2. **F3 and F4 as registered** (2j, 2k, 2m on their cells; the mirror's deletion on the -13 dB fade and the blackout).
3. **Sim checks before the grid** (`sim`, wrong if any fails, so a known loss never reaches a grid): the wall-clock field
   config's span at most `main`'s (26.7 s) times 1.05; the robust-only -17 dB session at most 1.05 of `main`'s 407.7 s;
   protosim's `fade+6-to--13@10s` moves at least 100 B during the fade on 8 of 8 seeds (`main`'s S2 walk: 110-440 B).

## 7. Revision 3 (proposed 2026-11-26): `main`'s selector is the baseline; incumbents replace it only where it is measured defective

**Why.** Revision 1 (Mercury's carousel copied) lost on stack-sim phase C, geomean 0.484 of `main` over 59 pairs;
revision 2 (a new decider re-deriving `main`'s use of the surface) passed one of its three sim checks, and its untraced
fade loss could not be attributed among its many differences from `main`
([record](../bench_results/v9_step1_falsifiers_2026-11-26.md)). The project's rule (`CLAUDE.md`, "Engineering stance")
names a proven baseline for every element: `main`'s selector is proven on this stack (stack-sim, the bench, real HF) and
beat the copy 2×, so it is the baseline wherever it is not measured defective, and an incumbent's answer replaces one
element where it is, as one change measured against `main`.

| element | baseline kept or copied | evidence | the step |
|---|---|---|---|
| who decides | **copied**: the receiver commands a rung and count on the wire (PACTOR CS4/CS5, VARA ACK2/3, Mercury POLL) | the shared SNR map split three times (Doppler gate 2n, detected ACK, a CONNECT), each a lost-frames defect | 1 |
| which rung, how many frames | **kept**: `main`'s surface goodput argmax and its burst sizing | `main` 2× the Mercury copy (stack-sim phase C) | 1 (carried as the command) |
| stepping down in a fade | **copied**: a rung dead after N measured losses, re-probed on a clock (PACTOR, ARDOP, Mercury), replacing the silence term, the S2 walk and the mirror | 2j: a -13 dB fade locks on rung 7 at FER 0.69; six patches failed | 2 |
| a robust train's price | **copied**: the round priced as keyed (Mercury) | 2k: runs of one-block robust turns | 3 |
| a robust reading after a robust CONNECT | **copied**: the family rule (Mercury #501/#545) | C-ref: the first coherent pick over-rated | 4 |
| rung 3's estimate | measured first (no incumbent answer) | 2m: 0.3 dB low | 5 |
| control tiers | **kept**: H-ctl on the report (owner 2026-11-26) | 1.2-1.8× on deep 3 kB (`sim`) | — |

**Falsifiers (each written in full in a record before its step's code; F2's bar for every behaviour step):**
1. **Step 1, the command (a refactor):** the receiver sends the rung and count `main`'s own map gives for the report it
   keys, the sender keys them. Lockstep stack-sim (`scripts/stacksim/lockstep_diff.py`), the phase C grid: every
   cell-seed decides as `main` does, 33/33; a difference is a split event `main` had, traced and named, or it fires.
2. **Steps 2-4, each alone against `main`:** its defect's clause of §5 item 2 (and §5 item 4 for step 2), F2 on the phase
   C grid and the fading campaign (stack-sim, the three machines, every cell's median at least 0.95, the geomean at
   least 0.97, bit-exact), and step 2's protosim check: `fade+6-to--13@10s` moves at least `main`'s bytes during the fade
   on 8 of 8 seeds.
3. **Step 5:** the bias measured on the chain (`passband-sim`, AWGN and `moderate`) before any correction is proposed.

**What carries over from v9 step 1's branch:** frame v9 and its F1, the command plumbing, the ported tests, the scorer,
the stack-sim runner. **Shelved:** `arq/rate_decider.py` and revisions 1-2 (git keeps them, as the record of what lost).

