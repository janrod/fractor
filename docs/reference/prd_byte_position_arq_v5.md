# PRD — v5: ARQ over byte positions, not frame indices

**Status:** Design, on paper. Not built, not gated. Owner review required before any code
(CLAUDE.md "Design discipline": Research → Solution → Review → Gate → Code).
**Author:** design-lead session, 2026-09-07.
**Touches:** the wire format (`arq/frame.py`), the ladder↔link interface, and station
behaviour → this is a design-gated change, not an instrument or a defect fix.

> **RF review outcome (2026-09-07, `scratchpad/v5/review/rf_review.md`): proceed with changes, do
> NOT build yet as a uniform format.** Every arithmetic table below was recomputed from the code and
> is exact. Two corrections the owner must read first: (1) **the headline motivation in §1/§6.1 is
> stale** — the "1037 < 1305 bps at +22 vs +10" anomaly was fixed in v4 on this PRD's own authoring
> date (the cold-start `ingest`/`advance` split, `STATUS.md`); v4 now reads 1886 @ +22, ordering
> restored, and §6.1's pass condition is already met. v5's real drivers are the code deletion (the F2
> corruption class) and the *future* multi-block ladder — which is **not built** (rungs 1–8 all run
> k=972 today). (2) **The k=96 fit (P1) is a wire fork, not a footnote:** no v5 frame of ANY type fits
> the 96-bit robust-control block (`arq/link.py:109`), which is real-HF bench-proven at −17/−20 dB, so
> uniform v5 breaks that waveform. Resolve P1 as an explicit family-fork jointly with the offset width
> (O1) before M-v5.0; the recommended 8-bit robust offset is itself unmeasured (256 B at rung 16 =
> ~133 s, and it wraps within the robust leg).

This document is the artefact the owner gates on. It follows the mandated order: Problem
measured → baseline copied → improvement → design → cost/forecloses → the measurement that
would prove it wrong → adversarial pre-mortem → milestones. Every open question is flagged
for the owner, not silently resolved.

---

## 1. Problem, measured

Fractor's link layer cuts the payload byte-stream into chunks of **exactly one PHY
codeword's payload** (`TurnSession.__init__`: `chunk = Frame.max_payload_bytes(k)`), numbers
each chunk by a per-frame **sequence index** (mod-256 wire `seq`), and acknowledges by frame
index (`ack_seq` = next-expected frame). The chunk size is therefore welded to the rung's
block size `k`. The ladder now spans two block sizes and is about to span more:

| rung(s) | modulation / rate | `k` (block_bits) | v4 max payload |
|---|---|---|---|
| 0 | wide-16QAM r3/4, 5554 bps | **1458** | 171 B |
| 1–8 | 16QAM r3/5 … BPSK r1/2 | **972** (default) | 110 B |
| 16–18 | robust split-baud crawl | **96** | 1 B |
| *future* wide-16qam-r4/5 · r5/6 · r7/8 (n=1944) | goodput-winning rungs | **≈1555 · 1620 · 1701** | 181 · 189 · 199 B |

Source: `arq/rate_control.DEFAULT_LADDER` (rung 0 `block_bits=1458`; robust rungs
`block_bits=96`; the future k values are the regenerated FER surface's winning wide rungs at
n=1944, per the task brief). Every block-size boundary the transfer crosses forces
`TurnSession.rechunk` to invalidate and re-cut all unsent chunks, flush the M8 frame cache,
clear the SACK suppression set, and drop the receiver's out-of-order buffer
(`_apply_pending_rechunk`, `_on_frames`).

**The cold-start cost, at its operating point.** From the 20 kB runbook re-measurement
(`docs/STATUS.md`, "Owner item from the re-measurement"), evidence class **sim**:

