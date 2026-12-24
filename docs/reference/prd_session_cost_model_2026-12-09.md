# PRD — a session cost model: price a loss before choosing (BACKLOG N4, G1)

**Status:** Step 0 built, M1 fires on clause 1 (65 of 120 sessions within ±15%; clauses 2 and 3 hold; per cell 28
of 30 within ±10%), so it ranks nothing per session ([record](../bench_results/cost_model_m1_2026-12-09.md)); M1′, per cell and on
sessions it never saw, holds (10 of 10 within ±10%, signs right; [record](../bench_results/cost_model_m1p_2026-12-09.md)),
so Step 1 may rank levers per cell. Proposed 2026-12-09 (owner, "go for it": the airtime breakdown, then this PRD from it). Steps 0 and 1
are instruments (CPU only, no behaviour change); every lever in §6 is its own gate. The falsifiers below were
written before the model was built.

## 1. The problem, measured

The airtime breakdown ([record](../bench_results/airtime_breakdown_2026-12-09.md), `stack-sim`, 153 lockstep
sessions) splits each session's delivery time into buckets that sum to it exactly. Three findings:

1. **The cycle floor.** A cycle (a DATA burst and its answer) runs 13.4–16.2 s, of which the reply and the
   turnarounds are 2.2–2.6 s: 14–15% of a clean session's time, on every cell.
2. **The lost answer.** When the sender does not hear the receiver's reply, it waits out its window (13.7 s on
   average) and re-sends the whole burst, though the receiver holds it. On MPG 5–20 that is 3.1% silence and about
   3.5% re-sent bytes for `main`; a lost frame inside a heard burst costs 5.6%.
3. **The rung's gain goes to the link.** A2 (16-QAM r3/4 on rung 12's frame) saves 163 s of new-data airtime on
   MPP 5–20, and the session keeps 51 s of it. On MPG it loses 254 s, almost all silence after lost replies and
   bursts re-sent after them. Its replies fly on its own rung: one 16-QAM r3/4 frame, heard 20 of 32 on MPG, where
   the detected ACK was heard 172 of 172 and a rung-3 reply keys for the same 2.21 s.

Today's selector prices a rung as `info_bps × (1 − FER)` on the chain rows (`arq/rate_control.py`). It does not
know what a loss costs the session, so it can neither see that A2's replies are the risk nor that a rung near its
floor is worth more on a short cycle than a long one.

## 2. Research

**What the incumbents do with an acknowledgement** (`prior_art_arq.md` "The systems"): PACTOR answers with a short
fixed control signal whatever the speed level, and a lost one costs one cycle (1.25 or 3.75 s). VARA answers with
an 842 ms FSK burst at every data rate and polls (REQ) when an ACK fails. ARDOP's ACK is a fixed 200 ms frame.
Mercury sends a 14-byte control frame on its control channel. LTE and NR carry HARQ feedback on a control channel
built to be far more reliable than the data it acknowledges, which is what lets link adaptation aim data at about
10% first-transmission error (Fractor's OLLA aims at the same 0.10, `olla_target_fer`). Every one of them makes
the answer robust and its loss cheap. None prices the loss at run time: each fixed its costs by design.

**What this repo already has:** the detected ACK (0.76 s, heard 172 of 172 on MPG in the breakdown); H-ctl's tiers
(control flies robust below a line, on the data rung above it, `prd_hctl_tiered_control_2026-10-17.md`); the Y
silence poll (every second silent recovery polls instead of re-sending, `prd_silent_turn_2026-12-02.md`); OLLA on
delivery. The data-unit prior art (`prior_art_arq.md`, 2026-11-09) covers the re-cut; the breakdown found it is not
where the bytes go.

**The baseline copied:** the incumbents' answer is robust and fixed, and a loss costs a cycle. **The improvement:**
Fractor's evaluator measures what each event costs (the breakdown) and can choose with it: the answer's waveform,
the wait after silence, the burst's length and the rung, each by expected delivered bytes per second.

## 3. The model

For a burst of `n` frames on rung `r`, answered on waveform `c`, on a path at SNR `γ` (each direction its own):

    E[time]  = setup/N + n·t_f(r) + t_c(c) + g + q_c(γ)·(W + n·t_f(r)) + u_r(γ)·W
    E[bytes] = n·b(r)·(1 − p_r(γ))
    goodput  = E[bytes] / E[time]

`t_f(r)`: a frame's airtime (measured, `audio.size / fs`). `b(r)`: its compact chunk. `t_c(c)`: the answer's
key-down (2.21 s for one coherent frame, 0.76 s for the detected ACK, measured). `g`: the two turnarounds.
`p_r(γ)`: the frame FER (the chain rows). `q_c(γ)`: the answer's loss on the reverse path (the chain rows of the
answer's waveform at one frame; the detected ACK's from its gate curve). `u_r(γ)`: a whole burst unheard (from the
frame FER and the preamble's). `W`: the sender's wait after silence (13.7 s measured). No parameter is fitted to the session it predicts.

**A gap found while writing this.** The chain rows (`arq/fer_surface_chain.py`) hold `good`, `moderate` and AWGN for
the coherent rungs only. There are no `poor` rows but rung 12's (the fast-fading Step 0), and MPP sessions fly rungs
13, 12, 7, 8, 3 and 10; the robust rungs sit on the crawl surfaces. So the model is validated in two forms:
**structural** (each loss rate from the same cell's other seeds, which tests the cost terms) and **chain** (every loss
term from the chain rows, which tests whether the rows predict sessions; it needs `poor` rows first, a
`passband-sim` campaign with the Step 0 harness's method).

## 4. Step 0 — the model as an instrument (not gated)

`scripts/stacksim/cost_model.py`. Input: each session's realised sequence of bursts (rung, frames, answer waveform)
from the breakdown, and the cell's channel and SNR. Output: its predicted delivery time and bucket shares. The
structural form takes `p_r`, `q_c` and `u_r` from the same arm and cell's other three seeds (MPP and MPG 5–20, 96
sessions, and the 3 kB cells, 24), never from the session it predicts.

**Falsifier M1 (written before the model is built), on the structural form.** The model is not used to rank
anything if any holds:
* fewer than 80% of the 120 sessions predicted within ±15% of their measured delivery time, or the median
  predicted/measured ratio outside 0.95–1.05;
* the sign of (arm − `main`) wrong on any of the four cell groups (A1 and A2 × MPP 5–20, MPG 5–20);
* any bucket's predicted share on MPP 5–20 or MPG 5–20 more than 3 points from the measured.

**Falsifier M1′ (owner 2026-12-09: "you tell me"; written after M1 fired and before any new session is read).** M1
stays fired on its 120 sessions. M1′ is a new claim, judged only on sessions the model has never seen: the 51 cells of
the fast-fading PRD's Step 1b (B1 in rung 12's slot, [record](../bench_results/fast_fading_step1b_2026-12-09.md)),
each arm predicted from the other seeds of its own cell as in Step 0. The model ranks levers per cell only if none holds:
* fewer than 80% of the cells with four seeds (MPP and MPG 5–20, and the two 3 kB cells, each arm) predicted within
  ±10% of their measured delivery time, summed over the seeds;
