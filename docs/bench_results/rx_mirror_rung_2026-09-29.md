# The listener could not hear a mirroring peer — 2026-09-29 (`RF-bench`, fixed on an owner go)

**Found** on the 0 dB robust-rung bench (IC-7300 ↔ FTX-1F, dummies, both receivers at ≈ 0 dB via
their own ATT + RF gain over CAT, `--allow-cross-fs`, 1 kB each way, detected ACK OFF — run 9).
Direction A, merged timelines of both stations: the IC-7300 flew DATA on **rung 19**; the FTX-1F
answered every burst with a KEEPALIVE on **rung 19**; the IC-7300 decoded the reply at **rung 20**
in 4 of 6 windows (missed, `burst_end_reason` ceiling) and at rung 19 in the other 2 (heard). Each
miss cost a 51 s resend cycle.

**Mechanism.** C1 S2's fade mirror (`AdaptiveLink._peer_fade_mirror`, owner gate 2026-09-26) makes
a station that hears its peer on a robust rung answer on that same rung — the fix for the receiver
that went on acknowledging on rung 8. But the listener's receive plan (`rx_pass_plan`) holds the
rungs its OWN REPORTS commanded (`rx_rungs`: newest and previous), the anchor, the peer's lean
control rung and the fade-listen rungs — never the rung it itself just keyed, which is precisely
what a mirroring peer answers on. The rate command said 20; the mirror said 19; nobody listened
on 19.

**Fix (owner go, 2026-09-29: "write it and go fix it").** The link records the rung it last keyed
**DATA** on (`_last_keyed_rung`), and `rx_pass_plan` adds it — only when S2 is on and the rung is a
robust one this ladder has, the exact counterpart of `_peer_fade_mirror`'s own test — before the
anchor pass (late replies at the floor make an early correct pass worth more than the anchor's). A
pass that is not needed costs nothing on a window that already decoded. The mirror itself is
unchanged.

**Three variants measured (`sim`, protosim, 8 seeds, against the tree before the fix):**

| variant | robust + fade set | standard set |
|---|---|---|
| (1) listen on our last keyed rung, ANY frame | 20 W / 4 L: fade→−6 1.41, fade→−18 1.21, fade→−13 1.13 (5/3); **static −15 seed 8 3434 → 5696 s** | — |
| (2) as (1) but the MIRROR follows DATA only | **fade→−6 completes 3/8** (was 8/8), fade→−13 0.56, static −15 0/8 — REJECTED | — |
| **(3) listen on our last DATA rung, mirror unchanged — SHIPPED** | **7 W / 0 L**: fade→−6 1.28, fade→−18 1.04, h6 1.03, rest identical | **10 W / 0 L**: fade→0 **1.22** (246 → 162 s), fade→−6 1.28, h6 1.03, coherent byte-identical |

0 integrity / liveness / exception violations in every arm.

**What (1) exposed, left for its own design (S2 ratchet).** Robust CONTROL is routed to its own
rung (18 below −17 dB). A peer mirrors that rung; once the listener could hear the mirrored reply,
the mirror's "deeper of the two" held both ends at rung 18, the slowest rung — seed 8 decoded on 18
in 94 of 100 windows. Before (1) the missed replies happened to break the loop. Variant (2) tried to
cure it by mirroring DATA only and broke S2 outright (in a fade the sender's traffic is control), so
the ratchet is a pre-existing S2 property that needs a gated design of its own, not a patch here.

**Related and not fixed here:** the bench also showed the listen window cannot absorb the peer's
decode latency at the floor (`ack_detected_bench_2026-09-29.md`, direction A at 0 dB), a separate
design item.
