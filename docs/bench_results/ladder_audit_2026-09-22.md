# Ladder audit — how many of the nineteen rungs earn their place (2026-09-22)

WS-P foundations. An audit with recommendations, not a build: `arq/rate_control.py` and
`arq/phy.py` were read-only for this work, and **every ladder change below is framed as a
recommendation for an owner gate**. Harness: `scripts/run_ladder_audit.py` (+ its test),
which reads the shipped ladder and writes nothing back.

Evidence classes are per figure. Nothing here is `real-HF`.

---

## The headline

**Eleven of the nineteen rungs earn their place. Eight do not.**

| | Rungs | Verdict |
|---|---|---|
| Earn it | 0, 2, 3, 4, 5, 6, 7, 8, 16, 17, 18 | selected somewhere on the measured surfaces, or structurally required (rung 8 is the cold-start anchor) |
| Do not | **9, 10, 11, 12, 13, 14, 15** | the whole non-coherent FSK floor family — recommend **retire in place** |
| Do not | **1** | `turbo-good-16qam-r35-4344bps` — never the argmax anywhere, in either regime, with the airtime caps removed |

Rung 1 is a new finding and is the one the commissioning brief did not suspect. Rungs 2 and
5, which the brief did suspect, both earn their place: rung 2 is the argmax at 28 of the 490 coherent-surface
points and rung 5 is the argmax on `poor` and `flutter` above +13 dB@4k, where the Doppler
gate locks the lean rungs out.

---

## 1. The floor family, rungs 9–15 — retire, and the cap is not what stands in the way

### The four independent grounds

**(a) No plausible cap admits them.** The shallowest, rung 9, emits a 162.13 s frame against
`MAX_FRAME_AIRTIME_S = 15.0` — 10.8× over. The deepest, rung 15, emits 5184.13 s: 86 minutes
of key-down for 972 bits. `MAX_FRAME_AIRTIME_S` has no derivation anywhere in the repo (§5),
so it *is* a free parameter — but raising it does not rescue this family, and treating the
cap as the obstacle would be the wrong diagnosis.

**(b) A re-cut is geometrically impossible at this family's own geometry.** The family's only
airtime lever at a fixed (m, baud, code) is the repetition factor R, and `fec.ldpc.LDPCCode.
from_802_11n` takes a rate and no length, so n = 1944 is the one block it has. R = 1 at
m = 16 is therefore the shortest frame it can emit at all: **40.5 s of payload plus 8.0 s of
L=96 acquisition preamble = 48.5 s**, at 24 bps. No cap below ~49 s admits any floor rung
whatsoever. Anything shorter is a new code or a higher baud — a build, not a re-cut. That
route was explored and taken already: raising the baud is what produced the split-baud crawl
family, rungs 16/17/18 (`docs/reference/research_robust_mode.md` §3, which names the same
conclusion: "what is missing is a shorter block that fits under a relaxed but finite
robust-mode cap"). `sim`, `scripts/run_ladder_audit.py --cap-sweep`.

**(c) Their declared floors are genie-sync, and the discount is ~6 dB.** Measured with real
timing + CFO acquisition, 60 frames/point on flutter (`run_floor_ota_validation.py`, recorded
in `docs/archive/adversarial_review.md`, 2026-08-24): rung 11's declared −20 dB@4k is **92%
FER** (55/60); its error-free self-acquiring floor is ≈−14 dB and its ARQ-usable (~20% FER)
floor ≈−18 dB. `par_scorecard.md` dimension 4b already carries the same ≈−17/−18 dB figure
for the family. Applying a 6 dB discount, the family's self-acquiring span is
**−12…−20 dB@4k**, not −18…−26. Evidence class `passband-sim`.

**(d) The crawl family already covers that span, with own acquisition, at 4–113× shorter
frames.** Side by side, floor rungs at their acquisition-corrected depth against the crawl
rungs at their own-acquisition ≥100-seed floors (`prd_robust_mode.md` §7.1):

| Floor rung | declared | self-acq ≈ | frame | 100 B msg | Crawl rung at the same depth | own-acq floor | frame | 100 B msg |
|---|---|---|---|---|---|---|---|---|
| 9 `floor-6.0bps` | −18 | −12 | 162.1 s | 162 s | 16 `robust-crawl-establish` | −11 | 14.6 s | 131 s |
| 10 `floor-4.8bps` | −19 | −13 | 202.6 s | 203 s | 16 | −11 | 14.6 s | 131 s |
| 11 `floor-3.0bps` | −20 | **−14 (measured)** | 324.1 s | 324 s | 17 `robust-crawl-deep` | −17 | 27.1 s | 244 s |
| 12 `floor-1.5bps` | −21 | −15 | 648.1 s | 648 s | 17 | −17 | 27.1 s | 244 s |
| 13 `floor-0.75bps` | −23 | −17 | 1296.1 s | 1296 s | 17 | −17 | 27.1 s | 244 s |
| 14 `floor-0.375bps` | −25 | −19 | 2592.1 s | 2592 s | 18 `robust-crawl-hold` | −20 | 45.8 s | 412 s |
| 15 `floor-0.19bps` | −26 | −20 | 5184.1 s | 5184 s | 18 | −20 | 45.8 s | 412 s |

"100 B msg" is the airtime to deliver an 800-bit message at FER 0, frames × `rung_airtime_s`
(`sim`). Corrected for acquisition, **every floor rung is matched or beaten by a crawl rung on
depth and on delivery time at once** — rung 11 by 3 dB and 1.33×, rung 15 by 0 dB and 12.6×.

### What the selector says, and why it does not rescue them

Swept over both shipped FER surfaces — 245 SNR points on a 0.25 dB grid from −35 to +26 dB@4k,
four (channel, Doppler) pairs, both fading regimes, **airtime caps removed** — the
unrestricted goodput controller *does* pick rungs 9–15, at 678 of 1960 points, all below
−17 dB@4k (`run_ladder_audit.py --argmax`, `sim`). That is not evidence they earn their place.
It is evidence the pricing is asymmetric: a floor rung has no measured FER curve, so
`RateController.goodput_bps` prices it by the floor rule — a step function derived from a
**genie-sync** measurement — while the crawl rungs are priced on curves measured with **own
acquisition**. Remove that asymmetry and the preference goes with it.

Even taking the asymmetric pricing at face value, rung 9 delivers **2.99 bps per key-down**
against crawl rung 16's **3.18 bps** peak (`good` and `moderate`, FER from the shipped
surfaces): it is never faster, and it keys for 162 s instead of 14.6 s.

