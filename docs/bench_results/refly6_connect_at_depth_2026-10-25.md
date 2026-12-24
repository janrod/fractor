# Deep re-fly 6: the first CONNECT unheard, and Pat's connect timeout first (2026-10-25)

Dated record; not edited after the fact. Evidence class `RF-bench`. Code `7b362ff` on both stations (R's depth fix,
BACKLOG 3e, the TNC's close release), 28.580 MHz, `FRACTOR_JURISDICTION=JA`, the deep settings of re-flies 4 and 5
(IC-7300 RFPOWER 0 / PREAMP 0, FTX-1F 0.05). Keyed two-way tone check first: 8.8 dB over the floor FTX-1F→IC-7300
(12.8-15.1 dB earlier the same day) and 14.7 dB the other way. JA1CALL (FTX-1F) dialled N1CALL (IC-7300) through Pat.
Data: `~/fractor-bench-data/2026-10-25_bench/refly6`. Paused by the owner after 2.7 min; none of the three fixes was
exercised.

## What happened

- The FTX-1F keyed a coherent rung-3 CONNECT at 41.2 s (its log clock) and listened 85.8 s for the CONNECT_ACK: the
  first reply window is priced for a deep CONNECT_ACK (H-ctl's cold start).
- The IC-7300's first idle window opened at 23.8 s and never resolved: no decode, no detection, no record until it
  was stopped at 148 s. It did not hear the CONNECT. The forward path read about 5 dB weaker than in the morning, at the
  settings where re-fly 4's first CONNECT was heard.
- The FTX-1F re-keyed a coherent CONNECT at 134.3 s. Pat gave up at 2 min 37 s ("Unable to establish connection to
  remote: connect timeout"), before H-ctl's third coherent CONNECT, and long before its robust tiers.

## What it shows

At depth a missed first CONNECT costs about 86 s before a retry, and H-ctl tries three coherent CONNECTs before the
robust tiers, so establishment escalates over more than 4 min while Pat waits about 2.6 min. Hypotheses, not measured:
the first reply window could be priced for the CONNECT just keyed (rung 3) rather than a deep reply, and establishment
could escalate sooner when the path is unknown. Pat's connect timeout is the host's, not ours.

Stopped stations first, PTT read back 0 at both ends, rigs restored to working power (IC-7300 0.078 / PREAMP 1, FTX-1F 0.5).
