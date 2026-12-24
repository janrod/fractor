# Known Doppler "halves the fades": mostly a channel-model artefact, plus one real selector over-reach

**Evidence class:** `sim` for every number here (protosim, the virtual-clock two-station
simulator, 48 paired seeds unless stated). Nothing was measured on a radio or through the
passband chain. **Date:** 2026-09-28. **Harness:** `scripts/run_known_doppler_fade.py`.
**Data (gitignored):** `results/known_doppler_fade.json` (12 arms), `results/known_doppler_fade_options.json`
(8 option arms), merged in `results/known_doppler_fade_all.json`. **Code:** `Scenario.snr_timing`
in `arq/protosim.py` (opt-in, default `"keydown"`, byte-identical to before) and
`arq/tests/test_protosim_snr_timing.py`. **No shipped default moves.**

## The finding under diagnosis

`repricing_package_2026-09-28.md` §4 reported that with a known Doppler (0.5 Hz, `moderate`),
protosim's fade arms deliver 0.41–0.71× what they deliver at unknown Doppler, under every
pricing and both FER worlds. The controller settles on rungs 3/4 at +6 dB before the fade where
the unknown-Doppler controller settles on rung 7, and the fade then goes worse. Every WS-C verdict
so far ran at `doppler=None`, while the deployable knows its Doppler after its first coherent
decode (`station_v0_03.py:521`, `eff_doppler = link.last_doppler_hz`).

## Reproduction (the known-good control)

At 6 seeds, the harness's `D0/Dm/Dg` arms on the genie world reproduce the package's
`D0-Wg-A`/`Dm-Wg-A`/`Dg-Wg-A` records bit for bit: 180 runs over 10 scenarios, same goodput and
same key-down count in every one. The new `snr_timing` field at its default changes nothing.

## What "knowing the Doppler" changes in the selector

It changes the selection rule for the coherent rungs, not just a parameter. With the Doppler
unknown, `_channel_for` returns `None`, the coherent rungs are ranked on raw `info_bps` behind
their floor-plus-1 dB rule, and the Doppler-gated rungs 0–4 are locked. With it known, every
coherent rung except rung 8 is priced on its measured FER row and ranked by
`CostModel.goodput_bps`. At +6 dB on `moderate` that ranks rung 4 at 1228 bps (FER 0.05) and rung 3
at 1214 (FER 0.30). The two tie within 1%, so the ±1 dB estimate noise decides between them.
The unknown-Doppler rule picks rung 7 (1269 raw bps; its true FER at +6 is 0.05).

So the unknown-Doppler arms measure a controller the station runs only until the CONNECT_ACK
decodes. The known-Doppler arms are the deployable.

## Mechanisms, with falsifiers written before the sweep

The harness docstring holds these as written before the 48-seed run.

* **M1: one pre-fade burst decides the session.** The fades start at t = 8–10 s. Exactly one
  DATA burst goes out before them, and every frame it fails to deliver is later repaired at
  rung 19's 57 bps. *Falsifier:* the penalty persists among seeds where both arms' responders
  hold the same number of DATA frames at fade onset.
* **M2: the channel model credits the slow burst.** protosim drew every frame of a key-down at
  the SNR at the key-down's start (`ReplayChannel.emit`'s docstring says so). *Falsifier:* under
  per-frame timing the known/unknown ratio on `fade+6-to--6@10s` stays at or below 0.6.
* **M3: the descent is worse.** *Falsifier:* the known-Doppler initiator keys its first robust
  rung no later than the unknown-Doppler one (median).
* **M4: the bypassed Doppler gate.** The goodput criterion admits rungs 0–4 (`max_doppler_hz =
  0.15`) at 0.5 Hz because a measured row exists. *Falsifier:* removing rungs 0–4 at known
  Doppler does not restore the unknown-Doppler goodput.
* **M5: the selector prices a burst as selective repeat.** `CostModel.goodput_bps` charges a lost
  frame one slot in a later burst and calls itself a lower bound. The turn protocol does not work
  that way. If the burst's end-of-turn frame is lost, the receiver stays silent: `on_burst` "R1
  degraded path", "we CANNOT reply here". The sender then times out and resends the whole burst.
  A lost ACK does the same. *Falsifier:* charging those two events does not recover the static
  and fade losses.

## M2: the key-down SNR draw, and it is most of the finding

Traced on seed 1 of `fade+6-to--6@10s`. The unknown-Doppler initiator keys rung 7 with 8 frames
at 5.41 s. That burst takes 6.67 s and ends at 12.07 s, but the fade ramps from +6 to −6 dB over
10.0–12.0 s. protosim drew all eight frames at +6 dB, and all eight arrived. The known-Doppler
initiator keys rung 3 with 7 frames at 5.41 s, taking 3.35 s and ending at 8.76 s, clear of the
ramp. At FER 0.30, 5 of the 7 arrived and the end-of-turn frame was lost. A frame delivered
before the fade costs under a second of airtime; one the fade catches costs a 25.6 s rung-19
key-down plus its turn.

