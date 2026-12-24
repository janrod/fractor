# A lost CONNECT_ACK no longer strands a session; Pat's close releases the host (2026-10-25)

Dated record; not edited after the fact. Evidence class `sim` (protosim's replay channel with the real `TurnSession`
and `AdaptiveLink`). Both answer bench findings of the same day: [`refly5_reverse_establishment_2026-10-25.md`](refly5_reverse_establishment_2026-10-25.md)
(BACKLOG 3e) and the close at depth in [`stream_followups_defaults_2026-10-25.md`](stream_followups_defaults_2026-10-25.md)
(owner: measure, then a DISCONNECT on the last burst, then a TCP-style release only if needed).

## 3e: the robust-CONNECT scan while a CONNECT_ACK is unconfirmed, on by default

`AdaptiveLink.robust_connect_while_unconfirmed` adds a robust-CONNECT pass for a responder that has heard only
CONNECTs since answering one, so the initiator's escalating re-CONNECT is decoded. Off since 2026-09-29, when it failed
its kill (`s0-ba2r` 0.92x) because a robust re-CONNECT was then a ~111 s rung-18 frame; H-ctl's tiers now start at
rung 7 (6.5 s). Falsifier, written before the run (`scripts/run_unconfirmed_connect.py`): against off, no arm completes
fewer, no median over sessions both complete exceeds 1.05x, no violation, every session bit-exact.

| arm (A→B dB@4k, B→A offset) | complete off → on, 32 seeds | median, both complete |
|---|---|---|
| `s+2-ba6r` | 4 → 32 | 0.53x |
| `s+1-ba4r` | 7 → 32 | 0.90x |
| `s0-ba3r` | 20 → 32 | 0.99x |
| `s0-ba2r` | 27 → 32 | 0.69x |
| `s-4-ba4r` | 32 → 32 | 1.00x |

The eight standard scenarios (8 seeds) are identical, 1.00x. 0 violations, every session bit-exact. At 8 seeds two
arms read 1.07x and 1.16x on 2 and 4 pairs; per seed those pairs went both ways (3 faster, 3 slower, by 44-158 s),
and 32 seeds settled them. The falsifier passes; the switch is on.

## Pat's close at depth

`scripts/run_pat_close.py`: seconds from Pat's FQ to the session's end, the instant DISCONNECTED reaches Pat, 370 B
Pat-shaped stream sessions, 16 seeds.

| scenario | median | max | over Pat's 60 s |
|---|---|---|---|
| `static+4` | 25.9 s | 29.9 s | 0/16 |
| `h6-static0` | 31.5 s | 125.0 s | 4/16 |
| `fade+6-to--6@10s` | 43.6 s | 155.5 s | 7/16 |
| `static-15-robust` | 300.6 s | 494.9 s | 16/16 |

Layer 1 (the DISCONNECT on the last data burst) removes one of the two turns after FQ, so at -15 dB it cannot bring
300 s under 60 s. Layer 2 was therefore needed, and it fixes Pat's wait at every depth on its own.

**Layer 2, built** (`fractor_tnc.py`, TCP's `close()` with SO_LINGER off). On DISCONNECT with bytes outstanding, the
TNC answers DISCONNECTED once every byte the host wrote is in the session (pulled into its stream); the session keeps
its close request, delivers the bytes and tears the link down itself. A CONNECT is refused ("WRONG busy") until that
session ends. A host object without the pending count keeps the strict rule.

**Layer 1, not built.** With layer 2, Pat no longer waits on the teardown. What layer 1 would still buy is one fewer
turn on the air at the close; it costs a wire change (the DISCONNECT carrying the sender's final sequence, so a lone
DISCONNECT cannot tear down over a hole) and a mixed DATA + DISCONNECT burst (the handoff moves to the DISCONNECT, and
control frames are routed differently from data). Left to the owner.

## Regression checks

With both changes: the stream liveness matrix (`scripts/run_stream_liveness.py`, 16 seeds) is unchanged, 383 of 384
outside the blackout, the one miss the record cap's `static-15-robust` seed 12 at 3000 B as before; 0 stalls, 0
integrity failures. The blast-radius gate: 2635 passed.

## Not done

Neither change has flown. The reverse-radio deep re-fly is the bench check for both.
