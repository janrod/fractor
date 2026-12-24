# Capability audit — what Fractor can demonstrate vs what its link can select

**Date:** 2026-08-26. **Method:** every number below was re-derived this session from code or
a fresh measurement, not copied from another document. Where a figure comes from an earlier
bench it is labelled as such.

This audit was commissioned because the project's throughput story had drifted: the headline
figure, the rate ladder, and the delivered goodput turned out to be three different numbers
that had never been reconciled.

## 1. The headline capabilities are not selectable — and that is mostly correct

Fractor is known for two figures. The adaptive rate controller can select neither.

| Headline | Produced by | In `DEFAULT_LADDER`? |
|---|---|---|
| **7881 bps** speed ceiling | 64-QAM r3/4 on the purpose-built QC-LDPC, lean framing | **No.** Every ladder rung is rate-1/2; the ladder tops at 16-QAM |
| **−30 dB** deep floor | K=15 rate-1/2 convolutional + BFSK + R=96 | **No.** The ladder's floor mode bottoms at −26 dB |

The first instinct — that this is an oversight, and joining them up is a cheap win — is
**wrong**, and this audit's main contribution is having tested it rather than acted on it.

`scripts/run_ceiling_fading_validation.py` measures the ceiling rungs on a real Watterson
channel at N=16, the same standard the existing rungs were gated on. The lean-framing rungs
the ladder excludes were re-measured on the **good** (0.5 ms / 0.1 Hz) profile:

| rung | bps | error-free floor (SNR@4k) |
|---|---|---|
| 16-QAM r1/2 punctured to 3/5 — *the current ladder top, as control* | 4344 | **+15.8 dB** |
| 16-QAM r3/4 | 5554 | +17.8 dB, with a non-monotonic tail |
| 64-QAM r1/2 | 5254 | **never error-free** on a +7.8…+23.8 dB sweep |
| 64-QAM r2/3 | 7005 | **never** |
| 64-QAM r3/4 | 7881 | **never** — FER 0.25 at +23.8 dB |

Two things follow. The control rung reproduced its tabulated 16.0 dB floor to 0.2 dB, so
**the ladder is honest about itself.** And the 64-QAM rungs do not hold on a fading channel
at any SNR swept, so **excluding them was right.** The deep floor is the same story from the
other end: −30 dB costs R=96 repetition at 0.06 bps, which is 4.5 hours for one k=972 frame —
unusable for a live link, as the field log already concluded at 655 s/frame.

`RESULTS.md` describes this as the top rungs keeping "a small outage tail". At N=16 on the
*good* channel, 64-QAM r3/4 sits at FER 0.25–0.56 from +13.8 dB upward. That is not a small
tail, and the wording is corrected there.

## 1b. What is real underneath it — the selection criterion

The ladder picks *the fastest rung whose **error-free** floor the channel clears*. The
throughput-optimal rule is *the fastest rung by **expected delivered goodput***, which can
favour a rung that fails a quarter of the time. Charging every retransmission its full
airtime under the M1 cost model, on the good channel:

| SNR@4k | ladder top (4344) | best available | gain |
|---|---|---|---|
| +15.8 dB | 2231 bps | 16-QAM r3/4 — 2907 | **1.30×** |
| +17.8 dB | 2092 bps | 16-QAM r3/4 — 3101 | **1.48×** |
| +19.8 dB | 2231 bps | 64-QAM r2/3 — 3189 | 1.43× |
| +23.8 dB | 2231 bps | 16-QAM r3/4 — 3101 | 1.39× |

(delivered payload bps at W=8, retransmissions charged.)

So the error-free criterion forfeits roughly **1.3–1.5× on a good channel above +15 dB**, and
16-QAM r3/4 is the consistent winner. That is a real gain and it is the criterion, not the
ladder's contents, that forfeits it.

Every incumbent gear-shifts on delivery rather than on a guaranteed-error-free threshold:
PACTOR's speed levels, VARA's `ACK2`/`ACK3` (received-and-go-faster / go-slower), and
Mercury's outer-loop link adaptation, whose stated rationale is that closing the loop on
observed delivery "stops the mode ladder oscillating on a fading path"
([`docs/reference/prior_art_arq.md`](../reference/prior_art_arq.md)).

