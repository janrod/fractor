# Plan: on par with the incumbents, and legal worldwide

Written 2026-09-21. Two goals that look independent and are not: the compliance
fix costs throughput, and the throughput levers all gate on the same missing
prerequisite. Doing them in the wrong order wastes both.

Companions: [`decision_occupied_bandwidth_2026-09-21.md`](decision_occupied_bandwidth_2026-09-21.md)
(the geometry decision, measured), [`roadmap_worldwide_standard.md`](roadmap_worldwide_standard.md)
(the ordering argument), [`open_workstreams_2026-09-21.md`](open_workstreams_2026-09-21.md)
(everything else open).

## Where we actually stand

Spectral efficiency is the only fair comparison, because bandwidth is the thing
regulators cap and the thing we have been quietly spending more of than anyone
else.

| system | bps | BW (−26 dB) | **bps/Hz** |
|---|---|---|---|
| **Fractor deployable (rung 0)** | 5554 | 3082 | **1.80** |
| Fractor PHY ceiling (64-QAM, sim) | 7881 | 3082 | 2.56 |
| **PACTOR-4** (coded raw) | 7500 | 2400 | **3.12** |
| VARA standard | 7050 | 2300 | 3.07 |
| VARA tactical | 8489 | 2750 | 3.09 |

**We are at 58% of PACTOR-4's spectral efficiency, while using 1.28× its
bandwidth** — and over the US legal limit doing it. The par claims in
`par_scorecard.md` are flattered by spectrum nobody else takes.

The gap decomposes into two halves, and they have very different prices:

* **1.80 → 2.56 bps/Hz** — our own framing, pilot and preamble overhead. Costs no
  SNR to recover. **Mostly already built or already measured.**
* **2.56 → 3.12 bps/Hz** — the modulation/coding ceiling. Real engineering.

## The levers, ranked by gain per unit of work

| # | lever | state | gain | gated on |
|---|---|---|---|---|
| **L1** | **Amortise the preamble across a burst** | **built** (`max_burst_frames=64`), never worked on air | preamble 32% → 8% at burst 4; **2.48 → 3.36 bps/Hz** | a coherent rung closing on air |
| ~~L2~~ | ~~Ship a **64-QAM** rung~~ **WITHDRAWN 2026-09-21** — `RESULTS.md:248` measured 64-QAM as never winning on delivered goodput at any SNR on either profile. It was never a lever. | — | — | — |
| ~~L3~~ | ~~Ship wide-16qam-r4/5, r5/6, r7/8~~ **WITHDRAWN 2026-09-21** — these were shipped as rungs 19/20/21 on 2026-09-07 and **reverted after 0/6 sessions delivered at +22 dB** against 6/6 without them (`STATUS.md:314-336`). They are the goodput argmax on the surface and lose through the deployed chain; that gap is the finding, not the rungs. | — | — | — |
| ~~L2 (original text, kept for the record)~~ | Ship a **64-QAM** rung | **measured** (`lean-64qam-r12/r23/r34` in the surface); **no ladder rung flies 64-QAM** | 2.10 → 2.56 bps/Hz | owner gate + regenerated surface |
| **L3** | Ship **wide-16qam-r4/5, r5/6, r7/8** | **measured** (surface keys exist); `run_highrate_wide_rungs.py` calls them "the goodput winners on good at high SNR" — 5863/6171/6480 bps | 1.80 → 2.10 bps/Hz | owner gate; they are `goodput_only` (never error-free on fading) |
| **L4** | Pilot density | `_turbo_good` is 12/96 (11%); the moderate rungs are 20/68 (**29%**) | unquantified | measurement |

**Twelve surface keys are measured and used by no rung — and an audit on
2026-09-21 found ALL TWELVE are measured losers.** The earlier claim here that
they were "the cheapest throughput on the table" was wrong: five are superseded
by their own `wide-*` twins, three are condemned 64-QAM, three were shipped and
reverted, and one was always a control. There is no free throughput in that set.
The real lever is L1, which is not a rung at all.

