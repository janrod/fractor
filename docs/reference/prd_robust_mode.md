# PRD — WS4: the robust-mode family (control + crawl) — the envelope

**Status:** Design (no code), **build-ready**. **Escalation RESOLVED 2026-08-30 (parity probe,
option A) + WS4.5 review passed (NEEDS-A-PIN-FIRST → pin DONE).** The 2026-08-29 review escalated
the control half; the parity probe (`results/parity_probe.json`, 40 seeds, ccir_moderate,
own-acq, passband-sim) settled it — split-baud L192 solves acquisition (det 1.00 to −17 dB), and
a **rate-1/3 low-baud payload (`k9_r13`, K=9) + repetition** reaches error-free crawl DATA to
**−17 dB @ ≤30 s** and **−20 dB @ ≤60 s** on moderate (the −11 pin was payload-limited). The
WS4.5 design review (§10.2) then returned **NEEDS-A-PIN-FIRST**, requiring the control-frame
depth be measured before build — now **DONE** (`results/control_frame_depth.json`): lean control
clears −17, the full k144 CONNECT clears −17/−20 only on the b25 waveform, so deep establishment
routes the CONNECT through rung-18 (§9-C option 1; `MAX_ROBUST_FRAME_AIRTIME_S = 64` for the
~63 s deep CONNECT). Review R2–R5 applied. The waveform family is the measured **split-baud +
k9_r13 rate-1/3 crawl** (not the review's assumed C2/C3/C4). Owner pre-authorized the WS4
*direction* 2026-08-29; the ladder append is owner-adjacent (§9-A) but carries **no wire break
beyond frame v4**. Gate record + both verbatim verdicts: §10. **[build-ready, L]**
(`todo_from_review_2026-08-29.md` WS4.3; parity probe git `1613e58`; control-frame pin
`results/control_frame_depth.json`.)

**Reads from / supersedes-in-part:** the **parity probe**
(`results/parity_probe.json` + `_refine`/`_deep`, git `1613e58` — the measured design this
PRD is now built around) **supersedes** the −11 pin (`results/robust_settling_grid.json`) and
the review's C2/C3/C4 waveform choice; [`par_scorecard.md`](par_scorecard.md) dim-4/4b (the
parity + PHY-floor framing); [`research_robust_mode.md`](research_robust_mode.md) (the 4.1 memo
— the split-baud idea, the `turbo_robust_acq.py` find); `results/robust_campaign_smoke.json` +
the 4.2 commit `feat(ws4)` (the smoke campaign that first sized the family);
[`prd_frame_v4.md`](prd_frame_v4.md) (the ratified wire format; capability bit3 =
`robust_control` is **already reserved** for this PRD); [`prd_turn_protocol.md`](prd_turn_protocol.md)
M3b/M4/M8 (why the cheap ACK failed; the Chase freshness conflict);
[`docs/RESULTS.md`](../RESULTS.md) (floor-mode figures).

**One-line:** Add one non-coherent, self-acquiring waveform family — a **split-baud L192
preamble in front of a `k9_r13` rate-1/3 low-baud payload** — to the stack and give it three
jobs: carry all control frames (so control becomes the *most* robust thing on the wire,
un-inverting us vs every incumbent), carry recovery telemetry, and crawl ≈8–15 info-bps DATA
down to −20 dB@4k where the coherent ladder tears down — by **appending** crawl rungs to
`DEFAULT_LADDER` under a relaxed robust airtime cap, with **zero new wire break beyond frame
v4**.

**Stance (`CLAUDE.md` — name the baseline, name the improvement):** the baseline is
**VARA's FSK-split control** (its 842 ms dual-FSK ACK, 20.7 symbols/bit, its own
non-coherent waveform — not a shortened data frame) crossed with **Mercury's "signalling
survives when payload cannot"** invariant (control always rides the most robust mode), plus
**PACTOR level-1's deep robust gear** (the incumbent floor we are getting on par with, −17.5/−20
establish/hold). The specific improvement is two-part: (1) our robust waveform carries **its
own deep split-baud FSK acquisition** (`fsk_acquisition.FSKAcquirer` / `turbo_robust_acq`, a
lower-baud L192 preamble measured to det 1.00 at −17 dB, acquisition floor ≈−20/−21), which
sidesteps the M3b Schmidl-Cox short-frame *timing plateau* that killed our first cheap-ACK
attempt; and (2) behind that preamble, a **rate-1/3 processing-gain crawl** (`k9_r13`, K=9 —
256-state Viterbi, ~64× cheaper to decode than the K=15 rate-1/2 code, which the probe found
was the *weakest* deep candidate) reaching −17/−20 dB usable depth. VARA and PACTOR each dodge
the acquisition plateau a different way (PACTOR by a fixed synchronous cycle we deliberately do
not have; VARA by massive redundancy on a short slot); our own split-baud preamble is a third
route that fits our burst-adaptive, acquisition-timed protocol. **What we do not claim:** this
is **depth/sensitivity parity** (decode where they decode), *not* goodput-at-depth parity —
PACTOR hits −17.5 dB at a 1.25 s cycle; our −17 dB point is a ~27 s crawl frame. That is the
incumbents' *deepest-gear* class (usable-but-slow), and the airtime is the price (≈3–5 s per
extra dB).

---

## 1. The two gaps this closes, each with the failure it causes today

Both are Tier-1 findings from `adversarial_review_2026-08-29.md`; the concrete on-air failure
is stated in the same breath, per `CLAUDE.md`.

### 1.1 Control robustness is inverted vs every incumbent

Every incumbent makes control *more* robust than data — VARA's FSK ACKs, PACTOR's level-1
CS, Mercury's "signalling survives when payload cannot." Fractor's CONNECT/ACK/teardown ride
the **same coherent rung as data** (they are ordinary frames on the AdaptiveLink), so their
floor **equals** the data floor. The built compact-control frame (`arq/control_frame.py`,
`modem/control_link.py`) needs ~+10 dB *more* SNR than a data block, so it is correctly
unwired (M3b). **Failure today:** on a marginal path, link establishment is the *weakest*
link — the CONNECT/CONNECT_ACK handshake fails before any data is even attempted, and that
was the measured collision edge in the 2026-08-28 field contact. We cannot re-establish on a
path we could still crawl data across.

### 1.2 The −5…−20 dB@4k envelope hole

Between the deepest live coherent rung (≈−5 dB@4k single-look; ≈−6 with Chase ×2, *and see
§6 for the caveat that even that is not on the crawl path*) and the coherent
`MAX_FRAME_AIRTIME_S = 15.0 s` cutoff (`arq/phy.py:47`), there is **no keyable rung**. The
floor rungs 9–15 exist in the PHY and reach −20/−30 dB (`RESULTS.md`) but their frames run
54–5184 s at baud 12 — excluded by the 15 s cap. **Failure today:** a marginal night NVIS
path that dips through this band tears the session down (`comparison.md:80-85` states the
"one protocol spans −26 dB to 5554 bps" claim without the deployable caveat `RESULTS.md`
carries); PACTOR-4 downshifts and holds to ~−17.5/−20, VARA gears to ~−15/−20. **This is the
competitive verdict against us** — and the one the parity probe now answers: the split-baud +
k9_r13 crawl family reaches **error-free DATA to −17 dB @ ≤30 s (= P4 establish −17.5) and
−20 dB @ ≤60 s (= P4 hold / VARA deep gear)** on `ccir_moderate` (`results/parity_probe.json`,
40 seeds, own-acq, passband-sim). Depth-parity, not goodput-at-depth (§2).

One mechanism closes both: a non-coherent, self-acquiring, high-redundancy waveform (the
split-baud L192 preamble + a rate-1/3 low-baud payload), shorter than the baud-12 floor rungs,
that (a) all control frames ride and (b) supplies 3 crawl DATA rungs appended to the ladder
under a relaxed airtime cap.

---

## 2. The waveform — decision and evidence

### 2.1 What the parity probe measured (the decision inputs, superseding the smoke and the pin)

The 4.2 smoke (216 points, 12 seeds) and the −11 settling pin
(`results/robust_settling_grid.json`, 60 seeds) established two facts and left a wrong
conclusion. The **facts**: (a) the **split-baud L192 preamble solves acquisition** — det 1.00
to −17 dB on `ccir_moderate`, floors ≈−20/−21, against C4's collapsing detect; (b) the
single-baud dual-FSK control (C4) reaches **no error-free point on moderate**. The **wrong
conclusion** the pin drew was that the *payload* floors at −11 dB — so the −17 target was
unreachable and the design escalated. That conclusion was **payload-limited, not fundamental**:
the pin only ever tried the `k13_r12` rate-1/2 code at baud 100.

The **parity probe** (`results/parity_probe.json` + `_refine` + `_deep`, **40 seeds/point**,
`ccir_moderate`, **own-acquisition** never genie, `passband-sim`, **fs = 2000 Hz** (`meta.fs`),
git `1613e58`) swept the two depth levers the pin left untested and broke the −11 floor by up to
9 dB. Every number below carries its operating point and evidence class `passband-sim` (40
seeds — decision-grade; the ≥100-seed confirmation is §7). **Provenance caveat (review R4):** the
probe ran at fs=2000, while the deployed floor rungs use fs=4000 and the SSB chain fs=8000; the
FSK floor's SNR@4k is normalized to be fs-invariant (`noise_var_for_snr4k`, docs claim fs- and
spacing-invariant), so this is likely benign — but Stage-a's re-run must **confirm the floors at
the production fs**, not assume the invariance (§9 Stage-a).

The load-bearing findings, from `parity_probe.json`'s consolidated frontier:

| Lever | What moved the floor | Evidence |
|---|---|---|
| **Code rate (not constraint length)** | `k9_r13` (**rate-1/3**, K=9, dfree 18) and `k7_r14` (rate-1/4, dfree 20) beat the pin's `k13_r12` (rate-1/2). **K=15 rate-1/2 (`k15_r12`) was the *weakest* deep candidate.** Rate, not register length, moves the floor — and `k9_r13`'s 256-state (2⁸) Viterbi is **~64× cheaper to decode than K=15's 16384-state (2¹⁴)**. `k9_r13` is the winner. | frontier `depth_airtime_tradeoff_sorted_by_depth` |
| **Payload baud (processing gain)** | baud 100 → 50 → 25 buys ≈3 dB of integration gain per halving, at 2×/4× the payload airtime. | frontier brackets |
| **Repetition (time diversity)** | R-fold repeat over independent fades on moderate; R1 → R3 is what takes `k9_r13` from −11 to −17/−20. | frontier |

The measured depth-vs-airtime frontier on `ccir_moderate` (FER ≤ 0.1, own-acq, L192 preamble
except where noted), from `frontier_by_airtime_bracket` and the winning candidates:

| Deepest error-free @4k | winning candidate | code / baud / R | total airtime | preamble | info bps |
|---|---|---|---|---|---|
| **−11 dB** | `PAR-k9_r13-b50-R1` | k9_r13 / 50 / R1 | **14.6 s** (L192); **10.6 s** with the L96 preamble (`SHORT-k9r13-b50-R1-L96`, det≥0.93 to −17, but its −11 DATA floor is **FER 0.1 = boundary** — R5) | 8.06 / 4.03 s | 15.4 |
| **−17 dB** (= P4 establish −17.5) | `REF-k9r13-b50-R3` | k9_r13 / 50 / R3 | **27.1 s** | 8.06 s | ~5.9 |
| **−20 dB** (= P4 hold / VARA deep) | `DEEP-k9r13-b25-R3` | k9_r13 / 25 / R3 | **45.8 s** | 8.06 s | ~2.6 |

Reference points on the same frontier that bound the choice: `k9_r13` b50 R2 → −15 dB @ 20.8 s;
b25 R2 → −18/−19 dB @ 33.3 s; the `k7_r14` rate-1/4 family is competitive but airtime-heavier at
equal depth (b50 R4 → −18 @ 41.0 s), and `k15_r12` never beats `k9_r13` at any airtime (−13 dB @
17.2 s best). The cost curve is **≈3–5 s of airtime per extra dB of depth** (−11 @ ~11 s →
−17 @ 27 s → −20 @ 46 s).

Two structural facts the probe establishes:

1. **The depth lever is *rate*, and rate is cheap in state count.** The pin assumed a deeper
   floor needed a longer register (K=15); the probe shows the opposite — a *lower-rate* short
   register (`k9_r13`, rate-1/3, K=9) reaches deeper *and* decodes 64× cheaper. This is the
   `CLAUDE.md` "copy the answer, don't copy the shape of their search" lens: rate·dfree is what
   moves the Eb/N0 floor (`conv_floor_link.py` docstring), and K=15 spends its budget on states
   the channel does not reward.
2. **Acquisition and payload are now decoupled, and both reach depth.** The L192 preamble holds
   detection to −17 (floor ≈−20/−21); the k9_r13 payload holds decode to −17/−20. The
   split-baud is no longer a "concept" or a broken instrument — its RX is repaired in the
   campaign harness (`SplitBaudOTALink`, `acq_timing_grid_drift_samples: 0` for all candidates,
   `parity_probe.json` `c5_rx_repair`), and it is the shipped design's spine. The 4.2 smoke's
   C5 det=0.0 was the timing-grid-drift defect, since fixed (`_drift_free_pre_baud`).

### 2.2 The decision

**Chosen family: the split-baud L192 FSK preamble in front of a `k9_r13` rate-1/3 low-baud
payload, parameterized along the frontier — three crawl rungs at increasing depth/airtime,
and the same waveform (short payload) as the control carrier.** This replaces the review's
assumed single-baud C2/C3/C4 (8-FSK / dual-FSK) entirely; those were the pre-probe hypothesis
and are superseded.

Concretely, the shipped robust family (the ladder spec is §4):

