# Validation plan: what Fractor must prove to stand level with PACTOR-4, VARA HF and Mercury

> **Informative only.** A hypothetical map of what parity with the incumbents would take, written at the owner's request to inform — **not** to set direction. It does not reorder the workstreams, and nothing in it is a commitment; the project's priorities remain those in `CLAUDE.md`.

**2026-09-26 · a plan, not a result.** It owns no numbers: every figure below is a view onto the
file cited beside it, and moves when that file moves. It is not a gate either. Any experiment here
that changes a default, the wire, the ladder or station behaviour still goes through CLAUDE.md's
Research → Solution → Review → Gate → Code; instruments and defect fixes do not.

The owner's question was: list everything we must prove to reach the incumbents' level, split into
what the bench (with channel measurements) can prove and what only the ionosphere can, and chart a
path of experiments with validation criteria. The short answer is in §7. The shape of it:

* The **waveform** already leads in sim and has one-way real-path evidence to 9212 km. What it lacks
  is a measured real-path **delay spread**, without which three of its sim claims cannot transfer.
* The **link** is where the incumbents lead. Fractor's two-way evidence is SSB-pair and a 6 m
  short path; no session has ever run over the ionosphere. That needs a second station (`sky-2`).
* **G2 needs only the bench.** It is the cheapest goal closure on the board.

---

## 0. How to read this plan

### 0.1 Hardware classes

| class | what it is | what only it can supply |
|---|---|---|
| `none` | laptop only | sim, protosim, harness work, re-analysis of existing captures |
| `bench` | FTX-1F ↔ IC-7300 into dummy loads, attenuators, AirSpy HF+ SDR outside both radios, HackRF available (interferer or store-and-forward emulator). No antenna, **no propagation, no fading** unless something in §2 injects it | real transmit and receive chains (ALC, AGC, filters, codec), turn timing on real hardware, emission through a PA |
| `sky-1` | one station on air (IC-7300 into the HF20X vertical) plus the KiwiSDR fan-out | real ionosphere, one-way; re-decodable captures |
| `sky-2` | a second station and operator | the only source of two-way evidence on a real path |
| `Pi` | a Raspberry Pi 4 | G4 |

### 0.2 Evidence classes

This repo's ladder, weakest first: `model-sim` → `sim` → `passband-sim` → `sound-card` →
`RF-bench` → `SSB-chain` → `SSB-pair` → `real-radio-OTA` → `real-HF-channel` → `real-HF`
(definitions: `RESULTS.md` lines 35–44). Two points of usage matter here:

* What the owner calls "the bench" — two transceivers into dummy loads — is **`SSB-pair`**
  (`RESULTS.md:41`). `RF-bench` is the 915 MHz HackRF pair (`RESULTS.md:39`). Several 2026-09-24/25
  bench docs label SSB-pair work `RF-bench`; see §9.
* `real-radio-OTA` is the 6 m short path (`RESULTS.md:42`). It radiates, but it is **not** an
  ionospheric channel. Only `real-HF` closes G3.

### 0.3 Criterion conventions (the repo's own)

