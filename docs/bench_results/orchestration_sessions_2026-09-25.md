# The turn protocol runs, and its turnaround budget is exceeded on 39 of 40 turns

**2026-09-25** · `RF-bench` (FTX-1F ↔ IC-7300, dummy loads, 28.580 MHz PKTUSB, IC-7300 ATT 20 dB) ·
`two_station_bench/orchestration_sessions.sh`, sessions 201/202, two mirrored directions each

## Sessions

| session | payload | direction | delivered | done | key-downs | retx | rung changes |
|---|---|---|---|---|---|---|---|
| A | 1 kB | FTX→IC | **1024 B** | True | 3 | 0 | 1 |
| A | 1 kB | IC→FTX | **1024 B** | True | 3 | 0 | 1 |
| B | 3 kB | FTX→IC | **3072 B** | True | 3 | 0 | 1 |
| B | 3 kB | IC→FTX | **3072 B** | True | 3 | 0 | 1 |
| C | 3 kB **incompressible** | FTX→IC | **3072 B** | True | **5** | 0 | 1 |
| C | 3 kB **incompressible** | IC→FTX | **3072 B** | True | **5** | 0 | 1 |

Every session delivered its payload and closed cleanly. Combined with 2026-09-24's 29 B runs,
the turn protocol has now moved payloads in both directions across four station configurations
with **zero retransmits and zero failures**.

## The measured defect: the 0.5 s turnaround budget

| station | role | over slot | median | worst | reply latency |
|---|---|---|---|---|---|
| ftx1f | initiator | **4/4** | 0.659 s | 0.676 s | 0.423 s |
| ic7300 | responder | **6/6** | 0.847 s | 0.994 s | 0.550 s |
| ic7300 | initiator | **4/5** | 0.576 s | 0.647 s | — |
| ftx1f | responder | **6/6** | 0.880 s | **1.543 s** | — |

Session C, with the high-entropy payload, gives the largest sample:

| station | role | over slot | median | worst |
|---|---|---|---|---|
| ftx1f | initiator | **10/10** | 0.659 s | 0.727 s |
| ic7300 | responder | **14/14** | 0.864 s | 1.306 s |
| ic7300 | initiator | **10/11** | 0.579 s | 0.675 s |
| ftx1f | responder | **14/14** | 0.884 s | **1.543 s** |

**48 of 49 turns over budget in session C alone; ~88 of 90 across every session on both nights.**
The medians are near-identical between sessions — ftx1f initiator 0.659 s in both A and C,
ic7300 initiator 0.576/0.579, ftx1f responder 0.880/0.884 — so this is a **deterministic
processing cost, not jitter**. The guard
absorbs it — no turn exceeded slot+guard and there were no retransmits — so what is consumed is
margin, not correctness.

**It is receive-side processing, every time.** Median per-stage: `burst end→resolve` 0.113,
`localize` 0.115–0.128, `decode` 0.094–0.095 (1.000 passes), `build` 0.015, `PTT on`
0.003–0.063. Resolve + localize + decode is 0.32–0.35 s of a 0.5 s budget before anything is
built or keyed. This is H2's number, now on 40 turns instead of 3.

**The ftx1f responder's 1.543 s worst case has now appeared three times** — 2026-09-24, and both
session A and session C on 2026-09-25 — identical to the digit. Same station, same role. That is
a specific slow path, not scatter, and it is the single most profitable thing to profile.

## The payload trap, and why sessions A and B could not test ARQ

**3072 B and 29 B cost the same three key-downs.** The station compresses, and the prose payload
used here compresses **9.1×** (3072 B → 339 B; the 1 kB text goes 3.5×). So "3 kB" reached the
wire as a couple of frames and never produced a multi-frame burst, a lost frame, a selective
repeat or a single retransmit — the ACK machinery stayed idle because nothing failed.

Two consequences:

1. **A bench test meant to stress ARQ must use high-entropy payload**, or it silently tests the
   compressor instead. `rand_3k.txt` compresses 1.26× (3072 → 2437 B) and is what session C uses.
2. **Published goodput measured on prose is compression-dependent.** The compressor is doing
   real work on realistic text, which flatters any figure quoted without stating the payload's
   entropy.

## Still untested after these sessions

**Session C did NOT reach them either.** The incompressible payload did what it was meant to —
key-downs went 3 → 5 and wall time 34 s → 52 s, so ~20 frames really were on the wire — and
every one of them arrived. `retx=0` in all four directions of all three sessions.

**A clean link cannot exercise ARQ recovery no matter how much data you send.** Selective repeat,
retransmission and `chase_evict` only run when a frame fails, and at +27 dB peer SNR none does.
Reaching them requires a **marginal** link: session D drops the initiator's drive 0.15 → 0.02 →
0.012 (−17.5 and −22 dB) while the responder stays strong, so DATA frames fail while ACKs still
get through. That asymmetry is the configuration the 2026-09-24 robust-establish run hit by
accident, and it produced that session's most useful finding.