- At **+22 dB@4k**, the station's wire rate is **1037 bps — *below* its 1305 bps at +10 dB**,
  with no burst failed and nothing retransmitted. Cause: the initiator builds its first DATA
  burst the turn *before* the peer's SNR report moves `tx_rung` from the anchor (k=972) to
  rung 0 (k=1458). Because `sess.rechunk` runs *after* `on_burst`, the first burst is cut at
  k=972, and `AdaptiveLink.transmit` deliberately flies that 972-cut burst at the **anchor**
  rather than under-fill rung 0: **11 frames at 803 bps = 13.8 s, against 3.4 s for the same
  bytes at rung 0.** On a 3.6 kB transfer that single burst is **half the session's airtime**.
- At **+10 dB@4k** the target rung (rung 3) shares the anchor's k=972, so the same ordering
  costs nothing — the anomaly is specific to crossing the 972↔1458 boundary at cold start.
- `CostModel` has **no term** for a block-boundary transition, so the goodput criterion
  cannot see this cost (measurement discipline: the model and the implementation must assert
  against each other; here they simply don't model it).

**The multi-block-size future.** The regenerated surface's winning rungs
(`wide-16qam-r45/r56/r78`) add three *more* distinct block sizes (≈1555/1620/1701). Under the
current design each is a fresh re-cut boundary, and each mid-transfer transition pays a
re-cut (unsent chunks invalidated), a cache flush, and a receiver ooo-buffer drop. The whole
apparatus of `_pending_k` / `_ack_synced` / `_ack_frontier_abs` / the quiet-probe escape
(`recut_stall_turns`) exists **only** to make that renumbering safe — and it is the most
intricate and defect-prone code in `arq/turn.py` (fuzz findings F2, the stale-ack re-cut
corruption class: `2878/3000 B, diverges at byte 666, both DONE`, pre-fix).

**The structural fix.** Number the ARQ by **byte position in the stream**, not by frame
index. A frame carries as many bytes as its rung's block holds; sequence/ack become byte
offsets/ranges; a byte's offset is invariant under any re-cut, so **a rate change costs
nothing on the wire and deletes the renumbering machinery entirely.**

---

## 2. Baseline copied

Two proven baselines, and v5 is a composition of them — named per CLAUDE.md's stance.

**TCP (the byte-stream ARQ, proven for four decades).** TCP sequence numbers *are* byte
positions in the stream, not segment indices; RFC 2018 selective acknowledgement names
**byte ranges** (left-edge/right-edge), not segment numbers. The direct consequence is the
one Fractor wants: **resegmentation is free** — a path MTU change re-cuts the byte stream
into different segments and *no sequence number changes*, because the numbering is over bytes
the segmentation never touched. Fractor's rate change is exactly an MTU change. TCP also
supplies the wrap-safety idiom v5 reuses: a sequence space far larger than the in-flight
window makes modular arithmetic unambiguous — the same trick `arq/turn.py` already runs on
its mod-256 chunk index ("the in-flight window is far smaller than 256").

**STANAG 5066 (the HF-domain proof).** `prior_art_arq.md` names it the better-fit incumbent:
its D_PDU + windowed selective repeat decouples the **acknowledged unit** from the
**transmission** — many small, independently-acknowledged units inside one long transmission,
acknowledgements delayed and batched, a 128-deep window over transmissions up to 127 s. The
survey line that "the PHY has only one block size" — the reason cumulative-only was defensible
in `prd_turn_protocol.md` §5c's original form — **is now stale**: the ladder spans block
sizes, so the acknowledged unit must be decoupled from the block, which is precisely STANAG's
move. Fractor already reversed §5c and shipped selective repeat (the 8-frame SACK bitmap,
measured 1.29–1.74× on marginal paths); v5 keeps that reversal and re-expresses the unit in
bytes.

**What v5 copies, precisely:** TCP's *choice of the byte as the sequenced/acked/reassembled
unit* and its *byte-range SACK and wrap idiom*; STANAG 5066's *decoupling of the acknowledged
unit from the transmission* so the transmission (a burst) can be cut to whatever the current
rung holds. This is not clean-sheet: both halves are settled answers.

---

## 3. The improvement (what Fractor's measured surface lets it do)

Per the stance, name the improvement over the incumbents' fixed-shape search, backed by an
asset they lack.

The incumbents decouple the ack unit from the transmission but then **fix** the segment/block
geometry: STANAG's D_PDU size is set by the standard; TCP's MSS is negotiated once and stable
on a wired path. They fix it because they had **no cheap evaluator** to choose block size per
operating point — the human limit was that a per-rate block-size table is uncomputable by
hand across the fading × SNR × modulation space.

Fractor has that evaluator: the **regenerated FER surface** (`scripts/run_goodput_selection_
campaign.py`, 256 blocks/point) already ranks rungs on *expected delivered goodput* and the
winning coherent rungs carry **different block sizes on purpose** (rung 0 at k=1458,
`wide-16qam-r45/r56/r78` at k≈1555/1620/1701 — larger k amortises the acquisition preamble
over more payload where the channel allows). So Fractor's ladder *wants* the block size to be
a free per-rung choice driven by the surface — exactly what a frame-index ARQ forbids, because
changing the block renumbers the sequence space.

**The improvement:** byte-position ARQ lets the surface pick each rung's block size on
goodput with **zero wire cost and zero re-cut penalty at every transition** — the block-size
degree of freedom the incumbents' fixed-shape search foreclosed becomes free to exploit. The
asset that backs the claim is the surface itself (measured, not hoped), and the specific gain
it unlocks is the cold-start anomaly's disappearance (§1) plus every future mid-transfer
transition costing nothing.

Secondary improvement, also measured-backed: v5 **deletes** the F2 corruption class. The
stale-ack re-cut corruption (fuzz F2), the currency-gated safe point, and the quiet-probe
escape all exist solely because index renumbering across a re-cut can strand sent-but-unproven
chunks. Byte offsets do not renumber, so the class is *structurally* gone, not merely guarded
(this must be **proven**, not assumed — see §6.3 and §7).

---

## 4. Design — v5 wire format and `TurnSession`, field by field against v4

### 4.1 What the version byte gates

v4's version field is 4 bits at the top of the header, "only ever grows downward, never
moves" (`arq/frame.py` docstring), and v5 = 5 is an **assignable** version (5..11 remain;
12..15 reserved forever). A v4 parser reading a v5 frame returns
`VersionMismatch(seen=5, ours=4, crc_ok=None)` — **attributable, not silent noise**
(`from_bits`, the assignable-future branch). So v4↔v5 non-interop is a clean, version-first
break, not a CRC gamble. v5 is the third wire break (v3→v4→v5); both ends must be v5.

