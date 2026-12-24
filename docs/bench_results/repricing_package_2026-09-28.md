# Repricing the selector on the chain column: the WS-C decision package

**Evidence class:** `passband-sim` for every FER row (rung 8's new rows, the knee table, the
burst shape); `sim` for the selector shape and every protosim number. Nothing here was measured
on a radio. **Date:** 2026-09-28. **Harnesses:** `scripts/run_repricing_package.py` (legs `knee`,
`shape`, `protosim`), `scripts/run_surface_through_chain.py` (rung 8 on `poor`/`flutter`),
`scripts/run_chain_burst_structure.py` (the knee's burst shape). **Data (gitignored):**
`results/surface_through_chain.jsonl`, `results/repricing_{knee,shape,protosim}.json`,
`results/repricing_burst.log`. **Code:** `RateController.selector_surface` and
`protosim.Scenario.selector_surface`, both default `"shipped"` (byte-identical to before; tested in
`arq/tests/test_selector_surface.py`). **No shipped default moves.** The owner decision is in the
last section.

## The question

With both receiver defects fixed (the alignment, and the peak-relative acquisition gate at
ε = 0.05), the chain column agrees with the genie surface on the plateau and the remaining gap is
at the knee. Rung 8, the anchor every session opens on, is the last shipped rung with
`fer_key = None`. So there are three candidate pricings for the selector:

* **A**, shipped: the genie-timed baseband surface (`arq/fer_surface.py`, +4…+26 dB), rung 8 on
  its floor rule.
* **B**, `shipped+rung8`: A plus rung 8 on its chain row (the shipped receiver).
* **C**, `chain`: every coherent rung on its chain row (`FER_SURFACE_CHAIN`, −2…+26 dB).
* **D** (diagnostic, harness-only): the genie rows on the chain's −2…+26 grid. C − D is the
  receiver; D − A is the grid's extent below +4 dB.

## A finding from reading the code, before any sweep

The selector reads a coherent FER row **only when the Doppler is known**
(`rate_control._channel_for`). protosim's scenarios default to `doppler=None`, under which every
coherent rung is ranked on raw `info_bps` behind its floor rule. So in every protosim matrix run
to date the coherent surface was never consulted by the selector, and **A, B and C are the same
controller**. The deployable does know its Doppler after its first coherent decode
(`station_v0_03.py`: `eff_doppler = link.last_doppler_hz`). The protosim leg therefore runs at
`doppler = 0.5` (the `moderate` curve) and `0.1` (`good`), and at `None` as the control.

## Falsifiers, written before the sweeps (harness docstring)

* **R1.** Rung 8's chain row on `moderate` first reads FER ≤ 0.10 at +4 on the grid, about 2 dB
  above its declared 0.0 dB floor, where its genie row crosses near 0.0. On `poor` the chain
  crossing is higher. On `flutter` it never reaches FER ≤ 0.10 below +10 dB. If the `moderate`
  crossing sits at or below +0.5 dB, "the anchor's floor is 2 dB optimistic through the chain"
  is false.
* **K1.** The 2026-09-28 doc says chain crossings sit 2–6 dB above the genie rows. Any rung whose
  chain crossing is within 1 dB of its genie crossing on `moderate` voids the knee argument for
  repricing that rung.
* **P0.** With `doppler=None`, arms A/B/C must give identical records on every (scenario, seed).
* **P1.** World = chain, Doppler known. If C against A moves no scenario outside 0.95–1.05 and
  flips no completion, repricing is inert and the gate is moot.
* **P2.** C ≥ A on world = chain where the session lives at the knee (`static+4`,
  `fade+6-to-0@8s`, `h6-static0`). If C loses anywhere (ratio < 0.95, losses > wins), say where.
* **P3.** A WS-C verdict (S2, short control as the anchor-pin fix, the 900 s hold) changes sign if
  some scenario's paired ship-vs-knob delta is significant (sign test p < 0.05) in opposite
  directions under two pricings, or completions differ by ≥ 2 in opposite directions.
  Prediction: no sign change.

## 1. Rung 8's row

`passband-sim`, 256 blocks/cell, the campaign's seeds, the shipped receiver (`RungLink(8)`: peak
gate at 0.05 plus fallback alignment). Genie = arm B (baseband, the ladder's own config,
transmitter's frame position). `moderate`/`good`/`awgn` are the published column; `poor` (2 ms /
1 Hz) and `flutter` (0.5 ms / 10 Hz) are new.

