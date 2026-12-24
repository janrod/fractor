# Deep re-fly 5, reverse radios: a lost CONNECT_ACK strands the session (2026-10-25)

Dated record; not edited after the fact. Evidence class `RF-bench`. Code `8a456f5` (the commit of
[`stream_followups_defaults_2026-10-25.md`](stream_followups_defaults_2026-10-25.md)), 28.580 MHz, `FRACTOR_JURISDICTION=JA`,
the deep settings of re-fly 4 (IC-7300 RFPOWER 0 / PREAMP 0, FTX-1F 0.05), after a keyed two-way tone check (12.8 /
18.1 dB over the floor, both dials read back). The radios reversed from re-fly 4: the IC-7300 dials as JA1CALL, the
FTX-1F answers as N1CALL. Data: `~/fractor-bench-data/2026-10-25_bench/refly5b`.

## What happened

| time | IC-7300 (initiator) | FTX-1F (responder) |
|---|---|---|
| 07:54:39 | Pat dials; coherent CONNECT, rung 3 | |
| | | decodes it; CONNECT_ACK, rung 3 |
| | misses the CONNECT_ACK (the weak direction); 2 more coherent CONNECTs, both missed replies | keys DATA twice into its session; misses every window |
| 07:57:20 | rung-7 CONNECT | DATA: 1.99 s both keyed |
| | robust establishment: CONNECTs on rung 5 (30 s), rung 6 (84 s) twice | in session; the robust CONNECT tiers are not what its windows decode |
| 08:01:10 | stopped (stations first; PTT 0 at both ends; rigs restored) | |

No session opened in 6.5 min. Each end waited on the other: the responder held a session the initiator never saw
open, and the initiator's deeper CONNECT tiers went to a station no longer listening for a CONNECT.

## The defect

A responder whose CONNECT_ACK was lost must still answer the initiator's repeated CONNECT, including its deeper
tiers. ARDOP's IRS answers a repeated connect request with a repeated ACK. The code names this gap
(`turn.py`, rule Y: "the initiator's deeper CONNECT tiers are not what an in-session window listens for"). A defect fix
restores existing intent, so it is not gated: while `_connect_unconfirmed`, the responder's windows must also decode
the initiator's CONNECT tiers, and a decoded repeat CONNECT re-keys the CONNECT_ACK.

## A tooling hazard

Pat with N1CALL as the dialling callsign cannot confirm a Winlink account. Run in the background, it looped on its
"continue / abort" activation prompt and wrote a 1.4 GB log in about 3 min (07:49-07:53, the first attempt). It was
stopped without an answer: "continue" starts an over-the-air account activation. JA1CALL stays the dialling callsign;
the reverse direction reverses the radios, not the callsigns (as on 2026-10-23).
