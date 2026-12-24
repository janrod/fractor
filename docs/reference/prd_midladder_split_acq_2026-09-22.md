# PRD — a mid-ladder rung on the crawl family's acquisition

**Status:** **GATE TAKEN 2026-09-22 — GO, and the family BUILT and MEASURED PASSES its
§4 kill gate** (§5 carries the record). Owner: gated 2026-09-22. Date: 2026-09-22.
Evidence class: `sim` / `passband-sim`, with one `real-HF` input that matters.
Result: `docs/bench_results/midladder_split_acq_2026-09-22.md`.

**What this decides.** Whether to build a mid-ladder rung that pairs **`modem.split_baud`'s
low-baud FSK acquisition preamble** with a **higher-rate payload** than the crawl family
carries, to serve −6…−11 dB@4k. It is a new waveform on the ladder, so it is a design gate.

---

## 1. Why this band, and why it is not a nice-to-have

**It is where the incumbent actually operates.** VARA's real-world delivered rate is
**180–600 bps** (`third-party-measured`, N1CLC — not spec). On VARA's own level curve that
is **levels 3 and 4, at −10.9 and −7.7 dB@4k**. The band where real Winlink traffic happens
is not the top of anybody's ladder.

**It is where our own first ionospheric contact landed.** 2026-09-21 measured **−9…−22 dB@4k
at every receiver**, 80 W into a single vertical. Only the crawl rungs closed.

**And it is what we serve with 15.4 bps.** Everything below 0 dB falls to rung 16. Measured
delivered rate in the band, `ccir_moderate`:

| SNR@4k | ours today | VARA (their curve) |
|---|---|---|
| −7.7 | 15.4 bps | 529 |
| −10.9 | 15.4 bps | 260 |

That is the gap, and no other workstream closes it. WS-H's pedestal work multiplies whatever
the PHY delivers; here the PHY delivers almost nothing.

## 2. Research — four results that converge, none of them speculative

**2.1 Three waveform families have failed here, each for a located reason.**

* **Coherent DS-spread BPSK** (`run_midladder_rungs.py`) — floors at **−1/−2/−4 dB** on
  `ccir_moderate` at 437/233/121 bps. On AWGN the same rungs return spreading's full
  theoretical gain; on a fading path they return 44%.
* **Differential DS-spread** (`differential_midladder_2026-09-22.md`) — built to remove the
  coherent channel estimate. Failed its kill gate by ~10 dB and **never beat the coherent
  family at equal rate**. The channel estimate was only ever worth ~2 dB.