| channel | arm | −2 | 0 | +2 | +4 | +6 | +8 | +10 | +14 | +20 | +26 | FER ≤ 0.10 from (interp.) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| moderate | chain | 0.383 | 0.191 | 0.102 | 0.039 | 0.023 | 0.004 | 0.012 | 0.020 | 0.008 | 0.016 | **+2.05** |
| moderate | genie | 0.398 | 0.105 | 0.047 | 0.004 | 0.004 | 0 | 0 | 0 | 0 | 0 | +0.19 |
| good | chain | 0.352 | 0.234 | 0.102 | 0.031 | 0.012 | 0.004 | 0 | 0 | 0 | 0 | +2.04 |
| good | genie | 0.348 | 0.172 | 0.098 | 0.031 | 0.020 | 0 | 0 | 0 | 0 | 0 | +1.94 |
| poor | chain | 0.418 | 0.137 | 0.074 | 0.035 | 0.039 | 0.016 | 0.012 | 0.020 | 0.012 | 0.020 | **+1.17** |
| poor | genie | 0.289 | 0.055 | 0.012 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | −0.39 |
| flutter | chain | 0.824 | 0.305 | 0.105 | 0.062 | 0.090 | 0.082 | 0.082 | 0.066 | 0.062 | 0.062 | **+2.25** |
| flutter | genie | 0.441 | 0.012 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | −0.41 |
| awgn | chain | 0.020 | 0.008 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | below −2 |
| awgn | genie | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | below −2 |

**R1 holds on `moderate`**: the anchor crosses FER 0.10 at +2.05 dB@4k through the chain against
+0.19 on the genie and 0.0 declared. So its declared floor is about 2 dB optimistic for the
receiver the station runs. On `poor` the gap is 1.6 dB (+1.17 vs −0.39). **R1's `flutter` clause
fired, in the good direction**: rung 8 does reach FER ≤ 0.10 on 10 Hz flutter from +2.25 dB, but
it sits on a flat 0.06–0.09 floor from +4 to +26 that the genie (0.000 from +2) does not have.
That is a chain-only floor on fast fading, the same shape the gate fix removed on `moderate`; its
mechanism is not diagnosed here. On `good` the chain and genie agree to 0.1 dB.

The row that `fer_key` would point rung 8 at is therefore the chain row, and it is now measured on
all five channels.

## 2. The knee, per coherent rung

Interpolated FER = 0.10 crossing, chain C against genie (arm S = the shipped surface's own
campaign convention, bit-identical to `arq/fer_surface.py` where the grids overlap; B for rung 8).
256 blocks/cell. Gap = chain − genie, in dB.

| rung | moderate genie → chain (gap) | good genie → chain (gap) | awgn gap |
|---|---|---|---|
| 0 `16qam-r34` | 17.31 → 18.54 (+1.23) | 18.05 → 20.16 (**+2.11**) | +0.10 |
| 1 `16qam-r35` | 15.34 → 15.60 (+0.26) | 15.65 → 17.85 (**+2.20**) | +0.45 |
| 2 `16qam` | 12.28 → 12.13 (−0.15) | 11.84 → 12.68 (+0.84) | +0.08 |
| 3 `8psk` | 8.87 → 9.09 (+0.22) | 9.57 → 9.60 (+0.03) | +0.07 |
| 4 `qpsk` | 4.76 → 5.45 (+0.69) | 6.05 → 5.18 (−0.87) | +0.04 |
| 5 `safe-16qam` | 12.58 → 11.95 (−0.63) | 12.04 → 13.11 (+1.07) | +0.03 |
| 6 `safe-8psk` | 7.93 → 8.95 (+1.02) | 8.68 → 10.13 (+1.45) | 0.00 |
| 7 `safe-qpsk` | 4.74 → 5.24 (+0.50) | 5.37 → 5.62 (+0.25) | +0.01 |
| 8 `bpsk` | 0.19 → 2.05 (**+1.86**) | 1.94 → 2.04 (+0.10) | — |