`Scenario.snr_timing = "frame"` draws each frame at the trajectory's SNR at the frame's own
midpoint. The frames are spaced evenly over the key-down, the grid `capture` already uses. Static
scenarios are identical under both timings: 7 static scenarios, 48 seeds each, every arm
`IDENTICAL`. Paired by seed, known (Dm) against unknown (D0) Doppler, genie world:

| scenario | key-down timing: D0 → Dm bps | Dm/D0, W/L, sign p | frame timing: D0 → Dm bps | Dm/D0, W/L, sign p |
|---|---|---|---|---|
| fade+6→−6 @10s | 224 → 108 | **0.482**, 4/44, 1.5e−9 | 108 → 108 | **0.999**, 30/18, 0.11 |
| fade+6→−13 @10s | 125 → 51 | **0.404**, 2/46, 8e−12 | 39 (47/48 compl.) → 52 | **1.323**, 30/18, 0.11 |
| fade+6→−18 @10s | 28.5 → 18.7 (37/48) | 0.656, 1/47, 3e−13 | 26.0 → 23.1 (46/48) | 0.887, 11/37, 2e−4 |
| fade+6→0 @8s | 423 → 136 | 0.320, 4/44, 1.5e−9 | 149 → 109 | 0.734, 20/28, 0.31 |
| static+12 | 1556 → 1237 | 0.795, 13/35, 0.002 | same (identical) | 0.795 |

On the chain world, frame timing, the ratios are −6 dB **1.002**, −13 dB **1.185**, −18 dB 0.854
(p 3e−4) and →0 dB 0.665 (p 7e−4).

**M2's falsifier did not fire, and per-frame timing moves the unknown-Doppler arm, not the
known one.** D0's −6 dB goodput halves (224 → 108) while Dm's does not move (108 → 108). With
frames drawn at their own time, D0's end-of-turn frame falls in the ramp on **every** seed
of the −6 dB arm (arrival 0.96 → 0.00). Its responder holds 6.4 frames at fade onset rather than 7.7. The
package's "known Doppler halves the fades" was the unknown-Doppler arm getting 1.3–2.5 frames it
keyed into the fade for free (7.7 held against 6.4/5.8/5.2 on −6/−13/→0 dB).

**M1 holds.** Under key-down timing the known-Doppler responder holds fewer frames at fade onset
on 47 of 48 seeds. Under frame timing the ratio sorts by that difference: on −6 dB it is 0.73
where Dm holds fewer (14 seeds), 1.10 where they hold the same (28) and 1.24 where Dm holds more
(6). The falsifier did not fire.

**M3 is false for the −6/−13 fades.** The known-Doppler initiator reaches its first robust rung
*earlier*: median 30.5 s against 36.4–37.0 s. Likely because its shorter coherent windows run S2's three
silent windows out sooner (not traced).

## What survives: two real effects

### M5: the goodput criterion over-reaches, with no fade involved

`static+12` is identical under both timings and reads **0.795** (13/35, p 0.002) known against
unknown, and **0.676** (9/39, p 1.5e−5) on the chain world. `static+12-loss0.2` reads 0.79. At
+12 dB, 0.5 Hz, the goodput argmax picks rung 0 at FER 0.38 (priced 1950 bps) over rung 2 at FER
0.11 (1864). The modelled gain is 4.6%. Seed 1, traced: rung 0's two-frame retransmission bursts
lost their end-of-turn frame three times running. Each time the responder heard one frame, stayed
LISTENING and keyed nothing. The initiator waited out its 3.08 s listen and resent both frames,
including the one already delivered. At FER p a burst's handoff is lost with probability p, and
so is its ACK if it flies the same rung. The cost model charges neither.

Measured as a harness-only option, `eotack` multiplies a burst-priced coherent rung's goodput by
(1 − FER)², charging the end-of-turn frame and the ACK. Against shipped known-Doppler selection
(genie world, frame timing):

