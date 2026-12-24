# PRD — fixed turn slots: a designed turn geometry instead of one that fell out of the ladder

**Status: Step 1 run 2026-11-09 ([record](../bench_results/stacksim_wslot_ab_2026-11-09.md)): A fires its falsifier (protosim static −15 0.60×, fade −6 0.97×; stack-sim −2 dB 0.43–0.54×, −6 dB not delivered) and B wins; the deletion of A's slot code and B's default-on are the owner's. Step 0 2026-11-08: floors move ≤ 0.30 dB in the slots ([record](../bench_results/turn_slots_step0_2026-11-08.md)).**
Owner, 2026-11-08: "Our frame airtimes are a bit all over the place. Is that clean engineering?", then "yes" to
this PRD, and "this should have been a part of design since the beginning". It reopens the ladder frozen at v5
(BACKLOG L-freeze) and holds the P11 code change (DECISIONS 2026-11-08) until the gate, so the two land as one
wire change.

## 0. The oversight, stated

Fractor never chose its turn geometry. [`design.md`](../design.md) cites PACTOR's 1.25 s cycle only as a fact
about PACTOR (line 18) and decides nothing of its own. Each rung was then added with a fixed block (96, 972,
1458, 3888 or 5184 bits), so its frame length is block ÷ rate, and the turn lengths fell out of whatever the
ladder became. The 15 s key-down budget has said "neither value is derived ... deriving it is an open owner
gate" in `arq/turn.py` since 2026-09-22. It never reached a gate list. The prior-art table
([`prior_art_arq.md`](prior_art_arq.md), "Turn handoff is always explicit") put our 8.6–45.8 s robust frames
beside PACTOR's fixed cycle without calling it a deviation, which the follow-the-incumbents rule
(owner, 2026-10-06) requires. The same survey's deviations paragraph did list "fixed payload per frame (every
incumbent scales it with the mode)" as never swept; it was recorded and not acted on.

## 1. Research

### 1.1 The incumbents

