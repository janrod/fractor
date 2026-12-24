# A carrier kills the link below the level our interferer can resolve — and whitening does not save it

**2026-09-25** · `RF-bench` (FTX-1F → IC-7300, dummy loads, 28.580 MHz PKTUSB, IC-7300 ATT 20 dB,
HackRF Pro into a 70 cm whip) · `two_station_bench/qrm_whiten_on_radios.sh`,
`qrm_level_sweep.sh`, `qrm_low_level_sweep.sh`

First hardware stimulus for `whiten_qrm` and `qrm_excision`, whose reachability rows both say they
are measured in `sim` only, *"never against a real receiver's AGC"*.

## The link dies at the interferer's lowest usable setting

3 kB payload, initiator at tx-peak 0.083, pulsed carrier (ON 2.0 s / OFF 0.5 s) at 28.5815 MHz.
Every interferer arm delivered **0 bytes**, control and whiten and excise alike, at every level
from the HackRF's `--tx-gain 4` to its 20 dB cap:

| interferer | control | whiten | excise |
|---|---|---|---|
| off (clean, start) | **3072 B** | — | — |
| gain 4 | 0 B | 0 B | — |
| gain 8 | 0 B | 0 B | — |
| gain 10 | 0 B | 0 B | — |
| gain 12 | 0 B | 0 B | — |
| gain 15 | 0 B | 0 B | — |
| gain 17 | 0 B | 0 B | — |
| gain 20 | 0 B | 0 B | 0 B |
| off (clean, end) | **3072 B** | — | — |

**Gain 4 couples roughly +0.3 dB of broadband noise rise** (measured: gain 0 → +0.1 dB, gain 10 →
+1.2 dB, gain 20 → +6.5 dB at the IC-7300's codec). A carrier that barely moves the noise floor
takes the link from 3072 bytes to nothing. That is the carrier-versus-acquisition mechanism —
a coherent tone raises a Schmidl-Cox plateau the timing detector locks onto, so the cost is not
paid in SNR — reproduced on real radios for the first time, and it is far more abrupt than the
`sim` picture suggested.

## The attribution, because the first attempt did not have one

The first sweep had **no interferer-off arm**, which is the same error that cost this session a
day earlier in the evening, committed again one experiment later. The table above opens and
closes with a clean session precisely so a collapse cannot be blamed on a bench that moved. Both
delivered 3072 B, so it did not.

They also measure the drift: `peer_snr` on the padded direction walked **+2.5 → +1.5 → +0.5 dB**
and `retx` **0 → 8 → 20** across the evening. The link stayed up throughout, but ~2 dB of drift
over a few hours is why every arm here is paired against a baseline measured on the night.

## What the sweep cannot answer, and why

The pre-registered falsifier was: *"if the control goes straight from delivering to collapsed with
no level in between, the carrier threshold is sharper than the grid and neither front end can be
judged on this bench."* **It fired.** There is no level at which the control partially delivers, so
there is no regime in which "whitening did not help" is a statement about whitening rather than
about a link that was already dead. `--tx-gain` has no usable resolution here: 0 couples nothing,
4 kills everything.

## A post-hoc signal, reported as post-hoc

Counting receive windows rather than delivered bytes, at the **padded receiver** (IC-7300), with
key-down counts matched (6 per arm):

| arm | windows decoding ≥1 frame |
|---|---|
| control (gains 4/8/10) | **12/22 = 55%**, Wilson 95% [35%, 73%] |
| whiten (gains 4/8/10) | **18/21 = 86%**, Wilson 95% [65%, 95%] |

Fisher exact two-sided **p = 0.045**, odds ratio 5.0.

**This is suggestive and not established, for four reasons, and the fourth is the important one.**
The Wilson intervals **overlap**; n is 43 windows, so one or two either way flips it; the effect is
**absent at the unpadded receiver** (FTX-1F with AMP2 on: 36% control against 20% whiten, p = 0.41,
if anything the wrong way); and **the metric is post-hoc** — the falsifier was written on delivered
bytes, which is 0 everywhere, and window-decode rate was chosen after seeing that. A p just under
0.05 on a metric picked after the fact is a hypothesis.

It is recorded because it is the first hint that the front end does something on real hardware,
and because it names the experiment worth running: **pre-register window-decode rate**, run enough
key-downs for the intervals to separate, and do it at an interference level where the control is
not already at zero.

## The edge, found with the knob that has resolution — and then the bench went

`--tx-gain` bottoms out uselessly (0 couples nothing, 4 kills everything), but `--amplitude` is a
separate digital backoff that reaches far below it and costs the radios no extra power. At
`--tx-gain 0`, control arms, one session each:

| amplitude | delivered | retx | `peer_snr` |
|---|---|---|---|
| clean | 3072 B | 9 | +2.0 |
| 0.02 | **3072 B** | 8 | +0.5 |
| 0.06 | **3072 B** | **36** | +1.5 |
| 0.20 | **3072 B** | 9 | +0.5 |
| clean (closing) | **FAILED — no session record** | — | — |

Two things, and the second cancels most of the first.

**The partial-loss regime exists and amplitude reaches it.** `0.06` delivered the full payload
while retransmitting 36 times against a clean 8–9 — the link working hard and still winning,
which is exactly the operating point every interference arm tonight failed to find.

**But `retx` is not monotonic in amplitude (8 → 36 → 9), and these are n = 1.** The interferer
pulse free-runs against the transmission, so the ON/OFF phase against each key-down is
uncontrolled and differs per session; at one sample per point that is phase luck, not a level
curve. Sweep-don't-sample applies to this sweep. What survives is a bracket, not a threshold:
everything at `tx-gain 0` delivers (3/3) and everything from `tx-gain 4` at amplitude 0.70 up is
dead, so the edge is inside roughly 15 dB between them.

**And the closing clean arm failed**, which is the arm's whole purpose. Re-measured immediately
with `rung_trials`, rung 8 at the same peak 0.083:

    5/6 = 83%   SNR@4k +1.4 / +1.5 / +1.6 dB   with one block at -15.6 dB

against **8/8 at +2.7 dB median, 0.8 dB spread, no dropouts** earlier the same evening. The bench
has lost ~1.2 dB *and* developed an intermittent deep dropout — a single key-down 17 dB down is
not drift, it is something failing intermittently (thermal after hours of keying, supply sag, or
a connector). Bench work stopped here; anything run past this point measures the bench.

So the amplitude table above is reported as bracketing only. The ordering inside the surviving
band is not established, and the closing failure means even the surviving/dead boundary is
softer than the table makes it look.

## What to do differently next

Three things, in order of how much they cost tonight.

**Gate the interferer to the transmission instead of free-running it.** The uncontrolled pulse
phase is why n = 1 cannot order two levels, and it is a property of the tool, not of the channel.
Until that is fixed every QRM point needs repeats and a reported spread.

**Use `--amplitude`, not `--tx-gain`.** It has the resolution and needs no extra transmit power
from radios the operator has capped at ~5 W.

**A carrier is the wrong stimulus for partial loss.** Gated noise (`--mode pulse-noise`, added the
same day, not yet flown) degrades rather than deletes, which is what both the whitening question
and C1's estimator question actually need.

And open the bench session with a clean arm *and* close it with one. Tonight's closing arm is the
only reason the drift was caught rather than written up as a result.

## Reachability rows

Both `qrm_whiten` and `qrm_excision` stay `opt_in` and default-off. Nothing here justifies moving
them: on the pre-registered outcome neither front end delivered a byte. What has changed is that
the sim-only caveat now has a hardware datum beside it, and the datum is that a real carrier is
far more destructive than the sim regime anticipated.
