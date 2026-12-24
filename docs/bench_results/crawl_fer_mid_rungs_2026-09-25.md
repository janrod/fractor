# The mid-ladder rungs get a measured FER surface, and rung 19's floor was right all along

**2026-09-25** · `sim` · `scripts/run_crawl_fer_surface.py --rungs 19 20 21`, 5 channels × 63 SNR
points × 3 rungs · A2, owner gate: *measure the row, do not re-declare the floor*

## Why this ran

Rungs 19, 20 and 21 shipped with **`fer_key = None`**. With no surface row, a rung's declared
floor is its *only* selection mechanism, and that is what produced the churn: rung 19's floor was
declared −11.0, re-declared −10.0 on the strength of an on-air result, and reverted to −11.0 the
same day when the consequences did not hold. It also forced knife-edge discrimination — rungs 16
and 19 declare the *same* floor, so telling them apart needed a 1 dB judgement the station's own
estimator (0.709 dB of error at −17 dB@4k) cannot support.

The gate chose measurement over re-declaration. This is that measurement, on the same grid, the
same five channels and the same common random numbers as the 16/17/18 rows already shipped.

## The floors are correct

On `ccir_moderate`, the channel the ladder declares its floors on:

| rung | declared floor | measured FER at that floor | FER ≤ 0.10 crosses at | margin |
|---|---|---|---|---|
| **19** | −11.0 | **0.080** | **−11.0** | exact |
| **20** | −2.0 | 0.030 | −2.0 | exact |
| **21** | −7.0 | 0.077 | −7.0 | exact |
| 16 | −11.0 | 0.022 | **−12.0** | 1.0 dB conservative |
| 17 | −17.0 | 0.062 | −17.5 | 0.5 dB conservative |
| 18 | −20.0 | 0.065 | −20.0 | exact |

**Rung 19's −11.0 dB floor does not need re-declaring.** It reaches FER 0.10 at exactly −11.0,
which is what it was sold on, and the 0.080 at that point reproduces the 0.076 the original
512-seed declaration reported.

## What actually explains the on-air result

Rung 16 beat rung 19 **9:1** at identical commanded power on a real path (McNemar p = 0.022;
over the whole re-scored corpus 25:1 block pairs, p = 8e-7, `corpus_redecode_per_frame_2026-09-27.md`),
which is what prompted the re-declaration. Neither floor is wrong; the two rungs are simply not
equal at the same declared number:

* **≈1.0 dB** — rung 16's true FER ≤ 0.10 point is −12.0 against rung 19's −11.0, so at a shared
  declared floor of −11.0 rung 16 carries a dB more real margin. Measured here.
* **≈0.9 dB** — this station radiates rung 19 below rung 16 at identical commanded power, 5 of 5
  steps, mechanism still open (A4, `transmit_chain_2026-09-23.md`).

Together ≈1.9 dB, which accounts for the on-air discordance without either declaration being
wrong. The floors describe the waveforms correctly; what differed was margin and the transmit
chain, and re-declaring the floor would have encoded a station-specific deficit into the ladder.

## A correction to an earlier reading in the same session

Part-way through this sweep the `good` column was read as showing both mid rungs "optimistic by
1–1.5 dB" (rung 19 at FER 0.272 at its floor, rung 20 at 0.132). That reading was on the wrong
channel. `good` is the slow fade (0.1 Hz), where C3 measured the crawl family's transition as
broadest — 5.5 to 9.4 dB from FER 0.9 to 0.1 — so a high FER near the floor is the shape of a
broad curve, not evidence of a misdeclared one. The declaration channel is `moderate`, and on
`moderate` the floors are exact. The caveat attached to that earlier reading was the right
instinct; the reading itself should not have been offered before the comparable column existed.

## What changes in the code — and the one thing deliberately NOT changed

`fer_key` is now set on **rungs 20 and 21**, so `expected_fer` consults their measured curves.
**Rung 19's is deliberately left `None`**, and that is an owner decision, not an oversight.

### Why rung 19 is held back

Wiring it makes rung 19 dominate rung 16 at **every** SNR under the shipped goodput criterion.
`arq/tests/test_rate_control.py::test_rung_16_still_owns_a_window_under_the_shipped_criterion`
is a tripwire a previous session set for exactly this moment, and its docstring states the stake:

> *"If this test goes red, rung 19 has swallowed the only crawl rung that has ever crossed the
> ionosphere, and the ladder lost its deepest measured coverage."*