**Superseded (2026-08-26) — the campaign ran and the criterion shipped.** This section called
the estimate not yet actionable and asked for a larger campaign;
`scripts/run_goodput_selection_campaign.py` ran it at 256 blocks per point with common random
numbers across rungs and a paired bootstrap. `RateController(criterion="goodput")` is the
result. Three corrections to what is written above:

- The gain **holds on `moderate`**, which N=16 could not resolve: 1.18–1.65× across +4…+14 dB,
  P(gain ≥ 1.15×) ≥ 89% at every point in that span.
- The consistent winner on `good` is 16-QAM r3/4, as this audit guessed — but 64-QAM **never**
  wins on delivered goodput at any SNR on either profile, so the ×1.81 raw-rate prize does not
  survive its frame-error rate. The table above, built on N=16, has 64-QAM r2/3 winning at
  +19.8 dB; at N=256 it does not.
- The mechanism is not the one this section describes. Changing the criterion **while holding
  the ladder and the Doppler gate fixed is worth 1.00× above +14 dB.** The gain comes from
  admitting rungs the error-free rule structurally cannot — 16-QAM r3/4, which reaches FER 0 at
  no SNR, and the lean rungs on `moderate`, which the Doppler gate excludes for exactly that
  reason. The Doppler gate is the error-free criterion wearing a different hat.

Numbers and reproduction: [`RESULTS.md`](../RESULTS.md).

## 2. The peer comparison, done fairly

An earlier draft of this comparison put Fractor's *fading* throughput against VARA's
*best-case* figure. That was wrong in our disfavour. PACTOR-4's published 5512 bps is itself
an AWGN number at +17 dB (`design.md` §4.1), so the like-for-like comparison is:

| | raw bps | conditions | bandwidth | bps/Hz |
|---|---|---|---|---|
| PACTOR-4 | 5512 | AWGN @ +17 dB | ~2400 Hz | 2.30 |
| **Fractor** | **7881** | AWGN @ +15.8 dB | **3088 Hz** (measured, −26 dB) | **2.55** |
| VARA HF | 7536 net | best case | 2400 Hz | 3.14 |

So **the claim to match or beat PACTOR-4 on raw AWGN throughput holds, including per-Hz and
at lower SNR.** Against VARA we are behind per-Hz — but VARA is OFDM, which `design.md` §4
rejected deliberately on SCS's subcarrier-outage argument. That is a strategy fork to be
argued on its merits, not a defect to be fixed.

Neither comparison is settled on a *fading* channel, because neither PACTOR-4 nor VARA
publishes fading throughput in a form we can use. The head-to-head measurement over Watterson
playback (open in [`docs/archive/adversarial_review.md`](adversarial_review.md)) remains the only thing
that would settle it.

## 3. What the ladder delivers on fading — measured fresh

`run_qam_ladder.py --blocks 8`, real Watterson:

| | good | moderate |
|---|---|---|
| 16-QAM | 2657 bps, error-free ≥ +14 dB | 2519 bps, error-free ≥ +12 dB |
| 8-PSK | 2144 bps, ≥ +8 dB | 2032 bps, ≥ +10 dB |
| QPSK | 1531 bps, ≥ +4 dB | 1447 bps, ≥ +4 dB |

Consistent with the ladder's own `turbo-16qam-2757bps @ 12 dB`. The ladder is honest about
itself; it is simply short of what the PHY has been shown to do.

## 4. Bandwidth — measured, not derived from the formula

Welch PSD of a real 20 000-symbol 16-QAM frame through `PassbandModem`:

| measure | value |
|---|---|
| −26 dB bandwidth (the convention VARA and ARDOP quote) | **3088 Hz** |
| 99% power bandwidth | 2789 Hz |
| −3 dB bandwidth | 2320 Hz |
| power outside a typical rig's 300–2700 Hz passband | **6.5%** |

