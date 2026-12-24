# Fractor results — the claims register

Every headline claim, its evidence class, its conditions, and how to reproduce it.
**This is the one place numbers live.** Other docs link here rather than restating
figures — if a number appears elsewhere without a link, this table wins.

> **Convention change, 2026-09-06 (P1 task 1.1 / review R3, R11).** Every fading-channel FER,
> threshold and floor figure in this file that predates this date was measured with the noise
> scaled to each frame's *realised faded* power, which divides flat-fading outage out of the
> curve, and on a Watterson generator that at 0.1 Hz produced a static draw per frame. Both are
> fixed (`channel_sim.awgn.tx_power` — noise referenced to the *transmit* power, before the fade;
> `channel_sim.watterson` — a time-continuous tap process). Measured consequence: the Phase-2
> breakpoint thresholds rise **+6 dB** on `good`/`moderate`; each rung's FER ≤ 1% point on the
> regenerated surface sits **+6–10 dB** higher; the pre-change fading figures read **5–8 dB
> optimistic at FER ≤ 0.05** and are **not comparable** to anything measured after this date.
> AWGN figures are unaffected (the two conventions coincide). Rows below are restated as their
> harnesses are re-run at their published operating points; a row still carrying a pre-2026-09-06
> number is marked as such. The new figures are a **lower bound** on delivered performance — a real
> ARQ link retransmits out of a deep fade, which single-shot FER does not model; the modem did not
> get worse, the measurement did.
> The corrected numbers are a **lower bound on delivered performance**, not a statement that the
> modem got worse: every sweep reports single-shot FER, and a real ARQ link retransmits out of a
> deep fade (selective repeat, Chase combining) — the outage the old normalisation deleted is
> exactly what the link layer exists to survive. The floor family (10 Hz flutter) is essentially
> unmoved; the slow-fading coherent family carries the whole shift.

## Evidence classes

Each claim is tagged with what actually backs it. They are *not* interchangeable —
the whole point of the tag is to keep a simulation result from quietly reading as an on-air one.

| Tag | Means |
|---|---|
| `sim` | Symbol- or sample-rate simulation through the `channel_sim` Watterson/AWGN model. |
| `model-sim` | A statistical surrogate whose decode probability is derived from the ladder's own floor constants, not measured on the PHY (`arq.two_station_sim.StatChannel`), and/or the analytic airtime model (`CostModel`) — arithmetic over declared rung parameters with no PHY in the loop. **Weaker than `sim`**: it cannot discover a waveform's behaviour, only restate the constants it was given. `scripts/run_statchannel_calibration.py` measures how far it sits from the measured FER surface. |
| `passband-sim` | Simulation through the real passband audio chain (√2·Re transmit, real-audio AWGN) at a real sound-card rate — the waveform a radio would actually emit, minus the radio. |
| `stack-sim` | The deployable stations as shipped (station, TNC, host), each its own process and possibly its own machine, in **real time**, exchanging audio over a software medium that applies the `channel_sim` model, with PTT and dial through a rigctld-protocol rig server (owner 2026-11-08). Real software, clock and CPU; **no** radio, sound card or RF. |
| `sound-card` | Real DAC→cable→ADC between two independently-clocked USB sound cards (Digirig / two Raspberry Pis), channel injected in software. |
| `RF-bench` | Real analog RF on the bench, no radiated HF path: HF transceivers into dummy loads (the IC-7300 / FTX-1F bench, observed by the radios or an SDR), or two HackRFs radiating at 915 MHz. Real front ends, PAs and LO phase noise — **no** ionospheric multipath or Doppler. The finer `SSB-chain` / `SSB-pair` tags below predate it. |
| `SSB-chain` | A real HF SSB **transceiver** TX chain: a Lab599 TX-500 keyed into a dummy load, received on an RSPdx-R2 SDR over a short near-field link. Proves the radio's audio processing (ALC, compander, crystal filter, mic codec, PTT, Digirig) preserves the waveform — **not** a real ionospheric path. |
| `SSB-pair` | Two real HF SSB **transceivers coupled through dummy loads** — a real transmit chain into a real *receive* chain (AGC, crystal filter, IF, mic/speaker codec), with no SDR standing in for either end and no radiated path. Stronger than `SSB-chain`, which proves one radio's transmit side into an SDR; weaker than `real-radio-OTA`, which radiates. **Not** an ionospheric path. |
| `real-radio-OTA` | A complete link between **two independent transceivers over the air** — Lab599 TX-500 ↔ Icom IC-7300 on **50.153 MHz (6 m)**, DigiRig audio + CAT/PTT each end. Real radios, real radiated RF path (400 m and 5 km, Tokyo urban), real oscillator offset — but a 6 m short-path, **not** an HF ionospheric channel. |
| `real-HF-channel` | The **channel** measured over a real HF ionospheric path — a known carrier from a standard time station, captured on GPS-disciplined receivers. Real ionosphere, real Doppler and fading. **No Fractor waveform is transmitted or decoded**, so it says nothing about the link; it constrains the *model* the link is simulated against. |
| `real-HF` | A **Fractor waveform** over a real HF ionospheric path. **First entries 2026-09-21** (§First ionospheric decode). A row here means frames were transmitted and recovered bit-exact over the ionosphere; it does **not** mean a link closed — nothing two-way, no ARQ, no session. Do not read a `real-HF-channel` row as one of these. |

## Current status (one place)

Monkey #1, the deep-SNR / fast-fading waveform (design.md §4.3), is caught: the live floor is
rung 6 at −22.7 dB@4k (`sim`, bench-confirmed); −30 dB was a genie-sync bound on a deleted family.
The coherent ceiling is 6568 bps raw on AWGN (`sim`), 0.88× PACTOR-4's ≈ 7500 coded raw. The whole hybrid PHY, its ARQ layer, and adaptive rate
control run **bit-exact over real, independently-clocked hardware** (sound cards and
a 915 MHz HackRF RF link). **All unit tests pass.** As of 2026-09-13 the ladder also
closes through two real SSB transceivers' own receive chains (§Two-transceiver SSB
bench), retiring the last bench-provable unknown. The open frontier is `real-HF` —
see [`docs/archive/project_tracker.md`](archive/project_tracker.md).

As of 2026-09-19 the **channel** under all of the above has been measured over real
ionospheric paths for the first time (§The channel itself). It changed one thing and
confirmed another: `channel_sim`'s Gaussian Doppler spectrum is **wrong about the
ionosphere** and **harmless to this receiver** (< ~0.15 dB), while the profiles'
*stationarity* assumption does not survive contact — no path stayed inside one CCIR
band over three hours.

**2026-09-21: the waveform crossed the ionosphere.** Fractor frames were transmitted
from JA1CALL (PM95tq) at 80 W on 14.118 MHz into one HF20X vertical and recovered
**bit-exact** at up to **8294 km** (§First ionospheric decode). Only the robust
crawl rungs closed, and their `sim`-derived SNR floors held **to ~2 dB, slightly
conservative**. This is the first `real-HF` evidence in the project.

**2026-09-23: the coherent rungs closed and the multi-frame burst is proven on air.**
Rungs 3 (669 bps) and v4 rung 7 (1269 bps) both decoded bit-exact at the Philippines, 2900 km,
on 21.080 MHz at 52–61 W — the first coherent rungs to cross, and the first rungs with
`max_burst_frames > 1` to do so. Re-decoding the same key-down for every frame rather
than the first gives **4/4 on rung 3 and 4/4 on rung v4-7 behind one acquisition preamble**;
an 8-frame burst to Taiwan returned **8/8**; a 16-frame burst to the Philippines returned
**12/16**, losing frames 8 and 13–15. That last result is the first real-path evidence
that frames fail **individually within a burst** rather than all-or-nothing — the
behaviour the SACK layer exists for, previously a design assumption; the per-frame
re-decode of 2026-09-27 added a second partial burst, rung v4-7 **4/16** at the Philippines,
frames [0, 4, 6, 7], with no clustering at the end. The airtime contrast
is the protocol's whole argument, visible in one key-down: rung 3 carries 8 frames in
**16.1 s** where rung 4 needs **120.3 s**, because the crawl family pays a full
acquisition preamble per frame and a coherent burst pays one for all of them.

**The corpus, not the anecdote.** Decode outcomes had only ever existed as terminal text;
they are now regenerable, and `validation_table.py` aggregates all **63 sessions**
(§First ionospheric decode). Distance record **9212 km** (rung 4, Palmerston North, NZ,
−10.6 dB@4k on 21.080 MHz), and on that path the ladder bracketed itself exactly as its
declared floors predict — rung 4 failed 4.7 dB below its floor while rungs 5 and 6
decoded 2.2 and 1.0 dB above theirs. Re-scored per frame on 2026-09-27, **five of the six
robust rungs** have decoded below their declared floors (4, 5, 7, 8, 9; rung 6 sits at
+0.5), rung 4 by 5–6 dB (≈−17 dB@4k, deepest stable decode −16.9) and rung 7 by 2.0
(−13.0 dB@4k) — [`bench_results/corpus_redecode_per_frame_2026-09-27.md`](bench_results/corpus_redecode_per_frame_2026-09-27.md).

**2026-09-27 → 2026-10-06: the emission is legal through a PA, and the link works two-way on
real radios — on the bench.**
* **−26 dB width 2520–2550 Hz** through the IC-7300's PA at every power 5–100 W (US ≤ 2800, IARU
  R1 ≤ 2700, JA 99% ≤ 3000): G2 passes (`RF-bench`,
  [`a1_emission_through_pa_2026-09-27.md`](bench_results/a1_emission_through_pa_2026-09-27.md)).
* **Two stations on two computers deliver bit-exact both ways** through IC-7300 and FTX-1F into
  dummy loads (`RF-bench`): 20/20 directions of 8000 B
  ([`two_machine_bench_2026-09-30.md`](bench_results/two_machine_bench_2026-09-30.md)); **200 kB
  both ways at 1040 / 1240 bps end to end**, fades to −4 dB survived
  ([`bench_robustness_2026-10-02.md`](bench_results/bench_robustness_2026-10-02.md)); 20 kB at a
  marginal +1.5…+1.7 dB@4k leg on both the opt3 and the pre-opt3 receiver, 306 and 359 bps end to end
  ([`bench_gate11_2026-10-05.md`](bench_results/bench_gate11_2026-10-05.md)).
* **Rung 6 re-pointed** at P9's geometry (owner gate 2026-10-02) and confirmed through real
  radios: 6/6 frames at a median −22.8 dB@4k where the old geometry decoded 0/6 at −20.0
  (Fisher p = 0.002, `RF-bench`).
* Still `RF-bench`, not `real-HF`: **no two-way session has crossed the ionosphere.**

**2026-10-08 → 10-09: coherent rungs on the sky, and two walls.** On 40 m, 100 W, Tokyo-area KiwiSDRs:
**rung 10 15 frames, 3 receivers, 3 sessions (RRL 7)**, **rung v4-4 2 frames at +1.8 / +2.2 dB@4k (RRL 6**; 19 frames, RRL 7 on the 2026-10-12 re-score, [record](bench_results/corpus_rescore_2026-10-12.md); the
first of rungs 0–2 over a real path), rung 8 to RRL 7, all 07:00–07:40 JST (`real-HF`). Wall one: a
station at 7.0586 MHz captured the coherent acquisition in 65/156 blocks (≤ 4/39 after a 2.5 kHz move).
Wall two: from 08:30 the power held (+4 dB over the floor, our FT8 +4…+13) and rung v4-4 went **0/576** (6 frames on the 2026-10-12 re-score) at
1.4–2.1 ms delay spread; in the chain sim that delay, not the 1.9–4.6 Hz Doppler, floors rung v4-4 even at
+30 dB while rung 10 holds ([`sky_tests`](bench_results/sky_tests_2026-10-09.md), [`sweep`](bench_results/coherent_dispersion_sweep_2026-10-09.md)).

## The shape — delivered rate across the whole spectrum

**2026-11-07, 20 m to New Zealand and Australia (100 W, 9213 km):** rungs 14, 5, 13, 11 and 2 to RRL 7, rungs 12 and 1 to RRL 6; 14 of 16 rungs now decoded on real HF ([record](bench_results/sky_tests_2026-11-07_20m.md), `real-HF`; rung 1 deleted 2026-12-10, so 13 of the 15); every decode on a map: [`decode_map.html`](reference/decode_map.html) (`scripts/decode_map.py`). **The per-rung scorecard lives in [`reference/ladder_scorecard.md`](reference/ladder_scorecard.md)**: the 16 shipped rungs sorted by speed, with Shannon minimum, declared floor, chain-sim result, on-air frames, deepest decode, furthest distance and a readiness level (RRL, after TRL). It's generated by `scripts/ladder_scorecard.py`; regenerate after every flight.

**Generated, never hand-written:** `python scripts/run_ladder_profile.py --markdown`.
Regenerate it whenever the ladder, the surface or the receiver moves; a table of literals
is what this project has spent two days retracting.

