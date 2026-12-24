# H-cs explained: "Chase-on sessions end sooner" is two outcomes, not two speeds (2026-10-11)

Dated record; not edited after the fact. Evidence class `passband-sim` (the wall-clock simulator,
two real stations, streaming receive), rung 8 pinned, AWGN −5 dB@4k, 400 B, CFO 8 Hz, the harness of
[`chase_live_ab_2026-10-06.md`](chase_live_ab_2026-10-06.md), which noticed it and left it unexplained.

| seed | Chase | key-downs | virtual s | responder | outcome |
|---|---|---|---|---|---|
| 0 | on / off | 31 / 31 | 205 / 205 | DONE / DONE | identical: both connected, both gave up, 0 B |
| 1 | on / off | 30 / 7 | 197 / 1801 | DONE / IDLE | on: connected; off: CONNECT never decoded |
| 2 | on / off | 7 / 7 | 1804 / 1804 | IDLE / IDLE | identical: never connected |
| 3 | on / off | 30 / 7 | 197 / 1805 | DONE / IDLE | on: connected; off: CONNECT never decoded |

**Explanation.** A session ends one of two ways at −5 dB. Either the responder decodes a CONNECT,
the session runs ~30 key-downs and both ends give up (≈ 200 s), or the responder never decodes one:
the initiator gives up after 7 key-downs, and the responder stays IDLE, listening, as a station
should, so the simulator runs to its cap waiting for both ends to finish (≈ 1800 s; 900 s in the
original grid). Chase moves sessions from the second outcome to the first by combining the repeated
CONNECTs (seeds 1 and 3), which agrees with A6's finding that at the knee sessions stall at the
connection, not the data. Not a defect; BACKLOG H-cs closed.
