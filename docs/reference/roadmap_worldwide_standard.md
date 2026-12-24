# Path to a worldwide standard

Written 2026-09-21, the day the waveform first crossed the ionosphere and the day
we found it is illegal in the USA. Those two facts belong in the same document:
one says the physics works, the other says the *packaging* does not travel.

Status lives in [`../ARCHITECTURE.md`](../ARCHITECTURE.md); the alpha's scope in
[`alpha_v0.1_spec.md`](alpha_v0.1_spec.md); the open inventory in
[`open_workstreams_2026-09-21.md`](open_workstreams_2026-09-21.md). This is the
ordering argument that ties them together.

## The reframing that matters

**The bandwidth question is not a compliance patch. It is the standardization
decision, and it has a deadline that is not ours to move.**

Waveform geometry — symbol rate, roll-off — is the one parameter that *cannot*
change after adoption. Every deployed station, every published `sim` figure, every
interoperating implementation is downstream of it. Change it before release and
the cost is a corpus re-measurement. Change it after and the cost is a fork.

So the sequencing is forced: **freeze the waveform first, and do it against the
strictest rule we intend to live under, not the local one.**

## Phase 0 — Freeze the waveform (blocks everything below)

The strictest rules that matter, and what they *measure*:

| regime | measures | limit |
|---|---|---|
| USA, 47 CFR §97.3(a)(8) + §97.307(f) | **−26 dB width** | **2800 Hz** (160–10 m) |
| IARU Region 1 band plan (voluntary) | occupied | 2700 Hz |
| Japan, 電波法施行規則 | **99% power** | 3000 Hz |

Measured on the audio each geometry produces:

| geometry | −26 dB | 99% | clears all three? | PAPR | rate |
|---|---|---|---|---|---|
| **2400 baud, β 0.35 (shipped)** | 3082 | 2796 | **no — USA −282** | 6.93 | — |
| 2400 baud, β 0.15 | 2742 | 2510 | USA yes, R1 marginal | 9.29 | 0% |
| **2000 baud, β 0.35** | **2648** | ~2330 | **YES, all three** | **6.82** | **−16.7%** |
| 2000 baud, β 0.25 | 2461 | — | yes, wide margin | 7.77 | −16.7% |

**Recommendation: 2000 baud at the shipped β = 0.35.** Three arguments:

1. **It is the only measured option that clears every rule**, including IARU R1's
   voluntary 2700 Hz, with 152 Hz of margin against the one that is law.
2. **The roll-off lever partially defeats itself.** Lower β raises PAPR (+2.4 dB),
   which raises PA intermodulation, which *widens the transmitted* emission. You
   narrow the ideal waveform and broaden the real one. The rate lever has no such
   feedback and measured *lower* PAPR than shipped.
3. **It is not purely a throughput loss.** SNR@4k is referenced to 4 kHz, so
   concentrating the same power into less bandwidth raises Es/N0 by
   10·log10(2400/2000) = **+0.79 dB**. The trade is −16.7% rate for ~+0.8 dB of
   sensitivity — close to a wash on this project's headline claim, the −20 dB
   floor, and a gain on the deepest rungs. **This is arithmetic and must be
   measured**, but it changes the sign of the argument.

Work this phase:

* **P0.1** Owner gate on the geometry ([`decision_occupied_bandwidth_2026-09-21.md`](decision_occupied_bandwidth_2026-09-21.md)).
* **P0.2** Measure the emission **through a PA**, not the generated audio — the rule
  is about the transmitted signal. `out_of_band_excess` + the KiwiSDR fan-out do
  this today; compare both geometries.
* **P0.3** Regenerate the corpus: FER surface, goodput curves, frame airtimes,
  acquisition timing, par scorecard. **This is the expensive part and the reason
  to do it now rather than after anyone deploys.**
* **P0.4** Re-validate the crawl rungs' floors — the on-air result (floors hold to
  ~2 dB, slightly conservative) is the baseline to reproduce.

## Phase 1 — Legal everywhere, provably

Until 2026-10-17 the repo knew one jurisdiction. `radio/band_plan.py` was honest about it —
the table is literally `JA_SEGMENTS` — but the prose was not, and that is exactly
how a 282 Hz violation stood for a month. Since then `--jurisdiction` adds the USA, Canada,
Australia and Germany (`radio/jurisdictions.py`, from the survey under P1.1).

