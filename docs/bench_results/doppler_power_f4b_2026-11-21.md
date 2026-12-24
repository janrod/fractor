# 2p's power Doppler estimator on the bench: falsifier 4b (2026-11-21, night)

Dated record; not edited after the fact. Evidence class `RF-bench`: IC-7300 (Mac mini) and FTX-1F (bench-b, on
battery) into their dummy loads at 50.535 MHz PKTUSB, IC-7300 at 35 W, FTX-1F at 5 W, both stations on bench branch
`59bb33f` (the tracker-input dump) with `FRACTOR_DOPPLER_POWER=1`, 20 kB text, sessions s231–s240 alternating from
FTX → IC. Re-registered after [falsifier 4 fired](doppler_power_f4_2026-11-21.md) (owner: take the recommendation),
written into the [PRD](../reference/prd_doppler_drift_2026-11-21.md) §4 item 4b and committed (`2e42fac`, 19:43)
before the first key-down (19:45). Two-way tone check first: 33.8 dB forward, 36.5 dB reverse. Drivers, logs, dumps
and the scorer: `~/fractor-bench-data/2026-11-21_bench/` (`f4b_run.zsh`, `dop_2p/f4b_score.py`, `f4b_score.txt`).
PTT read back 0 at both ends after every session; the rigs were then parked at 28.580 MHz and powered off over CAT.

## Result: fires on clause (b), clause (a) met

| session | direction | power reading | today's, same snapshots | delivered |
|---|---|---|---|---|
| s231 | FTX → IC | 0.000 Hz | 1.372 Hz | bit-exact, 0 retransmits |
| s232 | IC → FTX | 0.000 Hz | 0.146 Hz | bit-exact, 0 |
| s233 | FTX → IC | 0.000 Hz | 0.874 Hz | bit-exact, 0 |
| s234 | IC → FTX | 0.000 Hz | 0.217 Hz | bit-exact, 0 |
| s235 | FTX → IC | 0.000 Hz | 1.205 Hz | bit-exact, 0 |
| s236 | IC → FTX | 0.000 Hz | 0.532 Hz | **not delivered** (initiator at its 900 s cap) |
| s237 | FTX → IC | 0.000 Hz | 1.548 Hz | bit-exact, 0 |
| s238 | IC → FTX | 0.000 Hz | 0.175 Hz | bit-exact, 0 |
| s239 | FTX → IC | 0.000 Hz | 0.157 Hz | bit-exact, 0 |
| s240 | IC → FTX | 0.000 Hz | 0.164 Hz | bit-exact, 0 |

- Clause (a), at least 8 of 10 readings ≤ 0.15 Hz: met, 10 of 10 at 0.000 Hz. Every reading has its dump (no void).
  Today's estimator read ≤ 0.15 Hz on 1 of the same 10 inputs (s232, 0.146 Hz).
- Clause (b), every session bit-exact: fires on s236.
- Rung 0 (reported, not scored): no session used it. As in item 4, the first data burst carries most of 20 kB.

## s236, and why it failed

Every one of tonight's 19 sessions (s222–s240) opened with a lost rung-3 CONNECT, the opening race of BACKLOG 2q.
Seventeen connected on the second (rung 7) or third (rung 5) CONNECT, in 104–222 s. In s236 and s239 the opening
fell to rung 6's 84 s CONNECTs. In s236 the FTX-1F responder decoded the first CONNECT (+16.6 dB@4k) and keyed two
rung-3 KEEPALIVEs the initiator did not decode. It then missed the rung-7 and rung-5 CONNECTs. It decoded a rung-6
CONNECT (+3.2 dB) after a 94.6 s decode, and the session reached data only near the cap. s239 connected on rung 6 and
delivered in 616 s. The failure is in session establishment, not in the estimator.

Partly traced from the responders' logs. In the sessions that connect, the responder's first window after the decoded
CONNECT (8.98 s, state `listening`) decodes the rung-7 retry and answers it. In s236 and s239 that window acquired the
rung-7 CONNECT (`acq_peak` 0.99 / 0.91) but decoded it as rung 3 and failed at its ceiling. The responder then keyed
rung-3 KEEPALIVEs the initiator did not decode, and moved to `active` windows decoding on rung 12 or 3, which missed
the rung-5 retry too. Why that one window misread the rung-7 CONNECT is not traced. The Mac mini's load average read
12.35 on 12 cores at 20:47 (during s237, not s236): coreaudiod 83% CPU, Spotlight 81%, Chrome 33%. That is a candidate
for missed windows, unmeasured against them.

## What it shows

On ten more static bench paths the power estimator read 0.000 Hz every time, and today's estimator read 0.15–1.55 Hz on
the same recorded input. Falsifier 4b fired as written, on a delivery failure in the session opening. The default-on
gate is the owner's.

## Addendum, 2026-11-21 night: the opening, traced

From both stations' logs, on their wall clocks, for all 19 evening sessions (s222–s240; machine clock offsets not
measured, so margins under a second are uncertain). The initiator's rung-7 retry starts 8.5–13.9 s after its first
CONNECT keys. The responder cannot open its next window until it has resolved the first CONNECT in its idle window,
which closes 4.6–22.3 s after that key-down.

| responder's idle window closes | sessions | connected on the rung-7 retry |
|---|---|---|
| before the retry starts | s231, s233, s234, s235, s237, s238, s240 | 7 of 7 |
| after the retry starts | s222–s230, s232, s236, s239 | 1 of 12 (s226) |

A window that opens inside the retry acquires it but does not decode it: s239's opened 1.0 s in, s236's 1.6 s in. The
opening then moves to the rung-5 retry. In s236 and s239 the responder's listening window ran to its ceiling during
the rung-5 CONNECT and keyed its KEEPALIVE into it (s236: the ceiling at 67.6 s, the CONNECT keyed 39.9–70.2 s; s239: 39.1 s, 38.3–68.7 s), so
that retry was lost too and the opening fell to rung 6. Both machines show it (s236's responder was the bench-b,
s239's the Mac mini). So the evening's openings cost one to five retries because the first CONNECT resolves too late
to catch the retry, not because of RF. Changing the opening is BACKLOG 2q's, and it goes through the gate.