### 4.2 v5 header, field by field

| field | v4 | v5 | note |
|---|---|---|---|
| version | 4 | 4 | v5 = 5; version-first parse unchanged |
| type | 3 | 3 | unchanged (`FrameType`) |
| **seq / offset** | 8 (frame index; SACK bitmap on ACKs) | **16** `data_offset` (byte offset, mod 2¹⁶) | +8 bits |
| **ack_seq / ack_offset** | 8 (next-expected frame) | **16** `ack_offset` (cumulative byte frontier, mod 2¹⁶) | +8 bits |
| rate_idx | 5 | 5 | unchanged; also the SACK stride key (§4.4) |
| snr_q | 8 | 8 | unchanged |
| doppler_q | 8 | 8 | unchanged |
| session_id | 8 | 8 | unchanged |
| flags | 5 | 5 | unchanged (incl. `stream_complete`, §4.5) |
| burst_len | 5 | 5 | unchanged |
| length | 10 | 10 | unchanged; payload bytes, max block ≈201 B < 1023 |
| **header total** | **72 (9 B)** | **88 (11 B)** | **+16 bits/frame** |
| CRC | 16 | 16 | scope unchanged: CRC-16/CCITT over header+payload |

**`data_offset` (16 bits).** Byte offset, mod 2¹⁶, of this DATA frame's *first* payload byte
within the (compressed) stream. Payload length gives the range end. Replaces v4 `seq`.

**`ack_offset` (16 bits).** Cumulative byte offset the receiver has contiguously delivered
(the next byte it expects), mod 2¹⁶. Replaces v4 `ack_seq`.