Every comparison here has been made at an extreme, and the extremes are the numbers that
went wrong — the peak-rate "MET vs PACTOR-4" compared our *raw* rate to their *delivered*
one, and the "−26 dB floor" was a genie bound on rungs no session can select. Both
retracted 2026-09-22. A protocol is a curve, and the 2026-09-21 ionospheric contact
measured **−9…−22 dB@4k at every receiver** — nowhere near either end.

`delivered` = `info_bps × (1 − FER)` on `ccir_moderate` (`sim`, the chain surface). It charges errors but **not**
retransmission airtime, turnaround, the keying bracket or the ACK — a further ~3.8×
(WS-H). It is an upper bound on goodput, and it is like-for-like with PACTOR-4's published
5512 bps, which is also a keyed-audio figure.

| SNR@4k | rung | raw bps | FER | delivered | % Shannon | vs P4 |
|---|---|---|---|---|---|---|
| +26 | 0 | 4629 | 0.00 | 4629 | 18.9% | 0.53x |
| +24 | 0 | 4629 | 0.01 | 4592 | 20.2% | 0.56x |
| +22 | 0 | 4629 | 0.01 | 4592 | 21.9% | 0.61x |
| +20 | 0 | 4629 | 0.02 | 4556 | 23.7% | 0.66x |
| +18 | 0 | 4629 | 0.07 | 4303 | 24.7% | 0.69x |
| +16 | 12 | 2678 | 0.00 | 2667 | 17.0% | 0.47x |
| +14 | 12 | 2678 | 0.02 | 2625 | 18.8% | 0.52x |
| +12 | 12 | 2678 | 0.02 | 2615 | 21.3% | 0.59x |
| +10 | 12 | 2678 | 0.08 | 2458 | 23.2% | 0.65x |
| +8 | 11 | 1747 | 0.01 | 1733 | 19.3% | 0.54x |
| +6 | 11 | 1747 | 0.02 | 1713 | 23.0% | 0.64x |
| +4 | 11 | 1747 | 0.07 | 1624 | 27.1% | 0.76x |
| +2 | 11 | 1747 | 0.27 | 1269 | 27.2% | 0.76x |
| +0 | 3 | 669 | 0.16 | 565 | 16.1% | 0.45x |
| -2 | 10 | 344 | 0.06 | 323 | 12.6% | 0.35x |
| -4 | 9 | 99 | 0.00 | 99 | 7.6% | 0.21x |
| -6 | 9 | 99 | 0.02 | 97 | 10.1% | 0.28x |
| -8 | 7 | 57 | 0.00 | 57 | 7.7% | 0.21x |
| -10 | 7 | 57 | 0.01 | 56 | 11.3% | 0.31x |
| -11 | 7 | 57 | 0.08 | 52 | 12.8% | 0.36x |
| -13 | 14 | 28 | 0.01 | 28 | 11.0% | 0.31x |
| -15 | 14 | 28 | 0.23 | 22 | 13.0% | 0.36x |
| -17 | 5 | 10 | 0.04 | 10 | 9.1% | 0.25x |
| -20 | 5 | 10 | 0.40 | 6 | 11.1% | 0.31x |
| -22 | 6 | 3 | 0.03 | 3 | 8.9% | 0.25x |
| -26 | 6 | 3 | 0.97 | 0 | 0.7% | 0.02x |

`*` = the surface has no FER at that point, so the **raw** rate is shown and the real
figure is lower by an unmeasured amount. `vs P4` is this row's % of Shannon over
PACTOR-4's one manufacturer-stated point (5512 bps @ +17 dB AWGN in 2400 Hz = **35.9%**).
VARA is deliberately absent: its per-level SNRs are a conversion assumption this project
wrote, not a published figure, so it cannot anchor a column.

**What the shape says, and none of it is visible from an extreme:**

* **We sit at 17–27% of Shannon — 0.47–0.76× PACTOR-4 — across the coherent band, +2 to
  +26 dB** (regenerated 2026-10-16; the 4× twins 11 and 12 hold +2…+16). Not a peak problem or a
  floor problem: a broad shortfall, which points at something structural rather than at any one rung.
* **The cliff narrowed from 25× to 7× on 2026-09-26, and not one bit of it was waveform work.**
  On that day rung v4-4 delivered 1434 bps at +4, rung 3 669 at +2 and **rung 8 198 at 0**. Rungs
  7/8/9 had shipped with `fer_key = None`, so the selector could not rank them and fell back to
  the deepest — measuring the rows (A2) and wiring them took 0 dB from 57 bps to **198**, −4 dB
  from 57 to **99**, and left rung 7 owning −8…−13 on a real curve. Rung 10 (2026-10-08, below)
  closes the rest: 344 bps from −3 dB@4k. The lesson is worth more than the dB: a rung the
  controller cannot PRICE is a rung it cannot use, however good the waveform is.
* **Rung 3 is a one-row rung.** It is the cold-start anchor every session opens on, and it
  is the selected rung at exactly one SNR on this table (+0): rung 11 takes over above it and
  rung 10 below it.
* **Rung 0 holds +18 and up** and is monotonic throughout (this table once read FER 0.16 at
  +26, an artefact of the pre-C2 surface measured at the wrong symbol rate).
* **Rungs 1, 2, 13, 8 and 4 never appear at these points on this channel.** Rung 1 is a `good`
  rung; 2 and 13 lose to the twins 12 and 11, 8 to rungs 10 and 9; 4 is the establishment rung.
  (The earlier version named rungs v4-1, v4-5, 2 and v4-7; v4 1, 5 and 7 are now retired.)
* **Rung 6's P9 re-point (2026-10-02) moved the deep end 2 dB**: FER 0.03 at −22 where the
  binary geometry read 0.46, crossing 0.10 near −22.7 on `moderate`; it still delivers nothing
  by −26 (0.97). The price is `flutter`, where its 7.09 Hz tones sit inside the 10 Hz Doppler
  spread: the FER 0.10 crossing moves −20.5 → −17.0 and a ~1% floor remains to +4 dB.

**Health warning that outlives this table — corrected 2026-09-27, and the sign was backwards.**
This said the surface's fading columns "measure the timing defect as well as the channel". They
do not: the campaign generating them decodes with the transmitter's frame position, so the
surface IS the genie-timed receiver and never sees the defect. **Every coherent row above is
optimistic.** Regenerated through the station chain (`arq/fer_surface_chain.py`, `passband-sim`),
on `ccir_moderate` every coherent rung sits on a flat **0.33–0.47 FER floor at +18…+26 dB where
this table reads 0.00–0.02**, and **no coherent rung reaches FER ≤ 0.10 at any SNR**; priced on
those rows protosim's coherent band delivers **0.41–0.55×** what it has reported, so every WS-C
verdict was priced on a band the deployed receiver does not reach
(`docs/bench_results/honest_pricing_2026-09-27.md`). AWGN agrees everywhere. **Both receiver
defects behind that floor are now fixed by default**: the adaptive channel-estimate alignment
(owner gate 2026-09-27, `adaptive_alignment_2026-09-27.md`) and the coarse-acquisition energy
gate (conditional owner gate 2026-09-27, landed 2026-09-28 at `ENERGY_GATE_FLOOR_FRAC = 0.05`
after every falsifier V0–V6 held — 0.02 had lost three short-frame blocks to the keying-edge
cell; `acq_gate_validation_2026-09-28.md`). Through the station chain every coherent rung now
reads ≤ 0.044 FER pooled +18…+26 on `moderate` (the anchor 0.342 → 0.010), the
regenerated `arq/fer_surface_chain.py` agrees with this table's plateau to a few blocks in
256, and the remaining gap is at the knee (chain crossings 2–6 dB above the genie rows). **Decomposed 2026-10-04 (`genie_ladder_shipped_rx_2026-10-04.md`, `passband-sim`):** today's receiver leaves only **0.8 / 1.2 / 1.9 dB** to a full genie on rungs 3 / v4-4 / 0 (`moderate`, 0.55 delivery). Timing costs ≤ 0.2 dB except 1.4 dB on 16-QAM, and channel estimation 0.5–1.0 dB. So most of the 2–6 dB is not receiver work.
The selector has priced on the chain rows since 2026-10-11 (programme B) in `sim`; the deployable did not until the
fix merged on 2026-11-15 (unflown), because its T/2 receiver measured no Doppler (2026-11-14, [review](bench_results/release_review_2026-11-14.md) finding 1), so a
default station flies none of rungs 0, 1, 11 and 15 and ranks the coherent rungs behind their floors.

*Moved here from `CLAUDE.md` on 2026-10-06; regenerate with `python scripts/run_ladder_profile.py --markdown`.*

## First ionospheric decode (2026-09-21)

`real-HF`. Full write-up:
[`bench_results/first_ionospheric_decode_2026-09-21.md`](bench_results/first_ionospheric_decode_2026-09-21.md).

JA1CALL (PM95tq), IC-7300, single HF20X vertical, **80 W**, **14.118 MHz PKTUSB**.
One frame per key-down; receivers are public KiwiSDRs. Every decode is bit-exact
against the transmitted payload and carries a clean post-key-off null; the
cross-session null is **0/14** on recordings where the rung was never sent.

**Rungs that closed, and their measured floor margin**

| rung | published floor | lowest SNR@4k that decoded | margin |
|---|---|---|---|
| 4 `robust-crawl-establish` | −11 dB | **−12.8 dB** | **−1.8** |
| 5 `robust-crawl-deep` | −17 dB | −18.2 dB | −1.2 |
| 6 `robust-crawl-hold` | −20 dB | −19.4 dB | +0.6 |

**The ladder's simulated SNR floors hold on a real ionospheric path to about
2 dB, and are slightly conservative** — two of three boundary decodes happened
*below* the floor the simulation predicts. Coherent rungs 0–3 closed nowhere:
they need 0…+16 dB against a measured −9…−22 dB.

**Paths** — Point Reyes CA (8294 km) decoded rungs 4, 5 and 6, the whole
playable set. Rung 6 repeated 2/2 at chelan_wa (7836 km), halfmoonbay (8294 km)
and loganlake_bc (7633 km). Daegu (994 km) decoded rung 4 once.

**The ceiling moves within minutes** (re-measured 2026-11-08 over the corpus, 1611 decoded readings on 156
path-days at 100 W): a path decorrelates in about 5 minutes, then wanders a median **4 dB** (90th percentile
**10.6 dB**) at any lag from 5 minutes to 2 hours; same-rung repeats under a minute apart differ by 1.05 dB
(`real-HF`, censored by the decode, [record](bench_results/path_dynamics_2026-11-08.md)). Supersedes daegu's
6.9 dB in 54 minutes, three samples (2026-09-21).

**What this is not.** One direction, one frame per key-down, no ARQ, no session,
no channel parameter extracted (correlation never reached `MIN_CORRELATION`, and
the §7.3 extractor expects **coherent** symbols while the robust rungs are split-baud
at 4 kHz). **Correction, 2026-09-26:** this read "expects 2400 Bd coherent symbols",
which is no longer the blocker — `scripts/extract_sounding_channel.py` sets
`SYMBOL_RATE = SHIPPED_SYMBOL_RATE`, so it follows the waveform and a stale rate there
would fail to align rather than bias a number. What blocks §7.3 is the *modulation*,
not the rate. The last sentence here — "the multi-frame burst protocol cannot be
exercised on air until a coherent rung closes" — was **discharged on 2026-09-23**: rungs
v4 7 and 3 closed and the burst is proven (§Current status).

## Real-radio SSB chain (E2)

| Claim | Evidence | Conditions | Reproduce |
|---|---|---|---|
| Fractor frame decodes **bit-exact through a real HF SSB transceiver** | `SSB-chain` | TX-500 @ 2 W, 14.075 MHz USB (3.1 kHz filter), into a dummy load; RSPdx-R2 at 30 cm; turbo BPSK r1/2; CRC-valid `CQ DE FRACTOR E2`, +18 dB SNR@4k, ~1.6 ppm TX↔RX CFO | `run_e2_dummyload.py --tx-only` → `sdr_capture_decode.py --auto-tune` (see [`docs/reference/field_testing.md`](reference/field_testing.md) E2) |
| **Whole coherent ladder** survives the SSB chain: BPSK, QPSK, 16-QAM r1/2, **64-QAM r2/3** all bit-exact | `SSB-chain` | same rig; each keyed + decoded through the chain at ~+13–18 dB SNR@4k (QAM higher PAPR → ~+13 vs BPSK +18) | `run_e2_dummyload.py --tx-only --constellation {qpsk,16qam,64qam}` + matching `sdr_capture_decode.py` |
| SSB-chain decode floor **= sim floor (≈ 0 dB penalty)** | `SSB-chain` | captured frame + AWGN vs synthetic frame + AWGN; both decode to **−4 to −5 dB SNR@4k** (12 trials/pt) | `e2_snr_floor.py --capture frame.iq` |
| **Real weak-signal breakpoint ≈ −5 dB SNR@4k**, on the sim curve | `SSB-chain` | drive-swept BPSK r1/2 into the RSPdx's real front-end + ambient 14 MHz noise (not injected AWGN); last decode −4.7 dB, first fail −6.1 dB — matches the AWGN floor | `run_e2_dummyload.py --tx-only --amp <sweep>` → `sdr_capture_decode.py --auto-tune` |
| **A multi-frame burst survives one acquisition through the SSB chain** (Stage 1 bench GO) | `SSB-chain` | TX-500 @ 2 W, 50.153 MHz USB (6 m), dummy load; RSPdx-R2 Ant B + Bias-T; burst-length sweep qpsk f1/f2/f4/**f8**/f16 + f8 at bpsk/8psk/16qam — **all bit-exact, 55/55 frames**, one acquisition per key-down (gate was ≥ 7/8 at f8); TX↔RX CFO +7…+19 Hz | `run_e2_dummyload.py --tx-only --frames N` → `soapy_capture.py` → `sdr_capture_decode.py --auto-tune` ([`bench_results/burst_ssb_chain_stage1.md`](bench_results/burst_ssb_chain_stage1.md)) |