### A model-vs-emitter drift found on the way

Every floor rung declares less airtime than it emits. `CostModel` charges the 0.128 s
*coherent* acquisition preamble, but `FloorOTALink` emits a 96-symbol FSK preamble — 8.0 s at
this family's 12 baud — plus 0.4 s of keying brackets:

| rung | declared `frame_airtime_s` | emitted | gap |
|---|---|---|---|
| 9 | 162.128 s | 170.230 s | +8.102 s (+5.00%) |
| 10 | 202.628 s | 210.690 s | +8.062 s (+3.98%) |
| 11 | 324.128 s | 332.068 s | +7.940 s (+2.45%) |
| 16/17/18 | 14.604 / 27.084 / 45.804 s | identical | 0.000 s |

`arq/rate_control.py` already flags the question ("whether a self-acquiring FSK frame should
be charged the coherent preamble at all is a separate modelling question, flagged not answered
here") without answering it; this is the answer and the size of it. It changes no verdict —
none of these rungs is selectable — but it is exactly the drift class `CLAUDE.md`'s
measurement discipline was written after, and it would be load-bearing the moment one were
wired. Pinned by `test_every_floor_rung_declares_less_airtime_than_it_emits`.

### Recommendation for an owner gate

**Retire rungs 9–15 in place — mark, do not delete.** `rate_idx` is a 5-bit wire field and
STATUS's rule is "append, never reorder"; deleting seven entries renumbers 16/17/18 and breaks
the wire. Keep the indices as inert placeholders, exclude them from selection explicitly
rather than by an airtime accident, and append the new mid-ladder family at 19+ (indices 19–31
are free — 13 slots, no pressure to reuse 9–15, and reusing them would make one `rate_idx`
mean two different waveforms across versions).

**Reopening condition**, recorded so the retirement is not permanent by default: a floor rung
returns to the ladder if and only if it is re-measured **with its own acquisition** and beats
the crawl rung at the same depth on delivered goodput per key-down. That is the same shape as
the `wide-16qam-r45/r56/r78` reopening condition (`CLAUDE.md` master plan item 4).

### What the "−26 dB floor" claim becomes

Retiring 9–15 costs **0 dB of live capability**: the deepest selectable rung is crawl rung 18
at −20 dB@4k either way. What it removes is the appearance that −26 dB is selectable. The
claim should be restated wherever it appears, in three tiers:

- **Live usable floor: −20 dB@4k** — crawl rung 18, own acquisition, ≥100 seeds, 45.8 s frame,
  2.56 bps (`prd_robust_mode.md` §7.1, `sim`).
- **PHY-demonstrable, genie-sync: −26 dB@4k** — `FloorLink` BFSK R=32, no live path.
- **PHY-demonstrable, genie-sync: −30 dB@4k** — `ConvFloorLink` K=15 R=96, not on the ladder
  at all (`scripts/tests/reachability.py`).

Places to edit in the same commit as any gate: `README.md:499` ("ladder to −30 dB at
fractional bps"), `docs/RESULTS.md:366` (the low-SNR-floor row), `docs/ARCHITECTURE.md:304`
("non-coherent FSK floor to −26 dB"), and `docs/reference/par_scorecard.md:116`, whose
"−26 dB@4k **selectable**" is already wrong today — `arq.phy.selectable_rungs()` excludes
every rung that figure comes from.

---

## 2. What a floor-family rung constrained to ≤ T seconds actually looks like

The commissioning hypothesis was that an 11× shorter frame costs 10·log₁₀(11) ≈ 10.4 dB and
lands rung 9 near −7.6 dB@4k, inside the −1…−11 dB hole. The arithmetic is right; the
conclusion is not, for two reasons.

**The exchange rate is measured, and the arithmetic holds.** Sweeping m=16 at R = 4, 2, 1
through the real `FloorLink` on `ccir_flutter`, genie sync, 32 frames/point, 0.5 dB grid
(`run_ladder_audit.py --verify`, `sim`):

Frame errors out of 32 per point, `ccir_flutter`, genie sync:

| SNR@4k | R=4 — 161.8 s, 6.0 bps (= rung 9) | R=2 — 80.9 s, 12.0 bps | R=1 — 40.5 s, 24.0 bps |
|---|---|---|---|
| −20.5 | 32 | 32 | 32 |
| −20.0 | 32 | 32 | 32 |
| −19.5 | 26 | 32 | 32 |
| −19.0 | 5 | 32 | 32 |
| **−18.5** | **0** | 32 | 32 |
| −18.0 | 0 | 32 | 32 |
| −17.5 | 0 | 32 | 32 |
| −17.0 | 0 | 12 | 32 |
| **−16.5** | 0 | **0** | 32 |
| −15.0 | 0 | 0 | 32 |
| −14.5 | 0 | 0 | 29 |
| −14.0 | 0 | 0 | 24 |
| −13.5 | 0 | 0 | 6 |
| −13.0 | 0 | 0 | 1 |
| **−12.5** | 0 | 0 | **0** |

(−16.0 and −15.5 omitted from the table; both are 0/32/32 and are in the JSON.)

| | R=4 | R=2 | R=1 | arithmetic |
|---|---|---|---|---|
| error-free floor | −18.5 | −16.5 | −12.5 | — |
| shift vs R=4 | 0.00 | +2.00 | **+6.00** | **+3.01 / +6.02** |
| 50% FER | −19.26 | −17.10 | −13.78 | — |
| shift vs R=4 | 0.00 | +2.16 | +5.48 | +3.01 / +6.02 |

At the error-free point the 4× shortening costs **6.00 dB against 6.02 predicted** — the
arithmetic holds to 0.02 dB over the full 4× range. At the 50% point it costs 5.48 dB, 0.54 dB
*less* than predicted, because the shorter frame's waterfall is shallower. Two by-products
worth recording: rung 9's shipped −18.0 dB floor **reproduces independently** (0/32 at
−18.5 dB, so the shipped value is 0.5 dB conservative), and the intermediate R=2 step is
+2.00 dB against +3.01 predicted — so the arithmetic is not uniformly accurate in the middle
even though it is at the ends, and a re-cut prediction should be quoted with that spread.

The arithmetic is also calibrated against the shipped ladder's own step: rung 9 → rung 10 is
a 1.25× longer frame for a declared 1.0 dB, against 0.97 dB predicted
(`test_recut_arithmetic_matches_the_ladders_own_measured_step`, 0.05 dB tolerance).

**But R < 1 does not exist.** Sweeping the cap as a free parameter and asking what re-cut it
would buy (`--cap-sweep`, arithmetic only, an upper bound on depth):

| cap (s) | shortening | cost (dB) | bps | predicted floor | implied R | verdict |
|---|---|---|---|---|---|---|
| 10 | 16.2× | 12.10 | 97.3 | −5.90 | 0.25 | impossible |
| **15** | 10.8× | 10.34 | 64.9 | **−7.66** | 0.37 | **impossible** |
| 20 | 8.1× | 9.09 | 48.6 | −8.91 | 0.49 | impossible |
| 30 | 5.4× | 7.33 | 32.4 | −10.67 | 0.74 | impossible |
| 45 | 3.6× | 5.57 | 21.6 | −12.43 | 1.11 | below the hole |
| 49 | 3.3× | 5.20 | 19.9 | −12.80 | 1.21 | below the hole |
| 60 | 2.7× | 4.32 | 16.2 | −13.68 | 1.48 | below the hole |
| 90 | 1.8× | 2.56 | 10.8 | −15.44 | 2.22 | below the hole |
| 120 | 1.35× | 1.31 | 8.1 | −16.69 | 2.96 | below the hole |
| 162 | 1.0× | 0.00 | 6.0 | −18.00 | 4.00 | rung 9 itself |

So the answer to "what would a floor-family rung look like at ≤ 15 s" is: **it would not
exist.** The shortest realisable one is R = 1 at m = 16 — 48.5 s emitted, 24 bps, **measured
error-free at −12.5 dB@4k genie** (0/32, `ccir_flutter`) and therefore ≈−6.5 dB
self-acquiring at the family's ~6 dB discount. On the genie figure it lands just below the
−1…−11 dB hole; on the honest one, above it. Either way crawl rung 16 beats it on depth, on
frame length and on delivered goodput at once (−11 dB own-acquisition, 15.4 bps, 14.6 s). The
cap choice decides nothing here, which is why "raise the cap" is the wrong lever for this
family.

The brief's ≈−7.6 dB estimate at 64.9 bps was arithmetically correct and physically
unreachable: it requires R = 0.37.

For the mid-ladder band the brief is chasing, the relevant comparison is not this family at
all: `run_midladder_rungs.py`'s spread-BPSK candidates are 437/233/121 bps at −1/−2/−4 dB@4k
in 3.1/5.1/9.0 s frames (`docs/reference/runbook_morning_2026-09-22.md`), one to two orders of
magnitude faster than anything the floor family can put in a short frame.

---

## 3. Rung 1, and the rungs that survive the same test

Swept over both surfaces, 1960 (SNR, path, regime) points, airtime caps removed
(`--argmax`, `sim`, burst 16):

| # | rung | unrestricted wins /1960 | session wins /1960 | surface argmax /980 | where it wins |
|---|---|---|---|---|---|
| 0 | `turbo-good-16qam-r34-5554bps` | 94 | 94 | 94 | good +13.75…+26, moderate +15.25…+26 |
| **1** | **`turbo-good-16qam-r35-4344bps`** | **0** | **0** | **0** | **nowhere** |
| 2 | `turbo-good-16qam-3703bps` | 28 | 28 | 28 | good +10.50…+13.50, moderate +11.50…+15.00 |
| 3 | `turbo-good-8psk-2901bps` | 33 | 33 | 33 | good +6.75…+10.25, moderate +7.00…+11.25 |
| 4 | `turbo-good-qpsk-1984bps` | 23 | 23 | 23 | good/moderate +4.00…+6.75 |
| 5 | `turbo-16qam-2757bps` | 106 | 106 | 0 | poor and flutter +13.00…+26.00 |
| 6 | `turbo-8psk-2184bps` | 32 | 32 | 0 | poor and flutter +9.00…+12.75 |
| 7 | `turbo-qpsk-1523bps` | 56 | 56 | 0 | all four paths +3.00…+8.75 |
| 8 | `turbo-bpsk-803bps` | 32 | 32 | 0 | all four paths +1.00…+2.75 |
| 9–15 | the floor family | 678 | **0** | 0 | −35.00…−7.50, on the pricing asymmetry above |
| 16 | `robust-crawl-establish` | 792 | 880 | 464 | −13.50…+26 depending on path |
| 17 | `robust-crawl-deep` | 0 | 134 | 67 | only once 16 is unavailable |
| 18 | `robust-crawl-hold` | 86 | 542 | 271 | −26.25…−19.25 |

The two selector columns count all 1960 points; the bare-surface column counts 980, because a
curve is regime-independent and is scored once. It is also guarded below +4 dB@4k: there a
coherent curve is a clamp, not a measurement, and an all-zero row like `wide-qpsk-r12` would
otherwise read FER 0.0 at −35 dB and collect 670 fictional wins — the same artefact
`RateController._priced_on_curve` guards (review 2026-08-29 T6). The crawl grid reaches FER
1.0 on every rung, so its bottom clamp is measured and needs no guard.

Three findings.

**Rung 1 is dominated and should be retired.** It is 16-QAM rate-3/5 at 3620.1 bps with a
+16.0 dB floor, sitting between rung 0 (4628.6 bps, goodput-crossover +12.0) and rung 2
(3085.7 bps, +12.0). Rung 0 is the argmax from +13.75 dB on `good` and +15.25 on `moderate`,
and rung 2 holds everything below that, so rung 1's whole +16-and-up territory is already
rung 0's. Its Shannon efficiency says the same thing from the other side: **23.0% against
rung 0's 37.7% and rung 2's 25.1%** (§4). It is the only rung on the ladder that nothing
selects anywhere, under any pricing, with the caps removed.

**Rungs 5, 6 and 7 are not dominated — the brief's hypothesis about rung 5 is wrong.** They
carry no measured FER curve on `poor` or `flutter` (the coherent surface has only `good` and
`moderate`), so the "surface argmax" column reads 0 for all three. But on `poor` and `flutter`
the Doppler gate locks out the lean rungs and these are what remain: rung 5 is the argmax at
106 points, rung 6 at 32, rung 7 at 56. The declared-floor comparison the brief started from
(rung 5 at +12 dB / 2298 bps against rung 0 at +12 dB / 4629 bps) is a like-for-unlike
comparison: different `fer_key`, different equalizer geometry, and a Doppler gate on one and
not the other.

**Rung 17 never wins with the full ladder available, only once rung 16 is out of reach.** It
takes 134 session-ladder points and 0 unrestricted ones, because unrestricted the floor rungs
outscore it below −17 dB on the asymmetric pricing described in §1. With those retired, rung
17's 134 points are its own. It earns its place; the zero is an artefact of the same pricing
asymmetry, and this is the clearest single illustration of why that asymmetry should not be
left in place alongside a retirement.

---

## 4. Ladder-wide efficiency

Each rung's information rate as a share of Shannon capacity **in its own occupied bandwidth
at its declared floor**. Bandwidth is the measured −26 dB width of continuously modulated
audio — the VARA/ARDOP convention, and the one 47 CFR §97.3(a)(8) defines amateur bandwidth
by — measured over 20 000 symbols, never off one keyed burst (`modem.spectrum`; `CLAUDE.md`,
open questions). The floors are SNR@4k, so the in-band SNR is `floor + 10·log₁₀(4000/B)` and
the capacity is `B·log₂(1 + snr_B)`. The convention is pinned by reproducing PACTOR-4's single
published point: 5512 bps @ +17 dB AWGN in 2400 Hz = **35.9%**
(`test_shannon_convention_reproduces_pactor4`).

Evidence class `sim` for the rates and floors, `passband-sim` for the bandwidths (measured off
emitted audio, not from `symbol_rate·(1+β)`).

| # | rung | mode | info bps | floor dB@4k | frame s | B(−26 dB) | B(99%) | bps/Hz | **Shannon** |
|---|---|---|---|---|---|---|---|---|---|
| 0 | `turbo-good-16qam-r34-5554bps` | turbo | 4628.6 | +12.0 | 0.34 | 2648 | 2336 | 1.748 | **37.7%** |
| 1 | `turbo-good-16qam-r35-4344bps` | turbo | 3620.1 | +16.0 | 0.40 | 2648 | 2341 | 1.367 | 23.0% |
| 2 | `turbo-good-16qam-3703bps` | turbo | 3085.7 | +12.0 | 0.44 | 2648 | 2344 | 1.165 | 25.1% |
| 3 | `turbo-good-8psk-2901bps` | turbo | 2417.9 | +6.0 | 0.53 | 2648 | 2342 | 0.913 | 32.5% |
| 4 | `turbo-good-qpsk-1984bps` | turbo | 1653.1 | +3.0 | 0.72 | 2648 | 2337 | 0.624 | 31.1% |
| 5 | `turbo-16qam-2757bps` | turbo | 2297.9 | +12.0 | 0.55 | 2625 | 2340 | 0.875 | 18.8% |
| 6 | `turbo-8psk-2184bps` | turbo | 1820.2 | +8.0 | 0.66 | 2625 | 2343 | 0.693 | 20.3% |
| 7 | `turbo-qpsk-1523bps` | turbo | 1268.9 | +2.0 | 0.89 | 2637 | 2348 | 0.481 | 27.2% |
| 8 | `turbo-bpsk-803bps` | turbo | 669.4 | 0.0 | 1.58 | 2648 | 2344 | 0.253 | 19.0% |
| 9 | `floor-6.0bps` | floor | 6.0 | −18.0 | 162.13 | 1273 | 749 | 0.005 | 6.7% |
| 10 | `floor-4.8bps` | floor | 4.8 | −19.0 | 202.63 | 1237 | 751 | 0.004 | 6.7% |
| 11 | `floor-3.0bps` | floor | 3.0 | −20.0 | 324.13 | 901 | 431 | 0.003 | 5.3% |
| 12 | `floor-1.5bps` | floor | 1.5 | −21.0 | 648.13 | 240 | 300 | 0.006 | 3.5% |
| 13 | `floor-0.75bps` | floor | 0.75 | −23.0 | 1296.13 | 240 | 300 | 0.003 | 2.7% |
| 14 | `floor-0.375bps` | floor | 0.375 | −25.0 | 2592.13 | 265 | 300 | 0.001 | 2.1% |
| 15 | `floor-0.19bps` | floor | 0.1875 | −26.0 | 5184.13 | 265 | 300 | 0.001 | **1.3%** |
| 16 | `robust-crawl-establish` | robust | 15.38 | −11.0 | 14.60 | 595 | 949 | 0.026 | 4.2% |
| 17 | `robust-crawl-deep` | robust | 5.13 | −17.0 | 27.08 | 550 | 921 | 0.009 | 4.8% |
| 18 | `robust-crawl-hold` | robust | 2.56 | −20.0 | 45.80 | 286 | 391 | 0.009 | 4.7% |
| — | PACTOR-4 (their-spec) | — | 5512 | +17.0 | — | 2400 | — | 2.297 | 35.9% |

Four things this table says that the ladder does not say elsewhere.

**Rung 0 is at PACTOR-4's spectral efficiency, 37.7% against 35.9%, and it is the only rung
that is.** The rest of the coherent family runs 18.8–32.5%. That is consistent with
`par_scorecard.md` dimension 2's *delivered* figure (22.5% against 35.9%) — this table prices
the raw rung at its declared floor, which is the more generous of the two conventions, so the
two are measuring different things and both should be quoted with their convention.

**The moderate-safe rungs cost 6–13 points of efficiency against their lean twins at the same
constellation**: rung 5 at 18.8% against rung 2's 25.1%, rung 6 at 20.3% against rung 3's
32.5%. That is the price of dense pilots plus the safe framing, and it is the quantity any
future pilot-density work should be measured in.

**Crawl rung 17 measures 550 Hz at −26 dB**, a figure not previously published; rungs 16 and
18 reproduce the shipped 595 and 286 Hz exactly. All three are comfortably inside every
narrow-band segment, and the whole crawl family runs 4.2–4.8% of Shannon — the deliberate
price of depth.

**The floor family is more spectrally efficient than the crawl family at comparable depth
(6.7% at rung 9 against 4.2% at rung 16) and it does not matter**, because the efficiency is
bought with a 11× longer key-down and a genie receiver. It is worth recording as the honest
measure of what the crawl re-cut cost: about 2.5 points of Shannon efficiency, for an 11×
shorter frame and an acquisition that actually works.

---

## 5. `MAX_FRAME_AIRTIME_S = 15.0` has never been derived — what should set it

The comment at `arq/phy.py:68-75` justifies *having* a cap (the 0.19 bps rung keys for 5184 s
and rate control bootstraps at the most robust point, so an unbounded controller opens every
CONNECT there) and never the value. Every other reference cites it — `prd_turn_protocol.md`,
`prd_robust_mode.md`, `run_robust_mode_campaign.py`. Its sibling
`MAX_ROBUST_FRAME_AIRTIME_S = 64.0` *is* derived ("admits the ~63 s deep CONNECT with a thin
margin"). 15.0 is a round number.

It also has an undeclared twin. `TurnConfig.max_burst_s = 15.0` is the *key-down* airtime
budget, the same number in a second place, with no cross-reference and no derivation of its
own. In practice the two bind at opposite ends of the session ladder (`sim`):

| rung | frame s | frames by the 15 s budget | 16-frame cap | binding | key-down s |
|---|---|---|---|---|---|
| 0 | 0.34 | 44 | 16 | frames | 5.17 |
| 5 | 0.55 | 27 | 16 | frames | 6.90 |
| 8 (anchor) | 1.58 | 9 | 16 | **airtime** | 13.20 |
| 16 | 14.60 | 1 | 1 | airtime | 14.60 |
| 18 | 45.80 | 1 | 1 | airtime | **45.80** |

So the longest key-down the shipped station emits is 45.80 s at rung 18 — **3.05× the nominal
15 s budget**, admitted only because `_max_frames` floors at one frame. The budget is already
being overrun by design, and nothing says by how much it may be.

Five candidate constraints could set the cap. Each implies a different number, and they do not
agree.

| # | Constraint | What it implies | Status |
|---|---|---|---|
| 1 | **ARQ latency** — a frame is the granularity of feedback, and a retransmission doubles it | VARA's DATA block is 5225 ms and PACTOR's cycle 1.25 s (`incumbent_curves.md`, `their-spec`). Latency parity with VARA sets the cap near **5 s**; with PACTOR, near **1.25 s**. Our 15 s is 2.9× VARA's | measurable today, not measured |
| 2 | **PA duty cycle / thermal** — the one genuinely physical constraint | Manufacturers state duty as a *ratio over a window*, not a maximum single key-down, and half-duplex turn-taking already supplies the receive half. It bounds sustained keyed fraction, not frame length, so it implies **no tight cap** — but it does imply a stated duty budget the ladder currently does not have | needs the owner's rig documentation; nothing in-repo |
| 3 | **Estimator tracking across the frame** | Coherence time is 1/f_d: 10 s at 0.1 Hz, 2 s at 0.5 Hz, 0.2 s at 5 Hz, and 49% of daylight channel-time sits above 0.5 Hz (`sounding_diurnal_2026-09-19.md`). This implies a **Doppler-dependent bound, not a constant** — which `TurnSession._max_frames` already computes for burst size via `_BURST_COHERENCE_TIMES / f_d` | in flight — the WS-P sync-loss work |
| 4 | **Busy-channel courtesy and operator interruptibility** | A listener on a shared channel must be able to tell it is busy, and must not have to wait unreasonably to use it. No number here: the tolerable wait is an operating convention this repo has never measured, and it is offered as a **hypothesis** that it is the implicit reason 15.0 was chosen, since it is the only candidate whose plausible range brackets it | never stated; tied to the WS6.6 busy-detect dependency `arq/phy.py` already gestures at |
| 5 | **Frame length vs time diversity** | Cuts the other way. Measured here: within the floor family on 10 Hz flutter, 4× the airtime buys **6.00 dB** at the error-free point and 5.48 dB at 50% FER (32 frames/point, genie sync, `sim`). Longer is monotonically deeper, so this implies **no cap at all** below where (3) bites | measured in §2 |

### Recommendation for an owner gate

One number is doing two jobs and should be split, and neither job is "frame length":

- A **key-down budget**, set by channel courtesy and interruptibility (candidate 4) with the
  PA duty budget (candidate 2) as a second, separately stated constraint. That budget belongs
  on the *transmission*, which is what `TurnConfig.max_burst_s` already is.
  `MAX_FRAME_AIRTIME_S` is its per-frame shadow and should be defined as such — one named
  constant, two consumers — so the two 15.0s cannot drift apart. Today they are unrelated
  literals.
- A **turn-latency budget**, set by candidate 1, which is the quantity the incumbents actually
  hold fixed and the one this ladder has no constant for at all.

Whatever value the gate picks, **the deep end needs the budget stated as a ratio it may
exceed, not a number it silently overruns**: rung 18 already keys 3.05× the nominal budget,
and that is a design choice nobody has written down.

---

## 6. What the 135× frame-duration spread costs

Measured across the shipped ladder (`sim`):

| scope | range | spread |
|---|---|---|
| coherent family, rungs 0–8 | 0.338 – 1.580 s | **4.67×** |
| session ladder (0–8, 16–18) | 0.338 – 45.804 s | **135.5×** |
| all nineteen rungs | 0.338 – 5184.128 s | 15 338× |
| key-down, session ladder, after burst sizing | 4.42 – 45.80 s | 10.4× |
| VARA HF, all eleven levels | 5.225 s | **1.0×** |
| PACTOR-4, all speed levels | 1.25 s cycle | **1.0×** |

The spread is not a mistake and it is not free, and the two halves of that sentence apply to
different parts of the ladder.

**What it buys: the span, and only at the deep end.** A fixed 5.2 s block at 2648 Hz cannot
reach −20 dB@4k — at rung 18's 2.56 bps that block would carry 13 information bits. The
crawl family's depth *is* its duration; §2 measures the exchange rate at 6.00 dB per 4× of
airtime on flutter (error-free point; 5.48 dB at 50% FER). Holding duration fixed, as both
incumbents do, means giving up the deep end, which is what they do — PACTOR-4 bottoms near
−20 dB, VARA near −20 gauge (`their-spec` / estimated, `par_scorecard.md` dim. 4b). The 135×
is the price of the one claim an open protocol can make that they cannot.

**What it costs: five compensation mechanisms whose entire job is to undo it.** All five exist
in the shipped code and none would exist at a fixed duration:

1. `arq/phy.MAX_FRAME_AIRTIME_S` **and** `MAX_ROBUST_FRAME_AIRTIME_S` — two mode-scoped caps,
   needed only because duration varies by family.
2. `TurnConfig.cold_start_frame_airtime_s` — added because pricing a cold-start window at the
   anchor's frame airtime "priced every window of the session at 94.8 s/frame" (2026-09-05 P0
   review, must-fix 2).
3. `TurnConfig.burst_airtime_pricing` (`"widen"` vs `"tx_rung"`) — a whole configuration axis
   for *which rung's* frame prices a burst; the in-code note records that using the anchor's
   overstates the burst by 11× at rung 0.
4. `RungLink.burst_frame_period_s` / the receiver slot count — needed because a burst's frames
   are not standalone airtimes; sizing a span in standalone airtimes lost the `end_of_turn`
   frame of an 11-frame rung-5 burst on air (`ws2_on_air_2026-09-14.md`).
5. `AdaptiveLink.rung_worst_frame_airtime_s` — the listen-window twin of (3).

**And a residual the compensation does not remove.** After burst sizing, the key-down still
spans 4.42–45.80 s across the session ladder — **10.4×**, against 1.0× for both incumbents.
Every listen window, recovery timeout, busy-detect threshold and turnaround budget must span
that range, and each is a place a wrong constant has already cost a defect.

**Where the spread is actually questionable is the middle, not the ends.** The coherent family
alone spans 4.67×, and that is a framing choice rather than a physics one: rung 0 already
carries k=1458 where rungs 1–8 carry 972, precisely to narrow this. Equalising frame
*duration* inside the coherent family means choosing k ∝ `info_bps`, which the fixed LDPC
block lengths make awkward but not impossible.

### Recommendation for an owner gate

Do not chase a single fixed duration across the ladder — it would cost the deep end, which is
the differentiator. Instead make the existing structure explicit: **a nominal frame duration
per family**, declared on the family rather than emergent from its rate, with the coherent
family's 4.67× spread as the first candidate to narrow. Then mechanisms 2–5 above can be
written against a declared per-family constant instead of re-deriving a per-rung airtime at
five call sites.

---

## Reproduce

```
python scripts/run_ladder_audit.py --facts --argmax --recut --cap-sweep
python scripts/run_ladder_audit.py --verify --frames 32 --jobs 4 --profile flutter \
       --snr-lo -20.5 --snr-hi -12.5 --snr-step 0.5
pytest scripts/tests/test_run_ladder_audit.py
```

Timings are ratios on this platform, not budgets (`CLAUDE.md`): the non-`--verify` modes are
seconds; the flutter exchange-rate sweep is ~15 minutes at `--jobs 4` on an Apple-silicon
laptop with BLAS threads pinned.