| Rung / duty | preamble | payload code | baud | R | measured error-free floor (moderate, own-acq) | airtime | maps to |
|---|---|---|---|---|---|---|---|
| **16 — crawl-establish** | split-baud L192 | k9_r13 (rate-1/3) | 50 | 1 | **−11 dB** | **14.6 s** (10.6 s @ L96) | Duty A/B open + Duty C fast |
| **17 — crawl-deep** | split-baud L192 | k9_r13 (rate-1/3) | 50 | 3 | **−17 dB** (= P4 establish) | **27.1 s** | Duty C + establish-at-depth |
| **18 — crawl-hold** | split-baud L192 | k9_r13 (rate-1/3) | 25 | 3 | **−20 dB** (= P4 hold) | **45.8 s** | Duty C deep + hold |

Why this design:

- **It ships what measured, and the measurement is now decisive.** The −17/−20 floors are
  40-seed own-acquisition FER points on `ccir_moderate`, the channel WS7 grades establishment
  on — not an awgn-only or genie figure. `CLAUDE.md`: "a plausible-but-wrong result is the worst
  outcome"; the probe's numbers are the good-instrument answer the pin's det=0.0 predecessor was
  not.
- **One code, one preamble across the family.** All three rungs run the *same* `k9_r13` payload
  code behind the *same* split-baud L192 preamble; only baud (50/25) and repetition (R1/R3)
  change. That is one modem waveform with two knobs, not three distinct PHYs — the consolidation
  rule (`CLAUDE.md`): a rate_idx goes in, a link comes out.
- **The control carrier is the same waveform with a short payload.** Because the depth comes from
  the preamble + rate-1/3 code (not from a long block), a *short* control frame on the k9_r13 /
  split-baud waveform should reach similar or deeper depth than the crawl DATA — but the probe
  measured crawl DATA, not a control frame, so control-frame decode depth at −17/−20 is a
  **build-stage measurement, not an assumed number** (§7.3, §2.4).

**Baseline copied:** VARA FSK-split control (own non-coherent waveform, huge redundancy) +
Mercury control-most-robust invariant + PACTOR level-1's deep robust gear (the −17.5/−20 floor
we get on par with). **Improvement made:** (1) own deep *split-baud* FSK acquisition (L192
preamble, det 1.00 to −17, floor ≈−20/−21) sidesteps the M3b Schmidl-Cox short-frame plateau;
(2) a rate-1/3 processing-gain crawl (`k9_r13`, 64× cheaper than K=15) reaches −17/−20 usable
depth. The asset the incumbents lacked is the cheap evaluator that found rate-1/3 beats K=15 —
they searched without one.

### 2.3 The honesty line — depth parity, not goodput parity

The parity claimed is **depth/sensitivity parity: decode where PACTOR-4/VARA decode**, on
`ccir_moderate`. It is **not goodput-at-depth parity.** PACTOR-4 hits −17.5 dB at a **1.25 s**
synchronous cycle; our −17 dB point is a **27 s** crawl frame. Ours is the incumbents'
*deepest-gear* class — usable-but-slow — and the airtime (≈3–5 s per dB) is the price. The
acquisition floor is ≈−20/−21 dB (the L192 preamble); going deeper needs a *deeper* preamble,
not a deeper payload code, and is out of scope here. State it every time: **depth-parity, crawl
airtime the cost, acquisition floor −20/−21.**

### 2.4 What is rejected / deferred, and why

- **The review's C2/C3/C4 (8-FSK/50, conv-k240/100, dual-FSK-k61)** — superseded by the probe.
  C4 never reached an error-free point on moderate (the escalation cause); C2/C3 closed the hole
  only to −10 dB. The `k9_r13` rate-1/3 family reaches −20. They were the right *direction* (low
  baud + own acquisition) at the wrong *code*.
- **`k15_r12` (K=15 rate-1/2, the "deep conv" ConvFloorLink was built for)** — rejected: the
  probe's **weakest** deep candidate (−13 dB best) and 64× costlier to decode than the winner.
  Constraint length is not the lever; rate is.
- **A single-baud (no split) preamble** — rejected: the smoke's airtime/acquisition triangle
  stands. The split-baud is what lets the preamble go deep (L192 @ low baud) while the payload
  stays airtime-sane.
- **The control frame's decode depth as an *assumed* number** — deferred to a build-stage
  measurement (§7.3): the probe measured crawl DATA; the short control frame is expected to
  reach similar/deeper depth on the same waveform but is **not yet pinned**.
- **A coherent shortened frame (the M3b compact control frame)** — rejected already (needs
  ~+10 dB more than data); this whole PRD exists because that failed.
- **PACTOR's synchronous-cycle control trick** — rejected: we deliberately do not run a fixed
  cycle (it forfeits burst adaptivity, `prd_turn_protocol.md` §9 "Parked"), so the trick that
  lets PACTOR's 0.12 s CS carry a reliable signal is not ours to copy. Own split-baud preamble
  acquisition is the substitute.

---

## 3. The three duties and how each maps to the waveform

All three duties ride the **same split-baud + k9_r13 rate-1/3 waveform** — one modem PHY,
differing only in payload length, baud (50/25) and repetition (R1/R3). The consolidation rule
holds throughout: a rate_idx goes in, a link comes out.

### Duty A — control carrier (CONNECT / CONNECT_ACK / ACK / KEEPALIVE / DISCONNECT)

**Control frames ride the robust waveform** (split-baud L192 + k9_r13, short payload), not the
coherent rung, when the path is below the coherent floor. This is the un-inversion: control
becomes the most robust thing on the wire, matching Mercury's invariant and VARA's FSK ACKs.
The frame v4 `robust_control` capability bit (bit3, already reserved in `prd_frame_v4.md` §2.6)
is the switch: when both ends advertise it, control *may* be keyed on the robust waveform; when
either omits it, control falls back to the coherent anchor (v4↔v4-without-robust interop,
graceful degradation). **The *trigger* is coherent-establishment failure, not the default**
(§8.4 note 1): a healthy session opens coherent and only falls to the robust waveform when the
coherent CONNECT has failed, so no session pays the crawl establishment tax routinely.

The control-frame decode depth is now **measured** (§7.3, `results/control_frame_depth.json`),
so the routing is settled, not assumed. Two payload sizes, two routings:

- **Lean control (ACK / KEEPALIVE / DISCONNECT, k61)** rides the **rung-17 (b50 R3)** waveform:
  it clears −17 dB (FER 0.075 @ −17, 200 seeds) at ≤30 s, matching the crawl DATA floor.
- **Establishment (CONNECT / CONNECT_ACK, k144 incl. callsign)** rides the **rung-18 (b25 R3)**
  waveform: the full CONNECT clears −17 *and* −20 there (FER 0.01/0.08), where on the faster b50
  waveform it floors at −14 (its *size*, not its shortness, is the limiter — §7.3 fact 1). The
  deep CONNECT is ~63 s, a slow one-time open (§9-C option 1, §8.1).

Because a shorter block decodes *deeper* behind the same preamble + rate-1/3 code (M3b does not
recur — §7.3), the lean control frames are the *most* robust thing on the wire, un-inverting us
vs the coherent data floor exactly as the design intends.

### Duty B — recovery traffic (rate/SNR feedback when the coherent rungs are down)

Rides the **same robust waveform** with a slightly larger telemetry payload (SNR + Doppler +
SACK bitmap). Sized like the lean control frame, it rides the rung-17 (b50 R3) waveform, which
the pin (§7.3) shows clears −17. The 4.1 memo's finding holds and is now measured: the control
waveform closes at establishment depth, so recovery telemetry rides it. No separate waveform.

### Duty C — crawl DATA rungs (≈3–15 info-bps in −11…−20 dB@4k)

Three appended rungs (§4): **rung 16 crawl-establish** (k9_r13 baud50 R1, ~15 info-bps, 14.6 s,
−11 dB), **rung 17 crawl-deep** (k9_r13 baud50 R3, ~6 info-bps, 27.1 s, −17 dB), **rung 18
crawl-hold** (k9_r13 baud25 R3, ~3 info-bps, 45.8 s, −20 dB). These carry ordinary DATA frames
through the same `RungLink` interface as every other rung. They are also the ≥1 Hz fast-fading
fallback WS5.4 wants (§5), because the non-coherent FSK family holds on flutter where the
coherent ladder collapses.

---

## 4. Ladder placement

### 4.1 The decision: THREE new appended rungs at 16/17/18, from the measured frontier

`rate_idx` is a **5-bit** wire field (`prd_frame_v4.md` §2.2, unchanged in v4). The current
ladder is **16 rungs** (0–8 coherent, 9–15 floor) — *the pre-append count, which is the premise of
this argument and is deliberately not updated: the ladder is 19 rungs today precisely because this
append happened. Do not "correct" it to 19; that would make appending at 16/17/18 incoherent.* 5
bits = 32 indices, so **16 free indices
remain** (16–31). The three robust crawl rungs **append** at indices **16 / 17 / 18**, leaving
13 free. Append-only (`STATUS.md:175`: "Append, or bump the frame format — never reorder"), and
**within v4** — no new wire break (§9-A confirms this does not rise to a wire-ratification item
beyond v4; the only wire touch is the already-reserved `robust_control` capability bit3).

**The specific rungs, from the parity frontier** (`results/parity_probe.json`, 40 seeds,
`ccir_moderate`, own-acq, `passband-sim`) — every rung the *same* `k9_r13` rate-1/3 payload code
behind the *same* split-baud L192 preamble, differing only in baud and repetition:

| rate_idx | name (proposed) | payload code | baud | R | error-free floor `snr_floor_db` | airtime | info bps | probe candidate |
|---|---|---|---|---|---|---|---|---|
| **16** | `robust-crawl-establish` | k9_r13 (rate-1/3) | 50 | 1 | **−11 dB** | **14.6 s** | 15.4 | `PAR-k9_r13-b50-R1` |
| **17** | `robust-crawl-deep` | k9_r13 (rate-1/3) | 50 | 3 | **−17 dB** | **27.1 s** | ~5.9 | `REF-k9r13-b50-R3` |
| **18** | `robust-crawl-hold` | k9_r13 (rate-1/3) | 25 | 3 | **−20 dB** | **45.8 s** | ~2.6 | `DEEP-k9r13-b25-R3` |

Floors are the **deepest FER ≤ 0.1 own-acquisition points measured** on moderate — the WS1.4
error-free-floor discipline (not a curve read below +4 dB). They feed the rate-control selector
directly (§5). The L96-preamble variant of rung 16 (`SHORT-k9r13-b50-R1-L96`, 10.6 s, det ≥ 0.93
to −17) is a candidate shorter-airtime bootstrap frame, but its **−11 DATA floor is FER 0.1 —
boundary-fragile, same class as rung 17** (review R5); the L192-vs-L96 anchor choice is therefore
**gated on the ≥100-seed L96 DATA-floor measurement** (§7.1), not settled here (L192 primary). The
rung-17 floor (−17) is likewise boundary-fragile at 40 seeds (§7.2). **These floors are 40-seed
decision-grade, not the ≥100-seed shipped truth — §7 sets the final `snr_floor_db`; a build must
not read the table above as final.**

**Why NEW rungs, not re-parameterizing floor rungs 9–15:** the floor rungs are baud-12,
162–5184 s/frame, and their `snr_floor_db`/`FloorLinkConfig` are the *measured* deep-SNR
identities the −20/−30 dB `RESULTS.md` claims rest on. Re-parameterizing them would **silently
change what those rungs mean on the wire** — a `rate_idx=11` frame would decode differently on a
v0.05 station than a v0.04 one, which is exactly the reorder the 5-bit field forbids. The floor
rungs 9–15 stay as they are (still airtime-excluded from live sessions, still the PHY's deep
tail); the robust rungs are new indices with new configs. The winning payload code, `k9_r13`,
already exists in `fec.convolutional.STANDARD_POLYS` and drives `ConvFloorLink` — no new code
family, only a new ladder parameterization behind the split-baud preamble.

### 4.2 The robust airtime cap

The coherent `MAX_FRAME_AIRTIME_S = 15.0 s` covers rung 16 (14.6 s) but excludes rungs 17
(27.1 s) and 18 (45.8 s), and — after the control-frame pin (§7.3) — the deep establishment
CONNECT on the rung-18 (b25) waveform is **~63 s** (k144, `control_frame_depth.json` 63.084 s).
The cap must therefore admit ~63 s, not just the 46 s crawl-hold DATA frame.

**Decision: introduce `MAX_ROBUST_FRAME_AIRTIME_S = 64.0` as a second, mode-scoped cap, and
gate the robust rungs on it while the coherent rungs keep the 15 s cap.** 64 s admits all three
crawl DATA rungs (14.6 / 27.1 / 45.8 s) *and* the ~63 s deep CONNECT (§7.3 option 1). A 60 s cap
covered the DATA frames but not the deep CONNECT; 64 s is set to the measured deep-CONNECT
airtime with a thin margin. Implementation: `session_rungs()` / `selectable_rungs()`
(`arq/phy.py:67-94`) grow a per-rung cap — a robust rung (a new `"robust"` mode flag on
`OperatingPoint`) is admitted if its airtime ≤ 64 s; a coherent rung keeps ≤ 15 s. This is a
**per-rung cap keyed on mode**. **Flag for owner:** the 60→64 s bump and the slow deep-CONNECT
cadence it admits are revisitable (§10.0, §11 Q6) — the alternative (option 2) accepts a −14
rung-17 establishment floor and keeps a 30 s cap; option 3 (a lean callsign-less deep-CONNECT
variant, a wire change) is deferred.

