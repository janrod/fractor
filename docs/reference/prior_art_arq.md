# Prior art — how HF ARQ protocols actually work

Fractor's link layer is being rebuilt (`docs/reference/prd_turn_protocol.md`) after the 6 m field test
failed to close a session. This document is the survey done first, so the rebuild copies
what four decades of HF data protocols already settled instead of rediscovering it.

Scope: the **link layer** — framing, acknowledgement, media access, turnaround, rate
feedback. Not waveforms. Fractor's PHY is a deliberate clean-sheet single-carrier design
(`design.md` §4) and nothing here argues with that. **The waveform half of the survey —
how other systems buy depth, diversity and coding gain — is
[`prior_art_phy.md`](prior_art_phy.md)** (2026-09-22).

Figures below are from each protocol's own specification where one is public, and are
attributed inline. Frame and turn duration across speed levels, with primary sources, is the 2026-11-09 survey
[`prior_art_turn_geometry_2026-11-09.md`](prior_art_turn_geometry_2026-11-09.md), which corrects the figures stamped
"Corrected 2026-11-09" below. They are other people's numbers, not Fractor claims — `RESULTS.md`
remains the home for ours.

## The systems

| | PACTOR-I / II | VARA HF | ARDOP | STANAG 5066 | Mercury |
|---|---|---|---|---|---|
| Origin | SCS, 1991/1994 | EA5HVK, 2018 | KN6KB, 2015 | NATO | Rhizomatica, 2026 |
| Open? | proprietary | proprietary (spec public) | public domain | NATO standard | GPL-3.0 |
| PHY | single carrier | OFDM | OFDM / 4FSK | any (STANAG 4539 etc.) | OFDM (FreeDV) |
| Turn structure | fixed 1.25 s cycle | one long frame + short ACK | one frame + short ACK | very long transmission | frame + control channel |
| Acknowledgement | control signal: 12 bit (P-I), 40 bit (P-II) | 842 ms FSK burst | 200 ms frame (rev 2.0) | per-D_PDU, delayed | 14-byte control frame |
| Window | 1 (synchronous) | 1 | 1 | **128**, selective repeat | 1 + HARQ |

Two families, and they answer the turnaround problem differently.

**The amateur family (PACTOR, VARA, ARDOP) is stop-and-wait with an asymmetric cycle.**
One data burst, one acknowledgement, alternating — structurally the same as Fractor's
`ArqSession`. They make it efficient not by windowing but by making the data burst long
and the acknowledgement *very* short.

**The military family (STANAG 5066) is windowed selective repeat.** Many small
independently-acknowledged units inside one very long transmission, with acknowledgements
deliberately delayed and batched to minimise turnarounds. Its sliding window is 128
elements and a single transmission can run to 127.5 seconds (the 8-bit EOT in 0.5 s units).

## The finding that matters most

Every one of these protocols makes acknowledgement cheap. Fractor does not.

| Protocol | Data burst | Acknowledgement | ACK as share of data |
|---|---|---|---|
| PACTOR-I | 0.96 s | 0.12 s control signal | 13% |
| PACTOR-II | 0.80 s short, 3.28 s long (bulk) | ≈0.21 s control signal (SCS; ARRL says 0.28 s) | 26% short, 6% long |
| VARA HF | 5225 ms | 842 ms FSK burst | 16% |
| ARDOP | 3.5–4.3 s long, 1.3–2.2 s short (rev 2.0) | 200 ms | 5–15% |
| Mercury | 1180–1213 B payload | 14 B control frame | ~1% (by payload) |
| **Fractor today** | **one k=972 block** | **one k=972 block** | **100%** |

Fractor's ACK costs exactly as much air as a full data frame, because the ARQ layer
zero-pads every frame to the PHY's information block and the PHY has only one block size.
That is the anomaly, and M1 measured what it costs: an ACK billed at 0.090 s under the old
cost model actually occupies 1.508 s (`RESULTS.md`).

Two independent design moves produce the cheap ACK, and they compose:

- **A separate, smaller control format.** PACTOR's control signal is 40 bits. Mercury's
  control frame carries 14 bytes against a 1180-byte data frame.
- **A different, more robust modulation for control.** VARA sends data as OFDM (PSK
  through QAM) but acknowledgements as two parallel FSK modulations — chosen partly for
  crest factor (6 dB PAPR on the ACK burst versus 9 dB on data), so the transmitter can
  run the short burst harder. Mercury states the principle directly: control frames always
  ride the most robust mode "so signalling survives when payload cannot."

Fractor already has the *rate* half of this — control frames take a more robust rung than
data (`arq/session.py`). It has none of the *size* half.