**Why 16 bits, and the wrap-safety argument (identical to today's mod-256, scaled).** The
in-flight byte span can never reach half the offset space. Worst case: `adaptive_burst_cap`
(64) × largest payload (201 B at k=1701) ≈ **12 864 B**, plus the SACK window (8 × 201 ≈
1 608 B) ≈ **14.5 kB < 32 768** (the 2¹⁶ half-space) — a ~2.25× margin. v5 asserts this at the
one place the span is known (mirroring `_build_burst`'s existing `< 128` assert). **Cost of
16 vs 8:** the offset field is +8 bits over the frame index it replaces on each of two fields
= **+16 bits/frame** total.

> **Open question O1 (owner) — offset width.** 16-bit mod is wrap-safe *today* but couples
> to `adaptive_burst_cap`: at cap ≈140 the half-space is breached and the assert bricks the
> session. A 24-bit absolute offset (transfer ≤ 16 MB) removes the concern forever at
> **+8 bits/frame more** (24 bits over the 24 in-flight); a 32-bit field matches TCP exactly.
> Recommendation: 16-bit mod with the span assert (cheapest, matches the existing idiom),
> revisit if the cap grows. Owner picks the width; it is a one-line change to the field but a
> permanent wire commitment.

### 4.3 Byte-offset vs the current sequence field — the bit accounting

The current `seq`/`ack_seq` are **8 bits each = 16 bits**. v5's `data_offset`/`ack_offset` are
**16 bits each = 32 bits**. Net **+16 bits/frame** (2 bytes), header 72→88.

### 4.4 Selective repeat over byte ranges — replacing the frame-index SACK

v4's SACK is an 8-bit bitmap riding the `seq` field on ACKs *for free* (an ACK has no frame
index to carry): bit *j* = "I hold frame `_rx_expected + 1 + j`". v5 preserves the exact
mechanism and its measured gain by re-expressing the bitmap with an **explicit byte stride**:

- On an ACK (no payload), the 16-bit `data_offset` field is free — as `seq` was in v4. It
  carries an **8-bit bitmap** where bit *j* = "I hold the frame beginning at
  `ack_offset + (j+1)·F`", with **F = the payload size of the burst's rung**, derivable by
  *both* ends from `rate_idx` via the ladder's `k_of_rate` (the same table the receiver
  already consults). The remaining 8 bits of the field are reserved.
- Within one burst the frame size is uniform (`built_k` is one value per burst), so the
  stride F is unambiguous and the semantics are byte-identical to v4's "1 frame" stride. The
  measured 1.29–1.74× selective-repeat gain (`prd_turn_protocol.md` §5c) **carries over
  unchanged** — v5 does not re-litigate §5c, it re-expresses its unit.
- **Cost: zero extra wire bits** (rides the free offset field), exactly as v4.

> **Open question O2 (owner) — SACK encoding.** Two candidates:
> (a) **stride-bitmap** (recommended): preserves §5c's measured gain at zero cost, but
> couples SACK to `rate_idx→k` and under-reports across a *mixed-size* gap (two bursts of
> different F straddling one hole) — the same case v4 already drops the ooo buffer on, so
> **neutral vs v4**. (b) **explicit byte-range block(s)** (TCP RFC 2018 shape): one or two
> (gap, run-length) pairs in the free field, fully general, no ladder coupling, but costlier
> per range and it must be *measured* to match the bitmap's 1.5–1.7× before it is adopted.
> Recommendation: ship (a); hold (b) as the answer if the mixed-size case proves to bind.

### 4.5 Reassembly, `received_data`, and the partial final block

- **`_rx_buf`** becomes a contiguous byte frontier (a `bytearray` filled `[0 : ack_offset)`).
  `_rx_ooo` becomes a set of held **(offset, bytes)** ranges past the hole, keyed by offset.
- **`_within_sack_window(seq)`** → `_within_sack_window(offset)`: is this offset inside the
  byte window `(ack_offset, ack_offset + SACK_WIDTH·F]` reportable by the bitmap?
- **`_drain_ooo`** merges ranges that the just-filled hole made contiguous, advancing
  `ack_offset` byte-wise instead of frame-wise.
