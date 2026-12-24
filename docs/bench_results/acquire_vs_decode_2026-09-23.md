# Acquire or decode? Every robust rung but one fails on the payload

**Evidence class:** `sim` (AWGN) for the sweep, `real-HF` for the Spain application.
`scripts/run_acquire_vs_decode.py`, 48 trials/point (12 for rung 9, whose frame is 162 s),
40 noise-only control trials per rung.

## Why a correlation peak is not an acquisition

`SplitBaudRxInfo.metric` is an **argmax over a correlation surface**, so it always returns
something. On pure noise rung 16 reads ≈0.60 and rung 9 reads ≈0.09. Calling that
"acquired" would repeat this project's own standing error — *the receiver is the gate, not
the correlator*. So the threshold is **calibrated per rung against a noise-only control**
at a 5% false-acquire rate, never pooled between rungs, and the **separation from noise is
reported beside every rate**, so a P(acquire) resting on a threshold that barely clears the
floor is visible as such.

## The sweep

| rung | floor | acquires 100% down to | P(decode) collapses at | verdict |
|---|---|---|---|---|
| 16 | −11.0 | −17.0 (sep 0.21) | −17.0 (0.08) | payload-limited |
| 17 | −17.0 | −21.0 (sep 0.08) | −21.0 (0.00) | payload-limited |
| **18** | **−20.0** | **−22.0; 0.38 at −24, 0.10 at −26** | −24.0 (0.02) | **acquisition-limited below −22** |
| 19 | −11.0 | −17.0 (sep 0.20) | −15.0 (0.00) | payload-limited |
| 20 | −2.0 | −8.0 (sep 0.36) | −8.0 (0.08) | payload-limited |
| 21 | −7.0 | −13.0 (sep 0.29) | −13.0 (0.00) | payload-limited |
| 9 | −18.0 | −24.0 (sep 0.02) | −22.0 (0.00) | payload-limited |

**Six of seven robust rungs acquire perfectly 4–6 dB below the SNR at which their payload
dies.** Rung 18 is the only one whose acquisition wall is reachable, and it sits 4–6 dB
*below* its own declared floor, so at the floor it is clean too.

## What it settles

**P11 is confirmed independently and generalised.** P11 measured that shortening rung 19's
preamble to L48 is a wash at every depth "because below ~−12 it is the PAYLOAD failing, not
acquisition", and reasoned that a preamble need only acquire where its own payload still
decodes. That is now shown for the whole family in one instrument: preamble shortening is
**acquisition-safe for every robust rung except rung 18's deepest few dB**. The L192
constant, sized for the deepest rung and carried everywhere, is buying nothing on rungs
16/17/19/20/21 — and on rung 9, which acquires at −24 against a −18 floor.

Note the counterpart: this says preamble shortening costs no *acquisition*. It does not by
itself say the airtime saved is worth taking, which is P11's owner gate.

## First real application: our signal did reach Europe

Applied to 2026-09-23's European captures, where **0 of 32 blocks decoded** at nine
KiwiSDRs, the split finds one block that **acquired**:

**`spain_10575km`, rung 18, 21.080 MHz, 10 575 km.**

| test | result |
|---|---|
| metric | **0.875** |
| off-air controls, same receiver, same evening, on a recording carrying no rung 18 | n=12, median 0.612, **max 0.662** |
| timing error vs the manifest's key-on (slice cut with 6.0 s lead) | **+0.09 s** |
| CFO | **−7.3 Hz** |

Three independent things agree: the metric exceeds **every** off-air control, the acquirer
locked within 0.09 s of where our preamble actually was, and the frequency offset is small
and plausible for an ionospheric path.

**The timing test discriminates, which is why it is worth more than the metric.**
`uk_9719km_snr29` read a metric of 0.794 on rung 16 — also elevated — but locked **12.12 s**
from the predicted position, so it is a local signal and not ours. On the same rung 18
transmission, `portugal_10965km` (0.608) and `swiss_9740km` (0.609) sat at noise.

**Bracketing the path.** Rung 18 acquires with P=1.00 at −22 dB@4k and decodes there with
P=0.88; by −24 acquisition falls to 0.38 and decoding to 0.02. Spain acquired and did not
decode, which places that path near **−23…−24 dB@4k** — an estimate of a path that produced
no decode at all. Stated as a bracket, not a measurement: the sweep is AWGN and the path
fades, and this is **n=1**.

## What this changes about the Europe null

The night's conclusion was that nine European KiwiSDRs heard nothing while FT8 showed the
paths wide open. That stands for the roster. But "nothing got through" is now too strong:
**our preamble was detected at 10 575 km.** Europe is not out of reach — it is roughly
3–4 dB below what rung 18 needs to carry data, on the deepest rung we own.

That points at **depth, not preamble**, as the lever for a European contact: P9's
airtime-for-depth inside the existing 64 s cap is aimed at exactly this gap, and rung 18
already keys for 45.8 s of it.
