# Fractor against PACTOR-4 and VARA HF on the incumbent study's own grid (2026-11-14)

Dated record; not edited after the fact. Owner, the night of 2026-11-14: "deep check against incumbents ... we need
to release something that's at least on par." This record runs the deployable stations on stack-sim, unmodified and
in real time on three machines over the simulated medium. It compares them with the one published head-to-head of the
incumbents. Companion: the [release review](release_review_2026-11-14.md), whose finding 1 (the station never measures
Doppler) explains arms D, T and U.

## Verdict

Against the study's latest revision (Take Three), with every ratio at its operating point (SNR in 3 kHz, on-air
bytes; `stack-sim`, one seed a cell):
- **Fractor as shipped is behind PACTOR-4 from 10 to 20 dB.** It runs 0.38× at WGN 20, 0.50× at WGN 10, 0.56× at
  MPG 10 and 0.65–0.71× on MPP 10–20. It is level or ahead at the bottom: 1.10× at WGN 0 and 1.05× at MPP 0. MPG 0
  and 5 are the exceptions, at 0.63× and 0.49×.
- **As shipped, Fractor is ahead of VARA HF from 15 dB down on WGN and MPP.** It runs 1.33–1.93× there, and 1.19–2.10×
  on MPG 10–20. It is behind VARA at WGN 20 (0.64×) and MPG 0–5 (0.63–0.69×).
- **The receiver fix (arm U, branch `fix/t2-doppler-feed`) closes most of the mid gap.** Against PACTOR-4 it runs
  0.99× at MPG 10, 1.04× at MPG 5 and 2.09× at WGN 5. At WGN 20 it reaches 0.52× of PACTOR-4 and 0.89× of VARA. Its
  falsifier fired on one clause (the MPG 5 gated-rung loss, 30%), so it is not proposed alone.
- **The top is reachable only with rung 15 opted in.** Arm X at WGN 30 runs 4799 bps, 0.89× PACTOR-4 and 0.78× VARA,
  at a drive the bench rigs cannot give it (the X caveat below).
- **Against Take Two,** whose SNR axis sits 5–10 dB lower for the incumbents, Fractor as shipped is behind the better
  incumbent at every point: 0.07–0.77×, best on MPP 20. U reaches at most 0.59×, at WGN 5.

**The criterion written before the first run, and a change of revision after it.** The sweep's falsifier (22:20)
defined parity at a grid point as Fractor ≥ 0.9× the better of VARA and PACTOR-4, read against Take Two. By that
criterion parity holds at no grid point, in any arm. Take Three became the primary column after the runs had started,
when the study's revisions were re-read. The repository's prior-art note directs citing it, but the switch was post hoc
and is reported as such. Against Take Three, the 0.9× bar is met in two cells as shipped, WGN 0 (1.10×) and MPP 0
(1.05×), and in three more with U: WGN 5 (2.09×), MPG 5 (1.04×) and MPG 10 (0.99×). Arm X's hypothesis, written
before it ran, was ≥ 0.9× of VARA's 5440 bps at WGN 20. It fell to 0.58×: at +18.75 dB@4k rung 15, which needs
+23.7 dB, is not eligible.

So, on Take Three, "at least on par" holds against VARA from mid SNR down, and against PACTOR-4 only at the bottom of the study's
range. It does not hold against PACTOR-4 at 10–20 dB, where a Winlink user spends most sessions. The two revisions
disagree by more than most of the gaps measured here.

## The comparison

**The incumbent side** is the Winlink/N5TW study (T. Whiteside N5TW). Take Three, 2020-11-02, is primary, as
[`prior_art_phy.md`](../reference/prior_art_phy.md) §12.7 directs. Take Two, 2020-07-05, is reported beside it.
- **The setup:** two Winlink Express instances ran P2P sessions through one Teensy IONOS simulator, audio only, with
  no radios. PACTOR ran on two SCS DR-7800s.
- **Channels:** WGN; MPG (0.1 Hz / 0.5 ms) and MPP (1 Hz / 2 ms), both two-ray Watterson. MPM was dropped from Takes
  Two and Three.
- **SNR** is in the simulator's 3 kHz: Take Three +30 to 0 dB, Take Two +20 to −5 dB.
- **The metric** is bytes per minute, "net after FEC corrections, needed repeats and modulation shifts". The values
  below are read off the charts (about ±5%) and converted to bps (× 8 / 60).
- **ARDOP 2000** sits below VARA in the study; it is not tabulated here.

**Caveats on that side:**
- **Take Three is the revision with a vendor intervention.** SCS supplied simulator changes, and PACTOR-4 "improved
  significantly relative to other modes". Take Three also re-calibrated the noise ("much better signal to noise
  agreement with the real world"). At a given rate it sits about 5–10 dB higher in SNR than Take Two, which favours
  Fractor against both incumbents.
- **The study's SNR tracked an "averaged peak to peak" signal.** If that is peak rather than mean power, the
  incumbents' SNR axis is a few dB optimistic for them.