| scenario | eotack / shipped (Dm) | W/L, p | eotack (Dm) / unknown Doppler (D0) | W/L, p |
|---|---|---|---|---|
| static+12 | **1.418** | 41/7, 6e−7 | 1.127 | 47/1, 3e−13 |
| static+12-loss0.2 | 1.332 | 33/15, 0.013 | 1.057 | 35/13, 0.002 |
| static+6 | 1.124 | 25/13, 0.07 | 1.131 | 47/1, 3e−13 |
| static+8 | 0.994 | 16/31, 0.04 | 1.044 | 35/13, 0.002 |
| static+4 | 1.008 | 3/1 | 1.074 | 42/6, 1e−7 |
| static+2 | identical | | 0.893 | 24/17, 0.35 |
| drift+10 at −6 dB/h | 1.143 | 23/25, 0.89 | 1.103 | 46/2, 8e−12 |
| fade+6→−6 | 1.114 | 34/5, 2e−6 | 1.112 | 34/14, 0.006 |
| fade+6→−13 | 1.215 | 36/3, 4e−8 | 1.608 | 42/6, 1e−7 |
| fade+6→−18 | 1.101 (46 → 48 compl.) | 31/8, 3e−4 | 0.977 | 14/34, 0.006 |
| fade+6→0 | 1.240 | 25/10, 0.017 | 0.911 | 27/21, 0.47 |

On the chain world (Dm-Wc-fr-eot against Dm-Wc-fr) it reads `static+12` 1.605, −18 dB 1.161
(completions 43 → 47), →0 dB 1.378, −13 dB 1.156, −6 dB 1.042 and `static+8` 1.017 (16/31,
p 0.04). On `good` (0.1 Hz) it reads `static+12` 1.450, −13 dB 1.281 and −18 dB 1.139, while
`static+10` goes 1.045 by mean but 14/34 by seed (p 0.006). With the Doppler unknown it is inert
(`D0` arms `IDENTICAL`), as it must be, since no coherent row is consulted.

**M5's falsifier did not fire.** With the handoff and the ACK charged, knowing the Doppler is
worth +4…+13% on the static and drift arms and up to 1.6× on the −13 dB fade. The residual
losses against unknown Doppler are −18 dB at 0.977 (all 48 complete in both) and `static+2` /
→0 dB (n.s.).

The other option, `fercap`, refuses any coherent rung priced above FER 0.10, which is the
ladder's own declaration criterion. It is weaker: `static+4` 0.875 (15/33, p 0.013) and `good`
−6 dB 0.802 (15/33, p 0.013). It is also much stronger on →0 dB (2.63×), for the reason below.

### The stale report after a fade (`fade+6-to-0@8s`)

Under frame timing this arm still reads 0.73 on the genie world (n.s.) and 0.665 on the chain
world (p 7e−4). The mechanism is not the pre-fade burst: the initiator keys its first robust rung
at 48–51 s against 36 s. Traced on seed 12, known Doppler: the fade to 0 dB leaves the responder
hearing nothing. Its report walks down 0.5 dB per silent window (`observe_silence`) from about +6, and at that stale
report the selector keeps choosing rungs 3/4, whose true FER at 0 dB is 1.00/0.98. Nothing
decodes, so no fresh in-burst SNR ever corrects the report. The session waits for S2, which by
then has walked to rung 19 (57 bps) rather than rung 20 (198 bps, FER 0.00 at 0 dB).

The unknown-Doppler arm keys rung 7 into the same fade. Rung 7's FER at 0 dB is 0.86, not 1.00,
so it occasionally decodes ("011" at 21.47 s). That decode refreshes the report to 0 dB, and the
selector moves to rung 20 by itself. A merely marginal rung acts as a probe; a dead one leaves the
report stale. This is C1's missing model of time, made visible by the more aggressive selection.
It is not a new defect.

### M4 is false: the Doppler gate is not the mechanism

With rungs 0–4 removed at known Doppler, `Dm-Wg-fr-ng` against `D0-Wg-fr` reads −6 dB 0.877,
`static+12` 0.931 and `static+6` 0.858. The same over-reach reappears inside the safe family: at
+6 dB the selector takes rung 6 at FER 0.27 over rung 7 at 0.05. The gate bypass in
`_regime_doppler_ok` behaves as documented. A measured row replaces the gate, and the row is
consistent.

### `good` and static

At 0.1 Hz (`Dg`), frame timing: fades −6 and −13 dB read 1.52 and 2.12 against unknown Doppler,
and →0 dB 0.61 (n.s.). `static+12` reads 0.774 (p 0.013), the same M5 over-reach. Static +4…+10
at 0.5 Hz read 0.97–1.07, n.s., so where the argmax does not trade into a high-FER rung, knowing
the Doppler is neutral.

## Classification

* **(b) A protosim modelling artefact is most of the reported finding.** On −6 and −13 dB
  (0.48 and 0.40 → 1.00 and 1.32), for about half of the gap on →0 dB, and for part of −18 dB.
  `ReplayChannel.emit` drew a whole key-down at its start SNR, which rewards a long burst keyed
  just before a fade. The Doppler itself is modelled faithfully for these scenarios. The station
  learns it from the CONNECT_ACK decode, before the first DATA burst, and holds the last estimate
  through a fade that decodes nothing. protosim holds the scenario value from t = 0, which differs
  only before that first decode. This diagnosis did not measure estimator error on the Doppler.