* **Rung 8 flown below its declared floor** — measured 2026-09-22, reaches −6 dB at 78 bps,
  but at **FER 0.88**. Rejected on engineering grounds: both incumbents *reduce rate to hold
  reliability* (PACTOR-4 spreads ×16; VARA's level 1 is a **126× rate reduction**), neither
  raises error rate to hold rate. Our own crawl rung 16 runs at **FER 0.03**. A 0.63–0.88
  FER rung has no margin on a path that moves 5–7 dB/hour, starves the rate loop of
  feedback, and meets an ARQ close this project already knows is fragile.

**2.2 The wall is acquisition, and it has been hit from three directions.**

* `R=16` spreading is **measurably worse than `R=8`** through the chain (−3 dB against −4 dB)
  at half the rate and twice the airtime — so we cannot simply spread harder.
* The genie decomposition (`sync_loss_under_fading_2026-09-22.md`) found **8 dB recoverable
  and zero outage**, split CFO ~4 dB / timing ~2 / channel estimate ~2. Of that, `fine_cfo`
  recovers ~1.1 dB on a fading path, `ota_m` saturates at 64, and the CFO-wrap hypothesis
  was falsified (+0.0 dB from a genie wrap branch).
* The differential family's own author recommended this route after its family failed.

**2.3 The asset: the crawl family's acquisition is the only thing in this project proven on
a real ionospheric path.** `modem.split_baud` puts a long low-baud FSK preamble in front of a
payload at its own higher baud — *"a single-baud waveform cannot have both"*
(`prd_robust_mode.md` §2.1). It reaches **−17 dB detection**, and on 2026-09-21 it carried
**12 frames bit-exact to 8294 km**. Every other family here has been tuned against a
two-equal-tap Watterson model whose structure we now know **created** one of the defects we
found (`shipped_rung_genie_ladder_2026-09-22.md`).

**2.4 But the crawl payload is over-coded for depth.** Rung 16 is rate-1/3 K=9 convolutional
plus repetition at low baud: **15.4 bps at −11 dB = 4.2% of Shannon in its own 595 Hz.** The
acquisition reaches −17; the payload throws away an order of magnitude to get there.

**So the proposition is narrow and specific: keep the acquisition, lighten the payload.**

## 3. Solution, on paper

A rung family sharing `split_baud`'s acquisition front end with a payload carrying
substantially more than rung 16 — the natural candidates being a higher payload baud, a
lighter code than `k9_r13`, less repetition, or the coherent spread payload (R=4/8) behind
the FSK preamble instead of in front of a Schmidl–Cox one.

**Baseline copied:** PACTOR-4's robust levels and VARA's levels 1–8 both sit *between* the
fast family and the floor, designed to operate at low FER. **Improvement over it:** our
acquisition already reaches −17 dB, deeper than the payload needs, so the rung is
acquisition-rich rather than acquisition-limited — the opposite of the coherent family's
problem.

### 3.1 Cost side

* **A new waveform on the wire.** Both ends must agree; `rate_idx` is 5-bit and the rule is
  append-never-reorder, so new rungs go at 19+ — `ROBUST_CRAWL_RUNGS` is keyed by **absolute
  index** and an insertion before 16 renumbers the crawl family out from under it.
* **Airtime.** The crawl rungs run 14.6–45.8 s per frame against a 64 s mode-scoped cap. A
  faster payload shortens the frame, which helps — but `max_burst_frames=1` on this family is
  why the burst protocol is untestable on air, and a mid-ladder rung that keeps that
  restriction inherits the problem.
* **It does not help the top or the bottom.** This is one band.

### 3.2 Target, sized honestly

Matching VARA at −10.9 dB requires **58.8% of Shannon in 2648 Hz**. We achieve that
**nowhere** — the top of the ladder reaches 25% after the 2026-09-22 regeneration, and
PACTOR-4's one published point is 35.9%. **Full parity in this band is not a credible first
gate**, and VARA's figure rests on an SNR axis this project has established is synthetic
(`incumbent_curves.md`), so it may be softer than it looks.

What *is* credible, at −10 dB@4k in 2648 Hz (Shannon = 537 bps):

| target | rate | versus rung 16's 15.4 bps |
|---|---|---|
| 10% of Shannon | 54 bps | **3.5×** |
| 20% of Shannon | 107 bps | **7×** |
| 48% (VARA-class) | 258 bps | 17× — not a first gate |

## 4. Review, adversarially — the kill gate and the measurements

**Kill gate: ≥ 54 bps (10% of Shannon) at ≤ −10 dB@4k on `ccir_moderate`, at FER ≤ 0.10,
with own acquisition and ≥100 seeds.** Three clauses, each load-bearing:

* **FER ≤ 0.10** is the clause that stops this becoming the rung-8 hack. Rung 16 runs 0.03;
  anything above ~0.10 is trading reliability for rate, which is the thing §2.1 rejected.
* **Own acquisition, ≥100 seeds** is the standard `robust_crawl_floor_confirm.md` set, and
  the reason the floor family's −18…−26 dB figures are not real (they are genie-sync; the
  self-acquiring floor is ≈−17/−18).
* **≤ −10 dB** because −6…−8 is already partly served by rung 8 at poor FER and by the
  spread family above it; the band that has *nothing* is below −8.

**If it cannot clear 54 bps at FER ≤ 0.10, say so and stop.** Three families have already
died here; a fourth negative is worth more than a fourth hopeful rung.

**Other measurements that would prove it wrong:**

1. **Airtime.** A rung whose frame exceeds the 64 s crawl cap is not selectable, and the
   ladder audit showed no plausible cap admits the floor family. Price the frame first.
2. **Against rung 16 on delivered bits per key-down**, not on rate — rung 9 looked faster
   than crawl 16 on rate and lost on bits per key-down at an 11× longer key-down.
3. **Establish and close, not just DATA.** The deep CONNECT is ~63 s on the b25 waveform and
   `rx_rungs` has a known defect where the responder cannot hear an anchor DISCONNECT after
   two rate reports. A rung that delivers DATA and cannot close is not a rung.
4. **On a real path.** The acquisition is the one component with `real-HF` evidence; the
   payload would not have any. The 6 m field day or a KiwiSDR probe is the check.

## 5. The decision — TAKEN 2026-09-22, and the outcome

**Gate: GO**, taken by the owner on 2026-09-22, to build the family to the §4 kill gate.
Built and measured the same day. **Outcome: the kill gate PASSES.**

Full result and every table: `docs/bench_results/midladder_split_acq_2026-09-22.md`
(evidence class `passband-sim`; harness `scripts/run_midladder_split_acq.py`; raw rows
`results/midladder_split_acq_*.json`).

### 5.1 The winning configuration, against each clause of §4

| §4 clause | required | measured |
|---|---|---|
| rate | ≥ 54 bps | **56.68 bps** |
| floor | ≤ −10 dB@4k on `ccir_moderate` | **−10.0 dB@4k** |
| reliability | FER ≤ 0.10 | **0.070** |
| acquisition | own, never genie | **own; detection 1.000 at every swept SNR** |
| seeds at the winner | ≥ 100 | **128** |