**L1 is the big one and it is not new code.** The preamble is 32% of a top-rung
frame; a burst of four makes it 8%. Projected from CLAUDE.md's own figure, not
measured as burst goodput — the measured burst result is `arq/turn.py`'s 2.16–3.32×
over stop-and-wait.

## The prerequisite all three share

**L1, L2 and L3 are all coherent-rung levers, and no coherent rung has ever closed
over the air.** On 20 m this station measures −9…−22 dB against a coherent family
that needs 0…+16 dB. The KiwiSDR fan-out cannot help: it is receive-only, so it
can never exercise a burst, an ACK or a turn.

**The 6 m two-station field day (IC-7300 ↔ FTX-1F) is therefore on the critical
path for par, not merely for orchestration.** A short strong path is the only way
to put a coherent rung on air, and 6 m is **exempt from the FCC's 2.8 kHz cap**
(which runs 160 m–10 m), so it can run at shipped parameters today, before any of
Track A lands.

## The plan

### Track A — compliance (blocking for release, not for the field day)

* **A1** Narrow to **2000 baud, β 0.35 unchanged**. Measured: −16.7% rate,
  **+0.69 dB** sensitivity, 2648 Hz at −26 dB — clears the USA (2800), IARU R1
  (2700) and Japan (3000) at once.
* **A2** Revisit `OTALinkConfig.ls`. CFO capture is `symbol_rate/(2·ls)`: ±75 →
  **±62.5 Hz** at ls=16, against a modelled **±150 Hz** dial offset the docstring
  already calls inadequate. This is design work, not a rescale.
* **A3** Regenerate the coherent FER surface (**240 points × 512 blocks**) and the
  9 coherent floors. **Scope note: the crawl rungs are 286–595 Hz at −26 dB —
  legal everywhere, untouched, and every 2026-09-21 on-air result survives.**
* **A4** Region-parameterise `band_plan` (today it is `JA_SEGMENTS` plus a US
  segment test in `test_channels.py`).
* **A5** Measure the emission **through the PA**, not the generated audio.

### Track B — par (throughput)

* **B1** Fly a coherent rung on air — **the 6 m field day**. Unblocks L1/L2/L3.
* **B2** Exercise the **multi-frame burst** there (L1). This is the single biggest
  spectral-efficiency win and it is already implemented.
* **B3** Owner gate + ship the **measured** high-rate rungs (L3), then 64-QAM (L2).
  Both need the surface regenerating anyway under A3 — **do them in the same
  compute run**, not a second one.
* **B4** Quantify the pilot-density cost (L4) on the moderate rungs.

### Track C — honesty in the meantime

* **C1** Restate every par claim in **bps/Hz**, not bps. `par_scorecard.md`
  dimension 2 currently compares rates at unequal bandwidth.
* **C2** Say in the README that the deployable is at ~58% of PACTOR-4's spectral
  efficiency today. It is the number a reader would want and we have never printed
  it.

## Sequencing, and the one thing that would waste work

**Do A3 and B3 in the same compute run.** The surface has to be regenerated for the
symbol-rate change regardless; regenerating it *without* adding the high-rate and
64-QAM rungs means doing 240 points twice.

**Do B1 before A1.** The field day needs no compliance work (6 m is exempt), it
unblocks the largest lever, and what it learns about burst behaviour on a real path
should inform the framing decisions in B2–B4 before they are frozen into a
regenerated surface.

## What par actually requires, stated plainly

Reaching 3.12 bps/Hz needs **narrowing + 64-QAM + a burst of 4 or more**, which
projects to **3.36 bps/Hz (108% of PACTOR-4)**. Every component exists. None of it
has been shown to work over an ionospheric path, and the top rungs need +15…+20 dB
that HF rarely offers — so par at the *ceiling* is a claim about good channels, and
Fractor's actual differentiator remains the **depth** (−20 dB floor, −30 dB crawl),
where the incumbents do not compete at all.
