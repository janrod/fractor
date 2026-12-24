# Payload-bit pricing: is the controller choosing on bits a session never delivers? (backlog P2, review #6)

**Evidence class: `sim`** for every number here (protosim on the measured FER surfaces,
`ccir_moderate`; the crossover sweep on the shipped selector). Nothing was measured on a radio.
Harnesses: `scripts/run_payload_bit_pricing.py` (new), `scripts/run_ladder_profile.py --pricing`.
Code: `arq/airtime.py` (`PRICINGS`, `payload_bits`, `priced_bits`),
`RateController(pricing=)`, `AdaptiveLink(pricing=)`, `build_stations(pricing=)`,
`Scenario.pricing`. **Every default is `"block"`, today's behaviour, byte for byte**
(`arq/tests/test_payload_bit_pricing.py`). No default, ladder, wire or CLAUDE.md change.

## The question

The 2026-09-26 night review charged that the rate controller prices rungs on **block** bits
(`OperatingPoint.info_bps`, `block_bits`) while a session delivers **payload** bits — the block
less the 72-bit v4 header and 16-bit CRC, in whole bytes. `Frame.max_payload_bytes(96) = 1`
against 110 at k=972, so a k=96 crawl frame carries one payload byte. The review put rung 16
against rung 19 at 5.8× on block bits and 63× on payload, and concluded that (a) the controller
may choose the k=96 rungs far more readily than delivered goodput justifies and (b) the shape
table's crawl rows read ~12× high in % of Shannon.

## The arithmetic, from the code

`arq/frame.py`: `HEADER_BITS = 72`, `_CRC_BITS = 16`, `max_payload_bytes(k) = (k − 88) // 8`.
`TurnSession` chunks a message at exactly `max_payload_bytes(k)` per DATA frame
(`arq/turn.py:437`, `arq/session.py:90`), so the payload fraction below is what the link sends,
not an estimate. `payload bps = info_bps × 8·max_payload_bytes(k) / k`.

| rung(s) | k | header+CRC | payload/frame | payload fraction | block ÷ payload | info bps | payload bps |
|---|---|---|---|---|---|---|---|
| 0 | 1458 | 88 | 171 B | 0.938 | 1.066 | 4628.6 | 4342.9 |
| 1–8, 9–15 | 972 | 88 | 110 B | 0.905 | 1.105 | 3620.1 … 669.4 | 3277.5 … 606.0 |
| 19 / 20 / 21 | 972 | 88 | 110 B | 0.905 | 1.105 | 56.51 / 198.37 / 99.18 | 51.16 / 179.59 / 89.79 |
| **16** | **96** | 88 | **1 B** | **0.083** | **12.0** | 15.38 | **1.28** |
| **17** | **96** | 88 | **1 B** | **0.083** | **12.0** | 5.13 | **0.43** |
| **18** | **96** | 88 | **1 B** | **0.083** | **12.0** | 2.56 | **0.21** |

Per key-down (the quantity the crawl rungs are ranked on): rung 19 keys 972 bits in 25.56 s
(38.0 bps) against rung 16's 96 in 14.604 s (6.57 bps) — **5.79×** — and 880 payload bits
against 8 — **62.9×**. The review's two ratios reproduce. Rung 18's "2.56 bps at −20 dB, 4.5% of
capacity" (`RESULTS.md`, the PACTOR floor comparison) is **0.21 bps and 0.37%** on payload.

## Where block bits are priced, and what the option changes