First Fractor frames through a real ham transceiver: the SSB TX chain (ALC/compander/crystal
filter/codec) preserves the **entire** waveform family (BPSK→64-QAM) with **no measurable SNR
penalty** to threshold. De-risks the biggest unknown a real radio adds over the HackRF `RF-bench`;
still **not** a real ionospheric path (that's `real-HF`, Monkey #2). (An SDR auto-tune bug that
mislocked 16-QAM — `coarse_tune_hz` argmax over a plateau — was found and fixed: return the
contiguous plateau midpoint; on-air 16-QAM auto-tune then 10/10 at a steady −8 Hz, was 0/4 before.)

## Two-transceiver SSB bench

Two real transceivers coupled through dummy loads — a real transmit chain into a real *receive*
chain at both ends. This is what closes the gap `SSB-chain` left open: until 2026-09-13 no real
transceiver's receive path had carried the ladder, only an SDR standing in for one.

Common operating point unless a row overrides it: **28.580 MHz into dummy loads, IC-7300 at
0.4 W, FTX-1F at 5 W, burst peak 0.45, SNR@4k ≈ 17 dB.**

| Claim | Evidence | Conditions | Reproduce |
|---|---|---|---|
| **Full ladder closes through two real SSB transceivers — 270/270 frames bit-exact** | `SSB-pair` | two pairings at **135/135** each: TX-500 → IC-7300 and FTX-1F → IC-7300; common operating point above | [`bench_results/two_station_bench/`](bench_results/two_station_bench/) |
| **First clean-closing two-station exchange — 3533/3533 bytes bit-exact, 0 retransmits** | `SSB-pair` | **untimed lockstep**: each turn begins when the previous decode finishes, so no listen window can expire. Proves the session layer — compression, chunking, cumulative + selective ack, teardown — and **not** the timing schedule, which is not exercised at all. At the time this row was written the same pair under the *timed* schedule delivered 0 bytes ([`reference/prd_rust_port.md`](reference/prd_rust_port.md) §1.2) — **no longer true**: after decode cost fell 0.334 s → 0.115 s the timed schedule delivered 3000 B with a clean close (row below) | [`scripts/bench/two_station_bench/lockstep_exchange.py`](../scripts/bench/two_station_bench/lockstep_exchange.py) |
| **The IC-7300's transmit chain requires T/2**, isolated from any receiver | `SSB-pair` | one fixed-gain SDR capture of the 7300's own bursts re-decoded four ways: symbol-spaced n6 **0/7**, T/2 n6 **7/7**, T/2 n12 7/7, T/2 n20 7/7. One capture at fixed gain, so the transmit chain is the only variable — this is the evidence that made T/2 the station default | [`bench_results/two_station_bench/`](bench_results/two_station_bench/) |
| **Rung 0 does not close into the FTX-1F's receiver at any tap count tried** | `SSB-pair` | 9 bursts at a level the overload detector calls clean (OOB −0.7…+1.1 dB, *not* the 0.45 peak above): T/2 n12 **0/3**, n20 **0/3**, n32 2/3. The same transmissions decode **3/3** off a fixed-gain SDR at T/2 n6, so the waveform and the RF path are exonerated and that receiver is the ceiling. Rungs v4-1 and v4-2 close | [`bench_results/two_station_bench/`](bench_results/two_station_bench/) |
| **Timed turn protocol: responder turnaround 6.504 s → 0.471 s**, and a turn now fits at the median | `SSB-pair` | FTX-1F ↔ IC-7300, 0.5 s slot + 1.0 s guard, `--taps 12`, T/2, uncalibrated SNR. Two 29-byte sessions pooled (n=24): median **0.475 s**, worst 1.309 s, **0/24** past slot+guard. One 3 kB session (n=27 processing spans, four listen/recovery windows >2 s excluded): median **0.602 s**, p90 1.523 s, **4/27** past slot+guard — direction A delivered 3000 B with a clean close, direction B gave up after 18 retransmits. The run this replaces was **7/7 turns over slot**. Follows two bit-exact pure-Python changes taking anchor decode 0.334 s → 0.115 s | [`bench_results/timed_turn_protocol_2026-09-13.md`](bench_results/timed_turn_protocol_2026-09-13.md) |
| **The turnaround tail is missed decodes, not slow decoding** | `SSB-pair` | of six saved failed-receive captures, **five recorded silence** (0.00 s of burst above floor, peak 0.018–0.027 — the peer was not transmitting in that window) and the sixth, a 6.60 s burst, **decodes offline at n6, T2n6, T2n12 and T2n20 alike** (snr4k 13.9) having been missed live. A missed decode burns the whole listen window, manufacturing a slot overrun that looks like slow processing and is not. Bears on [`reference/prd_rust_port.md`](reference/prd_rust_port.md) §9 criterion 1 | [`bench_results/timed_turn_protocol_2026-09-13.md`](bench_results/timed_turn_protocol_2026-09-13.md) |
| **Streaming receive closes the timed exchange on air: 3 kB bit-exact both ways in 3 key-downs, 0 retransmits, while the legacy receive fails on the same radios** | `SSB-pair` | FTX-1F ↔ IC-7300, 28.580 MHz, dummy loads, 0.4 W / 5 W, T/2, `--taps 12`, rung v4-5, about +19 dB uncalibrated. Three streaming sessions (s1b, s2c, s3) pass `lateness_report.py` at **4/4 stations** each: 0 late replies, 0 undecoded contained bursts, rung agreement on every decoded window, 31–34 s per 3 kB leg. The A/B control with `LEGACY_RX=1` **fails**: one leg 0 B (initiator gave up, 9 retransmits), the other 3000 B in 10 key-downs with 15 retransmits, replies late by up to +5.37 s and landing on the next key-down. A 29-byte floor also passes 4/4. Every turn still overruns the 0.5 s slot (0.53–1.25 s) without causing a late reply. One operating point: not real HF, fading or low SNR | [`bench_results/ws2_on_air_2026-09-14.md`](bench_results/ws2_on_air_2026-09-14.md) |
| **Two strong bursts lost on air were a receiver onset defect, not either radio** | `SSB-pair` + `sim` | s2b: the IC-7300 missed two FTX-1F CONNECT_ACKs captured whole at ~19 dB. The AirSpy copies decode at 40 dB, bit-identical, continuous and of identical length; the IC-7300's own dumps decode offline under four receiver configs. The streaming receiver took the **highest**-CFAR sub-window as the onset, and in-burst content outscored the preamble (60.2 vs 46.1), so the decoded span started after the preamble. Sim sweep, 504 trials: the max rule decoded 33/42 (1 frame) and 29/42 (3 frames) at +22 dB@4k and 30/42 at +16 dB with 3 frames; the earliest crossing decoded 42/42 at every SNR ≥ +4 dB in that offline rule comparison (`01a01a1`). **That fix was incomplete.** At high SNR the Schmidl-Cox plateau can keep the preamble's own sub-windows below `onset_k`, so even the earliest crossing lands mid-burst. Driven through the live receive path, CFAR-only decoded **4/56** 3-frame bursts at +22 dB@4k and **11/56** at +16 dB. Bounding a confident onset's span by the carrier tracker's energy edge decoded **56/56** in every cell from +22 to −2 dB, 1 and 3 frames, with no span cut after its preamble | [`bench_results/ws2_on_air_2026-09-14.md`](bench_results/ws2_on_air_2026-09-14.md), `scripts/run_onset_span_sweep.py` |

Two rows bound what this bench proves. Delivery is demonstrated end to end, but only with the
timing schedule removed; and the ladder's top rung is receiver-limited on one of the three radios
tested. Neither result is ionospheric — that remains `real-HF`, and still Monkey #2.

## G1 — % of Shannon under one criterion (re-scored 2026-10-11; rungs 13 and 5 added 2026-10-16)

A diagnostic since 2026-11-22: G1 is now session-level parity (owner), measured in "vs PACTOR-4 and VARA" below.

Each coherent rung at its FER ≤ 0.10 sustained crossing on its own regime (0/1 and twin 11 on `good`,
2/3/10 and twins 12/13 on `moderate`; the 2026-10-10 criterion; re-run 2026-10-16, every other row reproduces), `info_bps`, own −26 dB bandwidth; coherent
`passband-sim` (chain surface), robust `sim` (crawl surface). `key-down` also charges preamble and
bracket (burst 16). `scripts/run_g1_scoring.py`; [record](bench_results/g1_rescore_2026-10-11.md)
(supersedes [2026-10-07](bench_results/g1_scoring_one_criterion_2026-10-07.md), old criterion).

| rungs | floor dB@4k | % C (info) | % C (key-down) | dB short of 30% |
|---|---|---|---|---|
| 0 / 1 / 11 (`good`) | +17.9 / +9.3 / +5.2 | 26.7 / 24.1 / 25.6% | 24.1 / 22.2 / 25.2% | 2.2 / 2.5 / 1.4 |
| 12 / 2 / 13 / 3 / 10 (`moderate`) | +9.7 / +8.5 / +3.4 / +1.0 / ≤ −2.0 | 25.9 / 19.4 / 24.8 / 16.3 / ≤ 13.5% | 25.3 / 18.3 / 24.5 / 16.0 / ≤ 13.3% | 1.8 / 4.3 / 1.5 / 3.8 / 4.3 |
| 8 / 9 / 7 (robust mid) | −5.9 / −9.9 / −12.4 (with the DD retry, default since 2026-10-13; shipped receiver before it −3.3 / −7.2 / −11.2) | 17.1 / 20.5 / 18.5% | **6.3 / 11.1 / 12.4%** (were 4.0 / 6.8 / 9.6%) | strict FST4 bar ≈ 11.6–16.3% on key-down (estimate, [record](bench_results/fst4_arm_grade_2026-10-12.md)); the measured FST4-shaped arm reads 10.1%. Rungs 9 and 7 now pass the arm, rung 7 reaches the bar's low end; `sim`, crawl rows at 256 seeds ([record](bench_results/dd_crawl_rows_2026-10-13.md), [sessions](bench_results/dd_candidate_protosim_2026-10-13.md)); the declared floors are not re-declared (owner) |
| 14 (robust deep, 2026-10-14) | −14.4 (−15.3 with the DD retry) | 15.0% | **12.0%** (14.4% with the retry) | the best robust rung on key-down, inside the strict FST4 bar's estimate; `sim` ([record](bench_results/rung26_deep_data_2026-10-14.md)) |
| 4 / 5 / 6 (robust crawl) | −11.9 / −18.1 / −22.7 | 4.9 / 11.9 / 10.7% | 3.6 / 6.3 / 6.9% | 4/5 exempt (5 since its 2026-10-11 re-point onto the comb; was 5.3 / 3.7%) |