FER at the knee, `moderate`, chain / genie: rung 8 0 dB 0.19/0.11, +2 0.10/0.05, +4 0.04/0.00;
rung 4 +4 0.17/0.13, +6 0.07/0.05; rung 0 +16 0.15/0.15, +18 0.12/0.07, +20 0.04/0.02; rung 6 +8
0.14/0.09. The full rows are in `results/repricing_knee.json`.

**K1 fires for most of the ladder.** On `moderate` six of nine rungs cross within 1 dB of their
genie row (the range is −0.63…+1.86 dB); only rung 8 (+1.86), rung 0 (+1.23) and rung 6 (+1.02)
exceed 1 dB. On `good` rungs 0/1 are ≈2.2 dB late and rung 6 1.45 dB; the rest are within 1.1 dB,
two of them early. On AWGN every gap is ≤ 0.45 dB. **The "chain crossings 2–6 dB above the genie
rows" statement in `acq_gate_validation_2026-09-28.md` does not reproduce** from interpolated
crossings on the same records. A first-grid-point comparison quantises at 2 dB, which is the
likely source. The real knee cost of the station's receiver is 0–2 dB, largest on the anchor.

**Is the knee per-frame or per-acquisition?** It matters, because protosim draws frames
independently. `run_chain_burst_structure.py`, 8-frame bursts, 48 bursts/point, `moderate`, the
shipped receiver:

| rung | SNR | per-frame FER | single-frame chain row | P(0/8) | P(8/8) | FER given frame 1 ok | 0/8 + 8/8 |
|---|---|---|---|---|---|---|---|
| 8 | −2 | 0.451 | 0.383 | 0.19 | 0.04 | 0.340 | 0.23 |
| 8 | 0 | 0.174 | 0.191 | 0.04 | 0.27 | 0.153 | 0.31 |
| 8 | +2 | 0.138 | 0.102 | 0.04 | 0.48 | 0.099 | 0.52 |
| 8 | +4 | 0.081 | 0.039 | 0.04 | 0.77 | 0.042 | 0.81 |
| 4 | −2 | 0.839 | 0.793 | 0.40 | 0.00 | 0.843 | 0.40 |
| 4 | 0 | 0.555 | 0.559 | 0.04 | 0.00 | 0.529 | 0.04 |
| 4 | +2 | 0.276 | 0.348 | 0.00 | 0.15 | 0.263 | 0.15 |
| 4 | +4 | 0.174 | 0.168 | 0.02 | 0.35 | 0.132 | 0.38 |

At the knee the loss is **per-frame**: histograms are binomial-like, the conditional FER is close
to the unconditional one, and the per-frame burst FER tracks the single-frame chain row to within
sampling error. So protosim's independent draw is the right model where repricing acts. That was
not true of the high-SNR plateau before the gate fix, where losses were per-acquisition.

## 3. The shape under each pricing

`RateController.select_stateless` as `AdaptiveLink` builds it (session rungs, goodput criterion),
Doppler 0.5 Hz (`moderate`) and 0.1 Hz (`good`). "FER (truth)" and "delivered"
(`info_bps × (1 − FER)`) are on the **chain** rows, the receiver the station runs. Above +14 and
below −4 dB every pricing selects the same rung (rung 0 above, the robust family below).

`moderate`

| SNR@4k | A rung | A FER | A deliv | B rung | B FER | B deliv | C rung | C FER | C deliv | D rung | D deliv |
|---|---|---|---|---|---|---|---|---|---|---|---|
| +12 | 0 | 0.44 | 2604 | 0 | 0.44 | 2604 | **2** | 0.11 | **2760** | 0 | 2604 |
| +10 | 2 | 0.20 | 2483 | 2 | 0.20 | 2483 | 2 | 0.20 | 2483 | 2 | 2483 |
| +8 | 3 | 0.14 | 2069 | 3 | 0.14 | 2069 | 3 | 0.14 | 2069 | 3 | 2069 |
| +6 | 4 | 0.07 | 1530 | 4 | 0.07 | 1530 | **3** | 0.27 | 1766 | 4 | 1530 |
| +4 | 4 | 0.17 | 1375 | 4 | 0.17 | 1375 | 4 | 0.17 | 1375 | 4 | 1375 |
| +2 | 8 | 0.10 | 601 | 8 | 0.10 | 601 | **4** | 0.35 | 1078 | **4** | 1078 |
| 0 | **20** | 0.00 | 198 | **8** | 0.19 | 541 | **4** | 0.56 | 730 | **4** | 730 |
| −2 | **20** | 0.03 | 192 | **8** | 0.38 | 413 | **8** | 0.38 | 413 | **8** | 413 |

