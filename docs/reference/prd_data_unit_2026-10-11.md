# PRD — a rung-independent data unit (ladder consistency programme, step C)

**Status: Default-on built 2026-11-09 (§6.7, owner), uncommitted: D1 and D2 hold with §6.8's window and §6.10's two
liveness fixes, and D3 holds on stack-sim (§6.11); D4 (the bench) not yet run.** Before: built behind `FRACTOR_DATA_UNIT=bytes`; both
§6.4 falsifiers fired as written, mechanisms named (§6.6).
The revisit condition is met: a designed turn geometry gives each robust rung its own k, and without a
rung-independent unit the session strands ([turn-slots PRD](prd_turn_slots_2026-11-08.md) Step 1b).

**Before (2026-10-11): parked, no wire change: the falsifier fired (§5).** Owner gate 2026-10-11 ("copy the
three things"), on the condition every default in the programme carries: build only what its
pre-written falsifier lets through. Review: [`ladder_review_2026-10-11.md`](ladder_review_2026-10-11.md).
Re-read 2026-10-14 with the re-cut stall counted, which this PRD's oracle did not: still parked
([`prd_block_boundary_2026-10-14.md`](prd_block_boundary_2026-10-14.md) §7: removing the wait buys at most
1.136×, and costs the −18 dB fade 0.942×).

## 1. Research

* **Mercury** (in-session carousel, merged 2026-10-03; [`prior_art_arq.md`](prior_art_arq.md#the-in-session-carousel--mercurys-data-unit-stopped-depending-on-the-mode-2026-10-11)):
  24-byte pieces under a Reed–Solomon erasure code, blocks of up to 96 pieces, any K rebuild a
  block; each rung carries a whole number of pieces, so a block survives any mode change. Its
  measured gains are over its own stop-and-wait plane.
* **STANAG 5066**: D_PDU segments sized to the error rate, not the waveform; selective repeat over
  segments.
* **Fractor today**: chunks are cut at the transmit rung's block size `k` (96 / 972 / 1458 / 3888
  bits); a rate change that moves `k` re-cuts from the receiver's next-expected chunk, and the
  receiver drops its out-of-order hold (`arq.turn.TurnSession.rechunk`, `_rx_ooo`). Since rungs
  23/24 (k = 3888) sit beside k = 972 rungs mid-ladder, `k` changes inside the coherent family.

## 2. Solution, if built

Copy the unit, not the carousel: a fixed piece of P bytes (Mercury 24) that every rung carries a
whole number of, so a rate change never invalidates a received piece. The erasure code is a
second, separable element (it saves feedback precision and tail turns, which Fractor's selective
ACK already mostly provides) and is not part of this step. Cost: a DATA-frame wire change (piece
indices in place of chunk sequence numbers), overlapping the byte-position v5 design
([`prd_byte_position_arq_v5.md`](prd_byte_position_arq_v5.md)) and A6's frame change.

## 3. Review — the measurement that decides, written before the run

The unit can recover exactly the frames the receiver discards at a re-cut. `scripts/
run_data_unit_oracle.py` counts them in protosim (faithful channel, chain-priced selector, burst
16, `good` and `moderate`, 3 kB and 20 kB, 8 seeds) as a share of data frames sent.
**Falsifier: build only if that share reaches 10% in at least one scenario; below 10% everywhere,
park with no wire change** (the payload-aware precedent). Known-good check: a forced k = 972 → 3888
re-cut registers its two held frames (done before the run).

## 4. Gate

Owner GO 2026-10-11 for the programme, conditional on §3.

## 5. Outcome (`sim`, protosim)

The 8-seed grid (40 scenarios) discarded at most 3.6% of data frames everywhere but one cell,
`moderate` +2 dB with 3 kB: 6 of 58 frames (10.3%), all at rung 8 ↔ rung 23 re-cuts (k 972 ↔ 3888).
On 6 frames that crossing was not a measurement, so the same criterion was re-read at 32 seeds in
the boundary cells (`good` +2, `moderate` 0/+2/+4): worst **2.4%** (6 of 252 frames, `moderate`
+2 dB, 3 kB), 0.0–1.4% elsewhere. Below 10% everywhere: **parked, no wire change.** A
rung-independent unit can save at most ~2% of airtime on this ladder; Mercury's measured gains come
from replacing stop-and-wait, which Fractor does not fly. Revisit if the ladder grows more block
sizes mid-ladder (the v5 renumbering or step 8's duration-sized codewords would). Rows:
`results/ladder_consistency_2026-10-11/data_unit_full.json`, `data_unit_confirm32.json`.

## 6. Reopened 2026-11-09: byte positions on the wire

### 6.1 Problem, traced

The derived turn geometry ([design.md §4b](../design.md)) gives rungs 4–9 and 14 their own k. protosim `static-15-robust`
then completes 0 of 16, and every seed runs the same way (one-seed trace, `FRACTOR_TURN_GEOMETRY=derived`, seed 1):
the first DATA burst is cut at the anchor's k = 972 before the re-cut to rung 14's 1462 (a cross-fs move keeps
build-then-re-cut, `AdaptiveLink.tx_on_anchor_fs`). `transmit_rung` retargets it to the only rung still carrying 972,
the coherent anchor, where it is lost at −15 dB. The re-cut then waits for a safe point (an ack covering everything
sent) that never comes. The initiator keys 16 quiet-probe KEEPALIVEs in 600 s, the stall count passes
`recut_stall_turns`, and the session gives up with 0 B delivered. Both halves exist because a chunk is named by its
index in a cut, which a re-cut renumbers.

### 6.2 Research

[`prior_art_arq.md`](prior_art_arq.md#unacknowledged-data-across-a-speed-change--who-re-cuts-and-how-2026-11-09):
the stop-and-wait incumbents (ARDOP, PACTOR) re-cut every frame from a byte queue; every windowed one (TCP, RLC AM,
STANAG 5066, Mercury) names data by a position the transmission does not change. Fixed pieces do not span Fractor's
5–637 B payload range, so the baseline is TCP's and RLC AM's.

### 6.3 Solution

**Baseline copied:** RLC AM's 16-bit byte offset on every DATA frame and TCP's cumulative byte frontier in every
acknowledgement. **Improvement:** none to the unit itself; what it buys is the designed geometry (turn-slots PRD
Step 1b) and, if it wins, the deletion of the safe point, the quiet probe and `built_k`'s retarget.

Wire, version nibbles 7 (full) and 8 (compact deep DATA), emitted only under the switch, so a mixed pair reports a
`VersionMismatch`. Every type shares one 56-bit prefix, so the decoder's a-priori claims (`arq.known_frame`: version,
rate index, session id, the top bits of length and burst length) sit at fixed positions whatever the type:

| bits | field | width | note |
|---|---|---|---|
| 0–3 | version | 4 | 7 |
| 4–6 | type | 3 | |
| 7–11 | rate idx | 5 | |
| 12–19 | SNR | 8 | |
| 20–27 | Doppler | 8 | |
| 28–35 | session id | 8 | |
| 36–40 | flags | 5 | |
| 41–45 | burst len | 5 | |
| 46–55 | length | 10 | |
| 56–71 | DATA: offset | 16 | the first payload byte's position in the stream, mod 2¹⁶ |
| 56–63 | other types: SACK | 8 | §8.4's bitmap, in strides (below) |
| 72–87 / 64–79 | ack | 16 | the receiver's byte frontier, mod 2¹⁶ |

DATA headers grow 72 → 88 bits; control headers 72 → 80, so a 96-bit lean control block holds no payload. The one
lean frame that carried one, the integrity DISCONNECT, moves its reason byte into its SACK field. The compact deep
DATA frame (version 8) is version 6's with a 16-bit offset in place of the 8-bit Seq: 38 header bits, 5 payload
bytes, 94 of 96 bits.

Rules:
* **Placement.** The receiver places each DATA frame at its offset (unwrapped against its frontier), delivers the
  contiguous prefix, and holds what lies past a gap. A rate change no longer drops the hold.
* **Re-cut.** The sender re-cuts the unacknowledged stream at the new k the moment the rung changes, with data in
  flight or not: a frame from the old cut that still lands is placed by its offset. An ack frontier that falls
  inside a queued chunk re-cuts from that byte. No safe point, no quiet probe.
* **SACK stride.** Bit j says the receiver holds every byte of `[ack + (j+1)·S, ack + (j+2)·S)`, where S is the
  payload of one DATA frame on the rung of the most recent DATA frame it decoded. The sender reads it with the
  stride of its last DATA burst. When the two agree (always, unless the receiver missed that whole burst), the bits
  match §8.4's exactly. When they disagree, a range can be misread for one turn: an extra resend, or a resend
  delayed a turn, never lost data, because a chunk still retires only on the cumulative frontier and the range at
  `ack` is always resent.
* **Detected ACK tag.** The parity of the 16-bit byte pointer's set bits, in place of the chunk pointer's low bit
  (a byte pointer's low bit moves only when a burst's payload total is odd).
* **Window.** In flight never exceeds 2¹⁵ bytes (asserted where today's `< 128` chunk assert sits); the worst rung
  is 15, about 16 frames × 637 B ≈ 10 kB inside its 15 s burst.

**Cost.** +16 bits on every DATA frame (1.6% of the anchor's 972-bit block, 1.1% of rung 0's, 0.3% of rung 15's; the
compact frame keeps its 5 B). +8 bits on every control frame, and no payload on a lean one. A wire break, and
`known_frame` keeps a second field table under the switch. Forecloses nothing the switch-off build has.

### 6.4 Review: the measurements that decide, written before they run

protosim, 16 seeds, the station's ACK model (`--ack-model detected`), the 13 cells of the turn-slots Step 1b runs,
against the shipped build on the same seeds:

1. **Known-good first.** A unit test re-cuts with a burst in flight, k 972 → 1462 → 96, and delivers bit-exact; the
   traced seed above (`static-15-robust`, seed 1, derived geometry) delivers its 60 B.
2. **F1: the unit costs nothing on today's ladder** (`FRACTOR_DATA_UNIT=bytes` alone). It fires if any cell's
   goodput falls below 0.98× the shipped build, a cell completes fewer sessions, or any integrity or liveness
   invariant breaks.
3. **F2: the unit lets the geometry ship** (`FRACTOR_DATA_UNIT=bytes FRACTOR_TURN_GEOMETRY=derived`). The turn-slots
   Step 1 rule: it fires below 1.10× on a robust cell (−8 dB@4k and below), below 0.98× on any other, or if a
   cell completes fewer sessions.
4. **F3: correctness under churn.** The session fuzzer and the stream liveness fuzzer under the switch: zero
   integrity violations and zero stalls.

protosim prices data FER by rung, not k, so it cannot see a floor that moves with k (Step 0: ≤ 0.36 dB on
`moderate`). stack-sim (three machines) and the bench follow; neither is reachable 2026-11-09.

### 6.5 Gate

Owner 2026-11-09: "Do option 1": build behind the switch, default off. Default-on, and deleting the chunk-index
machinery it would retire, is a later gate on §6.4's results.

### 6.6 Outcome (`sim`, 2026-11-09)

[Record](../bench_results/data_unit_protosim_2026-11-09.md). Known-good holds (the traced seed delivers; the fuzzer's
re-cut churn, 830 re-cuts with data in flight, delivers every episode; no scenario changes its violations). **F1 and F2
both fire as written**, on the four coherent cells (0.83–0.93×) and static −15 (0.84× alone, 0.98× with the derived
geometry, against a 1.10 bar). The coherent cells are one 3 kB message whose 950 B stream fills exactly two 475 B
frames; a 1–20 kB sweep puts the unit's coherent cost at 0.989–1.000× elsewhere. Static −15 loses because the unit
flies the rung the selector chose, where the shipped retarget flies rung 14 below its floor (0.958× with that retarget
kept). The unit alone gains 1.17–1.87× on every fade cell at −13 dB and below and completes 3 of 16 sessions in the
1200 s fade (shipped: 0). The derived geometry adds ≤ 0.07× on top. The verdict is the owner's.

### 6.7 Default-on: the gate and its falsifiers, written before the build

Owner 2026-11-09: "I say yes if you're standing behind this being the engineering superior solution". That yes
overrides §6.4's F1 and F2, which fired as written; §6.6 names both mechanisms (one 3 kB message on a frame
boundary; static −15's loss is the selector's near-floor pricing, which the shipped retarget hides). Recorded as an
override, not a pass.

**Build.** The byte layout becomes the only layout (version nibbles 7 full, 8 compact; a version-5/6 peer is reported,
not parsed). Deleted, git keeps them: the switch, the chunk-index layouts, the re-cut safe point and
`_ack_synced`'s wait, the stall escape and `recut_stall_turns`, the quiet probe, the receiver's hold drop on a rate
change, and `transmit_rung`'s retarget of a stale-k burst (a burst built at the wrong k is rebuilt,
`TurnSession.rebuild_burst`). `built_k` stays: a burst still names the block it was cut for. The derived turn
geometry is not part of this gate and stays behind its own switch.

**Falsifiers.** The default-on fires, and does not reach `main`, if any of these holds:

* **D1, the deletion changed behaviour.** protosim (13 cells, 16 seeds, `--ack-model detected`) differs from §6.6's
  `bytes` arm in any cell by more than seed noise (goodput beyond ±2%, or a completion count).
* **D2, correctness.** The session fuzzer (every scenario, 100 seeds) shows a violation outside the designed
  retry-exhaustion prefixes, or the stream liveness fuzzer a stall outside its blackout.
* **D3, real time.** stack-sim on three machines, the default-on build against `d7ce8e1` (shipped) on the same
  scenarios (+12, −2, −6 dB@4k): fewer sessions delivered, or below 0.90× goodput at +12 dB (stack-sim's run-to-run
  spread is wider than protosim's).
* **D4, the radios.** 5a B1c, flown on this build: any leg not bit-exact.

### 6.8 The compact frame's acceptability window (found during the build, 2026-11-09)

**Problem, measured.** Version 7's compact frame fills 94 of the 96 bits (a 16-bit offset where v5 had an 8-bit
index) and leaves 2 zero tail bits where v5 left 10. Re-run with the 2026-10-17 false-accept method
(`run_v5_item3_compact.py --false-accept`, recovered from `da351a1^`; 2,000,000 uniform 96-bit blocks, layout pass
rate before the CRC; bar: full + compact within 2× of v4's full frame), the compact layout passes 2.44e-4 against
v5's 5.0e-7: **2.40×, over the bar** that retired v5's 7-byte layout at 3.13×. §6.3's cost line ("94 of 96 bits")
was not checked against it, and protosim cannot see it (it models no noise decodes).

**Research.** TCP's segment acceptability test (RFC 793 §3.3): a segment outside the receive window is dropped
before any field is acted on. RFC 5961 §3 tightens that window against blind injection on the same arithmetic, a
random segment entering with probability window / 2³². The compact frame already rests on receiver context: its
session id is not sent but seeds the CRC.

**Solution.** The wire stays as built. A compact frame parses only if its offset unwraps to within `COMPACT_WINDOW` =
1024 bytes either side of the receiver's frontier (`Frame.from_bits(..., frontier=)`, fed by `absorb_window`
beside the session id). The sender keys no compact frame ending more than 1024 bytes past its oldest unacknowledged
byte; the frontier is at or past that byte, so a stale acknowledgment only makes the sender stricter. The window
filters and never resolves: the full offset is on air, so a frame outside it is dropped and resent, never placed
elsewhere. That is what rules out the two alternatives. A 4-byte cap restores v5's rate exactly but spends a fifth
of the crawl rungs' payload on zero bits. A 12-bit offset resolves the missing high bits from the frontier and writes
5 bytes in the wrong place whenever the sender is more than 2 kB stale.

**Review, written before the build.** It fires if (1) the compact rate with the window exceeds the 2× bar; (2) the
session fuzzer or the stream liveness fuzzer regresses with the window applied; (3) a sender stale by more than the
window fails to complete bit-exact (its resends fall outside the receiver's window and are dropped as noise);
(4) D1 moves. Fallback: the 4-byte cap.

**Outcome (`sim`).** (1) 1.15e-5, **0.52×** (±2048: 0.56×; ±512: 0.47×; 9–32 events each on 2 M blocks, matching
2⁻¹² × 2W/2¹⁶; the unit test checks the window's 1/32 on 20,000 CRC-valid frames). (2) Session fuzzer, 100 seeds,
compact frames parsed through the receiver's window: the same 10 retry-exhaustion prefixes as without it, nothing
else. (3) `test_a_sender_stale_by_more_than_the_window_still_delivers`: 1859 bytes stale, compact resends dropped,
4000 B delivered bit-exact. The sender bound is `test_the_sender_keys_no_compact_frame_past_the_window`.

### 6.9 D2 fires: two liveness defects the deleted re-cut wait was hiding (`sim`, 2026-11-09)

Stream liveness fuzzer (13 scenarios × 370 / 3000 B × 16 seeds): 42 of 416 runs fail. 32 are the 1200 s blackout,
which fails by design. The other 10 fail in two cells where the shipped build (`d7ce8e1`, chunk index) passes 32 of 32:
fade to 0 dB (6, seeds 7 / 10 / 15) and fade to −13 dB (4, seeds 15 / 16). With the window opened to the full unwrap
range the same 10 fail, so §6.8 is not the cause. The session fuzzer at 100 seeds is unchanged. Both mechanisms are
traced on one seed each. In both, v5's wait for an acknowledged re-cut put anchor KEEPALIVEs on air, and those
frames happened to carry what the session had no other way to send.

1. **A stale report pins the end that still hears (fade to 0, seed 7).** The initiator hears nothing, arms its fade
   fallback and alternates rungs 8 / 9 / 10; the responder decodes those frames, so its own fallback never arms. Its
   rung (13, k 3888) comes from the initiator's report, which nothing refreshes. The mirror releases because the
   responder's fresh measurement of the initiator says coherent, which is true (rung 10 carries it), and the release
   hands the rung back to that stale report. Seven unacknowledged bursts later the responder gives up. In `d7ce8e1`
   the initiator's KEEPALIVE probes on rung 3 got through both ways, refreshed the report, and the responder fell to
   rung 8.
2. **Two-way data on the crawl block acknowledges nothing (fade to −13, seed 15).** Both ends have stream data and
   reply with compact DATA, which carries no Ack (§5.7; `d7ce8e1` the same). The responder's frontier reaches 93
   while the initiator's oldest unacknowledged byte stays 51; both resend the same frames until the talk watchdog
   ends the session. In `d7ce8e1` the probes were the acknowledgements.

Both are station behaviour; the owner's go ("Ok, continue") and the fixes are §6.10.

### 6.10 The two fixes, and the falsifiers re-run (`sim`, 2026-11-09)

Owner: "Ok, continue". Falsifier, written before the build: zero stream liveness failures outside the blackout, D1
within ±2% of §6.6's `bytes` arm, the session fuzzer unchanged.

1. **An unanswered burst arms the fade fallback** (`AdaptiveLink.observe_unanswered`, `TurnSession.unanswered_bursts`).
   A DATA burst followed by silence or by peer frames that move none of it counts; an answer resets the run. ARDOP and
   PACTOR lower the sender's rate after repeated failures, whatever it hears. Silence alone never comes to the end that
   still hears, and the run must count silent turns too: seed 7 decoded the peer on 2 of its 7 unanswered turns.
   Threshold `fade_fallback_after_unanswered_bursts = 5`, from a sweep of 3 / 4 / 5: 3 and 4 dropped the one-way fade
   to 0 dB into the robust family while the report was still descending to rung 10 (257 / 261 against 288 bps); 5
   holds it (282). Reciprocity (keying the rung our own measurement of the peer selects) was rejected unbuilt: a deaf
   receiver listens on its commanded rungs, the anchor and the robust fallback rungs, not on that rung.
2. **On the crawl block an end owing an acknowledgement sends it before its own data** (`TurnSession._ack_owed`): its
   receive state moved since its last ack-bearing frame, or the peer resent bytes it holds (PACTOR re-acknowledges a
   repeated frame). The first form keyed the owed ack once and lost it with one lost frame; a build re-cut compact at
   the key (`refit_for_rung`) also dropped its Ack, so the mark is restored with every abandoned build. The
   instruments now parse compact frames as the link does (no Ack), which they did not.

| falsifier | result |
|---|---|
| stream liveness, 416 runs | 32 fail, all the 1200 s blackout; 384 of 384 outside it complete (10 failed before) |
| session fuzzer, 100 seeds, compact frames parsed | the same 10 retry-exhaustion prefixes |
| D1, 13 cells | every cell within ±2% of §6.6's `bytes` arm, completions identical; fade to 0 dB 282 against 288 (0.98×), −13 dB 206 against 202 |

Found on the way: under frame v7 the 900 s hold and the mirror release no longer decide two pinned seeds (the hold-off
arm completes the −18 dB fade at 799 s, the release-off arm delivers fade −6 seed 8 at 678 s; `d7ce8e1` fails both),
because v5's stall was partly the re-cut wait. Whether either still earns its place is an owner item. The idle
detector's deep CONNECT test now resolves at the ceiling: its two-decode budget is spent on the shorter tiers' ends,
and v5 passed only because its codeword decoded from the first 30 s of an 84 s frame (H-idle). Rows:
`results/data_unit_protosim/v7/`, `v7_attrib/`.

### 6.11 D3 as run, written before the runs (2026-11-09)

D3's falsifier is §6.7's: v7 (`55ac702`) against `d7ce8e1` delivers fewer sessions, or below 0.90× goodput at +12 dB.
Both arms run with reply probes on (`FRACTOR_REPLY_PROBES=1`): with the shipped default, `d7ce8e1` delivers nothing at
−6 dB in 30 minutes, so a default-only D3 would compare two failures there. The cells are the W-slot record's: static
+12 dB 30 kB, −2 dB 10 kB, −6 dB 3 kB, 30-minute cap, medium seeds 1 and 2, arms interleaved on the same seed. Three
machines (medium on the bench-b, A on the laptop, B on the Mac Mini); a run with late blocks or underruns is void.
One information arm, not part of the falsifier: v7 with the shipped default (probes off) at −6 dB, because v7 removed
the quiet probes that keyed anchor KEEPALIVEs at depth.

**D3 outcome (`stack-sim`, 2026-11-09): holds.** v7 delivers 6 of 6 sessions against `d7ce8e1`'s 5 of 6; +12 dB 0.93×
on span with the data phase 0.98–1.00× (the rest is post-delivery linger); −2 dB 0.98× and a delivery where shipped
fails; −6 dB 1.42–1.51× ([record](../bench_results/stacksim_d3_v7_2026-11-09.md)). D4 (5a B1c on the bench) remains.