- **`received_data()`** joins `[0 : contiguous_frontier)` (decompressing if the stream flag is
  set) — structurally the same, indexed by byte not by chunk list.
- **Partial final block per rung.** The last frame of a transfer carries fewer bytes than F;
  `length` already states the exact payload, and the offset+length range is exact, so a short
  final block needs no special case — it is just a range shorter than F. The SACK stride only
  ever addresses *whole* F-strides past the frontier, so a short final block is never a SACK
  slot; it is delivered cumulatively. No change to the partial-block handling beyond
  offset arithmetic.
- **`stream_complete` (F1) stays.** It still marks the frame carrying the stream's *final*
  byte; the honest COMPLETE verdict (`delivery_complete`) still requires that frame delivered
  *in order*. Under byte offsets the completion is even cleaner (frontier == total length),
  but the marker is kept because the receiver does not know the total a priori. **Neutral.**
- **CRC scope: unchanged** — CRC-16/CCITT-FALSE over header+payload, packed MSB-first into the
  k-bit block, zero-padded. No change to the integrity story.

### 4.6 `TurnSession` changes

- **`rechunk` / `_pending_k` / `_apply_pending_rechunk` / `_ack_synced` / `_ack_frontier_abs`
  / `_stall_turns` / `recut_stall_turns` / the quiet-probe branch of `_build_burst`:**
  **deleted or collapsed.** These exist only to make index renumbering across a re-cut safe.
  Byte offsets do not renumber, so there is no epoch, no `_epoch_start_idx/_epoch_start_byte`,
  no wholesale `_data_cache.clear()` on rate change, no `_sack_held.clear()` on re-cut, no
  currency gate, no F2 corruption class. What *remains* is a thin "current F" update: the
  station still tells the session the rung it will key next, and the session sizes the next
  burst's frames to that rung's F — but no queue is re-cut, because there is no pre-cut queue.
  **This is the single largest simplification v5 buys.** (See §6.3 — the deletion must be
  *proven* safe by the fuzz corpus, not assumed.)
- **`_build_burst`:** the tx state is the stream plus a `next_unsent_offset` pointer and a set
  of in-flight ranges. Each frame slices `stream[next_unsent : next_unsent + F]`, F = the
  current rung's payload capacity. SACK-suppressed ranges are skipped (kept, not retired).
  The last frame carries `end_of_turn`; the frame at the stream's final byte carries
  `stream_complete`. M8 verbatim replay keys the cache by **(offset, F)** — a same-rung
  retransmit of the same byte range is bit-identical (see §5, Chase).
- **`_consume_ack`:** advance `next_unsent`/frontier to `ack_offset` (cumulative, byte-wise);
  rebuild the suppression set from this ack's stride-bitmap over still-in-flight ranges. The
  stale/backward-ack guard becomes a byte-span bound (`≤ max_sent_offset − frontier`) instead
  of the chunk-index bound — simpler, same intent.
