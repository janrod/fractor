# C1's fade cliff, measured: the controller does not descend — it climbs into the fade

**2026-09-25** · `RF-bench` (the hardware half) + `sim` (`arq/protosim.py`, T6) · no radio needed
for the simulation half

## The question, and why it was open

`prior_art_arq.md` "The fade cliff" records Mercury's finding on a disturbed NVIS path: the channel
is **ISI-limited, not SNR-limited**, so every SNR-driven controller reads a healthy channel while
the fast modes fail, and their trunk **stalled above the cliff instead of descending**. Three seeds
of an 8 KB transfer: trunk 22 B, fixed 3188/4572/4214 B.

That file states plainly what was missing for Fractor: *"Whether Fractor stalls the same way is
**unmeasured and testable without a radio**."* CLAUDE.md's C1 row carries the same "not started".

**It is now measured, from both directions, and the answer is worse than a stall.**

## Hardware: it does not descend

2026-09-25, FTX-1F → IC-7300, initiator drive swept down until frames failed
(`arq_recovery_and_the_fade_cliff_2026-09-25.md`). At the collapse point:

```
delivered=0B  keydowns=11  retx=40  rung_changes=0  tx_rung_final=8  peer_snr=1.5
```

**Forty retransmits and `rung_changes=0`.** The station sat on the anchor rung and never moved.

**CORRECTION (verified 2026-09-25, after this was first written): the hardware ladder contained no
rung below the anchor.** `two_station_exchange.py` never passes `--allow-cross-fs`, and
`station_v0_03.py:522-526` then filters the live ladder to rungs sharing the anchor's sample rate —
48 kHz. The 4 kHz robust rungs 16-21 **were not available to select**. So this run shows the
station not descending *within the coherent family*; it cannot show anything about reaching for a
robust rung, and an earlier version of this document wrongly implied it could.

## Simulation: it climbs

The hardware run cannot separate "the controller won't descend" from "the SNR genuinely fell".
`protosim` can, because `Scenario.p_loss` erases frames **independently of SNR** — which is
precisely an ISI-limited channel. Static **+12 dB@4k** (far above every coherent rung's floor) with
70% frame loss, 8 seeds, 3 kB payload:

| | result |
|---|---|
| climbed to a FASTER rung | **6 / 8** |
| stayed on the anchor | 2 / 8 |
| **descended** | **0 / 8** |
| robust rungs 16–19 ever selected | **never** |
| gave up | 7 / 8 |
| mean delivered | 1500 / 3000 B |

A representative history: `[8, 8, 8, 8, 6, 6, 6, 6]` — opens on the anchor (rung 8, floor 0.0 dB),
moves to rung 6 (floor +8.0 dB), holds it for the rest of the session, delivers **0 bytes**, gives
up. Seed 8 reached rung 5 (floor +12.0).

**CORRECTION: "climbs INTO the fade" overstates it.** A per-window trace shows the 8→6 move happens
on the **first healthy report (+12.0 dB), before the loss has been observed** — a correct upgrade on
the evidence available at that moment, not a response to failure. The real defect is what happens
next: the responder's OLLA saturates to −10 dB within four bursts (−1.79 → −4.41 → −7.38 → −10.0),
so **the receiver's evidence is consumed correctly** — and not one of those reports reaches the
initiator, whose `_peer_snr` stays frozen at 12.0 while its retry count climbs to 7. The sender
never learns. `arq/link.py:1581-1582` states the design: *"Sender timeouts touch retransmission
only, never rate."*

The loss sweep shows where it turns:

| p_loss | delivered | retx | rungs used |
|---|---|---|---|
| 0.0 | 3000/3000 | 0 | 5, 6, 8 |
| 0.3 | 3000/3000 | 9 | 5, 6, 7, 8 |
| 0.5 | 2000/3000 | 29 | 5, 6, 7, 8 |
| **0.7** | **0/3000** | 33 | **6, 8** |
| 0.85 | 0/3000 | 22 | 6, 7, 8 |

**Fractor's failure is not Mercury's stall, but not the "upgrade" either.** Their trunk held its
mode; ours has a **broken feedback path** — the receiver correctly concludes the rung is dead and
drives its report to the clamp, and the sender never hears it. In the simulation the ladder *did*
hold rungs 16-21 (confirmed via `fer_sources`) and the selector still never reached one, because
`olla_offset_db` clips at ±10 dB (`arq/link.py:822-826`) and rung 8 is priced error-free from a
reported +1.0 dB: from +12 dB the crawl family is **unreachable through the report channel by
construction**, whatever trigger fires.

## What this does NOT establish

**That descending would help.** `p_loss` is **rung-independent** in this model: every rung loses 70%
of its frames, so no rung is better and the fix has nothing to find. Mercury's real channel is the
opposite — slower modes survive ISI — which is why descending rescued their transfer. Measuring
Fractor's benefit needs a **rung-dependent** loss term in `Scenario` (slower/narrower rungs erased
less), which is an instrument change and therefore ungated.

So this result is one half of the case: **the trigger is provably absent.** The size of the prize
is not yet priced.

## The fix, on paper, and its falsifier

**CORRECTION: element 1 already exists on the commanding end.** `AdaptiveLink.observe_silence`
(`arq/link.py:772-788`) steps the reported SNR down one `olla_step_db` per silent in-session window
— *"A dead rung produces silence, not decode failures the receiver can count"* — wired through
`feed_outer_loop` → `absorb_window` → `snr_q`, and called by the station. An earlier version of this
document claimed "the trigger is provably absent". **That is wrong**, and the distinction matters:
silence *is* counted, by the receiver, and the resulting report never reaches the sender.

So the gap is not the trigger but the **handoff**, and three of Mercury's four elements really are
missing: downgrade-only probing with an unACKed window (2), a bounded asymmetric-link hold (3), and
a no-progress budget on the sender (4) — the initiator heard seven KEEPALIVEs with `retries=0`
while `retransmits` went 1→12.

**This is a turn-protocol change and is design-gated** (CLAUDE.md: Research → Solution → Review →
Gate → Code; nothing design-touching merges on an AI session's judgment).

**The falsifier, written before the sweep rather than after:** with a rung-dependent loss model in
which the robust rungs survive, an ACK-timeout trigger must raise delivered bytes at p_loss ≥ 0.7
**and** cost nothing at p_loss = 0 — where the current controller already delivers 3000/3000 and any
spurious downgrade would show as lost goodput. If it cannot clear both, it does not merge.