* the sign of (B1 − `main`) wrong on either cell group (MPP 5–20, MPG 5–20), summed over cells and seeds.

If M1 fires, the record names the term that failed and the model is revised once, its falsifier unchanged. The
chain form runs the same falsifier once the `poor` rows exist; until then L4 (§6), which needs it, is not ranked.

## 5. Step 1 — rank the levers on the model (not gated)

Each lever in §6 run as a counterfactual on the same 120 sessions, its predicted delivery-time change per cell
group written into a dated record with an interval (the spread over seeds) before any lever is built.

## 6. The levers it will rank (each its own gate, built only after the ranking)

| | lever | the incumbent copied | the improvement |
|---|---|---|---|
| L1 | the answer's waveform chosen by cost: the detected ACK, a robust rung, or the data rung, whichever minimises `t_c + q_c·(W + n·t_f)` | PACTOR, VARA, ARDOP: a fixed robust answer | it keeps the coherent answer where it is safe and its command bits |
| L2 | the wait after silence `W`, from the answer's measured arrival instead of the window's ceiling | VARA's REQ; the Y poll | sized from measured reply timing |
| L3 | the burst's length chosen by cost (a long burst amortises `t_c + g`, a lost answer costs the whole burst) | PACTOR's long and short cycles | chosen per path from `q_c` and `p_r` |
| L4 | the selector's objective: goodput above instead of `info_bps × (1 − FER)` | OLLA's 10% target (LTE, Mercury) | the target falls out of measured costs |

L4 changes rate control, the layer rate-control revisions 1–2 failed in (F2 0.484, shelved). The order the model
gives is the order they are proposed in; the owner gates each.

**Every lever's falsifier is the model.** A built lever runs lockstep against `main` on the 153-session grid, and it
fails if its measured delivery-time change falls outside the interval Step 1 predicted for it, in either direction.
A lever that beats its prediction also sends the model back to Step 0.

## 7. Costs

Steps 0 and 1: none (CPU, the mini). L1 and L2 change a station behaviour at both ends: the sender's receive plan
listens for the answer where the responder keys it (`_mirror_listen_rung`), so the two must agree, possibly as a
wire bit; the PRD for L1 decides. L4 touches the layer most often broken. The model can be wrong in a way the grid
does not show (one machine, Watterson channels, 60 kB): the bench and the sky remain the judges of any lever.

## 8. Owner decisions asked for

1. **GO on Steps 0 and 1** (instruments, CPU only; no wire, default or behaviour change). Recommended.
2. **After the ranking:** which lever is built first. Recommended: the model's top one, likely L1, which also
   decides whether a fast-fading top rung (A1/A2, [PRD](prd_fast_fading_top_rung_2026-12-09.md)) can land.