- **`_on_frames`:** the DATA-absorb loop stores by offset; the "rate change re-cuts, drop the
  ooo buffer" branch is **removed** (a rate change no longer invalidates held ranges — their
  byte boundaries are invariant). The unknown-`rate_idx` guard stays (a peer on a rung this
  build cannot price cannot supply F for the SACK stride — treat as F-unknown, hold-but-don't-
  advertise, exactly as today's `k_of_rate` IndexError guard).
- **`built_k` / `AdaptiveLink.transmit`:** the `built_k` companion **stays** — a burst is
  still cut to *one* rung's F and `tx_rung` can still move across a block boundary between
  build and key, so the encode rung must still match the F the burst was cut at, or `to_bits`
  mis-sizes. But the *corruption* `built_k` currently also guards (a 972-cut chunk stranded at
  rung 0) is gone, because there is no stranded chunk — only a byte range re-sliced next turn.

---

## 5. Cost, and what it forecloses

**Non-interop (named).** v4 and v5 stations **cannot interoperate** — v5 is a wire break. A
v4 parser reports `VersionMismatch(seen=5)` (attributable), a v5 parser reports
`VersionMismatch(seen=4)`; neither decodes the other's DATA. The whole field must move to v5
in lockstep, same as the v3→v4 break. Mitigation: land behind the version byte and a CONNECT
capability bit so a mixed pair *detects* the mismatch cleanly instead of silently failing.

**Per-frame overhead (+16 bits), swept across the rungs.** The offset fields cost +2 bytes on
every frame. As a share of each rung's block:

| rung `k` | +16 bits as % of block | payload lost (v4→v5 max payload) |
|---|---|---|
| 1701 (future top) | 0.94% | 201 → 199 B |
| 1620 | 0.99% | 191 → 189 B |
| 1458 (rung 0) | 1.10% | 171 → 169 B |
| 972 (anchor/BPSK) | **1.65%** | 110 → 108 B |
| **96 (robust crawl)** | **16.67%** | 1 → **−1 B (DOES NOT FIT)** |

The overhead is a *larger* share of the narrow BPSK/anchor frame (1.65%) than of the wide
rung-0 frame (1.10%) — the sweep the brief asked for. It is negligible on the coherent family
and **fatal on the robust family**: see the pre-mortem (§7 P1). This is the dominant cost and
the dominant risk.

**Test migration.** Every ack/SACK/re-cut test moves:
- `arq/tests/test_turn.py` — the `_consume_ack`, `_within_sack_window`, `_drain_ooo`, SACK
  no-renege, and *all* `rechunk`/`_pending_k`/quiet-probe tests. The F2 stale-ack corruption
  tests (`test_f2_stale_ack_recut_delivers_clean_*`) likely **retire** — the corruption class
  they guard no longer exists — but that retirement must be justified by proving the class
  structurally impossible (§6.3), not by deleting the test.
- `arq/tests/test_turn_fuzz.py` — the four invariants must hold against range-based
  reassembly; a new `rate_change_midstream` scenario is required (see §6.3).
- `scripts/tests/reachability.py` — new rows for the v5 offset/range capabilities (§8).

**Chase / Memory-ARQ interaction (stated with the reason).** The recorded Chase blocker
(`CLAUDE.md`; `prd_turn_protocol.md` M4) is that a Memory-ARQ repeat must be the *same
codeword* while a piggybacked ack must be *current* — a retransmission carries live
`snr_q`/`ack_offset` so it differs from the original. **v5 does not change this tension** — it
is orthogonal to how the payload is indexed. So on the *core* blocker v5 is **neutral**. It is
**mildly positive** on one axis: v4 flushes the M8 cache *wholesale on every re-cut*
(`_data_cache.clear()`), so a rate change destroys all combinable history; v5 has no re-cut,
so a same-rung retransmit of the same byte range stays bit-identical and cache-resident across
a rate change of *other* ranges. Net: **neutral on the blocker, small positive on cache
survival.** Do not claim Chase as a v5 benefit.

**What it makes harder.**
- The SACK stride F couples selective repeat to the ladder's `k_of_rate` table (a peer on an
  unprice­able future rung cannot compute F — handled by the existing guard, but it is a new
  coupling).
- The offset wrap-safety couples to `adaptive_burst_cap` (O1).
- Debuggability: a frame's identity is now a byte offset, not a small frame index — logs and
  traces read less legibly (mitigation: log both offset and offset/F).

---

## 6. The measurement that would prove it wrong

Each with its harness; every number carries its operating point (measurement discipline).

**6.1 The 20 kB run's wire rate at +22 and +10 dB@4k.** Harness: `scripts/run_station_sim.py`
(the acceptance run) plus the 20 kB runbook trace. **Before (v4, sim):** 1037 bps @+22,
1305 bps @+10 — the anomaly is @+22 < @+10. **After (v5) target:** @+22 dB **exceeds** @+10 dB
(the cold-start anchor burst is gone because the first burst is cut at, and flown at, rung 0's
k=1458 with no 972↔1458 straddle). Record *both* points before and after; the pass condition
is the ordering restored and no new failed bursts.

