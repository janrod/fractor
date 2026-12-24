# Stack-sim campaign 16: the whole v8 shape after the day's fixes (2026-11-11)

Dated record; not edited after the fact. Owner 2026-11-11: "do the stack sim simulations and keep going". `stack-sim`,
`b377248`, `FRACTOR_TURN_LAYER=1` and `FRACTOR_REPLY_PROBES=1`, the laptop as A, the bench-b as the medium, the Mac
Mini as B. On the tree since campaign 15: one coherent CONNECT before robust establishment
(`establish_order_2026-11-11.md`), the mirror's obedience decided at absorb time, the CONNECT-window dump.

## Falsifier, written before the run

Nine cells: −2 dB@4k 10 kB seeds 1–3, −6 dB@4k 3 kB seeds 1–3, +12 dB 30 kB seed 1, the ramp
(`0:12,240:-6,600:-6,840:12`, 30 kB) seed 1, and the asymmetric path (A→B +12, B→A −6, 10 kB) seed 1. It fails if:
- any cell is undelivered or not bit-exact;
- any both-keyed interval after CONNECT_ACK exceeds 0.5 s;
- the −6 dB median exceeds 0.98× campaign 15's 672 s (659 s): the establishment change should save about one
  coherent CONNECT cycle (~11 s) at depth;
- the −2 dB median exceeds 1.03× campaign 15's 395 s (407 s);
- +12 dB exceeds 1.05× campaign 10's 117.9 s (124 s), or the ramp 1.05× its 186 s (195 s).

## Result (18:34–19:42)

| cell | span | goodput | collisions (t, overlap) | late-window total | baseline |
|---|---|---|---|---|---|
| −2 dB 10 kB, seed 1 | 382 s | 210 bps | 22.6 s 0.16 s | 6.7 s | c15 389 s |
| seed 2 | 415 s | 193 bps | 374.2 s 0.11; 376.4 s 0.32 | 22.3 s | c15 496 s |
| seed 3 | 496 s | 161 bps | **273.0 s 1.64 s**; 425.5 s 0.30 | 50.4 s | c15 395 s |
| −6 dB 3 kB, seed 1 | 657 s | 36.5 bps | none | 36.3 s | c15 672 s |
| seed 2 | 658 s | 36.5 bps | none | 35.0 s | c15 669 s |
| seed 3 | 657 s | 36.5 bps | 39.8 s 0.30 | 38.5 s | c15 674 s |
| +12 dB 30 kB | 115.4 s | 2080 bps | none | 0 | c10 117.9 s |
| ramp 30 kB | 183.4 s | 1309 bps | 21.2 s 0.17; 155.5 s 0.18; 157.8 s 0.28 | 8.3 s | c10 186 s |
| asymmetric 10 kB | 290.2 s | 276 bps | 18.8 s 0.04; 81.0 s 0.27 | 38.1 s | c10 crashed |

9 of 9 delivered bit-exact. The falsifier fires as written on two clauses, through one mechanism, and holds on three:
- **Overlap: 1.64 s on −2 dB seed 3.** A's 15 s DATA train on rung 10 (224.4–239.4 s) decoded nothing at B, at the
  rung 10/8 boundary. Nothing timed its end, so B's window ran to its ceiling plus the rule-5 look (48 s) and A's to its
  own (33 s). The two expired 0.4 s apart. B keyed its recovery KEEPALIVE at 272.19 s and A its re-drive at 272.96 s.
  A's rule-5 look watches only the crawl detector, which does not see B's coherent frame.
- **The −2 dB median, 415 s against 407 s:** seed 3's 496 s is that race and its recovery.
- Holds: the −6 dB median, 658 s against 659 s, each seed 11–17 s faster than campaign 15, as one coherent CONNECT
  predicted (B now hears the second key-down, 10.5–14.0 s after the first, against the fourth, 22–28 s); +12 dB
  115.4 s; the ramp 183.4 s. The asymmetric cell, which crashed both stations in campaign 10, delivered.

The race is the one turn-layer rule 4 exists for: after silence only the initiator re-keys, as ARDOP's IRS does.
Rule 4 failed F11 (fade −6 dB 7/16, vanish 0/16) and is stopped; this is its case on stack-sim. The remaining late
windows are the linger after delivery (the peer's CW ID, ~24 s a −6 dB cell) and, at −6 dB, the one coherent CONNECT
before the robust tier (10.5–14 s). Station A, on the laptop, logged 150 transmit underruns on −6 dB seed 2 while macOS
media analysis and a virtual machine took about 1.4 cores; that cell still delivered with no collision.