**Coexistence dependency — the 64 s cap makes WS6.6 busy-detect a HARD PREREQUISITE, kept.** A
46 s crawl-hold DATA key-down (or a ~63 s deep CONNECT) is a materially larger footprint than any
coherent rung (≤1.7 s emitted). On an unattended `--serve` station there is **no busy-channel
detection on any TX decision** today (`adversarial_review_2026-08-29.md` Tier-2) and WS6.6 is
unbuilt. **The crawl rungs 17/18 and robust establishment (the deep CONNECT) must not be armed on
an unattended `--serve` station until WS6.6 busy-detect gates their key-down** — a hard
Stage-c/d dependency (§8.4 note 2), not a courtesy. An attended run may use them; an unattended
one may not key a 27–63 s transmission with no busy-channel check. The owner sets the cap jointly
with the busy-detect gate (§10 §9-D).

**Why mode-scoped rather than a single global cap.** Measured through the actual `CostModel`
the cap uses, the *shortest* floor rung is rung 9 at **162.1 s** (then 202.6 / … / 5184.1 s) —
none is anywhere near 64 s, so a global 64 s cap re-admits **zero** floor rungs today. The
mode-scoping is **defence-in-depth**: it ties each rung's exclusion to its *own identity* (a
coherent rung is a 15 s rung, a robust rung a 64 s rung, a floor rung excluded regardless), so a
*future* shorter floor rung cannot be silently re-admitted by an accident of the number. It costs
one mode field on `OperatingPoint`.

**The bootstrap-airtime trap this must not reopen** (`prd_turn_protocol.md` §9): rate control
bootstraps on the most-robust rung, and an unbounded selector would open every CONNECT on the
deepest one. With the robust family, `session_rungs()[0]` (sorted by index, reverse) would be
rung 18 (crawl-hold, 45.8 s) — a 46 s key-down before any payload agreement. The mitigation:
**the shallowest crawl rung (rung 16, 14.6 s, or its L96 10.6 s bootstrap variant) is the
bootstrap anchor**, and DATA only climbs to a deeper crawl rung after the handshake agrees the
path is actually in the deep band (§5). This is a **Stage-c correctness item that does not exist
in `session_rungs` today** (§8.4 note 4): the session must open on the shallow crawl rung, never
on the 46 s hold rung.

---

## 5. Rate-control integration

### 5.1 Selecting crawl rungs at depth (the FER surface below +4 dB)

The FER surface (`arq/fer_surface.py`) does not extend below +4 dB; WS1.4 already made
curve-priced coherent rungs **floor-test** there rather than read a fabricated FER=0
(`todo` 1.4). The robust rungs need the same discipline: each carries a **measured error-free
floor** (`snr_floor_db`) from the parity frontier, and the error-free criterion selects them by
floor, not by a curve that does not exist below +4 dB (`goodput_only=False`, `fer_key=None` →
falls back to the error-free floor, the existing path at `rate_control.py`). Unlike the smoke's
provisional −10 points, the parity floors are **the deepest FER ≤ 0.1 own-acq points**, now
**CONFIRMED at ≥100 seeds against the shipped `ROBUST_CRAWL_RUNGS`** (WS4.5e,
`docs/bench_results/robust_crawl_floor_confirm.md`, 2026-08-30):

| rung | `snr_floor_db` (moderate, own-acq) | ≥100-seed FER @ floor | probe candidate |
|---|---|---|---|
| 16 crawl-establish | **−11 dB** | **0.030** (was 0.025 @ 40) | `PAR-k9_r13-b50-R1` |
| 17 crawl-deep | **−17 dB** | **0.090** (was 0.100 @ 40 — held) | `REF-k9r13-b50-R3` |
| 18 crawl-hold | **−20 dB** | **0.060** (was 0.000 @ 40 — floor is −20, not deeper) | `DEEP-k9r13-b25-R3` |

**Confirmed, no code change followed.** All three shipped `snr_floor_db` values held at ≥100
seeds; detection stayed 1.00 to 3 dB below each floor (acquisition is not the limiter). Rung 17's
−17 held (0.090 < 0.10) so the `k7_r14` R3 alternate is **not needed**, but it is the ragged edge
— prefer rung 18 when airtime allows. Rung 18's 40-seed clean-to-−22 read was optimistic; −20 is
the true floor. The values are declared at the *deepest measured error-free point* (conservative). The selector extends by
exactly the WS1.4 rule: below the surface's +4 dB floor, a rung is eligible iff
`snr4k_db ≥ snr_floor_db` **and** it is airtime-selectable under its cap. No new selector logic
— the robust rungs slot into `_regime_doppler_ok` / `_eligible` as error-free-floored rungs with
a mode-scoped airtime cap. All three are DATA rungs the controller climbs the ladder across on
goodput; rung 16 (or its L96 bootstrap variant) is additionally the session-open anchor (§4.2).

### 5.2 The fast-fading regime (WS5.4)

