# R-anchor, third form: the anchor gated on acquisition, as the incumbents decode after sync (2026-10-17)

Dated record; not edited after the fact. Owner 2026-10-17: "look at incumbents, mainly Mercury, come
back with either confirmed approach or updated one". Research and falsifier:
[`prd_r_anchor_2026-10-17.md`](../reference/prd_r_anchor_2026-10-17.md); the incumbents' receive planes:
[`prior_art_arq.md`](../reference/prior_art_arq.md) "Receive planes". Evidence class `passband-sim`, Apple
M2 Max, one thread per job, three other sweeps on the machine. No shipped code changed: the arm is a
harness wrapper (`scripts/run_r_anchor_step0.py`, `CAP_MODE=gate`, k = 30).

## What was tried

Mercury keeps an always-on control decoder and decodes only after sync. The analogue here: keep the
anchor pass in every plan, and in control and idle windows decode it only when the existing CFAR gate
(`OTALink.would_gate`) detects the shared coherent preamble. A gated pass reads as a pass that heard
nothing, so the plan's later passes still run.

## Leg 1, e2e: window-decode CPU, paired on the same day

| session | window CPU, shipped → gated | outcome |
|---|---|---|
| −15 dB, seed 1 | 119.3 → 238.9 s (**+100%**) | unchanged; ends 650.7 s against 672.2 s |
| −15 dB, seed 2 | 126.0 → 216.4 s (+72%) | unchanged |
| −13 dB, seed 1 | 108.3 → 235.4 s (+117%) | unchanged; 605.2 s against 626.6 s |
| −13 dB, seed 2 | 119.1 → 202.6 s (+70%) | unchanged |
| +10 dB, seeds 1 / 2 | 7.1 → 8.3 s, 7.2 → 8.5 s | unchanged |
| +20 dB, seeds 1 / 2 | 14.3 → 12.3 s, 5.5 → 6.0 s | unchanged |

**Fails** (bar: ≥ 50% less in every robust session). The mechanism, timed on one 40 s window at
−15 dB@4k: `would_gate` took 11.3 s of CPU with a rung-19 burst present and 10.1 s on noise alone,
against 12.6 / 7.4 s for the ungated 27-slot decode it replaces. Both windows trip the gate's
tone-subtraction escalation (an exact projection over the whole window; 8 lines found even in noise).
The detector costs as much as the decode on a long window, so gating adds a cost without removing one.

## Leg 2, detect: real rung-8 frames the gate would skip

Rung 8 through the station chain, the T/2 receiver, 256 blocks a cell on fresh seeds (block indices
from 70 000):

| SNR@4k | `good`: decoded / frames lost by the gate | `moderate`: decoded / lost |
|---|---|---|
| −2 | 140 / 1 (0.7%) | 157 / 10 (6.4%) |
| 0 | 209 / 3 (1.4%) | 212 / 7 (3.3%) |
| +2 | 233 / 2 (0.9%) | 239 / **7 (2.9%)** |
| +4 | 243 / 1 (0.4%) | 251 / 2 (0.8%) |
| +6 | 251 / 1 (0.4%) | 254 / 1 (0.4%) |
| +8 | 254 / 0 | 256 / 1 (0.4%) |
| +10 / +12 | 254 / 0, 256 / 0 | 256 / 0, 254 / 0 |

**Fails** (bar: ≤ 1% in every cell at or above rung 8's floor, +1.0 dB; worst 2.9% at +2 dB on
`moderate`). Overall 1.0% against a 2% bar holds. Fading pulls real frames' CFAR ratio below k, the
reason the gate shipped idle-only.

## Verdict

The incumbents' shape is confirmed for the anchor's presence and ruled out for its cost with this
detector. Mercury's control plane is always on, and so is the anchor. Mercury decodes after sync
because its sync is cheap; this repo's CFAR detector with tone escalation is not cheap on a long
window, and it misses faded frames near the floor. The slot cap
([`r_anchor_step0_2026-10-16.md`](r_anchor_step0_2026-10-16.md), second form: 45–60% less deep-session
receive CPU, every outcome unchanged) stays the R-anchor proposal. A cheap streaming sync detector, the
real Mercury analogue, is a later WS-R question, not this one.