| site | what it counts | payload option |
|---|---|---|
| `RateController.goodput_bps` → `CostModel.goodput_bps` / `keydown_goodput_bps` | numerator `k` (block) | numerator `priced_bits(k, pricing)`; airtime, FER and the 1.59× loss cost unchanged |
| `RateController._rank` fallback for a coherent point on an unknown channel | `info_bps` (block) | unchanged (all coherent blocks are 972/1458, ≤ 3.5% apart) |
| `arq/link.py` `_rung_for` → `_select_corrected` (the rung a report commands, both ends) | inherits the controller | inherits `pricing` |
| C1 S2's walk `_fade_rung_at`, the mirror, short control | floor order, unpriced | unchanged |
| protosim `goodput_bps` metric | **payload bytes over virtual time** — already honest | unchanged; only what the two controllers rank on moves |
| `run_ladder_profile.py` `delivered` and % of Shannon | `info_bps × (1 − FER)` (block) | `--pricing payload` scales the rate by the payload fraction and ranks on it |
| `run_ladder_audit.py`, `run_goodput_selection_campaign.py`, `run_baud_sweep.py`, `run_equalizer_geometry_sweep.py` | `CostModel.goodput_bps(…, k)` (block) | not touched — coherent-family research harnesses where the fraction is a uniform 0.905 |

## Falsifiers, written before the sweeps ran

* **F0 (reproduction gate).** The block/shipped arm must reproduce `prd_short_payload_frame.md`
  step 4 "as implemented", seeds 0–15: `fade+6-to--6@10s` 16/16 at 168 s keyed airtime,
  `fade+6-to--13@10s` 14/16 with 14 during the fade at 347 s, `fade+6-to--18@10s` 0/16 at
  389 s, `static-15-robust` 16/16, `fade+6-to-0@8s` 16/16 at 96 s, `h6-static0` 16/16.
* **F1 (no harm).** Payload pricing must not lose a completion on any arm (no discordant
  completion pair against it) and must add no invariant violation, on either surface.
* **F2 (the benefit, where both families close).** On the arms where a k=972 rung and a k=96
  rung both decode — predicted from the surface to be −14.5…−13.4 dB@4k, the band where the
  shipped selector hands rung 16 its window — payload pricing should choose the k=972 rung and
  deliver more payload bytes per keyed second.
* **F3 (inertness).** If no standing-matrix, deep-fade, duration-sweep or vanished-peer arm
  moves in completion, airtime or rung set on either surface, the charge is inert for the
  deployable in practice and this doc says so; the shape table still moves.

## Results

### F0 — the harness reproduces the known-good table

Block pricing, shipped surface, seeds 0–15: `fade+6-to--6@10s` **16/16, 168 s**;
`fade+6-to--13@10s` **14/16, 14 during, 347 s**; `fade+6-to--18@10s` **0/16, 389 s**;
`static-15-robust` **16/16**; `fade+6-to-0@8s` **16/16, 96 s**; `h6-static0` **16/16**.
Every number matches the PRD's table to the second.

### The shape table — every row rescales, no row changes rung

`python scripts/run_ladder_profile.py --markdown --pricing payload` against the shipped
`--pricing block`, `ccir_moderate`. The selected rung is **identical at all 26 grid points**
(pinned by `test_ladder_profile_default_is_block_and_payload_only_rescales_delivered`); the
rows below are the ones whose % of Shannon moves by more than the 972-block's 9.5%.

| SNR@4k | rung | block: delivered / % Shannon / vs P4 | **payload**: delivered / % Shannon / vs P4 |
|---|---|---|---|
| +16 | 0 | 3942 / 25.1% / 0.70× | 3698 / **23.5%** / 0.66× |
| +10 | 2 | 2567 / 24.2% / 0.67× | 2324 / 21.9% / 0.61× |
| +4 | 4 | 1434 / 23.9% / 0.67× | 1298 / 21.7% / 0.60× |
| +2 | 8 | 669* / 14.3% / 0.40× | 606* / 13.0% / 0.36× |
| 0 | 20 | 198 / 6.8% / 0.19× | 180 / 6.2% / 0.17× |
| −11 | 19 | 52 / 12.8% / 0.36× | 47 / 11.6% / 0.32× |
| **−15** | **17** | 5 / 3.1% / 0.09× | **0.43 / 0.3% / 0.01×** |
| **−17** | **17** | 5 / 4.4% / 0.12× | **0.40 / 0.4% / 0.01×** |
| **−20** | **18** | 2 / 4.4% / 0.12× | **0.20 / 0.4% / 0.01×** |
| **−22** | **18** | 1 / 2.8% / 0.08× | **0.08 / 0.2% / 0.01×** |

