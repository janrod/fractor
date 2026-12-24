# PRD — The turn layer: a designed unit of time for the link (2026-11-09)

**Status: Proposal, revision 3 after re-review, 2026-11-09, awaiting owner gate.** The Solution stage of the design
review the owner opened with "probably the biggest oversight of the project". Research:
[`prior_art_turn_geometry_2026-11-09.md`](prior_art_turn_geometry_2026-11-09.md) (read, not redone). Review and
re-review (an independent agent; revision 2 "ready after a revision 3 that fixes four paragraphs"):
[`review_turn_layer_2026-11-09.md`](review_turn_layer_2026-11-09.md); its two blockers, eight majors, six minors and
the re-review's N1–N7 are resolved or argued in §9, its falsifiers are §6, its build-plan changes are §7. Prior attempts: [W-slot](prd_turn_slots_2026-11-08.md) (A lost, B won, Step 1b the derived geometry),
the [data unit](prd_data_unit_2026-10-11.md) §6 (frame v7, landed `55ac702`). Nothing here is built.

## 0. The problem, measured

Fractor has no unit of design between the code block and the session. The PHY block (k bits, chosen for coding
reasons and so chunks could move between rungs) became the frame; on the robust rungs one frame is one key-down; so
frame length and turn length fell out of k / rate, and nobody chose them. `design.md` §4b (2026-11-09) states the
rule the ladder never had; this PRD is its design.

**What fell out** (`sim` arithmetic on the emitter's own airtimes; T = 1.0 s each way, the detected ACK for the rung's
floor as the reply, the v7 header and CRC of 104 bits; `scripts/derive_turn_geometry.py --shipped-preamble` gives the
same shape at the 88-bit header it still carries, over-counting every robust block by 2 B since v7, fixed in Step 0).
Frame airtime spans 0.44 s (rung 0) to 45.8 s (rung 6), 103×; the deep CONNECT tier keys 84.1 s. The share of a turn
carrying payload:

| rung family | today | note |
|---|---|---|
| 4 / 5 / 6 (−12 … −23 dB@4k, 96-bit blocks) | 0.18 / 0.13 / 0.21 counting the compact frame's 5 B (0.03 / 0.02 / 0.04 by the script's one-byte accounting) | 8.6–45.8 s key-downs, 24–45% preamble, a 4.5–12.7 s reply each turn |
| 7 / 8 / 9 / 14 (972-bit blocks) | 0.48 / 0.27 / 0.39 / 0.62 (0.55 / 0.37 / 0.47 at P11's L96 on 7 / 8 / 9) | rung 8 spends 61% of its key-down on preamble |
| coherent 0–3, 10–13, 15 | 0.58–0.66 at the station's 16-frame cap; 0.72–0.80 when the 15 s budget fills | closest to normal; the cap, not the slot, binds the fast rungs |

The incumbents sit at 0.64–0.88 (survey, "Data airtime share"). Our fixed terms are an order of magnitude longer than
theirs (an 8 s robust preamble against PACTOR's 0.12 s control signal; a 1 s turnaround against 0.17 s), so the
target that follows from the arithmetic is 0.6–0.8, not 0.88.

**What it costs live** (`stack-sim`, three machines, real time, AWGN, reply probes on, medium clean: 0 late blocks,
0 underruns; `results/stacksim/d3_2026-11-09/`, the gap statistics from `m2_s1_v7/medium.jsonl` on the laptop).
Static −2 dB@4k, 10 kB, seed 1, on v7 (`55ac702`): delivered in 701 s; the two stations were keyed 60% of the span;
the *median* gap between one end's key-up and the other's key-down was 0.20 s (A→B) and 0.35 s (B→A), but the p90
B→A gap was 10.9 s and the largest 44 s (A→B 127 s): 280 s of the 701 s were silence, about 265 s of it beyond the
turnaround, with 7 collisions totalling 8.5 s (largest 4.5 s). On `d7ce8e1` the same cell did not deliver in 30 min:
48% keyed, 10 collisions totalling 27.7 s (largest 8.9 s), 10 of 35 DATA frames lost. At +12 dB both deliver 30 kB
identically in 16 key-downs, 70% keyed, median gaps 0.28 / 0.30 s, one 0.19 s collision: the CW ID keyed into the
peer's ACK tail. The loss is in the tails, and every tail is one end not knowing when the other's turn ends.

**What was built to live with it.** Because turn length is a by-product, a series of timing mechanisms was added as
each failure appeared, several within the last 48 hours (§4 lists them with file and line): reply probes (the owner's
"hotfix"), weak-burst probes, announced-end replies, the listen-ceiling arithmetic with its hypothesis list and 1.75×
role factor, the idle crawl detector's two-decode budget, H-ceil's expected-end decode, H-dack20's reply-sized ACK
search, H-overlap's rules R and Y, the seize grid. Each fixed one case. The [depth record](../bench_results/stacksim_depth_timing_2026-11-08.md)
named the class: "the one fixed turn slots remove by construction".

## 1. Research: what is adopted, what is rejected

The survey's seven principles, each with a verdict and the reason.

| # | principle (survey) | verdict | reason |
|---|---|---|---|
| 1 | frame time fixed across speed levels, bits vary | **adopted in its weak form**: a small set of slot lengths both ends know, and every key-down's end computable by the receiver | the strong form (one cycle for all rungs) cannot serve a ladder 46 dB deep (rung 6 needs 45.8 s for 5 B, rung 0 0.44 s for 169 B; W-slot candidate C). FST4 has the same constraint and offers seven lengths |
| 2 | two durations chosen by traffic, not SNR | **adopted, generalised**: per rung an admissible range of slots; the sender takes the shortest that holds its queue | PACTOR's stated reason ("response time with many changes of direction" against "overhead / idle times") is exactly Pat's 889 B window against a 15 s coherent burst that could carry 2.8 kB ([O5-buf](../bench_results/o5_buf_window_2026-10-23.md)) |
| 3 | a short, fixed, robust control signal that does not scale with the data rate | **adopted as is**: the detected ACK and the lean control frames keep their own lengths, never padded | W-slot A padded control to the data slot and lost every deep cell ([record](../bench_results/stacksim_wslot_ab_2026-11-09.md)) |
| 4 | the cycle budgets propagation and turnaround explicitly | **adopted**: T is the declared, measured turnaround (A5, on the wire since 2026-10-19), the reply starts at a computable time, and the sender's search window is T's jitter | today the sender searches 3–12 s for a 0.5 s ACK (H-dack20) |
| 5 | one frame per transmission, or many | **many**: N code blocks behind one preamble, on every family | the coherent family already does this (8/8, 12/16 on air); M.1798 Annex 2 (32–64 CRC'd frames), STANAG, CLOVER, Mercury's carousel; per-block loss granularity (§3.3) |
| 6 | frame and interleaver length follow the fading statistics and the error rate | **adopted as the block's job, not the turn's**: the turn's length is set by efficiency and latency; the block stays the unit that meets the fade | the crawl surface already shows it: rung 6's 46 s frame crosses 1.7 dB shallower on `good` than on `moderate` because "a 46 s frame sees a whole slow fade" (`arq/fer_surface_crawl.py`); Step 0 showed slot-filled blocks hold on `moderate` ([record](../bench_results/turn_slots_step0_2026-11-08.md)) |
| 7 | the transmission cap comes from latency and application timeouts | **adopted**: a turn cap per session profile, Mercury's 45 s under a host, 60 s in message mode | Pat's VARA driver waits 60 s per blocked write and 60 s to close; its connect timeout is 157 s ([record](../bench_results/connect_reprice_2026-10-25.md)); Mercury's 30/45 s came from NNCP's 60 s pings |

Rejected, with reasons: *synchronous cycles* (PACTOR, G-TOR, FT8): they need a clock both ends share or a cycle
short enough to resynchronise on every control signal; our turnaround is measured per station and our slots run to
60 s, so the ISS-drives model (ARDOP) fits and PACTOR's clock does not. *Receiver-driven polling* (Mercury's
carousel): it inverts who owns the turn and would replace the whole `TurnSession`; its measured gain is over
stop-and-wait, which Fractor already exceeds with 16-frame selective-repeat bursts. *The time quantum as a
padded frame* (W-slot A): measured and lost. *One longer codeword per turn everywhere* (the derived geometry): kept
where the block is too small to train (§3.3), rejected where a train of measured blocks exists. *An explicit BREAK*
for the role swap: parked with its recorded live-lock (§3.5).

## 2. What is fixed, what is free

Fixed and reused: every rung's modulation, FEC code, preamble, receiver and measured floor; FER is measured per code
block and stays valid where the block is unchanged (`DEFAULT_LADDER`, `RungLink`). Frame v7: data named by byte
offset, re-cut safe in flight, Burst Len, Ack, the 8-bit SACK. The declared turnaround (A5). The CONNECT tiers (H-ctl).

Free: how many blocks a key-down carries, the block size on the convolutional rungs (k9_r13 accepts any k; Step 0
measured the floors at the slot-filled sizes), when the reply starts, how long each end listens, who re-drives after
silence, what the selector prices, and the constants that today bound bursts (15 s / 64 s / 16 frames / 5.6 coherence
times), none of which was derived (`arq/turn.py` `MAX_KEYDOWN_AIRTIME_S`: "neither value is derived").

## 3. The solution

### 3.1 Three units, separated

| unit | what it is | owner | named on the wire by |
|---|---|---|---|
| **code block** | k information bits the FEC protects; FER is measured on it | PHY (`RungLink.k`) | nothing: the frame is padded to it |
| **segment** | a byte range of the stream carried by one block | ARQ (frame v7) | Offset + Length on DATA; Ack and the SACK bitmap (stride = one block's payload) |
| **turn** | one key-down of N blocks behind one preamble, the turnaround, the reply, the turnaround back | this layer (`arq/turn_geometry.py`, new) | Rate Idx (→ the rung's slot) and Burst Len (→ N) on every frame |

Today the three coincide on the robust rungs (block = frame = turn). Separating them is what lets the block keep
its measured FER, the segment keep v7's placement, and the turn be designed.

### 3.2 Slots, the admissible range, and the traffic rule

**Baseline copied:** FST4's small set of lengths both ends know (15 / 30 / 60 … s), PACTOR's and ARDOP's short/long
pair chosen by the transmit buffer. Improvement: the set is shared by the whole ladder and each rung has an
admissible range in it, so one link changes slot when it changes rung or when its queue shrinks; FST4 fixes one
length per QSO, PACTOR two per link.

* The slot set is **S = {4, 8, 15, 30, 60} s** (design.md §4b). A slot bounds the key-down, preamble and keying
  bracket included; it is never padded to.
* The rule, per rung and session profile (the profile sets the turn cap, §3.7). S_max is the longest slot whose
  turn (key-down + 2T + the rung's detected ACK) is within the cap. S_min is the shortest slot whose filled turn
  reaches η ≥ 0.6 (payload seconds over the whole turn, design.md §4b step 3; the arithmetic in §3.8), or S_max if
  none does. The admissible set is [min(S_min, S_max), S_max]. A rung is excluded from the profile's ladder only
  when no slot fits one block of it within the cap; η is a target that sets the lower end, never an exclusion.
* **The traffic rule** (PACTOR: long packets when "the transmitter buffer indicates that more information has to be
  transferred"; ARDOP: no upshift "if we can send remaining data in current mode"): the sender takes the shortest
  admissible slot whose capacity holds its queue, cuts N blocks (1 ≤ N ≤ that slot's N_max), and keys them. A
  queue smaller than one block still keys one block.
* **An empty queue** keys no data slot: the turn is a control frame or a detected ACK of its own known length
  (§3.4), as today. Nothing is ever padded (W-slot A's lesson).

### 3.3 Filling a turn: block trains, and one block where a train cannot form

**Baseline copied:** the coherent family's own burst (one acquisition preamble, N frames at the block period, Burst
Len announced), which is also M.1798 Annex 2's 32–64 independently CRC'd frames, STANAG 5066's D_PDUs, CLOVER's 255 B
blocks and Mercury's carousel. Improvement: none to the structure; the robust family joins it.

**What the robust receiver does today, and why the limit is 1.** `RungLink.max_burst_frames` returns 1 for a robust
rung because "its acquisition locates exactly one frame" (`arq/phy.py:729`); `_receive_robust` decodes one payload
and reports every further slot asked for as a miss (`arq/phy.py:892`); `transmit_burst` refuses more than one frame.
`SplitBaudLink.receive` acquires timing and CFO from the preamble, sets the payload origin at `timing +
preamble_samples`, de-rotates by the preamble's CFO and slices `payload_samples` (`modem/split_baud.py:497`). Nothing
in the waveform forbids a second payload: the modulator concatenates tone streams in the analytic domain, and the
receiver's origin arithmetic extends to `origin + j × payload_samples`. The timing retry and the decision-directed
retry run per block as they run per frame today.

**Timing and CFO across a train are tracked, not assumed** (the review's defect 5). The receiver's payload timing
search is one-sided, −5 / +1 ms capped at 90% / 10% of a symbol (`PAYLOAD_EARLY_MS`, `PAYLOAD_LATE_MS`,
`split_baud.py:123–127`), sized for the SSB passband's fixed group delay, not for a ramp. Two sound cards at ±50 ppm
each give up to 100 ppm differential, 6 ms over 60 s: rung 8's tenth block would be 1.2 of its 5 ms symbols late,
rung 9's fifth 0.6. So block j's origin is chained from block j − 1's resolved timing, with a symmetric ±0.5-symbol
search around the chained origin (ARDOP and VARA track per frame), and the CFO is re-estimated per block from its own
tones where the payload order allows (rungs 7 / 8 / 9 / 14 carry 8–32 tones; the fine-CFO stage is already bounded to
0.75 s of coherence, `fine_cfo_baseline_s`). Inference until F1 measures it: the M-FSK demodulator is non-coherent per
symbol, so no phase continuity is needed across blocks; one acquisition already serves 45.8 s of payload on rung 6
(`RF-bench` 9/12 at −21.8 dB, [record](../bench_results/preamble_ab_bench_2026-10-01.md)) and the 84 s deep CONNECT,
on a common clock. F1 carries clock-offset arms (receive resampled by 1 ± 50 and 1 ± 100 ppm) and a CFO ramp
(±1 Hz/min); the bench with the two rigs' own sound cards is the arm no simulator sees. The convolutional code has
no interleaver (R1), so a fade kills the block it falls in, as it kills the frame today; the train makes that loss one
block instead of the turn.

**Where a train cannot form.** The 96-bit crawl block carries 5 B behind 54 bits of header and CRC and 8 tail bits:
a train of them caps η near 0.4 (rung 4: 4 blocks in 30 s, 20 B, η 0.31; 60 s, 45 B, 0.36). The 232-bit CONNECT
block as a train element reaches 0.39–0.52, and a DATA frame on the CONNECT geometry collides with the receiver's
class rule (`_robust_ctl_class_matches`: 232 bits is CONNECT only). One block sized to fill the slot reaches
0.60–0.62 (§3.8). So on rungs 4 and 5 the DATA block becomes one block per rung sized to its slot, 448 and 560 bits
(N = 1), the derived geometry's values rounded to octets, whose `moderate` floors Step 0 measured within 0.36 dB of
today's (256 paired seeds, the station receiver, at the 88-bit header; re-cut at 104 in Step 0). Their `good` /
`poor` / `flutter` / `static` rows are F2. The lean control block (96) and the CONNECT block (232) are unchanged.

**Rung 6 keeps today's frame** (the review's defect 3): the 144-bit block Step 0 sized under v5's 88-bit header
carries 5 B under v7's 104, the same 5 B today's compact 96-bit frame carries in 45.8 s rather than 59.3 s, so the
slot-filled block is 18% slower on the hold rung (0.068 against 0.083 B per turn-second). With the compact header it
would carry 11 B (0.149 B/s), but that needs the compact Length field widened from 3 to 6 bits, a layout change to
the version-8 frame. Rung 6 is a hold rung at 3.3 bps; its row is unchanged, the compact frame (§5.7) stays for it,
and §8 Q3 carries the alternative.

On **rungs 7 / 8 / 9 / 14 the 972-bit block stays** and the turn is a train: N_max = ⌊(S − 0.3 s − preamble) /
block⌋, 10 / 5 / 3 / 1 at 60 s, 4 / 2 / 1 / — at 30 s (5 / 2 / 1 at L96). Rung 14 fits one block in 60 s and two in
77 s, so its turn is today's 42.8 s key-down at η 0.62: this design changes nothing there, where the derived single
block would give 0.73. That 0.11 is the price of keeping rung 14's measured block; it is the one rung where the choice
is close (§8 Q10).

**Why not one long codeword everywhere** (the derived geometry, `FRACTOR_TURN_GEOMETRY=derived`): it fills the slot
exactly (+7–20% bytes per turn over a train on rungs 7 / 8 / 9, +58% on 14) and saves (N − 1) × 104 header bits (6%
on rung 8). Against that: seven new (rung, k) geometries each needing five channel rows, golden vectors and a Rust
re-cut; a whole-turn loss granularity, which on slow fading is the difference between losing 1 of 4 blocks and
losing 28 s (the `good` row above); no pipelined decode, so the reply's turnaround waits on the whole frame. The
train keeps the measured block, decodes block j while block j + 1 is still on the air, and loses one block to a fade.
Protosim put the derived geometry's increment over the byte unit at ≤ 0.07× on the deep fades and −0.09× on the fade
to 0 dB ([record](../bench_results/data_unit_protosim_2026-11-09.md)).

**Selective repeat on a train** (the review's defect 2). `SACK_WIDTH = 8` (`arq/turn.py:1229`) names eight strides
past the frontier; a held chunk the bitmap does not name is resent (`_sack_held`, `arq/turn.py:776`), so today a
31-block train with its first block lost would resend blocks 10–31 although the receiver holds them: at the gate's
FER 0.10 per block, P(≥ 1 loss in the first 22) = 0.90. Widening SACK is not available: the 96-bit lean control frame
is 80 header + 16 CRC bits exactly, so a 16-bit SACK breaks it. The rule adopted is sender-side and changes no wire
field: **a chunk beyond the bitmap's reach is deferred, not resent**, until the next cumulative acknowledgement
either passes it (retired) or leaves it unnamed inside the window (resent). The frontier chunk and the unnamed chunks
inside the window are resent at once, as today; new data fills the rest of the slot, under two bounds the re-review
asked for. The span bound: new data is cut only while the in-flight span plus one slot's payload stays under
`_BYTE_WINDOW` (2¹⁵ bytes, `arq/turn.py:86`), so a hole pinned at the frontier for several turns (rung 15 keys
11.4 kB a turn) stops new data instead of reaching the assertion at `:1992`. The desync clause: `DESYNC_ACKS`
(`:1232`) counts an acknowledgement in which every queued chunk is SACK-held *or deferred and unsendable*, so a
sender with nothing sendable is declared desynchronised after three such acks rather than keying KEEPALIVEs to the
900 s talk watchdog (the 2026-10-24 bench live-lock by another road). Deferral is data-safe: a deferred chunk stays
queued (retirement is cumulative only), is never in `_sack_held`, and is resent once the frontier comes within eight
strides of it; the detected ACK cannot be keyed over a dropped hold because the receiver keys one only when its
frontier equals the burst's end (`_last_burst_whole`, `:2859`), so a dropped hold forces the full report. Each hole
costs the chunks beyond the window one turn of latency and no airtime; a receiver that dropped its hold of N blocks
costs ⌈(N − 1) / 8⌉ turns of resends, never the data (v7 no longer drops holds on a rate change). The alternative,
capping N at 9 (SACK width + 1), would take rung 0 from η 0.71 to 0.45 and rung 15 from 0.80 to 0.68 at 15 s. F12
and F20 decide.

### 3.4 The reply, designed with the turn

**Baseline copied:** PACTOR's control signal and VARA's 842 ms ACK: a short, fixed reply whose length does not scale
with the data rate; ARDOP's measured leader as the turnaround. Improvement: the reply's length is a function of
the floor of the rung it acknowledges (the detected ACK, `chips_for_floor`), so it is 0.54 s at the top of the
ladder and 12.7 s only where a 12.7 s reply is what −20 dB costs; the incumbents pay one length everywhere.

| rung's floor | detected ACK (lead + chips + tail) | full report (lean control, every 4th reply, on drift, or on any loss) |
|---|---|---|
| ≥ 0 dB (rungs 0–3, 11–13, 15) | 0.54 s | the anchor's 972-bit frame, 1.99 s |
| −5 … 0 (rungs 8, 10) | 0.92 s | the anchor's frame to −4 dB (48/48 on AWGN, `stack-sim`); below, the 4.16 s short control frame |
| −10 … −5 (rung 9) | 2.46 s | the short control frame, 4.16 s |
| −15 … −10 (rungs 4, 7, 14) | 4.51 s | the short control frame to −11; rung 5's 96-bit block, 17.7 s, below |
| < −15 (rungs 5, 6) | 12.70 s | rung 5's 96-bit block to −17; rung 6's, 45.8 s, below |

The detected ACK is one of M codes meaning "everything in flight received" and is refused otherwise
(`_last_burst_whole`, `arq/turn.py:2081`; `_reconstruct_detected`, `:2116`), so on a train of N blocks it is the
reply with probability P(all) = (1 − FER)^N and the full report otherwise. The reply is priced as
P(all) · R_dack + (1 − P(all)) · R_full; §3.8 shows η both at a nominal operating point and at the floor
(FER 0.10 per block), where P(all) is 0.35 at N = 10. R_full is the table's value at the rung's floor: the anchor's
1.99 s frame on rungs 8 and 10 (their floors, −3.3 and −3.0 dB, are above the −5 dB coherent control floor), the
4.16 s short control frame on rungs 7 / 9 / 14, rung 5's 96-bit block on rung 5. The full report rides a lean frame of the data rung's own
family (H-ctl, unchanged); the stack-sim campaign's lost KEEPALIVEs at −1.4 … −6.2 dB on the anchor were "lost to the
late-resolving window, not to the channel" ([record](../bench_results/stacksim_depth_timing_2026-11-08.md)), which
§3.5 removes.

### 3.5 Timing rules: what each end computes, and who may key

**Baseline copied:** ARDOP, "the ISS is the master of frame timing"; the IRS replies after its measured leader and
otherwise waits; the ISS repeats. Mercury's and ARDOP's arithmetic for the ACK window. Improvement: every term
is a constant of the table or a declared value, so the window is a slot, not a ceiling with a hypothesis list.

Let t0 be the start of the owner's key-down (the owner knows it; the peer measures it from the preamble detection),
D its length, S the rung's slot, T the negotiated turnaround (A5's declared p90 reply latency, ≤ 2.55 s, 0.5 s
default), G the guard (1.0 s), j the keying jitter (0.3 s), R(x) the length of reply shape x.

| quantity | the owner knows | the peer knows |
|---|---|---|
| t0 | exactly | from the detected preamble (crawl detector or CFAR onset), whether or not a block then decodes; else, if it sent the previous reply, from that reply's end + T; a peer that neither detected nor replied has no t0, times nothing, and waits for detection |
| D | exactly: preamble + bracket + N × block (+ the CW ID when due) | from any decoded block's Burst Len; bounded by S + ID until one decodes |
| the reply's start | t0 + D + T | the same, once D is known; else t0 + S + T |
| the reply's length | one of a short list of shapes (§3.4), or the peer's own data train bounded by its slot | exactly, its own |

Rules:

1. **The receiver decodes on the block grid.** From t0 (or its expectation of t0) it schedules one decode at the end
   of each block position of every candidate geometry of the turn: the data train's blocks on the commanded rung and
   on the previous commanded rung, the lean control block, the CONNECT block during establishment. In session on a
   crawl rung the candidates are two (the 96-bit control block and the data block), today's budget; on a train they
   are N_max + 1. A scheduled decode that misses does not drop the detection while a longer candidate's end is still
   pending (the H-idle rule: the best-scoring length among same-start detections), and the payload's re-crossings
   never re-arm a detection (LESSONS: "suppress re-crossings", `_crawl_seen`). This generalises H-ceil and the
   weak-burst probes into one rule and replaces the two-decode budget with one decode per candidate block end; each
   is one block's decode, and F19 prices the false-detection side of gate 12's bound.
2. **The reply keys at t0 + D + T**, and no later than t0 + D + T + G, with the receiver's frontier at that moment.
   With a train every block but the last decodes while the train is still on the air, so only one block's decode
   falls inside T; the ARQ cost of a stale frontier is one block resent, as PACTOR pays with its synchronous control
   signal. For N = 1 turns (rungs 4 / 5 / 6 / 14, and any single-block coherent turn) the whole key-down is at stake,
   so this rule is conditional on F14: if the p90 decode of one block through the station receiver, on the laptop × 4
   (the Pi factor), fits inside T − j at some T ≤ 2.55 s, rule 2 stands for every N; if it does not, N = 1 turns
   reply when the decode finishes, within a deadline the owner's window carries (today's R form), or T's wire unit
   moves from 10 to 20 ms (a CONNECT payload change, named as such; §8 Q4).
3. **The owner listens for the reply in [t0 + D + T − j, t0 + D + T + G + R_max]**, where R_max is the peer's data
   slot whenever the peer has had data in this session, its last heard frame set more-queued, or its queue state is
   unknown (the re-review's N2: at the peer's first data turn its last heard frame was a control reply, so R_max must
   not depend on it); the longest control shape only once the peer has reported an empty queue and never sent data.
   A peer with data announces it a turn ahead in any case (a control reply with more-queued set, which `_build_burst`
   already emits, `arq/turn.py:1874`), so the data-slot window is the common path and the unknown-state clause the
   backstop. For a responder the owner knows to be silent (rule 4) the window does not end at the owner's own D:
   the probe is timed from S_max, so the window ends at t0 + S_max + T + G + R_probe, which covers the probe's start
   offset (S_max − D, up to 46.7 s for one rung-8 block in a 60 s slot) as well as its length. The owner decodes at
   each shape's end (reply probes become the rule). Nothing heard by the window's end means the turn is
   over for the owner (rule 4 says who keys next).
4. **The role swap, and who re-drives after silence** (the review's defect 1). The swap stays Fractor's implicit one:
   the peer takes the turn by keying DATA in its reply slot, which is a scheduled time, not a seizure; it yields by
   keying control or nothing more. Recovery is by session role, ARDOP's ISS rule applied to the initiator: **after
   silence only the initiator re-keys**; a responder whose data turn drew no reply does not resend on its own, it
   waits for the initiator's next key-down and resends its unacknowledged blocks in its reply slot. The one-way fade
   (the initiator heard, the responder not) is answered by a probe anchored to a detection, never to silence (the
   re-review's N1): a responder that *detected* the initiator's key-down but decoded no block of it, for
   `fade_fallback_after_silent_windows` (3) consecutive detected turns, keys one lean KEEPALIVE probe on its
   fade-fallback rung at t0_detected + S_max(the rungs it may be hearing) + T, where S_max is the longest slot of the
   initiator's commanded and fallback rungs. That time is inside the initiator's window because, for a responder it
   knows to be silent, rule 3 ends the window at t0 + S_max + T + G + R_probe rather than at t0 + D + T + G + R_max:
   extending R_max alone would cover the probe's length but not its start offset S_max − D, and the initiator would
   re-drive first while the responder deferred its probe forever under rule 5. Revision 2's "S − D < G + R_max" was
   false for a key-down shorter than its slot and is withdrawn. A detection without a decode is what a one-way
   fade of a few dB looks like: the crawl detector is calibrated to detect about 3 dB below each rung's floor
   (`modem/crawl_burst_detector.py`; rung 14 12/12 at −15 … −10 dB of its own SNR,
   [record](../bench_results/crawl_expected_end_2026-10-18.md)). Deeper than that the responder detects nothing,
   has nothing to time, and stays silent; the initiator's unanswered-burst fallback (5) walks it down until detection
   resumes, and the no-progress budget bounds the rest, as today. The probe's report is what arms the initiator's
   mirror, the traffic rule Y starved (`arq/turn.py:409–413`: `fade+6-to--13@10s` 1 of 8 sessions moved data with Y
   on, two fade guards failing; F11 now runs those cells with the role rule on). Teardown is carved out of this rule
   as `_NEVER_DEFERRED` carves it out of R: a responder's DISCONNECT and ACK keep today's retry on their own window
   (`disconnect_retries` 3, the linger), so a responder whose DISCONNECT drew no ACK does not hold the channel for the
   no-progress budget (N5). Nobody demands the channel and nobody goes quiet on a demand, which is how this avoids
   the live-lock that parked BREAK (`arq/frame.py:203–211`, [turn PRD](prd_turn_protocol.md) §M2: an empty-queue
   station kept demanding a channel it did not want while the peer, yielding, sat silent): the initiator's re-drive
   is unconditional and bounded only by the no-progress budget, and the responder's probe is a reply at a time both
   ends can compute from a key-down both heard. There is no recovery ceiling, no role factor and no grid. Session
   life stays the no-progress budget and the 900 s hold, with the budget re-derived for long turns: `no_progress =
   max(180 s, 3 turns of the current geometry)`, so two lost 74 s turns on rung 5 do not spend 148 of 180 s before a
   third; the silent-window and unanswered-burst counts (3, 5) stay counts of turns, as PACTOR's `MAXErr` counts
   cycles (F17).
5. **Before any key-down, defer while the detector holds a peer burst** (Mercury's `peer_is_transmitting`, the
   decoder-sync defer the owner chose 2026-10-25, unbuilt): the one carrier-sense rule, applied to every key-down,
   so a window sized too short (rule 3's R_max guessed wrong) costs a deferral, not a collision.
6. **The CW ID** precedes a key-down when due (every 600 s); its length is computable from the callsign heard at
   CONNECT (5.3–7.7 s at 20 wpm), and t0 is the preamble after it, so it changes no reply time; it only widens the
   silent-receiver bound.

### 3.6 Announcing rate and length: the wire

Rate changes stay as they are: the receiver's report selects the rung by the shared deterministic rule (PROTOCOL
§8.5), and Rate Idx on every frame says what was keyed. The slot follows from the rung by the table, so a rung
change announces the slot. The key-down's length is announced by **Burst Len** (5 bits, 1–31), as the coherent family
does today; a turn never carries more than 31 blocks, so the value 0 ("unannounced") is never emitted. That bounds
rungs 0 and 1 at 31 frames (10.3 and 13.0 s key-downs inside the 15 s slot, η 0.71–0.72 against 0.76 unbounded):
no field widens. The compact deep DATA frame (v8) carries no Burst Len; on rungs 4 / 5 / 6 N is always 1.

The frame layouts do not change, so this is not frame v8: rungs 4 and 5 fly the full 104-bit header on 448 / 560
bits (43 / 57 B), rung 6 keeps the compact frame on its 96-bit block with its ±1024 B acceptability window
(`prd_data_unit` §6.8), and the "KEEPALIVE before DATA on the crawl block" rule stays for rung 6 alone. §8 Q3's
alternative (the compact header on all three, 49 / 63 / 11 B) would widen the compact Length field and be a change
to the version-8 layout. What changes on the wire is the ladder table (PROTOCOL §4.1: the DATA block on rungs 4 / 5,
N_max per rung), §8.4's deferral rule and a rewritten §8.7. A peer on today's table would decode nothing on 4 / 5 and
mis-size every robust train, with no version nibble to say why; before release that is the same exposure P11
accepted. CONNECT capability bit 7 (reserved) is proposed as a geometry-table version so a mismatch is reported.

### 3.7 The caps: latency, application, legal

* **The host cap.** Pat's VARA driver blocks a write while BUFFER ≥ 889 B with a 60 s timeout, waits 60 s to close,
  and times out a connect at 157 s ([O5-buf](../bench_results/o5_buf_window_2026-10-23.md),
  [re-fly 6](../bench_results/refly6_connect_at_depth_2026-10-25.md), [close](../bench_results/stream_followups_defaults_2026-10-25.md)).
  BUFFER falls once per turn, so a turn must complete inside 60 s with margin: 45 s under a host (Mercury's
  number, from NNCP's 60 s pings). By §3.2's rule, rungs whose one-block turn exceeds it are excluded from a stream
  session's ladder: rung 14 (49.3 s), rung 5 (74.2 s; a 30 s block would be the CONNECT geometry, §3.3) and rung 6
  (60.5 s). A Pat session therefore reaches rung 4's −11.9 dB@4k, VARA's own floor region; deeper is message mode.
  Rungs 7 / 8 / 9 under a host take the 30 s slot at η 0.48 / 0.57 / 0.54 (shipped preambles; the target is the
  lower end of the range, not a gate).
* **The message-mode cap** is 60 s per key-down (design.md §4b step 4, FST4's deep end), turns to 74 s on rung 5.
* **The coherent cap** stays 15 s per key-down: it is the one value courtesy brackets, and the 30 s column of §3.8
  shows only +0.07–0.09 in η for it. The set admits it later without a wire change.
* **The deep CONNECT** (rung 6's 232-bit tier, 84.1 s) exceeds every cap and is establishment, not a turn. It stays
  the one exception unless the owner drops it (§8 Q8).
* **Legal identification**: the CW ID every 600 s fits ten 60 s turns; rule 6 of §3.5 handles its length.
* **P11 is not assumed.** Every figure here is at the shipped preambles; the L96 values for rungs 7 / 8 / 9 are notes
  until P11's on-air condition is met (DECISIONS 2026-11-08), and no conclusion below depends on them.

### 3.8 The turn table

`sim` arithmetic on the emitter's own airtimes (`RungLink`, `DackPhy`, `chips_for_floor`), T = 1.0 s each way (0.5 s
negotiated + 0.3 s PTT + decode; A5's declared value replaces it per session), the v7 header and CRC (104 bits), the
detected ACK as the reply, shipped preambles. Cells: N × block / key-down s / turn s / η / payload B per turn; η ≥ 0.6
marked ★. Rows with N > 1 add in brackets η at the floor with the mixed reply (FER 0.10 per block; §3.4). The review
re-derived every cell within one frame and 0.01 of η. Computed by a scratch script over the ladder's own objects;
`scripts/derive_turn_geometry.py` is to print it (Step 0).

| rung | floor | reply | 4 s | 8 s | 15 s | 30 s | 60 s |
|---|---|---|---|---|---|---|---|
| 0 | +17.9 | 0.54 | 10 / 3.7 / 6.2 / 0.47 / 1692 | 23 / 7.8 / 10.3 / 0.65★ / 3892 | 31 / 10.3 / 12.8 / 0.71★ [0.64] / 5246 | (31 cap) | (31 cap) |
| 1 | +9.3 | 0.54 | 8 / 3.8 / 6.3 / 0.46 / 868 | 18 / 7.8 / 10.3 / 0.63★ / 1953 | 31 / 13.0 / 15.5 / 0.72★ / 3363 | (31 cap) | (31 cap) |
| 2 | +8.5 | 0.54 | 6 / 3.7 / 6.3 / 0.46 / 651 | 13 / 7.5 / 10.0 / 0.62★ / 1410 | 27 / 15.0 / 17.5 / 0.74★ / 2929 | 31 / 17.1 / 19.6 / 0.75★ | — |
| 3 | +1.0 | 0.54 | 2 / 3.4 / 6.0 / 0.43 / 217 | 5 / 7.8 / 10.3 / 0.63★ / 542 | 9 / 13.6 / 16.1 / 0.72★ [0.68] / 976 | 20 / 29.6 / 32.1 / 0.81★ | 31 / 45.5 / 48.1 / 0.84★ |
| 4 | −11.9 | 4.51 | — | — | 1×200 / 14.8 / 21.3 / 0.29 / 12 | **1×448 / 29.7 / 36.2 / 0.62★ / 43** | 1×952 / 59.9 / 66.4 / 0.83★ / 106 |
| 5 | −18.1 | 12.70 | — | — | — | (232 is CONNECT's) | **1×560 / 59.5 / 74.2 / 0.60★ / 57** |
| 6 | −22.7 | 12.70 | — | — | — | — | **1×96 compact, today's / 45.8 / 60.5 / 0.21 / 5** (hold rung) |
| 7 | −11.2 | 4.51 | — | — | — | 1×972 / 25.6 / 32.1 / 0.48 / 108 | **3×972 / 60.0 / 66.5 / 0.69★ [0.69] / 325** |
| 8 | −3.3 | 0.92 | — | — | 1×972 / 13.3 / 16.2 / 0.27 / 108 | **4×972 / 28.0 / 30.9 / 0.57 [0.56] / 434** | 10×972 / 57.4 / 60.3 / 0.73★ [0.72] / 1085 |
| 9 | −7.2 | 2.46 | — | — | — | **2×972 / 28.0 / 32.4 / 0.54 [0.53] / 217** | 5×972 / 57.4 / 61.8 / 0.71★ [0.70] / 542 |
| 10 | −3.0 | 0.92 | 1 / 3.4 / 6.3 / 0.40 / 108 | 2 / 6.2 / 9.1 / 0.55 / 217 | 5 / 14.7 / 17.6 / 0.72★ / 542 | 10 / 28.8 / 31.7 / 0.80★ | 21 / 59.8 / 62.8 / 0.84★ |
| 11 | +5.2 | 0.54 | 1 / 2.8 / 5.3 / 0.41 / 473 | 3 / 7.2 / 9.8 / 0.67★ / 1419 | 6 / 13.9 / 16.4 / 0.79★ / 2838 | 13 / 29.5 / 32.0 / 0.88★ | 26 / 58.4 / 61.0 / 0.92★ |
| 12 | +9.7 | 0.54 | 2 / 3.4 / 6.0 / 0.47 / 946 | 5 / 7.8 / 10.3 / 0.68★ / 2365 | 9 / 13.6 / 16.1 / 0.79★ [0.75] / 4257 | 20 / 29.6 / 32.1 / 0.88★ | 31 / 45.5 / 48.1 / 0.91★ |
| 13 | +3.4 | 0.54 | 1 / 3.4 / 5.9 / 0.47 / 473 | 2 / 6.2 / 8.7 / 0.63★ / 946 | 5 / 14.7 / 17.2 / 0.80★ / 2365 | 10 / 28.8 / 31.3 / 0.88★ | 21 / 59.8 / 62.4 / 0.93★ |
| 14 | −14.4 | 4.51 | — | — | — | — | **1×972 / 42.8 / 49.3 / 0.62★ / 108** (today's) |
| 15 | +23.7 | 0.54 | 4 / 3.6 / 6.1 / 0.49 / 2540 | 9 / 7.5 / 10.0 / 0.68★ / 5715 | 18 / 14.4 / 16.9 / 0.80★ / 11430 | 31 / 24.3 / 26.9 / 0.87★ | (31 cap) |

Reading it: the coherent family's admissible range is [8 s, 15 s], with 4 s as the control-and-small-traffic slot
(η 0.40–0.49, PACTOR's short cycle is 0.64 at a 0.2 s turnaround); rung 4 takes 30 s (43 B, η 0.62, against 5 B at
0.18 today); rung 5 takes 60 s (57 B at 0.60, against 5 B at 0.13); rung 6 is unchanged (5 B, 0.21); rungs 7 / 8 / 9
take 60 s in message mode (η 0.69 / 0.73 / 0.71, 0.69 / 0.72 / 0.70 at the floor, against 0.48 / 0.27 / 0.39 today) and
30 s under a host (0.48 / 0.57 / 0.54, N = 1 / 4 / 2); rung 14 is unchanged. Bytes per turn-second, the review's F13
measure, is at or above today's on every rung (rung 6 and 14 equal by construction). With P11's L96 on 7 / 8 / 9 the
30 s column becomes 0.55 / 0.69★ / 0.62★, a note only. Every figure is arithmetic until F1 and F2 measure the blocks in
their trains and the new blocks on their channels.

### 3.9 One source of truth, and what the selector prices

One table, `arq/turn_geometry.py`: per rung the block, the slot set with N_max per slot, S_min per profile, the
reply shapes, and the turn length as a function of N and T. Consumed by the emitter (`AdaptiveLink.transmit` cuts N
and `RungLink.transmit_burst` keys it), the receiver (`StreamingReceiver` schedules block ends and the reply slot from
it), the selector and protosim (`StatRung` reads the real object). Asserted against each other by a test that builds
every rung's train on the real modulator and checks: emitted samples / fs == the table's key-down (FD1's cross-assert
extended to N blocks), the receiver's scheduled ends == the emitted block boundaries, and the selector's turn price ==
the table's. `MAX_KEYDOWN_AIRTIME_S`, `MAX_FRAME_AIRTIME_S`, `MAX_ROBUST_FRAME_AIRTIME_S`, `max_burst_frames`,
`adaptive_burst_cap` and `_BURST_COHERENCE_TIMES` are deleted in its favour, after §7's order.

**The selector's price** (the review's defect 6) is expected delivered payload per turn-second at the slot and N the
session's own queue would take: N × bytes × (1 − FER_block) / turn(N, T, the mixed reply). Two recorded items it
touches, named: (a) C-burst (LESSONS, 2026-10-11) lost 20–33% by pricing each coherent rung at the burst it *could*
key while sessions keyed 8; the lesson was "read the session's own cap", which pricing at the queue's N is, and F15
re-runs its three cells to prove it. (b) Counting payload bytes is the `pricing="payload"` option built default-off
because rung 4's 1 B per 96-bit block made it lose its −14.1 … −13.4 dB window to rung 7
([record](../bench_results/payload_bit_pricing_2026-09-27.md), `test_rung_16_still_owns_a_window_after_rung_19_was_priced`).
Under this design rung 4 carries 43 B per 448-bit block (77% of the block against 89% on rung 7), so the mechanism
that held the option back is removed; the flip is still the owner's recorded call (§8 Q5), and F15 keeps the window
test as its guard.

### 3.10 Baseline and improvement, per element

| element | baseline copied | improvement, or copied exactly |
|---|---|---|
| slot set, shared | FST4's lengths | selected per turn by rung and queue, not per QSO |
| admissible range + traffic rule | PACTOR / ARDOP short–long by buffer | one rule across 16 rungs; the range is derived from η and the cap, not hand-set |
| block trains | the coherent family; M.1798 Annex 2; STANAG; CLOVER; Mercury | copied exactly onto the robust family, with per-block timing tracked (ARDOP, VARA) |
| single block on 4 / 5 | the derived geometry (Step 1b), Step 0 floors | copied exactly, octet-rounded |
| SACK deferral beyond the window | TCP's SACK is advisory; a sender may hold back | sender-side only; no wire change |
| reply sized to the floor | PACTOR CS, VARA ACK | length follows the acknowledged rung's floor, 0.54–12.7 s |
| reply at a computable time | PACTOR's synchronous CS; ARDOP's measured leader | T is the declared p90 (A5); the search window is T's jitter |
| initiator re-drives, responder answers | ARDOP's ISS / IRS | the responder keeps Fractor's implicit data swap and gains a probe anchored to a detected key-down; teardown keeps its own retry; no BREAK |
| decode on the block grid | Mercury's receive planes; H-ceil | one rule for every family and every candidate |
| defer on decoder sync | Mercury `peer_is_transmitting` | copied exactly (owner 2026-10-25) |
| host cap 45 s | Mercury's 45 s turn cap from NNCP | sourced to Pat's 60 s waits; per session profile |
| budgets in turns | PACTOR `MAXErr` counts cycles; Mercury 180 s | seconds floor kept, scaled to the geometry |
| selector prices the turn | Mercury's OLLA prices per frame; M.1798's η(Tf) | prices the whole turn at the slot the queue takes |

## 4. The mechanisms this replaces, keeps or deletes

Every timing mechanism found in `arq/turn.py`, `arq/link.py`, `arq/streaming_rx.py` and
`scripts/stations/station_v0_03.py`, with its fate under §3; the review opened every reference and confirmed the
defaults. "Rule" means it survives as part of the design with its switch deleted; "deleted" means git keeps it, and
nothing is deleted before its replacement has passed §6 (§7's order).

| mechanism | where | fate |
|---|---|---|
| reply probes `FRACTOR_REPLY_PROBES` (off), `reply_shapes_s` | `streaming_rx.py:909–920`, `link.py:1104` | **rule** (§3.5 r. 3): decode at each reply shape's end; the stuck-carrier bounds and the switch go |
| weak-burst probes `FRACTOR_WEAK_BURST_PROBES` (on) | `streaming_rx.py:901–908` | **rule** (r. 1), subsumed by the block grid |
| detected ACK before the lead-list sweep `FRACTOR_DACK_BEFORE_SWEEP` (on) | `link.py` | **kept** as an ordering; the 18-slot sweep disappears because the window is one reply long |
| scheduled end `FRACTOR_SCHEDULED_END` (on), announced-end reply `reply_at_announced_end` (on) | `streaming_rx.py:886–899`, `turn.py:447` | **rule** (r. 1–2) for every family; switches deleted |
| partial-burst extension `FRACTOR_NO_PARTIAL_EXTEND` | `streaming_rx.py:873–877` | **deleted**: the slot bounds the window |
| listen ceiling `_listen_for`: the bursts hypothesis list, the anchor floor, `cold_start_frame_airtime_s`, `listen_keydown_bracket_s`, the SRTT + 4·RTTVAR widening (`adaptive_reply`, off) | `turn.py:1616–1718` | **replaced** by r. 3 and r. 4: the candidate rungs' slots + T + G; the adaptive widening deleted; the cold-start price stays for CONNECT tiers |
| recovery ceiling `_recovery_listen` (1.0× / 1.75×), seize grid `seize_grid_s` (off), `SEIZE_PTT_ALLOWANCE_S` | `turn.py:1731–1780` | **deleted** (r. 4): the initiator re-drives, the responder answers or probes in a slot; the allowance survives as j |
| expected-end decode H-ceil `expected_end_decode`, `--expected-end-decode` | `streaming_rx.py:830–834, 1079–1160`; station `:2774` | **rule** (r. 1), generalised to every block end; flag deleted |
| reply-sized ACK search H-dack20 `--reply-sized-search` (SRTT + 4·RTTVAR, ≥ 3 s, doubling, cap 12 s) | station `:2778` | **deleted**: the search window is [T − j, T + G] |
| crawl detector decode budget `CRAWL_DETECT_WINDOW_DECODES = 2` | `streaming_rx.py:162` | **replaced** by one decode per candidate block end (two in session on a crawl rung; also fixes H-idle's reopened deep-CONNECT case) |
| commanded ceiling `_commanded_ceiling_s`, mirror ceiling `FRACTOR_MIRROR_CEILING` | `streaming_rx.py:179, 216` | **subsumed**: the commanded and fallback rungs' slots are in the candidate set |
| carrier tracker as a timing input (`_CarrierTracker` holding the window; `61b95e6`, `37a2fcd`) | `streaming_rx.py:463–740` | **demoted** to channel-busy (ARDOP's busy detector) and r. 5's defer; the window is the slot |
| late-reply rule R `defer_late_reply` (on), `reply_deadline_s`; Y `responder_answers_only` (off) | `turn.py:409–420, 2384–2440` | **deleted** (r. 2 and r. 4); R's deadline form returns for N = 1 turns only if F14 fires; Y's intent (the responder never seizes) is r. 4 with the detection-anchored probe Y lacked and teardown carved out as `_NEVER_DEFERRED` does; behind the role sub-switch until F11 / F21 pass |
| decoder-sync defer (owner 2026-10-25, [PRD §6](prd_insession_collision_2026-10-23.md)) | not yet built | **rule** (r. 5), the one collision guard |
| CW ID ceiling extension `ceiling_extension`, station `:1464, :2141` | `streaming_rx.py:996–1000` | **deleted**: the ID shifts t0, not the reply time; its length widens only the silent bound |
| idle lookback (18.1 s), continuous receive, idle crawl detector, `idle_edge_span`, `detect_budget_frac` | `streaming_rx.py:224, 829–863` | **kept**: cold start is CONNECT's, unchanged by this PRD |
| `MAX_KEYDOWN_AIRTIME_S` 15, `MAX_FRAME_AIRTIME_S` 15, `MAX_ROBUST_FRAME_AIRTIME_S` 64 | `turn.py:297–320`, `phy.py:70–94` | **deleted** in favour of the table (15 s coherent cap, 60 / 45 s robust caps) |
| `_max_frames`, `_BURST_COHERENCE_TIMES` 5.6 (fit lost 2026-09-07), `max_burst_frames` 16, `adaptive_burst_cap` 64 | `turn.py:400–407, 1782–1830` | **deleted**: N comes from the table and the queue; the Doppler sizing goes with its lost fit (owner, §8 Q9) |
| `RungLink.max_burst_frames` (1 robust / 64 coherent), the one-frame guard in `transmit_burst` | `phy.py:729–750` | **replaced** by N_max(rung, slot) |
| `fade_fallback_burst_cap`, `commanded_burst_cap`, `_rung_burst_cap` / `_pending_burst_cap` | `turn.py:740–789`, `link.py:3052–3062` | **read from the table** |
| declared turnaround A5 `--declare-turnaround`, the negotiated T | station `:2788`, PROTOCOL §7 | **kept**: it is T |
| `listen_guard_s` 1.0 | `turn.py` | **kept** as G |
| fade fallback S2 (3 silent windows, 5 unanswered bursts, the mirror, the 900 s hold) | `turn.py`, `link.py:438–459`, `rate_control.py:968–976` | **kept** (rate control, not timing); counts of turns, now of known length; the responder's probe (r. 4) rides it |
| `no_progress_s` 180, `talk_no_progress_s` 900, `max_burst_retries` 6, linger | `turn.py` | **kept**, `no_progress` scaled to max(180 s, 3 turns) (r. 4, F17) |
| `detected_ack_full_every` 4, `anchor_slot_cap` 2 | `turn.py:393`, station `:2783` | **kept**; the cap is moot in session once the window is one reply long |
| listen-before-talk on CALL | station | **kept** |

Twenty-six rows: seven deleted, five become the rule, six replaced or subsumed by the table, eight kept. The ones
kept are cold start, rate control and session life, which this layer does not own.

## 5. Cost side

* **Wire.** No frame-layout change (v7 and the compact v8 stay as they are). The ladder table changes: DATA blocks
  448 / 560 on rungs 4 / 5, N_max per rung, PROTOCOL §4.1 (its payload column also corrected, 110 → 108, 475 → 473,
  637 → 635), §8.4's deferral rule and a rewritten §8.7; golden vectors for the two new blocks (Python and Rust). A
  today's-table peer is silently incompatible on 4 / 5 and mis-sizes trains; capability bit 7 would make it reported.
* **New failure modes.** (a) A reply keyed at T with a stale frontier when the last block's decode overran: one
  block resent on a train, one key-down on an N = 1 turn; bounded by F14 before rule 2 is adopted for N = 1.
  (b) A timing-drift miss on a late block of a long rung-8 train if the per-block chaining does not hold (F1's clock
  arms; the bench's real clocks). (c) A missed preamble now costs the scheduled decodes of the whole candidate set
  (≤ N_max + 1 one-block decodes in session), where today it cost two whole-window decodes; F19 bounds it. (d) A
  responder that detects but cannot decode probes once per three detected turns, at a time anchored to the
  detection; one that detects nothing stays silent, and the initiator's unanswered-burst fallback (5, 2026-11-09)
  and the no-progress budget recover, as the incumbents do (F21 bounds the probe). (e) Deferred chunks beyond the
  SACK window cost ⌈(N − 1) / 8⌉ turns of resends when a receiver has dropped its hold; a hole pinned at the frontier
  stops new data at the span bound and, after three acks with nothing sendable, ends the session as desynchronised
  rather than live-locking (F20).
* **Forecloses.** Turns over 60 s (a deeper hold rung would need the set extended: no wire change, Burst Len is
  unaffected); more than 31 blocks per turn; padding of any kind; rung changes inside a train (already true); DATA on
  the 232-bit CONNECT geometry.
* **Deletes.** §4's seven rows and the three airtime constants, the derived-geometry switch and its table
  (`TURN_GEOMETRY_K`), W-slot A's remains, in their own commit after §6 passes.
* **Instruments.** protosim: `StatRung` reads `max_burst_frames` off the real object, so trains follow; the FER model
  must price rungs 4 / 5 at their new k (`FerModel.fer(rung, snr, k)` has the parameter; F2's rows are spliced in
  before any protosim verdict); `WallClockSim`'s reply-at-burst-end becomes reply-at-slot; a `handover_loss` scenario
  and two-way queues for the turn fuzzer. stack-sim: stations unmodified; add two-way cells, a slow-decoder arm (a
  CPU-throttled station, the Pi question) and keep the medium's key-down log with every record (§8 Q14). The stream
  liveness fuzzer: both profiles.
* **Migration.** Pre-release, no field peers; both bench machines on the same build, as for v7.
* **Re-measurement.** F1 (trains, with clock arms), F2 (new blocks on five channels), F14 (block decode cost),
  protosim's 13 cells and the C-burst cells, the fuzzers, stack-sim's eight cells plus two-way and teardown cells, the
  bench with the rigs' own clocks, one on-air session per slot class.

## 6. Falsifiers and regression guards

The review's F1–F19 adopted as written except where noted, the re-review's F20 and F21 added, each runnable; the
instruments, cells, seeds and command lines are in the [review](review_turn_layer_2026-11-09.md) "The falsifiers".
"Today" is `55ac702` with `FRACTOR_REPLY_PROBES=1`. Amendments: F9 is a no-regression bar (the 0.5× figure of
revision 1 attributed Pat's 31 s per 889 B window to the turn, and the +12 dB medium log puts the turn's gaps at
0.28 / 0.30 s; the window is Pat's throttle and B2F, the O5-buf item, not this layer's); F11 runs with the role rule
on and includes F8's fade −13 / −18 cells and the two fade guards, rule Y's recorded failure mode; F12 names the
deferral rule as the mechanism under test; F13 passes by construction on rungs 6 and 14 and is still run; F17 tests
the max(180 s, 3 turns) budget.

| # | claim | instrument | fires if |
|---|---|---|---|
| F1 | trains keep the block's FER, under clock offset (§3.3) | `passband-sim`, rungs 7 / 8 / 9 / 14 at N = 1 and N_max (60 s), `moderate` and `good`, floor and floor − 1 dB, 1024 paired seeds; arms: common clock, receive resampled by 1 ± 50e-6 and 1 ± 100e-6, CFO ramp ±1 Hz/min | the last block's FER exceeds the first's by more than 0.03 at either SNR (McNemar one-sided p < 0.05), or the train's per-block FER exceeds the N = 1 frame's by 0.03, on any channel or clock arm; or any block after the first on the ±100 ppm arm decodes below 0.80 of its N = 1 rate |
| F2 | the new blocks hold their floors on every channel (§3.3) | `passband-sim`, rungs 4 / 5 at 448 / 560 (rung 6 unchanged), today's 96-bit arm paired, `good`, `poor`, `flutter`, `static`, floor + 2 … − 3.5 dB in 0.5 dB steps, 256 paired seeds, header 104 | a crossing more than 1.5 dB shallower than the 96-bit arm on that channel, or bytes per turn-second at the new crossing below today's |
| F3 | efficiency at depth and at +12 dB (§3.8) | stack-sim, static −2 dB 10 kB and +12 dB 30 kB, seeds 1–3 an arm | median keyed share < 0.75 at −2 dB, or the p90 key-up-to-key-down gap > T + G + j = 1.8 s from the medium's log; at +12 dB keyed < 0.70 or goodput < 0.95 × today's median (2034–2083 bps) |
| F4 | collisions (§3.5) | stack-sim, the six campaign scenarios plus static −2 / −6, 3 runs an arm | any both-keyed interval > 0.5 s after CONNECT_ACK, in any run |
| F5 | depth delivery | stack-sim, static −6 dB 3 kB and −2 dB 10 kB, seeds 1–3 | median > 600 s at −6 dB or > 450 s at −2 dB, or any run not bit-exact inside 1800 s |
| F6 | bytes per turn (§3.8) | the Step 0 table, then stack-sim's medium log: rung 8 at 30 and 60 s, rung 4 at 30 s | a full-queue turn carries fewer than 434 / 1085 / 43 B, or a key-down exceeds its slot |
| F7 | decode cost per reply window (§3.5 r. 1) | stack-sim `pass_costs`, static −2 and −6 dB, 3 runs an arm | median CPU per in-session window > 1/3 of today's (3–14 s), or any window's decodes exceed N_max + 3 |
| F8 | protosim parity | protosim, the 13 cells, 16 seeds, `--ack-model detected`, against today | any cell < 0.98×, or the −13 / −18 fades < 1.00×, or fewer completions, no exception clause; a loss on `static+12`'s 3 kB boundary is allowed only if the 1–20 kB size sweep stays ≥ 0.98× elsewhere |
| F9 | Pat does not regress (amended) | `fractor_tnc.py --sim-pair`, 20 kB at +12 dB, seeds 1–4, against today | turns per 889 B window above today's, or session time > 1.02 × today's; the sim-pair's turn log attributes the 31 s window before any gain is claimed |
| F10 | determinism (§3.5 r. 2–3) | stack-sim, every in-session reply in every run, from the medium's log and each station's decoded Burst Len | any reply outside [T − j, T + G] of t0 + D + T, or keyed while the peer's key-down is still on the medium |
| F11 | no collision, no stall and no starvation after a lost hand-over (§3.5 r. 3–4) | turn fuzzer `handover_loss` (the first frame of every responder data turn dropped at the initiator; two-way queues; 500 seeds); protosim `fade+6-to--13@10s` and the −18 fades, 16 seeds, and the two fade guards (`test_the_fade_descent_stops_at_the_block_boundary.py`, `test_mirror_release.py`), all with the role rule on; stack-sim two-way, A 30 kB and B 3 kB queued, `--snr-ab 12 --snr-ba -6` and the reverse, 3 runs an arm | any fuzzer episode with both ends in SENDING on the same turn, or a stall, or a responder keying outside a reply slot or its probe time; any fade cell < 1.00× today or a fade guard failing (Y's failure: 1 of 8 sessions moved data at −13 dB); any stack-sim both-keyed interval > 0.5 s after CONNECT_ACK |
| F12 | selective repeat holds on a train with deferral (§3.3) | unit test: 31-block train, block 1 lost, the full report's SACK and the next burst; protosim `static+12-loss0.2` at N = 31 and N = 9, 16 seeds; stack-sim static −2 dB | the resend after one lost block carries more than that block plus new data; `static+12-loss0.2` goodput at N = 31 below N = 9; at −2 dB the share of turns answered by a detected ACK below 0.9^N − 0.1 |
| F13 | no rung slower than today (§3.8) | the Step 0 table at 104 header bits: bytes per turn-second per rung, both header options for 4 / 5 / 6 | any rung's bytes per turn-second below today's at the same floor (rung 6: 0.083 B/s) |
| F14 | the last block decodes inside T (§3.5 r. 2) | `time.process_time`, threads pinned, the station receiver on 448 / 560 / 96 / 972 blocks at the floor and floor − 1 dB, 64 frames each, laptop; × 4 for the Pi | p90 decode of one block > T − 0.3 s at T = 0.5 s or > 2.25 s at T = 2.55 s, on the laptop × 4; then rule 2's N = 1 branch (§8 Q4) |
| F15 | the turn price repeats neither C-burst nor the rung-4 window loss (§3.9) | protosim, the three C-burst burst-8 cells of `qam_protosim_chain_2026-10-11.md` plus `static+4` at 1 and 20 kB, 16 seeds; `test_rung_16_still_owns_a_window_after_rung_19_was_priced` at 448 bits | any cell < 0.98×; rung 4 loses its −14.1 … −13.4 dB window without the owner's recorded decision (Q5) |
| F16 | teardown at depth with DATA ≠ control block (§3.5 r. 1) | protosim `static-15-robust` seed 1 (the traced seed) and a new `static-20-robust` 60 B, 16 seeds; the turn fuzzer's teardown invariant | a DISCONNECT unacknowledged within two turns, or a 96-bit decode miss that drops a scheduled 448 / 560-bit decode (counted in `acct`) |
| F17 | session life at 74 s turns (§3.5 r. 4) | protosim `fade+6-to--18@10s-for1200s` and `static-20-robust`, 16 seeds | a session ended by the no-progress budget while a block decoded in the previous two turns; the fallback walking before 5 lost turns on a static cell at the floor |
| F18 | the carrier-sense defer costs no reply (§3.5 r. 5) | `prd_insession_collision §6`'s four bars | overlap seconds, the fade guards, liveness < 383 / 384, or median session time > 1.05× at zero injected delay |
| F19 | gate 12's damage bound (§3.5 r. 1) | `passband-sim`, the gate-12 session method (−15 dB@4k, `gate12_session_2026-10-05.md`): detection-triggered decodes per window and the longest window held by a missed decode | more than N_max + 3 decodes in any window, or a window held past S + ID + T + G by a missed decode |
| F20 | deferral never reaches the span bound's assertion or the desync blind spot (§3.3) | unit test: rung 15, 31-block turns, the frontier block dropped three turns running; protosim `static+12-loss0.2` with a forced persistent hole at the frontier (3 turns) on rungs 15 and 12, 16 seeds; the turn fuzzer's `heavy_loss` with deferral on | any assertion; any session with no sendable chunk for 3 consecutive acks that is not declared desynchronised; goodput below the no-deferral arm |
| F21 | the probe keys only inside the initiator's window (§3.5 r. 4) | turn fuzzer `deaf_responder` (the responder decodes nothing for k = 3 … 8 turns, then hears; detection-without-decode and no-detection modelled separately); stack-sim `--snr-ab -20 --snr-ba 12`, 3 runs | any probe keyed while the initiator's key-down is on the medium, or outside [t0 + D + T − j, t0 + D + T + G + R_max]; any probe from a responder with no detection; any both-keyed interval > 0.5 s |

Regression guards, run on every candidate build before any default moves (the review's, adopted as written):
the coherent rungs at +12 dB (F3, F8's five coherent cells ≥ 0.98×, the 16 golden vectors unchanged for every
unchanged block); the stream liveness fuzzer in both profiles, 384 of 384 outside the blackout and 0 stalls; the
session fuzzer at 500 seeds on every scenario plus `handover_loss`, only its retry-exhaustion prefixes; protosim's
13 cells against `55ac702` with F2's rows spliced into `FerModel` first; `select_tests.py --worktree --run` green,
every new switch in the reachability register, the doc-structure test; the bench (`RF-bench`, B8's shape, strong and
deep, both directions, both rigs' sound cards) before any on-air slot class.

## 7. Build plan

Each step ends in a measurement; nothing is deleted before its replacement has passed; the whole layer lands behind
one switch so stack-sim can A/B it (the W-slot method, which attributed its verdict). The review's eight changes are
folded in.

0. **Fix the instruments** (ungated): `HEADER_AND_CRC_BITS` → 104 in `run_turn_slots_step0.py` and
   `derive_turn_geometry.py`; the script prints §3.8 for every rung, slot and N, with both header options on rungs
   4 / 5 / 6 and bytes per turn-second beside today's (F13); PROTOCOL §4.1's payload column corrected in the same
   commit. Measurement: the printed table equals §3.8 within 0.01 s and 0.01 of η.
1. **Step 0a, the train receiver as a design step** (`passband-sim`, laptop, no keying): `SplitBaudLink` transmits
   and receives N payloads behind one preamble with per-block chained timing; `RungLink.transmit_burst` /
   `_receive_robust` for N > 1; F1 with its clock-offset and CFO-ramp arms; F14's block decode cost measured here,
   before rule 2 is adopted. Fires → chaining revised or N_max shortened for that rung.
2. **Step 0b, the new blocks and the header decision**: rungs 4 / 5 at 448 / 560 on the four remaining channels,
   header 104, spliced into the crawl surface (F2, F13); then §8 Q3 is put to the owner; only then golden vectors.
   Gate: the owner reads 0a, 0b and F14.
3. **Protosim's FER rows before any protosim verdict**: F2's rows into `FerModel`; the `handover_loss` scenario and
   two-way queues into the turn fuzzer; `WallClockSim`'s reply-at-slot.
4. **The layer behind `FRACTOR_TURN_LAYER=1`**, nothing deleted: the table as the one source (emitter N, receiver
   grid, selector price), the train emitter with the receiver of step 1 (receiver first, never after), the reply
   slot, the owner's window, the SACK deferral with its span bound and desync clause, the defer; and under a
   sub-switch `FRACTOR_TURN_LAYER_ROLE` (default 0 = today's recovery ceiling under the new timing) the
   initiator-re-drives rule with the responder's detection-anchored probe, so a collision in step 5 is attributed to
   the timing rules or to rule 4 (the W-slot correction's lesson). Measurement: the F12 and F20 unit tests; the turn
   fuzzer (F11, F16's invariant, F20's `heavy_loss`, F21's `deaf_responder`) and the stream liveness fuzzer in both
   profiles; protosim's 13 cells (F8), the C-burst cells (F15), F11's fade cells and guards with the role rule on,
   the teardown and life cells (F16, F17), F20's forced-hole cells.
5. **stack-sim, the switch against `55ac702` + probes**, interleaved on the same medium seeds, 3 runs an arm, the
   role sub-switch off and then on: the eight cells (F3, F4, F5, F6, F7, F10), the two-way cells (F11), the deaf
   responder (F21), the F18 bars. A failed falsifier stops here with its mechanism named.
6. **The deletions, in their own commit**: §4's seven rows, the three constants, the derived-geometry table, after
   F3–F5, F10–F12, F20 and F21 pass; then three stack-sim cells re-run to show the deletion changed nothing (D1's
   method).
7. **The profiles and the traffic rule**: the 45 s host profile in `fractor_tnc.py`, 60 s in message mode; the
   stream liveness fuzzer in both; the Pat sim-pair (F9); protosim's 1–20 kB size sweep at +12 and +4 dB.
8. **The wire documents**: PROTOCOL §4.1, §8.4, §8.7, §5.7's scope (rung 6 only), DECISIONS, the register's rows,
   `design.md` §4b's status line. Measurement: the doc-structure test, `select_tests.py --worktree --run`.
9. **The bench and the air** (`RF-bench`, then `real-HF`): B8's shape with the two rigs' own sound cards (the clock
   arm F1 cannot see), strong and deep, both directions, bit-exact; then one on-air session per slot class, rung 4 at
   448 bits first (never flown), then rung 8's 30 s train, then rung 7's 60 s.

Steps 0–3 are instruments and measurements and can start now; step 4 onward waits on the gate.

## 8. Open questions, the owner's, with a recommendation each

Revision 1's eight and the review's eight, deduplicated.

1. **The role swap** (review 1, re-review N1 / N2 / N5). Recommend §3.5 rule 4: Fractor's implicit swap kept (data
   in the reply slot), the initiator alone re-drives after silence, the responder probes once per three *detected*
   but undecoded turns at a time anchored to that detection, stays silent when it detects nothing, and keeps
   today's retry for teardown; the owner's window covers the peer's data slot from the first data turn; no BREAK (its
   live-lock is recorded). Falsified by F11 and F21 before any deletion, behind the role sub-switch.
2. **SACK against the train** (review 2, re-review N3). Recommend the sender-side deferral of chunks beyond the
   bitmap (no wire change), bounded by the in-flight span and counted by the desync clause, and N ≤ 31; the fallback,
   if F12 or F20 fires, is N ≤ 9 at a cost of 0.26 in η on rung 0.
3. **The header on rungs 4 / 5 / 6** (revision 1's Q3, review 3). Recommend: rungs 4 / 5 on the full header (43 / 57 B),
   rung 6 unchanged on today's 96-bit compact frame; no layout change. The alternative, the compact header with a
   6-bit Length on all three (49 / 63 / 11 B), is a version-8 layout change worth 12% on 4 / 5 and 2.2× on the hold rung.
4. **The N = 1 reply rule on a slow decoder** (revision 1's Q5, review 4). Recommend measuring first (F14); if the
   block decode does not fit T ≤ 2.55 s on the laptop × 4, widen T's wire unit to 20 ms (a CONNECT payload change)
   rather than return to the deadline form, so the window stays computable.
5. **Pricing in payload bytes** (review 5). Recommend yes, as the recorded call: the 448-bit block removes the
   mechanism (1 B per 96-bit frame) that held `pricing="payload"` back; F15 guards rung 4's window.
6. **Session budgets at long turns** (review 6). Recommend `no_progress = max(180 s, 3 turns)` and the counts kept
   as counts (F17).
7. **The host cap** (revision 1's Q1). Recommend two profiles: 45 s under the TNC (rungs 14 / 5 / 6 message-mode only,
   Pat's floor −11.9 dB) and 60 s in message mode. Rung 14 misses the host cap by 4.3 s; a 50 s cap would admit it
   inside Pat's 60 s, to be revisited on Pat evidence, not now.
8. **The deep CONNECT** (revision 1's Q2). Recommend keeping rung 6's 84.1 s tier as the one key-down over the cap:
   it is the only tier that clears −20 dB, and establishment is not a turn.
9. **The Doppler-sized burst** (revision 1's Q4). Recommend deleting it with its lost fit (optimum 16 frames at every
   Doppler 0.1–2 Hz, 2026-09-07); N comes from the queue and the slot.
10. **Rung 14's block** (revision 1's Q6). Recommend keeping 972 (η 0.62, unchanged, measured on five channels and on
    air); the derived 1462 would buy 0.11 for a new row on five channels.
11. **Capability bit 7 as a geometry-table version** (revision 1's Q7). Recommend yes: one reserved bit, and a
    mismatched peer is reported rather than silent.
12. **The efficiency target and the coherent cap** (revision 1's Q8). Recommend accepting 0.6 as the range's lower end
    and 15 s as the coherent cap; the incumbents' 0.85 needs their 0.2 s overheads, and 30 s coherent buys 0.07–0.09.
13. **P11's bundle** (review 7). Recommend the table stays at the shipped preambles, as it is; P11 lands on its own
    on-air condition and the 30 s column is then re-read.
14. **The record's log** (review 8). Recommend every stack-sim record keeps the medium's key-down log (or its gap
    statistics), so §0-class figures can be re-derived from the repo.

## 9. Resolution of the review

One row per defect: what changed in this revision, where, and what measurement still settles it.

| defect | resolution | where | settled by |
|---|---|---|---|
| B1 no role-swap rule | adopted: implicit data swap in the reply slot; initiator alone re-drives after silence; responder probes once per 3 silent turns at a computable time; BREAK rejected with its recorded live-lock named | §3.5 r. 4, §1 (rejected list), §4 (R / Y row) | F11 on the fuzzer and two-way stack-sim before any deletion (step 5) |
| B2 31-block train vs 8-bit SACK and the all-received ACK | adopted: sender-side deferral of chunks beyond the bitmap (no wire change; widening SACK breaks the 96-bit lean frame); the reply priced P(all)·R_dack + (1 − P(all))·R_full and η shown at the floor | §3.3 last paragraph, §3.4, §3.8 brackets | F12 (unit test, `static+12-loss0.2` at N = 31 vs 9, the −2 dB ACK share) |
| M3 rung 6 at 144 bits slower than today | adopted: rung 6 keeps today's 96-bit compact frame; the compact-header alternative is Q3 | §3.3, §3.6, §3.8 row 6 | F13 at 104 header bits (passes by construction; still run) |
| M4 reply-at-slot on N = 1 turns; block decode cost unmeasured | adopted: rule 2 unconditional for trains, conditional on F14 for N = 1, with both branches written; T's 20 ms unit named as a CONNECT change | §3.5 r. 2, §8 Q4, §5 (a) | F14 in step 1, before the rule is adopted |
| M5 train timing drift outside the receiver's search | adopted: per-block chained timing with a symmetric ±0.5-symbol search, per-block CFO where the tones allow; the ±50 / ±100 ppm and CFO-ramp arms; the bench's real clocks as the arm no simulator sees | §3.3 "Timing and CFO across a train" | F1's clock arms; step 9's bench |
| M6 the turn price re-attempts C-burst and flips payload pricing silently | argued and adopted: pricing at the queue's own N is C-burst's lesson ("read the session's own cap"), proven by re-running its cells; the payload flip is named as the owner's call, with the mechanism that held it back (1 B per 96-bit block) shown removed | §3.9, §8 Q5 | F15 (the three C-burst cells, the rung-4 window test) |
| M7 the DATA ≠ control teardown blind spot on 4 / 5 / 6 | adopted: rule 1 states that a missed shorter candidate does not drop the detection while a longer end is pending, and re-crossings never re-arm; in session the crawl candidates are two, today's budget | §3.5 r. 1 | F16 (the traced seed, `static-20-robust`) |
| M8 budgets not re-derived for 66–74 s turns | adopted: `no_progress = max(180 s, 3 turns)`; the silent-window and unanswered-burst counts kept as counts of turns | §3.5 r. 4, §4 | F17 |
| M9 the plan deletes before it measures, and measures a bundle | adopted: one switch, receiver before emitter, protosim rows before protosim verdicts, deletions in their own commit after F3–F5 and F10–F12, the role rule's own falsifier, P11 unbundled, the bench clock arm | §7 | the order itself; D1's re-run after step 6 |
| M10 weak bars (F1's 0.02, F8's escape clause, F9's attribution) | adopted as rewritten; F9 made a no-regression bar with the attribution done first | §6 | — |
| m11 header accounting drift (88 vs 104) | adopted: §0 restated at 104; the script and PROTOCOL §4.1 fixed in step 0 | §0, §7 step 0 | step 0's printed table |
| m12 the slot rule's holes | adopted: S_max from the cap, S_min from η or S_max, the admissible set [min(S_min, S_max), S_max], exclusion only when no block fits the cap; rung 5 at 30 s excluded because 232 bits is the CONNECT geometry | §3.2, §3.7 | — |
| m13 rule 1's anchor without a detection | adopted: the table of what each end knows states the three cases (detected; own last reply + T; neither → wait for detection) | §3.5 table | F10 |
| m14 "not frame v8" conditional | adopted: with Q3 as recommended no layout changes; the alternative is named a version-8 layout change | §3.6, §5 | — |
| m15 §0 statistics not in the record | adopted: the source path named; the medium log asked for in every record | §0, §8 Q14 | — |
| m16 gate 12's damage bound | adopted: in-session candidates are two on a crawl rung and N_max + 1 on a train, each one block; the false-detection side is F19 | §3.5 r. 1, §5 (c) | F19 |
| N1 (re-review, closed at the final check) the probe timed from a t0 a deaf responder lacks; "S − D < G + R_max" false for a short key-down; revision 3's first fix covered the probe's length but not its start offset | adopted: the probe is anchored to a detected-not-decoded key-down at t0_detected + S_max + T; a responder with no detection stays silent; for a known-silent responder the owner's window ends at t0 + S_max + T + G + R_probe, which covers the start offset S_max − D (46.7 s for one rung-8 block in 60 s) as well as the length; the detector's measured reach (≈ 3 dB below the floor, `crawl_burst_detector.py:11–12`) stated, so the probe covers a shallow one-way fade and the initiator's fallback covers a deep one | §3.5 table, r. 3 and r. 4, §5 (d) | F21 (`deaf_responder`, stack-sim −20 / +12) |
| N2 (re-review) R_max control-length at the peer's first data turn | adopted: R_max is the peer's data slot whenever the peer has had data this session, set more-queued, or its state is unknown; the swap is announced a turn ahead by more-queued (`_build_burst` already emits it); rule 5 is no longer load-bearing | §3.5 r. 3 | F11's two-way stack-sim cells |
| N3 (re-review) slot-filling walks the span to `_BYTE_WINDOW`; deferred chunks blind `DESYNC_ACKS` | adopted: new data cut only while span + one slot's payload < `_BYTE_WINDOW`; the desync clause counts held *or deferred-and-unsendable*; the dropped-hold cost corrected to ⌈(N − 1) / 8⌉ turns | §3.3 last paragraph, §5 (e) | F20 |
| N4 (re-review) the detected ACK over a dropped hold | verified already impossible in the code (`_last_burst_whole`, `turn.py:2859`); cited | §3.3 | — |
| N5 (re-review) rule 4 forbids a responder's DISCONNECT retry | adopted: teardown carved out as `_NEVER_DEFERRED` carves it out of R | §3.5 r. 4 | F16's teardown invariant |
| N6 (re-review) rung 8's full report 1.99 vs 4.16 s | adopted: the anchor's 1.99 s at rung 8's and 10's floors (above −5 dB); brackets recomputed (0.56 / 0.72) | §3.4, §3.8 | — |
| N7 (re-review) Y's starvation figure cited to the wrong place | adopted: cited to `arq/turn.py:409–413` | §3.5 r. 4 | — |

Nothing in the review or the re-review was rejected outright. One amendment: F9's 0.5× Pat claim was the PRD's own
error, withdrawn. Both blockers now close on paper; what then decides is F1, F2 and F14 before any default, and
F11, F20 and F21 before any deletion.

## 10. Build log (owner GO 2026-11-09)

**Step 0, the instruments (`sim` arithmetic).** `scripts/derive_turn_geometry.py` prints §3.8 by default
(`--derived` keeps the derived single-block geometry for its own record) and the instruments read the header from
the frame module (104 bits). It reproduces every §3.8 cell within 0.1 s and 0.01 of η
(`scripts/tests/test_derive_turn_geometry.py`). Two corrections to §3.8. A block carries whole octets, 108 per
972-bit block, so trains carry slightly less than the table printed: rung 8 at 60 s 1080 B, not 1085; rung 0 at
15 s 5239, not 5246. The compact header with a 6-bit Length costs 3 more bits than §8 Q3 priced: 48 / 62 / 10 B on
rungs 4 / 5 / 6, not 49 / 63 / 11. **F13 passes on every rung**: rung 4 1.19 against 0.33 B per turn-second, rung 5
0.77 against 0.15, rung 8 17.9 against 6.7 (message mode; 14.0 under the host cap), the coherent rungs at or above
today's (rung 0 408 against 333, its turn now 31 blocks). PROTOCOL §4.1's payload column now gives v7's values.

**Steps 0a and 0b, and F14 (`passband-sim`; [record](../bench_results/turn_layer_steps_0ab_2026-11-09.md)).** The train
receiver is built (block 1 as a lone frame; each later block chained and tracked within the clocks' drift bound).
F1 holds for rung 8 on all 28 cells and fires for rung 7 (5 cells) and rung 9 (3), a dB below the floor, six of the
eight on the CFO-ramp arms; by this PRD's own rule they key one block until per-block CFO re-estimation passes their
own F1 rerun. F2 holds for rung 4's 448-bit block on all five channels (up to 2.1 dB deeper) and fires for rung 5's
560-bit block on `flutter`, so rung 5 keeps today's frame. F14 holds (worst p90 × 4 = 0.92 s; rule 2 needs T ≥ 1.22 s
on a Pi). Found: today's lone rung-8 frame is fragile to a fast receive clock (FER 0.084 at +100 ppm against 0.008).

**Step 4a, the geometry behind `FRACTOR_TURN_LAYER=1`.** One table (`arq/turn_layer.py`) gives each rung's train per
profile; the ladder puts rung 4 on 448 bits with its F2 rows (`arq/fer_surface_turn_layer.py`); the link's burst cap
and the session's burst are the table's; trains key one preamble and are received by the train receiver, the
streaming receiver holding a train to its announced end and decoding the span again there; chunks past the SACK reach
are deferred, new data is bounded by the span, and deferred-and-unsendable chunks count toward the desync guard; a
failed window on rung 4 also tries its 96-bit lean control block. The timing rules (§3.5) are step 4b. Measured
before stack-sim: the session fuzzer with the switch on shows only its designed prefixes.

**Step 4a on stack-sim (`stack-sim`; [record](../bench_results/stacksim_turn_layer_4a_2026-11-09.md)).** Six defects,
each found by a failed or slow session and fixed behind the switch on branch `tl-4a-fixes2`. The first train after a
CONNECT ran into a capture arena sized for 15 s. Linger windows waited out the peer's turn. A missed provisional
detection suppressed the true preamble's refinement, which left one −2 dB session undelivered; a replay of its dumped
window confirmed it. Then two regressions of the arena fix itself, both pinned: the bound was ladder-wide, and it set
the stuck-carrier bound. The arena is now the train turn of the window's own decode plan, in session only. After the
fixes every turn-layer session delivered. At −2 dB the three seeds reached DISCONNECT in 299–710 s against v7's
341–497 s; the slow one (710 s) lost ~300 s to an unexplained rung mismatch after a deep CONNECT, and the same seed
on the final commit took 319 s. At −6 dB, where the layer keys rung 9's single block as v7 does, two seeds match v7
(545–561 s against 564–566 s); the third, the hard seed, took 1043 s with six ~4.5 s ceiling-race collisions where v7
did not establish. Stack-sim is not
reproducible run to run, so these are per-seed observations, not ratios. Known and left to 4b: the listen ceiling
prices a train as N lone frames (ceilings of 121–237 s for a 57 s train), harmless while the window resolves on the
train's own end.

**Step 4b, first rules (`sim`, `passband-sim`, `stack-sim`; [record](../bench_results/turn_layer_4b_2026-11-10.md)).**
Rung 5 keeps today's frame (a defect against step 0's record). 2g, a per-block residual CFO on a train's later blocks,
clears F1 on rung 7 (all 28 cells) and on rung 9's ramp arms; rung 9's +50 ppm cell still fires, so rung 9 keeps one
block and rung 7 keys three. Rule 3 and the announce rule built; slow start (a train rung the fade fallback reached
keys one block until a turn on it is answered) brings the vanish cell back to v7's 15/16 and fires F8 on the −18 cells
by 0.5–1.2%. Rule 4 (Y, the probe, the initiator's hold) fires F11 in every variant, Y alone carrying the loss; it
stays behind `FRACTOR_TURN_LAYER_ROLE` for the owner. On stack-sim the −6 dB ceiling race is gone on three seeds
(0 collisions; the hard seed 833 s against 4a's 1194 s), at 0.79–0.84× v7 on the other two. That cost was rule 3's
bound taking the 84 s CONNECT tier, fixed after the campaign, unflown. Rules 1, 2 and 5 not built.

**v8 (owner 2026-11-10) and rule 5 (`sim`; [record](../bench_results/turn_layer_4b_2026-11-10.md)).** The layer is to
become the default as frame version 8. Rule 5 is built behind the switch: a silent in-session ceiling holds the window
one look past its own decode, the longest robust preamble the connected peer can open with, so a re-drive keyed
during a slow decode is heard rather than keyed into (the 4a run's six collisions, 1.3–13 s into the initiator's
burst). Recovery stays today's ceiling under rule 5; stack-sim decides it, against the falsifier written in the record.

**2026-11-11: the receive-window defects, and what is left for rule 4 (`sim`, `stack-sim`).** An audit of every window of
campaigns 13–14 found 27–187 s a session spent in windows resolving long after the peer's key-down. Two defects,
fixed: a robust window had no probe for the anchor's control frame, and the energy tracker took its floor from the
digital zeros a window opens on ([record](../bench_results/anchor_control_probe_2026-11-11.md)). Establishment now
goes robust after one coherent CONNECT ([record](../bench_results/establish_order_2026-11-11.md)). Rules 1 and 2 are
deferred on their measured payoff: decode after a burst ~0.2 s, reply latency 0.56–0.91 s median. Campaign 16
([record](../bench_results/stacksim_campaign16_2026-11-11.md)): 9 of 9 bit-exact; one 1.64 s collision, the ceiling
race. A train failed at the rung 10/8 boundary, both ceilings expired 0.4 s apart, and A's closed inside B's recovery's
lead silence, before any preamble a detector could see.

A proposal for the owner, not built: rule 3's window for the initiator also covers the responder's recovery. The
responder keys that recovery at its own ceiling, a time both ends can compute from the table (its window opens at its
key-down's end and runs the initiator's full turn + T + G + its look). The initiator's window then runs to that start
+ the recovery shape + G before it re-drives. This keeps the responder's report-carrying recovery, whose removal is why
Y failed F11 (vanish 0/16), and orders the two ends the way ARDOP's ISS/IRS timing does. Costs: the initiator waits
one recovery shape longer when the responder is gone, and the computation couples the two ends' window arithmetic
(a drift between them reopens the race). Falsifier to write before any build: F11's cells no worse than the layer
default, and on stack-sim no both-keyed interval over 0.5 s in the −2 dB cells across six seeds.

**2026-11-11 night: the proposal fails its falsifier; the race is answered by keeping real time and sensing both
detectors (`sim`; [record](../bench_results/recovery_order_2026-11-11.md)).** Owner GO on the proposal. Its premise
failed on campaign 16's logs: both racing windows ran ~19 s past their ceilings on CPU. Each reply probe decoded every
slot of every plan rung over noise; the responder's silent window spent 26.9 s of CPU against a 29.1 s ceiling. Two
defect fixes: a probe decodes one slot per rung (15.4 s), and rule 5's look scans the CFAR over the audio a decode
held back, so it sees a coherent recovery as well as a robust one. The ordering itself fired its falsifier on protosim
and is reverted. Fade +6 → 0 dB ran 1.06× and static +12 at 20% loss 1.07×, each with a new collision, because the
responder's real ceiling prices hypotheses the initiator cannot see (3.7 s off on seed 12). A lost reply is
indistinguishable from a silent responder, and no window satisfies both cases when H is a coherent frame. Rule 4 stays
the incumbents' order by construction (1.75× the initiator's ceiling), now protected by carrier sense on both
detectors. Campaign 17 measures it.

**2026-11-12: the v8 flip, built on branch `v8-flip`, not merged (`sim`, `stack-sim`;
[record](../bench_results/v8_flip_2026-11-11.md), [plan](prd_v8_flip_2026-11-11.md)).** The layer and reply probes are
the code, frame version 8 (nibble 8, compact 9), Y and the derived geometry deleted, PROTOCOL v8. V1 and V3 hold on
protosim (15 of 15 cells identical to `main` with the switches set, until rung 4's floor moved, then 13 of 15). The
full suite's 102 failures were a protosim stand-in missing the reply-shape interface, an inconsistent rung-4 ladder
entry (floor now −13.7 dB), instruments that told the families apart by burst capacity, and pins of v7 behaviour;
three strict xfails are owner or WS items (the −13 dB fade guard, rung 4's 448-bit row, the keep-up margin). V4 on
stack-sim: 11 of 11 bit-exact, longest overlap 0.32 s, the −2 dB median 357 s against 430 s; it fires on one cell
(−2 dB seed 2, 1.15×), inside that seed's run-to-run spread. Also found: an idle window cannot time a coherent CONNECT
below about −1 dB@4k; a 2k-CFAR probe reaches both campaign-17 misses but fires 30 times an hour on noise, so it
is not kept ([record](../bench_results/idle_connect_probe_v2_2026-11-12.md)).