- **Compression is not stated.** Winlink compresses messages (B2F). VARA's 44.4 kBPM at 30 dB is 5920 bps, against
  its specified user rate of 5802 bps, so the study counted bytes at about the on-air rate. The "on-air" columns below
  are therefore the like-for-like ones. "Operator's bytes" credits Fractor's compression: 1.63× on the test payload,
  random lower-case text.

**Fractor's side.** stack-sim runs the same channels:
- **The profiles:** AWGN for WGN. `good` (the CCIR 0.1 Hz / 0.5 ms profile) equals MPG; `poor` (1 Hz / 2 ms) equals
  MPP; `moderate` (0.5 Hz / 1 ms) equals the dropped MPM.
- **The SNR:** each SNR@4k = SNR@3k − 1.25 dB.
- **Payloads:** 60 kB at 10–20 dB@3k, 20 kB at 5, 10 kB at 0 and 5 kB at −5. These are shorter than the study's
  transfers (120 kB down to 32 kB), which charges Fractor more connect overhead per byte.
- **The rate** is delivered on-air bytes × 8 over the transfer. The transfer runs from the initiator's first
  key-down, so it includes the connect, to the end of its last DATA burst (`delivery_s`, `scripts/stacksim/run.py`
  since `a338a4c`). The session's span would also count the responder's linger and both closing CW IDs.
- **Validity:** one seed a cell. A cell is valid with zero late blocks and zero TX underruns; "(void)" marks the rest,
  reported but not used for a verdict. Every cell delivered bit-exact.

**The arms:**
- **S:** main `4c1f539`, the shipped defaults.
- **D:** shipped with `--doppler 0.05` at both ends. That is what a working tracker reports on a quiet path.
- **T:** branch `fix/t2-doppler-feed` `001552a`, the T/2 receiver feeding the Doppler tracker.
- **U:** the same branch at `da2b2a6`, T plus one shared fallback for an unknown peer report (the split map, F16 in
  the review).
- **X:** D plus the operator's opt-ins `--top-rung --tx-peak 0.3`, which make rung 15 selectable.

**Arm X's caveat.** The medium normalizes every key-down to its scheduled SNR, so the linear drive rung 15 needs costs
nothing here. On the air it costs the rig's linear range: on the IC-7300 the linear cap sat about 17–20 dB below its
natural drive (DECISIONS 2026-10-21, B2). X is the waveform's ceiling at equal received SNR, not what an operator gets
at the same transmitter power.

## The tables

Rates in bps. The incumbents' columns read Take Three / Take Two; "—" means no point. S's operator's-bytes figure is in
brackets. The rungs column lists the DATA rungs flown by S and by U.

**WGN (AWGN)**

| SNR dB@3k (@4k) | PACTOR-4 T3 / T2 | VARA 2300 T3 / T2 | S on-air (operator) | D | T | U | X | rungs S → U |
|---|---|---|---|---|---|---|---|---|
| 30 (+28.75) | 5373 / — | 6173 / — | — | 2756 | — | — | 4799 | — |
| 20 (+18.75) | 5373 / 4040 | 3147 / 5440 | 2025 (3313) | 3137 | 1696 | 2813 | 3179 | 12 → 0, 12 |
| 15 (+13.75) | 3227 / 4067 | 1533 / 3333 | 2034 (3327) | 2028 | — | — | 2029 | 12 |
| 10 (+8.75) | 2107 / 3027 | 733 / 1893 | 1049 (1716) | 1343 | 506 (void) | 1275 | — | 13 → 11, 13 |
| 5 (+3.75) | 547 / 1933 | 307 / 773 | 475 (775) | 1275 | — | 1142 | — | 3 → 3, 11 |
| 0 (−1.25) | 213 / 720 | 160 / 293 | 234 (379) | — | — | — | — | 10 |
| −5 (−6.25) | — / 187 | — / 160 | 29 (46) | — | — | — | — | 9 |

**MPG (`good`)**

| SNR dB@3k (@4k) | PACTOR-4 T3 / T2 | VARA 2300 T3 / T2 | S on-air (operator) | D | T | U | X | rungs S → U |
|---|---|---|---|---|---|---|---|---|
| 20 (+18.75) | 2867 / 4067 | 1573 / 3373 | 1876 (3069) | 2389 | 441 | 1869 (void) | 2324 | 12 → 0, 12 |
| 15 (+13.75) | 2093 / 3693 | 867 / 2867 | 1822 (2981) | 1594 | — | — | 1773 | 12, 13 |
| 10 (+8.75) | 1027 / 2933 | 413 / 1560 | 577 (944) | 988 | 221 | 1019 | — | 2, 3, 9, 10, 12, 13 → 2, 3, 11, 13 |
| 5 (+3.75) | 320 / 1800 | 227 / 667 | 157 (256) | 471 | — | 332 | — | 3, 8, 9, 10, 13 → 9, 10, 11, 13 |
| 0 (−1.25) | 133 / 667 | 133 / 320 | 84 (136) | — | — | — | — | 3, 8, 9, 10 |
| −5 (−6.25) | — / 200 | — / 160 | 14 (22) | — | — | — | — | 8, 9, 14 |

**MPP (`poor`)**