`good`

| SNR@4k | A rung | A FER | A deliv | B rung | B FER | B deliv | C rung | C FER | C deliv | D rung | D deliv |
|---|---|---|---|---|---|---|---|---|---|---|---|
| +10 | 2 | 0.26 | 2290 | 2 | 0.26 | 2290 | **3** | 0.08 | 2220 | 2 | 2290 |
| +6 | 3 | 0.32 | 1643 | 3 | 0.32 | 1643 | **4** | 0.07 | 1543 | 3 | 1643 |
| +2 | 8 | 0.10 | 601 | 8 | 0.10 | 601 | **4** | 0.30 | 1149 | **4** | 1149 |
| 0 | **20** | 0.06 | 187 | **8** | 0.23 | 512 | **4** | 0.57 | 710 | **4** | 710 |
| −2 | **20** | 0.13 | 172 | **8** | 0.35 | 434 | **8** | 0.35 | 434 | **8** | 434 |

Three things this says:

* **The pricings differ almost entirely at +2…−2 dB, and that is the grid, not the receiver.** D
  (genie rows on the extended grid) selects exactly what C selects there. A cannot price rung 4 or
  rung 8 below +4 dB at all, so it falls to floor rules and then to rung 20 (198 bps) at 0 dB.
* **Where C and D differ is the receiver, and it is two or three rows**: +12 and +6 on `moderate`
  (C moves off a rung whose chain FER is higher than the genie promises), +10 and +6 on `good`.
* **The flattering-metric warning applies.** C picks rung 4 at 0 dB with a true FER of 0.56, and
  `delivered` credits it 730 bps against rung 20's 198. That column charges no retransmission
  airtime, so the session-level answer is protosim's, below.

## 4. protosim: the standing matrix plus the deep fades, paired

`default_scenarios() + deep_fade_scenarios()` (ten scenarios), 48 seeds, paired by seed. Arms
name Doppler (`D0` unknown, `Dm` 0.5 Hz with `surface_channel = moderate`, `Dg` 0.1 Hz with
`good`), world (`Wg` = the genie surface with rung 8 on the 0.5 dB cliff, what every WS-C verdict
was measured on; `Wc` = the chain rows) and the selector's pricing. Invariant violations: **0 in
every run of every arm** (24 960 runs).

**P0 holds.** `D0-Wc-C` against `D0-Wc-A` is IDENTICAL on all ten scenarios, every seed.

### Pricing contrasts, world = chain (goodput ratio of means, W/L paired by seed, sign-test p)

| scenario | `moderate` C/A | B/A | C/B | D/A (grid) | C/D (receiver) | `good` C/A | B/A |
|---|---|---|---|---|---|---|---|
| static+12 | **1.305** 27/7 (8e−4) | 1.000 | 1.305 | 1.000 | 1.305 | **1.254** 24/6 | 1.000 |
| static+4 | **1.042** 32/11 (.002) | 1.000 | 1.042 | 1.054 | 0.989 | **1.182** 38/7 | 1.009 |
| static+12-loss0.2 | 1.086 21/11 (.11) | 1.000 | 1.086 | 1.000 | 1.086 | **1.241** 23/9 | 1.000 |
| drift+10 at −6 dB/h | 1.060 13/14 | 1.000 | 1.060 | 1.000 | 1.060 | 1.039 | 1.000 |
| fade+6→0 @8s | **1.335** 34/13 (.003) | 1.456 24/20 | 0.917 | 1.465 | 0.911 | **2.000** 37/11 | 1.258 |
| h6-static0 (0 dB) | **2.263** 38/10 (1e−4) | **3.228** 40/5 | **0.701** 12/34 | 2.502 | 0.904 | **2.258** 37/11 | **3.368** |
| fade+6→−6 @10s | **0.959** 8/35 (<1e−4) | 0.999 0/8 | 0.960 | 0.999 | 0.960 | **1.182** 30/15 | 1.000 |
| fade+6→−13 @10s | **0.967** 5/43 (<1e−4) | 1.000 1/12 | 0.967 | 0.997 | 0.970 | 1.340 28/19 | 1.000 |
| fade+6→−18 @10s (compl.) | 39 → 42 | 39 → 46 | 46 → 42 | 39 → 45 | 45 → 42 | 43 → 47 | 43 → 43 |
| static−15-robust | identical | identical | identical | identical | identical | identical | identical |