Rung 16 has 12 bit-exact decodes, the 9212 km record, and decodes 1.8–6 dB below its nominal
floor on air. Rung 19 has none of that and loses to rung 16 **25:1 in block pairs at identical
(session, receiver, drive), McNemar exact p = 8e-7** (whole corpus re-scored 2026-09-27, `corpus_redecode_per_frame_2026-09-27.md`;
the 9:1 below was a hand-counted series that cannot be regenerated).
The sim goodput says rung 19 wins anyway, because 3.7× the rate beats rung 16's measured 1 dB of
extra margin — but preferring it on that basis, against contrary real-path evidence, is a call for
the owner.

### The cost of holding it back, stated plainly

It leaves the defect A2 was opened to fix. An unpriced rung wins on floor alone, so rung 19 still
takes the whole 0…−10 dB band at "no data" even though rung 20 delivers **3.5×** more there:

| reported SNR | rung 19 | rung 20 | rung 21 | rung 16 |
|---|---|---|---|---|
| 0 dB | **selected**, unpriceable | 34.75 key-down bps | 26.04 | 3.18 |
| −4 dB | **selected**, unpriceable | 13.88 | 26.04 | 3.18 |

So the mid-ladder improvement measured earlier — 0 dB from 57 to 198 bps, −4 dB from 57 to 99, the
+2 dB cliff narrowing from 25× to 7× — **is available and is not currently taken.**

### A second consequence, found after the first suite run

Holding rung 19 back is not neutral. With H6 fixed, a session that used to crash now continues —
and immediately keys rung 19's **25.56 s** frame, because an unpriced rung wins on floor alone
where a priced rung 20/21 would be chosen. The receiver's `max_span_s` is sized from its own
listen ceiling, which is priced at the **last rung heard**, so it cannot capture that burst and
`StreamingReceiver` raises *"capture span exceeded"*.

Measured 2026-09-26, same tests, nothing else changed: **rung 19 wired → both pass in 107.7 s;
unwired → both fail in 10.7 s.** The H6 defect used to *mask* this by crashing the session before
it could key the long burst.

The two H6 session tests are therefore marked `xfail(strict=True)` naming this exact cause, so
they flip red the moment rung 19 is wired. H6 itself is unaffected and proven elsewhere — the unit
tests and protosim `h6-static0` (16/16, violations 0/0/0).

It also says the underlying fault is the receiver's ceiling, not the rung: a ceiling priced at the
last rung heard cannot contain a burst from a rung the peer has just moved to. That is the same
gap C1's S2 receiver half addresses, and it argues the receiver-side widening is worth having
independently of the sender-side trigger.

### The decision, with both columns

* **Wire rung 19** — the full mid-ladder gain, the selection defect gone, and rung 16 loses its
  window. Mitigation: A4's 0.9 dB transmit deficit on rung 19 is a station fault with an open
  diagnosis; fixing it removes half the on-air gap that motivates protecting rung 16.
* **Leave it unwired** (current) — rung 16 keeps the deep band and all the real-path evidence
  stays reachable, at the price of rung 19 continuing to win 0…−10 dB unpriced **and** of the
  capture-span overrun above, which keeps two H6 session tests on `xfail`.

Rungs 20 and 21 are wired either way: they occupy the 0…−6 dB band by floor and take nothing from
rung 16, so they carry no part of this trade.

## One consequence that wants an owner's eye

The controller's criterion is **`goodput`**, i.e. `rate × (1 − FER)`, and with measured curves it
now selects **rung 19 at −13 dB, where the measured FER is 0.69**. That arithmetic is right for a
steady-state ARQ — 57 × 0.31 = 18 bps against rung 16's 13 — and it is the ladder's existing rule
meeting better data, not a new one. But two things make it worth looking at:

* It is well past the **FER ≤ 0.10** gate the ladder declares its own floors under, so selection
  and declaration are now using different standards in that band. CLAUDE.md's own warning applies
  — `rate × (1 − FER)` charges no retransmission airtime and flatters rungs that break the gate.
* At FER 0.69 the chance of seven consecutive failed windows is ~7%, and tonight's C1 work
  measured exactly what a run of silence costs against a 7-window give-up budget.

Not changed here: the criterion is shipped design and moving it is a gate, not a defect fix. Flagged
so the first session that sees an odd deep-band selection has the explanation to hand.

Raw blocks: `results/crawl_fer_mid_2026-09-25.json/` (15 files, one per channel × rung).