The waveform: the split-baud **L192 `m=2` preamble, bit-identical to the shipped one**, in
front of a `k9_r13` (rate-1/3, K=9) payload at **`payload_m` = 8**, baud 57.143, R1,
`message_len` 972. Frame 25.51 s against the 64 s robust cap; **1943 Hz at −26 dB** (legal
in the USA, §97.307's 2800, and 705 Hz narrower than the coherent family's 2648);
**38.10 delivered bps per key-down, 5.80× rung 16's 6.57**.

### 5.2 What the build changed, and the one thing it had to add

§3's four knobs (`payload_baud`, `repeat`, `conv_code`, `message_len`) **cannot reach the
gate**, and the measurement says so cleanly: all six binary-payload candidates in the
54–100 bps window run FER 0.59–0.97 at −10 dB@4k, because the shipped 120 Hz tone spacing
caps an orthogonal binary payload at ≈120 Bd. What clears the gate is **M-ary orthogonal
signalling on the payload only** — `SplitBaudConfig.payload_m`, defaulting to `None` = the
preamble's `m`, so every shipped rung is bit-identical (asserted in
`modem/tests/test_split_baud.py`, both `fs` values, all three rungs).

Measured in a controlled arm — same code, same block, same 55.98 bps, airtime 15.22–15.24 s,
only the order varying — **m = 2 → m = 4 is worth 4 dB of floor (−4 → −8 dB@4k)** and
m = 4 → m = 8 roughly another dB. The mechanism is per-symbol energy for a square-law
detector, the same lever §2.1 found as "payload baud (processing gain)", spent on order
rather than on airtime.

**The acquisition was not touched.** No new acquisition, no new modulation, no new code:
`NoncoherentFSK` (M-ary since it was written), `ConvFloorLink`, `FSKAcquirer` and
`STANDARD_POLYS` are all consumed as they stand.

### 5.3 The two deliberate design decisions

* **`max_burst_frames` = 2**, measured rather than inherited. Two payload blocks behind one
  acquisition are free on a clean clock (mean FER 0.068 vs 0.083 single, 96 seeds at
  −10 dB@4k) and buy **+20% delivered bits per key-down** (38.1 → 45.6) at 42.7 s, still
  21 s inside the cap. N = 3 stops paying — position 3 alone runs 0.135. The binding
  constraint is **sample-clock drift, not the waveform**: there is no per-frame re-anchor,
  so at 50 ppm even N = 1 degrades (0.083 → 0.125) and N = 2's second frame runs 0.323.
  N ≥ 4 is gated on giving the split-baud receiver the per-frame re-anchor the coherent
  `OTALink.receive_burst` already has. This is the first robust-family rung for which a
  multi-frame burst is arguable at all.
* **Kiwi-flyable: yes.** One key-down of `lead | L192 preamble | 972-bit payload | tail`;
  acquisition, CFO, noise variance and decode all come from that single recording, with no
  return path. **Key-down 25.51 s** (42.66 s at N = 2), inside what the existing receive-only
  fan-out already records.

### 5.4 What is NOT decided here

`DEFAULT_LADDER` is untouched. **The ladder append is a separate owner gate**, and the
bench note carries the ready-to-paste `OperatingPoint` row plus the two things integration
must do that the paste cannot: append at **19**, never insert before 16
(`ROBUST_CRAWL_RUNGS` is keyed by absolute index and `rate_idx` is append-never-reorder),
and teach `modem.split_baud.rung_config` to read the code, the payload order and the message
length from the rung's spec (it pins `k9_r13` and `m=2` today). Until that gate,
`payload_m` is registered **parked** (`split_baud_mary_payload`) with a `PARKED:` banner in
`modem/split_baud.py`: built, measured, reached by nothing the station runs.

Still open, and unclaimed: establishment and close on this rung (§4 item 3), any channel
but `ccir_moderate`, a crawl FER-surface row, and **any `real-HF` evidence for the payload**
(§4 item 4 — the preamble has it; the payload has none). The original sequencing note stands
for those: the bench measures a real path's delay spread and Doppler, and every previous
attempt in this band was tuned against a Watterson model whose structure created one of the
defects we found.

## Sources

`docs/bench_results/sync_loss_under_fading_2026-09-22.md`,
`differential_midladder_2026-09-22.md`, `shipped_rung_genie_ladder_2026-09-22.md`,
`robust_crawl_floor_confirm.md`, `first_ionospheric_decode_2026-09-21.md`,
`docs/reference/prd_robust_mode.md` §2.1/§9-D, `incumbent_curves.md`,
`results/incumbent_reference.json` (VARA real-world 180–600 bps, `third-party-measured`).