Completions are 48/48 everywhere except the −18 dB fade. Mean key-downs move by ≤ 2.2 except
`static+12` (A 14.9 → C 10.2).

* **P1 does not fire.** Repricing moves seven of ten scenarios outside 0.95–1.05 on `moderate`
  and eight on `good`.
* **P2: the knee prediction holds** (`static+4` 1.04, `fade+6→0` 1.34, `h6-static0` 2.26 on
  `moderate`). **Its loss clause fires below its own threshold.** On the two shallow fades that
  descend through the knee into the robust family (−6 and −13 dB) C delivers 3–4% less than A,
  with losses outnumbering wins 35:8 and 43:5 (p < 1e−4). The ratio (0.959, 0.967) stays above the
  0.95 written threshold, so the falsifier did not fire as written, but the effect is real and
  consistent. It is the receiver half (C/D 0.960/0.970), not the grid half (D/A 0.999/0.997).
  Mechanism, a hypothesis: at +6 dB C prefers rung 3 at FER 0.27 over rung 4 at 0.07, and a
  higher-FER rung at fade onset leaves more unacknowledged frames to recover through the descent.
  On `good` the same arms go the other way (1.18, 1.34).
* **B is the whole of the anchor gain and nearly free.** Pricing rung 8 alone (B/A) lifts
  `h6-static0` 3.2× and `fade+6→0` 1.46× on `moderate`, and raises −18 dB completions 39 → 46.
  It costs a sub-1% trickle on the −6/−13 fades (0.999 / 1.000; losses 8 and 12 seeds, all tiny).
  It changes nothing above +4 dB.
* **C over B is mixed on `moderate`**: +31% at `static+12` and +4% at `static+4`, but 0.70× at
  `h6-static0` (C parks on rung 4 at FER 0.56 where B parks on rung 8 at 0.19) and 0.96–0.97 on
  the fades. **On `good`, C beats A on every scenario** that moves (1.04–2.26×).

### An unrelated finding the Doppler control exposed

*Superseded 2026-09-28 by `known_doppler_fade_2026-09-28.md`: on the −6/−13 dB fades this was protosim drawing a whole key-down at its start SNR (known/unknown 0.48/0.40 → 1.00/1.32 with per-frame timing); what survives is a selector over-reach at +12 dB (0.80, no fade) and a stale-report effect on the →0 dB fade.*

Holding the pricing at A and world at chain, **knowing the Doppler at all costs the fades half
their goodput**: `Dm-Wc-C` against `D0-Wc-A` reads 0.49× on `fade+6→−6`, 0.41× on `→−13` and
0.71× on `→0`, and the same happens under the shipped pricing and the genie world (`Dm-Wg-A`
against `D0-Wg-A`: 224 → 108 bps on `→−6`, 125 → 51 on `→−13`, 423 → 136 on `→0`). With a known
0.5 Hz Doppler the goodput criterion's Doppler-gate bypass admits the good-family rungs 3/4 at
+6 dB, and those sessions descend worse than ones that sat on 7/8. Every WS-C verdict so far was
measured at unknown Doppler, which the deployable leaves after its first coherent decode. This is
flagged, not diagnosed. It is a separate owner question from the repricing.

## 5. Do the WS-C verdicts change sign? (P3)

Each verdict is the paired shipped-against-knob delta, per arm, for every one of the twelve world
× Doppler × pricing arms. Knobs: `s2off` (S2 N = 0, which also disables short control and makes
the hold inert), `shortoff` (short control off: lean control pinned to the anchor while a fallback
is armed, the tree before the anchor-pin fix), `holdoff` (`fade_hold_s = 0`).