* Floors: the **FER ≤ 0.10** crossing, SNR quoted **@4k**, on the channel the ladder declares on
  (`ccir_moderate`). A declaration uses ≥ 512 seeds (rung 19's did); a screening sweep ≥ 24; a gate
  decision ≥ 128 paired seeds.
* Paired arms (same seeds, same frames, same session minute): **McNemar** on discordant pairs.
  Independent arms: **Fisher exact**. Proportions with **Wilson 95%** intervals.
* **Every falsifier is written into the run's own doc before the run.** Those below are the
  pre-registrations; copy them verbatim into the harness docstring, as
  `scripts/run_short_frame_chain.py` does.
* **F0 before anything:** every harness first reproduces a known-good published number, or the run
  is aborted. On the bench this includes re-measuring the operating point on the night — a
  reference number is only a reference while the bench that produced it is unchanged
  (`f5_crossfs_on_radios_2026-09-25.md`, where the bench moved 3.7 dB between sessions).
* Bench decode campaigns run **FTX-1F → IC-7300 only**: the reverse direction has no SNR axis
  (`two_station_bench_map_2026-09-24.md`).
* Thresholds marked *proposed* are this plan's suggestions for the owner, not repo conventions.

---

## 1. What "level with the incumbents" means

Derived from `protocol_comparison.md` §10 and §12 and `prior_art_arq.md` §"Mercury". The rule is
to match what each incumbent has **demonstrated**, and never to invent what it has not published.

| dimension | PACTOR-4 | VARA HF | Mercury | Fractor today |
|---|---|---|---|---|
| two-way ARQ on real sky | decades of operation | daily Winlink use | station-to-station field trials in Brazil, qualitative (mode climb, holds, restage) | **none**; SSB-pair and 6 m `real-radio-OTA` only |
| quantitative on-air throughput | one vendor point, 5512 bps @ +17 dB AWGN `their-spec` | **180–600 bps delivered**, third-party (N1CLC) | none in the repository | none |
| per-mode SNR table | not published | **not published** (no SNRs at all) | per mode, AWGN and MPP, with delivery counts | per rung, with FER and seed counts (`sim`) |
| bench method trusted how | — | — | reproduces upstream codec2 before trusting its own rows; Watterson cross-checked against PathSim to **±0.2 dB** | `channel_sim` validated against closed-form limits; **no cross-simulator check** |
| soft combining delivers | Memory-ARQ, the original | not documented | Chase **0/130 → 61/130** at −5.8 dB@3k | built, **0 bytes** in a live session |
| acknowledgement cost | PACTOR-I 13% of a data burst | 16% (842 ms vs 5225 ms) | 46–96% by airtime | coherent 2.6–27%; split-baud **100%** |
| protocol A/B instrument | — | — | `tests/sim`, 108 runs, **0 integrity corruptions in 140** | `arq/protosim.py` (built 2026-09-23) |
| waveform on a real path | — | — | none published | rungs 7, 8, 16–21 bit-exact, record 9212 km (`real-HF`) |
| −26 dB width through a PA | not stated | not stated | not stated | **never measured** (G2) |

### 1.1 Parity targets

Each target below is what the plan means by "level". Where no incumbent publishes a figure, the
target is Fractor's own acceptance condition (G1–G4 in CLAUDE.md).

| id | target | incumbent reference | goal |
|---|---|---|---|
| PT1 | ≥ 10 complete, bit-exact two-way sessions over a real ionospheric path, on ≥ 2 distinct paths, ≥ 1 of them below 0 dB@4k in-burst, every turn's timing logged (*proposed* counts) | PACTOR, VARA (operation); Mercury (field trials) | G3 |
| PT2 | delivered goodput on air **published as a curve** against independently measured in-burst SNR, per session; plus ≥ 180 bps delivered on at least one real path (*proposed*) | VARA's 180–600 bps is conditions-unmatched (no SNR published), so this is a floor on credibility, not a ranking | G1, G3 |
| PT3 | the simulator cross-checked against an independent reference to ±0.5 dB, and one external published curve reproduced through it | Mercury's PathSim ±0.2 dB and upstream reproduction | trust in every `sim` row |
| PT4 | soft combining (Chase or IR) delivers bytes in a live session where no combining delivers none, paired | Mercury 0/130 → 61/130; PACTOR Memory-ARQ | G1 |
| PT5 | acknowledgement ≤ ~16% of a data burst on every rung family, holding the family's floor | PACTOR-I 13%, VARA 16% | G1 |
| PT6 | no session lost to a fade the ladder has a rung for | Mercury's four-part fade-cliff fix | G3 |
| PT7 | 0 integrity violations across the protosim matrix and every bench/sky session, **and** a measured false-accept bound | Mercury 0 in 140 | G3 |
| PT8 | −26 dB width ≤ 2.8 kHz (US), ≤ 2.7 kHz (IARU R1), 99% ≤ 3.0 kHz (JA), measured through the PA, with station ID and LBT working on a real receiver | none publishes this; Fractor would lead | G2 |
| PT9 | a 24 h accelerated soak and a multi-hour sky session with no hang, stuck PTT or corruption | PACTOR/VARA daily use (no published figure) | G3 |
| PT10 | real time on a Pi 4 | incumbents ship on their own hardware | G4 |

**Not parity targets.** Peak coded rate against PACTOR-4's 5512 bps is a comparison to report, not a
bar: the owner restated G1 as ≥ 30% of Shannon on fading (CLAUDE.md G1). Any per-level comparison
with VARA is against numbers nobody published (`prior_art_phy.md` §12.6).

---

## 2. What the bench can and cannot prove

The bench has **no fading**: room delays are nanoseconds and the dummy loads are static. So "bench
with channel measurements" means putting a channel into the loop, and every injection point is
wrong in some specific way. Choose the route by what the experiment must not get wrong.

| route | built? | faithful for | wrong for | usable for |
|---|---|---|---|---|
| static dummy load | yes | both radio chains, timing, ARQ logic at a fixed SNR | anything involving fading | turn protocol, emission, soak, calibration against the sim `static` column |
| channel applied to **TX audio** before the radio | trivially | Doppler and delay structure | **level**: the ALC and compressor partly undo a fade, so depth is wrong | not recommended |
| channel applied to **RX audio** after the radio (seeded, per direction) | **needs building** | protocol behaviour under fading, in real time, both directions | the receiving radio's AGC never sees the fade | two-way ARQ under fading (B5) |
| HackRF **store-and-forward** emulator at RF between the radios | built for HackRF→HackRF→NESDR (`hackrf_channel_emulator.py`, E1 2026-08-24, `channel_emulator.md`); **not yet run between the HF pair at 28.58 MHz** | both chains including AGC, with fading | adds ≥ 1 burst of latency, so **one-way only** | floors through real radios under fading (B4) |
| **measured** fading replay | yes, one tap (`channel_sim/measured.py`, `measured_fading.npz`) | real Doppler spectrum shape | no delay spread (a carrier is one tone) | sim and B5 |
| **real captured noise** | yes (`run_measured_channel_bench.py`) | impulsive real band noise | not the local noise at a receiving station | sim and B5 |
| HackRF as interferer | yes (`hackrf_interferer.py`) | a real occupant on the channel | not a real signal type unless one is played | LBT (B9), QRM |

What the bench **cannot** prove at all, by construction: the delay-spread distribution of real paths,
how fast real paths move, skip zone, band noise at a real antenna, the receiving population
(KiwiSDRs run 10–15 dB below real stations), or whether `channel_sim`'s profiles describe the sky.
Those are §3 and the `sky` stages.

Precedent that the bench agrees with sim when both are static: rung 19 decoded 12/12 at
−12.8…−13.3 dB@4k on the SSB-pair (`rung19_floor_on_radios_2026-09-25.md`), and the shipped crawl
surface's `static` column crosses FER 0.10 at −13.5 dB for rung 19 (computed for this plan from
`arq/fer_surface_crawl.py` with a conservative first-crossing rule on the 0.5 dB grid). Rung 8
decoded 6/6 at −3.1 dB on the same bench (`f5_crossfs_on_radios_2026-09-25.md`), 3.1 dB below its
declared floor.

---

## 3. Channel measurement: the models under every sim floor

Every `sim` floor rests on `channel_sim`'s CCIR/Watterson profiles — two equal taps, Gaussian
Doppler — which are **test conventions, not measured statistics** (`prd_channel_sounding.md` §1).
The question for each claim is whether the channel it depends on has been measured.

### 3.1 What has been measured (`real-HF-channel`, passive carrier leg)

| quantity | measured | source |
|---|---|---|
| Doppler spread | median 0.239 Hz, p90 1.145, max 2.428; 35% of captures above 0.5 Hz overnight, 49% in daylight | `sounding_campaign_2026-09-18.md`, `sounding_diurnal_2026-09-19.md` |
| Doppler shape | **not Gaussian**: 4–8× a width-matched control on every path; ~20% less correlation at half a coherence time | same; `prd_channel_sounding.md` §9b |
| stationarity | steady over minutes, moving 26.6–88.8× over ~3 h; no path stays inside one CCIR profile | same |
| bulk Doppler shift | real (median 0.249 Hz) and harmless — CFO tracking removes it; no differential Doppler at 0.2 Hz resolution | same |
| real noise | adds to fading; interaction never significant (p = 0.10–0.29); fading dominates above 0.5 Hz | `measured_channel_2026-09-20.md` |
| path SNR movement | ~5–7 dB/hour per path (daegu −6.9 dB in 54 min) — two or three samples, an order of magnitude | `RESULTS.md` §First ionospheric decode |
| **delay spread** | **never measured on any real path** | `prd_channel_sounding.md` §7.3 |

### 3.2 Why delay spread is now the measurement that matters most

Two sim results made the missing number load-bearing:

* **The split-baud family is not uniformly delay-spread immune.** Doppler held at 0.5 Hz, delay swept
  alone, each rung at floor + 1 dB: rung 19 stays at FER 0.000 from 0.5 to 4 ms, but **rung 21 goes
  0.000 → 0.188 and rung 20 goes 0.000 → 0.833**. The rule is tone spacing against coherence
  bandwidth, not comb width (`tone_spacing_vs_coherence_2026-09-24.md`, `sim`). Rung 20 is the
  selected rung at 0 and −2 dB@4k on the ladder profile.
* **The coherent equalizer fails from ~4 ms.** Pre-FEC BER at `n_taps=6` roughly doubles from 2 to
  4 ms (`delay_spread_ws5.md`, `sim`).

So if real paths commonly run 2–4 ms, the mid-ladder rung that fills the 0 dB band and every coherent
rung are exposed, and no sim floor would show it. Mercury's worst measured channel is a 7 ms NVIS
path (`prior_art_arq.md`).