**6.2 A mid-transfer rung transition's delivered goodput.** Harness:
`radio/tests/test_station_transition.py` (the downshift-off-rung-0 scenario) instrumented for
delivered goodput across the transition. **Before (v4):** the transition pays a re-cut (unsent
chunks invalidated) and, on the stuck-transition path, runs the quiet-probe escape. **After
(v5) target:** the transition delivers continuously — no re-cut stall, no anchor-rescue burst,
goodput does not dip at the boundary. Sweep the transition across the 972↔1458 boundary *and*
a future 1458↔1701 boundary.

**6.3 The fuzz corpus silent-loss invariant on range-based reassembly.** Harness:
`arq/tests/test_turn_fuzz.py`, the four invariants (1: no silent loss — both-DONE ⇒ receiver
bytes == sender bytes; 2: no deadlock; 3: k-coherence — every DATA fits `built_k`; 4: teardown
converges), plus a **new `rate_change_midstream` scenario** that forces block-size transitions
under loss/delay/reorder. **Pass condition:** invariant 1 (silent loss) stays **zero** across
the corpus — this is the load-bearing property, and it is what *proves* the F2 machinery can
be deleted rather than assuming it. If the range-merge `_drain_ooo` or the stride-SACK ever
drops a held range, this trips.

---

## 7. Adversarial pre-mortem — name the measurement that would kill it

Per CLAUDE.md: name the measurement that would prove it wrong; if none can be named it is a
hypothesis, and hypotheses do not merge. Ranked by likelihood of killing v5.

**P1 (most likely killer) — the v5 header does not fit the robust k=96 block.** Arithmetic,
not a sweep: v5 header (88 b) + CRC (16 b) = **104 b > 96 b**. A v5 DATA frame **cannot be
carried on the robust crawl rungs (16/17/18)** at all — v4's 72+16=88 ≤ 96 left exactly 1
byte; v5 overruns by 8 bits. This is the measurement that most likely kills the "one uniform
v5 frame" design. **Candidate resolutions, for the owner:** (a) a **compact v5 sub-header** on
the robust family — a crawl transfer is a handful of bytes, so an 8-bit offset suffices there,
gated by a flags bit or by the family; (b) the robust family keeps **v4-style narrow
indexing** (the format forks by family); (c) exclude the robust family from byte-ARQ entirely
(it does not straddle the coherent block boundary mid-transfer, so it gains little). Any of
these forks the wire format by family, which erodes the "single uniform format" simplicity and
needs its own version/flag gating and its own k=96 fit test. **This is the flag the owner must
resolve before M-v5.0.**

**P2 — SACK degradation across mixed-size gaps.** If the stride-bitmap under-reports when a
hole straddles two bursts of different F (a real case once transitions are common), the
selective-repeat gain §5c banked (1.29–1.74×) could regress toward cumulative-only on exactly
the marginal paths where it was the difference between delivering and not. Measurement:
`scripts/run_burst_sizing.py`'s selective-vs-cumulative comparison, re-run with mid-burst rate
changes, at +16 dB/2.0 Hz and +14 dB/1.0 Hz (the §5c rows where the gain was largest). If v5
selective < 1.2× cumulative there, the stride-bitmap is inadequate and O2's byte-range SACK is
required.

**P3 — wrap ambiguity under a large burst cap.** If a future config raises
`adaptive_burst_cap` past ~140, the 16-bit offset half-space is breached and the span assert
bricks the session mid-transfer. Measurement: the in-flight-span assert under the maximum
configured burst × maximum block. Cheap to run; the fix is O1 (widen the field).

**P4 — the F2 deletion is not actually safe.** The claim that byte offsets make the stale-ack
corruption class structurally impossible is a *hypothesis* until §6.3's `rate_change_midstream`
fuzz scenario passes with zero silent-loss over a real corpus (≥ the seed budget the current
F2 tests use). If it trips, the renumbering machinery cannot be deleted and much of v5's
simplification claim evaporates — so this scenario is a **merge gate**, not a nice-to-have.

---

## 8. Milestones — build order, reachability green at each step, gated behind the version byte