| verdict | direction under every arm | magnitude that moves with pricing |
|---|---|---|
| S2 on (N = 3 / extra = 4) | + on every deep fade (−6/−13: 0 → 48 completions; −18: 0 → 37–48) and on `fade+6→0` completions (+2…+29) | the **`h6-static0` premium** (−19% under A, at either Doppler) **falls to −0.4…−2% (n.s.) under B and −1.5…−7% under C/D**. It was the price of the anchor being unpriced. `static-15-robust` +13% at Doppler 0.5, −22% goodput at 0.1 Hz while +15 completions, identical across pricings. |
| short control (the anchor-pin fix) | + on −6/−13 (1.42–3.68×, all 12 arms); − on `fade+6→0` goodput (0.49–0.98, all 12 arms) | −18 dB: goodput 0.72–0.96× for ship in every arm; completions **−3 under `Dm-Wg-A`**, 0 under both unknown-Doppler arms and `Dm-Wc-A`, +2…+11 in the other arms |
| 900 s hold | + on −13 (+5…+15 completions) and −18 (0 → 37–48), 0 elsewhere | none |

**P3 holds with one qualification.** No verdict changes goodput sign under any pricing, and
S2 and the hold never change direction at all. The one completion reversal is short control at
−18 dB: shipped completes three fewer sessions than `shortoff` in the genie world at 0.5 Hz
(37 vs 40, sign test n.s.), and 0–11 more in every other arm. The pricing is not what flips
it; the world is. The owner's gates on S2, short control and the hold stand under every pricing
tried, and the S2 premium they accepted largely disappears once rung 8 is priced.

## Recommendation and the owner decision

**Recommendation: take B now, and do not take C yet.**

1. **Price rung 8 on its chain row** (B, the last `fer_key = None` rung). The row is measured on
   all five channels. It is +2.05 dB@4k through the chain on the declaration channel, so the
   declared 0.0 dB floor is ~2 dB optimistic for the shipped receiver and the floor rule
   has been pricing it as error-free from +1 dB. In protosim with a known Doppler it is the whole
   of the anchor gain: `h6-static0` 3.2×, `fade+6→0` 1.46×, −18 dB completions 39 → 46. It costs
   under 1% on two fades, touches nothing above +4 dB and flips no WS-C verdict. It also removes
   the S2 `h6-static0` premium the S2 gate accepted.
2. **Hold C** (the whole coherent family on the chain column). Against A it wins where the chain
   and genie rows disagree (`static+12` +31%, `good` everywhere), and most of its knee gain is the
   grid's extent, which B and D already capture. Against B on `moderate` it loses `h6-static0`
   (0.70×) and 3–4% on the shallow fades, significantly. The receiver half of C is a small,
   channel-dependent effect: now 0–2 dB at the knee, not 2–6.
3. **Open a separate question on known-Doppler fades.** Knowing the Doppler halves goodput on
   the fade arms under every pricing. That, not the pricing, is the larger lever this package
   found, and protosim's default `doppler = None` has hidden it from every WS-C verdict.

**The owner decision, spelled out:** whether to wire rung 8's pricing, as either

* (a) `fer_key` on rung 8 pointing at a chain-measured row added to the selector surface. This
  is a data change to the shipped surface and a new pattern: the first coherent row that is not
  genie-timed. Or
* (b) flipping `RateController.selector_surface`'s default to `"shipped+rung8"`, which is the
  same thing through the option this package built.

Either needs the `fer_surface` orphan and geometry guards to accept a chain row. Neither is done
here. **C stays an instrument** until its `moderate` fade losses are explained, and the known
Doppler question goes on the WS-C list.

## What this does not settle

* Every protosim number is `sim` on Watterson two-tap profiles with the 900 s hold, S2 and
  short control as shipped. The burst-shape check covers rungs 4/8 only.
* The selector option is the only code change. `arq/protosim.py` gained `Scenario.selector_surface`
  (a pricing option, applied after `build_stations`); nothing in its crawl-receive path,
  `arq/wallclock_sim.py`, `arq/turn.py`, `arq/streaming_rx.py` or `modem/acquisition.py` was
  touched. `arq/fer_surface_chain.py` joins the deployable's import closure (54 → 55), a data
  module only.
* Rung 8's `flutter` floor (0.06–0.09 through the chain, 0.000 on the genie) is undiagnosed.