| SNR dB@3k (@4k) | PACTOR-4 T3 / T2 | VARA 2300 T3 / T2 | S on-air (operator) | D | T | U | X | rungs S → U |
|---|---|---|---|---|---|---|---|---|
| 20 (+18.75) | 2933 / 2453 | 1467 / 2493 | 1932 (3160) | — | 1910 | — | — | 12 |
| 15 (+13.75) | 2027 / 2213 | 960 / 1707 | 1447 (2367) | — | — | — | — | 12 |
| 10 (+8.75) | 1347 / 1907 | 493 / 907 | 953 (1559) | — | 1006 | 255 (void) | — | 2, 3, 12, 13 → 2, 3, 8, 10, 12, 13 |
| 5 (+3.75) | 387 / 893 | 173 / 547 | 295 (void) (482) | — | — | — | — | 3, 10, 13 |
| 0 (−1.25) | 133 / 307 | 133 / 240 | 140 (227) | — | — | — | — | 8, 10 |
| −5 (−6.25) | — / 80 | — / 160 | 25 (void) (40) | — | — | — | — | 7, 9 |

**MPM (`moderate`, not in Takes Two or Three):** S 1774 bps at 15 dB@3k and 562 at 10; U 1753 at 15.

## What limits Fractor, cell by cell

- **The top, WGN 20–30 and MPG 20:** the shipped station is capped at rung 12 (2678 bps). The T/2 receiver never
  measures Doppler, so rungs 0, 1, 11 and 15 are never eligible (review finding 1). With the tracker fed (U), rung 0
  flies at WGN 20; rung 15 needs `--top-rung` (X). Protocol overhead is not the wall: a 16.1 s cycle carries 14.0 s
  of DATA (87%).
- **The middle, 5–10 dB:** with no Doppler the selector ranks coherent rungs by raw rate behind their tabulated floors,
  not by their chain rows. U's chain pricing lifts WGN 5 2.40×, MPG 5 2.11× and MPG 10 1.77× over S.
- **The slow fade, MPG:** with a Doppler known, the stateless selector chases the per-burst SNR. The report moves a
  median 2.3–3.1 dB a burst on MPG (up to 7–10 dB), against 0.05–0.14 dB on WGN. Rung changes follow on 5 of 12 to 5
  of 15 bursts, and up to 30% of frames on the gated rungs are lost (U, MPG 5). The step-up report PRD
  ([PRD](../reference/prd_report_step_up_2026-11-14.md)) is the remedy proposed.
- **The low cliff, MPG 0–5 as shipped:** rung 9 flies single-block, and every fourth turn carries an 18.2 s report
  KEEPALIVE (review F15).

## Falsifiers, as written before each arm ran, and their outcome

- **Arm T** (written 22:40): fired. MPG 20 ran 0.24× S and WGN 20 0.84× S. Cause: a split rung map. One end measured
  Doppler, and each end fell back to private state for an unknown peer report (F16). Fixed in `da2b2a6` with test G6.
- **Arm U** (written 00:55): U is wrong if any U cell is undelivered, if its span to delivery runs > 1.05× S on MPM or
  MPP, if WGN 20 or 10 runs < 1.2× S on-air, or if more than 10% of the gated-rung frames on MPG are lost.
  - Delivered 8/8 bit-exact. MPM 15 ran 1.01× S's span (holds). MPP 10 is void, 100 underruns: undecided.
  - WGN 20 ran 1.39× S and WGN 10 1.22× (hold).
  - MPG gated-rung loss: MPG 10 6/72 (0.08), MPG 20 5/71 (0.07, void), MPG 5 9/30 (0.30). **Fired on MPG 5.**
  - Consequence, as written: the step-up report PRD is the next step, not a merge of U alone.

## Voids and their causes

Two lanes shared the laptop's station-A role. Cells started while another lane's station was decoding underran.
Analysis jobs on the laptop caused three more (an `arq` import, then a blast-radius pytest); they were re-run.
- **Re-run and valid:** S MPG 10, D MPG 10, D MPG 20, S MPP 0, X MPG 20.
- **Still void:** S MPP 5 (1 underrun), S MPP −5 (1 late block), U MPG 20 (1 underrun), U MPP 10 (100 underruns,
  8 late blocks).
- **Evidence:** `results/stacksim/rr_2026-11-14/` (`P_<arm>_<channel>_<SNR>`; `VOID_*` for the replaced runs).

## Addendum, 04:15 2026-11-15: U's two void cells re-run alone

One lane, nothing else on the laptop; the U falsifier as written.
- **MPG 20:** valid. 2000 bps on-air (1.07× S, 0.70× PACTOR-4, 1.27× VARA), and 0 gated-rung frames lost on rungs 0 and
  12.
- **MPP 10:** delivered, and void again by one TX underrun. It flew the same rungs as S (2, 3, 12, 13; the measured
  1.0 Hz keeps the gated rungs off) and ran 0.98× S's span to delivery (301 against 308 s). By the validity rule the
  MPP clause stays undecided. The void run points to it holding.
- U's verdict is unchanged: fired, on the MPG 5 gated-rung loss.