The robust rungs are non-coherent FSK — they hold on flutter where the coherent ladder
collapses (the whole reason the floor rungs carry `regimes={"slow","fast"}`). **The robust
rungs declare `regimes=frozenset({"slow","fast"})`** and **no `max_doppler_hz` gate** — they
are the fast-fading fallback the scorecard dim-6 hole needs. When live Doppler measures ≥1 Hz
(WS5.4's regime check, needs the 1.10 NaN-guard + `channel_snapshots` path), the coherent
good-channel rungs are locked out by their `max_doppler_hz` gate and the selector drops to the
robust crawl rungs. This is WS5.4's "10 Hz flutter session delivers via WS4 crawl" acceptance,
wired through the regime mechanism that already exists. (The parity floors were measured on
`ccir_moderate`, i.e. the *slow* regime; the crawl family's flutter behaviour is a §7
confirmation-grid leg, per the smoke's own-acq FER=0 to −10 on flutter_10hz.)

### 5.3 The outer loop

`RateController.observe` (the OLLA outer loop) applies unchanged: the robust rungs are
error-free-floored, so the loop corrects the seed against observed delivery exactly as for
the BPSK anchor. The known residual (a small steady-state bias on a waterfall rung, `CLAUDE.md`)
applies here too and is accepted at the same price.

---

## 6. Memory-ARQ under the robust mode

### 6.1 The control/data split makes control repeats bit-identical (closes M4/M8 for control)

The M4/M8 freshness conflict (`prd_turn_protocol.md`): Chase combining needs the repeat to be
the *same codeword*, but a data frame carries live `snr_q`/`doppler_q`/`ack_seq`/SACK, so a
retransmission differs — 15 genuine combines, 0 bytes delivered at −5 dB in the M4 test. The
robust control/data split **naturally resolves the *freshness* half of this for control**: a
CONNECT retransmission within one establishment attempt carries a session-constant payload
(callsign, capabilities, operand, session_id — all fixed for that attempt), so **CONNECT
repeats are bit-identical by construction**. The 4.1 memo's open question 3 is answered: confirm
per-frame-type, and the answer is —

- **CONNECT / CONNECT_ACK:** bit-identical across retransmits of one attempt (session
  constants). **Eligible for combining.**
- **DISCONNECT:** bit-identical (teardown carries no live telemetry). **Eligible for combining.**
- **ACK / KEEPALIVE (recovery telemetry):** carry live `snr_q`/SACK — **NOT bit-identical**,
  same conflict as data ACKs. Not eligible (CRC-guarded, so ineffective-not-unsafe).

**"Eligible," not "combinable" — the tightening the review required (attack 5).** Bit-identical
repeats remove the *freshness* obstacle, but combining also needs an LLR to sum, and the
split-baud/k9_r13 path (a `ConvFloorLink`-family FSK link) returns **no channel LLR**
(`arq/phy.py:56-58`, the floor family's `channel_llr` is `None`). So even bit-identical CONNECT
repeats **cannot be Chase-combined today** — there is nothing to combine. The split buys
*eligibility* for control Memory-ARQ (the freshness conflict is gone for establishment frames),
and the actual gain — Mercury's 0/130 → 61/130 at −5.8 dB is the target — is unlocked only when
the crawl/control path produces a channel LLR (Stage-e, §6.2). This is a structural property,
not a delivered benefit; do not read it as shipped combining gain.

### 6.2 Do NOT claim Chase-on-crawl until measured on the crawl path (gate dependency)

The 2.x-a finding (`todo` §Spun-off) is load-bearing here and must not be papered over: the
RESULTS 5/6-at-−5/−6 two-look Chase figure was measured on the *deployed TurboLink/ChaseRx*
path and **does NOT transfer to the rung-8 AdaptiveLink path** — 0/8 on AWGN even with the
combiner fed 7–8/8. There is no reason to assume it transfers to the *crawl* split-baud/k9_r13
path either; the FSK floor family returns `channel_llr=None` (`arq/phy.py:56-58`), so `ChaseRx`
takes the None-branch and never combines on these rungs today. **Chase-on-crawl is a
§7/Stage-e measurement, gated, not a design claim.** This PRD claims bit-identical *control*
combining as a structural property (the payload is constant) but claims **no crawl-data Chase
gain** until 2.x-a-style measurement on the crawl path specifically shows it. The design already
rests on **repetition-coding gain (R1/R3, the frontier's own lever)** plus ARQ retransmission —
which is exactly what the parity probe measured, so the shipped −17/−20 floors need no Chase.

---

## 7. The measurement — what the parity probe settled, and what the build still owes

The escalation is **resolved**: the parity probe (`results/parity_probe.json`, 40 seeds,
`ccir_moderate`, own-acq, `passband-sim`) already ran the discriminating measurement the review
demanded — split-baud vs the payload floor, isolating acquisition from waveform — and found the
split-baud + k9_r13 rate-1/3 crawl reaches −17 @ ≤30 s and −20 @ ≤60 s (§2.1). So §7 is no longer
a "which waveform" gate. It is a **confirmation** (raise the 40-seed frontier to ≥100 seeds for
the shipped `snr_floor_db`) plus **one genuinely open measurement**: the control-frame decode
depth (§7.3). The campaign harness already exists (`scripts/run_robust_mode_campaign.py`, the
`--parity` mode with `parity_candidates()`/`run_parity()` and the RX-repaired `SplitBaudOTALink`).

### 7.1 The confirmation grid (bounded)

| Axis | Values | Why bounded here |
|---|---|---|
| Candidates | the three shipped rungs (`k9_r13` b50 R1, b50 R3, b25 R3) + the L96 bootstrap variant; the runner-up `k7_r14` family as a control column | the probe already eliminated `k15_r12` and the C2/C3/C4 family |
| Profiles | `ccir_moderate` (primary — the establish channel), `flutter_10hz`, + QRN overlay on flutter | moderate is P4's establish-floor channel; flutter proves the fast-fading fallback (§5.2) |
| SNR@4k | −8, −11, −14, −17, −20, −23 dB | brackets the establish (−17) and hold (−20) floors and probes the −20/−21 acquisition floor below |
| Seeds | **≥100/point** (probe was 40) | the CLAUDE.md "sweep don't sample" bar; the shipped `snr_floor_db` needs ≥100 |
| Acquisition | own-preamble only (never genie — `CLAUDE.md`) | detect-rate reported separately, to confirm the L192 preamble's −20/−21 floor |
| Airtime | computed per rung vs the 64 s robust cap | the FD1 emitter cross-assert (§8.3) |

Runtime: this bounded confirmation grid is ~2.5× the probe's 40-seed run (≥100/40 seeds), well
under an hour of `process_time` on the shared box (the probe itself was 80 s wall for 44 points).
BLAS threads pinned (`CLAUDE.md`).

### 7.2 The acceptance (exact, per the amended WS4.6 targets)

The design is **confirmed for build** iff, at ≥100 seeds/point, own-acquisition on
`ccir_moderate`:

1. **Establish/crawl at −17 dB @ ≤30 s** — the rung-17 waveform (k9_r13 b50 R3) delivers
   error-free crawl DATA (FER ≤ 0.1) at −17 dB, within 30 s airtime. This is the amended,
   *measured* establish target that replaces the pre-probe −17-single-baud target the review
   escalated on. (Probe: FER ≤ 0.1 @ −17, 27.1 s.)
2. **Hold at −20 dB @ ≤60 s** — the rung-18 waveform (k9_r13 b25 R3) delivers error-free crawl
   DATA at −20 dB within 60 s. (Probe: FER ≤ 0.1 @ −20, 45.8 s.)
3. **Dip-survival hold**: in the 0.4 dip scenario (SNR −4 → −12 → −4 dB@4k over minutes) the
   session **holds and recovers** on the robust family — the competitive verdict against us today.
4. **QRN false-detect immunity**: the split-baud acquirer's `cfar_holds` is true on the QRN
   overlay (the L192 preamble is the CFAR-critical piece).

The probe already meets 1 and 2 at 40 seeds; the ≥100-seed grid is the shippable-statistics
confirmation, and it *sets* the final `snr_floor_db` for rungs 16/17/18 (§5.1). If ≥100 seeds
shifts a floor by a grid step, the ladder floor moves with it — the table in §4.1 is the 40-seed
value, not a commitment.

**Rung 17's −17 floor is boundary-fragile — Stage-b must read the ≥100-seed value, not the
40-seed −17 (review R3).** At 40 seeds `REF-k9r13-b50-R3` is FER **exactly 0.100** at −17 (4/40
frame errors): one more failing seed → 0.125 → over the ≤0.1 threshold → the floor moves to −16.
Rungs 16 (−11, FER 0.025) and 18 (−20, clean margin) are not boundary-fragile; rung 17 is. So
§7.1 keeps **`k7_r14` R3 as a live alternate for rung 17** (deeper margin: FER 0.025 @ −17, at
32.8 s vs k9_r13's 27.1 s — §9-B): if ≥100 seeds moves k9_r13's −17 to −16, k7_r14 R3 becomes
the better rung-17 code. The 200-seed control-frame boundary confirm (§7.3) already re-measured
this waveform's −17 point on three block sizes (crawl k96 at 0.085, still clearing), which
supports but does not replace the ≥100-seed DATA confirmation for the shipped floor.

### 7.3 Control-frame decode depth — MEASURED (the pin, `results/control_frame_depth.json`)

This was the design's one unmeasured load-bearing fact; the review (§10.2) required it be pinned
before Stage-a rather than deferred to a late stage, and it now is. The pin
(`results/control_frame_depth.json`, **100-seed grid + a 200-seed boundary confirm**,
`ccir_moderate`, own-acq, passband-sim, fs=2000) ran two control payload sizes — a **lean k61**
frame (ACK/KEEPALIVE/DISCONNECT class) and the **full CONNECT k144** (~18 B incl. callsign,
`prd_frame_v4.md` §2.6) — on both the rung-17 (b50 R3) and rung-18 (b25 R3) waveforms, against
the crawl DATA k96 as a control column. Result:

| waveform | lean control k61 floor | CONNECT k144 floor | crawl DATA k96 floor |
|---|---|---|---|
| **rung-17** (k9_r13 b50 R3, ≤30 s) | **−17 dB** (FER 0.075 @ −17, 200 seeds) | **−14 dB** (FER 0.105 @ −17, 200 seeds — misses ≤0.1 by one row) | −17 dB (FER 0.085 @ −17, 200 seeds) |
| **rung-18** (k9_r13 b25 R3, ≤60 s) | **−20 dB** (FER 0.08 @ −20) | **−20 dB** (FER 0.08 @ −20) | −20 dB (FER 0.03 @ −20) |

Two facts, both settling the §2.4/§11 hypothesis in the *right* direction with one caveat:

1. **M3b does NOT recur — shorter blocks decode DEEPER, not shallower.** At −17 on the rung-17
   waveform FER rises monotonically with block length: lean k61 0.075 < crawl k96 0.085 < CONNECT
   k144 0.105. The 2026-08-29 fear (a short control frame acquisition-limited like C4) is
   disproven: acquisition holds (det 1.00), and the short frame decodes *better* than the DATA
   block. The limiter is the **CONNECT's SIZE** (144 bits carrying the callsign), not its shortness.
2. **The full CONNECT clears −17/−20 only on the rung-18 (b25) waveform, not rung-17 (b50).** On
   rung-17 the k144 CONNECT floors at −14; on rung-18 it clears both −17 and −20 (FER 0.01/0.08).
   So deep establishment must run the CONNECT on the b25 waveform — see the §9-C disposition below.

**Disposition (§9-C, option 1) — deep establishment routes the CONNECT through rung-18.** The
CONNECT/CONNECT_ACK ride the rung-18 (b25 R3) waveform, where the full k144 CONNECT clears −17
*and* −20; **the deep CONNECT is ~63 s** (b25, k144 — `control_frame_depth.json` airtime 63.084 s),
so `MAX_ROBUST_FRAME_AIRTIME_S` is set to **64 s**. Steady-state crawl DATA and lean ACKs (k61,
which clears −17 on the faster b50 waveform) stay on rung-17. So establishment-at-depth holds to
−17/−20 as designed, paid for by a slow one-time ~63 s deep CONNECT. The pin's raw
`verdict.design_holds` is `false` — that field tests the *naive* routing (CONNECT on the same
rung as its ACKs); option 1's split routing is what makes the design hold, and it is the
orchestrator's recorded build call (§9-C).

### 7.4 The disproving measurement (per `CLAUDE.md`)

The design is **wrong and does not merge** if the ≥100-seed confirmation shows the crawl family's
own-acquisition floor on `ccir_moderate` is **shallower than −15 dB** — i.e. the probe's 40-seed
−17/−20 were an artifact and the family does not clear the incumbents' establish band. −15 dB is
the floor of GO (still a real gain over the −5 dB coherent floor and a beat of the −11 pin); −17
is the amended target; −20 is the reach. Below −15 the design has not earned the waveform family
and re-scopes to the −11 pin (the coherent-cap crawl rung alone).

### 7.4 The disproving measurement (per `CLAUDE.md`)

The design is **wrong and does not merge** if the ≥100-seed confirmation shows the crawl family's
own-acquisition floor on `ccir_moderate` is **shallower than −15 dB** — i.e. the probe's 40-seed
−17/−20 were an artifact and the family does not clear the incumbents' establish band. −15 dB is
the floor of GO (still a real gain over the −5 dB coherent floor and a beat of the −11 pin); −17
is the amended target; −20 is the reach. Below −15 the design has not earned the waveform family
and re-scopes to the −11 pin (the coherent-cap crawl rung alone).

---

## 8. Cost side (`CLAUDE.md`)

### 8.1 Airtime economics — the crawl is usable-but-slow, and establishment is the real cost

**The robust waveform is a control-*robustness* and depth answer, not a control-*airtime*
answer — state it plainly.** The crawl rungs run 14.6 / 27.1 / 45.8 s (rungs 16/17/18), against
WS2's ≤3 s cycle target and VARA's 842 ms ACK. This is the incumbents' deepest-gear class:
PACTOR-4 hits −17.5 dB at a 1.25 s cycle, ours at 27 s. **Depth-parity, not goodput-at-depth
parity** (§2.3). The airtime is the price of the depth (≈3–5 s per dB); the design does not
pretend otherwise.

The cheap-ACK / cadence gap (`prd_turn_protocol.md` M3b) is therefore **not** solved by this
waveform — a robust reply is many seconds. The resolution is duty separation by SNR:
**routine ACKs stay on the coherent anchor (cheap, ~1.3 s) when the path supports it; the robust
family is reserved for the sub-coherent-floor band** (below −5 dB) where the coherent ladder is
already torn down. In that band a robust reply against a 27 s crawl DATA frame is a normal share
of the burst — its home operating point — not the 100%+ of a coherent burst it would be above
−5 dB. `CLAUDE.md` "no ratio without its operating point."

**Establishment latency is the genuine cost the depth-parity framing must not hide, and the pin
sharpened it.** A deep establishment (CONNECT on the rung-18 b25 waveform, the only routing that
clears −17/−20 per §7.3) is **~63 s per frame**, so a CONNECT + turnaround + CONNECT_ACK round
trip at depth is **~130 s**, and with retries more. That is two orders of magnitude outside the
incumbents' few-second establish and directly contradicts WS7.1's "cycle ≤3 s" row. So
**robust-mode establishment is a slow-path recovery mechanism, not a routine open**: control
stays coherent above −5 dB and keys the robust waveform only when the coherent CONNECT has
already failed (§8.4 note 1), so a healthy session never pays the robust establishment tax. Once
established, steady-state traffic is on the faster rung-17 (b50) crawl DATA + lean ACKs, not the
b25 deep CONNECT. Flag preserved for `STATUS.md` open questions (the slow deep-establishment
cadence is revisitable, §11 Q6).

### 8.2 What this forecloses

- **The 64 s robust cap admits a ~63 s deep-CONNECT key-down — and that makes WS6.6 busy-detect a
  HARD PREREQUISITE, not a courtesy.** The deep CONNECT (rung 18 b25, §7.3) is a ~63 s
  transmission and the crawl-hold DATA frame is 46 s (vs a coherent rung's ≤1.7 s emitted). On an
  unattended `--serve` station the ops review confirms there is **no busy-channel detection on
  any TX decision** and that serve will key `CONNECT_ACK` over third-party QSOs
  (`adversarial_review_2026-08-29.md` Tier-2); WS6.6 is unbuilt (`todo:250`). A 27–63 s
  unattended key-down with no busy-detect is a materially larger coexistence footprint than
  anything on the coherent ladder and a JA-courtesy/compliance problem. **Decision (§8.4 note 2):
  the crawl rungs 17/18 and robust establishment must not be armed on an unattended `--serve`
  station until WS6.6 busy-detect gates their key-down** — a Stage-c/d hard dependency, not a
  "raises the stakes" caveat. This is inherent to the band (PACTOR/VARA also key many seconds at
  depth, but they blank/defer on a busy channel); it forecloses nothing that was reachable before
  (there was *no* keyable rung here), but it gates *when* the crawl rungs may be used unattended.
- **It does not foreclose the coherent ladder** — the robust rungs are appended and
  mode-scoped; the 15 s coherent cap is unchanged, so nothing about the coherent path moves.
- **rate_idx stays 5-bit; 13 free indices remain after the append** — a future deeper preamble
  (below the −20/−21 acquisition floor) or a finer crawl step appends without a wire break.
- **It commits `robust_control` capability bit3** (already reserved in v4) — so a v0.05
  station that speaks v4-without-robust interops with control on the coherent anchor, the
  graceful-degradation path v4 was designed for.

### 8.3 The model-vs-emitter cross-assert (`CLAUDE.md` FD1 class)

The robust rungs enter `CostModel` (`arq/airtime.py`) — their `frame_airtime_s` must be the
*emitted* airtime, not a model estimate, or FD1's two-codebases-no-test-between-them drift
reopens. The campaign harness already computes airtime from the actual modulator output
(`total_airtime_s` / the `airtime` block in `parity_probe.json`, split into preamble + payload +
silence); the build must add a `test_robust_rung_airtime_matches_emitter` in the FD1 precedent so
the ladder's `snr_floor_db`/airtime cannot drift from what `RungLink.transmit_burst` produces.
The split-baud preamble (8.06 s at L192, `preamble_s`) is a large fraction of each rung's airtime
— measured on the **shipped rungs**, **55% of rung 16** (8.064/14.604) and **18% of rung 18**
(8.064/45.804), from the probe's own `airtime` block — so the emitter cross-assert must include
the preamble, not just the payload. (The earlier "77% / 30%" figures were wrong: 77% is the
non-shipped baud-100 candidate `PAR-k13r12-b100-R1`, an operating point that is not a rung — the
exact "number from one operating point stated for another" error `CLAUDE.md` warns against,
corrected per review R2. The cross-assert argument stands; the numbers are now the shipped rungs'.)

### 8.4 Design notes from the adversarial review (structural, NOT owner-gated)

These are the review's structural recommendations that follow from the corrected numbers. They
are design decisions inside the pre-authorized WS4 direction (not new owner-ratification items),
recorded here so Stage-c/d/e code implements them:

1. **Control rides coherent above −5 dB; robust-only on coherent-establishment failure**
   (review attack 3). Because a robust establishment RT is 30–60 s at depth (§8.1), keying the
   robust control waveform as the *default* would tax every session with a slow open. The design
   note: control uses the coherent anchor while the coherent CONNECT succeeds, and falls to the
   robust waveform **only when the coherent handshake has failed** — robust establishment is a
   slow-path recovery mechanism, not a routine open. The `robust_control` capability advertises
   *ability*; the *trigger* is coherent-establishment failure.
2. **Crawl rungs 17/18 + robust establishment are not armed on unattended `--serve` until WS6.6
   busy-detect gates them** (attack 4, §8.2, §4.2) — a hard Stage-c/d dependency. An attended run
   may use them; an unattended one may not key a 27–63 s transmission with no busy-channel check.
3. **Control-combining is *eligibility*, not capability** (attack 5, §6.1) — bit-identical
   CONNECT repeats remove the freshness obstacle but there is no LLR to sum yet; no shipped
   combining gain is claimed.
4. **Cold-start bootstrap opens on the shallow crawl rung, never the 46 s hold rung** (attack 6).
   The §4.2 mitigation is a *design intent that does not exist in the code today*:
   `session_rungs()` sorts by index reverse (`arq/phy.py:94`), so `session_rungs()[0]` would be
   rung 18 (crawl-hold, 45.8 s), not the shallow anchor. Stage c must make rung 16 (14.6 s, or its
   L96 10.6 s bootstrap variant) the explicit bootstrap anchor, with a test: *a cold-start session
   opens on the shallow crawl rung, never on the 46 s hold rung.* A Stage-c correctness item, not
   an existing capability.
5. **The control-frame decode depth is MEASURED** (§7.3, `results/control_frame_depth.json`,
   Stage 0 done): lean k61 clears −17 on rung-17 (b50); the full k144 CONNECT clears −17/−20 only
   on rung-18 (b25), so deep establishment routes the CONNECT through rung-18 (§9-C option 1). Not
   an open assumption — Stage c wires this routing.

---

## 9. Staged build plan (with per-stage criteria)

Nothing merges unproven; the confirmation grid (§7) gates stage 1. Stages map to
`todo` 4.5. The escalation is resolved (option A validated, §10.0); the build is unblocked. The
parity probe *is* the go/no-go gate (Stage 0, done); the ≥100-seed confirmation (§7.1) sets the
shipped floors and precedes the ladder-touching stages. Each stage carries a merge criterion on
the wall-clock sim / par benchmark.

- **Stage 0 — the parity probe (DONE) + the control-frame pin (DONE) + the ≥100-seed
  confirmation (DONE).** The parity probe (40 seeds, `results/parity_probe.json`) validated option
  A. The **control-frame-depth pin is DONE** (`results/control_frame_depth.json`, 100-seed grid +
  200-seed boundary confirm) — moved *up* to Stage 0 per review R1 rather than deferred, because
  Stage-b/c depend on its outcome; it settled the establishment routing (§7.3, §9-C option 1). The
  **≥100-seed crawl-DATA confirmation is DONE** (`docs/bench_results/robust_crawl_floor_confirm.md`,
  100 seeds against the shipped `ROBUST_CRAWL_RUNGS`): all three floors held (−11/−17/−20, FER
  0.03/0.09/0.06 at floor), rung 17's −17 held (0.090, `k7_r14` alternate not needed), rung 18's
  floor confirmed as −20 (not deeper). *Merge criterion MET:* §7.2 items 1–2 hold at ≥100 seeds
  (−17 @ ≤30 s, −20 @ ≤60 s on moderate); the disproving bar (§7.4) was not tripped.
- **Stage a — productionize the split-baud waveform.** Lift the RX-repaired `SplitBaudOTALink`
  (the campaign throwaway with `_drift_free_pre_baud`, `acq_timing_grid_drift_samples: 0`) into
  the modem proper — a real `RungLink`-compatible link with a lower-baud L192 preamble in front of
  the `k9_r13` payload, sharing the `FSKAcquirer`/`turbo_robust_acq` preamble path. *Criterion:*
  the productionized link reproduces the probe's detect-rate (det 1.00 to −17) and FER floors on a
  clean re-run **at the production fs** (the probe ran fs=2000; confirm fs-invariance, R4), not
  assumed; airtime cross-assert (§8.3) green including the preamble.
- **Stage b — the k9_r13 crawl rungs on the ladder (`rate_control` + `phy`).** Append rungs
  16/17/18 to `DEFAULT_LADDER` (k9_r13 rate-1/3, baud 50/50/25, R 1/3/3) with
  `regimes={"slow","fast"}`, `snr_floor_db` −11/−17/−20 **from the ≥100-seed Stage-0 grid** (not
  the 40-seed table — rung 17's −17 is boundary-fragile, R3), a new `"robust"` mode flag on
  `OperatingPoint`; introduce `MAX_ROBUST_FRAME_AIRTIME_S = 64` (admits the ~63 s deep CONNECT,
  §9-D); extend `session_rungs`/`selectable_rungs` to the per-rung mode-scoped cap. *Criterion:*
  `test_phy` shows the three robust rungs selectable under 64 s, the floor rungs 9–15 still
  excluded by identity, `rate_idx` round-trips 16/17/18 on the v4 wire (5-bit, append-only, no
  reorder).
- **Stage c — split-baud control link into AdaptiveLink + establishment-at-depth (option-1
  routing).** Control frames ride the robust waveform behind the `robust_control` capability,
  keyed **only on coherent-establishment failure** (§8.4 note 1), never as the default. **The
  establishment routing is the §7.3-pinned option 1:** deep CONNECT/CONNECT_ACK on rung-18 (b25,
  clears −17/−20), lean control + crawl DATA on rung-17 (b50). *Two correctness items:* (a)
  **cold-start opens on the shallow crawl rung (16, or its L96 bootstrap), never the 46 s hold
  rung** — `session_rungs()[0]` today returns rung 18, so this stage must set the bootstrap anchor
  explicitly, with the test *"a cold-start session opens on the shallow crawl rung, never on the
  46 s hold rung"*; (b) **crawl rungs 17/18 + robust establishment are not armed on unattended
  `--serve` until WS6.6 busy-detect gates them** (hard dependency). *Criterion:* the 0.4
  dip-survival scenario holds and recovers (§7.2 item 3); a deep establishment round trip completes
  via the rung-18 CONNECT routing in the wall-clock sim; the two tests green.
- **Stage d — rate-control integration.** Wire the robust rungs into the error-free-floor
  selector and the WS5.4 fast-fading regime drop. (The control-frame-depth measurement that was
  this stage's open leg is **done in Stage 0**, §7.3.) *Criterion:* the selector reaches rungs
  16/17/18 below the coherent floor and drops to them at ≥1 Hz Doppler (test); lean control routes
  to rung-17 and deep CONNECT to rung-18 per the §9-C routing.
- **Stage e — Chase-on-crawl measurement (2.x-a discipline), GATED separately.** Measure whether
  the split-baud/k9_r13 path can produce a channel LLR and whether two-look combining transfers to
  it, *before* any Chase-on-crawl claim. *Criterion:* a 2.x-a-style path×channel×SNR sweep; if no
  transfer, the design rests on the frontier's repetition lever (R1/R3) + ARQ — already measured —
  and the Chase-on-crawl claim is dropped, not shipped unmeasured.

Each stage is behaviour-scoped; Stage b (the ladder append) is the wire-adjacent one and is
covered by §9-A below.

---

## 10. Gate record — the escalation, and how the parity probe resolved it

### 10.0 DISPOSITION: ESCALATION RESOLVED (2026-08-30) — option A validated by measurement

**The 2026-08-29 adversarial review (§10.1) returned ESCALATE-TO-OWNER: single-baud control (C4)
reached no error-free point on `ccir_moderate`, so the −17 dB establish target looked
unreachable, and the owner had to pick A (build split-baud), B (accept a −10/−12 floor and amend
the target), or C (re-scope). The parity probe (2026-08-30, `results/parity_probe.json`, 40
seeds, ccir_moderate, own-acq, git `1613e58`) settled it on data: option A is validated.**

The probe's findings, mapped to the A/B/C choice:

- **(A) Split-baud is buildable and reaches the target — VALIDATED.** The split-baud L192
  preamble's RX is repaired (`SplitBaudOTALink`, `acq_timing_grid_drift_samples: 0`; the 4.2
  det=0.0 was the timing-grid-drift defect, since fixed), it detects to −17 (det 1.00), and behind
  it a **rate-1/3 low-baud payload (`k9_r13`) + repetition reaches error-free crawl DATA to −17 dB
  @ ≤30 s and −20 dB @ ≤60 s** on moderate. The review's fear — that split-baud rested on an
  "as-yet-unmeasured waveform (zero detections to date)" — is retired: it is now measured, and it
  clears the target. The −17 target is **REACHABLE** (as crawl DATA, usable-but-slow).
- **(B) The −11 floor is superseded, not accepted.** The interim "amend to −11" (the settling
  pin, `robust_settling_grid.json`) was payload-limited: it only tried `k13_r12` rate-1/2 at baud
  100. The probe broke it by up to 9 dB. So the design does **not** retreat to −11/−12; it ships
  the −17/−20 crawl.
- **(C) No re-scope needed.** The target is met on `ccir_moderate` (the establish channel), not
  on flutter/AWGN only.

**The winning waveform is NOT the review's assumed C2/C3/C4.** The escalation was about the
control half's dual-FSK C4; the resolution changed the whole family to **split-baud L192 + k9_r13
rate-1/3 low-baud + repetition** (§2). The review's C2/C3/C4 (8-FSK/50, conv-k240/100,
dual-FSK-k61) were the right direction (low baud + own acquisition) at the wrong code —
superseded.

**Owner-adjacency (this still touches the ladder).** The waveform choice and the −17/−20 amended
target are validated by measurement, but appending rungs to `DEFAULT_LADDER` and setting the
robust airtime cap remain owner-adjacent design (§9-A…§9-D below). **No wire break beyond v4** —
confirmed (§9-A). The scorecard dim-4 already records "A validated — build the k9_r13 crawl
rungs" (`par_scorecard.md`); this PRD is the build-ready design behind that verdict.

---

Owner pre-authorized the WS4 *direction* 2026-08-29 ("keep going with WS2, 3 and 4"). Per
`CLAUDE.md` Research → Solution → Review → **Gate** → Code, the load-bearing ladder decisions,
updated to the parity design:

- **§9-A — Ladder append is NOT a new wire break beyond v4. CONFIRMED.** `rate_idx` stays
  **5-bit** (`prd_frame_v4.md` §2.2, unchanged); the ladder grows from 16 → 19 rungs by
  **append** at indices 16/17/18, well within the 32-index space (13 free after). This is the
  `STATUS.md:175` append-only rule, *within* v4. **No new wire ratification beyond v4 is
  required** — the only wire touch is the `robust_control` capability bit, which v4 already
  reserved (bit3, verified in `prd_frame_v4.md`). *No reorder, no re-parameterization of existing
  rungs — the append does not rise to a wire-break-ratification item.*
- **§9-B — Waveform choice: the parity design (split-baud L192 + k9_r13 rate-1/3), measured.**
  All three crawl rungs run the same `k9_r13` rate-1/3 payload behind the same split-baud L192
  preamble, differing only in baud (50/25) and repetition (R1/R3). Floors −11/−17/−20 dB,
  own-acq, 40 seeds (§4.1). *Rejected alternatives (superseded):* the review's C2/C3/C4 (never
  reached −17 on moderate); `k15_r12` K=15 rate-1/2 (the probe's weakest deep candidate, 64×
  costlier to decode). *Live alternate (per review R3):* `k7_r14` R3 for rung 17 — deeper margin
  (FER 0.025 @ −17 vs k9_r13's boundary 0.1), modestly more airtime (32.8 s vs 27.1 s); kept in
  the confirmation grid, not just a control column, in case ≥100 seeds moves k9_r13's −17 floor.
- **§9-C — Establishment routing (option 1, the recorded build call). The deep CONNECT rides
  rung-18 (b25 R3); lean control + crawl DATA ride rung-17 (b50 R3).** The control-frame pin
  (§7.3, `results/control_frame_depth.json`) settled this on data: the full k144 CONNECT (18 B
  incl. callsign) clears −17/−20 only on the b25 waveform (on b50 it floors at −14), while the
  lean k61 control clears −17 on the faster b50. So deep establishment routes CONNECT/CONNECT_ACK
  through the rung-18 waveform (~63 s, one-time), and steady-state crawl DATA + lean ACKs stay on
  rung-17. Establishment-at-depth holds to −17/−20 as designed. *Alternatives considered and
  rejected:* **option 2** — accept a −14 dB rung-17 establishment floor (CONNECT on b50), no cap
  bump, but concedes ~3 dB of the establish target; **option 3** — a lean callsign-less
  deep-CONNECT variant that fits the shorter block, a **wire change, deferred**. *Flag for owner
  (§11 Q6):* the slow one-time deep-CONNECT cadence is revisitable.
- **§9-D — `MAX_ROBUST_FRAME_AIRTIME_S = 64`, mode-scoped, coherent 15 s unchanged, jointly with
  WS6.6 busy-detect.** The deep CONNECT on rung-18 (b25, k144) is ~63 s (§7.3), so the cap admits
  64 s — not the 60 s an earlier draft set for the 46 s crawl-hold DATA frame alone. The robust
  rungs live under the 64 s cap keyed on a `"robust"` mode flag; the floor rungs 9–15 stay
  excluded by identity (shortest is 162.1 s through `CostModel`, so no global cap re-admits them —
  the mode-scoping is defence-in-depth). **The cap is inseparable from WS6.6 busy-detect** (§4.2,
  §8.2): a 27–63 s unattended key-down without busy-detect is not shippable regardless of the
  number, so the owner sets the cap jointly with the busy-detect prerequisite. *Flag for owner
  (§11 Q5):* the 60→64 s bump is revisitable (option 2 keeps a 30 s cap at a −14 establish floor).

**The measurement that would prove the design wrong (§7.4):** the ≥100-seed confirmation — if the
crawl family's own-acquisition floor on `ccir_moderate` is **shallower than −15 dB** (the probe's
40-seed −17/−20 an artifact), the design does not clear the incumbents' establish band and
re-scopes to the −11 coherent-cap crawl rung alone.

### 10.2 WS4.5 design review verdict — 2026-08-30 (NEEDS-A-PIN-FIRST → RESOLVED)

The parity-informed rewrite (§2–§9) went through the discipline's Review step before driving the
XL build. **Verdict: NEEDS-A-PIN-FIRST** — approve the waveform, ladder append, code target, cost
framing, and staged plan, but run the control-frame-depth measurement *before* Stage-a rather than
deferring it. **That pin is now DONE** (§7.3, `results/control_frame_depth.json`) and the design
holds via the §9-C option-1 routing (deep CONNECT on rung-18, lean control + DATA on rung-17); the
escalation is **RESOLVED**. The review's R2–R5 corrections have been applied:

- **R1 (pin-first) — DONE.** The §7.3 control-frame-depth measurement moved into Stage 0; the
  design holds under option 1 (§9-C). The alternatives it named (option 2: accept a −14 rung-17
  establish floor; option 3: a lean callsign-less deep-CONNECT, a deferred wire change) are
  recorded as considered-and-rejected.
- **R2 (must-fix) — APPLIED.** §8.3's preamble-share corrected to the **shipped rungs'** measured
  values (55% rung 16, 18% rung 18); the wrong 77%/30% belonged to the non-shipped baud-100
  candidate.
- **R3 — APPLIED.** Rung 17's −17 floor named boundary-fragile (FER exactly 0.1 at 40 seeds) in
  §7.2/§4.1; Stage-b reads the ≥100-seed value; `k7_r14` R3 kept as a live alternate for rung 17
  (§9-B), not merely a control column.
- **R4 — APPLIED.** The probe's fs=2000 disclosed in the evidence provenance (§2.1); Stage-a's
  re-run confirms the floors at the production fs (§9).
- **R5 — APPLIED.** The L96 bootstrap variant's −11 DATA floor annotated as FER 0.1 (boundary,
  §2.1/§4.1); the L192-vs-L96 anchor choice gated on the ≥100-seed L96 measurement (§7.1).

The reviewer verified the k9_r13 code identity + 64× decode claim, the append/wire correctness and
bit3 reservation, the 64 s cap + busy-detect hard prerequisite, and the Chase-on-crawl deferral,
all sound. One non-PRD coherence note (out of this file's scope, flagged not fixed): `par_scorecard.md`
dim-4 line 73 still carries superseded −11-pin text that its own line 77 corrects.

The verbatim WS4.5 verdict follows (heading levels demoted to nest under §10.2):

---

##### Adversarial DESIGN review — WS4 robust-mode PRD (parity-informed rewrite), append-ready

**Reviewer verdict: NEEDS-A-PIN-FIRST.** Approve the waveform, the ladder append, the code target, the cost framing, and the staged plan — but **the control-frame-depth measurement (§7.3) must be run before Stage-a code starts, not deferred to Stage-d.** It is the single load-bearing unmeasured fact under the design's headline claim, and building crawl DATA rungs before it is measured risks building rungs no session can establish to. Three factual errors and two ranked changes below; none is a redesign.

All code-level claims verified true (see per-attack findings). The escalation resolution is sound: the −11 pin genuinely was payload-limited, and the probe genuinely broke it.

---

###### The key call — control-frame depth: PIN-FIRST, not build-stage-ok (attack 3)

This is the sharpest risk and the PRD gets the *disposition* wrong even though it names the gap honestly. The design's entire reason to exist (§1.1) is "control becomes the most robust thing on the wire — establishment survives to −17." The probe measured **crawl DATA only** (a 96-bit block); the control-frame decode depth at −17/−20 is **unmeasured** (§7.3, §2.4, confirmed — the probe's `fer` entries are all `duty: crawl`, `block: 96`). The PRD defers this to Stage-d, *after* Stage-a (productionize waveform) and Stage-b (append rungs to the ladder).

Why that sequencing is wrong: it is cheap and it is disqualifying if it fails. The measurement is one leg on the existing campaign harness (§7.3 spells it out: k61-class frame on the same waveform, ≥100 seeds, −14/−17/−20), runtime comparable to the confirmation grid (the whole 44-point probe was 80 s wall). If the short control frame floors shallower than −17 — plausible, because a *shorter* block behind the same rate-1/3 code has *less* to integrate, which is precisely M3b's short-frame root cause reappearing (the 2026-08-29 review already diagnosed C4's collapse as acquisition-limited on a short payload) — then "establishment-at-depth" cannot be wired as designed, and Stage-b would have appended three DATA rungs that no session can open a link to reach. The design already contains its own fallback (§7.3, §9-C: route session-payload frames onto the crawl block), but *which* fallback is real depends on the number, and the number gates whether the headline claim holds.

**Recommended change:** fold the §7.3 control-frame-depth measurement into **Stage 0** alongside the ≥100-seed confirmation grid (both are the same harness, same channel, both ungated Research-step measurements). Make it a merge criterion on Stage 0, not Stage-d. This costs the build nothing (the measurement is already scoped) and de-risks the two ladder-touching stages before they run. The PRD's own §11 Q2 calls it "the one honest gap the design does not assume away" — so measure it before the assumption is load-bearing in shipped code, not after.

This does not block the build — it reorders one measurement earlier. Hence NEEDS-A-PIN-FIRST, not redesign.

---

###### Attack adjudications

**1. 40 seeds enough to commit? — Design-yes, but rung 17's floor sits ON the boundary; the ≥100 grid must gate Stage-b, not just "set snr_floor_db."** The PRD's split (40-seed sets the design, ≥100 sets the shipped floor, §4.1/§5.1/§7.1) is the right discipline and correctly stated. But one floor is boundary-fragile: **rung 17 (`REF-k9r13-b50-R3`) is FER = exactly 0.100 at −17 dB** (4/40 frame errors, det 1.0, `parity_probe_refine.json`). One additional seed failing → 0.125 → over the ≤0.1 threshold → the floor moves to −16. That is 40-seed noise landing directly on the rung's declared floor. Rung 16 (−11, FER 0.025) and rung 18 (−20, FER 0.0, clean margin to −22) are not boundary-fragile. **This is fine as a design commitment** (the code target and waveform don't change if −17 becomes −16), but §7.2 should name rung 17 as the floor most likely to move a grid step at ≥100 seeds, and Stage-b must read the ≥100-seed value, not the 40-seed −17. The PRD says this generically; it should say it specifically for rung 17. Also note the `margin_db=1.0` default in `RateController` means the selector already requires −16 to key rung 17 at floor −17 — so a −17 floor with FER 0.1 is selected only at snr ≥ −16, which partly absorbs the risk, but the declared floor value still drives the wire semantics.

**2. k9_r13 winner — VERIFIED, conclusion sound.** `fec.convolutional.STANDARD_POLYS["k9_r13"] = (9, (0o557,0o663,0o711))`: K=9, **rate=0.3333 (1/3, 3 generators)**, **256 states (2⁸)**, **dfree=18** (computed, `is_catastrophic()=False`). Exactly **64× cheaper** to decode than `k15_r12` (16384 states). All §2/§4 claims on the code are correct. The "rate not constraint length" conclusion holds on the data: `k15_r12` (K=15, rate-1/2, dfree=18) tops out at −13 dB (`REF-k15r12-b50-R2`), the weakest deep candidate as claimed. **One caveat on the winner-vs-k7_r14 call the PRD understates:** `k7_r14` (rate-1/4, K=7, **dfree=20 > k9_r13's 18**, only 64 states — *cheaper* than k9_r13) actually has a *deeper margin* at −17: `REF-k7r14-b50-R3` is FER **0.025** at −17 vs k9_r13's boundary **0.1**, and `DEEP-k7r14-b25-R2` reaches −18 at 41 s. The PRD's tie-breaker is airtime (k9_r13 hits −17 at 27.1 s vs k7_r14 at 32.8 s), which is correct and defensible — but the PRD frames k7_r14 as merely "competitive but airtime-heavier," when on the boundary-margin axis it is actually *safer* at −17. If the ≥100-seed grid moves k9_r13's −17 to −16 (attack 1), k7_r14 at R3 becomes the better rung-17 code (deeper at modestly more airtime). **Recommend keeping k7_r14 R3 in the confirmation grid as a live alternate for rung 17, not just a "control column."** The PRD already lists it as a control column (§7.1) — elevate it to alternate-for-17.

**3. Control-frame depth — see the key call above. PIN-FIRST.**

**4. 60 s cap + busy-detect — CORRECT and correctly made a HARD prerequisite.** The −20 rung is 45.8 s, so 60 s is the right admitting value (a 30 s cap reaches only −17 — confirmed against `frontier_by_airtime_bracket`). The PRD makes WS6.6 busy-detect a hard Stage-c/d dependency for arming crawl 17/18 + robust establishment on unattended `--serve` (§4.2, §8.2, §8.4 note 2, §9-D) — this is the correct disposition, not a courtesy caveat, and matches the ops-review Tier-2 finding (no busy-detect on any TX decision today). Is 60 s acceptable on a shared band? Only *with* busy-detect gating it, which the PRD requires; unattended without it, no — the PRD says exactly this. Sound.

**5. Ladder append — VERIFIED correct, with two real unbuilt items the PRD correctly flags.** `rate_idx` is 5-bit (`prd_frame_v4.md:133`, append-room to 32), `DEFAULT_LADDER` is 16 rungs (0–8 turbo, 9–15 floor), append at 16/17/18 leaves 13 free, no reorder. `robust_control` = **bit3 genuinely reserved** in ratified v4 (`prd_frame_v4.md:186,273` — "reserved for WS4"). No wire break confirmed. Error-free-floor integration: verified the crawl rungs with `snr_floor_db` + `fer_key=None` fall to the existing error-free test (`rate_control.py:446/487`, `snr4k_db ≥ snr_floor_db + margin`), the FER surface stops at +4 dB (`SNR_GRID_DB[0]`), so no new selector logic is needed — as the PRD claims. **Two genuinely-unbuilt items, both correctly flagged as Stage code items:** (a) the `"robust"` mode + a config type on `OperatingPoint` does **not exist** — `OperatingPoint` today has only `floor_config`/`turbo_config`, `mode ∈ {floor,turbo}`, and `RungLink`/`selectable_rungs` filter on airtime via `CostModel.transmission_s` with **no per-mode branch**; the mode-scoped cap and a `robust_config` (wiring `ConvFloorLink` + split-baud into `RungLink`) are new build work (PRD §4.2/Stage-b acknowledges this). (b) Cold-start bootstrap: confirmed `session_rungs()` sorts by index reverse (`phy.py:94`), so with 16/17/18 admitted, `session_rungs()[0]` becomes rung 18 (45.8 s) — the PRD's §4.2/§8.4-note-4 bootstrap-anchor mechanism is a **design intent that does not exist in code**, correctly flagged as a Stage-c correctness item with a required test. Both correct.

**6. Staged plan (a–e) — sequencing sound except for the §7.3 reorder (attack 3).** b depends on a (append needs the productionized link); c depends on b (control link + bootstrap anchor need the rungs on the ladder); d depends on c; e is correctly gated-separate. Each merge criterion is measurable on an existing harness (campaign re-run for a, `test_phy`/wire round-trip for b, dip-survival wall-clock sim for c, selector + regime tests for d). The one change: **move the §7.3 control-frame-depth measurement from Stage-d up to Stage 0** (attack 3), because Stage-b/c commit ladder and establishment wiring that depend on its outcome. Also: Stage-a's criterion ("reproduces the probe's detect-rate and FER floors on a clean re-run") should specify **at fs=8000** — see the fs note below — since the probe ran at fs=2000.

**7. L192-vs-L96 bootstrap anchor — LEFT OPEN, and it should be, but it does matter for one rung's shipped airtime.** The PRD explicitly leaves L96 as "a build-stage call" (§4.1, §4.2) with L192 as primary. That is a reasonable deferral, but note the data: `SHORT-k9r13-b50-R1-L96` has **FER 0.1 at −11** (`parity_probe_deep.json`) — i.e. the L96 bootstrap variant is *at the ≤0.1 boundary at its own −11 floor*, same fragility as rung 17. L96 saves 4 s of preamble (10.6 s vs 14.6 s) at the cost of a boundary-fragile −11 DATA floor and a shallower detect margin. This only affects the bootstrap-anchor rung, not the deep rungs, so it does not block the build — but the §7.1 confirmation grid should measure the L96 variant's DATA floor at ≥100 seeds before it is chosen as the anchor, and the PRD should say the anchor-preamble choice is gated on that (it currently says "settled by §7" generically). Fine to leave open; flag the boundary.

---

###### Factual errors found (must correct in the PRD before it lands)

1. **§8.3 — preamble-share figures are wrong, and they are quoted in the section arguing for the emitter cross-assert.** The PRD states the split-baud preamble is "**77% of rung 16, 30% of rung 18**." The probe's own `airtime` block (`results/parity_probe.json`) gives **rung 16 (`PAR-k9_r13-b50-R1`) = 55.2%** (8.064/14.604) and **rung 18 (`DEEP-k9r13-b25-R3`) = 17.6%** (8.064/45.804). The 77% figure is the **baud-100 candidate `PAR-k13r12-b100-R1` (76.6%)**, which is *not a shipped rung*. This is the exact "number from one operating point stated for another" error CLAUDE.md's measurement discipline exists to catch — and it appears inside §8.3's argument that the airtime cross-assert must include the preamble. Correct to 55% / 18%. (The *argument* survives — 55% is still a large share worth cross-asserting — but the numbers must be the shipped rungs'.)

2. **§2.1 / §4.1 tables — the "10.6 s with the L96 preamble" airtime for rung 16 is `SHORT-k9r13-b50-R1-L96` = 10.572 s (fine), but its −11 floor is at FER 0.1 (boundary), not stated.** Minor: the tables present L96 as a clean shorter-airtime bootstrap ("det ≥ 0.93 to −17") without noting its *DATA* floor at −11 is FER 0.1 (boundary), i.e. the "−11 dB" for the L96 variant is as fragile as rung 17's −17. Add the FER, per the "no ratio without its operating point" rule.

3. **fs mismatch not disclosed (evidence-class precision).** The parity probe ran at **fs = 2000 Hz** (`meta.fs`), while the deployed floor rungs use fs=4000 (`_floor` in `rate_control.py`) and the SSB chain runs at fs=8000. The FSK floor's `noise_var_for_snr4k` normalizes by `fs/4000` so the SNR@4k figure is defined consistently, and the floor is documented as "fs- and spacing-invariant" — so this is likely benign, but the PRD nowhere states the probe's fs, and Stage-a productionizes into a chain at a different fs. **Add fs=2000 to the evidence provenance and make Stage-a's re-run criterion "at the production fs"** so the fs-invariance is confirmed, not assumed, before the floors are read as shipped.

Non-PRD note (do not fix here, flag for coherence): `par_scorecard.md` dim-4 line 73 (the Fractor cell) still carries the **superseded −11-pin text** ("−17 dB error-free-DATA target is not reachable"), contradicting line 77's corrected parity STATUS. Newest-fact-wins: that cell should be retired to match the STATUS row.

---

###### Required changes, ranked

- **R1 (pin-first, gates the build):** Move the §7.3 control-frame-depth measurement into Stage 0 (with the ≥100-seed confirmation), as a merge criterion before Stage-a code. If the short control frame does not reach −17 @ ≤30 s, the §9-C fallback (session-payload frames on the crawl block) is what ships and the lean control set's depth is documented, not assumed — decide this from the number before wiring establishment-at-depth. (attack 3)
- **R2 (must-fix, correctness — blocks the gate):** Correct §8.3's preamble-share figures to the shipped rungs' measured values (55% rung 16, 18% rung 18); the 77% is the non-shipped baud-100 candidate. (factual error 1)
- **R3 (must-fix):** Name rung 17 (−17, FER exactly 0.1) as the boundary-fragile floor in §7.2, require Stage-b to read the ≥100-seed value, and keep `k7_r14` R3 as a live alternate-for-rung-17 (deeper margin: FER 0.025 @ −17), not merely a control column. (attacks 1, 2)
- **R4 (should-fix):** Disclose the probe's fs=2000 in the evidence provenance and make Stage-a's re-run confirm the floors at the production fs. (factual error 3)
- **R5 (should-fix):** Annotate the L96 bootstrap variant's −11 DATA floor as FER 0.1 (boundary) wherever it appears, and gate the anchor-preamble (L192 vs L96) choice on the ≥100-seed L96 DATA-floor measurement. (attack 7, factual error 2)

**Not changes — verified sound and no action needed:** k9_r13 code identity and the 64× claim (attack 2); the append/wire correctness and bit3 reservation (attack 5); the 60 s cap + busy-detect hard prerequisite (attack 4); the mode-scoped-cap and bootstrap-anchor as correctly-flagged unbuilt Stage items (attack 5); the Chase-on-crawl deferral and control-combining-is-eligibility tightening (§6, verified against `phy.py:56-58` — floor family returns `channel_llr=None`); the staged dependency chain (attack 6, modulo R1).

**Bottom line for the gate:** the design is right — the waveform, the code, the ladder mechanics, and the cost framing all verify against the files. It is **not build-ready as sequenced**: one cheap, disqualifying-if-it-fails measurement (control-frame depth) sits downstream of the two ladder-touching stages that depend on it, and three numbers (preamble share, rung-17 boundary, probe fs) need correcting. Run the §7.3 measurement in Stage 0, apply R2–R5, and this is approve-for-build.

---

### 10.1 Adversarial design review verdict — 2026-08-29 (ESCALATE-TO-OWNER) — RESOLVED 2026-08-30

**Superseded by §10.0 (2026-08-30):** the verdict below escalated the control half because
single-baud C4 could not reach −17 dB moderate and split-baud was unmeasured. The parity probe
(`results/parity_probe.json`) resolved this — option A validated, the winning waveform is
split-baud + k9_r13 rate-1/3 (not C4), and the −17/−20 target is reachable as crawl DATA. The
verdict is retained **verbatim** below as the historical Review step (the discipline's record),
not as an open action. Where it says "single-baud C4," "C2/C3," "escalation," or "settling
measurement decides A/B/C," read §2/§7/§10.0 for the resolved design. R1–R4 were applied at the
time; the numbers they corrected are now themselves superseded by the parity probe. The verbatim
verdict follows:

---

#### Adversarial DESIGN review — WS4 robust-mode PRD (§10.1 gate record, append-ready)

**Reviewer verdict: ESCALATE-TO-OWNER (conditional approve-with-changes on the crawl/data half; the control half's stated acceptance is unreachable single-baud on the channel WS7 grades).**

The design *direction* survives — a non-coherent self-acquiring family for control + crawl is the right copy (VARA FSK-split + Mercury invariant), the ladder append is wire-correct, and C2/C3 genuinely close the envelope hole to −10 dB on the real channels. But the PRD's own smoke data shows the **control waveform (C4) cannot reach the −17 dB moderate establish target that is the entire reason WS4 exists** — and worse, C4 never reaches the §7.2 acceptance FER (≤0.1) on `ccir_moderate` at *any* tested SNR. This forces an owner decision the PRD currently defers into a "conditional escalation" that the evidence says is not conditional. Three factual errors must also be corrected before ratification.

---

##### The load-bearing disposition: C5-split is MANDATORY for the establish target, not conditional

**Attack 1 settled against the PRD's framing.** The PRD ships single-baud and demotes C5-split to "escalation only if §7.2 item 1 fails at −17." Its own evidence already shows item 1 will fail — and by more than the "7 dB miss" the task hypothesized:

| C4 (control) own-acq FER, `ccir_moderate`, 12 seeds | −6 | −10 | −14 | −18 |
|---|---|---|---|---|
| FER | **0.167** | 0.333 | 0.667 | 1.000 |
| detect | 0.833 | 0.750 | 0.417 | 0.083 |

C4's best moderate FER is **0.167 at −6 dB**, and it degrades monotonically with SNR. It **never reaches FER ≤ 0.1 on moderate** at any point in the grid. The §7.2 acceptance is "FER ≤ 0.1 at −17 dB moderate." C4 misses that not by a tunable margin but across the whole axis — the miss is structural on this channel, not a −17-vs-−10 stretch.

**Is this a 12-seed artifact or the waveform floor?** The evidence says waveform, not tuning:
- C4's moderate degradation is *monotone and smooth* (0.167 → 0.333 → 0.667 → 1.0), not the noisy step a seed fluke produces. Its detect rate collapses in lockstep (0.83 → 0.42 → 0.08), so this is an **acquisition-limited** floor: the k61 payload is too short for the FSK acquirer to hold timing/CFO on moderate below ~−6 dB (median timing error jumps to 15 sym at −14, 277 sym at −18).
- Contrast C2/C3 on moderate, which *do* reach FER=0 at −10 with det=1.0 — because their longer payload blocks (972/240 bits) give the receiver far more to integrate. C4's problem is precisely that a *control* frame is short, which is M3b's root cause reappearing on the FSK acquirer.
- This is the split-baud's whole reason to exist: lengthen the *preamble* independently of the short payload. The 4.1 memo named C5-split "the structural answer" for exactly this. The smoke didn't refute that — it measured C5's **RX as broken (det=0.0 everywhere)**, which is a different fact. A broken instrument is not evidence the concept fails.

**Disposition:** For the control duty on moderate, **single-baud C4 is structurally insufficient for the WS7/§7.2 establish target, so fixing C5-split's RX is a mandatory Stage-1 item, not a conditional escalation** — *unless the owner re-scopes the target*. The PRD's §7.3 "trigger" framing understates a result its own data already contains.

**The exact settling measurement (name it in the gate):** In the §7.1 confirmation grid at ≥100 seeds, run **C4 and C5-split (RX repaired) side by side on `ccir_moderate` at −11, −14, −17 dB, own-acquisition, reporting detect-rate and FER separately.** The design's control half is:
- **GO single-baud** iff C4 reaches FER ≤ 0.1 at −17 moderate (the smoke says it will not);
- **GO split-baud** iff C5 reaches FER ≤ 0.1 at −17 moderate and beats C4 by ≥ 3 dB;
- **NO-GO / re-scope** iff *neither* reaches −17 moderate — then the honest envelope is −10 to −12 dB and the −17 par target is unmet by the robust family as designed.

Because C4's detect rate is the limiter (not the code), the discriminating column is **detect-rate vs preamble length at fixed short payload** — that isolates "acquisition floor" from "waveform floor," which is the August lesson the PRD invokes but does not apply to C4 specifically.

##### The owner-decision this forces (attack 1's crisp statement)

The −17 dB moderate establish target is **WS7.1's agreed definition of done** and **WS4.6 acceptance** (`todo` lines 214, 269 — "agreed with the owner up front"). The PRD's shipped single-baud design cannot meet it on the smoke evidence. So the owner must pick, explicitly, before Stage-1 code:

- **(A) Invest in C5-split RX now** (make Stage-1 "split-baud RX plumbing" unconditional, not §7.3-triggered) — pays the 4.5-stage-2 RX-plumbing cost up front, on the bet that a deep baud-24 preamble + short payload reaches −17 moderate. This keeps the par target alive but costs the build the largest single item and rests on an *unmeasured* waveform (C5 has never produced a non-zero detection).
- **(B) Accept a −10…−12 dB establish floor that misses the −17 par target** — ship C2/C3/C4 as measured, close the envelope hole to −10/−12 on moderate (a real gain over −5), and **amend WS7.1's establish row from −17 to the confirmed depth**. This is a documented partial-GO (the PRD's §7.2 "partial-GO" path), but it is a *retreat from the agreed par table* and must be ratified as such, not slipped in as "the escalation didn't trigger."
- **(C) Something else** — e.g. accept −17 on *flutter/AWGN* (where C4 does reach −10 own-acq at det 1.0) while conceding moderate; or drop the control-un-inversion to below −5 dB only (attack 2 of the PRD's own §10.1). The PRD does not cost these.

The PRD as written implies (B) will happen but frames it as a contingency; the evidence makes it the base case. **That reframing is the finding the owner needs.**

---

##### Required changes, ranked

**R1 (must-fix, correctness — blocks the gate). Correct C4's stated floor on moderate; it contradicts the smoke.** §2.1 table, §2.2 shipped-family table, and §5.1 all assign C4 `−10 dB own-acq, det 1.0 (awgn/flutter/moderate)` and `snr_floor_db = −10 dB` on moderate. The smoke shows C4 on moderate is **FER 0.167 at −6, 0.333 at −10, det 0.75 at −10** — no error-free point on moderate at all. C4 reaches −10/det-1.0 only on **awgn and flutter**, never moderate. Since moderate is "P4's establish-floor channel" and the target channel, this is the load-bearing number and it is wrong in three tables. Fix: state C4's moderate floor as "no error-free point measured; FER 0.167 best at −6," and remove the provisional `snr_floor_db=−10` for rung 16 on moderate (§5.1 table row 16).

**R2 (must-fix, correctness — blocks §9-D ratification). The mode-scoping justification rests on a false number.** §4.2 and §10 §9-D argue a *global* 30 s cap "would re-admit some baud-12 floor rungs — e.g. the 54 s 8-FSK rung." Measured through the actual `CostModel` the PRD's cap uses (`selectable_rungs` → `cost.transmission_s`), the **shortest floor rung is rung 9 at 162.1 s**; none is under 30 s (162 / 203 / 324 / … / 5184 s). A global 30 s cap re-admits **zero** floor rungs. The "54 s" figure is a payload-only wall-time from the research memo's asset table (line 113), *not* the airtime `CostModel` charges, and it does not correspond to any ladder rung. **The mode-scoping decision is still correct** (it is cleaner and future-proof against a shorter floor rung), but it must be justified as defence-in-depth, not as "the number would re-admit floor rungs today" — because the number does not. Rewrite §9-D's rationale; the decision stands, the premise is false.

**R3 (must-fix, correctness). Re-trace the establishment-handshake latency; §8.1's cadence defence omits the k240 CONNECT cost.** §8.1 defends the 7.1 s control ACK. But §3-Duty-A / §9-C say CONNECT/CONNECT_ACK carry the session payload and therefore ride the **k240 crawl-deep block (21.4 s each)**, not the 7.1 s k61 frame. So a single clean establishment round trip is **CONNECT (21.4) + turnaround + CONNECT_ACK (21.4) + turnaround ≈ 45 s**; at −12 dB moderate (k240 FER interpolates to ~0.29) with retries it is **~60 s**. That is far outside the incumbent band the PRD invokes elsewhere (PACTOR/VARA establish in a few seconds). The PRD's §8.1 defence ("7.1 s ACK is 25–34% of a crawl burst") is true for *lean* control but **silent on the two frames that actually gate session-open**. State the real establishment latency (§3's own two-block choice makes it 45–60 s), and flag it against WS7.1's "cycle ≤3 s" and the incumbents' establish times. This is a genuine cost the "duty separation" argument hides.

**R4 (should-fix, scope). Drop the crawl-rung provisional `snr_floor_db = −10` from anything the controller reads until §7 confirms it; the smoke resolves it only to the interval (−10, −14).** §5.1 assigns rungs 17/18 `snr_floor_db = −10 dB` "provisional." The smoke tested −6/−10/−14/−18; C2/C3 are FER=0 at −10 and FER≫0 at −14 on moderate, so the true error-free floor is *somewhere in −10…−14, unmeasured*. Declaring −10 as the floor is defensible-conservative (the rung will simply be under-selected), but the PRD must state the floor is **the −10 measured point, not the waveform's true floor**, and that §7's finer grid (−11/−14/−17) is what sets the shipped `snr_floor_db`. Otherwise a build reads −10 as truth and the rung is never selected in the −10…−14 band it may actually serve — the very envelope the PRD exists to fill.

---

##### Attack-list adjudications (with evidence)

**2. Ladder append — CORRECT, verified against code.** `DEFAULT_LADDER` is exactly 16 entries (rungs 0–8 turbo, 9–15 floor). `rate_idx` is 5-bit (`frame.py:250`, `& 0x1F`; `:356` on read) = 32 slots. Append at 16/17/18 reorders nothing and leaves 13 free — accurate. `robust_control` = **bit3 is genuinely reserved** in the ratified frame_v4 PRD (§2.6 capability table + the CONNECT payload spec, `prd_frame_v4.md:186,273`). The "no new wire break beyond v4" claim is **true**. Mode-scoped cap prevents accidental floor-rung re-admission — correct as *policy*, though its stated *reason* is false (R2). One residual to name in the gate: the PRD says robust rungs get a `"robust"` mode flag or reuse `"floor"` mode; `session_rungs`/`selectable_rungs` currently filter on airtime only via `CostModel.transmission_s(i)`, which has **no per-mode branch** — the "per-rung cap keyed on mode" is unbuilt and Stage-3 must add a mode field to `OperatingPoint` and teach `selectable_rungs` a per-mode ceiling. The PRD acknowledges this (§4.2 "grow a per-rung cap"); confirm it is a Stage-3 code item, not an existing capability.

**3. The 7.1 s control cadence — the real problem is the 21.4 s CONNECT, not the 7.1 s ACK. See R3.** The lean-ACK duty-separation argument is sound *for ACKs*. The establishment handshake is the unaddressed cost: ~45–60 s to open a session at −12 dB. This is acceptable *only if* the owner accepts that robust-mode establishment is a slow-path recovery mechanism (you fall to it when the coherent handshake has already failed), not a routine open. The PRD should say that explicitly and keep control **coherent above −5 dB** (the PRD's own §10.1 attack-b), keying the robust waveform only when the coherent CONNECT has failed — otherwise every session eats the robust establishment penalty. Recommend: **make robust control conditional on coherent-establishment failure**, not the default carrier, and record that as a §9 decision.

**4. The 28–31 s unattended key-down on a shared frequency — makes busy-detect (WS6.6) a PREREQUISITE, not a nicety.** The PRD (§8.2) acknowledges the 28 s crawl-fast key-down and says "it raises the busy-channel-courtesy stakes," but stops short. Combined with the ops review's confirmed findings — **no busy-channel detection on any TX decision** and unattended `--serve` keying `CONNECT_ACK` over third-party QSOs (`adversarial_review_2026-08-29.md` Tier-2) — a 28 s unattended crawl key-down on a shared band is a materially larger coexistence footprint than any coherent rung (≤1.7 s emitted). WS6.6 is currently unbuilt (`todo:250`, unchecked). **Flag as a hard dependency:** the crawl rungs must not be armed on an unattended `--serve` station until WS6.6 busy-detect gates their key-down. The PRD should state this as a Stage-4/5 gate, not fold it into "raises the stakes." This is a JA-courtesy/compliance item, and the crawl mode is what escalates it from should to must.

**5. Chase-on-crawl — correctly DEFERRED and NOT smuggled. Verified.** §6.2 correctly cites the 2.x-a finding (`todo:137`): the RESULTS 5/6 two-look figure was measured on the deployed TurboLink/ChaseRx path and does **not** transfer to the rung-8 AdaptiveLink path (0/8 on AWGN even fed 7–8/8). §6.2 correctly notes the floor family returns `channel_llr = None` (verified: `phy.py:56-58` docstring + `_receive_floor` sets no `channel_llr`, so `ChaseRx` takes the None-branch). The PRD's envelope claim rests on **repetition (R=2–4) + ARQ**, which is what the smoke measured — no Chase gain is smuggled in. One tightening: §6.1's claim that CONNECT repeats are "bit-identical by construction and Chase-combinable" is a *structural* claim, correct in principle, but it is **untested on the FSK path** and the FSK path returns no channel LLR — so even bit-identical CONNECT repeats **cannot be Chase-combined today** (no LLR to sum). §6.1 should say "bit-identical, therefore *eligible* for combining once the crawl path produces a channel LLR (Stage-5)" — otherwise it reads as a delivered benefit. Recommend keeping Chase-on-crawl as gated Stage-5 (the PRD's choice) but **weakening §6.1's control-combining language to eligibility, not capability.**

**6. Rate-control integration — mechanism is sound; one real hole.** The error-free-floor path (`rate_control.py:446`: `fer is None → snr4k_db ≥ snr_floor_db + margin`) does extend to the robust rungs with no new selector logic, as claimed — the FER surface stops at +4 dB (`SNR_GRID_DB[0]=4.0`, verified) and robust rungs have `fer_key=None`, so they fall to the error-free floor exactly like the existing floor rungs. `regimes={"slow","fast"}` + no `max_doppler_hz` correctly makes them the fast-fading fallback (WS5.4). **The hole:** the bootstrap/airtime interaction. `session_rungs()` returns rungs "most robust first" and a session opens on `session_rungs()[0]`. With rungs 16/17/18 admitted under a 30 s cap, the **most-robust selectable rung becomes a robust rung** — and the PRD's mitigation (§4.2: "the 7.1 s control rung is the bootstrap anchor, DATA climbs to crawl only after handshake") is a **behaviour that does not exist in `session_rungs` today**. `session_rungs` sorts by index (`reverse=True`), so `[0]` would be rung 18 (crawl-deep, 21.4 s), not rung 16. The PRD needs Stage-3/4 to make the *control* rung the bootstrap anchor explicitly — this is unbuilt and the PRD's §4.2 mitigation is a design intent, not a wired path. Flag as a Stage-4 correctness item with a test: "a cold-start session opens on the 7.1 s control rung, never on a 21–28 s DATA rung."

---

##### The PRD's four open questions, adjudicated

1. **Single-baud vs split-baud (central).** *Split-baud is mandatory for the −17 moderate establish target on the smoke evidence* — see the disposition above. The PRD's "conditional" framing is too weak; C4 never reaches FER≤0.1 on moderate. Escalate to owner: fix C5 RX now (A), accept a −10/−12 floor and amend WS7.1 (B), or re-scope (C).
2. **7.1 s control cadence.** Acceptable *for lean ACKs* only. **Recommend control stays coherent above −5 dB and robust-only on coherent-establishment failure** (the PRD's own attack-b) — the 45–60 s robust establishment latency (R3) makes robust-always a routine tax. Not a redesign; a policy decision to record.
3. **Chase-on-crawl.** Keep as gated Stage-5 (correct), but weaken §6.1's control-combining claim from "combinable" to "eligible once an LLR exists" (attack 5).
4. **rate_idx / wire.** **Confirmed: no wire ratification beyond v4.** 5-bit `rate_idx`, append at 16/17/18, bit3 reserved. Agreed.
5. **Robust-cap value (30 s).** 30 s is defensible for the *band* (incumbents key many seconds at depth), but see attack 4: the value is inseparable from busy-detect. Recommend the owner set the cap **jointly with the WS6.6 busy-detect prerequisite** — 30 s unattended without busy-detect is not shippable regardless of the number. A shorter crawl-fast variant (§11 Q5) helps coexistence but does not remove the busy-detect dependency.

---

##### Factual errors found (cited)

- **§2.1 / §2.2 / §5.1 — C4 moderate floor.** Claims "−10 dB own-acq, det 1.0 (awgn/flutter/moderate)" and `snr_floor_db=−10` on moderate. Smoke (`robust_campaign_smoke.json`, C4 own-acq): moderate FER 0.167 @ −6, 0.333 @ −10, det 0.75 @ −10 — **no error-free point on moderate**. −10/det-1.0 holds only on awgn+flutter. **(R1)**
- **§4.2 / §10 §9-D — "a global 30 s cap would re-admit some baud-12 floor rungs (the 54 s 8-FSK rung)."** Via the actual `CostModel` the cap uses, the shortest floor rung is **162.1 s** (rung 9); none is under 30 s. A global 30 s cap re-admits zero floor rungs. The "54 s" is a payload-only wall-time from the research memo (line 113), not `CostModel` airtime, and matches no ladder rung. Decision stands; premise is false. **(R2)**
- **§8.1 — establishment cadence.** Defends the 7.1 s ACK but omits that §3/§9-C route CONNECT/CONNECT_ACK onto the 21.4 s k240 block, making a clean establishment RT ~45 s (~60 s with retries at −12 dB). **(R3)**
- **Minor, §5.1 header — provisional floors read as −10 for rungs 17/18** when the smoke only bounds them to the (−10, −14) interval; label as "the −10 measured point," not the floor. **(R4)**

---

##### Summary for the gate

**The crawl/data half is approve-with-changes:** C2/C3 genuinely close the envelope hole to −10 dB on moderate/flutter (own-acq, det 1.0), the ladder append is wire-correct and needs no ratification beyond v4, Chase-on-crawl is correctly gated, and the rate-control path extends cleanly — subject to R2/R4 corrections and the Stage-3/4 code items (mode-scoped cap, control-rung bootstrap anchor) being confirmed as unbuilt.

> **Superseded 2026-09-20 — this gate was resolved in favour of fixing C5.** The escalation
> below offered two ways out: repair the split-baud C5 receiver, or retreat to a −10/−12 dB
> floor and amend WS7.1. The repair is what shipped. `arq.rate_control.DEFAULT_LADDER` now
> carries rungs 16/17/18 as `robust-crawl-establish` / `-deep` / `-hold` at **−11 / −17 /
> −20 dB@4k** — the −17 dB moderate establish target the escalation was written about — built
> on `modem.split_baud.SplitBaudLink` (`arq/phy.py`). They are keyable and selectable
> (`selectable_rungs` under the 64 s robust airtime cap) and the control plan uses them
> (`STATUS.md`: CONNECT via rung 18, lean control via rung 17). **So "do not merge Stage-1
> code until the owner rules on it", below, is satisfied and no longer blocks anything** — it
> is left in place because it records why the choice was a genuine owner decision.
>
> What it does *not* certify is the §7.1 confirmation grid at ≥100 seeds, which is a separate
> measurement and is not claimed here.

**The control half must escalate to the owner:** the shipped single-baud C4 waveform cannot meet the −17 dB moderate establish target that is WS7.1's agreed definition of done — and on moderate it reaches no error-free point at any tested SNR. The PRD frames the split-baud fix as a conditional escalation; the evidence makes it either mandatory (fix C5 RX now) or a conceded retreat from the par target (accept a −10/−12 dB floor and amend WS7.1). That choice is a genuine owner decision, and it is the one the PRD currently obscures. **Do not merge Stage-1 code until the owner rules on it and R1–R3 are corrected in the PRD.**

**The single measurement that settles it:** the §7.1 confirmation grid at ≥100 seeds, running **C4 and RX-repaired C5-split side by side on `ccir_moderate` at −11/−14/−17 dB, own-acquisition, detect-rate and FER reported separately** — with detect-rate-vs-preamble-length as the discriminator that separates C4's acquisition floor from any waveform floor.

---

**Disposition of the verdict — original (2026-08-29):** ESCALATE-TO-OWNER surfaced at §10.0 with
the A/B/C choice; the orchestrator ran the §7.3 settling measurement first so the owner decided
on data; Stage-1 build was BLOCKED until the ruling. R1–R4 were applied to the then-current
C2/C3/C4 numbers.

**Resolution (2026-08-30):** the parity probe (`results/parity_probe.json`) settled the
escalation — **option A validated**, and the resolution *changed the waveform family* from
C2/C3/C4 to split-baud + k9_r13 rate-1/3. The R1–R4 corrections were on numbers now themselves
superseded (C4's moderate floor, the −10 crawl points): §2/§4/§5 above carry the parity numbers.
The structural §8.4 notes survive intact (control coherent-above-−5 / robust-on-failure; crawl
17/18 not-armed-unattended-until-WS6.6; §6.1 combining → eligibility; cold-start opens on the
shallow crawl rung). Build unblocked.

---

## 11. Open questions — post-resolution status

The escalation is resolved (§10.0). What remains are the confirmation, one genuinely open
measurement, and the owner-adjacent ladder ratifications — recorded so a later session does not
re-litigate the settled parts.

1. **[SETTLED → parity probe] The waveform and the establish target.** Resolved: split-baud L192
   + k9_r13 rate-1/3 + repetition reaches −17 @ ≤30 s, −20 @ ≤60 s on moderate (40 seeds). The
   pre-probe "single-baud vs split-baud / −17-vs-−10" question is closed; the C2/C3/C4 family and
   the −11 pin are superseded.

2. **[SETTLED → pinned] Control-frame decode depth.** MEASURED (§7.3,
   `results/control_frame_depth.json`, 100-seed + 200-seed boundary): lean control k61 clears −17
   on rung-17; the full k144 CONNECT clears −17/−20 only on rung-18 (its *size* is the limiter, not
   its shortness — M3b does not recur). Resolved by the §9-C option-1 routing (deep CONNECT on
   rung-18). The former "one honest gap" is closed.

3. **[CONFIRM → ≥100 seeds] The shipped `snr_floor_db`.** The −11/−17/−20 floors are 40-seed
   decision-grade; the ≥100-seed confirmation (§7.1) sets the final values. **Rung 17's −17 is
   boundary-fragile** (FER exactly 0.1 at 40 seeds, R3) and the **L96 anchor's −11 is likewise on
   the boundary** (R5) — both could shift a grid step at ≥100 seeds; `k7_r14` R3 is the live
   alternate for rung 17 (§9-B). The disproving bar: shallower than −15 dB re-scopes the design
   (§7.4).

4. **[SETTLED → append, confirmed] rate_idx / wire (§9-A).** Append within v4's 5-bit `rate_idx`
   at 16/17/18, no reorder, no wire ratification beyond v4. `robust_control` bit3 genuinely
   reserved in the ratified frame_v4 PRD. **No wire break beyond v4 — confirmed.** (Option 3, a
   lean callsign-less deep-CONNECT variant, *would* be a wire change — deferred, §9-C.)

5. **[OWNER, jointly with WS6.6 — revisitable] Robust-cap value = 64 s.** The deep CONNECT on
   rung-18 (b25, k144) is ~63 s (§7.3), so the cap is **64 s**, up from the 60 s an earlier draft
   set for the 46 s crawl-hold DATA frame. Inseparable from the WS6.6 busy-detect prerequisite: a
   27–63 s unattended key-down without busy-detect is not shippable regardless of the number
   (§4.2, §8.2). **Flag for owner:** the 60→64 s bump is revisitable — option 2 (§9-C) keeps a
   30 s cap by accepting a −14 dB rung-17 establishment floor instead of routing deep. The owner
   sets the cap jointly with the busy-detect gate.

6. **[SETTLED → robust-on-failure; revisitable cadence] Establishment latency.** The deep CONNECT
   is ~63 s (rung-18), so a deep establishment round trip is ~130 s. Settled: control stays
   coherent above −5 dB and keys the robust waveform only on coherent-establishment failure (§8.4
   note 1) — a slow-path recovery mechanism, not a routine open; steady-state runs on the faster
   rung-17. **Flag for owner:** the slow one-time deep-establishment cadence is revisitable (option
   2/3, §9-C).

7. **[SETTLED → gated Stage e, not needed for the shipped floors] Chase-on-crawl.** Gated,
   deferred; the −17/−20 floors rest on the frontier's repetition lever (R1/R3) + ARQ, not on
   Chase. §6.1's control-combining language is eligibility, not capability.

---

## Sources

The parity design: `results/parity_probe.json` (+ `_refine`, `_deep`),
`scripts/run_robust_mode_campaign.py` (`--parity`, `parity_candidates`/`run_parity`,
`SplitBaudOTALink`), git `1613e58`. The control-frame pin (§7.3):
`results/control_frame_depth.json` (100-seed grid + 200-seed boundary confirm). Superseded predecessors:
`results/robust_settling_grid.json` (the −11 pin), `results/robust_campaign_smoke.json` (the 4.2
smoke, C1–C5). Winning code: `fec.convolutional.STANDARD_POLYS` (`k9_r13` = K=9 rate-1/3),
`modem/conv_floor_link.py`. Par framing: [`par_scorecard.md`](par_scorecard.md) dim-4/4b.
Incumbent numbers: [`prior_art_arq.md`](prior_art_arq.md),
[`incumbent_curves.md`](incumbent_curves.md). All Fractor figures:
[`docs/RESULTS.md`](../RESULTS.md). The 4.1 research: [`research_robust_mode.md`](research_robust_mode.md).
Wire format: [`prd_frame_v4.md`](prd_frame_v4.md) (bit3 `robust_control` reserved). Ladder +
append rule: `arq/rate_control.py`, `arq/phy.py:47,67-94`, `STATUS.md:175`. M3b / M4 / M8:
[`prd_turn_protocol.md`](prd_turn_protocol.md). Strategic gaps:
[`adversarial_review_2026-08-29.md`](adversarial_review_2026-08-29.md) Tier-1. Chase-transfer
caveat: `todo_from_review_2026-08-29.md` §2.x-a.