A second, independent channel issue: **every robust rung's floor is optimistic on slow fading** —
+0.5 to +3.0 dB on `good` (0.1 Hz), mean +1.9 dB, while meeting its declaration on `moderate` — and
the median measured path (0.239 Hz) sits nearer `good` (`floors_are_declared_on_the_wrong_channel_2026-09-24.md`,
`sim`). That one is already measurable from the Doppler corpus in hand.

### 3.3 The extractor blocker, stated correctly

`scripts/extract_sounding_channel.py` (known-payload least squares → `h(τ, t)`, validated without a
radio, 257 µs resolution floor) expects **coherent symbols**, and the robust rungs that make up most
of the corpus are split-baud. The blocker is the **modulation, not the symbol rate** — the script
already uses `SHIPPED_SYMBOL_RATE` (`STATUS.md` ~line 1056; `RESULTS.md` ~line 133).

Two routes, both usable:

1. **Coherent captures already exist.** Rungs 7 and 8 decoded bit-exact at the Philippines (2900 km)
   and Taiwan (2068 km) on 2026-09-23, including 8-frame bursts. Running the extractor on those
   captures needs no radio. Risk: `align_known_signal` loses ~16 dB on long bursts over fading
   (memory note, the-receiver-is-the-gate), and blocks below `MIN_CORRELATION` are excluded by design,
   so the yield may be zero.
2. **A split-baud extractor** (needs building): the known M-ary payload gives the channel's complex
   response at each keyed tone; its decorrelation across the comb is the coherence bandwidth, whose
   reciprocal bounds delay spread. It would turn all 63 sessions' decodes into channel measurements.

### 3.4 Which sim conclusions must wait for which measurement

| sim conclusion | depends on | measured? | before it can transfer to the sky |
|---|---|---|---|
| declared floors (`moderate`) | Doppler distribution | yes | re-state floors against the measured Doppler mix, or declare per-regime (C-series) |
| split-baud delay-spread tolerance | delay-spread distribution | **no** | S1-1 |
| coherent equalizer span (6 taps, 3 ms at 2000 Bd) | delay-spread distribution | **no** | S1-1 |
| rate controller's off-surface ceiling above 0.5 Hz | delay spread | **no** | S1-1 (`sounding_diurnal_2026-09-19.md` names it) |
| rate control tracks a moving path | SNR trajectories over hours | partly (a few samples) | S1-4, then S2 |
| Gaussian Doppler is good enough | measured-vs-Gaussian replay | yes, no measurable cost (`measured_vs_gaussian_2026-09-19.md`) | closed |
| real noise is additive | 2×2 paired | yes, at rung 8 only | extend to one robust rung (N-series) |
| `channel_sim` itself is correct | an independent simulator | **no** | N7 |

---

## 4. The claim register

One row per claim Fractor makes or depends on. Stages are where the missing evidence must come
from. Experiment ids point into §5.

