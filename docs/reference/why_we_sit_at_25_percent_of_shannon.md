# Why the ladder sits at ~25% of Shannon, and what G1 would actually require

**Analysis, 2026-09-23.** Sources: the shipped `arq.fer_surface` (C2-regenerated, 2000 Bd),
`DEFAULT_LADDER`, and `run_ladder_profile`'s bandwidths. No new measurement — this is
arithmetic on numbers already in the repo, which is why it should have been done sooner.

## The observation

The shape table is flat at **21–25% of Shannon across +4…+26 dB**, and CLAUDE.md calls that
"a uniform shortfall, which points at something structural rather than at any one rung". That
is right, but the flatness has been read as one phenomenon when it is two, and the headline
number is partly an artefact of how floors are declared.

## First: the ladder declares floors under two different criteria

The crawl rungs 16–18 declare theirs at **FER ≤ 0.10**. The coherent rungs are
`goodput_only` with no error-free floor, so theirs sit wherever goodput still wins. Scored
both ways on `ccir_moderate`:

| rung | declared floor | FER there | % Shannon | FER ≤ 0.10 at | % Shannon |
|---|---|---|---|---|---|
| 0 (16-QAM r3/4) | +12.0 | **0.38** | 37.7% | +17.5 | **27.2%** |
| 2 (16-QAM r1/2) | +12.0 | 0.11 | 25.1% | +12.5 | 24.3% |
| 3 (8-PSK r1/2) | +6.0 | 0.30 | 32.5% | +9.0 | 24.7% |
| 4 (QPSK r1/2) | +3.0 | 0.13 | 31.1% | +5.0 | 24.7% |

**Under one consistent criterion the coherent rungs converge to 24.3–27.2%** — three
constellations, two code rates, a 12 dB span of floors, and they land within 3 points of each
other. Rung 0's headline 37.7% is not superior efficiency; it is the credit for declaring a
floor where 38% of frames fail.

That convergence is the finding. It is not a property of any rung, so no rung can fix it.

## Second: where the capacity goes

Rung 0 at four SNRs, as a fraction of Shannon in its own 2648 Hz:

| SNR | Shannon | 16-QAM cap | +code r3/4 | +pilots | +framing | +FER |
|---|---|---|---|---|---|---|
| +12 | 12288 | 65.1% | 48.8% | 43.4% | 37.7% | 23.4% |
| +16 | 15713 | 50.9% | 38.2% | 33.9% | 29.5% | 25.0% |
| +20 | 19194 | 41.7% | 31.3% | 27.8% | 24.1% | 23.6% |
| +26 | 24453 | **32.7%** | 24.5% | 21.8% | 18.9% | 18.9% |

Two distinct losses that happen to sum to a flat curve:

**(a) A fixed overhead chain — code × pilots × framing = 0.579.** It removes **42% of
whatever the constellation delivers, at every SNR**: code rate 25 points, pilots 11,
preamble/CRC 13. It is the same multiplier for every rung, which is most of why they
converge.

**(b) A constellation ceiling that does not grow with SNR.** 4 bits/symbol × 2000 Bd is
3.02 bits/s/Hz forever, while Shannon keeps climbing. At +26 that ceiling *alone* is 32.7%,
so a perfect code with no pilots, no framing and no errors still could not beat it.

0.579 × ~0.45 (a constellation matched to its own SNR) ≈ **0.26** — the ~25% the ladder
actually delivers.

## What G1 would require

> **Superseded in part, 2026-09-23.** G1 was restated to **≥30% of Shannon on a fading
> channel** after Mercury's shipped ladder measured 20.2–25.6% there (`prior_art_phy.md` §1.6).
> The decomposition below is unchanged and is still why we sit where we sit; only the bar it is
> measured against has moved.

G1 asks for **≥50% of Shannon at each rung's declared floor**. Today:

    every rung fails. Best rung 0 at 37.7% (27.2% under a consistent criterion),
    worst rung 16 at 3.9%. Rung 19 is 13.9%.

Holding the overhead chain and asking what the architecture could reach at +26 dB:

| | r3/4 | r7/8 |
|---|---|---|
| 16-QAM (today) | 18.9% | 22.1% |
| 64-QAM | 28.4% | 33.1% |
| 256-QAM | 37.9% | 44.2% |
| **1024-QAM** | 47.3% | **55.2%** |

**At the top of the band, G1 needs 1024-QAM at r7/8 on an HF channel.** That is not a rung
this project will fly. G1 is not reachable there by adding constellations alone; the 42%
overhead chain has to come down too — and P2 has already shown the pilot third of it is
load-bearing rather than waste (`pilot_diet_2026-09-23.md`).

## What follows

1. **Two of the three terms are addressable and one is not.** The constellation ceiling is
   attackable (P4 — and the post-C2 surface now makes 64-QAM the delivered argmax at 6 of 24
   points). Code rate is a per-rung choice. Pilots are measured as necessary. The
   preamble/CRC 13% has never been audited.
2. **The floor-criterion split should be resolved before G1 is scored again.** Quoting a
   rung's efficiency at a floor where it loses 38% of frames is not comparable with a crawl
   rung quoted at FER ≤ 0.10, and the ladder currently does both.
3. **G1 may need restating.** "≥50% of Shannon at the declared floor" is a clean criterion
   that does not depend on an incumbent's axis, which is why it was chosen — but it is
   currently unreachable at every rung, and unreachable *in principle* at the top of the band
   with any constellation this project would fly. A target the architecture cannot meet
   anywhere is not a useful gradient. **Owner decision.**

## What this is not

* Not a measurement — arithmetic over the shipped surface and ladder. Every input is
  already in the repo.
* The `% Shannon` figures are **raw info rate** over capacity except where the table says
  `+FER`. Delivered figures are lower.
* The framing factor 0.8679 is calibrated so rung 0 reproduces its declared `info_bps`; the
  split between preamble and CRC inside that 13% is not separated here.
