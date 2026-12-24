# PRD — a top rung for fast fading (BACKLOG N4, G1)

**Status:** not landed as built (owner 2026-12-11, "proceed with the recs"; rung 9 stays). Before: with the OLLA pin fixed, B1 in slot 9 at seeds 1–8 fires T1 by its letter on MPP 15 (1.138×, bar 1.15; MPP 20 1.181×), T2 and T3 hold (2026-12-10 night, [record](../bench_results/olla_pin_rerun_2026-12-10.md)); the landing call the owner's, the bars unmoved. Before: Step 0 held and Step 1 fired T1 and T2 (2026-12-09, [record](../bench_results/fast_fading_top_2026-12-09.md));
Step 0b (PACTOR-4's training geometry) holds S1b on all three arms ([record](../bench_results/fast_fading_step0b_2026-12-09.md));
B1 in rung 12's own slot (Step 1b) holds T1 (MPP 15 1.259×, MPP 20 1.173×) and T3 and fires T2 on WGN 20
(0.916×: priced on the `good` row at 0 Hz, B1 outranks rung 0 on a static path), [record](../bench_results/fast_fading_step1b_2026-12-09.md);
T4 holds (1.012×). Step 1c ([record](../bench_results/fast_fading_step1c_2026-12-09.md)): G (B1 only above 0.15 Hz)
holds; S (the AWGN price at ≤ 0.02 Hz) fires, D2 reading 0–0.02 Hz in slow fades; S2 (a 1 dB power-spread test) fires
SW on rung 0's short frames; S3 (an ANOVA F test) holds, and B1 with S3 holds T1–T3 with no cell below 1.000×. Step 1d
([record](../bench_results/fast_fading_step1d_2026-12-09.md)): SD1 and SD1b hold on WGN seeds 1–4 (WGN 10 1.775×, WGN 0
1.122× with one seed at 0.640×, a rung-11 bet on its AWGN cliff); G with S3 holds SD2–SD4 but gives back B1's MPG gain
(0.88–0.93× S3 with B1), so S3 with B1, ungated, is the better form; its T4s holds (real time 0.981× at WGN 10, 1.081×
at MPP 20, [record](../bench_results/fast_fading_t4s_r11cliff_2026-12-09.md)), T5 held on B1 2026-12-10 (worst decode 0.499× real time on the CM5, rung 12 0.538× on the same tree, [record](../bench_results/fast_fading_t5_cm5_2026-12-10.md)); SB
fires on the bench's own dumps: a real transmitter's key-down wander (0.3–1.5 dB) certifies only 38.7% of static
burst pairs ([record](../bench_results/fast_fading_sb_bench_dumps_2026-12-09.md)), so the WGN gains are an upper
bound off the simulator. Step 1e ([record](../bench_results/fast_fading_step1e_2026-12-10.md)): S4 (a window passes on
F ≤ 3.0 or a 1 dB spread) holds SF4, SW4 and T1–T3 (WGN 10 1.833×, no cell below 1.000×) and certifies 80.6% of the
bench's pairs in-sample; out of sample it needs bench and sky sessions with the dump. SR fires on the real-HF sky
captures ([record](../bench_results/fast_fading_sr_sky_2026-12-10.md)): S4 passes 16 of 37 sky windows (43%), and
their frames fail at FER 0.288 where the AWGN rows predict 0.071 and the `good` rows 0.254, so the static price should
not land as built; B1's own fading gain does not rest on it. AGC (`RF-bench`, [record](../bench_results/agc_bench_2026-12-10.md)): no verdict as registered (IC-7300 → FTX-1F invalid on the AirSpy's SNR, FTX-1F → IC-7300 on R's median, 0.298 dB); the AirSpy follows the receiving rig's audio, and the station's own R follows neither, a hypothesis that SB's wander is the per-frame estimate's scatter; CF fires ([record](../bench_results/cf_carrier_offset_2026-12-10.md), `stack-sim`): the bench's 13.8 Hz carrier offset leaves R as flat as white noise (rung 12 bursts 0.109 dB against 0.103 without it; the bench 0.23–0.35). Step 2a, B1 in slot 9 ([record](../bench_results/fast_fading_step2a_slot9_2026-12-10.md)): fired twice on the arm (rung 9's index-keyed entries, then lockstep's cost row); as fixed, T1 holds (MPP 15 1.260×, MPP 20 1.190×), T2 fires by its letter on WGN 20 (0.935×) and MPP 10 (0.930×), each one seed's timeline (seeds 5–8 beside it: 0.999× and 1.028×); B1's chain rows cross where rung 12's do on every row (`passband-sim`); its −26 dB width equals rung 12's (`sim`). A landing is the owner's. Step 2b (fresh seeds 5–8, `stack-sim`, [record](../bench_results/fast_fading_step2b_2026-12-10.md)): T1 fires by its letter on MPP 15 (1.102× on seeds 1–8 summed; MPP 20 1.182× holds), T2 holds (lowest 0.975×), T3 holds (242 of 242); the firing seed traced to `main`'s OLLA pinned at its −10 dB cap by one faded window after B1's first burst stepped the command to rung 2; the landing waits. Step 0c: S1c holds on rungs 2 and 3, fails on
10 (by 0.05 dB) and 13; S1d holds on rungs 0, 1 and 11 and fails on 15, but rungs 1 and 11 as they are already fly at
1 Hz ([record](../bench_results/fast_fading_step0c_2026-12-09.md)). Steps 0 and 1 GO (owner 2026-12-09, "Go on Steps 0 and 1, commit the PRD");
the landing (§7) is a later gate. Owner 2026-12-09: "A new top rung – write a PRD". The falsifiers below were
written before any sweep.

## 1. The problem, measured

G1 is behind PACTOR-4 at the top of the Winlink/N5TW grid (Take Three, on-air bytes, lockstep `stack-sim`,
[re-run](../bench_results/g1_main_rerun_2026-12-08.md), D2 since 2026-12-08): WGN 10–30 0.49–0.61×, MPG 15–20
0.68–0.79×, MPP 10–20 0.65–0.73×. Where the DATA airtime goes in the top cells (`main`, seed 1, lockstep on the
Mac mini, the station's own log; `~/fractor-bench-data/2026-12-08_d2/main_mini/`):

| cell (dB@3k) | rung 0, 4629 bps | rung 12, 2678 bps | other DATA | on-air bps | PACTOR-4 T3 |
|---|---|---|---|---|---|
| WGN 20 | 114 frames, 38 s | 37 frames, 56 s | — | 2406 | 5373 |
| MPG 20 | 105 frames, 35 s | 53 frames, 80 s | rung 2 ×1 | 1952 | 2867 |
| MPP 20 | — | 78 frames, 118 s | rung 3 ×1 | 1932 | 2933 |

Three different walls, and only one of them is a missing rung:

* **MPP (1 Hz / 2 ms): the ladder ends at rung 12.** Every rung faster than rung 12 is Doppler-gated at 0.15 Hz
  (rungs 0, 1, 11, 15), so at 1 Hz the fastest rung a session can fly is 2678 bps raw. PACTOR-4 delivers 2933 there:
  more than rung 12 carries even at zero overhead. No rate control reaches par on MPP; it needs a rung. **This PRD.**
* **WGN (static): the rung exists and is switched off.** Rung 15 (64-QAM r2/3 ×4, 6750 bps) reads FER 0.01 at
  +12 dB@4k and 0.00 above on its AWGN chain row (`arq/fer_surface_chain.py`), well under WGN 20's +18.75. It is
  opt-in (`--top-rung`, owner B2 2026-10-21: 64-QAM needs a linear drive, which costs the IC-7300 17–20 dB of drive on
  every coherent rung), and a measured Doppler at or below 0.25 Hz prices it on its `good` fading row (+23.7 dB), never the
  AWGN row (`arq/rate_control.py` `_channel_for`). Companion work, §8.
* **MPG (0.1 Hz / 0.5 ms): the rung exists and is flown a third of the time.** Rung 0 is open at 0.1 Hz, yet 80 of
  116 s of DATA airtime ran on rung 12. A rate-control question, a trace first, §8.

This corrects the reply of 2026-12-08 that proposed a new rung "between rung 0 and rung 15 near the 6568 bps ceiling":
on `good` no 64-QAM arm gets there (rung 15 +23.7 dB; a 4× code gained nothing on `good`), and on AWGN rung 15 is
already that rung.

## 2. Research

**The incumbents at the fast-fading top** ([`prior_art_phy.md`](prior_art_phy.md) §1.2, §1.3, §15):

| system | top on MPP / Poor (2 ms / 1 Hz) | how |
|---|---|---|
| Mercury QAM16C2 | 3100 bps at +14.45 dB@4k (94% delivered, MPP) | OFDM 16-QAM, LDPC (16200, 9720) r0.6, 4 ms CP |
| PACTOR-4 | 2933 on-air bps at +18.75 dB@4k (Take Three MPP 20; [record](../bench_results/incumbent_parity_2026-11-14.md)) | 1800 Bd single carrier to 32-QAM, turbo, blocks to 20 700 bits, 32 known symbols per 207 (13.4%) |
| MIL-STD-188-110C | no row above 1200 bps on Poor in §1.2's table | 2400 Bd serial tone |
| VARA HF | none published | OFDM |

Both incumbents that publish or measure a fast-fading top fly **16-QAM or denser with a code rate above 1/2 on a long
codeword**. Fractor's rung 12 is 16-QAM at rate 1/2.

**What this repo already knows:**
* A 4× codeword (n = 7776) is worth most where the fade is fast: on `moderate` (0.5 Hz) it moved 64-QAM r2/3 by
  −4.1 dB, rung 2 by −2.6…−2.9; on `good` (0.1 Hz) rungs 0, 2 and 3 gained nothing, "a 1–2 s codeword is still one
  fade at 0.1 Hz" ([record](../bench_results/g1_chain_diversity_rungs23_2026-10-10.md), `passband-sim`). 1 Hz is
  faster again, so the lever should hold there (a hypothesis: no coherent rung has a `poor` chain row).
* Dead ends ([`LESSONS.md`](../LESSONS.md)): a lower code rate at rung 0's spectral efficiency (64-QAM r1/2) is
  2.3 dB worse on `good`; rung 0's 4× code gains nothing on `good`; 2.5 dB of rung 0's fading excess survives every
  genie ([record](../bench_results/rung0_fading_excess_2026-10-22.md)).
* Rung 0's lean frame works at 0.5 Hz: its `moderate` row reads FER 0.07 at +18 and 0.02 at +20 dB@4k, so the
  0.15 Hz gate is not obviously what the waveform needs at 1 Hz. Unmeasured at 1 Hz.
* The QC-LDPC codes needed exist and are tested: r2/3 and r3/4 at the 4× lift (`"<rate>@z324"`, rung 15's T-qam
  Step 0, [PRD](prd_top_rung_2026-10-14.md)).
* The chain harness has the channel: `run_surface_through_chain.py` maps `poor` to `ccir_poor` (2 ms / 1 Hz), the
  study's MPP.

## 3. The solution

**Baseline copied:** Mercury QAM16C2's choice: 16-QAM at a code rate above 1/2 on a long LDPC codeword, the mode
both incumbents fly at the MPP top. Concretely: rung 12's frame unchanged (2000 Bd, dense pilots, the 6 ms
long-delay decision-directed fit, no Doppler gate, n = 7776), with its rate-1/2 code replaced by a higher rate.

**Improvement over the baseline:** single carrier with the iterative turbo equalizer and the long-delay fit, where
QAM16C2 spends a 4 ms cyclic prefix on every symbol; and selection on the rung's own chain rows. Nothing else is new.

**Arms** (all 16-QAM, so the drive, the PAPR class and the spectrum are rung 12's):

| arm | code | k | info bps (rung 12's frame, 1.45 s) | × rung 12 |
|---|---|---|---|---|
| control | rung 12, r1/2 ×4 | 3888 | 2678 | 1.00 |
| A1 | r2/3 ×4 | 5184 | 3570 | 1.33 |
| A2 | r3/4 ×4 | 5832 | 4017 | 1.50 |
| A0 (diagnostic) | rung 0 and rung 15 as they are, gate ignored | — | 4629 / 6750 | — |

A0 is cheap and answers whether the lean frame flies at 1 Hz. If it does, the cheapest MPP top is lifting the gate,
a separate owner gate, and A1/A2 are re-read against it.

**What par needs, as arithmetic (a hypothesis):** today's MPP 20 session carries 0.72 of rung 12's raw rate on air
(1932 of 2678). At the same session efficiency par (2933) needs about 4070 bps raw, 1.52× rung 12, which is A2's
rate if A2 flies at +18.75 dB@4k. A1 at the same efficiency would read about 0.88×.

**Selection:** like rung 12: chain-priced on its `good` / `moderate` / AWGN rows; above 0.5 Hz (no coherent `poor`
surface exists) the floor rule, with the declared floor the **harder of its `moderate` and `poor` crossings**, so the
floor rule cannot pick it early on MPP. OLLA is the guard, as for every rung. No selector change.

**Not chosen:**
* 64-QAM on the dense frame: needs the linear drive until a per-rung drive exists (§8).
* 32-QAM, PACTOR-4 SL10's constellation: new constellation code, and 64-QAM's code rates already cover its
  spectral efficiencies (T-qam §2).
* A higher symbol rate: the measured −26 dB bandwidths (2520–2680 Hz through the PA, both rigs) leave 120–280 Hz under
  2.8 kHz, about 4–10%, and every rung's bandwidth would be re-measured.
* PACTOR-4's training density (13.4% against the dense frame's 29%): a new frame geometry. Held as Step 0b, run
  only if A1 and A2 both fail §5.

## 4. Costs

* **A rung slot.** `rate_idx` is 4 bits and all 16 are used (`PROTOCOL.md` §4). The rung takes a slot from a rung
  that wins no goodput band on the price grid, measured in Step 2 (the 2026-11-12 WS-P note says rung 4 wins none; not re-checked here).
  That rung is deleted, not parked.
* **The wire.** Before the alpha's tag: the rung table changes at wire revision 0, golden vectors re-cut. After it:
  wire revision 1 (CONNECT octet 0, built for this): two ends at revision 1 map the slot to the new rung, and a
  revision-0 peer keeps the old one. That keeps two meanings of one index in the code for the alpha's life.
* **Bigger blocks.** 5184 or 5832 bits against rung 12's 3888: a lost frame costs 33–50% more data, leaving the rung
  re-cuts the unsent payload (`TurnSession.rechunk`), and short transfers carry the risk rung 15's 4× code met (0.82× at 3 kB, +24 dB,
  [record](../bench_results/qam_protosim_chain_2026-10-11.md)). The 3 kB cells in §6 are for this.
* **Receive CPU.** The same n = 7776 code at a higher rate; per-frame decode near rung 12's. Measured on the CM5
  (G4), not assumed.
* **What it forecloses:** nothing. 64-QAM on the dense frame stays open behind a per-rung drive.

## 5. Step 0 — the arms through the chain (`passband-sim`)

`scripts/run_top_rung_step0.py`'s method with rung 12's frame: arms injected in-process exactly as the rung would
land, the station's T/2 receiver and the bare `RungLink` on the same audio, channels `poor`, `moderate`, `good` and
AWGN, +4…+30 dB@4k in 2 dB steps, 256 blocks per cell on the chain generator's seeds. Delivered rate = k / one frame's
measured airtime × (1 − FER).

**Known-good first:** every arm decodes 8/8 at +30 dB AWGN on both receivers, and rung 12's bare decode reproduces
its stored chain rows block for block on `moderate`, `good` and AWGN, or the difference is explained before any cell
is read.

**Falsifier (S1).** An arm proceeds only if, on `poor` with the T/2 receiver, both hold:
* its FER ≤ 0.10 crossing (`arq.rate_control.fer_crossing_db`) is at or below +18.0 dB@4k, which is MPP 20 less
  0.75 dB, and
* its delivered rate is at least 1.25× rung 12's in the same cell at some SNR at or below +20 dB@4k.

The best survivor is the one with the highest delivered rate summed over `poor` +14…+20 dB. If neither A1 nor A2
survives, Step 0b (PACTOR-4's training density on the better arm) runs with its own falsifier written first; if that
fails too, the fast-fading top rung is falsified: a dated record, a LESSONS dead end, the ladder unchanged.

**Step 0b, PACTOR-4's training geometry (owner GO 2026-12-09, falsifier written before the run).** Run after Step 1
as a lever of its own. The baseline copied is PACTOR-4's 32 known symbols per 207 data symbols (13.4%,
`prior_art_phy.md` §"What the incumbents do"), against rung 12's 20 per 48 (29.4%). The arms are rung 12's frame
and receiver with `pilot_len` 32 and `data_block` 207 at r1/2 (B1), r2/3 (B2) and r3/4 (B3). Each is paired with
its Step 0 twin on rung 12's geometry (rung 12, A1 and A2), on the same seeds. The control is rung 12 on `poor`,
which must reproduce Step 0's rows block for block. The pilots stay PN, not CAZAC: the geometry is what is tested.
The prior evidence against it: a pilot diet on the QPSK safe family failed (LESSONS "Dead ends", 2026-09-23).

* **S1b.** An arm proceeds only if, on `poor` with the T/2 receiver, its FER ≤ 0.10 crossing is within +1.0 dB of
  its twin's, and its delivered rate is at least 1.15× its twin's at some SNR at or below +20 dB@4k.
* If no arm holds, the training-geometry lever is falsified on rung 12's frame: a dated record and a LESSONS dead
  end. A surviving arm goes to Step 1's falsifiers T1–T5 unchanged.

**Step 0c, the same geometry on the other rungs (owner GO 2026-12-09, "Go on all four"; falsifiers written before
the run).** Step 0b held S1b ([record](../bench_results/fast_fading_step0b_2026-12-09.md)). Each rung keeps its frame,
receiver and code and takes PACTOR-4's 32 pilots per 207 data symbols; its control is the rung as it is, on the same
seeds. Two families, two questions:

* **The dense family, rungs 2, 3, 10 and 13** (20 per 48, as rung 12): does the geometry buy them rate (1.15–1.22× raw; rung 2's 972-bit frame the least)? **S1c:** an
  arm proceeds if, with the T/2 receiver, its FER ≤ 0.10 crossing on `poor` and on `moderate` is each within +1.0 dB
  of its rung's, and its delivered rate is at least 1.15× its rung's at some SNR at or below its rung's `poor`
  crossing + 4 dB.
* **The gated lean family, rungs 0, 1, 11 and 15** (12 per 96, Doppler-gated at 0.15 Hz): does the longer training
  run make them Doppler-robust at 0.93–0.97× their rate (a short frame pays more for its preamble)? **S1d:** an arm is a gate-lifting candidate if its
  `poor` crossing exists, its `poor` and `moderate` crossings are each within +2.0 dB of its own `good` crossing (rung
  12 reads −2.31 and −1.89 dB), and its `good` crossing is within +0.5 dB of its rung's.

Channels `poor` and `moderate` for the dense family, `poor`, `moderate` and `good` for the lean one; 256 blocks a cell,
SNR from each rung's floor − 4 to + 14 dB in 2 dB steps. An arm that fails is recorded and dropped; one that holds goes
to sessions only by a further gate.

**Reported, not a kill:** whether the survivor carries at least 3100 bps at FER ≤ 0.10 on `poor` at or below
+14.45 dB@4k (level with Mercury QAM16C2); the arms' `moderate` and `good` crossings against rung 12's; A0's `poor`
crossings.

## 6. Step 1 — sessions (`stack-sim`, lockstep, one machine and one station `.env`)

The survivor injected in-process at a spare index, against `main`, on the Mac mini
([lesson](../LESSONS.md): lockstep pairs share a machine and a station `.env`). Cells: the G1 Take Three grid (19
cells, seed 1), seeds 2–4 on MPP and MPG 5–20, and 3 kB at MPP 15 and 20 on seeds 1–4.

| | falsifier, written before the run |
|---|---|
| T1 gain | MPP 15 or MPP 20, on-air bytes summed over seeds 1–4, under 1.15× `main` |
| T2 harm | any cell under 0.95× `main` (MPP and MPG 5–20 summed over seeds 1–4; each 3 kB cell on the median of its seeds) |
| T3 | any run not bit-exact or not valid |
| T4 real time | MPP 20 seed 1 in real time on the bench-b under 0.95× its own lockstep run |
| T5 the Pi | one burst of the rung decoding over 1.0× real time on the CM5 (the 2026-12-07 per-rung method) |

Reported beside it: the MPP cells against PACTOR-4 and VARA (Take Three).

**Step 1c, two fixes for B1's T2 (owner 2026-12-09, "Test both first?"; falsifiers written before the run).** Step 1b
put B1 in rung 12's slot and fired T2 on WGN 20 (0.916×): at a measured 0 Hz every coherent rung is priced on its
`good` row, where B1 outranks rung 0 ([record](../bench_results/fast_fading_step1b_2026-12-09.md)). Two arms, each B1 in
rung 12's slot plus one change, on Step 1b's 51 cells, lockstep, on the Mac mini against the same `main` runs:

* **S, the static price.** At a measured Doppler at or below 0.02 Hz the selector prices every coherent rung on its
  AWGN chain row (each rung has one). D2 reads 0.0 Hz on WGN and 0.08–0.10 Hz on MPG, so on this grid it fires on WGN
  alone. It is the research form of §8's static top: on air a path is never static, so a landing needs §8's static
  test (the channel-power spread), not a Doppler threshold. A third arm, S on `main`'s ladder (no B1), runs the seven
  WGN cells, to separate the pricing's own effect from B1's.
* **G, the gated B1.** B1 flies only where the measured Doppler is unknown or above 0.15 Hz; rung 12 (a copy in slot
  15) flies where it is known and at or below 0.15 Hz.

Falsifiers, each arm on its own:

* **T1–T3 as written above**, against `main`.
* **SF:** any MPG or MPP cell of S whose lockstep summary differs from Step 1b's B1 run. S cannot fire above 0.02 Hz,
  so a difference is a defect in the arm, traced before any ratio is read.
* **GF:** any MPP cell of G under 0.97× Step 1b's B1 run, seeds summed. G should leave MPP to B1.

If both hold, which one lands is the owner's; S needs §8's static test first, G does not.

**Step 1c′, arm S2: the static price behind the power-spread test (owner 2026-12-09, "Build the power-spread static
test"; written before the run).** SF fired on S: D2 reads 0.00–0.02 Hz inside slow fades on MPG, so a Doppler threshold
is not a static test. S2 is S with §8's test added: the AWGN price applies only while this station's last two receive
windows each decoded two or more coherent frames whose per-frame channel power spans at most 1.0 dB. The bar was read
off `main`'s Step 1 dumps before S2 was built: per burst, WGN 0–30 spans at most 0.72 dB (median 0.20), MPG and MPP
at most 1 dB in 1.1% and 1.7% of bursts (medians 5.18 and 4.44 dB). Two arms, the same 51 cells, lockstep, on the mini:
S2 on `main`'s ladder (the static top's own form) and S2 with B1 in rung 12's slot.

* **T1–T3 as written above**, for S2 with B1, against `main`.
* **SF2:** any MPG or MPP cell of either S2 arm whose lockstep summary differs from its reference (`main` for S2 on
  `main`'s ladder, Step 1b's B1 run for S2 with B1). Traced before any ratio; one traced to a certificate issued on a
  fading path falsifies the test as built.
* **SW:** S2 on `main`'s ladder under 0.97× S on `main`'s ladder on any WGN cell, or under 1.00× `main`. The test costs
  two windows of waiting; it must not give back the static price's gain.

**Step 1c″, arm S3: a self-calibrating static test (owner 2026-12-09, "Go on S3, write the falsifiers first"; written
before the build).** S2 held SF2 (44 of 44 fading cells identical to `main`) and fired SW: WGN 10 0.844× and WGN 5
0.929× of S, because rung 0's frames carry 7–8 channel snapshots and their per-frame power reads 1.7–2.9 dB of spread
from estimation noise alone, so the certificate drops whenever the session reaches rung 0. S3 replaces the fixed dB bar
with a one-way analysis of variance: within a receive window, the per-snapshot channel power is grouped by frame and
F = (mean square between frames) / (mean square within frames). On a static path both measure estimation noise and F
sits near 1 whatever the rung; under fading the frames differ and F is large. The certificate needs the last two
receive windows each to hold two or more coherent frames of two or more snapshots with F ≤ 3.0, and the Doppler at or
below 0.02 Hz as before. The bar was read off the dumps of the Step 1 and 1c runs (`main`, S, S2 and S on `main`'s
ladder), so it is in-sample: two windows in a row pass 97.7% of WGN pairs, 1.5% of MPG and 1.1% of MPP. Two arms, the
same 51 cells, lockstep, on the mini: S3 on `main`'s ladder and S3 with B1 in rung 12's slot.

* **T1–T3 as written above**, for S3 with B1, against `main`.
* **SW3:** S3 on `main`'s ladder under 0.97× S on `main`'s ladder on any WGN cell, or under 1.00× `main`.
* **SF3:** any MPG or MPP cell of either S3 arm under 0.98× its reference (`main`, or Step 1b's B1 run), seeds summed.
  At a 1–1.5% pair pass rate a fading session can be certified now and then, so a difference alone does not falsify:
  every fading cell whose delivered bytes, key-downs or delivery time differ from its reference is traced and
  reported, and one where an AWGN-priced burst lost frames on a fading path is named as the test's failure mode.
  Wall-clock-only differences (a span or timestamp under 0.1 s, a CPU-triggered dump) are harness jitter, as traced
  in Step 1c′.

**Step 1d, the seeds and the combination (owner 2026-12-09, "keep going through the night"; written before the runs,
after S3 on `main`'s ladder held SW3 and SF3).** Two questions the 51-cell grid leaves open. The WGN gains rest on seed
1 alone; and the form worth landing would join G (B1 only above 0.15 Hz) and S3 (the static price behind the F test).

* **Seeds.** `main` and S3 on `main`'s ladder at WGN 0, 5, 10 and 15 on seeds 2–4 (24 runs). **SD1:** any of the four
  cells, summed over seeds 1–4, with S3 on `main`'s ladder under 1.00× `main`, or any run not bit-exact and valid.
  Reported: each cell's summed ratio beside seed 1's.
* **GS3, G and S3 together**, the same 51 cells. **SD2:** T1–T3 as written above. **SD3:** any WGN cell under 0.97×
  the better of G and S3 on `main`'s ladder in that cell (the combination must keep both gains). **SD4:** any MPG or MPP
  cell, seeds summed, under 0.98× G (S3 must not cost G anything on fading).
* **The seeds for S3 with B1 (added 2026-12-09 22:35, before its runs, once S3 with B1 held T1–T3 and SF3).** S3 with
  B1 at WGN 0, 5, 10 and 15 on seeds 2–4. **SD1b:** any of the four cells, summed over seeds 1–4, under 1.00× `main`,
  or any run not bit-exact and valid.
* **T4 for S3 with B1 (added 2026-12-09 23:05, before its runs, once Step 1d named S3 with B1 the form).** On the
  bench-b, held awake, from `research/fast-fading-top` `29e9a534`: WGN 10 seed 1 (where the F test certifies the
  path and the session steps up to rung 0; 1.769× in lockstep) and MPP 20 seed 1 (T4 as written), each lockstep then
  real time. **T4s:** either cell's real time under 0.95× its own lockstep run, or any run not bit-exact and valid.
* **S3 on the bench's own dumps (added 2026-12-09 23:24, before the analysis).** The 2p tracker-input dumps
  (`*_dopsnaps_*.npz`) of every RF-bench session since 2026-11-21: two real rigs into dummy loads, a static path
  with a real transmitter, AGC and sound card. The one-way ANOVA F per burst as S3 computes it (two or more coherent
  frames of two or more snapshots), each distinct burst once, consecutive bursts of one station's session paired.
  **SB:** fewer than 80% of the pairs with both bursts at F ≤ 3.0, or the median F above 2.0. Fired, S3's price
  would rarely reach the bench's static path: a lost gain, not a false certification. The fading side needs sky
  sessions with dumps, and none has flown since the dump landed.

**Step 1e, S4: either test (2026-12-09 23:27, written before the build, after SB fired).** A window passes when its
ANOVA F is at most 3.0 (S3) or its frame-power spread is at most 1.0 dB (S2); the certificate needs two passing windows
in a row. Both parameters are as registered for S2 and S3. The bench dumps that suggested the union are in-sample for
it: their certification rate is reported, never counted. Runs, lockstep on the Mac mini: S4 with B1 and S4 on
`main`'s ladder, Step 1b's 51 cells plus WGN 0, 5, 10 and 15 on seeds 2–4.

* **SF4:** any MPG or MPP run where S4 differs from S3 on the same ladder beyond harness jitter (spans or timestamps
  under 0.1 s).
* **SW4:** any WGN cell, summed over the seeds run, under 0.98× S3 on the same ladder.
* **T1–T3** for S4 with B1, against `main`.
* **SR, the static test on real ionospheric paths (added 2026-12-10 00:41, before the re-decode).** The coherent
  sky captures under `results/active_sounding/` (KiwiSDR, AGC off at a fixed gain) re-decoded through the station's
  receiver (`t2_current` of `scripts/redecode_coherent_captures.py`), keeping each converged frame's channel
  snapshots (`info.channel_snaps`, the station tracker's input). Each block with two or more such frames is one
  window. **SR:** more than 25% of those windows pass S4's window test (F ≤ 3.0 or spread ≤ 1.0 dB). A real sky path
  read as static that often would put the AWGN price on ionospheric paths. Reported beside it: S3's and S2's pass
  rates, the number of windows, and, for each passing window, its frames' decode rate against the AWGN and `good`
  rows' predictions at the window's SNR. Survivors only: a block must decode two frames to count, which leans toward
  the calmer paths.
* **AGC, where SB's wander lives (added 2026-12-10 05:53, before any key-down; owner 2026-12-10, "lets do the
  bench, radios up").** Hypothesis H: the 0.3–1.5 dB frame-power wander inside one key-down that SB read is added
  by the receiving rig's chain (its AGC), not radiated. `RF-bench`, 28.580 MHz into dummy loads, `main` on both
  stations, the setS10 levels, 20 kB sessions with the initiator alternating, `FRACTOR_DUMP_ALL_RX=1`. The AirSpy
  HF+ on the bench-b records every session by leakage, AGC off at a fixed gain and attenuation, unclipped. Each
  coherent burst of two or more frames at a data receiver is read three ways, as each frame's mean power and the
  spread (max over min, dB) across the burst's frames: **R**, the station's own channel snapshots from its Doppler
  dump (SB's statistic); **Ra**, the rig's audio in the window dump, over the same frames; **A**, the AirSpy's
  in-band power over the same frames, aligned to Ra by cross-correlating the envelopes. Frames are located from the
  burst's onset and the rung's modulated frame length. Valid only with 20 or more bursts read by A and Ra, the
  AirSpy's in-band SNR at least 40 dB, and R's median spread tonight at least 0.3 dB (else the wander did not occur:
  no verdict). **AGC1** (H wrong, the wander is radiated): A's median spread at least 0.6× Ra's, or a rank
  correlation of A with Ra across bursts of 0.5 or more. **AGC2** (the wander is in the station's estimate, not
  the rig): Ra's median spread at most 0.25 dB while R's is at least 0.4 dB. H holds only if neither fires and A's
  median is at most 0.25 dB. Read by direction (which rig receives). What follows from any outcome is for the owner;
  nothing lands on it.
* **CF, the carrier offset (added 2026-12-10 14:16, before any run; owner 2026-12-10, "proceed with all").** The AGC
  bench's post-hoc reading: on long FTX-1F bursts the radiated power was flat to 0.08 dB while R spread 0.86 dB, and R
  rank-correlated with neither Ra nor A. `stack-sim`'s WGN frames sit near F = 1 (SB), so white noise alone does not
  scatter R. The bench path has what `stack-sim` lacked: its two rigs 13.8 Hz apart (both stations' `cfo_hz`, every
  AGC session). Hypothesis H-cfo: a carrier offset of the bench's size scatters the station's per-frame channel power
  on a static path. `stack-sim` lockstep on the Mac mini, `main` `b3762e88`, WGN 13 and WGN 25 (the AGC bench's two
  directions' SNRs), seeds 1 and 2, 100 kB, `FRACTOR_DUMP_ALL_RX=1`, three arms: **0** (no offset), **C**
  (`--drift-cfo-hz 13.8`), **CD** (C plus `--drift-hz-s 0.05`, 2p's measured key-down drift). Each burst of two or
  more frames of two or more snapshots in a data receiver's dump is scored as SB scores it (`sb.py`): its R spread
  (max over min of frame-mean power, dB) and its ANOVA F. Valid only if every run is bit-exact and each arm has 20 or
  more scored bursts. **CF1** (H-cfo wrong): arm C's median R spread under 0.5× the AGC bench's in the same
  frame-count bin (bursts of 20 or more frames: bench 0.69 / 0.86 dB by direction, so under 0.35 dB; bursts of 9 or
  fewer: bench 0.35 / 0.23, so under 0.12 dB), in every bin with 5 or more bursts, or arm C within 0.05 dB of arm 0
  there. Reported beside it: each arm's share of bursts at F ≤ 3.0 and of consecutive pairs both at F ≤ 3.0 (SB's
  bench: 59.6% and 38.7%), and arm CD on the same clause. If arm 0 already reaches the bars, the scatter is the
  estimator on white noise, and SB's own `stack-sim` WGN reading needs re-checking. Nothing lands on it.

## 7. Step 2 — the slot and the landing (owner's gate, after Step 1)

1. **The slot:** the price table over every channel and SNR in the chain rows names the rungs that win no goodput
   band, the owner picks one, and Step 1's T2 is re-read with it deleted. Measured 2026-12-10 ([record](../bench_results/b1_slot_price_table_2026-12-10.md), `sim`): rungs 4
   and 9 win no band on any row or regime; rung 4 carries the robust control frame, so rung 9 is the clean slot.
   **Step 2a, slot 9 (registered 2026-12-10 15:00, before any run; owner 2026-12-10, "keep going on the PRD7", "Place
   the new rung there"):** arm G9 (`research/fast-fading-top` `1610f401`): B1 in slot 9, rung 9 deleted and out of
   `NO_VERBATIM_REPEAT_RUNGS`, B1 eligible where the Doppler is unknown or above 0.15 Hz and rung 12 only where it is
   known and at or below it. Against `main` from the same tree with the research switches off, lockstep on the Mac
   mini, Step 1b's 51 cells. **T1:** MPP 15 or MPP 20, seeds 1–4 summed, under 1.15× `main`. **T2:** any cell, seeds
   summed, under 0.95× `main`. **T3:** any run not bit-exact or not valid. Reported beside it: each cell against arm G
   (slot 15, Step 1c's runs on the same machine).
   **Step 2a′ (registered 2026-12-10 16:12, before any run):** Step 2a fired as built (MPP 15 0.455×, MPG 20 0.455×),
   on an arm that kept six entries keyed by rung 9's index: the turn layer's one-block train cap (`TRAIN_N_LIMIT`), so
   B1 keyed one frame a burst, the crawl report smoothing, the window model's crawl tail, calibration and preamble, and
   `ROBUST_DD_RUNGS`. A landing in slot 9 deletes them with the rung. Arm G9′ (`79a2f2c4`) drops them under the same
   switches (switches off: unchanged, checked); re-run on the Mac mini on the same 51 cells against Step 2a's `main`
   runs (the `main` code path is unchanged), T1–T3 as Step 2a. T3 is read on both arms; `main`'s own MPP 5 run capped
   undelivered in Step 2a, so that cell is reported, not scored, and traced on its own (traced: the `rigctld` start
   race 2ae fixed, absent from the research tree). **Step 2a″ (registered 2026-12-10 16:37, before any run):** 2a′
   fired too (WGN 20 0.633×, MPP 20 0.704×); traced on WGN 20 to the instrument: lockstep's compute model charges a
   decode from the cost table's row for its rung index, and row 9 is the old crawl rung (0.2048 s a slot heard,
   against rung 12's 0.0103), so B answered each 11-frame B1 burst 2.26 s late and A dropped the late detected ACK as
   false (inside a crawl preamble its detector had located). Arm G9″ (`3139c972`) prices slot 9 on rung 12's row (B1's
   measured pass 0.20 s against rung 12's 0.18 s on the same burst); re-run as 2a′, T1–T3 unchanged. A landing needs a
   cost-table row for B1 ([record](../bench_results/fast_fading_step2a_slot9_2026-12-10.md)). Beside 2a″, not a verdict (registered 17:01, after 2a″ scored: T2 fired on WGN 20 0.935× and
   MPP 10 0.930×, each one seed's divergence): WGN 20 and MPP 10 at seeds 5–8, G9″ against `main`, same machine, the
   ratio summed per cell reported with seeds 1–8 beside it.
   **Step 2b (registered 2026-12-10 17:30, before any run; owner 2026-12-10, "proceed with the recs"):** a fresh sample
   for T2. Arm G9″ (`3139c972`) and `main` (switches off) on every Step 1b cell from 5 dB up (WGN 5–30, MPG and MPP
   5–20, MPP 15 and 20 at 3 kB) at seeds 5–8, plus `main`'s MPP 5 seed 1 again (2ae's start race); the WGN 20 and
   MPP 10 runs at seeds 5–8 above are reused (same trees, deterministic). **T1** and **T2** as Step 2a, read on seeds
   1–8 summed per cell (WGN: seeds 1 and 5–8), T2 also reported on seeds 5–8 alone; **T3** any run of either arm not
   bit-exact or not valid, except a start fault traced to 2ae, re-run once. Cells below 5 dB keep 2a″'s reading (B1's
   floor is +9.82 dB). Holding: the landing goes on to §7.3–7.5; firing: the cell is traced before anything else.
2. **The wire:** revision 0 before the tag, or revision 1 after it (§4), the owner's.
3. **G2:** the rung's −26 dB bandwidth (`run_ladder_profile.py`), then through the PA on both rigs at R3's natural
   drive; within 20 Hz of rung 12's, or it does not land.
4. **The bench:** both directions on the dummy loads at natural drive, bit-exact (`RF-bench`), before any on-air claim.
5. **Landing:** the rung, its chain rows, a reachability row, golden vectors, the scorecard regenerated, `PROTOCOL.md`
   §4, and the owning documents in the same commit; the blast radius on the exact tree.

## 8. Not in this PRD (companions, each its own gate)

* **The static top (WGN 10–30).** Rung 15 made reachable by default: the per-rung drive (owner 2026-11-15: "after the
  Doppler work", now done), then pricing a static path on its AWGN row. The second needs a test that a path is
  static before the AWGN row is trusted; one candidate is the per-window channel-power spread, which read
  0.05–0.08 dB at WGN 20 and 2.6–5.6 dB at MPG 5 ([record](../bench_results/g1_d2_2026-12-08.md)), measured on those
  two cells only. Likely the larger G1 lever at WGN (a hypothesis).
* **The slow-fading top (MPG 15–20).** Why a session at 0.1 Hz spends two thirds of its DATA airtime on rung 12 when
  rung 0 is open: a trace, then rate control's.
* **Interleaving across a burst's frames** for rung 0 on `good`: the one untested structural lever on rung 0's
  fading excess (BACKLOG Icebox).

## 9. Owner decisions asked for

1. **GO on Steps 0 and 1** (CPU only, the mini and the bench-b; no wire, default or behaviour change).
   Recommended: they run beside the alpha's remaining items without touching them.
2. **Landing before or after the alpha's tag:** decided on Step 1's numbers. Recommended: decide then.
3. **The order of the three tops:** recommended this PRD's Steps 0–1 now (cheap), and the static top's per-rung
   drive PRD next, because at WGN it is likely the larger lever.