The invariant across all milestones: **the station keeps emitting v4 until the final flip**,
so a half-built v5 never flies. Reachability (`scripts/tests/reachability.py`) stays green at
every step — new v5 capabilities enter as `known_dead` (strict xfail) rows that flip to
`required`-green only when the deployable reaches them.

**Gate (before M-v5.0).** This PRD is the Research+Solution+Review artefact. The owner records
an explicit go/no-go here or in `STATUS.md`, **and resolves P1 (§7)** — the robust-block fit
decides whether v5 is one format or a family fork, which changes the whole build. No code
before that tick.

**M-v5.0 — the v5 Frame, behind version=5, nothing flies it.** `arq/frame.py`: v5 header with
`data_offset`/`ack_offset` (16 b each, O1's width as the owner set it), the stride-SACK
descriptor, `to_bits`/`from_bits`, the `& mask`→ValueError guards ported to the wider fields,
the reserved-version guard, and the k=96-fit resolution from P1. Exhaustive frame unit tests:
bit-exact round-trip at every ladder k, offset wrap at the 2¹⁶ boundary, and a v4 parser
returning `VersionMismatch(seen=5, crc_ok=None)`. Reachability: add `known_dead` rows for the
v5 offset/range fields. **Nothing on the station path emits v5.**

**M-v5.1 — byte-position `TurnSession`, off the default path.** Range-based `_build_burst` /
`_rx_ooo` / reassembly / `_consume_ack` / stride-SACK; delete (or gate out) the
`rechunk`/`_pending_k`/`_ack_synced`/quiet-probe machinery; migrate the ack/SACK tests. Run
§6.3's fuzz corpus incl. the new `rate_change_midstream` scenario — **invariant 1 must be
zero** (this is the P4 merge gate that licenses the deletion). Still not the default emit;
v5 lives behind a capability bit / constructor flag.

**M-v5.2 — robust-family resolution proven at k=96.** Land P1's chosen fork (compact offsets,
family-narrow indexing, or exclusion), with a k=96 fit test and a robust-establish sim leg.

**M-v5.3 — flip the station to v5, sim gate, cold-start re-measurement.** `station_v0_03`
emits v5 (version + CAP bit; both ends must be v5). Green the sim gate
(`scripts/run_station_sim.py`: 5/5 SNR points bit-exact, clean close). Record §6.1's 20 kB
before/after at +22 and +10 and §6.2's transition goodput. Reachability rows for the v5 fields
flip `required`-green (called on the deployed path). This is the only milestone that changes
what flies.

**M-v5.4 — on-air confirmation.** Needs the radios; deferred, same as every prior wire break's
final leg (`prd_turn_protocol.md` M6). A green sim gate is necessary, not sufficient.

---

## 9. Open questions for the owner (flagged, not resolved)

- **P1 / O-robust:** how does the robust k=96 family carry v5 (compact offsets, family fork,
  or exclusion)? **Blocks M-v5.0.**
- **O1:** offset field width — 16-bit mod (cheapest, couples to `adaptive_burst_cap`) vs
  24/32-bit absolute (safe forever, +8/+16 bits/frame). Permanent wire commitment.
- **O2:** SACK encoding — stride-bitmap (preserves §5c gain, zero cost, ladder-coupled) vs
  explicit byte-range blocks (general, costlier, must be measured to match).
- **Is `rechunk` deleted or kept as a thin "set current F" call?** (The `built_k` companion in
  `AdaptiveLink.transmit` stays regardless; the *corruption* it also guards is gone.)
- **May the F2 corruption tests + quiet-probe machinery be deleted?** Only if §6.3's
  `rate_change_midstream` fuzz proves the class structurally impossible — decide the evidence
  bar (seed budget) with the owner.
- **Compression stays stream-level** (offsets are over the compressed blob); confirm a
  mid-stream rung change is intended to leave compression untouched (it does, by construction).
- **Does v5 supersede `prd_turn_protocol.md` §5c / Decision 2's block-size premise?** The
  survey's "the PHY has only one block size" line is stale; v5 should stamp a "Superseded"
  banner there rather than accrete (documentation convention: newest fact wins).