* **P1.1** Survey what each major regulator **measures**, not just its limit (first pass 2026-10-17:
  [`jurisdiction_survey_2026-10-17.md`](jurisdiction_survey_2026-10-17.md)):
  Ofcom (UK), ISED (Canada), ACMA (Australia), CEPT/national (EU), plus the
  ITU-region allocations. The failure mode is assuming they all mean the same
  thing by "bandwidth"; JA and the USA already do not.
* **P1.2** Generalise `band_plan` from `JA_SEGMENTS` to a **region-parameterised**
  table, with the measurement convention as a field, not an assumption.
* **P1.3** Publish the **emission designator** so operators can declare it.
* **P1.4** State explicitly in the spec that compression is **published and
  therefore not "obscuring the meaning"** (FCC §97.113(a)(4) and its equivalents).
  A standard that leaves this implicit invites a regulator to decide it.
* **P1.5** Callsign identification: confirm the protocol's CONNECT identity meets
  the periodic-ID rules in each target jurisdiction, or document the operator's
  obligation.
* **P1.6** Re-verify every published channel per region. **One was already wrong**:
  17 m sat at 18.110 MHz — legal in Japan, 3 kHz past the end of the US data
  segment. Moved to 18.090 and now tested against both.

## Phase 2 — A specification someone else can implement

A standard is not a standard until a second implementation exists that was written
from the document, not the source.

* **P2.1** Golden test vectors: known bits → known symbols → known audio, per rung.
* **P2.2** A conformance suite a third party can run against their implementation.
* **P2.3** Spec review for completeness — the README's frame v4 section is good, but
  "good enough to re-implement from" is a different bar and has never been tested.
* **P2.4** Governance: how the spec versions, who decides, what the compatibility
  promise is. `rate_idx` is a 5-bit field with 19 of 32 rungs used — the headroom
  exists; the policy does not.

## Phase 3 — Prove the link, not just the waveform

From [`open_workstreams_2026-09-21.md`](open_workstreams_2026-09-21.md); ordered by
what unblocks the most.

* **P3.1 — The 6 m two-station field day (IC-7300 ↔ FTX-1F).** The highest-value
  radio work available. It answers what a receive-only KiwiSDR fan-out
  *structurally cannot*: two-way ARQ, turn-taking, SACK, clean close, and the
  **multi-frame burst**, which needs a coherent rung and therefore the strong short
  path 6 m gives. **6 m is exempt from the FCC cap (160–10 m), so it can run at
  shipped parameters before Phase 0 lands.**
* **P3.2** Two-way ARQ over an ionospheric path — alpha blocker 2; needs a second
  transmitting station.
* **P3.3** Real-time envelope on named hardware — alpha blocker 3. The Pi anchor is
  currently **4.8× apart** from its own measurement and cannot carry a decision.
* **P3.4** Delay spread (§7.3) — no radio needed; blocked on tooling, because the
  extractor expects 2400 Bd coherent symbols and the rungs that close are
  split-baud at 4 kHz. **Note this is entangled with Phase 0**: change the symbol
  rate and the extractor's assumption changes with it.
* **P3.5** The `prd_hamlib_rig.md` §5 kill-9 test — a *safety* property (does a
  hard-killed station latch PTT?) that has never been run.

## Phase 4 — Release

* **P4.1** Alpha, scoped honestly. If Phase 0 has not landed, the alpha is
  **jurisdiction-scoped** and says so in the README's first screen — not in a
  footnote.
* **P4.2** Worldwide channel list, per-region verified (P1.6).
* **P4.3** Operator documentation that does not assume the devlog, including the
  antenna guidance the 2026-09-21 campaign earned: a 1.4 m 0.13 λ loaded whip
  reaches the crawl rungs and nothing else.

## What I would not do

* **Do not narrow by roll-off to avoid the corpus re-measurement.** It buys US
  legality at the cost of 2.4 dB PAPR, and the IMD feedback means the transmitted
  emission may not narrow as much as the generated one. Paying in link margin to
  avoid paying in effort is the wrong currency for a protocol whose headline is a
  sensitivity floor.
* **Do not ship an alpha worldwide before Phase 0.** Every station deployed on the
  2400-baud geometry is a station that has to be re-flashed or forked.
* **Do not treat IARU R1's 2700 Hz as optional just because it is voluntary.** A
  protocol that asks operators to exceed their own region's band plan will not be
  adopted in that region, whatever its legality.