**No rung meets 30% on its own regime.** The 4× twins sit closest (rung 11 1.4 dB short, rung 13 1.5,
rung 12 1.8); the low-order `moderate` rungs 2/3/10 are 3.8–4.3 dB short. The coherent rungs lose 6–9 dB
to the fade (chain within ±1 dB of genie timing). A perfect code caps rungs 4/5 at 10–12% ([`g1_mfsk_detection_bound_2026-10-07.md`](bench_results/g1_mfsk_detection_bound_2026-10-07.md)).
Rung 11 crosses at +3.5 dB on `moderate` (31.0%), the only rung over 30% anywhere; it flies there
only with the Doppler known (its gate holds when unknown; C-disp's captures are BACKLOG A-fl). Against the fading ceiling (2026-10-22, `theory`) no rung is barred by the channel (ideal 36–55%); only rung 0 loses much beyond its AWGN chain (4 dB: ~1.7 receiver, ~2.5 surviving every genie, so no receiver reaches 30% on it, [record](bench_results/rung0_fading_excess_2026-10-22.md)), rung 15 reads 30.0% on `good` ([record](bench_results/g1_ceiling_decomposition_2026-10-22.md)).

## Sensitivity — the deep floor

| Claim | Evidence | Conditions | Reproduce |
|---|---|---|---|
| **Live deep floor −22.7 dB SNR@4kHz** at **3.27 bps** — rung 6, the deepest rung a session can select | `sim` (declared, `ccir_moderate`, own acquisition) + `RF-bench` | P9 geometry (m = 8, R2, 1/T tones, L384), re-pointed 2026-10-02; FER 0.10 crossings on today's crawl surface static −23.9, good −21.0, moderate −22.7, poor −23.0, **flutter −17.1**; bench 6/6 frames at median −22.8 dB@4k through FTX-1F → IC-7300 | `run_crawl_fer_surface.py`; [`bench_robustness_2026-10-02.md`](bench_results/bench_robustness_2026-10-02.md) |
| ~~Error-free at **−20 and −21 dB SNR@4kHz**~~ (superseded: floor family deleted 2026-10-11) | `passband-sim` | 10 Hz flutter, 8.8 ms delay; non-coherent BFSK + R=4 interleaved repetition (~1.5 info bps); FER 0/40; **holds under the transmit-power convention** (re-measured 2026-09-07: 0/40 at −20, 4/40 at −22) | `run_floor_mode_validation.py` |
| ~~**3 bps** error-free at −20 dB~~ (superseded: floor family deleted 2026-10-11; 1/60 failed at −20 on re-measure) | `passband-sim` | 10 Hz flutter; 8-FSK, baud 12, R=6; FER 0/60; re-measured 2026-09-07 under the transmit-power convention: **1/60 at −20**, 6 bps (16-FSK R=4) still 0/60 at −18 | `run_floor_throughput_ladder.py` |
| ~~Deep-floor ladder **−28 / −29 / −30 dB**~~ at 0.15 / 0.09 / 0.06 bps (superseded: a waveform measurement, never a rung) | `passband-sim` | 10 Hz flutter, 8.8 ms delay; K=15 rate-1/2 convolutional + BFSK + R=40/64/96; FER 0/48, Wilson CIs, real passband audio | `run_conv_floor_sharpen.py --conv k15_r12 --conv-only --cells 40:-28 64:-29 96:-30` |
| ~~Rate-adaptive floor ladder, **6.0 bps @ −18 → 0.19 bps @ −26**~~ (superseded: floor family deleted 2026-10-11) | `passband-sim` | trade M-FSK order × repetition against SNR; **holds** under the transmit-power convention (re-measured 2026-09-07 at N=40: 0/40 at −21/−23/−25 for R=4/8/16, 3/40 at −27 for R=32) — at 10 Hz the fade averages within a frame, so the convention change that moved the coherent family 5–8 dB barely touches this one | `run_floor_throughput_ladder.py`, `run_deep_floor.py` |

The −30 dB figure is the **K=15 convolutional** recipe specifically. The plain
LDPC-1/2 base code saturates at ≈−26/−27 dB — that ceiling is real, and the
convolutional code's graceful tail is what breaks past it. Both are documented in
[`docs/archive/floor_mode_rethink.md`](archive/floor_mode_rethink.md).

## The mid ladder — rungs 7/8/9

The band between the coherent anchor (rung 3, floor +0.0 dB@4k) and the crawl family
(rung 4, −11.0) was a 25× cliff in delivered rate: 669 bps at +2 dB, 57 bps at 0. Three
split-baud **M-ary FSK** rungs were built into it. The lever that won was the payload
alphabet order, not any of the four knobs the work was scoped around.

| Claim | Evidence | Conditions | Reproduce |
|---|---|---|---|
| **Rung 7: 56.51 bps at a −11.0 dB@4k floor** — rung 4's own floor at **3.7× the rate** | `sim` | `ccir_moderate`, own acquisition, FER 0.076 over **512 seeds**, 25.56 s key-down, 32-FSK payload comb. Shipped 2026-09-22 (`bf4f5a0`), re-pointed the same night at the m=32 winner (`df163f6`) | `run_crawl_fer_surface.py`, [`bench_results/deep_mary_rungs_2026-09-22.md`](bench_results/deep_mary_rungs_2026-09-22.md) |
| **Rungs 8/9: 198.37 bps at −2.0 dB and 99.18 bps at −7.0 dB** — 3.5× and 1.7× rung 7 where each is the better choice | `sim` | 96 paired seeds, `ccir_moderate`, 8-FSK payload at 200 / 100 Bd. Shipped on an owner gate 2026-09-23 | [`bench_results/mid_ladder_mary_2026-09-22.md`](bench_results/mid_ladder_mary_2026-09-22.md) |
| All three floors **reproduce on the declaration channel** — rung 7 reads FER 0.080 at its declared −11.0 and crosses 0.10 at exactly −11.0 | `sim` | `ccir_moderate`, 1 dB resolution. Reproduces the original 512-seed 0.076; rungs 8 and 9 are exact too. This settled a reopened owner gate: the floor was right, and the on-air 9:1 loss to rung 4 is ≈1.9 dB of **real** difference (rung 4's true crossing is −12.0, a full dB more margin at the same declared number, plus this station's measured 0.9 dB transmit deficit on rung 7) | [`bench_results/crawl_fer_mid_rungs_2026-09-25.md`](bench_results/crawl_fer_mid_rungs_2026-09-25.md) |
| **Occupied bandwidth: 1219.0 / 1634.3 / 880.0 Hz at −26 dB** for rungs 7 / 8 / 9 | `sim` | rung 7 over 8 payload seeds × 20 frames — a single-burst reading biases narrow-or-wide by which burst, which is why an earlier 1343 Hz figure is superseded. Until these were measured (2026-09-23) the ladder profile priced all three at the **coherent 2648 Hz**, which corrupted the %-of-Shannon column that *is* the G1 metric | `run_active_sounding.py`; constants in `scripts/run_ladder_profile.py` `BW_SPLIT_BAUD_HZ` |
| The family's efficiency is **U-shaped**, and the order lever **inverts as the rate falls** | `sim` | 7.5 dB Eb/N0 at 14–56 bps, degrading 3.4 dB down to 4 bps and 3.6 dB up to 200. Optimum order falls with rate: m≥16 at 14 bps, m8–16 at 6.8, and at 4.1 bps **binary wins and m≥8 fails outright**. 2.00 dB of the high-side loss is frequency selectivity across rung 8's 1400 Hz comb; the low side is open and coherence time was tested and **falsified** | [`bench_results/deep_mary_rungs_2026-09-22.md`](bench_results/deep_mary_rungs_2026-09-22.md) |
| **Both mid candidates decode across the ionosphere** | `real-HF` | bit-exact at Taiwan, 2068 km, 21.080 MHz, 41–51 W, in a session where rung 4 measured the path at +1.1 dB@4k — so 198 bps decoded ~3 dB above its floor and 99 bps ~8 dB above its. Five later end-to-end runs (rungs 4/7/8/9 together, three Taiwan receivers, 15 opportunities each) give a decode rate per frame of rung 4 80.0% (24/30), rung 7 46.7% (14/30), rung 9 40.0% (12/30), rung 8 13.3% (4/30; 7/30 under the union scorer): 4 first and 8 last, **7 and 9 tied within noise**, so the earlier "orders exactly by floor depth" is withdrawn. Rung 8 decoded at −6.4 and −5.8 dB, **below its own −2.0 floor**, at two independent receivers | [`bench_results/corpus_redecode_per_frame_2026-09-27.md`](bench_results/corpus_redecode_per_frame_2026-09-27.md) |
| **Wiring the three FER rows narrowed the +2 dB cliff from 25× to 7×** — 0 dB@4k goes 57 → **198 bps**, −4 dB 57 → **99** | `sim` | owner gate 2026-09-26. The three rungs had shipped with `fer_key = None`, so the selector could not rank them and fell back to the deepest; nothing about any waveform changed. Rung 4 was **not** swallowed — a 1 dB-resolution sweep leaves it owning −14.1…−13.4 dB on its own measured curve. **The lesson outlives the dB: a rung the controller cannot price is a rung it cannot use, however good the waveform is** | [`bench_results/crawl_fer_mid_rungs_2026-09-25.md`](bench_results/crawl_fer_mid_rungs_2026-09-25.md) |
| **Rung 10 closes the hole: 344.19 bps from −3.0 dB@4k** — rung 3's waveform with a 5G NR BG2 r1/4 code at k = 972, where rung 3 needs +2 and rung 8 delivers 198 at −2. In a full session it delivers **1.72× / 1.32×** at −3 / −2 dB@4k with the Doppler known and **2.8–9.0×** at −3…0 with it unknown; no cell significantly worse | `passband-sim` (FER), `sim` (sessions) | station chain, shipped receiver, own acquisition, `ccir_moderate`, 256 blocks (FER 0.098 at −3: on the gate); `ccir_good` floor −1 (F4 fired: one fade per 2.8 s frame at 0.1 Hz). Protosim, 16 paired seeds, 3000 B; across protosim's 17-scenario matrix no scenario worse, five better (1.02–3.03×). 2.9–3.6× rung 3's receive CPU per bit. **RRL 7 on air 2026-10-09** (15 frames, 3 receivers, 3 sessions; [`sky_tests_2026-10-09.md`](bench_results/sky_tests_2026-10-09.md)) | [`bench_results/p_mid_steps12_2026-10-08.md`](bench_results/p_mid_steps12_2026-10-08.md) |
| **The coherent receiver lost 5–12% of `moderate` frames to a wrong CFO alias**; ranking the aliases on every known symbol wins **13 / 0** across 97 knee cells of rungs 0–3 and 216/216 across ±150 Hz (was 214) | `passband-sim` | paired blocks, shipped vs fixed receiver; default since 2026-10-08 | [`bench_results/p_mid_cfo_wrap_2026-10-08.md`](bench_results/p_mid_cfo_wrap_2026-10-08.md) |

## Speed — the coherent ceiling

> **RE-MEASURED 2026-09-23 at the shipped 2000 Bd.** This section previously carried 2400 Bd
> figures, because `run_highrate_ldpc_validation.py` hard-coded `SR = 2400.0` — a literal left
> behind by the §97.307 narrowing, so the harness still ran, still printed, and silently
> answered a stale question. It now sources `SHIPPED_SYMBOL_RATE` from `modem.passband`, so it
> cannot drift again. The rates below are the re-run's output and are **1.2× lower** than what
> this table held (5554 → 4629, 7005 → 5838, 7881 → 6568, ~14.4 kbps → ~12.0), exactly as the
> flag predicted. The **SNR thresholds moved by less than the 2 dB grid step** — they are
> Es/N0-derived and neither constellation nor code changed. **The headline verdict survives**:
> at PACTOR-4's +17 dB we run 6568 bps, still 1.19× their 5512.

| Claim | Evidence | Conditions | Reproduce |
|---|---|---|---|
| **3086 bps @ +5.0 dB** SNR@4kHz (AWGN) | `sim` | 16-QAM rate-1/2, AWGN, error-free. **Flat across the swept range — its waterfall was not located**, so +5.0 is an upper bound on the threshold, not the threshold | `run_highrate_ldpc_validation.py` |
| **4629 bps @ +9.0 dB** SNR@4kHz (AWGN) | `sim` | 16-QAM rate-3/4, purpose-built QC-LDPC, AWGN, error-free | `run_highrate_ldpc_validation.py` |
| **4378 bps @ +9.0 dB** (AWGN; 64-QAM is not a rung) | `sim` | 64-QAM rate-1/2, AWGN, error-free | `run_highrate_ldpc_validation.py` |
| **5838 bps @ +13.0 dB** (AWGN; 64-QAM is not a rung) | `sim` | 64-QAM rate-2/3, AWGN, error-free (1.06× PACTOR-4's 5512 bps raw, at 4 dB less SNR) | `run_highrate_ldpc_validation.py` |
| **6568 bps @ +15.0 dB** — the AWGN sim ceiling, not a rung (fading: below) | `sim` | 64-QAM rate-3/4, AWGN, error-free (1.19× PACTOR-4's 5512 bps raw, at 2 dB less SNR) | `run_highrate_ldpc_validation.py` |
| **~12.0 kbps effective** on text (AWGN, not a rung) | `sim` | 6568 bps × 1.83× compression on a realistic 688 B ham message (PACTOR-4 with PMC: 10 500 bps) | `run_highrate_ldpc_validation.py`, `arq/compression.py` |
| Coherent rungs BPSK→16-QAM on fading, error-free at floor+margin | `sim` | real Watterson fading; the controller ladder | `run_rate_control_demo.py` (deleted 2026-12-07, T2) |
| **Rung 15, 64-QAM at 4× (k = 5184, 6750 bps), selectable 2026-10-18 at a calibrated drive**: r2/3 reaches FER ≤ 0.10 from +23.75 dB@4k on `good` / +21.55 on `moderate` (T/2: +23.20 `good`), r3/4 / r5/6 from +26.05 / +29.38 (T/2, `good`). On AWGN the station's T/2 receiver crosses at +11.93 dB@4k (bare +11.80; rung 0 +7.94), 11.9 dB under its `good` crossing, so a static WGN 20–25 path holds rung 15 off on the price, not the waveform (2026-12-21, `passband-sim`, [record](bench_results/r15_awgn_row_2026-12-21.md)). The outer loop does not lift it: WGN 25 at 120 kB flew 0 rung-15 frames, offset ≤ 0.09 dB (`stack-sim`, [record](bench_results/olla_wgn25_2026-12-21.md)). With a 1 dB step-up margin, sessions run 20 kB 1.33–1.89× rung 0 on `good` from +26 dB and 2.08–2.14× on `moderate` from +24 dB, none slower (both ACK models); without it, 0.78× at +20 dB (2026-10-14) | `passband-sim` / `sim` | station chain, 128–256 blocks; protosim 32 seeds, chain rows ([landing](bench_results/top_rung_landing_2026-10-18.md), [margin](bench_results/top_rung_margin_2026-10-18.md), [first](bench_results/top_rung_2026-10-14.md)); through two rigs' receivers the bench link reads near +22 dB@4k at 1–5 W, ~25 dB under an AirSpy on the same key-downs, and +26.5…+27 dB at 9 W (`RF-bench`, [ceiling](bench_results/rig_receive_ceiling_2026-10-18.md), [9 W](bench_results/r3_ic7300_power_2026-10-19.md)); **it has delivered over two radios in both directions** (3000 B bit-exact each, 2026-10-19; [record](bench_results/bench_2026-10-19_hramp_r3_qam.md)) | `run_top_rung_step0.py`, `run_top_rung_protosim.py` |

> **The ceiling rungs are AWGN figures and do not survive fading.** Re-measured 2026-09-07 under
> the transmit-power convention: 64-QAM r3/4 sits at FER 0.31–1.00 across the grid, 64-QAM r2/3
> at 0.25–1.00, 16-QAM r3/4 at 0.06–1.00 with no zero; only 16-QAM r1/2 (+21.8 dB@4k) and
> 64-QAM r1/2 (+23.8) reach 0/16. The paragraph that follows is the pre-convention measurement
> and is kept for the shape of the argument, not its numbers. Measured at N=16 on the
> **good** (0.5 ms / 0.1 Hz) Watterson profile (`run_ceiling_fading_validation.py`): 64-QAM
> r3/4 is **never error-free** across +7.8…+23.8 dB SNR@4k, sitting at FER 0.25–0.56 from
> +13.8 dB up; 64-QAM r2/3 and r1/2 likewise never reach FER 0. Only 16-QAM r3/4 (5554 bps)
> closes, at **+17.8 dB** with a non-monotonic tail. The control rung — the ladder's own
> `turbo-good-16qam-r35-4344bps` — reproduced its tabulated floor at **+15.8 dB**, so the
> ladder is accurate about itself. An earlier revision of this section described this as "a
> small outage tail"; at N=16 that understated it, and it is corrected here.
>
> The error-free controller ladder therefore tops at the reliable 16-QAM rung **and that
> exclusion is correct**, not an oversight. The higher rungs were described here as
> "ARQ-recovered, exactly as PACTOR-4's speed levels are" — but `arq.session.ArqSession` (deleted 2026-12-07, T2)
> discarded a failed frame and retransmitted from scratch; `fec/harq.py` (IR-HARQ, validated)
> has never been called by the session layer. **That recovery mechanism is not implemented.**
> See [`docs/archive/capability_audit.md`](archive/capability_audit.md).

## Over real hardware

| Claim | Evidence | Conditions |
|---|---|---|
| **−26 dB emission 2520–2550 Hz through the PA** at 5–100 W (G2 pass at `--tx-peak 0.066`) | `RF-bench` | IC-7300, 14.118 MHz, AirSpy HF+ by leakage, ≥ 54 dB margin; crawl/M-ary 500–1640 Hz. **FTX-1F at the station's default drive (2026-10-18): coherent rungs 0/3/10/15 2910–3580 Hz at RFPOWER 0.6 and 4690–4780 at 1.0 (US fail), 99% ≤ 2520 (JA pass); rung 3 2660 Hz at drive 0.066; FSK rungs 4/8/14 620–1730 Hz** ([record](bench_results/p_emit_ftx1f_2026-10-18.md)); **IC-7300 at the default drive, 0.8–9.4 W, 28.580 MHz (2026-10-18): rungs 0/3/10/15 2520–2550 Hz with the ALC pinned (US and JA pass), the same across drive 0.03–0.32** ([record](bench_results/p_emit_ic7300_2026-10-18.md), [power](bench_results/p_emit_ic7300_power_2026-10-18.md)). The width is the spectral-mask convention (26 dB below the PSD peak, Canada's RBR-4 §4); the FCC's §97.3(a)(8) defines a power ratio (99.75% containment), 2470 Hz from the geometry and unmeasured through the PA ([survey](reference/jurisdiction_survey_2026-10-17.md)) — [`a1_emission_through_pa_2026-09-27.md`](bench_results/a1_emission_through_pa_2026-09-27.md) |
| **Two-way ARQ between two stations on two computers**, bit-exact both directions | `RF-bench` | IC-7300 ↔ FTX-1F into dummy loads, 28.580 MHz: 20/20 directions of 8000 B (2026-09-30); 200 kB both ways at 1040 / 1240 bps end to end (2026-10-02); end-to-end CRC-32 verified — [`two_machine_bench_2026-09-30.md`](bench_results/two_machine_bench_2026-09-30.md), [`bench_robustness_2026-10-02.md`](bench_results/bench_robustness_2026-10-02.md) |
| Whole coherent ladder QPSK → **64-QAM r3/4** decodes **bit-exact** | `RF-bench` | 915 MHz HackRF↔HackRF; **5644 bps** at 64-QAM r3/4 (this framing), +24–27 dB |
| Floor mode decodes **bit-exact** over real RF | `RF-bench` | BFSK, 972 info bits; waveform costs ~2 dB through real RF (genie-acquisition) |
| Coherent link floors **~0 dB, ~1 dB from the sim floor** | `RF-bench` | after `auto_taps` + the self-validating timing gate; see the note below |
| Full **adaptive-rate ARQ** end-to-end | `RF-bench` | RateController 8PSK→QPSK→BPSK→floor on measured SNR; CRC-retransmit; a 4-fragment message reassembled bit-exact across all four PHY families |
| Two-station link **bit-exact both legs**, best **3164 bps** | `sound-card` | two Raspberry Pi 4s, 16-QAM r3/4; full ARQ handshake + fragmentation + compression |
| **First full ARQ contact between two transceivers over the air** | `real-radio-OTA` | TX-500 ↔ IC-7300, 50.153 MHz 6 m, **4 W both ends**, coherent BPSK r1/2; CONNECT→ACK→DATA→ACK→DISCONNECT delivered + acked, clean close. **400 m and 5 km** (5 km repeatable 3/3, 1–3 CONNECTs as the path varied). [`bench_results/ota_6m_field.md`](bench_results/ota_6m_field.md) |
| **First v0.03 contact — live rate adaptation on air** (and first on 10 m) | `real-radio-OTA` | TX-500 @ 2 W ↔ IC-7300 @ ~5 W, 28.580 MHz, 400 m; 20 B delivered bit-exact + SACKed; measured SNR on the wire drove rungs 3→v4 4→**0** mid-session (rung 0 was 5554 bps at the 2400 Bd geometry of that date; it carries 4628.6 today); two-direction SNR pair +12.7 / +20 dB; no clean close (teardown gap remains); both ends overran the 0.5 s slot (worst 3.29 s) yet ARQ delivered | [`bench_results/ota_10m_field_v03.md`](bench_results/ota_10m_field_v03.md) |
| **Acquisition gate kills the decode-silence cost**: IDLE listen window **10×** cheaper, in-session field-shape window **4.6×** (0.507→0.049 s / 0.734→0.160 s, M4 Max) | `sim` + real-IQ regression | CFAR k=25 on the shared Schmidl-Cox preamble (IDLE-only window gate + per-slot extent bound); AWGN detection floor ≈ **−5.2 dB@4k** on the flat-power basis, ≈ −4.0 on the active-power basis (relabelled 2026-09-07: the ROC's signal legs ran +3.34 / +4.49 dB hotter than their labels — a pure relabel, CFAR ratios and k windows unchanged; margin to the deepest live breakpoint at −5 dB is ≈ 0.2 dB, and negative on the active basis — `prd_acquisition_gate.md` §6.5); field IQ: 17/17 real bursts incl. one in a fade, 0/14 false alarms on real 28 MHz noise, 113/113 re-embedded at −5/−6/−8 dB; gated station sim byte-identical to baseline | `run_acq_gate_roc.py`, `run_acq_gate_field_regression.py --k 25`, `run_station_sim.py --acq-gate 25` ([`reference/prd_acquisition_gate.md`](reference/prd_acquisition_gate.md)) |

> **Note on the coherent RF penalty.** An earlier reading held that the coherent mode
> lost ~15 dB through real RF to LO phase noise (making the floor mode "~13 dB more
> RF-robust"). That comparison was **superseded by its own follow-up bench**
> ([`bench_results/coherent_depth_ota.md`](bench_results/coherent_depth_ota.md)): the
> loss was mostly a *marginal capture* compounded by `n_taps` over-fitting and a
> spurious timing-drift ramp — receiver bugs, not phase noise. After `auto_taps` + the
> timing gate, the coherent RF penalty is **~1 dB**. The floor mode remains the correct
> deep-SNR waveform (it needs no channel estimate), but the "~15 dB / ~13 dB" figure is
> retired.

## The real-time envelope (alpha blocker 3)

How much faster than real time the receiver runs, as CPU seconds per second of airtime. Quoted
with its platform; it is not a Raspberry Pi budget (G4).

| what | platform | figure | evidence |
|---|---|---|---|
| PHY receive, the nine coherent rungs (8-frame burst, T/2, floor + 3 dB), 2026-11-06 | Apple M2 Max, one thread | **22–97× real time** (rung 15 slowest at 22×, rung 0 42×, rung 3 92×); 216/216 frames decoded; 12–67× before tonight's decision-identical speedups | `passband-sim`, `scripts/run_realtime_envelope.py` (3 seeds × 3 reps, process time), [`wsr_algorithms_first_2026-11-06.md`](bench_results/wsr_algorithms_first_2026-11-06.md) |
| PHY receive, the seven robust rungs (one frame, floor + 3 dB), 2026-11-06 | Apple M2 Max, one thread | **88–235× real time** (rung 9 slowest); 21/21 decoded | same |
| station, rung-3 data window (8 frames, 12.6 s key-down) | the two bench station Macs (Apple M1 Pro, Apple M2 Pro) | decode **0.36–0.88 s** median, ≈ 14–35× real time | `RF-bench`, `turn_timing` logs, [`bench_gate11_2026-10-05.md`](bench_results/bench_gate11_2026-10-05.md) |
| station, reply window (≈ 2 s, every receive candidate tried) | the two bench station Macs (Apple M1 Pro, Apple M2 Pro) | decode **≈ 1.05 s** median — **over the 0.5 s turnaround slot** (2026-10-05); on 2026-10-18 the resolving decode read 0.06 s (laptop M2 Max) / 0.29 s (M1 Pro) | same; [`c_turn_bench_2026-10-17.md`](bench_results/c_turn_bench_2026-10-17.md) |
| station, one direction change (peer burst end → own PTT confirmed), 2026-10-18 | laptop M2 Max + IC-7300, bench-b M1 Pro + FTX-1F | **0.54 s** median, p90 0.76 (n = 65, 3 sessions; initiator 0.29–0.54, responder 0.64–0.68): protosim charges 2.1–3.4 s, the price 0.5 s | `RF-bench`, [`c_turn_bench_2026-10-17.md`](bench_results/c_turn_bench_2026-10-17.md) |

The station decodes more than the PHY figure suggests: its streaming receiver tries a pass plan
(commanded rung, previous command, anchor, short control, detected ACK, robust candidates) over
a captured span that holds more slots than the burst has frames. That cost lands in the reply
window, which is why the turnaround slot overruns on the bench (A5-l, [archived backlog](archive/backlog_2026-12-21.md)).

## Continuous receive — a deep CONNECT at a window edge (2026-10-06)

`passband-sim`, an 84 s rung-6 CONNECT straddling the idle responder's window edge, `ccir_moderate`
+ 8 Hz, 10 offsets × 4 seeds ([evidence](bench_results/continuous_receive_2026-10-06.md); it answers
[B1b](bench_results/bench_defaults_2026-10-06.md), which lost two of three CONNECTs this way).

| receiver | −9 dB@4k | −15 dB@4k | decoded after the frame ends |
|---|---|---|---|
| before (window-scoped) | 24/40 | 24/40 | 0.28 s to 62 s; every straddler 2–25 s before the edge lost |
| continuous (history lookback + idle detector, default since 2026-10-06) | **40/40** | **40/40** | **0.28 s, every trial** |

Full-ladder sessions at −15 dB@4k on rung 3, robust frames 6.6 dB above that ([label](bench_results/dack_trace_2026-10-18.md);
re-run 2026-10-09, the 2026-10-06 "8/8" ran them 16.6 dB hot): detector off **0/8**, idle windows 8/8 in 929 s, every window 8/8 in
698 s at 17% less total CPU ([evidence](bench_results/continuous_receive_true_level_2026-10-09.md); gate 12 reopened).
Deep turns, 1500 B one-way (`passband-sim`, flags off by default): `--expected-end-decode` 0.35× coded at −20 dB AWGN ([H-ceil](bench_results/h_ceil_flag_2026-10-19.md)); with `--reply-sized-search` 0.56×, 18/24 heard ([H-dack20](bench_results/h_dack20_reply_sized_2026-10-19.md)); both on `moderate` 0.48× at −15 dB ([fading](bench_results/hceil_hdack20_fading_2026-10-20.md)).

## Link-layer goodput (delivered, not raw)

What a message actually costs end to end, once ACKs, preambles, retransmits and PTT
reversals are all charged. These are **not** comparable to the raw rates in the next
section: raw throughput is what the waveform carries, goodput is what the protocol
delivers, and every ARQ protocol — PACTOR and VARA included — loses a large fraction
between the two.

| Claim | Evidence | Conditions | Reproduce |
|---|---|---|---|
| Airtime cost model reproduces the PHY's **measured on-air time to 0.0 ms** | `sim` | field waveform (TurboLink → OTALink ls=16 m=16), k=972 block. The acquisition preamble is ls·m = 256 symbols, closed form, so **0.1280 s at the shipped 2000 Bd** (256 / 2000); the 1.5083 s / 0.1067 s this row carried until 2026-09-26 were the pre-narrowing 2400 Bd figures. `ACQ_PREAMBLE_S` is derived from `PassbandModem.symbol_rate`, not written down, so it cannot drift from the waveform again | `run_goodput_cost_model.py` §1 (deleted 2026-12-07, T2) |
| Stop-and-wait delivers **135–259 bps** on a clean path | `model-sim` | pinned rung, k=972 (112 B payload), turnaround 0.5 s, **2000 Bd and the D1 keying bracket charged** (2026-09-22); 135 bps at BPSK r1/2 → 259 bps at the top 16-QAM r3/5 rung; **19–37% of airtime is turnaround**. Restamped twice over: it read 203–450 bps / 27–59% at 2400 Bd, 162–381 bps / 23–55% after the narrowing, and D1 takes the top rung a further **−32.0%** because a stop-and-wait cycle is one frame per key-down — the shortest cycle, where a fixed per-key-down charge bites hardest | `run_goodput_cost_model.py` §3 (deleted 2026-12-07, T2) |
| Goodput is **dominated by turnaround**: 347 → 87 bps as turnaround goes 0 → 3 s | `model-sim` | 16-QAM r1/2 rung (2298 bps nominal at 2000 Bd), D1 bracket charged; turnaround share rises 0% → 75%. Was 792 → 109 bps / 0% → 86% at 2400 Bd and 605 → 97 bps / 0% → 84% after the narrowing. The **share** falls only because the denominator grew — turnaround did not get cheaper | `run_goodput_cost_model.py` §4 (deleted 2026-12-07, T2) |
| **Charging the PHY's keying bracket picks better rungs, and never worse** | `sim` | D1 owner gate 2026-09-22. `CostModel.keydown_silence_s` defaults to the emitter's **0.41000 s/key-down** (0.3 lead + 0.1 tail + RRC runout at 2000 Bd). Three arms paired on 32 seeds over 156 (burst, channel, SNR) points, each arm's *selected rung* scored by a truth arm pricing real `TurnSession` pairs from emitted audio: bracketed is **never worse**, and at the 5 points where the arms differ (burst 4/8/32, +8…+12 dB@4k) it delivers **1.11–1.45×** more. At the shipped `RateController.burst_frames` = 16 the two arms are **identical at every point in +2…+26 dB@4k on both channels**, and `run_station_sim.py` is byte-identical under both. An accounting correction, **not a speedup** — every figure derived from `CostModel` moved *down* | [`bench_results/d1_bracket_repricing_2026-09-22.md`](bench_results/d1_bracket_repricing_2026-09-22.md), `run_d1_bracket_repricing.py` |
| **The v5 protocol (W-v5, 2026-10-22) speeds deep sessions and costs the standing matrix nothing** | `sim` + `passband-sim` | protosim, 16 paired seeds: the standing matrix v5/v4 1.000× on 9 scenarios, 2.27× on static −15 dB robust; tiered control 3 kB 1.99/1.78/1.47/1.02× faster at −5/−8/−12/−15 dB (`moderate`); compact DATA 600 B at −16 dB median 25.9 min, −17 dB 16/16 (shipped 0/16). End to end through the station's receiver (AWGN, 1500 B, 6 seeds): tiered 0.76×/0.82× session time at −15/−20 dB | [B7](bench_results/v5_b7_falsifiers_2026-10-22.md), [B4](bench_results/v5_b4_protocol_2026-10-22.md) |
| **The deep path delivers without collisions in real time, rung 14 at about 0.75 of its raw rate** (2u D2-D4 + 2v + 2w + 2x, 2026-12-01) | `stack-sim` | real time (bench-b, two at a time, every run valid), 3000 B, the initiator's 4th key-down erased: on the 11 cells at -12.5/-13 dB@4k the merge candidate's predecessors delivered 22 of 22 with no key-down overlap where `main` delivered 9 of 11 and overlapped on 8; with the detected-ACK fix (2w) the final candidate delivers all 11 at a median 19.5 bps (28.3 raw; one cell 40.5 on rung 7), 2 resends each and no overlap, against `main`'s median 11.0 bps (2w restores stack-sim's fidelity: the bench never dropped a detected ACK); with 2v's completing-burst fix and the early CW ID (2x, merged 2026-12-01) all 11 at a median 21.1 bps (two cells ~40 on rung 7), 1 resend each and no overlap | [2v](bench_results/rung4_lock_2v_2026-11-30.md), [2w](bench_results/dack_muted_floor_2026-12-01.md), [2x](bench_results/dack_behind_id_2026-12-01.md) |
| **Chase combining delivers 100% where plain retransmission delivers 0%**, per codeword | `sim` | rate-1/2 LDPC (n=1944), BPSK/AWGN, Es/N0 −4 … −2.5 dB, N=30; **same airtime both ways** — two transmissions of one codeword, decoded independently vs channel-LLRs summed. **In a live session it has not delivered a frame** (register row `chase_combining`, `ARCHITECTURE.md` §2) | `run_chase_validation.py` |
| **The consolidated station delivers and adapts end to end in sim** | `passband-sim` | station v0.03 (ladder + `AdaptiveLink` + turn protocol) through a simulated HF audio channel, CFO 8 Hz, Doppler 0.3 Hz, 600 B: **5/5 SNR points bit-exact with a clean close** across +2…+22 dB, selected rung climbing 1984 → 2901 → 3703 → 4344 bps, and the SNR reported on the wire within **0.1–0.2 dB** of the channel's truth at every point | `run_station_sim.py` |
| **Every ladder rung flies through one interface** | `passband-sim` | all 9 coherent rungs transmit a 3-frame burst and decode bit-exact through the real acquisition/CFO/matched-filter chain at 8 Hz CFO; measured SNR within 0.5 dB of truth on each. The 7 floor rungs are excluded from live sessions by airtime (162–5184 s/frame vs 0.3–1.3 s coherent) | `arq/tests/test_phy.py` |
| **Chase combining was dead on the deployed waveform** — now fixed and re-proven end to end | `passband-sim` | `TurboLinkResult` carried no `channel_llr`, so the station's `ChaseRx` took the `None` branch on every failed reception and never called the combiner; `--no-chase` was a no-op. With it populated, and **against a no-combining control**: at SNR@4k −5 and −6 dB **0 of 24 independent single looks decoded**, while combining two delivered bit-exact in 5/6 trials (3–4 looks in the rest), through the real acquisition/passband chain. At −4 dB the control is not clean (5/24 solo successes), so that point proves less | `modem/tests/test_turbo_link_fs.py`, station `--dry-run --dry-run-snr` |
| Chase's benefit is **not yet realised inside the live turn protocol** | `passband-sim` | a retransmitted frame is *not* the same codeword: `snr_q`/`doppler_q` carry live telemetry and change between a frame and its repeat, so the LLR sum mixes codewords. Measured: 15 genuine combines at −5 dB, 0 bytes delivered. CRC-guarded, so ineffective rather than unsafe | `docs/reference/prd_turn_protocol.md` M4 |
| **T/2 does not earn adoption on the deployed BPSK r1/2 waveform** — superseded as a *default* decision, not as a measurement | `passband-sim` | pre-FEC coded BER 1.44× better at delay 0.5 T (echo amp 0.9, SNR@4k 2 dB, n_taps 8) and **0.61–0.91× worse** at every other delay; post-FEC both receivers deliver identically across 0–4.8 T. Still true on this waveform — the default was reversed on real-radio evidence (next row), not on a new sim result | `run_frac_spaced_station.py`, `run_frac_spaced_station_prefec.py`, `bench_results/frac_spaced_station.md` |
| **T/2 is the station default since 2026-09-13** (owner gate) | `SSB-pair` | two of three bench radios need T/2 somewhere and a station cannot choose what the far end transmits: the IC-7300's transmit chain reads n6 0/7 against T/2 7/7, and rung 0 never closes into the FTX-1F's receiver. `--t2` is `BooleanOptionalAction, default=True`; `--no-t2` disables. **`AdaptiveLink`'s constructor default stays `False`**, so every figure in this file is unchanged by the gate. Known cost, and the reason `--no-t2` exists: −26 paired on `ccir_moderate` fading (p<0.0001, `sim`), never yet checked against a real ionospheric path | §Two-transceiver SSB bench; `scripts/tests/reachability.py` (`frac_spaced_rx`, `required`) |
| **Equalizer span: the ladder's 6 taps at the station** (the 2026-09-13 gate to 12 was **reversed 2026-09-27**) | `real-HF` + `passband-sim` | On the real coherent captures 12 taps lost **12/0** frames to 6 at T/2 (p = 0.00049, `adaptive_alignment_2026-09-27.md` leg 2); `--taps 12` stays the opt-in for the IC-7300 → FTX-1F receive case (0/3 → 3/3 on rungs v4-2 and v4-1). Why 12 loses (2026-10-09): least squares needs pilot runs of 2L − 1 = 23 and the dense / lean runs are 20 / 12, so a 12-tap receiver tracks from the preamble alone; through the chain it floors rungs 0–1 on `ccir_poor` (FER 0.11–0.23 at the top of the grid, never ≤ 0.10) and moves rung v4-4's floor from +4.6 to +18.9 dB@4k ([`ladder_floors_2026-10-09.md`](bench_results/ladder_floors_2026-10-09.md)) | `scripts/tests/reachability.py` (`eq_span_override`, `opt_in`) |
| **Equalizer span is bounded: T/2 n6 → n12 is free, n12 → n20 is harmful** | `sim` | 2560 paired trials, McNemar. n6 → n12: 1614 vs 1627 decodes, b=26, c=39, **p=0.136** — free overall, with `ccir_moderate` −1 (p=1), `ccir_good` +11 (p=0.001), QPSK rung v4-4 +18 (p=0.0001). n12 → n20: 1627 vs 1577, b=52, c=2, **p=1.65e-13**. The ladder's shipped tap count is unchanged at 6 and moving that default is **not** gated; the station flies 12 by default since the 2026-09-13 gate (row above), register row `eq_span_override` | [`bench_results/two_station_bench/`](bench_results/two_station_bench/) |
| **One acquisition serves a whole burst**: 16 frames decoded bit-exact from a single preamble | `sim` | top selectable rung (16-QAM r3/5), real HF channel, 8 Hz CFO, +22 dB; **31.8% of airtime saved** vs a preamble per frame | `modem/tests/test_otalink.py` |
| **Goodput-based rate selection delivers 1.67–2.06× the error-free pick** on `moderate` across +14…+26 dB@4k, **and below +14 the error-free rule picks nothing at all** (surface regenerated 2026-09-07, transmit-power convention; the pre-convention row read 1.26–1.75×) | `sim` | +4…+26 dB SNR@4k, **512 blocks/point**, burst 16, turnaround 0.5 s; retransmissions charged **full** airtime and no Chase combining, so a lower bound; P(gain ≥ 1.15×) = 100% on paired bootstrap at every point in that span, wide-equalizer geometry adopted (below) | `run_goodput_selection_campaign.py --analyze` |
| Same on `good`: **1.69–2.73×** across +18…+26 dB, and **no error-free pick below +18** (was 1.17–1.40× across +10…+26 before the convention change) | `sim` | as above; winners are the wide-equalizer 16-QAM r4/5–r7/8 rungs, none of which has an error-free floor at any SNR on the grid | `run_goodput_selection_campaign.py --analyze` |
| The gain is **not** from re-ranking existing rungs — that is worth **≤1.09× above +14 dB** | `sim` | criterion change alone, ladder and Doppler gate held fixed; it comes from admitting rungs the error-free rule structurally cannot | `run_goodput_selection_campaign.py --analyze` (the "gated" column) |
| **64-QAM never wins on delivered goodput** at 1× codeword, at any SNR on either profile | `sim` | 64-QAM r3/4 delivers 3303 bps at +26 dB on `good` against 16-QAM r3/4's 3789; the ×1.81 raw-rate prize does not survive its frame-error rate. At 4× codeword it is rung 15 (2026-10-18; Speed, above) | `run_goodput_selection_campaign.py` |
| The **wider receive equalizer (6 taps / half-window 20) is adopted** for the good-channel rungs | `sim` | receiver-only (a 4/8 and a 6/20 station emit a bit-identical stream — `test_taps_and_window_are_receiver_only`), so not a new rung or a wire change; measured 1.17–1.75× above (pre-convention; 1.67–2.73× on the 2026-09-07 surface) vs the old 4/8 geometry, folded into the two rows above | `run_goodput_selection_campaign.py`, `run_equalizer_geometry_sweep.py` |
| The wider window costs **1.44× decode work**, taking decode from ~25% to ~37% of frame airtime | `sim` | worst case (low SNR, all 8 turbo iterations), single-threaded CPU-seconds, 9 repeats, spread ±8%: 0.066 → 0.095 CPU-s against a 0.26 s frame, on an Intel Xeon 2.10 GHz vCPU. A **ratio**, not a real-time budget — see the note below | `run_equalizer_geometry_sweep.py` (timing inline in the devlog entry) |
| The stateful selector's smoothing **flaps 2.9–6× less** than the raw offset (re-measured 2026-10-11), but **the station does not run it**: both ends select statelessly on the wire report, so 36 protosim scenarios are identical with and without it ([record](bench_results/smoothing_protosim_2026-10-11.md)) | `sim` | unit model: session ladder, map errors −5/−8 dB inside the 10 dB clamp, 8 seeds, raw 20–54 changes per 500 frames in 6 cells, smoothed 5–10, raw 1–3% more priced goodput | the test, deleted 2026-12-07 with the stateful selector (T2) |
| **100% clean close** on every session that delivered | `model-sim` | 20 trials each at +30/+20/+16 dB; below the rung's floor (+14/+13 dB) nothing delivers but the session still closes 20/20 rather than storming — the 400 m field defect, fixed | `run_turn_sim.py` §4 (deleted 2026-12-07 with the stop-and-wait session, T2) |

> **Retired 2026-09-07 (re-measurement runbook, step 7) — four rows stood here and are not
> restated.** *Selective repeat 1.29–1.74× over cumulative-only*: its cited script contains no
> selective-repeat comparison. *Optimum burst ≈ 5.6 coherence times, fixed 32 → 65%, fixed 8 →
> 81%*: contradicted by the N=32 re-measurement (optimum **16 frames at every Doppler 0.1–2.0 Hz**,
> fixed 32 at 79% on its worst row, `burst × block / Tc` spanning 0.6–11.3); `arq/turn.py`'s
> `_BURST_COHERENCE_TIMES = 5.6` has lost its cited fit and its value is a gated protocol
> question. *Burst mode 2.16–3.32× stop-and-wait* and *gain grows with turnaround 2.53× → 4.35×*:
> both `model-sim` figures under the pre-2026-09-06 noise convention; the harnesses
> (`run_turn_sim.py`, `run_burst_sizing.py`) re-run under the transmit-power convention report a
> different measurement, not a correction of these, and their current output is the record. For
> orientation only (`model-sim`, 2026-09-07): burst mode reads **1.97–2.83× stop-and-wait** at
> 30 dB@4k, 0.05 Hz, 3000 B, 40 trials (BPSK → 16-QAM r3/5), saturating 1.00 → 3.30× from burst 1 to
> 32 at 8000 B; and burst sizing finds the optimum at **32 frames at 0.1 Hz and 16 at 0.3–2.0 Hz**,
> with the **adaptive rule at 0.77–1.00× of the best fixed value per row and 13% below a fixed 16
> overall (fixed 16 holds 98% of the best on its worst row)** — the "adaptive holds ≥ 95%
> everywhere" claim is refuted, not rescaled.

> **This supersedes the analytical "≈2–3 kbps" stop-and-wait estimate.** That figure
> assumed an ACK costs its own 72 bits and a turnaround costs nothing. Both are wrong:
> the PHY zero-pads every frame to a whole k-bit block, so an ACK occupies exactly as
> much air as a full DATA frame (a ~15× under-charge), and a turnaround is seconds of
> PTT, TX/RX switching and decode. The honest number is roughly 7× lower. Recovering
> that gap is the point of the windowed turn protocol
> ([`docs/reference/prd_turn_protocol.md`](reference/prd_turn_protocol.md)).

> **Timing measured in this project's cloud environment is a ratio, never a budget.** An
> earlier version of the row above said the wider window cost 1.83× and left decode at 160% of
> frame airtime — "already marginal". That figure was wrong three ways at once: `process_time`
> was summing multithreaded BLAS work, the box was at load 14 on 4 vCPUs, and the measurement
> ran at `nice -n 19` behind a saturating job. Measured single-threaded on an idle-enough
> process with repeats, the cost is 1.44× and decode is ~25% of airtime at the shipped
> geometry, not 160%. Only the *ratio* transfers: a Raspberry Pi 4 is several times slower
> than a 2.1 GHz Xeon core at NumPy, and the deployment target is the Phase 3 port (Rust by
> owner gate 2026-09-13) rather than Python at all — if it happens, since that gate chose a
> language and did not authorise porting; Stage 0 in
> [`reference/prd_rust_port.md`](reference/prd_rust_port.md) §9 is a kill gate. **Whether any
> geometry fits a real-time budget is a question this environment cannot answer** and must not
> be claimed to.

> **The ladder's tabulated error-free floors are optimistic**, and by a knowable mechanism.
> They were read off N=16 sweeps, where a rung sitting at FER 0.05 shows zero errors nearly
> half the time. Re-measured at N=256, `turbo-good-16qam-r35-4344bps` — tabulated error-free
> from +16 dB — carries FER 0.016–0.051 across +18…+26 dB and reaches zero at no SNR swept.
> This does not invalidate the rungs; it is why the goodput criterion, which prices a rung by
> its whole curve instead of by one threshold, is the better rule.

> **Caveat on the rung rates — superseded for station v0.03, and again by the narrowing.**
> Stations v0.01/v0.02 flew `TurboLink` at 693.5 bps data-only against the ladder's
> `turbo-bpsk-803bps` QAM-turbo framing, ~16% apart. Station v0.03 builds every rung through
> `RungLink`, so the gap applies only to results recorded with the retired stations.
> **Both rates above are 2400 Bd.** The ladder narrowed to 2000 Bd on 2026-09-21 and the same
> pair now reads **577.9 against 669.4** — so rung 3 flies at **669.4 bps**, not the 803 in
> its own name. The ~16% is a framing ratio and survives; the absolute figures did not, and
> every coherent rung's name is stale by exactly the 1.2× narrowing ratio (WS-P P5).

## The channel itself — what real paths do

Measured 2026-09-18/19 from PM95tq: one time station's carrier captured simultaneously on
GPS-disciplined public KiwiSDRs. Two corpora — **overnight** (66 captures / 51 usable, ~3 h,
`bench_results/sounding_campaign_2026-09-18.md`) and **a full working day** (123 / 100 usable,
02Z–12Z = JST 11:00–21:00, `bench_results/sounding_diurnal_2026-09-19.md`). The simulator
experiment that follows from them is `bench_results/measured_vs_gaussian_2026-09-19.md`.

| Claim | Class | Figure |
|---|---|---|
| **No path stayed inside one CCIR profile** over ~3 h | `real-HF-channel` | equatorial **88.8×**, auroral **71.9×**, mid-latitude **26.6×** spread range. The first two crossed from below `good` (0.1 Hz) to above `poor` (1.0 Hz) |
| Within one capture the channel is steady | `real-HF-channel` | interquartile window ratio **1.30** against a static-channel floor of **1.15** (400 s, 2131 fades). **Stationary over minutes, moving tens of times over the hour** |
| **The Doppler spectrum is not Gaussian** | `real-HF-channel` | **4–8×** a width-matched control, every path, both carriers. Diffuse, not a specular line: 15 captures at Rician K = 0.00 still score 5.6× |
| Correlation decays faster than the model predicts | `real-HF-channel` | measured/predicted `\|R\|` **0.78** at half a coherence time; a true Gaussian process returns 0.99–1.01 through the same pipeline |
| Bulk Doppler shift is not zero | `real-HF-channel` | median **0.249 Hz**, 42 of 51 captures at ≥3σ, on the row every profile sets to exactly 0.000. Harmless — CFO tracking removes it |
| **No differential Doppler** | `real-HF-channel` | every clean capture single-mode at 0.2 Hz resolution. The row that *would* break a single-CFO tracker is empty |
| **The non-Gaussian spectrum costs the modem nothing measurable** | `sim` (measured fading) | paired FER difference **−0.0020 ± 0.0056** over 48 points, t = −0.35, worse at 22/48. Penalty bounded **under ~0.15 dB** |
| **Half of daylight channel-time is off the shipped FER surface** | `real-HF-channel` | **49%** of 100 usable captures above 0.5 Hz (JST 11:00–21:00), against **35%** overnight. Median 0.433 Hz, p90 1.221, max 2.757. Mid-afternoon peak at JST 15:00 where the *median* alone reaches 0.981 Hz |
| The daylight corpus replicates the stationarity result | `real-HF-channel` | ranges of **2.8–97.9×** per path over 10 h; again no path inside one CCIR band |
| **An error floor does not make the outer loop give away rate** | `sim` (controller, floor at a measured level) | **0.97–1.01× an oracle** on the same path, 5 SNRs × 6 floor levels. Where a lower rung genuinely wins the loop moves there and the oracle agrees |
| **Real noise and measured fading add; fading dominates above 0.5 Hz** | `sim` (measured fading + real noise) | paired 2×2 at rung 3. Fading floor **7.0%** at CCIR `good` (0.1 Hz) rising to **16–29%** from 0.5 Hz up; real-noise floor **1.7–3.0%** throughout. Interaction −0.005…+0.030, **never significant** (p = 0.10–0.29). On a `good` path the two are the same order; above 0.5 Hz fading is 6–10× larger |
| **The anchor rung has an irreducible fading error floor the surface does not price** | `sim` | rung 3 (`turbo-bpsk-803bps`) is **0/420 on flat+AWGN** at 0–16 dB but holds 7–29% under fading, flat with SNR. `expected_fer` returns `None` for it on both `good` and `moderate`, at every SNR — this is a measurement where the surface is silent, on the rung every session opens on |
| *But* the OLLA offset does not rest at zero above the waterfall | `sim` | **−6.6 dB at 30 dB SNR with a surface that matches exactly**, because the top rung's measured FER clamps at 0.0703 and never reaches zero: successes rest, 7% of frames back off. At the measured real-noise floor it pins near the ±10 dB clamp and stops recovering. **No operational cost measured** — the rung is unchanged and goodput stays 0.99× oracle |
| **Real HF noise leaves an error floor above the waterfall** | `sim` (real captured noise, additive only) | rung 3, over the 9 dB where AWGN is clean: **36/480 frames fail on real noise vs 5/480 on AWGN** (7.5% vs 1.0%, Fisher p = 2.4e-07). First clean sweep point **+6.0 dB against −3.0 dB** for AWGN. Rung 0 the same shape. The 50% waterfall barely moves (+0.05…+0.28 dB) — the cost is not there. No coherent interferer in any sample (peak/median 2.9–9.2 dB): natural noise, not QRM |

**What this does to the rest of this file.** The Gaussian-spectrum result *strengthens* every
`sim` row above: the model's shape assumption is wrong about the ionosphere and demonstrably
harmless to this receiver at rung 3. The stationarity result does not — a profile describes a
*moment*, so any claim that assumes a path holds one profile for the length of a session is
still unproven, and that is where rate control lives.

**The AWGN assumption was also tested, separately and for the first time, and it is the
waterfall's *tail* that pays.** Every SNR figure in this file is measured against white Gaussian
noise. Decoded through *real captured HF noise*, the 50% point barely moves (+0.05…+0.28 dB),
but a **residual error floor appears above the waterfall**: rung 3 fails 7.5% of frames against
AWGN's 1.0% across the 9 dB where the AWGN arm is clean, and needs **+6.0 dB against −3.0 dB**
to deliver an error-free sweep point. Rung 0 (16-QAM r3/4) behaves the same way. So a link will
meet retransmissions at SNRs where the surface above predicts none. **That hypothesis is now
settled and the answer is no**: the outer loop stays within 0.97–1.01× of an oracle on the same
floored path at every SNR and floor level tested, so the goodput lost is the channel's, not the
controller's (`bench_results/olla_error_floor_2026-09-20.md`). Two rungs, two sources, additive
only: no fading, no delay spread. `bench_results/real_noise_2026-09-19.md`.

**Read the scope line before quoting any of this.** These measure channels, not the link.

**Every figure in this section is quoted post-guard.** Nine apparent findings died to their own
controls across the two corpora; the ninth — two captures reporting 27.9 and 34.7 Hz from an
empty channel, both clearing the 20 dB presence gate — moved the daylight headline by one point
(50% → 49%) and the maximum from 34.741 Hz to 2.757. The guard is a resolution criterion,
`modem.carrier_channel.spread_is_resolvable`, and it is a **partial** defence: it catches 38% of
pure-noise records, so "passed the gate" means *this failure was not detected*, never *this is a
carrier*. `bench_results/sounding_campaign_2026-09-18.md` §"The ninth".

## vs PACTOR-4 and VARA — sessions on the incumbent study's grid, then the PHY

**Sessions (2026-11-14, `stack-sim`, one seed a cell).** The deployable stations ran the Winlink/N5TW IONOS study's
channels and SNRs: WGN, MPG (0.1 Hz / 0.5 ms = `good`) and MPP (1 Hz / 2 ms = `poor`), SNR in 3 kHz. The metric is
on-air bytes over the transfer, from the first key-down to the end of the last DATA burst. The study's Take Three
(2020-11-02) is primary; method, every cell, the arms and the caveats are in the
[record](bench_results/incumbent_parity_2026-11-14.md). Ratios are against Take Three:

| channel | SNR dB@3k | PACTOR-4 bps | VARA HF bps | shipped then bps (× P4, × VARA) | receiver fixed, branch (× P4) | `main` 2026-12-08, lockstep (× P4, × VARA) |
|---|---|---|---|---|---|---|
| WGN | 20 | 5373 | 3147 | 2025 (0.38, 0.64) | 2813 (0.52) | 2406 (0.45, 0.76) |
| WGN | 10 | 2107 | 733 | 1049 (0.50, 1.43) | 1275 (0.61) | 1213 (0.58, 1.65) |
| WGN | 5 | 547 | 307 | 475 (0.87, 1.55) | 1142 (2.09) | 758 (1.39, 2.47) |
| WGN | 0 | 213 | 160 | 234 (1.10, 1.47) | — | 270 (1.27, 1.69) |
| MPG | 20 | 2867 | 1573 | 1876 (0.65, 1.19) | void | 1952 (0.68, 1.24) |
| MPG | 10 | 1027 | 413 | 577 (0.56, 1.40) | 1019 (0.99) | 1080 (1.05, 2.62) |
| MPG | 5 | 320 | 227 | 157 (0.49, 0.69) | 332 (1.04) | 389 (1.21, 1.71) |
| MPP | 15 | 2027 | 960 | 1447 (0.71, 1.51) | — | 1471 (0.73, 1.53) |
| MPP | 0 | 133 | 133 | 140 (1.05, 1.05) | — | 114 (0.86, 0.86) |

- **As shipped:** behind PACTOR-4 from 10 to 20 dB@3k and level at 0 dB. Ahead of VARA from 15 dB down on WGN and MPP;
  behind it at WGN 20 and MPG 0–5.
- **The top is a receiver defect, not the protocol.** The T/2 receiver measured no Doppler, so the station these rows
  measure (before 2026-11-15) is capped at rung 12 (2678 bps). A 16.1 s cycle carries 14.0 s of DATA (87%). With rung 15 opted in (`--top-rung`) the
  waveform reaches 4799 bps at WGN 30, 0.89× PACTOR-4, at a drive the bench rigs cannot give it.
- **D2 merged (2026-12-08, lockstep stack-sim, on-air bytes, one machine's pair; [record](bench_results/g1_d2_2026-12-08.md)):**
  the receiver's own Doppler after two agreeing windows reaches rung 0 at 46 s against 77 s, 1.086× the column's `main`
  at WGN 20 and 30 (about 0.49× PACTOR-4 at WGN 20), no cell of the grid below 1.000×.
- **Rung 15 by default (2026-12-21, lockstep stack-sim, on-air bytes, normalised drive; [record](bench_results/g1_top_rung15_2026-12-21.md)):**
  at WGN 30 rung 15 flies and its steady state reads 0.99× PACTOR-4 (5341 bps between 60 and 120 kB). The session
  reads 0.64× at 60 kB and 0.78× at 120 kB, because the top rung starts at 46 s. At WGN 20–25 rung 0 is the top and its
  steady state reads 0.61×, so parity there needs a faster rung at 18.75–23.75 dB@4k.
- **On `main` (2026-12-08, lockstep stack-sim, on-air bytes; [record](bench_results/g1_main_rerun_2026-12-08.md))** level or
  ahead of PACTOR-4 at WGN 0–5 and MPG 5–10, behind it above 10 dB and at MPP 0 and 10 (MPP 5 ahead on three
  seeds of four); the top is reached late: at WGN 30 it
  opened on rung 12 for four bursts (about 50 s) before stepping up to rung 0. The fix (merged 2026-11-15, `bfcea75`) closes the mid gap on WGN 5 and MPG 5–10. On MPG its stateless selector
  chases a report that swings a median 2.3–3.1 dB a burst, losing up to 30% of the gated rungs' frames (its falsifier
  fired); the step-up report proposed for it gained nothing and was deleted 2026-11-22 ([record](bench_results/stepup_campaign_2026-11-21.md)).
- **Two revisions disagree.** Take Two (2020-07-05) sits 5–10 dB lower for the incumbents, and against it Fractor is
  behind the better incumbent everywhere (0.07–0.77× as shipped). The criterion written before the sweep (≥ 0.9× the
  better incumbent, Take Two) is met nowhere.

**The PHY anchors.**
- **Rate:** PACTOR-4 SL10 is 5512 bps net at +17 dB (≈ 7500 coded raw). Rung 15 carries 6750 bps from +23.7 dB@4k
  (`passband-sim`, calibrated senders only), and rung 0 4628.6. The speed ceiling measured off the ladder is 6568 bps
  at +15.0 dB on AWGN (`sim`).
- **The deep end:** PACTOR-4's −20 dB@4k is a sync/hold figure. SL1 (46.93 bps) at −20 dB would be 81.7% of capacity,
  so its traffic floor is near −14…−16 dB@4k ([`prior_art_phy.md`](reference/prior_art_phy.md) §12.1). Fractor's
  deepest data rung is 14 (28 bps to −14.4 dB@4k, `sim`) and its deepest rung 6 (3.3 bps at −22.7 dB, own
  acquisition). The −26/−30 dB figures were genie-sync PHY bounds; that family is deleted.
- **Delay spread:** about 6 ms equalized on rungs 1–3 and 11–13 ([record](bench_results/req_long_delay_2026-10-10.md));
  rung 0 about 3 ms. PACTOR-4's about 9 ms is inferred from its training length; Fractor's 8.8 ms was a harness
  result, not a flown configuration.
- **Compression:** PACTOR-4's PMC reaches 10 500 bps on text. Fractor compresses the stream before chunking, × the
  payload's own ratio (1.63× on the parity payload, 1.74× on a 539 B ham message). Quote the wire rate and the
  goodput together: a repeated-template payload once read 24 kbps.
- **What none of this is:** on-air. PACTOR-4 and VARA have a decade of on-air hardening. Fractor's sessions are
  bench (`RF-bench`) and stack-sim, and its ionospheric evidence is one-way decodes.

## The frame-driven receiver (merged 2026-11-25)

| measure | the frame-driven receiver | main before it | class | record |
|---|---|---|---|---|
| first CONNECT heard, strong bench path | 10 of 10 (opening 5.05 s) | 0 of 8 (26.5 s) | `RF-bench` | [step 4](bench_results/frame_driven_bench_2026-11-22.md) |
| robust decode lag, weak bench path (~−10 dB@4k), p95 | 0.33 s (16 windows) | 8.21 s (10) | `RF-bench` | [B5 bench](bench_results/b5_bench_2026-11-25.md) |
| receive CPU per audio second, phase C grid, geomean against main | 0.675 | 1 | `stack-sim` | [trace](bench_results/b5_trace_2026-11-25.md) |
| delivered goodput, phase C grid, geomean against main | 0.982 (two cells below 0.95, traced to rate control) | 1 | `stack-sim` | [trace](bench_results/b5_trace_2026-11-25.md) |
| CM5 (Pi 5) in-session windows, median real-time fraction | 0.29 (one window 1.26) | not measured | `RF-bench` audio | [phase F](bench_results/frame_driven_phaseF_cm5_2026-11-25.md) |

The weak path's first CONNECT still fails on every build (F2, 0 of 10): connection setup's (BACKLOG 4b).

## Evidence index — notes not cited above

Every note in `bench_results/` is linked from this file, a PRD or the backlog
(`scripts/tests/test_doc_structure.py`). These are the ones the sections above do not cite.

**Waveform and receiver.** [every robust rung but one fails on the payload, not on acquisition (T7)](bench_results/acquire_vs_decode_2026-09-23.md) · [split-baud fine CFO 11–18× tighter; it never cost decodes (P12)](bench_results/splitbaud_fine_cfo_2026-09-22.md) · [whether the split-baud receiver can locate more than one frame per acquisition](bench_results/splitbaud_multiframe_2026-09-23.md) · [M-ary payload order sweep m = 8 → 64 (P8)](bench_results/mary_order_sweep_2026-09-22.md) · [an LDPC payload and frequency diversity on the mid-ladder rung: both worth 0 dB](bench_results/midladder_ldpc_hop_2026-09-22.md) · [64-QAM wins on the regenerated surface (later failed through the chain)](bench_results/sixtyfour_qam_wins_post_c2_2026-09-23.md) · [rungs v4-5/2/v4-7 are the only rungs that work at 2 ms delay spread](bench_results/c2b_doppler_column_2026-09-23.md) · [how many rungs earn their place](bench_results/ladder_audit_2026-09-22.md) · [a short low-rate LDPC (240,100) already builds and decodes at ~2.7 dB (P9)](bench_results/short_ldpc_exists_2026-09-23.md)

**Ladder floors on real radios.** [rung 5's floor on hardware, ≈ −19 against a declared −17.0](bench_results/rung17_floor_on_radios_2026-09-25.md) · [rung 9 misses its declared floor by ~5 dB on hardware](bench_results/rung21_shortfall_2026-09-24.md) · [rung 7's crawl-surface row reproduces the −11.0 bench figure](bench_results/rung19_surface_row_2026-09-24.md) · [where and when the coherent rungs can be reached, from WSPR](bench_results/coherent_windows_wspr_2026-09-28.md) · [the 15 m Europe null: the probe prices the path and cannot see the receiver](bench_results/europe_null_2026-09-23.md)

**Session, turn and station.** [the turn protocol runs; turnaround budget exceeded on 39 of 40 turns](bench_results/orchestration_sessions_2026-09-25.md) · [the listener could not hear a mirroring peer (fixed)](bench_results/rx_mirror_rung_2026-09-29.md) · [teardown after a fade: the reported defect misattributed, a latent one fixed](bench_results/teardown_after_fade_2026-09-27.md) · [the exchange harness reported the previous session's result (fixed)](bench_results/exchange_harness_reports_stale_sessions_2026-09-25.md) · [O2, the crawl-family burst detector, built and measured (gate 12)](bench_results/crawl_burst_detector_2026-09-28.md)

**Bench instruments, interference and identification.** [a band-plan-gated HackRF interferer](bench_results/hackrf_interferer_instrument_2026-09-25.md) · [a carrier kills the link below the interferer's resolution](bench_results/qrm_carrier_on_radios_2026-09-25.md) · [the channel scanner on the real band: AGC recovery was the false busy](bench_results/occupancy_real_listens_2026-09-27.md) · [the CW-ID control can say "not heard"](bench_results/cw_id_local_null_2026-09-27.md) · [the first Fractor frame received over an ionospheric path (daegu)](bench_results/first_ionospheric_frame_2026-09-21.md) · [HackRF clock sharing for coherent two-box links (2026-08-23)](bench_results/hackrf_clock_sharing_investigation.md)