| | turn geometry | depth bought by | source |
|---|---|---|---|
| PACTOR-4 | synchronous fixed cycle, 1.25 s short / 3.75 s long (1.4 / 4.2 s long-path); every speed level fills the same cycle | speed level changes the bytes per cycle, not the time: long-cycle user payload 22 / 40 / 69 / 141 B at SL1–4 | [P4 protocol](https://www.p4dragon.com/download/PACTOR-4%20Protocol.pdf), [Wavecom](https://www.wavecom.ch/content/ext/DecoderOnlineHelp/worddocuments/pactor4.htm) (secondary copies) |
| FST4 / FST4W | fixed T/R sequences 15, 30, 60, 120, 300, 900, 1800 s; FST4W from 120 s | a longer sequence (FST4W-1800 near −45 dB in 2500 Hz); each sub-mode's length is a constant both ends know | [FST4 Quick Start](https://wsjt.sourceforge.io/FST4_Quick_Start.pdf), [ARRL](https://www.arrl.org/news/wsjt-x-beta-release-introduces-digital-protocols-designed-for-lf-and-mf-bands) |
| VARA HF | one long data frame + 842 ms ACK; 5.225 s data frame | per-level duration **unverified**: the survey records one figure; a search 2026-11-08 found no per-level table | [`prior_art_arq.md`](prior_art_arq.md) (VARA spec rev 2.0.0) |
| Mercury | frame 3.70–7.40 s per mode (MFSK 13.5 s), ACK timeout 7–14 s from published arithmetic | mode; pays ~5.3 s of cycle per frame | `arq_protocol.c:93-104`, [`prior_art_arq.md`](prior_art_arq.md) |
| ARDOP | per-mode frame lengths, leader negotiated | mode; per-frame durations **unverified** (the Frame Info spreadsheet not read) | [ARDOP overview](https://winlink.org/node/332) |
| STANAG 5066 | transmissions up to 127 s, selective repeat inside | window and delayed ACK | [`prior_art_arq.md`](prior_art_arq.md) |

The incumbents Fractor benchmarks against on HF (PACTOR-4, VARA) and the one it copies at depth (FST4) fix the
time and vary the content. The two that vary the time (Mercury, ARDOP) publish timeout arithmetic for every
mode. The survey's own lesson: "either fix the cycle so both ends know it, or measure the turnaround and tell
the peer". Fractor did the second.

### 1.2 Fractor's geometry today (`main` `1a02dc9`)

Robust frame = one key-down. Data frames, then the control (96 bit) and CONNECT (232 bit) geometries
(`RungLink(rung, message_len=…)`, `robust_ctl_preamble`):

| rung | preamble | data key-down s | of which preamble | bytes / frame | bytes per keyed s | 96-bit | 232-bit |
|---|---|---|---|---|---|---|---|
| 4 | L48 | 8.56 | 24% | 1 | 0.12 | 8.56 | 16.72 |
| 5 | L192 | 17.72 | 45% | 1 | 0.06 | 17.72 | 29.96 |
| 6 | L384 | 45.76 | 35% | 1 | 0.02 | 45.76 | 84.11 |
| 7 | L192 (L96 gated) | 25.56 (21.53) | 32% (19%) | 110 | 4.30 | 4.16 (L48) | 6.53 (L48) |
| 8 | L192 (L96 gated) | 13.26 (9.23) | **61%** (44%) | 110 | 8.29 | 8.88 | 9.56 |
| 9 | L192 (L96 gated) | 18.16 (14.13) | 44% (29%) | 110 | 6.06 | 9.40 | 10.76 |
| 14 | L192 | 42.76 | 19% | 110 | 2.57 | 12.05 | 16.79 |

The coherent family keys 1–16 frames (up to 64 adaptive) of 0.44–2.95 s each, under the 15 s budget
(`MAX_KEYDOWN_AIRTIME_S`), so a coherent turn is any length from about 0.9 to 15 s. Twenty-one robust
(rung, block) combinations key 4.16–84.1 s; how many a session can reach is a Step 0 count.

### 1.3 What it has cost (measured, each a defect of one end not knowing the other's turn)

* A listener that had just commanded rung 7 listened 5.39 s for a 25.56 s frame (`arq/streaming_rx.py:187`).
* H-overlap: recovery and late replies keyed into the peer's burst (`RF-bench` 2026-10-23/24, BACKLOG 3b).
* H-idle: the idle detector missed H-ctl's CONNECT tiers, fixed by searching CONNECT lengths (BACKLOG 3a).
* H-conn: a missed coherent CONNECT cost an 85.8 s reply window at depth (BACKLOG 3f).
* Q-reply: the reply after a rung-15 burst arrived past the listen ceiling (BACKLOG 34).

Each was fixed one at a time. That fixed slots would have prevented them is a hypothesis; §3 tests the
structural part of it.

### 1.4 What this repo already measured that bears on it

* **Codeword length as a rule in seconds was falsified** (2026-10-11, [record](../bench_results/duration_rule_2026-10-11.md)):
  on `moderate` every coherent codeword doubling still gains, on `good` none does. That is the coherent
  *code* question; this PRD fixes the *turn*, and leaves coherent codewords as they are.
* **A rung-independent data unit was parked** (2026-10-11, [PRD](prd_data_unit_2026-10-11.md)): at most ~2%
  of airtime. Unaffected: slot-filled robust frames still cut chunks at the rung's k.
* **The robust preamble is long because detection at depth needs it** (rung 6's L384,
  [`per_rung_preamble_2026-09-28.md`](../bench_results/per_rung_preamble_2026-09-28.md)). A slot does not shorten
  it; it amortises it over more payload.
* **The robust family's code (k9_r13 convolutional) accepts any k**, so a robust rung can fill a slot exactly.
  A convolutional code's frame error rate grows with k at a fixed SNR, so the floor moves; Step 0 measures by how much.

## 2. Solution

**Baseline copied:** FST4's fixed sequence lengths (a small set of turn lengths, each a constant both ends
know, depth bought by a longer one) for the robust family, and PACTOR's short / long cycle for the coherent
family. **Improvement over each:** the slot is a rung property selected per turn by the existing
receiver-commanded rate, so the link changes slot when it changes rung (FST4 fixes one per QSO).

### Candidate A, FST4-style slots (the proposal)

* **Robust:** three slot lengths, 15 / 30 / 60 s, each robust rung assigned one; its k is set to fill the slot
  (`k = (S − 0.3 s − preamble) × info_bps`). Every control frame on a robust rung keys the same slot, padded
  with payload when there is any and with fill otherwise (PACTOR keys its whole cycle whatever it carries).
* **Coherent:** two key-down lengths, short and long (PACTOR's cycles). The long one is the 15 s budget filled
  with frames; the short one carries control and a last partial chunk. The exact short length is a Step 0 output.

What each robust rung would carry (L96 on 7/8/9, other preambles as shipped; floors **assumed unchanged**, which
Step 0 tests; bytes = (k − 88) / 8; the 10-bit Length field caps a frame at 1023 B):

| rung | today: B per keyed s | 15 s slot | 30 s slot | 60 s slot |
|---|---|---|---|---|
| 4 | 0.12 | 13 B, 0.87 | 42 B, 1.40 | 99 B, 1.65 |
| 5 | 0.06 | — (preamble + tail fill it) | 16 B, 0.53 | 55 B, 0.92 |
| 6 | 0.02 | — | — | 6 B, 0.10 |
| 7 | 4.30 | 64 B, 4.27 | 170 B, 5.67 | 382 B, 6.37 |
| 8 | 8.29 | 253 B, 16.87 | 625 B, 20.83 | 1369 B: over the Length cap |
| 9 | 6.06 | 121 B, 8.07 | 307 B, 10.23 | 679 B, 11.32 |
| 14 | 2.57 | 12 B, 0.80 | 65 B, 2.17 | 171 B, 2.85 |

A first reading, every number a hypothesis until Step 0: rung 8 doubles its bytes per keyed second in a
15 s slot. Rungs 7 and 9 gain 1.3–1.7× in 30 s. Rungs 4–6 stop carrying 1 byte per key-down. G1's robust
figure is scored on key-down, so if floors hold it moves with this column (rung 8 6.3% → ≈ 12.8%).

### Candidate B, the status quo plus declared lengths (the null)

Keep variable lengths; carry each turn's length in the header (ARDOP, Mercury). Already largely true
(Burst Len, Rate Idx, A5's declared turnaround). Costs nothing on the wire; leaves §1.3's class open and the
preamble share untouched. Candidate A must beat it.

### Candidate C, one cycle for every rung (PACTOR exactly)

Rejected on arithmetic: rung 6 needs 45.8 s to carry one byte, rung 0 0.44 s for 171 bytes. No single cycle
serves a ladder 46 dB deep. FST4 has the same constraint, which is why it offers seven lengths.

### Cost side of A

* **Wire:** every robust rung's k and max payload change (PROTOCOL §4.1), the golden vectors (Python and
  Rust) re-cut, rung 8's 60 s slot needs a wider Length field or a cap. Before release this is cheap; after it,
  every peer.
* **Floors move:** a larger k raises the convolutional FER at a fixed SNR. Every robust crawl-surface row
  re-measured, then the selector re-priced on them.
* **Loss granularity:** a lost 30 s frame costs 30 s. Fades shorter than the slot cost more than today.
* **Fill waste:** a turn with little to send still keys its whole slot (PACTOR pays this).
* **Latency:** the deep session's turn rhythm slows where a rung's slot exceeds today's frame (rung 4's
  establishment at 15 s against 8.56 s).
* **What it forecloses:** per-frame rung changes inside a robust slot, and today's short control frame
  (4.16 s), unless it becomes its own slot class.

## 3. Review — falsifiers, written before any sweep

**Step 0 (instrument, ungated; laptop only):**
1. Floor shift. Each robust rung at its slot-filled k on the crawl surface's channel, the station's receiver
   (`run_preamble_station_rx.py`'s method), 256 paired seeds through its transition. **A fires for a rung**
   if its FER ≤ 0.10 crossing moves more than 1.5 dB shallower, or its bytes per keyed second at its own new
   floor falls below today's at today's floor.
2. Reachable geometries. Count the distinct key-down lengths a session reaches today, from protosim traces,
   against A's count. **A fires** if A does not cut the count by at least half.

**Step 1 (after a gate on Step 0):** protosim's standing matrix (16 seeds, the station's ACK model) and the
stream liveness fuzzer, A against B on the same seeds. **A fires** if delivered goodput is below 1.10× on the
robust cells (−8 dB@4k and below) or below 0.98× on any other cell, or any cell completes fewer sessions,
or the fuzzer shows a stall.

**Step 1 as built (2026-11-09), both candidates behind switches.** stack-sim found what the reply windows lacked: a
detected ACK has no preamble, so at depth nothing timed its end and the window ran to its ceiling
([depth](../bench_results/stacksim_depth_timing_2026-11-08.md)). The first fix probed at a 4.5 s constant and backed
off, a hotfix that cost ~10% at +12 dB@4k ([sweep](../bench_results/stacksim_reply_probe_sweep_2026-11-09.md)). Both
candidates now share its replacement, B's own mechanism:
* **B** (`FRACTOR_REPLY_PROBES=1`): every reply shape is a constant both ends compute (`AdaptiveLink.reply_shapes_s`:
  the detected ACK sized for the floor of each rung the window decodes, 0.54–12.7 s, and on a robust window the short
  control frame, lean control and the data rung). The window is probed once at reply start + each shape's length, and
  once at the latest start the ACK search accepts, only while no carrier has latched and no robust burst is scheduled.
* **A** (`FRACTOR_TURN_SLOTS=1` on top): robust DATA fills its slot (L96 on 7/8/9), and lean control keys its rung's
  slot (rung 5 30 s at k 232, rung 6 60 s at k 146); the 4.16 s short control frame is its own slot class; CONNECT
  tiers and the detected ACK as shipped. Coherent short / long cycles are not built (the robust half first).

Falsifiers for this round, written before it runs:
1. **B replaces the hotfix** (stack-sim, 3 runs an arm): B fires if a −6 dB / 3 kB or −2 dB / 10 kB static session
   fails to deliver, or shows a collision over 2 s, where the hotfix delivered with none; or if static +12 / 30 kB
   falls below 2000 bps (the shipped spread was 2034–2083, the hotfix 1802).
2. **A against B** (protosim, the PRD's Step 1 rule above, 16 seeds, the station's ACK model; then stack-sim, 3 runs an
   arm on static +12, −2, −6 and the ramp): A fires on the rule above, or if its stack-sim median is below B's on
   any scenario by more than the larger arm's spread.

**Step 1b, the derived geometry (2026-11-09, written before it runs).** design.md §4b's rule at efficiency 0.6, cap
60 s, shipped preambles, B's receiver and B's replies (nothing padded): rungs 4 30 s (k 453), 5 60 s (565), 6 60 s
(146), 7 60 s (2933), 8 30 s (4319), 9 30 s (2155), 14 60 s (1462), behind `FRACTOR_TURN_GEOMETRY=derived`. It fires on
the Step 1 rule against B (protosim: below 1.10x on a robust cell or below 0.98x on any other, or fewer sessions
complete), or on stack-sim if its median falls below B's on static -2, -6 or the ramp by more than the larger arm's
spread (two runs an arm). A caveat written now: protosim prices data FER by rung, not k, so it cannot see a floor that
moves with k; stack-sim on AWGN can.

**Step 1b outcome (protosim, 16 seeds, `774caea`): fires.** Deep fades 1.32–1.48x (16/0), fade −13 1.12x, fade 0 1.18x; but fade −6 0.93x and static −15 0/16 complete. The cause is structural, not the slot: today's k is fixed per family (972 on the anchor and robust 7/8/9/14, 96 on 4/5/6) so unacknowledged chunks can move between rungs, and `transmit_rung` retargets a chunk to a rung carrying its k; with a k per rung the only match is the coherent anchor. Frame length follows from that invariant (k / rate), which is the unwritten rationale for today's lengths. Designed lengths need a rung-independent data unit first: the parked [data-unit PRD](prd_data_unit_2026-10-11.md), whose revisit condition (more block sizes mid-ladder) this is.

**Step 2:** the bench (`RF-bench`), then one on-air session per slot class against the shipped ladder.

## 4. Gate — for the owner

1. Reopen the v5 ladder for one wire change before the alpha (A), or keep it frozen and take B.
2. Run Step 0 now (laptop only, no keying).
3. Hold the P11 code change until this gate, so the preamble and the slot ship together (`8-L96` and `9-L96`
   still fly: they measure preamble cost either way).