* **(a) A real selector defect, on the design side of the line.** `CostModel.goodput_bps` models a
  burst as selective repeat and calls itself a lower bound. Under this turn protocol it is an
  upper bound whenever the end-of-turn frame or the ACK can be lost, so near-ties between a
  low-FER and a high-FER rung resolve toward the high-FER one. The cost is 0.80× at +12 dB,
  0.5 Hz, with no fade, and 0.68× on the chain world. It is real under both timings and every
  world. Fixing it changes which rung the station flies, so it is **not** fixed here.
* **(c) Correct behaviour** at static +4…+10 dB, where the known-Doppler controller matches or
  beats the unknown one.

## What was changed

* `Scenario.snr_timing` (`"keydown"` default, `"frame"` opt-in) in `arq/protosim.py`, the channel
  model only, away from the crawl-receive path. The frames are drawn in the same order, and a
  run is draw-for-draw identical wherever the trajectory is flat over a key-down. Once one
  frame's outcome differs the generator streams part, because the loss draw short-circuits, so
  the pairing is by seed. `arq/tests/test_protosim_snr_timing.py` pins five properties. Unknown
  values are refused. `keydown` is today's single draw per key-down. `frame` draws rung 7's
  8-frame burst at its own midpoints, the first at +6 and the last below 0 dB. A burst clear of
  the ramp is identical under both. A static session is identical end to end.
* Tests: `arq/tests` (without `test_par_bench.py`) plus `scripts/tests/test_reachability.py`,
  single process, gave 1128 passed, 1 skipped, 13 xfailed and 5 failed. All five failures are in
  `arq/tests/test_turn.py` (`_last_snr` stays `None` for a frame fed to an IDLE session). They
  come from `311cc31` (IDLE admits only CONNECT), which is on the base, and neither `arq/turn.py`
  nor `test_turn.py` differs between that commit and this branch. This work does not touch them.
* `scripts/run_known_doppler_fade.py`, the instrument. Its `fercap`/`eotack` options are
  harness-only monkeypatches that nothing shipped constructs.

## Options for the owner (design, no code)

1. **Flip protosim's default to `snr_timing = "frame"`.** This is an instrument correction, but it
   re-bases every fade number in the standing matrix, including the S2, short-control and 900 s
   hold verdicts, which were all measured on the start-SNR draw. Cost: a re-run of those verdicts
   and re-pinning any test that asserts a fade-arm figure. The recommended order is to re-measure
   the WS-C verdicts under `frame` first and then flip. Not done here: another session is editing
   `arq/protosim.py`, and the flip is a lead-level call on the matrix's baseline.
2. **Charge the turn's single points of failure in the selector (`eotack`).** Multiply a
   burst-priced coherent rung's goodput by (1 − FER)² in `CostModel.goodput_bps` or
   `RateController.goodput_bps`. This copies no incumbent directly: PACTOR and VARA step on
   ACK2/ACK3 delivery, not on an FER table. Measured `sim` only, it improves every scenario it
   moves, is inert at unknown Doppler, and flips no completion the wrong way. Risks: the
   (1 − FER)² form assumes the ACK flies at the same FER, and on a lightly asymmetric path it
   over-charges. A chain-row world (`selector_surface = "chain"`, not measured with this option)
   and the WS-C verdicts would need a re-run. This is an owner gate (it changes the rung the
   station flies), and the natural companion to the repricing package's option B.
3. **FER cap at 0.10 (`fercap`).** Simpler, and it also rescues the stale-report case (→0 dB
   2.6×). It loses 12% at `static+4` and 20% on `good` −6 dB, so it is dominated by option 2
   except on →0 dB.
4. **Protocol side: let the receiver answer a burst whose end-of-turn frame was lost.** The
   receiver already knows `burst_len` from any frame of a v4 burst. This touches `arq/turn.py`,
   the "R1 degraded path" design, and was **not measured** here.
5. **For the stale-report case (→0 dB):** this belongs to C1 (a model of time). One candidate is
   to prefer a marginal rung as a probe over a dead one when the report is stale by silence. That
   is design and not measured.

The repricing package's P2 hypothesis ("a higher-FER rung at fade onset leaves more unacknowledged
frames") is M1 plus M5. Its fade magnitudes carry the M2 artefact, and its known-Doppler section
is superseded by this doc.

## What this does not settle

* Every number is `sim` on Watterson two-tap FER rows with independent per-frame draws. The
  (1 − FER)² charge was tested as a selector option, not validated against the chain.
* Doppler estimator error was not modelled. Both stations receive the scenario's exact value.
* The residual −18 dB (0.89, 46/48 complete against 48/48) and →0 dB gaps are traced on single
  seeds only. The →0 dB mechanism rests on one trace plus the median first-robust time.
