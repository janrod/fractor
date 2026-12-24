# The ARQ recovery path runs on hardware — and the ladder does not descend when it should

**2026-09-25** · `RF-bench` (FTX-1F → IC-7300, dummy loads, 28.580 MHz PKTUSB, IC-7300 ATT 20 dB,
3 kB high-entropy payload) · `two_station_bench/session_e_partial.sh`

## Getting to a link that loses frames

Every completed session on 2026-09-24/25 reported **`retx=0`** — eight directions, ~14 kB. A clean
link never exercises selective repeat, and session D's −17.5 dB cut killed the session outright
(no rate report, desync). The recovery path lives in between, and the window turned out to be
narrow. Sweeping the initiator's drive with the responder held constant:

| initiator peak | responder heard | delivered | retx | outcome |
|---|---|---|---|---|
| 0.12 | +6.0 dB | 3072 B | 0 | clean |
| 0.10 | +4.0 dB | 3072 B | 0 | clean |
| 0.09 | +3.0 dB | 3072 B | 0 | clean |
| **0.08** | **+1.5 dB** | **0 B** | **40** | **collapse** |

**About 1 dB per 0.01 of drive in this region, and the whole transition from clean to collapse
happens inside ~1.5 dB.**

## Retransmission works

At peak 0.08 the initiator sent **62 DATA frames across 11 key-downs** for a payload needing ~20,
with **`retx=40`**, while only 3 of 10 receive attempts heard anything. The selective-repeat
machinery ran on real radios for the first time. `combines`, `anchor_rescues` and the
chase/ack-clear path are in the same log and are the obvious next thing to read frame by frame.

## The finding: rate control did not descend

```
delivered=0B  keydowns=11  retx=40  rung_changes=0  tx_rung_final=8  peer_snr=1.5
```

**`rung_changes=0`.** The initiator stayed on the **anchor rung 8** for the entire session — 40
retransmits, a peer reporting +1.5 dB, and not one step down the ladder. It retried the same rung
until both stations exited `rc=1`.

That is the **C1 "fade cliff"** shape, which CLAUDE.md records from Mercury and lists as
**unmeasured for Fractor**: *"their trunk stalled rather than descending"*, and the remedy they
implemented is to advance retries on **ACK timeout** — because a fade's only signature is silence
— plus downgrade-only probing and a bounded reverse-loss hold. Fractor's `observe_delivery` needs
the burst to *arrive*, so when nothing arrives there is nothing to observe and the controller has
no reason to move. This run is that hypothesis reproduced on hardware.

Rung 8's floor is 0.0 dB@4k and the peer was at +1.5, so the rung was marginally *above* its floor
on paper — which is exactly the case where a controller that only reacts to delivery has no
trigger, and a controller that reacted to repeated ACK timeouts would have dropped to rung 19 or
16 and very likely completed.

## Turnaround under loss is not the turnaround figure

The responder logged a **2.713 s median** against the 0.5 s slot here, versus 0.85 s in healthy
sessions. `summarize()`'s own comment warns about this: the span measures record-end → key-up, so
under loss it is dominated by listen and recovery windows, not decode. **The ~88-of-90 turnaround
statistic from the healthy sessions is the processing figure; this one is not** and must not be
pooled with it.

## Selective repeat succeeding: the middle case, found

An 8 kB high-entropy transfer (6268 B on the wire, ~52 frames) at **peak 0.095** delivered
**8192 B bit-exact with `retx=1`** in 11 key-downs. A frame was lost, retransmitted, and the
transfer completed — the ARQ recovery path running end to end on hardware, which neither the clean
sessions (`retx=0`, nothing to recover) nor the collapse (`retx=40`, 0 B delivered) could show.

Three 8 kB transfers across the window, all **delivered bit-exact**:

| initiator peak | responder heard | delivered | retx | wall |
|---|---|---|---|---|
| 0.095 | +1.0 dB | **8192 B** | 1 | 155 s |
| 0.087 | 0.0 dB | **8192 B** | 1 | ~320 s |
| **0.083** | **−1.0 dB** | **8192 B** | **12** | 167 s |

**8 kB delivered one dB BELOW rung 8's declared floor, with 12 retransmissions doing the work.**
That is selective repeat carrying a transfer to completion below the rung's floor — the capability
the ARQ layer exists for, with no hardware evidence at all before today.

**It also breaks the simple-threshold reading of the collapse.** The 3 kB session died at +1.5 dB
with retx=40 and 0 B; this 8 kB session **succeeded at −1.0 dB with retx=12**. Same link, lower
SNR, longer payload, better outcome. So the collapse is not an SNR threshold. A plausible
mechanism is that a longer transfer gives recovery more chances to make progress before the
no-progress budget expires — but that is a hypothesis these runs do not establish, and the 3 kB
collapse should be re-run before anyone leans on either number.

**Turnaround under load is NOT the turnaround figure.** The responder in this successful 8 kB
transfer logged a **2.260 s median** against the 0.5 s slot — versus 0.86 s in the short clean
sessions. The ~88-of-90 statistic from those sessions is a *short-clean-session* processing figure
and does not generalise to a loaded transfer, where listen and recovery windows dominate the span.

**The ladder held no rung below the anchor.** `two_station_exchange.py` does not pass
`--allow-cross-fs`, so `station_v0_03.py:522-526` filtered the live ladder to the anchor's 48 kHz
rate and the 4 kHz robust rungs 16-21 were never candidates. Every "did not descend" statement here
means *within the coherent family*. Re-running with `--allow-cross-fs` is the obvious next step and
is the only way to ask whether a robust rung would have been selected.

**And `rung_changes=0` in all three.** The initiator held anchor rung 8 through every transfer —
at +1.0, 0.0 and **−1.0 dB**, the last a full dB below the anchor's own floor. The ladder never
moved on a link that was working, that was at its floor, or that was below it. The C1 finding holds
for succeeding links, not just failing ones.

## Caveats

* One session at each drive. The 1.5 dB transition width is bracketed, not resolved.
* `delivered=0B` means the recovery *failed* here — this drive is past the useful partial-loss
  point. A level between 0.09 and 0.08 should show retransmission that succeeds, which is the
  configuration that would actually exercise `chase_evict` to completion.
* The responder was terminated and wrote no session record, so only the initiator's side of this
  session is known. (That it says so at all is the `summarize()` fix from earlier today.)