| id | claim | evidence today | what is missing | stages |
|---|---|---|---|---|
| V01 | Each rung's floor holds, and `sim` floors transfer to the sky | `sim`: crawl surface on `moderate` — rungs 19/20/21/18 exact, 16 and 17 conservative by 1.0/0.5 dB (`crawl_fer_mid_rungs_2026-09-25.md`). `real-HF`: 63 sessions re-scored per frame, rung 16 156/590 frames (67/235 blocks), deepest ≈−17 dB (5–6 below floor); 17 at −1.4, 20 at −4.4 below; rung 19 67/463 frames (30/175 blocks), deepest −13.0 (2.0 below) (`corpus_redecode_per_frame_2026-09-27.md`). SSB-pair static: rung 19 12/12 at −13, rung 8 6/6 at −3.1 | per-path reliability (the corpus gives pooled rates only; in-burst SNR exists only on decodes); floors optimistic by +0.5…+3.0 dB on slow fading; coherent rungs 0–6 are 0/141 on air | N, B4, S1-4 |
| V02 | Weak-signal lead at comparable rate: rung 19 reaches −11.0 dB@4k at 56.5 bps, 5–9 dB deeper than DATAC15 and MIL-STD WF0 (−2.25) | `sim`: 7.13 dB Eb/N0 on `ccir_poor` vs DATAC15 12.45 dB on MPP, a 5.3 dB lead (`poor_channel_ladder_2026-09-23.md`); `static` column −13.5 dB ≈ 5.0 dB Eb/N0 vs DATAC15's 6.95 on AWGN (computed here). `real-HF`: rung 16 beat rung 19 **9:1** paired at identical power, McNemar p = 0.022 (whole re-scored corpus: 25:1 block pairs, p = 8e-7), explained as ≈1.0 dB margin difference plus ≈0.9 dB transmit deficit | an on-air comparison with the transmit deficit removed; the deficit's mechanism | B2, S1-3 |
| V03 | Split-baud rungs tolerate delay spread | `sim`: rung 19 immune to 4 ms; **rung 20 0.000 → 0.833, rung 21 0.000 → 0.188** at 4 ms (`tone_spacing_vs_coherence_2026-09-24.md`); `poor` (2 ms) within ±0.6 dB of `moderate` for 19/20/21 | the delay-spread distribution of real paths; the sweep beyond 4 ms (Mercury's 7 ms NVIS, PACTOR's 8.8 ms claim) | N6, S1-1 |
| V04 | Coherent efficiency: 24–27% of Shannon on fading, level with Mercury's 20–26%; G1 bar ≥ 30% | `sim`: under one FER ≤ 0.10 the coherent rungs converge to 24.3–27.2% (CLAUDE.md G1); rung 8 7.41 dB Eb/N0 on `poor` | measured with **frame timing given** — the shipped receiver does not reach FER 0.10 on fading (V05); crawl rungs sit at 3–6% of Shannon, far from any 30% bar | N5, then re-derive |
| V05 | The coherent receiver works through the shipped chain on fading | `passband-sim`: rung 8's geometry floors at **FER 0.219** through the chain on `moderate` and never reaches 0.10 (`candidate_chain_2026-09-23.md`); genie timing takes it to 0.056; two-symbol late anchor on two-tap profiles (`shipped_rung_genie_ladder_2026-09-22.md`) | the tap-alignment design gate (fit lags −P…L−1−P); a fixed lead was measured net −111 on the shipped ladder and rejected | N5, B4 |
| V06 | ~1800× dynamic range, and a ladder smooth enough to use it | `sim`: shape table (CLAUDE.md "The shape"): cliff +2 → 0 dB narrowed to **7×** (669 → 198 bps) after rungs 19/20/21 were priced; rung 8 selected at one SNR; rungs 1/5/6/7 never selected on `moderate`; **rung 8 has no FER row** (`fer_key None`), so +2 dB reads raw | rung 8 priced; a rung between 8 and 20; P9's depth rung | N4 (and WS-P design work) |
| V07 | Rate selection tracks a moving channel: measured FER surface + OLLA + Doppler gate + S2 fade fallback | `sim`/protosim: S2 at N=3/extra=4 enabled; fade arms 0/16 → 16/16 on `fade+6-to--6@10s`; deep arms **0/16** until control leaves the anchor (V12). SSB-pair: correct rung choice against an 18 dB asymmetry (`turn_protocol_on_radios_2026-09-24.md`); **did not descend** at −1.0 dB with 12 retx (`arq_recovery_and_the_fade_cliff_2026-09-25.md`, coherent-only ladder, pre-S2) | descent on real radios with the cross-fs ladder and S2 on; tracking a real multi-hour trajectory; OLLA resting at −6.6 dB (C3) | N8, B3, B5, S2-3 |
| V08 | The station's SNR estimate is good enough to select on | `sim`: coherent estimator within 0.3 dB; split-baud estimator reports signal-to-(noise+ISI) and ceilings at +6.7 dB@4k on rung 20 on a 1 ms path (`c3_estimator_ceiling_is_isi_2026-09-25.md`); 0.709 dB error at −17 dB. SSB-pair: session estimator agrees with `rung_trials` to 0.3 dB (`f5_crossfs_on_radios_2026-09-25.md`) | per-family calibration (design gate); a closed-loop 21↔20 gear-shift test (T6) | N12 |
| V09 | Window-8 SACK, multi-frame bursts, selective repeat | `real-HF` one-way: 8/8 frames from one acquisition (Taiwan 2068 km), 12/16 (Philippines 2900 km); SSB-pair: **8192 B bit-exact at −1.0 dB with retx=12** (`arq_recovery_and_the_fade_cliff_2026-09-25.md`), 8000 B incompressible bit-exact 6/6 with 11-frame bursts (megatest 2026-09-15, older stack). `sim`: positional decay within a burst on slow fading, ρ −0.758 on `good` (`burst_position_2026-09-23.md`) | selective repeat under fading on real radios; any of it on a real path | B5, S2-2 |
| V10 | HARQ recovers retransmission airtime | Chase: 0 of 24 single looks vs 5/6 with two looks at −5/−6 dB (controlled test), **0 bytes live**; ack-state clear closed negative (H3b). IR: `IRReceiver` built, `parked`; repriced 1.5–3× and capped by the 8.00 s preamble (`ir_harq_blocker_repriced_2026-09-24.md`) | a control plane that takes ack state out of the data codeword (V11), then a paired live A/B | N10, N11, B12, S2-4 |
| V11 | A short control frame is cheap and at least as robust as a data frame | `sim` waveform: 61-bit/L48 3.54 s, holds −11.0 (`prd_short_payload_frame.md`). `passband-sim` chain, `ccir_moderate`, 8 Hz dial offset, 24 trials/point (`run_short_frame_chain.py`, recorded in `prd_short_payload_frame.md` "Gate steps 1 and 2"): F0 passed (shipped rung-19 frame 24/24 at −11); 61-bit/L48 24/24, 21/24, 13/24 at −8/−11/−14; 135-bit/L48 24, 20, 10; **96-bit v4 lean control block at L48 (4.16 s, no wire change) 23/24, 21/24, 12/24**; at −14 dB short 13/24 vs shipped full 3/24, Fisher p = 0.005 | **step 2 measured 2026-09-26** (N2): the in-band win is real and the band is bounded; below rung 19's floor no control frame helps and a **bounded hold** is what is missing (N13). Then the gate, the implementation and a bench test | N2, N13, B11 |
| V12 | C1 anchor-pin gate: control on the fallback rung (cap 19) rescues deep fades | protosim, 16 seeds: `fade+6-to--13@10s` 0/16 → 13/16, `fade+6-to--18@10s` 0/16 → 14/16; keyed airtime a wash on the shallow arm (10 of 24 paired seeds cheaper); cap is a block-family rule (`c1_s2_control_is_pinned_to_the_anchor_2026-09-26.md`) | owner gate; its airtime objection is what V11 answers; bench reproduction | N2, N9, B5 |
| V13 | Delivered goodput: the ~3.8× gap from keyed rate to delivered, and the turnaround | `sim`: pedestal ~3.8× (CLAUDE.md WS-H); H2 +67.9% on a 539 B message. SSB-pair: 8 of 9 turns over the 0.5 s slot, resolve + localize + decode 0.32–0.55 s (`turn_protocol_on_radios_2026-09-24.md`); 2.26–2.71 s median under loss | bench reply-arrival distribution (H2 is gated GO on it); goodput re-priced after V11 | N15, B6, B7 |
| V14 | Integrity: no corrupted byte is ever delivered | protosim: 0 invariant violations on the matrices run; `test` fuzzing of parsers (T9). **New:** below the floor the robust receiver returns **wrong bits on nearly every miss** (full frame at −14 dB: 21 of 24) because `RungLink._receive_floor` does no CRC, so the frame **CRC-16** is the only guard; no end-to-end check was found in `arq/session.py` (grep, unverified beyond that) | a measured false-accept rate against the number of candidate decodes per window; protosim cannot model it (its receiver never returns wrong bits) | N3, B8 |
| V15 | The preamble is sized per rung, and acquisition is not the limit | `sim`: rung 16 runs L48 clean (14.60 → 8.56 s, −41%), rung 19 L48 (−24%), rungs 17/18 need L192 (`preamble_floor_per_rung_2026-09-24.md`); owner gate taken, **staged pending an on-air A/B** | the on-air A/B — every rung-16 decode in the corpus is L192 | S1-2 |
| V16 | G2: −26 dB width ≤ 2.8 kHz through the PA | generated audio: coherent 2648 Hz; rung 19 1219.0, rung 20 1634.3, rung 21 880.0 Hz; mechanism for widening is IMD3 at −25…−35 dBc (`plan_par_and_compliance.md`). Through a PA: **never** | the measurement, per drive, per family | B1 |
| V17 | Station identification | gate taken 2026-09-24 (CW ID for the sounding harness, periodic ID frame for the deployable); **not implemented**; the 63 keyed sessions carried no callsign | build, then verify on a receiver | B10, S1-6 |
| V18 | Listen-before-talk protects conventional occupants | `sim`: 50% point ≈ −1 dB@4k on rung 8, 0/40 false busy on band noise, 0/10 at robust floors — the stated limit (`a8_busy_detector_bound_2026-09-26.md`) | a real receiver's AGC; a real occupant | B9 |
| V19 | G4: real time on a Pi 4 | kill-gate anchor `M4_PER_SLOT_S = 0.07` vs 0.334 s, since reduced to 0.115 s by two bit-exact Python changes (`RESULTS.md:172`, `prd_rust_port.md:570`); bench decode 0.093–0.147 s on a Mac | any measurement on a Pi of the current receiver | Pi-1, Pi-2 |
| V20 | The station survives long operation | G soak stopped 4/10 (battery) on 2026-09-15, older stack; T3 never run | a 24 h accelerated soak; a multi-hour sky session | B8, S2-5 |
| V21 | The simulator is right | `channel_sim` validated against closed-form limits; the HackRF emulator reuses the same model | an independent cross-check (Mercury's standard) | N7 |
| V22 | The transmit chain radiates what the model assumes | `real-HF`: "80 W" radiated 42.2 W (rung 16) / 33.8 W (rung 19) average; rung 19 0.9 dB below rung 16 at identical commanded power, 5 of 5 steps, mechanism open (`transmit_chain_2026-09-23.md`) | envelope PAPR per family and the deficit's mechanism, measured outside the rig's meters | B2 |

---

## 5. Experiments by stage

Instruments are named where they exist; "build" means none exists. Falsifiers are the
pre-registrations. Parity column refers to §1.1.

### 5.1 Stage `none` — runnable now

| id | experiment | instrument | pass criterion | falsifier (written now) | parity | deps |
|---|---|---|---|---|---|---|
| N1 | Short frame through the station chain | `scripts/run_short_frame_chain.py` | **done, passed** (V11): F0 24/24; short frames not worse than their waveform-level results | F1 did not fire | PT5 | — |
| N2 | Short control frame priced in delivered terms (gate step 2) | `scripts/run_short_control_protosim.py`, 16 seeds, ten arms | **done 2026-09-26 — the falsifier FIRED, and located the band.** First it found a design gap: an armed receiver never listened for short control (during a fade neither station has `expect_control`; 33 keyed, 0 decoded), so an armed receiver must always try the short candidate. With that, **in rung 19's own block family** the win is consistent: `fade+6-to--6` 16/16 at 168 s air against the full-frame arm's 345; `fade+6-to--13` 14/16 delivered **during** the fade against 7/16. **Below it**, pinning control to rung 19 lost `static-15-robust` 16/16 → 0/16 (it overrode working deep robust control; a family-aware variant restores 16/16), and nothing recovers `fade+6-to--18`, where the full-frame arm's 14/16 all landed after the fade lifted | short control costs completions the full-frame arm had — **fired below the band, not in it** | PT5, PT6 | N1 |
| N3 | False-accept rate of the robust receive path | build: feed noise-only and below-floor windows through the deployable's full pass plan (six robust rungs plus any short geometry), count CRC-16 passes and session-layer rejections | *proposed:* expected false accepts over a 24 h soak at the measured windows/hour **< 0.01**, from the measured per-candidate CRC pass rate × candidates per window | the CRC-16 pass rate on wrong-bits outputs exceeds 10 × 2⁻¹⁶ (i.e. they are not uniform), or the product exceeds 0.01/day — then CRC-16 alone is not an adequate guard and a stronger check is a wire gate | PT7 | — |
| N4 | Price rung 8 (the last `fer_key None` rung) | the coherent surface harness (`run_goodput_selection_campaign._measure` via `run_poor_channel_ladder.py coherent`), through the shipped chain | rung 8 gets a measured row on every surface channel; the ladder profile's `*` at +2 dB disappears | the measured row changes the selected rung at no SNR (then the row was not load-bearing — record and close) | PT2 | best after N5 |
| N5 | Coherent receiver timing (tap-alignment design gate) | the genie-ladder harness (`shipped_rung_genie_ladder_2026-09-22.md`) with the non-causal fit | rung 8 through the chain reaches FER ≤ 0.10 on `moderate`; no loss on any AWGN row; paired net-positive across rungs 0/4/8 × good/moderate/poor/AWGN | paired net-negative on the shipped ladder, as the fixed 2-chip lead was (111 won, 222 lost) | PT2, G1 | owner gate before code |
| N6 | Delay-spread sweep extended to 7 and 8.8 ms, every rung at floor + 1 dB, Doppler fixed | `scripts/run_delay_spread_rung_sweep.py --at-floor-plus 1` (robust); `scripts/run_delay_spread_bench.py` (coherent, post-FEC FER this time) | a published tolerance per rung: the largest delay at which FER ≤ 0.10 at floor + 1 | rung 19 exceeding FER 0.10 at ≤ 4 ms would falsify its immunity claim; rung 20's failure at 4 ms is already recorded | G1 | — |
| N7 | Cross-check `channel_sim` against an independent reference | build: (a) generate FT8 with WSJT-X's `gen_ft8wave` (as `ft8_probe.py` does), fade it through `ccir_moderate`, decode with `jt9`, and compare the 50% point with QEX 2020 Table 6's mid-latitude-moderate row; (b) optionally run the same waveform through an external Watterson (PathSim or codec2 `ch`) used as a tool only | agreement within **±0.5 dB** (*proposed*; Mercury achieved ±0.2) | disagreement > 1 dB — then every `sim` floor carries that offset until explained | PT3 | — |
| N8 | Rate control against measured trajectories | `arq/protosim.py` scenarios built from measured SNR knots (5–7 dB/hour) and a Doppler that switches surface channel mid-session | 0 invariant violations; completion ≥ the static-channel arm at the same mean SNR; no session lost where a rung was above its floor | a completion loss on a trajectory whose SNR never went below the deepest rung's floor (a PT6 violation) | PT6 | — |
| N9 | The combined control-plane matrix at 24+ seeds | `scripts/run_c1_control_rung.py` plus N2's short-control arm, both walk-restart variants | anchor-pin gate plus short control dominates shipped on completions with no invariant violation on the ten standing arms | any arm where it loses completions (the cap-20 hang is the precedent) | PT6 | N2 |
| N10 | Chase delivering bytes once ack state leaves the data codeword | protosim + `run_two_station_sim.py`, paired | combining delivers bytes at −5 dB@4k where no combining delivers 0, paired, ≥ 24 seeds | combines occur and delivered bytes do not move (the H3b result again) | PT4 | V11 implemented |
| N11 | IR-HARQ with short increments | `fec.harq.IRScheme` + the 135-bit/L48 geometry | retransmission airtime per recovered frame ≥ 2× lower than a full resend at equal delivery (*proposed*; repriced ceiling 1.5–3× with L192, uncapped with L48) | < 1.5× — then IR is not worth its second block length | PT4 | N2 |
| N12 | Per-family SNR estimator calibration, closed loop | protosim with the split-baud ISI ceiling modelled; T6 gear-shift arm 21 ↔ 20 | no oscillation (≥ 3 alternations in 10 key-downs) on a 1 ms path from +3 to +10 dB | oscillation present — the estimator needs per-family offsets (design gate) | PT6 | — |
| N13 | **A bounded hold below rung 19's floor** — Mercury's third fade-cliff element, the one Fractor lacks | build (design gate first): hold the session through a run of silence the ladder has no audible control rung for, bounded by a timer, instead of spending the give-up budget; measured on `fade+6-to--18@10s` and `static-15-robust` in protosim | `fade+6-to--18` completes at least as often as the full-frame fallback arm (14/16) at **less** airtime, with the completions still counted honestly as after-recovery; no loss on any other arm; 0 invariant violations | the hold turns a lost session into a hung one (a `liveness` violation — D2's precedent), or costs completions elsewhere | PT6 | N2 |
| N15 | Delivered goodput through the whole station | `scripts/run_station_sim.py`, then regenerate `scripts/run_ladder_profile.py --markdown` | pedestal ratio re-measured after V11; the ~3.8× reported with its operating point | — (a measurement, not a claim) | PT2 | N2 |

### 5.2 Stage `bench` — radios, dummy loads, SDR

Every bench session starts with B0. Each experiment names the radios because the pair is not
symmetric.

| id | experiment | instrument | pass criterion | falsifier | parity | deps |
|---|---|---|---|---|---|---|
| B0 | Re-baseline the operating point on the night | `two_station_bench/rung_trials.py`, FTX-1F → IC-7300, rung 8 and rung 19 at 3 drives | SNR@4k per drive measured, spread ≤ 1 dB over 8 key-downs | spread > 1 dB or a drift: stop, the bench is moving | — | — |
| B1 | **G2: −26 dB width through the PA** | IC-7300 (the on-air rig) at up to its full output into a dummy load rated for it, a sampler/attenuator into the AirSpy HF+; per family (coherent, 16, 19, 20, 21), continuous modulation ≥ 40 000 symbols (never one burst — the Japan lesson), drive swept from under-driven to past ALC knee; build the analysis around `modem.spectrum.occupied_bandwidth` | F0: a clean reference signal measures its known width. Then: −26 dB width ≤ **2700 Hz** (the strictest of US 2800 / IARU R1 2700) and 99% ≤ 3000 Hz at every drive up to a published **max-average-power line** per family, with the jurisdiction on every number | the width exceeds 2800 Hz at the operating point the station actually flies (ALC just deflecting, `--tx-peak 0.066`, A4b) — then the flown operating point is not US-legal and flights stop until the line is set | PT8 | B0 only; needs a high-power dummy load |
| B2 | Transmit deficit and envelope PAPR | AirSpy envelope capture per family at identical commanded power (`airspy_tx_quality.py` pattern) | rung 19's radiated deficit against rung 16 either reproduced with a named mechanism or absent outside the rig's meters; envelope (not sample) PAPR per family | deficit present on the SDR and unexplained by envelope PAPR — then the on-air 9:1 has a transmit-side cause the sim cannot represent | PT8, V02 | B1 set-up |
| B3 | F5 on radios: does the ladder descend with robust rungs available | `f5_paired.sh` (in `docs/bench_results/two_station_bench/` today; a concurrent session is moving bench scripts to `scripts/bench/`), `--allow-cross-fs` both ends, current stack (S2 on, 19/20/21 priced), paired arms alternated in one session at the recovering drive measured in B0 | McNemar-significant improvement in completion for the full ladder over the coherent-only ladder, ≥ 10 pairs; at least one robust rung keyed | no descent into a robust rung in any session where the peer's SNR is below rung 8's floor (the 2026-09-25 stall reproduced on the current stack) | PT6 | B0 |
| B4 | Floors through real radios under fading, one-way | HackRF store-and-forward emulator re-targeted to 28.58 MHz between FTX-1F and IC-7300; `good`/`moderate`/`poor`/`flutter`, and a measured-fading replay; ≥ 48 trials/point | each rung's FER ≤ 0.10 point within ±1.5 dB of its `sim` surface on the same profile | any rung > 2 dB worse than its surface on the same profile — the radio chain under fading costs what sim does not model | PT3, V01 | emulator re-target (build) |
| B5 | Two-way ARQ under fading on real radios | build: seeded per-direction channel on RX audio in the station's capture path (Watterson, measured-fading replay, real noise); run protosim's standing fade arms on the radios | completion rate per arm within the binomial interval of protosim's on the same arm; 0 integrity violations | bench completion significantly below protosim on any arm (Fisher p < 0.05) — protosim is missing something real | PT1 rehearsal, PT6, PT7 | B0; N9 and V11 implemented for the relevant arms |
| B6 | H2's reply-arrival distribution | `two_station_exchange.py` + `lateness_report.py`, ≥ 200 turns, loaded transfers | the distribution published; then D3c A/B paired shows a delivered gain with 0 extra late replies | narrowing the search window produces late or missed replies the wide window did not | PT2 | B0 |
| B7 | Turnaround constants, measured and published | same logs as B6 | the slot constant set from the measured p95, and **0 turns past slot + guard** over ≥ 200 turns (*proposed*) | — | PT1 | B6 |
| B8 | Accelerated 24 h soak (T3) | `two_station_exchange.py` looped with a watchdog; incompressible payloads | 0 integrity violations, 0 hangs, 0 stuck PTT, 0 orphaned `rigctld`; memory and CPU flat | any corruption, or one hang requiring a cable replug | PT7, PT9 | B0; external power on the FTX-1F |
| B9 | LBT on a real receiver | `modem/channel_busy.py` bound to the station; HackRF plays a conventional occupant at stepped levels; an AGC step as the `max_busy_s` case | CONNECT withheld with an occupant at ≥ 0 dB@4k; released within the hang time after it stops; 0 false busy over ≥ 1 h of empty band; the 180 s bound releases after an AGC step | a false busy that latches, or an occupant at +3 dB@4k not detected | PT8 | — |
| B10 | Station ID | build (gate taken): CW ID in the sounding harness, periodic ID frame in the deployable | the ID decodes on an independent receiver on every transmission period, at the interval the named jurisdiction requires | an identified-transmission gap longer than the jurisdiction's interval | PT8 | build |
| B11 | Short control frames on the radios | the implemented short geometry, `rung_trials.py`-style paired against full frames at the rung-19 floor and 3 dB below | short control decodes at least as often as a full frame at every level, and its key-down is ≈ 4.2 s | significantly worse than full frames at the floor (Fisher p < 0.05) | PT5 | V11 gate and implementation |
| B12 | Selective repeat and Chase in the partial-loss regime | drive between the clean and collapse points (0.09–0.08 on 2026-09-25, re-measured in B0) | transfers complete with retx > 0; with the control plane moved, combines produce delivered bytes | combines logged and delivered bytes unchanged | PT4 | N10 |

### 5.3 Stage `sky-1` — one station, KiwiSDR fan-out

Cast wide: 5–6 receivers across distance bins beats one reasoned target (A5), and every flight
carries rung 16 as the proven control rung (the Europe null had no other way to be read).

| id | experiment | instrument | pass criterion | falsifier | parity | deps |
|---|---|---|---|---|---|---|
| S1-1 | **Delay spread on real paths** | first the existing rung-7/8 captures (no radio); then keyed coherent bursts on 15 m/20 m and, if built, the split-baud extractor over all sessions; `extract_sounding_channel.py`, reported against the 257 µs floor | an RMS delay-spread distribution over ≥ 10 path-sessions (*proposed*), each paired with its Doppler | p90 ≥ 2 ms falsifies the assumption behind rung 20's placement and the coherent rungs' fading surfaces; ≥ 4 ms means the equalizer span is too short | PT3 | B2 for power; S-captures exist |
| S1-2 | P11: L48 against L192 on rung 16 | `run_active_sounding.py`, both variants interleaved in one session, paired per receiver | ≥ 30 discordant-or-concordant pairs; L48 not significantly worse (McNemar p ≥ 0.05) → flip the default | L48 significantly worse → the staged gate is withdrawn | PT2 | B1 (so the operating point is legal) |
| S1-3 | Rung 19 against rung 16, deficit removed | commanded power adjusted by B2's measured deficit; paired per receiver; stratified by rung-16-estimated path SNR | the paired gap consistent with the sim's ≈1.0 dB margin difference | rung 16 still wins ≥ 5:0 with power equalised — the gap is in the waveform on real fading | V02 | B2 |
| S1-4 | Per-path floor reliability | a strong control rung beside each test rung gives a path SNR even when the test rung fails; logistic fit of decode against that SNR | each rung's fitted 90% point within ±2 dB of its declared floor | any rung's 90% point > 2 dB worse than declared on the median path | V01 | — |
| S1-5 | A file delivered one-way (A7, reduced) | multi-frame coherent bursts plus the existing session reassembly; no ACK | a whole file reassembled bit-exact at ≥ 1 receiver | — (a demonstration) | nice-to-have | — |
| S1-6 | Station ID heard on air | B10's CW ID, recorded by the fan-out | identifiable callsign at the receivers that decode data | — | PT8 | B10 |

A KiwiSDR cannot stand in for B1: its dynamic range and front-end are unknown, and a −26 dB
measurement needs a clean ≥ 40 dB span.

### 5.4 Stage `sky-2` — a second station

The first session should be where the evidence says a path exists. A5 measured a **40 m NVIS plateau
peaking +5 dB at 273 km**; a second operator 150–300 km away on 40 m is the shortest route to a real
ionospheric two-way path. The 6 m field day (A3) is worth running as a rehearsal, but a local 6 m
path is `real-radio-OTA`, not `real-HF`, and does not close G3 unless the path is ionospheric
(sporadic-E).

| id | experiment | instrument | pass criterion | falsifier | parity | deps |
|---|---|---|---|---|---|---|
| S2-1 | First two-way session over the ionosphere | `station_v0_03.py` both ends; a KiwiSDR near each end records both directions as an independent witness | a complete, bit-exact session with a clean close | — (a first) | PT1 | Gate B |
| S2-2 | The campaign | as S2-1, repeated across ≥ 2 paths/bands and times of day | PT1 and PT2 met; delivered goodput published against witness-measured in-burst SNR | completion rate significantly below the protosim prediction for the witnessed SNR trajectory | PT1, PT2 | S2-1 |
| S2-3 | A fade on air | long sessions across dusk or a band change | the ladder descends (S2 fires, control survives), and the session completes or recovers | a session lost while a robust rung was above its floor per the witness | PT6 | S2-2 |
| S2-4 | Soft combining on air | Chase/IR enabled against disabled, alternated | combined arm delivers more bytes, paired | no difference over ≥ 10 pairs | PT4 | N10/N11 shipped |
| S2-5 | A multi-hour session | as S2-2 | no hang, stuck PTT or corruption | any | PT9 | B8 |

### 5.5 Stage `Pi`

| id | experiment | instrument | pass criterion | falsifier | parity | deps |
|---|---|---|---|---|---|---|
| Pi-1 | Stage 0: reconcile the anchor | the current receiver on a Pi 4, threads pinned, `time.process_time`, repeated, per rung; report the Pi/Mac **ratio** | one number replaces `M4_PER_SLOT_S = 0.07` against the measured 0.334 / 0.115 s | — (a measurement) | PT10 | — |
| Pi-2 | Slot fits on a Pi | the station's own `fits` police, two Pis over sound cards (`scripts/run_two_pi_*.py`) | decode/airtime < 1 on every rung and the slot fits at the median | `prd_rust_port.md` §9: if the shortfall is slot count rather than per-slot cost, the port is deferred | PT10 | Pi-1 |

---

## 6. The charted path

Four stages with gates between them. `none` and `Pi` run in parallel with everything; B1 has no
dependency on anything and closes G2 on its own.

```mermaid
flowchart TD
  N0["none: harness F0s, simulator cross-check (N7), delay sweep to 8.8 ms (N6)"]
  N1["none: short control priced (N2), false-accept bound (N3)"]
  N2["none: coherent timing gate (N5), price rung 8 (N4)"]
  GA{"Gate A: design gates taken, protosim clean"}
  B1["bench: G2 through the PA (B1)"]
  G2(("G2 closed"))
  B2["bench: re-baseline, F5 descent, short control on radios"]
  B3["bench: fading in the loop (B4 one-way, B5 two-way)"]
  B4["bench: soak, turnaround constants, LBT, ID"]
  GB{"Gate B: bench agrees with protosim"}
  S1["sky-1: delay spread, L48 A/B, per-path floors"]
  GC{"Gate C: channel model confirmed or corrected"}
  S2["sky-2: two-way HF sessions"]
  G3(("G3 closed, PT1-PT7"))
  PI["Pi: Stage 0 kill gate"]
  N0 --> N1 --> GA
  N0 --> N2 --> GA
  B1 --> G2
  GA --> B2 --> B3 --> B4 --> GB
  S1 --> GC
  GC -. "resurvey sim if corrected" .-> N0
  GB --> S2
  GC --> S2
  S2 --> G3
```

| gate | go when | no-go means |
|---|---|---|
| A | N2 has run (done: its falsifier fired below rung 19's floor and held in-band, so the short-control gate is scoped to the k=972 family plus the receive rule); the owner has taken or refused the short-control, anchor-pin and tap-alignment gates; N13's bounded hold is designed; N3 gives a false-accept bound; the suite is green | the control plane is not ready for radios; bench runs would re-measure the shipped stall |
| B | B3 descends; B5 matches protosim within its interval on every arm run; B8 clean; B7 constants published | the implementation and the model disagree — fix that on the bench, where it is cheap, before spending a second operator's time |
| C | S1-1 has a delay-spread distribution; S1-4's floors are within ±2 dB on the median path | re-run the affected `sim` surfaces against the measured channel (N6, N7 and the crawl surface) before trusting any sky-2 prediction |
| parity | PT1–PT9 met with the evidence class each names | the gap is stated per target, not in aggregate |

---

## 7. Prioritisation

### 7.1 The critical path to parity, in order

1. **B1 — G2 through the PA.** Needs only the bench, not the sky, and closes a whole acceptance
   condition in an afternoon. It also decides whether the operating point every flight uses is
   legal in the USA.
2. **N2 → gate → B11 — the short control frame, in its own band.** N1 and N2 have run. In rung 19's
   block family (down to about −13 dB) it moves PT5 (cheap ACK), unblocks PT4 (Chase needs ack state
   out of the codeword; IR needs a cheap increment) and answers the anchor-pin gate's airtime
   objection (PT6). It is **two pieces**: short control plus the rule that an armed receiver always
   listens for it. **Below the band it is not the answer** — N13's bounded hold is, and that is a
   separate design item.
3. **B3 and B5 — the link on real radios, under fading.** Every link claim today is `sim` or a
   static SSB-pair. Running protosim's fade arms on the radios is the test that makes a sky-2
   session a confirmation rather than a debugging trip.
4. **S1-1 — measure delay spread.** Three sim claims (rung 20's placement, the coherent fading
   surfaces, the off-surface ceiling) cannot transfer without it, and part of it needs no radio.
5. **S2-1/S2-2 — two-way sessions over the ionosphere.** The one thing every incumbent has and
   Fractor does not. Needs a second operator; 40 m NVIS at ~270 km is the evidence-backed first path.

Close behind, and cheap: **N3** (false accepts — a correctness question every longer soak makes more
likely to bite), **N5** (the coherent receiver is the reason rungs 0–8 lead only as waveforms), and
**N7** (the simulator has never been checked against anything but closed-form limits).

### 7.2 Nice-to-have

S1-5 (one-way file delivery), N11 (IR-HARQ, after N2), N12 (estimator calibration), S1-3 (rung 19
vs 16 on air — informative, but the floor question is settled in sim), a P9 depth rung, and 64-QAM
(C2b measured it should not ship).

### 7.3 What only hardware closes

No laptop work closes a goal: G2 needs the bench, G3 needs `sky-2`, G4 needs a Pi. Stage `none` moves
G1 and de-risks the rest. When access returns partially, the order is **bench first** (B1 closes G2,
B3/B5 prepare G3), then sky-1 (S1-1, S1-2), then sky-2.

---

## 8. Already proven — not to be re-proven

So the plan does not spend radio time on settled questions.

| proven | class | stack | source |
|---|---|---|---|
| two-way turn protocol, ACKs, rate adaptation and a clean close on real radios (29 B each way, 3 key-downs, rung 5 and rung 7 chosen correctly against an 18 dB asymmetry) | SSB-pair | v0.03, 2026-09-24 | `turn_protocol_on_radios_2026-09-24.md` |
| selective repeat carrying 8 kB bit-exact at −1.0 dB@4k with 12 retransmissions | SSB-pair | v0.03, coherent-only ladder, pre-S2 | `arq_recovery_and_the_fade_cliff_2026-09-25.md` |
| an 8 kB cross-fs session completes (`rc=0`, 149.9 s) with all fifteen rungs in the ladder | SSB-pair | v0.03, 2026-09-25 | `f5_crossfs_on_radios_2026-09-25.md` |
| streaming receive closes the timed exchange: 3 kB bit-exact both ways, legacy control fails | SSB-pair | 2026-09-14, older stack | `ws2_on_air_2026-09-14.md` |
| full ARQ contact over the air, 400 m and 5 km; live rate adaptation 8 → 4 → 0 | real-radio-OTA | older stack, 2400 Bd era | `RESULTS.md` rows at lines 267–268 |
| waveform floors on real paths; multi-frame burst one-way (8/8, 12/16); 9212 km | real-HF | current waveform | `validation_table_regenerated_2026-09-23.md`, CLAUDE.md A2/G3 |
| Gaussian Doppler shape costs nothing measurable | sim vs measured | — | `measured_vs_gaussian_2026-09-19.md` |

What these do **not** cover, and why they are still in §5: none ran on the current stack (S2 on,
19/20/21 priced) under fading; the 2026-09-24/25 ladder never held a robust rung in a descent; and
none crossed the ionosphere.

---

## 9. Contradictions found while writing this (reported, not fixed)

1. **A3 cannot close G3 as G3 is written.** CLAUDE.md A3 ("6 m two-station field day — the only route
   to ARQ/turn/burst evidence") against G3 ("proven on a real ionospheric path") and `RESULTS.md:42`
   (6 m short path is `real-radio-OTA`, not an HF ionospheric channel). ARQ and turn evidence also
   already exist at SSB-pair and `real-radio-OTA` class (§8).
2. **Bench docs mislabel their class.** `turn_protocol_on_radios_2026-09-24.md:3`,
   `f5_crossfs_on_radios_2026-09-25.md:3`, `arq_recovery_and_the_fade_cliff_2026-09-25.md:3`,
   `rung19_floor_on_radios_2026-09-25.md:3` and `two_station_bench_map_2026-09-24.md:3` say
   `RF-bench`; by `RESULTS.md:39–41` two transceivers into dummy loads is `SSB-pair`.
3. **The delay-spread immunity claim is stated more broadly than the evidence.**
   `protocol_comparison.md` §2 and §12 and `prior_art_phy.md` §12.3 call it structural, and
   `prior_art_phy.md` §13 item 3 is still listed open. Since then the crawl surface carries
   `static/good/moderate/poor/flutter` for all six robust rungs, and
   `tone_spacing_vs_coherence_2026-09-24.md` measured rung 20 0.000 → 0.833 and rung 21 0.000 → 0.188
   from 0.5 to 4 ms. Immunity holds for rungs 16, 18 and 19 and fails for 20 and 21. The `good`
   column also fires item 3's own falsifier (> 2 dB worse than `moderate`) for rungs 17, 18, 20, 21 —
   by slow fading, not by delay spread.
4. **`prior_art_arq.md`'s Mercury scoreboard is stale** (~lines 507–532): "8828 km" (record 9212),
   "seeded virtual-clock protocol A/B: none" (`arq/protosim.py` built 2026-09-23), "listen-before-talk:
   no sensor" (built 2026-09-26).
5. **`protocol_comparison.md` disagrees with itself on Mercury's on-air throughput.** §3's
   "Real-world observed" row gives Mercury "ARQ goodput 50–142 B/s incl. ACK cycle"; §10 says
   quantitative on-air throughput is "none in the repository", as does `prior_art_arq.md`. The 50–142
   figure is probably bench.
6. **G4's kill-gate anchor is stale.** CLAUDE.md R1 reads "`M4_PER_SLOT_S = 0.07` against a measured
   0.334 s"; the anchor decode fell to 0.115 s after two bit-exact Python changes (`RESULTS.md:172`,
   `prd_rust_port.md:570`), and the 2026-09-24 bench measured decode at 0.093–0.147 s.
7. **Two denominators for the coherent on-air evidence.** CLAUDE.md G3 counts frames within a
   re-decoded burst (rung 8 4/4, rung 7 4/4); the regenerated table counts blocks (rung 8 1/88, rung 7
   4/40). Both are right; a reader comparing them will not know that.

---

## 10. Unverified in this plan

* The rung-19 `static` crossing (−13.5 dB, ≈ 5.0 dB Eb/N0) is computed here from the shipped surface
  with a conservative first-crossing rule; the published docs give no `static` figure for 19/20/21.
* Whether any end-to-end integrity check exists above the frame CRC-16 was checked only by grepping
  `arq/session.py` and `arq/compression.py`; compressed payloads may inherit their codec's check.
* Whether the HackRF emulator can be re-targeted to 28.58 MHz at usable dynamic range between the HF
  pair has not been tried.
* Whether the 2026-09-23 rung-7/8 captures clear `MIN_CORRELATION` for the extractor is unknown.
* Thresholds marked *proposed* are this plan's, not repo conventions, and want owner review.