The formula figure `Rs(1+β)` = 3240 Hz nominally places the band at −120 … 3120 Hz, i.e. the
lower edge falls below DC. In practice the rig's audio filter removes it, at a cost nobody has
measured. Reducing the RRC roll-off is the obvious lever and costs no throughput.

## 5. The hardware-class caveat

From the two-Pi sound-card bench ([`bench_results/audio_bench_2026-08-20.md`](../bench_results/audio_bench_2026-08-20.md)):
**64-QAM r2/3 and r3/4 fail on the $3 USB codecs** (BER 0.11–0.20), attributed to the cards'
phase noise / EVM rather than a modem fault — 64-QAM r1/2 decodes bit-exact through the same
path. On the HackRF RF bench, 64-QAM r3/4 does decode, at 5644 bps.

So **"Raspberry Pi + $3 sound card" and the top speed figure cannot be quoted together**, and
the rate ladder has no concept of hardware class with which to express the difference. Any
ceiling rung added to the ladder needs that gate, or the controller will select a rung the
user's hardware cannot carry.

## 6. Delivered goodput

Measured in M1 of [`docs/reference/prd_turn_protocol.md`](../reference/prd_turn_protocol.md) with the corrected airtime
cost model: stop-and-wait delivers **203–450 bps**, with 27–59% of airtime spent turning the
link around. See [`RESULTS.md`](../RESULTS.md). The 3164 bps two-Pi figure is a *single-frame raw*
rate including the acquisition preamble — not delivered goodput, and not comparable to it.

## 7. Levers

| | lever | effect | kind | state |
|---|---|---|---|---|
| L2 | Windowed turn protocol | delivered goodput ×4.3, on any rung | build | scoped, M1 done |
| L5 | Wire `fec/harq.py` into the retransmit path | recovers outage-riding frames instead of discarding them | integration | not started |
| L1′ | Select on expected delivered goodput, not error-free floor | ~1.3–1.5× above +15 dB on a good channel | controller logic | **needs a much bigger measurement** |
| L4 | Reduce RRC roll-off | 3088 → ~2760 Hz, no throughput cost | one constant + a sweep | not started |
| L6 | Pilot density on the safe framing | unknown | research | `design.md` notes MIL-STD serial tone pays ~50% training, so our 29% may already be good |
| — | ~~Add the ceiling rungs to the error-free ladder~~ | **killed by §1** — they do not hold on fading | — | measured and rejected |
| L7 | OFDM | matches VARA per-Hz | strategy reversal | abandons the project's core bet |

L5 deserves a note. `RESULTS.md` says the higher rungs "are ARQ-recovered, exactly as
PACTOR-4's speed levels are" — but `ArqSession` discards a failed frame and retransmits it
from scratch. `fec/harq.py` exists, is validated, describes itself as "the soft form of
PACTOR's Memory ARQ", and has never been called by the session layer. **The recovery
mechanism the results claim is not implemented.** Mercury reports Chase combining taking
0/130 frames to 61/130 at the fading cliff, so this is the mechanism that would make
outage-riding rungs pay — and it is the prerequisite for L1′ rather than an alternative
to it.

## 8. Recommendation

**Build L2 (the windowed turn protocol). Do not touch the ladder yet.**

This audit was commissioned to check whether the link layer was the right thing to build, and
it started by arguing the opposite — that joining the demonstrated PHY capability to the
controller was a cheaper, larger win. That argument is now measured and dead: the ceiling
rungs do not survive fading, and the ladder was right to exclude them.

What survived is narrower and pointed the other way. The link layer's ×4.3 applies to
*whatever* rung is selected, so it is independent of every open question above — it is the
only lever on this list that cannot be invalidated by a later measurement. The criterion
change (L1′) is real but rests on N=16 data that is too noisy on the channel that matters,
and it needs HARQ (L5) underneath it to be worth having.

Order: **L2**, then L5, then L4 (nearly free), then a proper measurement campaign for L1′.

The audit's other product is a correction list, since three documents overstate what the
adaptive link can deliver: `RESULTS.md`'s "small outage tail" and "ARQ-recovered",
`docs/reference/comparison.md`'s landscape table, and the absence anywhere of the bandwidth figure.