The coherent band drops from 21–25% of Shannon to **19–23%** (the best row 25.1 → 23.5), so the
"3–6 points short of the 30% bar" in CLAUDE.md is **6.5–8 points** on delivered bits. The
crawl rows drop **12×**, exactly the review's figure: 3.1–4.4% becomes 0.2–0.4%. On the G1
verdict nothing flips — those rows failed by 7–10× on block bits and fail by 75–150× on
payload — but the like-for-like column against PACTOR-4's *net* 5512 bps is the payload one,
and the shipped table is not it.

### Where the selector itself disagrees — a 0.1 dB sweep of the deployable's controller

`RateController(ladder=session rungs, criterion="goodput", pricing=…)`, −26…+26 dB@4k at 0.1 dB.

* **`ccir_moderate`: 14 of 521 points differ.** −14.5…−13.4 dB: block picks rung 17 (FER
  0.000, −14.5…−14.2) or rung 16 (FER 0.18–0.33, −14.1…−13.4); payload picks **rung 19 at
  FER 0.82–0.985**. +11.4/+11.5 dB: block picks rung 2 (FER 0.13), payload rung 0 (FER 0.43) —
  a 0.2 dB shift of the rung 0/2 boundary from rung 0's 1458-bit block being 93.8% payload
  against 90.5%. Nothing else moves.
* **`good`: 24 of 521 differ**, the same two shapes: −18.0 and −16.7…−15.0 dB (rung 17/18 →
  rung 19 at FER 0.88–0.99), and +12.0…+12.4 (rung 2 → rung 0).
* **Rung 16's window closes.** Under block pricing rung 16 owns −14.1…−13.4 on `moderate`
  (`test_rung_16_still_owns_a_window_after_rung_19_was_priced`); under payload pricing it owns
  **nothing** at any SNR on either channel. Rung 19 swallows it — the exact outcome that test
  was written to flag, and the one it warns against taking on a sim goodput number, since
  rung 16 is the only crawl rung with real-path decodes (156/590 frames, 67/235 blocks across the corpus, per `corpus_redecode_per_frame_2026-09-27.md`, the 9212 km
  record). Pinned in `test_payload_pricing_moves_only_two_bands_on_moderate_and_closes_rung_16s_window`.

So the charge's mechanism is real and narrow: payload pricing reaches for rung 19 where its
frames mostly fail, because a numerator 12× larger outweighs a delivery fraction of 2–18%. The
controller's own price says that is right — 0.76 payload bps on rung 19 at −14 dB against rung
16's 0.15 — and the price has no term for what a session does with a rung that is silent 93% of
the time. That is what protosim measures next.

### F1 / F3 — the standing matrix, deep fades, duration sweep and vanished peer: inert

`scripts/run_payload_bit_pricing.py --seeds 16`: 15 protosim scenarios × {shipped, chain} ×
{block, payload}, paired draw-for-draw, seeds 0–15. Every arm completes the same seeds under
both pricings; **0 discordant completion pairs, 0 invariant violations introduced**, and the
keyed airtime, key-down count and rung set are **identical on 16/16 seeds** in every arm on
both surfaces except two:

| scenario | surface | block | payload | paired |
|---|---|---|---|---|
| `static-15-robust` | shipped = chain | 16/16, 2632 s, 95.6 kd, rungs 8/17/18/19 | 16/16, 2668 s, 96.5 kd | identical 10/16; payload dearer on 6, cheaper on 0 |
| `fade+6-to--13@10s` | shipped | 14/16, 14 during, 347 s | 14/16, 14 during, 348 s | identical 15/16 (one seed +21 s) |
| `fade+6-to--13@10s` | chain | 9/16, 7 during, 471 s | 9/16, 7 during, 474 s | identical 15/16 |
| `fade+6-to--13@10s-vanish@300s` | shipped / chain | 10/16 / 3/16 | 10/16 / 3/16 | identical 15/16 and 14/16 |
| every other arm (12) | both | — | — | **identical 16/16** |

The chain-surface rows carry the honest-pricing deltas already published (`static+12` at 46 s
against 17 s of airtime, `fade+6-to--13` 9/16 against 14/16) and payload pricing moves none of
them: the chain changes the coherent rows, and every coherent session rung bar rung 0 carries
the same 972-bit block, so the two pricings rank the coherent band identically. **F3 fires:
for the sessions the matrix asks about, the charge is inert.** The crawl-family band it acts in
is not one the standing matrix visits — the fades settle at −6, −13 and −18 dB, and at −13
both pricings already pick rung 19 (block 4.18 against rung 16's 1.85 bps); at −15 and −18
rung 19 is measured dead (FER 1.0) and the k=96 rungs rank among themselves.

### F2 — where both families close: a lottery with a positive mean and a negative median

Three instrument arms in the band the sweep names, kept out of the standing matrix:
`static-14-robust` and `static-13.5-robust` (`static-15-robust`'s shape: 60 B, robust control,
2 h horizon) and `fade+6-to--14@10s`. 64 paired seeds on the static arms (0–63); the fade at 16.

| arm | n | completion | keyed airtime, mean | paired: payload cheaper / dearer / identical | sign p | bytes per keyed s (pooled) |
|---|---|---|---|---|---|---|
| `static-13.5-robust` | 64 | 64/64 both | 2281 → **2028 s** (−254 s) | **8 / 23** / 33 | 0.011 (against) | 0.0263 → 0.0296, **1.13×** |
| `static-14-robust` | 64 | 64/64 both | 2486 → **2378 s** (−108 s) | **4 / 28** / 32 | < 0.001 (against) | 0.0241 → 0.0252, **1.05×** |
| `static-15-robust` | 64 | 64/64 both | 2632 → 2680 s (+48 s) | 1 / 24 / 39 | < 0.001 (against) | 0.0228 → 0.0224, **0.98×** |
| `fade+6-to--14@10s` | 16 | 4/16 both, 2 during | 437 → 437 s | 0 / 0 / 16 | — | identical |

Per seed the picture is bimodal, and the same seeds win at both message lengths. The initiator
keys rung 19 **either never or exactly twice** in a session, under both pricings: block pricing
reaches it on the seeds whose noisy report lands above −13.4 dB (19/64 at −14, 30/64 at −13.5,
5/64 at −15), payload pricing on nearly all of them (51, 61 and 30 of 64), so the paired
difference is the seeds only payload tried — and both arms cash the same jackpot when they do
try (block's −13.5 mean of 2281 s is itself below the no-attempt 2608 s).

* A losing seed at −14 dB: **2608 → 2684 s, 95 → 97 key-downs**. The initiator keys rung 19
  twice (FER 0.93), both fail, the silence back-off steps the report below −14.5 where rung 19
  is measured dead, and the session runs the rest of the message on rung 17 exactly as block
  pricing did. Cost: +76 s and two key-downs.
* A winning seed at −14 dB: **2608 → 353 s, 95 → 11 key-downs**. One of the two rung-19 frames
  lands and carries **110 bytes** — the whole 60 B message — where rung 17 carries one byte
  per 27 s frame.
* At −15 dB rung 19 is FER 1.0 on the surface, but the ±1 dB report noise admits it on 24 of 64
  seeds, each costing +76 s for nothing. **That is F1's boundary: no completion is lost, but a
  pricing that is honest about the bits buys frames the surface says cannot decode.**

**The same at 600 B** (`static-14-robust-600B`, `static-13.5-robust-600B`, 16 seeds): the
initiator still keys rung 19 exactly twice per session, the same seeds win (a 110 B frame
saves ~110 one-byte frames, 15 936 → 9887 s), and the pooled rate is **1.02× at −14, 1.11× at
−13.5**. The benefit does not scale with the message: rung 19 gets one shot and the silence
back-off (`observe_silence`, 0.5 dB per silent window, leaking at 0.004/frame) then locks it out
for the rest of the session. **F2 holds in the mean and fails per seed**, and the mean is made by
granularity — a k=972 frame carries 110× a k=96 frame's payload — not by the rung being the
better sustained choice at FER 0.86–0.93.

A finding beside the question: `fade+6-to--14@10s` hangs 2 of 16 seeds on `liveness` (seeds 0
and 7) **under both pricings** on the shipped surface (clean on `chain`). That is the shipped
tree on a fade to a depth no standing arm settles at, not something this option caused;
recorded, not diagnosed.

## What this means

1. **The review's arithmetic is right and its reporting charge stands.** The crawl rows' % of
   Shannon read 12× high against what a session delivers, the coherent band reads 1.07–1.10×
   high, and "rung 18 at 4.5% of capacity" is 0.37% on payload. The like-for-like column against
   an incumbent's *net* figure is the payload one and the shape table should say which it prints.
2. **Its selection charge is true in a 1.1 dB band and inert everywhere else.** On the standing
   matrix, the deep fades, the duration sweep and the vanished peer, on both surfaces, payload
   pricing changes no completion, no airtime and no rung on 16/16 seeds bar two arms that move
   by a key-down. Where it does act (−14.5…−13.4 dB on `moderate`, −16.7…−15.0 on `good`) it
   is not "the controller chooses k=96 too readily" — it is the reverse: the honest numerator
   sends the controller to rung 19 at FER 0.82–0.985, which pays off on 6–12% of seeds through
   frame granularity and costs two key-downs on the rest.
3. **The price is right and the session is not priced.** `goodput_bps` counts bits per second
   of airtime and has no term for the give-up budget, the silence back-off or latency. A rung at
   FER 0.93 can be the better bits-per-second choice and still be one the session tries twice
   and abandons. Payload pricing exposes that gap; it does not create it (C1's descent-budget
   finding is the same gap from the other side).
4. **The real lever is the block, not the price.** 88 of a k=96 block's bits are header and
   CRC. No pricing rule changes that; the backlog's "lean k=96 header + short-block depth rung"
   (wire v5, gated) does, and P9's block-size finding points the same way. Both pricings agree
   that 16/17/18 are dominated wherever a k=972 rung decodes at all; they disagree only on how
   far into rung 19's failure tail to chase it.

## Recommendation for the owner gate

**Do not flip the selector's default to `"payload"`.** It buys nothing on any standing arm, it
closes rung 16's only window on a `sim` goodput number (the outcome
`test_rung_16_still_owns_a_window_after_rung_19_was_priced` exists to refuse), and where it acts
it trades a per-seed loss for a mean gain the session's own back-off caps at one attempt. Keep
the option built and default-off; it is the instrument for the next two decisions.

**Do take the reporting half.** Print the shape table with `--pricing payload` beside the shipped
one wherever % of Shannon is quoted against an incumbent's delivered figure, and restate the
rung-18-vs-PACTOR line in `RESULTS.md` on payload bits (0.21 bps, 0.37%). That is a doc
decision, not a selector one, and CLAUDE.md's "3–6 points short" becomes "6.5–8".

**What would change the selector recommendation**, and is measurable with no radio: a price with
a session term — expected bytes per *session second* under the give-up budget and back-off — on
which rung 19 at FER 0.93 would price below rung 17 with or without the header discount. That is
C1's coupled-parameter question wearing this row's numbers, and it belongs with the anchor-pin
and hold gates rather than here.