**A third payoff, found 2026-09-23 and larger than the airtime one: the split control plane is
what makes Chase combining work at all.** Chase needs the repeat to be the *same codeword*.
Fractor's data frames carry live `snr_q` / `doppler_q` / `ack_seq` / SACK, so a retransmission is
a different codeword by construction — 15 genuine combines delivered 0 bytes at −5 dB@4k, and
`AdaptiveLink.transmit`'s acknowledgement-state clear then discards **26–90% of repeats that were
already bit-identical** (`prd_chase_ack_clear_2026-09-22.md`). Mercury has no such problem and
says why in one line: *"retransmits are bit-identical (`tx_window[].buf`, same seq) so no
wire-format change is needed."* They can replay the buffer verbatim because **acknowledgement
state is not in the data frame** — it rides DATAC16, the same mode they deliberately never enable
HARQ on. When their fade-cliff work needed one more field on the wire (the peer's `rx_expected`),
it went on the MODE_ACK control frame, not the data frame.

So recommendation 1 below is not only the airtime fix. It is simultaneously the fix for a measured
0-byte Chase result and for a 26–90% loss of combinable repeats — **one structural change, three
workstreams** (the ACK pedestal, H3b, and the cheap-ACK waveform that is built and unwired).

## Nobody guesses at turnaround timing

Fractor's v0.01 stations record for a fixed `--listen` seconds after transmitting. That is
the defect (F1) behind the field failure, and it is the one thing no surveyed protocol does.

- **PACTOR budgets it as a constant.** The 1.25 s cycle is 0.96 s packet + 0.12 s control
  signal + **0.17 s idle explicitly reserved for propagation delay**. Everything is sized
  to fit the fixed cycle; PACTOR-II's longer 0.28 s control signal forced its packet down
  to 0.80 s to keep the same 1.25 s. Synchronous, and both ends know exactly when the
  channel reverses.
- **ARDOP measures it and negotiates.** Its leader runs 100 ms to 1000 ms, and the
  connection acknowledgement carries **one byte (repeated three times) reporting the leader
  length the receiver actually needed**, in tens of ms. Both stations converge on the
  shortest leader their keying chain tolerates. Its throughput figures budget 160 ms
  leader + 200 ms ACK + 400 ms total timing guard (rev 2.0; rev 0.3.1 said 160 ms ACK).
- **VARA does the same automatically**, stating that timing "will be different depending of
  distance, and processing time" and that it guarantees 100 ms for PTT switching.
- **STANAG 5066 sidesteps it** by making transmissions so long (up to 127 s) that
  turnaround is negligible, and by delaying acknowledgements to minimise the number of
  reversals.
- **Mercury publishes the arithmetic and the measured constants** (`docs/ARQ.md`, *"empirical
  values from NVIS HF path OTA testing"*): `ack_timeout = frame_duration + channel_guard +
  ACK_return_time`, rounded up, with `retry_interval = ack_timeout + 1 s`; **channel guard 400 ms
  after PTT-OFF** before the next transmission may start, and a 1.0 s TX period. Their ACK timeouts
  run 7–14 s per mode against frame durations of 3.7–7.4 s — i.e. **the cycle costs roughly 5.3 s
  on top of the frame, which is the same order as the frame itself.** This is the clearest
  statement in the survey that the pedestal is not a Fractor peculiarity: a shipped modem with
  measured OTA constants pays it too, and it is why their ladder ordering is picked on *goodput
  including the ACK cycle* rather than on raw bps (DATAC1 ≈ 50 B/s, DATAC17 ≈ 98, QAM16C2 ≈ 142).
  Fractor's WS-H 3.8× and Mercury's ~2× ACK-cycle tax are the same phenomenon at different
  frame lengths.

The lesson is uniform: either fix the cycle so both ends know it, or **measure the
turnaround and tell the peer what you measured.** Never guess, and never guess twice.

## Turn handoff is always explicit

ARDOP's is the most clearly specified and maps directly onto what Fractor needs. Roles are
named — ISS (information sending station) and IRS (receiving) — and **the ISS is the master
of frame timing**:

- `IDLE` — the ISS has exhausted its queued data. It does *not* itself transfer the turn.
- If the IRS has data and hears `IDLE`, it sends a data frame and thereby becomes the new
  ISS; the old ISS sees data and becomes the IRS.
- `BREAK` — the IRS interrupts mid-transmission to claim the turn; the ISS answers `IDLE`.
- If neither has data, the two sit in an `IDLE`/`ACK` exchange until data appears or the
  session times out.

VARA has the same primitives in its eight acknowledgement types: `BREAK` for changeover,
`QRT` for end of session, `REQ` when an ACK failed. PACTOR reserves control signal CS3 to
force a break-in.

Fractor has none of this. Turn ownership is inferred from strict alternation, which is
exactly defect F2.

## The lost-final-ACK problem is solved, and the solution is boring

Fractor's 400 m failure — data delivered, final ACK missed, initiator retransmitting into a
channel nobody was listening to — is the two-generals problem, and ARDOP handles it with a
rule worth copying verbatim:

> When received the receiving station sends an ID command followed by an END command and
> immediately goes to the DISC state. When in the DISC state **if another DISC command is
> received that matches the session ID of the previous connected session it replies with an
> END (using the previous connected session Session ID)**. This accommodates the case where
> the END replying to a DISC command was missed.

So: linger after teardown, keep the old session ID, and re-answer duplicate disconnects.
Bounded on the other side too — the station sending `DISC` repeats until it gets `END` or
the session timeout expires, then gives up and goes to the disconnected state regardless.
That is defect F4's fix, already specified and field-proven, and it is what the PRD called
"bounded and quiet" without knowing there was a precedent.

## Session identity — a gap Fractor did not know it had

VARA notes that "for each session, the ACK codes are different to avoid false commands when
2 stations are using in the same dial." ARDOP carries a session ID byte, exclusive-ORed
into the repeated frame-type field, and its teardown rule keys off matching that ID.

**Fractor frames carry no session identifier at all.** On a shared amateur frequency —
which is the only kind there is — a second Fractor pair within earshot would have its ACKs
accepted by the wrong station. Nothing in the field tests could have surfaced this, because
there has only ever been one pair on the air. This is a correctness gap, not an efficiency
one, and it is cheap to close while the frame format is already being revised.

## Rate adaptation: everyone closes the loop on delivery, not just SNR

- **PACTOR-II** spends two of its six control signals (CS4, CS5) purely on speed changes,
  and a sixth (CS6) on toggling packet length — so cycle *geometry* is negotiated, not just
  rate.
- **VARA** folds it into the acknowledgement itself: `ACK1` = received, `ACK2` = received
  and go faster, `ACK3` = received and go slower. Three states, no side channel, no cost.
- **ARDOP** puts a 5-bit constellation-quality field in both ACK and NAK.
- **Mercury** runs Outer-Loop Link Adaptation on top of SNR, and states the reason plainly:
  closing the loop on observed delivery rather than SNR estimates alone "stops the mode
  ladder oscillating on a fading path."

Fractor reports quantized SNR and Doppler and selects on expected goodput from them. It
**also closes the loop on delivery**, which the paragraph above used to say it did not:
`RateController.observe` is driven from `AdaptiveLink.observe_delivery` with each received
burst's decoded frames against its announced `burst_len`, and the correction rides the
reported SNR — receiver-commanded rate, the same place PACTOR puts CS4/CS5 and VARA puts
ACK2/ACK3. Closed 2026-09-07, moved to the receive side by WS2.y on 2026-09-13; the
reachability register carries it `required` and green (`olla_outer_loop`). Mercury's reason
for having it stands and is why this exists: an SNR estimate on a fading path is not a
reliable predictor of decode.

**Two timescales, and Fractor only has one of them.** Everything above is the *fast* loop —
adaptation inside a link, over seconds. The incumbents also run a *slow* one: MIL-STD-188-141
**ALE** keeps a **Link Quality Analysis matrix**, a persistent per-channel score from SINAD
and pseudo-BER exchanged in a three-way handshake, refreshed by periodic **sounding** and
used to rank frequencies *before* a link is attempted; its state machine has a SOUNDING state
outright. STANAG 4538 is the 3G version, MIL-STD-188-141D the 4G. That layer is the
incumbents' answer to "the channel has moved since last time", and it is not faster
adaptation — it is re-measuring and remembering.

Fractor has no equivalent: no LQA, no sounding, no per-frequency memory, and no notion of
choosing a frequency at all. Whether that costs anything is now a measurable question rather
than a hypothetical, because the channel's own timescales have been measured
(`docs/bench_results/sounding_campaign_2026-09-18.md`): **stationary over minutes, moving by
tens of times over the hour**. The fast loop covers the first; nothing covers the second.

### The fade cliff — a failure mode where the SNR reads healthy and the link is dead

`open-source`, Mercury `docs/FADE-CLIFF-DECISION.md` (merge-decision report, 2026-07). Added
2026-09-23; it is the one rate-control failure in this survey that Fractor's controller has no
defence against, and it was found on a real path rather than argued for.

Mercury measured a disturbed NVIS channel (7 ms delay spread, 1 Hz Doppler) at which delivery is
**flat from +16 dB down to +4 dB** — DATAC15 ≈ 80%, DATAC3 ≈ 33%, DATAC1 ≈ 11%. The link is
**ISI-limited, not SNR-limited**, so every SNR-driven controller reads a healthy channel while the
fast modes fail. Their trunk did not downgrade under it: transfers **stalled above the cliff**
instead of descending to the floor mode, because a fade produces *no ACK at all* and their
retry accounting only advanced on received evidence. Three seeds of an 8 KB transfer: trunk
delivered **22 B**, the fix delivered **3188 / 4572 / 4214 B**.

Four elements of their fix, in the order they matter:

1. **Advance the retry counter on ACK timeout**, not only on received failure evidence. A fade's
   only signature is silence, and silence must count.
2. **Downgrade-only probing with an unACKed window.** Their first attempt let the probe *upgrade*
   into a fade and cost a two-minute go-back-N stall — caught by their own round-1 A/B and fixed
   before merge. The probe may only go down.
3. **Bound the asymmetric-link hold** (`ARQ_REVERSE_HOLD_MAX = 3` consecutive holds, re-armed by a
   clean delivery), so a one-way path cannot pin the mode indefinitely.
4. **Never probe after the no-progress budget is spent**, so a dead peer ends in a bounded
   disconnect rather than an unbounded one.

**What this means for Fractor, concretely.** C1's "give the controller a model of time" is aimed at
the 5–7 dB/hour drift measured on real paths, which is a *level* problem. This is a different
problem on the same knob: a channel where level is not the binding constraint at all, and where the
correct response is a downgrade that no SNR reading will ask for. Fractor's `RateController` does
close on delivery (`observe_delivery` against the announced `burst_len`), so element 1's evidence
source exists — but the burst that produces it has to *arrive*, and under a fade none does. Whether
Fractor stalls the same way is **unmeasured and testable without a radio**: drive the two-station
testbed through a `ccir_poor`-plus-delay-spread arm that sits below the coherent rungs' cliff and
watch whether the ladder descends to rung 18 or starves. That belongs with C1.

**Their instrument is also worth noting.** The proof is a *deterministic two-FSM simulator* running
the real `arq_fsm.c` under a virtual clock and seeded channels, with an empirical per-mode PER model
measured separately — i.e. the channel is measured once with the raw waveform tools and then replayed
into the protocol, so protocol behaviour is reproducible across seeds. Fractor's two-station testbed
is the same idea; what it lacks is the seeded, virtual-clock determinism that lets a fix be A/B'd
against a specific failure.

#### What the give-up budget counts

Added 2026-09-26 for `prd_short_payload_frame.md` Step 3 (b). Fractor's session give-up
(`TurnConfig.max_burst_retries = 6`, `arq/turn.py` `_on_timeout`) counts listen *windows*, and a
window's length is whatever was keyed — 4 s to 46 s across rungs — so cheaper control frames
shortened the session's wall-clock life. The question was whether any incumbent has that shape.

- **Mercury — seconds of no forward progress, with a count loop nested inside that is not
  terminal.** `open-source`, source read at `mercuryv2` `638193b`. `ARQ_DATA_RETRY_SLOTS_DEFAULT = 10`
  (`datalink_arq/arq_protocol.h:251`) retries each frame at the mode's `retry_interval_s`, 8 s for
  the control mode and 12–15 s for data (`arq_protocol.c:92–97`), so one exhaustion is ~120–150 s.
  Exhaustion does *not* disconnect: it resets the counter, books the ten slots as failures for OLLA
  and the hard-loss floor, forces a downgrade probe and keeps transmitting (`arq_fsm.c:2455–2520`,
  whose comment reads "VARA-like persistence beats Pactor-like give-up"). The session ends only when
  `ARQ_NO_PROGRESS_TIMEOUT_S_DEFAULT = 180` s have passed since the last ACK that advanced `tx_seq`
  (`arq_protocol.h:440–448`), seeded at CONNECTED so it always has a baseline (`arq_fsm.c:193`). A
  separate keepalive path — `ARQ_KEEPALIVE_INTERVAL_S = 20`, `ARQ_KEEPALIVE_MISS_LIMIT = 5`
  (`arq_protocol.h:292–298`), counted at the fixed control-mode interval — is described in the
  header as "the normal disconnect path", with 180 s as the safety net above it.
  `ARQ_REVERSE_HOLD_MAX = 3` (`arq_protocol.h:412`) bounds *consecutive retries* attributed to
  reverse-path ACK loss while peer SNR looks healthy; it gates rate adaptation, not session life.
- **ARDOP — seconds.** `open-source`, pflarue/ardop `e27af04`. `ARQTimeout = 120` s
  (`src/common/ARDOPC.c:101`, host-settable 30–240, `HostInterface.c:358`), measured from
  `dttTimeoutTrip` (`ARQ.c:462`), which is re-armed on each new data frame and each ACK sent — not
  on a repeat. On expiry it sends ID and DISC and drops to DISC. Retry *counts* exist only for
  connect (`ARQConReqRepeats = 5`) and for the DISC/END handshake (5); a connected session has no
  count at all.
- **PACTOR — a count, but of fixed-length cycles, so it is time.** `vendor manual`, SCS PTC-IIIusb
  manual v4.1 (2012) §6.56. `MAXErr` default 70, range 30–255, is "how many consecutive faulty
  blocks or controls are permitted before the connection is aborted"; a received request block
  resets it, so it counts cycles without evidence of life, not cycles without progress. At the
  1.25 s short cycle 70 is ~88 s. The manual gives AMTOR's figure (140 packets, 63 s) but not the
  PACTOR-II long-cycle length, so the long-cycle wall-clock bound is not established here. 255
  disables the timeout, and the manual advises raising to 255 "if the link threatens to break".
- **STANAG 5066 — seconds, at the data unit, not the link.** `standard`, Edition 1.2 Annexes A–C.
  Each U_PDU carries a TimeToLive, converted on submission to an absolute TimeToDie and discarded
  when it passes; TTL 0 means "try forever" (Annex A). Link-setup retries are a configurable count
  with no default (Annex B), and the only numeric retransmission default found is 3 for the
  Data-Rate-Change management exchange (Annex C). No connected-state inactivity bound for ARQ data
  was found in these annexes.
- **VARA — not found.** The public specification rev 2.0.0 describes ARQ repeat and break but
  states no retry count, timeout or keepalive. Mercury's "VARA-like persistence" is its authors'
  characterisation, unsourced.

What they do while waiting is uniform: **every system keeps keying at its normal cadence and none
backs off or goes quiet.** Mercury retransmits the whole window every `retry_interval_s` and defers
only while its decoder holds sync on a peer transmission (500 ms steps, capped at 20); ARDOP repeats
the last frame every 1.5–2.1 s plus the measured remote leader (`ARQ.c:879–895`, floor 1 s at
`ARQ.c:250`); PACTOR's synchronous cycle continues by construction. Mercury also keeps adapting
downward while silent, but stops probing once the 180 s budget is spent.

**What this implies for a time-denominated hold in Fractor.** No incumbent bounds session life in a
unit whose length depends on what was keyed: the two with source (Mercury, ARDOP) count seconds since
last forward progress, and PACTOR's count is time because its cycle is fixed. The baseline to copy is
Mercury's two-level shape — a per-frame retry count that drives *rate* decisions and resets on
exhaustion, under a wall-clock no-progress budget that alone decides disconnect — with the station
transmitting at its normal cadence throughout. One caution the numbers make plain: the defaults
(ARDOP 120 s, Mercury 180 s, PACTOR ~88 s) would all give up inside Fractor's 602 s protosim fade,
and the only way any incumbent survives that is an operator-set "forever" (PACTOR 255, STANAG TTL 0).
So the incumbents supply the unit and the structure, not the value.

## STANAG 5066 Edition 4 — the standard moved, and it moved the other way

Edition 4 (May 2022) rewrote the parts of STANAG 5066 this survey leans on, driven by the
need to carry STANAG 5069 wideband waveforms. Isode's whitepapers on the enhancement
proposals behind it (S5066-EP2 … EP5) say why, and two of the changes land directly on
decisions Fractor has already taken.

**Data rate selection is now sender-controlled, and Fractor deliberately does the opposite.**
Edition 3's Data Rate Change was receiver-controlled and negotiated. Edition 4's Annex C
replaces it with Data Rate *Selection*, where the sender picks and the receiver's opinion is
advisory: single-byte EOW messages — type 8 "recommended speed for maximum throughput", type 9
"recommended speed for low latency data" — of which the specification says plainly that they
do not control the sender's choice. Fractor moved the other way on 2026-09-13 (WS2.y,
`331bab6`): the receiver commands, reporting *effective* SNR — its own measurement plus its own
OLLA offset — and the sender maps that value with no offset of its own.

Both are right, for different problems. Edition 4's stated drivers are duplex operation, non-ARQ
multicast (ACP142 over UDOP), and wideband waveforms the receiver autobauds off the preamble
anyway; in each there is either no reverse ARQ channel or no single peer whose view should bind
the sender. Fractor is point-to-point, half-duplex and always-ARQ, and its reason is a measured
failure that the sender-selects shape does not have a way to catch: with both ends running the
selection map against their own OLLA offsets, the chosen rungs disagreed on 24 of 26 bursts on
real radios, and a cleanly received 3-frame burst was discarded. One map, one wire number,
agreement by construction. The argument for keeping it is about the regime, not about the
mechanism being better in general.

**Two recommendations, not one — and this stack has the evidence for it.** The more useful
import is that Edition 4 splits the rate recommendation by what the data is for: EOW 8 for bulk
throughput, EOW 9 for the fastest speed with very low loss on short, latency-sensitive traffic.
Isode's parameter study states the rule behind it — for short messages, use a speed
significantly slower than the throughput optimum. Fractor has one criterion
(`RateController(criterion="goodput")`) and applies it to a 600-byte transfer and a 3 kB one
alike. The measured-channel run says the distinction is real here
([`bench_results/station_over_measured_2026-09-19.md`](../bench_results/station_over_measured_2026-09-19.md),
`sim` against measured fading): a wrong Doppler declaration at 600 B, 16 dB, 1 ms delay
delivered nothing in 26 key-downs, while the same wrong declaration at 3000 B recovered
bit-exact in 12 at 1291 bps. Over-reach is fatal on a short transfer and self-correcting on a
long one, which is the asymmetry the two EOWs encode. Unbuilt here, and a design change, so it
is an open question below rather than a plan.

**Where Fractor is ahead — the research Edition 4's own authors call outstanding.** Isode's
parameter recommendations are explicitly preliminary for skywave: SNR settles within 0.5 s on
groundwave but varies far more on skywave, and the study says substantial research is still
needed on intermediate-term variation, pending over-the-air validation. That is the gap the
sounding campaign measured
([`bench_results/sounding_campaign_2026-09-18.md`](../bench_results/sounding_campaign_2026-09-18.md),
`real-HF`): across 51 usable captures over roughly three hours, **no path stayed inside a single
CCIR profile band** — 88.8× between the lowest and highest spread on the equatorial path, 71.9×
auroral — while within one capture the channel is steady (interquartile window ratio 1.30 on the
best-supported record, against a 1.15 static floor). The station run adds a number to the
qualitative warning about skywave SNR: reported SNR reads 1.0–1.2 dB low on one-tap measured
fading and 2.2–2.4 dB low with 1–2 ms of delay spread (1200 B, 16 dB, 2.0 Hz declared truthfully),
against 0.1–0.2 dB on the static channel.

**The rest of Edition 4, and why most of it does not reach us.**

- **Window.** The 8-bit frame sequence number (window 128) becomes 16-bit, because wideband
  rates exhaust the sequence space. Fractor's window is 8, capped by the one-byte SACK bitmap,
  and the binding constraint is key-down airtime rather than sequence space. Item 8 below stands
  as written; Edition 4 does not move it.
- **Padding D_PDU (EP2)** fills otherwise blank transmission space and carries extra EOT/EOW.
  Convergent with the robust KEEPALIVE quiet probe in `arq/turn.py`, which exists for a different
  reason (soliciting a fresh ack while the receiver's frontier provably freezes) but makes the
  same move: idle airtime carries control.
- **CAS-1 pipelining (EP3)** cuts handshake overhead for small transfers. Fractor's burst-mode
  turn protocol and streaming receive already collapse more of it than this does.
- **Deprecations.** Annex G (waveform specifications) is deprecated and Annex I (frequency change
  procedures) removed outright, replaced by ALE. Waveform and frequency selection are now
  entirely outside STANAG 5066. That confirms the layering here — and it sharpens the two-timescale
  gap above, because the military stack delegates "which frequency, and is it any good today" to a
  layer Fractor does not have at all.
- **Hard links** (unused in Edition 3) removed; **Rank** removed; CSMA (Annex K) gains a slotted
  option for lightly loaded networks. None of it reaches a two-station point-to-point link.

**D_PDU size tracks the error rate; Fractor's frame size does not.** Isode's parameter study
recommends up to 1024 bytes in good conditions and 100–300 bytes when degraded, and reports sharp
performance peaks at specific sizes in poor conditions — the *unit* adapts. Fractor adapts burst
*length* (coherence-gated, `TurnSession._max_frames`) and holds the frame at k=972, k=1458 on
rung 0. Whether k should track the error rate has never been asked here, and the machinery to
re-chunk mid-session already exists (`_pending_k`). Cheap to sweep on the bench evaluator;
unmeasured, so it is an open question and not a claim.

## HARQ: Fractor has the parts and does not use them

PACTOR has offered Memory-ARQ since the 1990s — store soft values from a corrupted frame,
correlate with later copies, decode from the accumulation. Mercury implements Chase
combining and reports a measured result worth taking seriously: **0/130 frames delivered
single-shot at −5.8 dB, 61/130 with combining.**

Fractor has `fec/` IR-HARQ, validated, with a demo script. `ArqSession` does not touch it —
a failed frame is discarded and retransmitted from scratch. On the deep-fade rungs that
Fractor exists to serve, this is leaving a large, already-built gain unused.

## The one-way plane — delivering data with no return path

`open-source`, Mercury `docs/BROADCAST-FILE.md`, `docs/BROADCAST-WIRE-FORMAT.md`,
`docs/BROADCAST-NNCP-TRIAL.md`. Added 2026-09-23. **This is the single most useful idea in the
survey for Fractor — though its premise changed the day it was written; see the note below.**

Mercury carries a second, entirely separate data plane beside ARQ: a **RaptorQ fountain carousel**
with no acknowledgement, no negotiation and no return path. The file is encoded into a stream of
symbols and transmitted round and round; a receiver collects *any* symbols and decodes once it
holds slightly more than the file's worth. A station may start listening mid-transmission and lose
arbitrary stretches and still end up with the file — *"loss costs time, not correctness."*

Three design decisions are worth copying exactly:

* **Every frame is self-describing.** The transfer parameters (file length, symbol size, block
  count, symbol id) ride in all 8 bytes of every frame's header. That costs 8 bytes per frame and
  is what lets a receiver with no return path start decoding on the first frame it hears rather
  than waiting for a periodic configuration frame.
* **One source block wherever it fits.** The fountain's overhead is paid per block, so their
  library's default of 16 blocks needs **5–17% more frames**; worse, a loss pattern that happens
  to be periodic in the carousel **starves one block completely** — measured at 0 of 15000 symbols
  dropped, never decoding.
* **A session id distinguishes one file from the next**, so a receiver restarts cleanly instead of
  mixing symbols from two files into a decode that can never converge.
* **The filename travels inside the payload, and the parser treats it as hostile.** RaptorQ moves
  an opaque blob, so the basename rides in a small header ahead of the file — and *"a bundle
  arriving off the air is unauthenticated input from an unknown station"*, so their parser refuses
  any name containing a path separator or NUL, refuses `.` and `..`, and refuses a length field
  that disagrees with the buffer. **A receiver must not be talked into writing outside its own
  download directory by whatever the sender put in the name field.** This is the one
  security-relevant detail in the design and the easiest to omit when reimplementing, which is why
  it is recorded here rather than left to the A7 build.

**The measured behaviour is what makes this the right instrument for a one-way ionospheric test.**
A 5 kB file between two real modems through `ch`:

| mode | frame | 5 kB in | goodput | works to | fails at |
|---|---|---|---|---|---|
| QAM16C2 | 1213 B | **17 s** | 2353 bps | +17.2 dB@3k | +15.2 |
| DATAC17 | 1180 B | 31 s | 1290 bps | +7.2 | +6.2 |
| DATAC1 | 510 B | 50 s | 800 bps | +5.2 | +3.2 |
| DATAC3 | 126 B | 167 s | 240 bps | +0.2 | −1.8 |
| DATAC4 | 54 B | 695 s | 58 bps | **−6.8** | −7.8 |

*"Time is flat with SNR, then the mode stops working."* DATAC3 takes the same 167 s at +10 dB as
at +0.2 dB, because the carousel sends a fixed number of symbols per pass and the file completes
in one pass as long as enough decode. **The cliff is 1–2 dB in every case**, from which they draw
a conclusion that bears directly on our ladder: *"a mode chosen 3 dB above its floor is not
meaningfully more reliable than one chosen 1 dB above it; it is either decoding or it is not."*
Under fading the tax is airtime, not failure — adding multipath at each mode's AWGN floor costs
**+43–44%** more time rather than cliffing.

**Two operational traps they document, both of which would cost a flight day here.** A plane with
no negotiation has a **silent** total-failure mode: the mode must be set identically at both ends
(in their case in four places), and *"get one of them wrong and the receiver simply never decodes
— there is no error, because a mismatched frame is indistinguishable from noise."* And the cycle
count is the number to get right, because the asymmetry is brutal: **overshoot costs one frame,
coming up short costs the whole transfer.** Their rule is to send roughly twice the arithmetic
minimum, and on a fading path to budget for the loss rate on top (30% loss → about 1.4× the
frames). With no return path, `-c 0` — repeat until interrupted — is the defensible default.

**Why this matters here — restated 2026-09-23, hours after the section was first written.** This
was argued as the route around G3's blocker: G3 needs a second transmitting station and A6 had
established that 20 m offers no usable short path. **G3 was then unblocked the same day** — rungs 8
and 7 decoded bit-exact at the Philippines, 2900 km on 21.080 MHz at 52–61 W, and both carry
`max_burst_frames = 64` where every robust rung carries 1. The blocker was the band, not the power.

**The case for a one-way plane survives that, on different grounds, and is weaker.** What it still
buys is a *class* of result nobody has: one transmitter and the KiwiSDR fan-out turn A2's
*"20 bit-exact frame decodes"* into *"a file delivered over the ionosphere to N receivers"* —
delivered data, with no second operator, no scheduling, and no turnaround, ACK-path asymmetry or
peer transmitter to go wrong. It is the cheapest on-air result per unit of coordination that this
project can obtain, and it remains the only one obtainable solo. It is no longer the only route to
G3, and should be ranked against the two-station work rather than ahead of it.

**What it costs.** `fec.harq.IRScheme` gives us puncturing and LLR accumulation across a *finite*
set of redundancy versions (rates 2/3, 0.5) — not an unbounded fountain, so a real carousel wants
RaptorQ or an LT code and that is new work. The protocol itself is trivial: there is no state
machine. **Design gate — a new capability, not a defect fix.**

## Channel courtesy and station identification — two things Fractor does not have at all

`open-source`, Mercury `docs/ARDOP-IDEAS.md`, which is their own engineering evaluation of ARDOP.
Both items below were checked against this tree on 2026-09-23 and are **absent**, not merely
unwired.

**Listen-before-talk.** ARDOP's `BusyDetect3()` is a dual-band FFT carrier detector with an EMA
baseline, bandwidth-dependent thresholds and hysteresis, and it gates **connection initiation**
only — per its own inline comment it is *"only called while searching for leader"*, so once a
session is live the channel is yours. Mercury has an equivalent and arguably cleaner detector
(`modem/channel_busy.c`, EMA noise floor, `threshold_db`/`hysteresis_db`/`on_debounce_ms`/`hang_ms`)
reported to the host as `BUSY ON/OFF` — and a grep of their ARQ layer *"finds zero consumers"*.
Their summary of their own position is the most useful sentence in the document:

> Mercury has ARDOP's **sensor** but not its **reflex**.

**Fractor has neither.** No busy detector, no channel-occupancy sensing, and nothing gating any
transmit path on the channel being clear — while keying 25–45 s bursts on shared HF bands. Their
recommended design transfers directly: gate the outgoing CALL, the CALL retries and the CQ, never
in-session DATA or ACKs; and keep the state machine modem-agnostic by passing a
`bool (*channel_busy)(void)` callback rather than calling the modem from the FSM, so the unit
tests stay fake-driven. Note that this is a *different* problem from QRM rejection, which Fractor
does have on the receive side (`whiten_qrm`): one protects us from a neighbour, the other protects
the neighbour from us.

**Periodic station identification.** ARDOP emits a compact FEC-protected ID frame — callsign plus
Maidenhead grid, frame type `0x30` — every 600 s of operation. Fractor identifies by putting the
callsign in the **default** message: `scripts/stations/station_v0_03.py` sets
`CQ CQ DE {callsign} FRACTOR V0.03` only when `--message` is unset. Every real campaign passes
`--message`, so those transmissions carry no identification at all, and there is no periodic timer
anywhere in the tree. The station does warn loudly when the callsign is still `N0CALL`, so the
*operator* is identified in the log — but the *transmission* is not.

**This has the same shape as the −26 dB bandwidth finding**, which is why it is recorded here
rather than dismissed: a requirement that was never checked because no jurisdiction was named.
Stating the mechanism is not a ruling on the law, and the fix is cheap — a timer and a short frame
on the most robust rung, which is a waveform we already have.

## End-to-end integrity — every incumbent checks the message above the frame

Added 2026-09-28 as the research step for the owner gate of that day (item 3,
`docs/bench_results/integrity_2026-09-28.md`). The question: once a frame passes its CRC, what
checks the *message* before it reaches the user? `false_accept_2026-09-27.md` had found that in
Fractor nothing did — a below-floor decode whose header survived and whose payload did not passed
CRC-16 at 2⁻¹⁶ and its bytes were delivered every time.

**Evidence class: documented behaviour, read from the published specifications and from memory of
them. Not re-verified against source in this repo.** Treat the details below as the shape of each
answer, not as byte layouts.

- **STANAG 5066** protects each D_PDU header with a CRC-16, and each data-carrying D_PDU also
  carries a **CRC-32 over its segment of the C_PDU**. A segment that fails is discarded and
  selectively re-requested; the reassembled C_PDU goes to the client only when every segment has
  passed. So the check is per segment, and it is 32 bits wide where the header's is 16.
- **ARDOP, VARA and PACTOR** check each frame (a CRC-16 per ARDOP carrier frame, VARA's CRC-16 over
  a whole 5.2 s frame, PACTOR's per-packet CRC). None of them checks a message end to end; each
  leaves that to the host application.
- **Winlink's B2F**, the application all three carry, is where the message check lives. Each
  message is LZHUF-compressed, and the FBB block framing closes every message with a checksum. On
  a checksum error the receiving side reports it and disconnects, and the message is not marked
  sent: it stays in the sender's outbox and is proposed again in the next session. Nothing corrupt
  is delivered, and the recovery is the next connection, not an in-session repair.
- **TCP** is the canonical case for why the end points must check: a 16-bit checksum per segment
  above link CRCs still passed corrupted data at measurable rates in Stone & Partridge's traces
  (SIGCOMM 2000), which is the end-to-end argument of Saltzer, Reed & Clark (1984) measured in the
  wild. Applications that care add their own check.
- **Mercury.** This repo has not recorded a message-level check in its ARQ plane. Its protocol
  simulator's "0 integrity corruptions in 140 runs" compares delivered files in the harness; that
  is a test, not a protocol field. Its broadcast parser refuses a length field that disagrees with
  the buffer (above).

**The answer every one of them gives is the same**: a check wider than the frame's, over the unit
the user receives, and on a mismatch **deliver nothing**. B2F's recovery is to abort and resend
next session; STANAG's is to re-request the failing segment, which it can do because its check is
per segment.

**What Fractor copies, and what it improves.** The 2026-09-28 gate copies B2F's shape — one
check per message, abort on mismatch, the sender keeps the message — and STANAG's CRC-32 width. It
puts the check in the modem rather than the host application, so a Fractor station delivers
nothing unverified whatever program sits above it. And it adds one in-session repair B2F lacks:
the frame carrying the completion marker is rejected uncommitted on the first failure, so if that
frame was the corrupt one its resend completes the message; only a second failure aborts. A
per-frame CRC-32 on STANAG's model was the alternative and was rejected on measurement grounds:
it does not fit the 96-bit crawl block (72 + 32 = 104 bits), which is where the risk is highest
(`false_accept_2026-09-27.md`, "Design options").

## Where Fractor leads, and where Mercury does

Mercury is the open project closest to Fractor in scope and vintage — actively developed, full
stack, measured — so this is the nearest thing to a scoreboard the survey can offer. Both columns
are stated plainly because both are load-bearing: one is what a clean-sheet PHY bought, the other
is what being deployed bought.

**First, what their evidence actually is** — recorded because "Mercury is deployed, so it works"
is the kind of premise that hardens without being checked.

*Strong.* Their bench reproduces upstream codec2's published figures before any Mercury row is
trusted (DATAC13 exactly at 90/100 at −4 dB, DATAC4 within 0.5 dB). Their Watterson engine is
cross-checked against AE4JY PathSim to **±0.2 dB**, and that cross-check found and fixed two real
bugs in PathSim upstream. They A/B against their own prior release (v1.9.9 moves 0 bytes at
≈−4 dB where both newer builds complete). They label bench results as bench unprompted — *"No NNCP
bundle has yet crossed a real HF link. Treat the numbers as an upper bound."*

*Thin.* **No delivered-bytes or bps figure on real sky appears anywhere in the repository.** The
one OTA results section reports mechanism — holds engaging, OLLA climbing +0→+3 dB, the ladder
ascending on a −5 dB forward path — plus a real bug no bench produced. `OTA-PHASE-A-SNR-CALIB.md`
is a **test plan with a targets table**, not results. They abandoned their real-radio dummy load
for quantitative work and said why: its SNR *"varies a lot"* and *"multiple on-air runs swung
287–415 s on the same build."* Multi-frame bursts are dormant (`burst_frames == 1` everywhere), so
every published goodput carries the full ~5.3 s stop-and-wait ACK cycle, which they concede must
go before they can claim to beat VARA. And their fastest mode may not be reachable in the field at
all: QAM16C2 runs unclipped at **PAPR ≈ 10 dB**, which on their own bench shows up as *"~5 dB less
average signal power at the same ch gain setting."*

**That last row needs a correction rather than the endorsement it first got here.** It was written
as "A4's finding, arrived at independently" — and on 2026-09-23 A4's power-starvation corollary was
**retracted**: the coherent rungs measure 48–57 W against the crawl family's 48.6 W, equal or
better, so they were never power-starved. The fault was **sample PAPR read as envelope PAPR**, and
sample PAPR is ~3 dB for any sinusoid regardless of its envelope. Mercury's figure is a genuine
**envelope** property of an unclipped multi-carrier waveform and is almost certainly sound; ours
was the wrong quantity. The learning is the distinction itself, which will recur: **the number that
loads a PA is the envelope's peak-to-average, not the sample stream's**, and a constant-envelope
FSK waveform reading ~3.0 dB is reporting the sinusoid constant, not a property of the modulation.

**Fractor is ahead on the waveform, and it is not close.**

| | Mercury | Fractor |
|---|---|---|
| deepest **merged** rung | DATAC15, **−10.75 dB@4k** (AWGN, 90%) | rung 18, **−20.0 dB@4k** (fading, FER 0.07) |
| deepest prototype | 32-MFSK, −14.05 @ 33%, **not merged** | — |
| Eb/N0 at ~57–68 bps | 12.45 dB (MPP, 81%) | **7.50 dB** (`ccir_moderate`, FER 0.076) |
| best Eb/N0 any rung | 8.86 dB (DATAC1, MPP) | **6.84 dB** (rung 4); rung 8 at 7.76 beats every military serial-tone rung too |
| spectral density at the top | 3100 bps / 2100 Hz = **1.48 bps/Hz** | 4629 bps / 2648 Hz = **1.75 bps/Hz** |
| waveform floors validated on a **real ionospheric path** | **none published** | rungs 16/17/18 bit-exact to **8828 km**, and since 2026-09-23 the **coherent** rungs 7 and 8 at 2900 km; `sim` floors accurate to ~2 dB and *conservative* |
| delay spread at the deep rungs | **their worst measured channel** — 7 ms NVIS is ISI-limited, DATAC1 at 11% delivery, flat from +16 to +4 dB | 17.5 ms symbols make `ccir_poor`'s 2 ms **0.114 of a symbol** — structurally immune, though §13 item 3 has not yet proven it |
| −26 dB occupied bandwidth | RF bandwidth tabulated; **no −26 dB or jurisdiction analysis in their docs** | measured, found illegal in the USA at 3082 Hz, fixed by narrowing to 2000 Bd → **2648 Hz** |
| keying guarded by a band plan | not documented | every path through `radio.band_plan.check_transmit`, emission-mode aware, on the dial the rig **reads back** |
| Doppler-gated rate selection | no | yes — no surveyed amateur protocol does this |

Two of those deserve emphasis because they are the project's own bets paying off. **Rung 8's
7.76 dB Eb/N0 is better than every rung of the military serial-tone ladder and every Mercury
fading point** — that is `design.md` §4.2's single-carrier turbo-equalizer choice, measured.
And **their worst measured channel is one our deep rungs should not notice**: they lose an NVIS
path to ISI at 7 ms of delay spread while our 57 Bd tone waveform sees a ninth of a symbol.

**Mercury is ahead on everything that surrounds the waveform.**

| | Fractor | Mercury |
|---|---|---|
| two-way ARQ on real sky | **none** | sessions between Brazilian stations, mode climb + restage observed |
| Chase combining delivering bytes | 15 combines, **0 bytes** at −5 dB | 0/130 → **61/130** at −5.8 dB3k, in production |
| a one-way plane usable with one station | none | the broadcast carousel above |
| separate control plane | built, tested, **unwired** | DATAC16, load-bearing, HARQ deliberately off on it |
| seeded virtual-clock protocol A/B | none | 108 runs, 9 channels × 6 seeds, **0 integrity corruptions in 140** |
| listen-before-talk | **no sensor** | sensor, no reflex |
| periodic station ID | none | (ARDOP's, evaluated for adoption) |
| deployment | one station script | Debian/Windows/macOS packages, TCP TNC, three GUIs, Reticulum |

**The two projects are strong in exactly complementary places.** We
have a waveform validated over the ionosphere and no link to put on it; they have a link proven in
the field and a waveform that stops 9 dB above ours. Neither project has quantitative on-air
performance — theirs is qualitative mechanics, ours is frame decodes — and both link layers are
proven almost entirely in simulation.

## Where Fractor is genuinely different

Not everything should be copied.

- **Single carrier, not OFDM.** VARA, ARDOP and Mercury are all OFDM. Fractor's turbo
  equalizer is the deliberate alternative (`design.md` §4), and the deep-SNR floor mode has
  no counterpart in any of them — VARA bottoms out around 60 bps, Fractor at 0.19 bps.
  Nothing in this survey challenges that choice.
- **Per-frame CRC on small units.** VARA sends one 5.2 s frame under a single CRC-16, so a
  single fade costs the whole burst; it compensates with aggressive rate adaptation. On the
  flutter channel Fractor targets, small independently-checked units plus selective repeat —
  the STANAG 5066 shape — is the better fit, and it composes with the IR-HARQ above.
- **Doppler-gated rate selection.** No surveyed amateur protocol gates rate on a measured
  Doppler spread. Fractor's good-channel rungs do.

## What this changes in the turn protocol

Ranked by leverage, against `docs/reference/prd_turn_protocol.md`:

1. **Add a short control-frame format.** The single biggest structural anomaly. Requires a
   second, much smaller PHY block for control — a real change below the ARQ layer, and the
   one piece of this that is not purely link-layer work. Everyone else has it. **Re-ranked
   2026-09-23:** it also carries acknowledgement state out of the data codeword, which is the
   precondition for Chase combining ever delivering a byte — see the third payoff above.
2. **Negotiate turnaround timing instead of guessing it** (ARDOP/VARA auto-timing). This is
   a better fix for F1 than the PRD's "derive the listen window from the announced burst",
   because it *measures* the real keying chain rather than modelling it.
3. **Adopt ARDOP's teardown rule verbatim** — linger, match session ID, re-answer duplicate
   disconnects, bound the retry side by a session timeout. Closes F4.
4. **Add a session ID to the frame header.** Correctness gap, cheap now, and the teardown
   rule in (3) depends on it.
5. **Take ARDOP's `IDLE` / `BREAK` handoff semantics** for F2 rather than inventing turn
   primitives.
6. **Feed delivery outcomes into rate control, not just SNR** (Mercury's OLLA).
7. **Wire the existing IR-HARQ into the retransmit path.**
8. **Reconsider the window size.** AX.25 connected mode defaults to 7, STANAG 5066 uses
   128 — 65536 since Edition 4, which widened the sequence number to 16 bits for wideband
   rates. The PRD's one-byte selective-ack bitmap caps Fractor at 8. That is defensible
   against AX.25 but far below the military design, and the airtime cap may not be what
   binds first.

Items 2–5 are small, well-specified, and mostly independent of the windowing work. Item 1
is the largest and the highest-value.

## Open questions this survey did not settle

- **Is VARA's advertised rate delivered or raw?** The specification quotes 60–7536 bps
  "net data rate"; a reported real email transfer ran at 6782 bps. If that is delivered
  goodput on a good path, it is well above anything Fractor's ladder can reach — but the
  comparison needs Fractor's own delivered number measured the same way, which is the
  outstanding hardware-in-the-loop experiment in `docs/archive/adversarial_review.md`. **Do not quote
  the two side by side until that exists.**
- ~~**PACTOR-III/IV cycle geometry** is not public~~ Corrected 2026-11-09: the SCS P3 / P4 protocol documents and
  ITU-R M.1798-2 Annex 3 give 1.25 / 3.75 s cycles (long path 1.4 / 4.2 s) and the bytes per cycle at every level; only
  the control signal's duration is unpublished ([survey](prior_art_turn_geometry_2026-11-09.md)).
- **STANAG 5066's D_PDU structure and exact selective-repeat rules** need the standard
  itself; the public summaries give the window size, the delayed-acknowledgement principle
  and Edition 4's architectural changes, but not the wire format. The Edition 4 reading here
  is from Isode's whitepapers rather than the standard, and the two of them number the EOW
  messages differently — the parameter study's proposed #9/#10 are not EP4's final #9/#10 —
  so treat any byte-level detail above as unverified. Nothing in this survey turns on it.
- **Should rate selection fork on what the data is for?** STANAG 5066 Edition 4 recommends
  two speeds, one for bulk throughput and one for short latency-sensitive traffic
  (EOW 8 / EOW 9); Fractor has one criterion for both. The asymmetry is measured on this
  stack — a bad rate seed kills a 600 B transfer at 16 dB and is recovered from by 3000 B
  ([`bench_results/station_over_measured_2026-09-19.md`](../bench_results/station_over_measured_2026-09-19.md))
  — but what a short-transfer criterion should actually be, and whether the sender knows the
  transfer length early enough to use it, is unanswered. Design change: needs the full
  research→gate path, not a patch.
- **Should the frame size track the error rate?** STANAG 5066 sizes its D_PDU to conditions
  (up to 1024 bytes good, 100–300 degraded); Fractor holds k=972 and adapts burst length
  instead. Sweepable on the bench evaluator, and never swept. Until it is, "burst length is
  the right knob and frame size is not" is a hypothesis.

## Frame parameters against Mercury (2026-10-09)

Source read of Mercury (`Rhizomatica/mercury@mercuryv2` 5d619f5, GPL-3, design reference only)
beside the shipped wire format ([`PROTOCOL.md`](../PROTOCOL.md) §5). The mode-level half and the
conversions are in [`prior_art_phy.md` §15](prior_art_phy.md#15-the-ladder-against-mercury-and-the-incumbents-2026-10-09);
the plan that acts on both is [`prd_engineered_ladder_2026-10-09.md`](prd_engineered_ladder_2026-10-09.md).

| | Mercury | Fractor | others |
|---|---|---|---|
| header | 8 B: framer, subtype, flags, session, tx_seq, ack_seq, SNR (1 dB), ack_delay (`arq_protocol.h:30-56`) | 72 bit: ver, type, seq, ack, rate_idx, SNR, Doppler, session, flags, burst_len, length | PACTOR-4 status byte + CRC-16 |
| CRC | 16 | 16 | 5066: 16 on header, 32 on data |
| codeword / payload | 768 bits / 30 B (DATAC15) … 16200 / 1213 B; MFSK 1600 / 98 B | k = 972 / 110 B (1458 / 171 B on rung 0; 96 / 1 B crawl), fixed | PACTOR-4 1656–20700 bits; 5066 D_PDU ≤ 1024 B, sized to the error rate |
| frame airtime | 3.70–7.40 s incl. ≈0.66 s preamble; MFSK 13.5 s (`arq_protocol.c:60-77` at `da50806`) | coherent 0.40–1.58 s (rung 22 2.95 s); robust 8.6–45.8 s | PACTOR-4 3.75 / 1.25 s cycle; VARA 5.225 s |
| preamble | ≈ 0.66 s + postamble, unique word | 0.128 s + 0.41 s keying bracket (coherent); L48–L384 (robust) | VARA ≈ 0.52 s; MIL 0.6 / 4.8 s |
| pilots | 20% + CP | dense 29% (runs of 20), lean 11% (runs of 12) | PACTOR-4 13.4% (runs of 32) |
| frames per key-down | 1; carousel min(30 s / frame, 15), 30 s key-down, 30 s turn quantum, 45 s cap (`carousel.c:64-89`, corrected 2026-11-09) | ≤ 16 frames / 15 s coherent; 1 robust | PACTOR-4 1 |
| ACK / control | 14 B on DATAC16 (3.74 s, ≈ −10.5 dB@4k AWGN), fixed below the data entry; MFSK tone pattern 0.64 s | detected ACK 0.54 s; short control 96 bit on rung 19 geometry; CONNECT and control on rung 8 | PACTOR-4 control signal unpublished (0.12 s is PACTOR-I's; corrected 2026-11-09); VARA 842 ms FSK |
| timing | guards 700 / 900 ms, ACK cycle ≈ 5.3 s, retry 8–18 s | T = 0.5 s, G = 1.0 s | PACTOR-4 synchronous 1.25 / 3.75 s |
| rate change | sender picks from peer SNR + OLLA (target first-try FER 0.30) + backlog; MODE_REQ / MODE_ACK after the window drains; never upgrades when the backlog fits one frame (`arq_fsm.c:598-700`) | receiver-commanded through a shared rule, Rate Idx in every header; OLLA target 0.10; no hysteresis (both ends select statelessly from the wire report; the stateful selector's 1 dB is `known_dead`, corrected 2026-11-14) | 5066 Ed4: sender decides |
| start mode | most robust data mode (DATAC15), 10 s hold | anchor rung 8 (+1.3 dB) | — |

**Fractor's deviations with no measurement behind them** (the project copies the incumbents'
link layer unless a deviation is measured): fixed payload per frame (every incumbent scales it
with the mode; "never swept" in "Open questions this survey did not settle" above; taken up 2026-11-08 as the turn geometry, [W-slot](prd_turn_slots_2026-11-08.md)); no step hysteresis at all on the live path (Mercury +5 dB and 2
clean ACKs; with a measured Doppler the stateless choice flapped 12/11/0 on MPG, `stack-sim` 2026-11-14); no postamble; opening and control on rung 8 rather than below the data entry (the
detected ACK and short control frame narrow, not close, this). The implicit receiver-commanded
rate change is an owner-gated deviation (WS2.y); whether that gate cited a measurement is open.

## The in-session carousel — Mercury's data unit stopped depending on the mode (2026-10-11)

Source read of `Rhizomatica/mercury@mercuryv2` dee652f (`docs/CAROUSEL-REPORT.md`,
`docs/CAROUSEL-SPEC.md`, `datalink_arq/rs_erasure.h`; GPL-3, design reference only). Merged
2026-10-03, after this file's 2026-10-09 frame read above took its snapshot from 5d619f5.

* **The unit.** A session's data is cut into 24-byte pieces (23 when the session starts on the MFSK
  floor), grouped into blocks of up to 96 pieces under a systematic Cauchy Reed–Solomon erasure code
  over GF(256): any K distinct pieces rebuild a block. A rung carries `ppf = (payload − 6) / 24`
  pieces per frame, from 3 on MFSK to 50 on QAM16C2, so *"a block survives any mode change."*
* **The receiver drives.** It polls ("N frames in mode M" plus each block's need) and runs link
  adaptation on what arrived; the sender keys only when asked.
* **What it is measured against.** Mercury's own stop-and-wait plane: on air (bench radios into dummy
  loads) 185 vs 274–291 s for 2 KB each way and 341–361 vs 549–565 s for 8 KB; in simulation stop-and-wait
  finished 0 of 20 runs on NVIS and 3 dB fading where the carousel finished all. Those gains are over
  one-frame-per-ACK; Fractor already flies up to 16 frames per turn with selective acknowledgement.
* **What is left for Fractor.** Fractor cuts chunks at the transmit rung's block size `k` and, when a
  rate change moves `k`, re-cuts from the receiver's next-expected chunk and drops its out-of-order
  hold (`arq.turn.TurnSession.rechunk`). A rung-independent unit recovers exactly those discarded
  frames. STANAG 5066 reaches the same property by segmenting into D_PDUs whose size follows the
  error rate, not the waveform. Measured as programme step C:
  [`prd_data_unit_2026-10-11.md`](prd_data_unit_2026-10-11.md).

## Receive planes — what Mercury decodes in every window (2026-10-17)

Source read of `Rhizomatica/mercury@mercuryv2` `e31b520` (`modem/modem.c` `rx_thread` and
`rx_worker_thread`, `datalink_arq/arq_modem.c`), for BACKLOG R-anchor.

* **Two planes always run.** The receive thread tees every 8 kHz chunk to a control decoder pinned
  to DATAC16 (`ARQ_CONTROL_MODE`, about −10.5 dB@4k on AWGN, below every payload mode) and to a
  payload decoder on the session's current mode. A third, MFSK, listener runs only while listening
  for calls (`modem.c:2796–2850`, `3077`). `arq_modem_preferred_rx_mode`: "Always receive in control
  mode (DATAC16) to catch all frame types" (`arq_modem.c:200`).
* **The control plane is never capped or switched off**: not when idle, not in a session, not at
  the MFSK floor where DATAC16 cannot decode (its tee has no condition). Its cost was measured, not
  avoided: the idle search is "~90 % of RX CPU (issue #162)". The fix was to stop serialising the two
  decoders on one lock and give each plane its own thread (`modem.c:83–118`, `2122–2135`).
* **Decoding follows sync.** FreeDV's OFDM receiver trial-syncs on its preamble correlator and
  demodulates only once synced (`modem.c:2249–2256` handles a false trial sync on a control burst).
  A window with no preamble costs the correlator, not the LDPC decoder. ARDOP's leader detection has
  the same shape.

What it means for Fractor:
* **The anchor in every receive plan** (owner gate 2026-09-14) is the incumbent's shape: Mercury's
  control plane is the same always-on safety net. Confirmed.
* **The anchor's cost is not the incumbent's.** The anchor pass runs the full decode on every rung-8
  slot in the window whether or not a preamble is there. The burst-length stop ends a real burst
  early, so silence is what pays every slot. That is the decode-silence cost the CFAR acquisition gate
  ([`prd_acquisition_gate.md`](prd_acquisition_gate.md)) was built to remove; it ships opt-in and
  idle-only. Mercury's control mode also sits below its data entry, while Fractor's anchor is rung 8
  at +1.0 dB, above the robust rungs, so in a deep session it hears nothing by construction.
* **The slot cap** (R-anchor's second form) has no incumbent baseline; the incumbents decode after
  sync. The proposal that copies them is [`prd_r_anchor_2026-10-17.md`](prd_r_anchor_2026-10-17.md).

## In-session deferral on the decoder's sync — Mercury (2026-10-25)

Source read of `Rhizomatica/mercury@mercuryv2`, `datalink_arq/arq_fsm.c` (2026-10-25). Mercury keys around a peer
it can hear inside a session, not only at call setup. `peer_is_transmitting()` returns busy when the energy detector
(`g_cbs.channel_busy`) reads busy **or** `decoder_hears_frame()` holds, a decoder sync hold
(`now < last_rx_sync_ms + ARQ_CHANNEL_SYNC_HOLD_MS`). Its consumers:

- `car_io_peer_keyed()`: the connected-session carousel's listen-before-talk; data and keepalive frames are
  scheduled around peer activity.
- `disconnect_must_wait()` (DISCONNECTING): DISCONNECT waits while the peer transmits.
- `call_must_wait()` (CALLING): a CALL retry waits in `ARQ_CHANNEL_DEFER_MS` steps, capped at
  `(frame_ms + ARQ_CALL_DECODE_WAIT_MS) / ARQ_CHANNEL_DEFER_MS + 1`.

This corrects the "Mercury: none" row of [`prd_insession_collision_2026-10-23.md`](prd_insession_collision_2026-10-23.md)
§2: Mercury's ARQ consumes the busy signal, and the decoder half reaches below any energy detector. It is the
baseline for H-overlap's decoder-sync defer (owner 2026-10-25).

## Receive while waiting or decoding — ARDOP never stops listening except to transmit (2026-11-22)

Source read of `pflarue/ardop` branch `master` (live fetch 2026-11-22, no hash recorded; Linux path only), for the
2q opening ([PRD](prd_opening_gapless_2026-11-22.md)). `ardopmain()` (`src/common/ARDOPC.c`) calls
`PollReceivedSamples()` on every pass of its main loop with no protocol-state check; only `CheckTimers`,
`TCPHostPoll` and `MainPoll` are skipped in RXO mode. `PollReceivedSamples()` (`src/linux/ALSASound.c`) hands each
full capture block to `ProcessNewSamples` under `if (Capturing && Loopback == FALSE)`. `Capturing` is cleared only by
`StopCapture()`, whose comment reads "Stopcapture is only called when we are about to transmit"; `SoundFlush()` calls
`StartCapture()` after unkeying, which resets the demodulator to `SearchingForLeader`. Inside `ProcessNewSamples`
(`src/common/SoundInput.c`) the only protocol-state exit is `ProtocolState == FECSend`; the leader search and the sync
stages check no ARQ state. So an ARDOP station hears a frame that starts while it is waiting on a timer or handling the
last decoded frame, and is deaf only while it keys. Not confirmed: the `StopCapture` call sites themselves (the claim
rests on the comment) and the Windows sound path. VARA is closed; its receive loop is not documented.

## How fast the incumbents answer, and what their timers assume (2026-11-22)

The research step for BACKLOG 2q after its bench run (owner: "research into incumbents first"). Sources: Mercury
`mercuryv2` at `33efac4` (release 1.9.25; `datalink_arq/arq_protocol.h`, `arq_protocol.c`, `arq_fsm.c`,
`carousel.c`), VARA's specification rev 2.0.0, ARRL's PACTOR-I/II pages (SCS's PACTOR-3 paper now redirects to
the SCS home page and was not read), ARDOP's receive loop (the section above).

| | receives | decode allowed after a frame ends | the caller's wait for an answer |
|---|---|---|---|
| PACTOR-I/II | synchronous, both ends locked to the cycle ("PACTOR is a synchronous transmission system") | inside the 0.17 s idle of a 1.25 s cycle, which also covers propagation and turnaround | the fixed cycle |
| VARA HF | not documented | not stated; a 5225 ms DATA frame and an 842 ms ACK make an ACK "every 6 seconds", so decode and both turnarounds fit in a fraction of a second | "automatic timing adjustment ... depending of distance, and processing time"; 100 ms for PTT |
| ARDOP | always, except while keying (source) | real time: the demodulator runs on each capture block | measured and negotiated (leader length in the ACK) |
| Mercury | always: every chunk teed to always-on decoders (2026-10-17 read) | budgeted: `D_OFDM_MS 1000` ("the latest S decodes an M keydown: OFDM"), `D_MFSK_MS 4500` ("on air ~3.7 s after the unkey") | the CALL interval runs from the CALL's PTT-off (8 s after a 3.74 s DATAC16 CALL; an MFSK frame + 10.5 s); a CALL is held while a decoder holds sync on an arriving frame, then until it could have decoded (`call_must_wait`, at most one floor frame + `ARQ_CALL_DECODE_WAIT_MS` 5 s); retries ranked per station pair |

The common shape: each incumbent decodes a frame within a small, known fraction of its cycle, and sizes the caller's
wait from that figure. None of them has to answer a frame long after its peer stopped listening, so none needs to
defer a reply. Mercury, the one with a slow mode, writes that mode's decode time into its timers.

**Fractor against it (`RF-bench`, 2026-11-21/22, 32 sessions, the responder's idle window).** A robust rung-7 CONNECT
resolved 0.6–0.9 s after it ended (4 sessions), incumbent class. A coherent rung-3 CONNECT resolved 4.9–20.0 s after
it ended, median 9.5 s (28 sessions): a median 6.2 s still in the poll loop after the frame, then 4.1 s of final
decode. The initiator listens 5.13 s after its 1.99 s CONNECT. Windows whose robust detector ran no decode resolved
4.9–8.3 s after the frame, those that ran two 12.2–22.9 s: the coherent CONNECT trips the robust preamble detector,
and each decode it schedules re-reads the whole idle buffer. That is a correlation, not traced. So the gap 2q closes
(audio arriving while a window decodes goes unsearched) exists only because the coherent idle decode is about ten
times slower than any incumbent's, and the initiator's timer assumes an incumbent's.

## Unacknowledged data across a speed change — who re-cuts, and how (2026-11-09)

The research step of the reopened data-unit PRD ([`prd_data_unit_2026-10-11.md`](prd_data_unit_2026-10-11.md) §6).
The question: when the rate changes while data is unacknowledged, what does each incumbent do with those bytes?

| system | ARQ shape | unit on the wire | at a speed change | evidence |
|---|---|---|---|---|
| ARDOP | stop-and-wait, one frame outstanding | bytes from the head of an outbound queue | the next frame takes `min(capacity, queued)` bytes from the queue head at the new frame type; bytes leave the queue only on ACK | source read, `pflarue/ardop` `e27af04`: `GetNextFrameData`, `RemoveDataFromQueue` on DataACK, `SendData()` after a NAK with a shift (`ARQ.c`) |
| PACTOR 1–4 | stop-and-wait, one packet per cycle | packet data field, sized by the speed level | "the data contained in each unacknowledged 200-baud packet is automatically repeated at 100 bauds", in several smaller packets | ARRL PACTOR description; PACTOR-2/3 only in outline |
| TCP | sliding window, SACK | byte sequence numbers; SACK names byte ranges (RFC 2018) | repacketization is free: a new MSS re-cuts the stream and no sequence number changes | RFC 793 / 2018 |
| 3GPP RLC AM (LTE, NR) | selective repeat | SN per SDU plus a 16-bit byte segment offset (SO) | a retransmission that does not fit the new grant is re-segmented; each segment keeps the SN and carries its SO | TS 36.322 / 38.322 §5.2 (from secondary sources and patents; normative text not re-read) |
| STANAG 5066 | windowed selective repeat over D_PDUs | C_PDU segments, a maximum size fixed per link, CRC-32 each | the modem is a serial pipe, so any segment fits any rate; rate changes the duration, not the unit | Isode EP4 / EP11; Edition 4 text not re-read |
| Mercury | carousel | 24-byte pieces under an erasure code | each mode carries a whole number of pieces, so "a block survives any mode change" | source read 2026-10-11 (above) |

Two classes, and Fractor is in the second. Stop-and-wait protocols (ARDOP, PACTOR) get portability for free: one
frame is ever outstanding, its ACK is unambiguous, so the next frame is cut fresh at the new size from a byte queue.
Windowed protocols (TCP, RLC AM, STANAG, Mercury) keep many units unacknowledged, and every one of them names data by
a position that does not depend on the transmission: bytes (TCP), SN + byte offset (RLC), or a fixed piece (STANAG,
Mercury). None names it by an index into a cut that the rate change re-cuts. Fractor flies up to 64 frames a burst
under selective acknowledgement and names chunks by an 8-bit index into the cut at the transmit rung's `k`: the one
combination none of them uses. The safe-point gate, the quiet probe and `built_k`'s retarget all exist to make it
work (`arq.turn.TurnSession.rechunk`).

Fixed pieces do not fit Fractor's range. A frame's payload runs from 5 B (the 96-bit crawl block) to 637 B (rung
15), 127×. A piece small enough for the crawl block leaves rung 15 carrying ~1300 pieces in flight, which needs a
16-bit piece index anyway. So the baseline to copy is TCP's and RLC's: an absolute byte offset per DATA frame and a
byte frontier in the acknowledgement, with RLC's 16-bit width.


- [VARA HF Modem Specification rev 2.0.0](https://sbcara.org/wp-content/uploads/2025/08/VARA-Specification.pdf) — Jose Alberto Nieto Ros, EA5HVK, April 2018. Frame durations, ACK types, timing, PAPR.
- [ARDOP Specification rev 0.3.1](https://winlink.org/sites/default/files/downloads/_ardop_specification.pdf) — Rick Muething, KN6KB, March 2015. ARQ protocol rules (Appendix D), auto-timing, frame table.
- [ardop (pflarue) — About_Ardop](https://github.com/pflarue/ardop/blob/master/docs/About_Ardop.md) — current maintained implementation.
- [PACTOR protocol description](http://ecjones.org/pactor.html) and [ARRL PACTOR](https://www.arrl.org/pactor) / [PACTOR-II](http://www.arrl.org/pactor-ii) — cycle timing, control signals, memory ARQ.
- [The PACTOR-3 Protocol](https://www.p4dragon.com/download/PACTOR-3%20Protocol.pdf) — SCS.
- [STANAG 5066 (Wikipedia)](https://en.wikipedia.org/wiki/STANAG_5066) — sliding window size.
- [STANAG 5066: The Standard for Data Applications over HF Radio](https://www.isode.com/whitepaper/stanag-5066-the-standard-for-data-applications-over-hf-radio/) — Isode. Sublayer architecture, per-D_PDU acknowledgement, delayed ACKs, 127 s transmissions.
- [STANAG 5066 Ed4](https://www.isode.com/whitepaper/stanag-5066-ed4/) — Isode. Edition 4 (May 2022) against Edition 3: 16-bit frame sequence number, Annex C Data Rate Selection, Padding and Extension D_PDUs, slotted CSMA, hard links and Rank removed, Annexes E/G/H/I deprecated or replaced.
- [Data Rate Selection in STANAG 5066 for Autobaud Waveforms (S5066-EP4)](https://www.isode.com/whitepaper/data-rate-selection-in-stanag-5066-for-autobaud-waveforms-s5066-ep4/) — Isode. Sender-controlled selection, advisory EOW 8–12, the five deficiencies of Data Rate Change.
- [Optimising STANAG 5066 Parameter Settings for HF and WBHF](https://www.isode.com/whitepaper/optimising-stanag-5066-parameter-settings-for-hf-and-wbhf/) — Isode. D_PDU sizing against error rate, interleaver choice, transmit length, and the outstanding intermediate-term-variation research.
- [STANAG 5066 Update Plan](https://www.isode.com/whitepaper/stanag-5066-update-plan/) and [Extension Protocol Series](https://www.isode.com/whitepaper/stanag-5066-extension-protocol-series/) — Isode. The EP series (EP2 padding D_PDU, EP3 CAS-1 pipelining, EP4 data rate selection, EP5 large window) and which of it reached Edition 4.
- [Mercury](https://github.com/Rhizomatica/mercury) / [mercury.hermes.radio](https://mercury.hermes.radio/) — Rhizomatica, 2026; branch `mercuryv2`, receive planes read at `e31b520` 2026-10-17; re-read 2026-09-23 (`docs/ARQ.md`, `docs/FADE-CLIFF-DECISION.md`, `docs/MODES.md`, `docs/HARQ-FINDINGS.md`). Split control/data channel, Chase combining, OLLA gear-shifting, delivery-driven downgrade under a fade cliff, published OTA timing constants. **GPL-3.0-or-later — read for design, never for code:** Fractor is PolyForm Noncommercial 1.0.0 and the two licences are incompatible in both directions.
- [SCS PTC-IIIusb manual v4.1](https://www.qsl.net/lcares/manuals_files/manual-ptc-iiiusb.pdf) — SCS, 2012. `MAXErr` (link timeout in cycles), `MAXSum`, `MAXDown`/`MAXUp`, `CYcle`.
- STANAG 5066 Edition 1.2 [Annex A](http://www.n2ckh.com/MARS_ALE_FORUM/S5066AnnexA_v1_2.pdf), [Annex B](http://www.n2ckh.com/MARS_ALE_FORUM/S5066AnnexB_v1_2.pdf), [Annex C](http://www.n2ckh.com/MARS_ALE_FORUM/S5066AnnexC_v1_2.pdf) — U_PDU TimeToLive/TimeToDie, link-setup retries, DRC retransmission default.
- [ardop (pflarue) source](https://github.com/pflarue/ardop) at `e27af04` — `ARQTimeout`, repeat interval; `master` 2026-11-22 for the receive loop (`ARDOPC.c` `ardopmain`, `ALSASound.c` `PollReceivedSamples`, `SoundInput.c` `ProcessNewSamples`); Mercury `datalink_arq/` at `mercuryv2` `638193b` for the give-up constants.
- [IL2P specification](https://packet-radio.net/wp-content/uploads/2020/10/il2p-specification0-4.pdf) and [FX.25](https://en.wikipedia.org/wiki/FX.25_Forward_Error_Correction) — AX.25 successors for fading HF.
- J. Stone and C. Partridge, "When the CRC and TCP checksum disagree", ACM SIGCOMM 2000; J. H. Saltzer, D. P. Reed and D. D. Clark, "End-to-end arguments in system design", ACM TOCS 1984 — why a message check belongs at the end points.
- Winlink B2F / FBB compressed forwarding protocol description (winlink.org, F6FBB) — per-message checksum above the modem, abort-and-requeue on a checksum error. Cited from memory for its shape, 2026-09-28; no copy is kept in this repo.
- [AX.25 2.2 specification](https://www.ax25.net/AX25.2.2-Jul%2098-2.pdf) — connected mode, window K=7, SREJ.
- [ARRL: PACTOR](https://www.arrl.org/pactor) — CS4 speed-change request and the repeat of an unacknowledged 200-baud packet's data in several 100-baud packets.
- 3GPP TS 38.322 (NR RLC) — the AM segment offset (SO, 16 bits, bytes from the start of the SDU) and re-segmentation on retransmission; read through [Devopedia: 5G NR RLC PDU](https://devopedia.org/5g-nr-rlc-pdu) and patent text, 2026-11-09.
- [Variable C_PDU Segment Size (S5066-EP11)](https://isode.com/whitepapers/S5066-EP11.html) — Isode. The rule that only the last segment of a C_PDU may be short.
