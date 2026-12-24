# Fractor architecture — as built (2026-10-06; §5, §6 and the wire versions re-checked 2026-12-08, release readiness 2026-12-14, §6 2026-12-24)

The system **as it exists on `main`**, layer by layer: what is built, the proven baseline each
part copies, the file that implements it, what is missing, and — at the end — what stands between
the current tree and a first release. Everything here was checked against the code on
2026-10-06, not carried forward from the previous edition (2026-09-26), which had fallen ten days
and a dozen shipped changes behind.

Where the other documents fit: the **wire format** (frame layout, types, handshake, timing rules)
is specified once, in [`PROTOCOL.md`](PROTOCOL.md);
[`design.md`](design.md) is the pre-build rationale (the physics, the anti-OFDM bet);
headline numbers live in [`RESULTS.md`](RESULTS.md); per-rung readiness is generated into
[`reference/ladder_scorecard.md`](reference/ladder_scorecard.md); workstream state lives in
`CLAUDE.md` (goal and workstreams) and [`BACKLOG.md`](BACKLOG.md). Update this file in place, in the same commit as the change.

## The bet, in one paragraph

A **single wideband carrier through an adaptive equalizer** resolves and constructively
recombines multipath echoes instead of losing power to nulls between OFDM subcarriers
([`design.md`](design.md) §4.1). Concretely: 2000 baud on a 1500 Hz audio carrier, soft turbo
equalization (iterative MMSE soft-IC equalizer ↔ LDPC decoder), an adaptive ladder selected on
expected goodput, under it a non-coherent M-ary FSK family for the paths where coherent tracking
dies, and over it a burst-mode half-duplex turn protocol. The waveform is clean-sheet; the link
layer deliberately copies the incumbents (PACTOR, VARA, ARDOP, STANAG 5066, Mercury), and where it
still differs without evidence, it is being brought in line
([`reference/link_layer_divergence_audit_2026-10-06.md`](reference/link_layer_divergence_audit_2026-10-06.md),
owner direction 2026-10-06).

## Where the project stands, in five lines

* **Waveform: proven one-way over the ionosphere.** 13 of the 15 rungs have decoded bit-exact on real HF paths, to
  9213 km (`real-HF`, 2026-11-07, [record](bench_results/sky_tests_2026-11-07_20m.md)); RRL per rung in
  `ladder_scorecard.md`. Daytime delay spread, not Doppler, walls rungs 0–3 on 40 m.
* **Emission: legal at the default on both bench rigs** since drive calibration went default-on (2026-10-22,
  `RF-bench`, [record](bench_results/ftx1f_10w_ramp_2026-10-22.md)); above 35 W unmeasured.
* **Link: proven two-way on the bench only.** Two stations on two computers deliver 8–200 kB bit-exact with the end-to-end
  CRC verified, both directions (`RF-bench`, 2026-09-30 to 2026-10-23, frame v5; frame v9 since 2026-11-28, bit-exact on
  every bench session since). **No two-way session has crossed a real ionospheric path** (G3, A3).
* **The top of the ladder is reachable by default since 2026-11-15** (the T/2 receiver's Doppler feed, `RF-bench`
  2026-11-21); since 2026-12-08 (D2) a receiver also commands on its own reading (rung 0 at 46 s, not 77, `stack-sim`).
* **Efficiency: short of the bar.** No rung reaches G1's ≥30% of Shannon on fading. Under one
  criterion (FER ≤ 0.10, each rung on its own regime; re-scored 2026-10-11) the coherent rungs sit
  at 16–27%, the robust at 5–14% (`RESULTS.md` "G1"; the path is BACKLOG N4).
* **Pi: the Pi 5 decodes every rung inside real time** (CM5, worst 0.55x, and holds a stack-sim session as the responder,
  2026-12-07, `stack-sim`; WS-R in CLAUDE.md); the Pi 4 is deferred (G4).

## The stack, top to bottom

Each layer with its code and whether it was **designed** (a whole-layer design before it was built), **redesigned**
(grown by point fixes, then designed as a layer) or **grown** (never designed as a layer; its design is a BACKLOG item, every one approved 2026-11-25 and not yet built).
Audit 2026-11-25 (owner: "every layer should be designed"); `scripts/tests/test_doc_structure.py` holds every row to
naming its design document or its BACKLOG item.

| layer | code | design | design document |
|---|---|---|---|
| operator UI and installer | `scripts/gui/`, merged to `main` 2026-12-06 (`6292ab34`) | designed | [PRD](reference/prd_alpha_operator_ui_and_installer.md) |
| host interface (TNC, Pat) | `scripts/stations/fractor_tnc.py`, `radio/tnc.py` | designed | [PRD](reference/prd_host_interface_2026-10-13.md) |
| station and operations | `scripts/stations/station_v0_03.py` | grown | BACKLOG 4d, design approved ([PRD](reference/prd_station_ops_2026-11-25.md)) (the safety parts designed: [PTT guard](reference/prd_ptt_guard_2026-10-18.md), [drive calibration](reference/prd_drive_calibration_2026-10-18.md)) |
| radio and hardware | `radio/` | designed | [PRD](reference/prd_hamlib_rig.md) |
| real-time budget | the receive path's CPU bounds | grown | BACKLOG 4c, design approved ([PRD](reference/prd_realtime_budget_2026-11-25.md)) |
| receive loop | `arq/streaming_rx.StreamingReceiver` | redesigned | [PRD](reference/prd_frame_driven_receiver_2026-11-22.md) |
| connection setup | CONNECT tiers, the opening, establishment | designed | [PRD](reference/prd_connection_setup_2026-11-25.md), [short CONNECT](reference/prd_compact_connect_2026-11-29.md); flown 2026-11-29 ([record](bench_results/connect_4b_short_2026-11-29.md)) |
| session state machine | `arq/turn.TurnSession` | designed | [PRD](reference/prd_turn_protocol.md) |
| turn timing | `arq/turn.py` (the turn layer, since v8) | redesigned | [PRD](reference/prd_turn_layer_2026-11-09.md) |
| rate control | `arq/rate_control.py`, `arq/link.py`, `arq/turn.py` | grown | BACKLOG 4a, design approved ([PRD](reference/prd_rate_control_2026-11-25.md)) |
| ARQ unit and acknowledgement | `arq/link.py`, `arq/turn.py` | redesigned | [PRD](reference/prd_data_unit_2026-10-11.md) |
| wire format | `arq/frame.py` (v9, version nibble 10) | redesigned | [`PROTOCOL.md`](PROTOCOL.md) |
| the ladder | `arq/phy.py`, `arq/rate_control.py` | redesigned | [PRD](reference/prd_engineered_ladder_2026-10-09.md) |
| waveform | `modem/` (`otalink`, `split_baud`, `passband`) | designed | [`design.md`](design.md) §3–4 |
| FEC | `fec/` | designed | [`design.md`](design.md) §4 |
| test harnesses | `channel_sim/`, `arq/protosim.py`, `scripts/stacksim/` | grown | BACKLOG 4e, design approved ([PRD](reference/prd_harnesses_2026-11-25.md)) |

Dependencies are one-directional: `channel_sim` → `fec`/`modem` → `arq`/`radio`. `arq/phy.py`
lives in `arq/` because it reads the ladder. The deployable's runtime loops, log format and
operating envelope have their own doc, [`reference/station_v0_03.md`](reference/station_v0_03.md),
asserted against the code by `radio/tests/test_station_v0_03_doc.py`.

## The ladder

`arq/rate_control.DEFAULT_LADDER` has 16 entries, all selectable since the v5 renumbering ([map](reference/v5_rung_map.md)) (rung 14 joined 2026-10-14, rung 15 2026-10-18: flown only by a calibrated sender whose own rung-15 drive costs at most 1 dB, CONNECT bit 6, on by default since A13; a band with no calibration is limp mode, without rungs 0 and 15, CONNECT bit 3).
`rate_idx` is a 5-bit wire field indexing the tuple, so its order is protocol: new rungs are appended;
the one reordering, v5's, is pinned by `test_ladder_order_is_pinned_because_rate_idx_travels_on_the_wire`.
Per-rung rate, floor, bandwidth, Shannon gap, chain-sim result, on-air record and readiness level
(RRL 1–9) are in the generated [scorecard](reference/ladder_scorecard.md).

| rungs | family | info rate | floor dB@4k (`sim`) | frame | state |
|---|---|---|---|---|---|
| 0 (v4 0–4) | coherent, 16-QAM → QPSK, Doppler-gated (≤ 0.15 Hz), lean pilots; rung 1 (8-PSK) deleted 2026-12-10 ([PRD](reference/prd_retire_rung1_2026-12-10.md)), index 1 reserved; rungs v4-1 and v4-2 retired from selection 2026-10-09/11 (never picked), rung v4-4 2026-10-10 (replaced by rung 11) | 4629 → 1653 bps | measured: rung 0 +17.9, v4 rung 1 +9.3 (`good`) | 0.4–0.7 s, bursts to 64 frames | 0: RRL 5; rung v4-4 RRL 7 on air (19 frames, 5 receivers, 10 sessions; 2026-10-12 re-score) |
| 2–3 (v4 5–8) | coherent, 16-QAM → BPSK, dense pilots, no Doppler gate; rungs v4-5 and v4-7 retired from selection 2026-10-11/12 (replaced by rungs 12 and 13) | 2298 → 669 bps | measured: 2 +8.5, v4 7 +4.7, 3 +1.0 (`moderate`) | 0.6–1.6 s, bursts to 64 | 2: RRL 5; v4 7, 3: RRL 7 on air (114 / 75 frames, to 3244 km; 2026-10-12 re-score) |
| v4 9–15 | deleted at v5: the non-coherent floor family, code deleted 2026-10-11 (never selectable, never decoded on air) | — | — | — | no v5 index |
| 4–6 | robust split-baud crawl, k = 96; rung 5 re-pointed onto the 1/T comb 2026-10-11 (16-FSK R1, was BFSK R3) | 15.4 / 10.3 / 3.3 bps | measured −11.9 / −18.1 / −22.7 | 8.6 / 17.7 / 45.8 s | 4, 6: RRL 7 on air (to 9212 km); 5: RRL 4 for the new waveform |
| 7–9 | robust split-baud mid, M-ary FSK payload, k = 972 | 56.5 / 198.4 / 99.2 bps | measured −11.2 / −3.3 / −7.2 | 25.6 / 13.3 / 18.2 s | RRL 7 on air (95 / 20 / 21 frames; 7 to 8350 km) |
| 14 | robust deep data rung (2026-10-14): rung 7's 32-FSK at half baud, k = 972 | 28.3 bps | measured −14.4 | 42.8 s | sim only; owns −16…−12 dB, where rung 4 had its window (`rung26_deep_data_2026-10-14.md`) |
| 10 | coherent BPSK, rung 3's waveform with a 5G NR BG2 r1/4 code, k = 972; chain-priced, not the anchor | 344.2 bps | −3 (`good`: −1) | 2.95 s, 5 per burst | RRL 7 on air (88 frames on the 2026-10-12 re-score) |
| 11 | coherent QPSK, rung v4-4 with a 4× QC-LDPC codeword (n = 7776, k = 3888), Doppler-gated; chain-priced; replaces rung v4-4 in selection (N4, 2026-10-10) | 1746.6 bps | measured +5.2 `good` / +3.5 `moderate` | 2.48 s, ≤ 6 per burst | RRL 4 (`passband-sim`) |
| 12 | coherent 16-QAM, rung v4-5 with a 4× code (k = 3888), no Doppler gate; chain-priced; replaces rung v4-5 in selection (N4, 2026-10-11) | 2677.7 bps | measured +9.7 `moderate` / +12.7 `good` | 1.45 s | RRL 4 (`passband-sim`) |
| 13 | coherent QPSK, rung v4-7 with a 4× code (k = 3888), no Doppler gate; chain-priced; replaces rung v4-7 in selection (N4, 2026-10-12) | 1376.8 bps | measured +3.4 `moderate` | 2.95 s | RRL 4 (`passband-sim`) |
| 15 | coherent 64-QAM, rung 0's frame with a 4× QC-LDPC r2/3 (k = 5184), Doppler-gated; chain-priced, 1 dB step-up margin, flown by a calibrated sender at its own linear drive (CONNECT bit 6; default since A13, `--no-top-rung` the opt-out) | 6750 bps | measured +23.75 `good` | 0.90 s | RRL 4 (`passband-sim`); transmit half decoded off two rigs (`RF-bench`) |

Two facts every layer above depends on:

* **The ladder spans two sample rates and three block sizes.** Coherent rungs run at 48 kHz, robust rungs at 4 kHz;
  blocks are k = 1458 (rung 0), 972, and 96 (rungs 4–6). This is why `TurnSession.rechunk` and the H6 refit exist,
  and why control routing respects the block family. Frame v7 (2026-11-09) names data by byte offset, so a re-cut is
  safe in flight ([PRD §6](reference/prd_data_unit_2026-10-11.md)).
* **The deployed station flies all fifteen selectable rungs by default** (owner gate 2026-10-06;
  `--no-allow-cross-fs` keeps the 48 kHz rungs 0–3 and 10), and opens on the deep crawl rung when a coherent CONNECT
  keeps failing (`--robust-establish`, also default on; both ends must advertise it). The robust
  rungs are proven on air through the sounding harness and in one cross-rate bench session; a
  negotiated robust session over a real path is still unflown.

## 1. Physics — the waveform (`modem/`, `fec/`)

**Coherent rungs 0–3 and 10** (`modem/otalink.py`, `modem/turbo_qam*.py`). Copies the PACTOR-4 /
STANAG 4539 / MIL-STD-188-110C family: serial tone, pilot-aided MMSE turbo equalization, LDPC.
The receiver as shipped:

* Schmidl–Cox acquisition with a **peak-relative coarse energy gate** (owner gate 2026-09-28,
  `acq_gate_validation_2026-09-28.md`), two-stage fine CFO, per-frame timing re-tracking.
* **opt3** front end (owner gate 11, landed 2026-10-05): frame timing from every known symbol, and
  list decoding over channel-estimate leads with the lead-list reorder, so empty slots cost
  nothing extra (`gate11_landing_2026-10-05.md`). Since 2026-10-08 the CFO-wrap scan also ranks
  its aliases on every known symbol: a fade over the PN preamble had been picking a wrong ±125 Hz
  alias on 5–12% of `moderate` frames (`p_mid_cfo_wrap_2026-10-08.md`). The adaptive channel-estimate alignment
  (2026-09-27) fixed the two-symbol timing defect behind the old "fading error floor".
* **Long-delay decision-directed fit** (owner gate 2026-10-10; rungs 1–3, 11–13; rung 10 dropped it 2026-10-17, R-eq-22 — since 2026-10-11 rung v4-5 with a ±20 equalizer window, rung v4-2 with 12 turbo passes and a 128-symbol DD window): after the
  6-tap trained first pass, each turbo pass re-estimates lags −10…11 from soft decisions and zeroes
  taps below 0.3, so a second path up to ~6 ms either side of the timing anchor is equalized
  (`req_long_delay_2026-10-10.md`). Since 2026-10-13 rungs 1/2/3/10/11/12/13 fit lags −12…13 and rungs
  2/3/10/13 equalize over a half-window of 14, which clears an equal two-path 6 ms apart (FER ≤ 0.02, rung 1
  0.06–0.13; `req_6ms_2026-10-12.md`). Rung 0 keeps a long-delay floor: it is structural (its r3/4 code
  fails even with a genie channel).
* T/2 fractionally-spaced equalization by default at the station; 6 equalizer taps (the 2026-09-27
  gate put the station back from 12, which lost 12/0 on real coherent captures). `--taps 12` is
  the opt-in for the FTX-1F receive case.
* Through the station chain every coherent rung now reaches FER ≤ 0.10 (`passband-sim`,
  `arq/fer_surface_chain.py`, regenerated with opt3 on 2026-10-05). The receiver leaves only
  0.8 / 1.2 / 1.9 dB to a full genie on rungs 3 / v4-4 / 0
  (`genie_ladder_shipped_rx_2026-10-04.md`).

**Robust rungs 4–9** (`modem/split_baud.py`). A low-baud acquisition preamble and a faster
payload, so depth and airtime are decoupled; no channel estimate, which is why they hold where
coherent tracking dies. Copies FT8/FST4/WSPR's non-coherent M-FSK with long symbols. As shipped:

* M-ary payloads (P8: m = 32 on rung 7), K = 9 r1/3 convolutional.
* Rung 6 re-pointed at P9's m = 8 geometry: 3.27 bps at −22.5 dB@4k, bench-confirmed 6/6 at
  −22.8 dB (owner gate 2026-10-02). It pays 3.5 dB on `flutter`, priced per channel by the
  selector.
* Per-rung preamble length (owner gate 9): rung 4 at L48 (8.56 s on the 96-bit frame of the day, −41%; 29.68 s since v8's 448-bit DATA block), rung 6 at L384,
  others L192. Rungs 7/8/9 at shorter preambles are staged for a sky A/B.
* CRC-gated payload re-timing (2026-10-01, a defect fix): real SSB radios deliver the payload
  1.5–3.5 ms early against the low-baud preamble, which had blocked rung 8 entirely.
* CRC-gated decision-directed coherent retry, **default on since 2026-10-13** (`--no-robust-dd-retry` disables): the
  channel fitted across the tone comb from a failed decision, rungs 4/7/8/9. Floors 0.8–2.8 dB
  deeper on every crawl channel but `flutter` (`sim`), +17% corpus frames (`dd_retry_2026-10-12.md`); the declared floors are
  unchanged (re-declaring them cost 6.5% at `good` −10 dB, `dd_candidate_protosim_2026-10-13.md`).
* Known-bit decoding of the header, `crawl` tier, default on (owner gate 15; `--known-bits`): +9/−0 real
  rung-4 frames on the corpus (`known_bits_real_captures_2026-09-28.md`).

**Emission.** −26 dB width 2648 Hz from geometry, 2520–2550 Hz measured through the IC-7300's PA
at 5–100 W (`a1_emission_through_pa_2026-09-27.md`). Robust rungs 619–1634 Hz.

**Gaps.**
* **G1**: no rung reaches ≥30% of Shannon on fading (`RESULTS.md` "G1": coherent 16–27%, robust
  5–14% at FER ≤ 0.10, each on its own regime, 2026-10-11). The coherent rungs lose 6–9 dB to the fade; the robust rungs
  are bound by their non-coherent waveform. Costed plan: `reference/prd_g1_path_2026-10-07.md`.
* **The mid-ladder cliff** is closed in simulation by rung 10 (344 bps from −3 dB@4k on `moderate`,
  2026-10-08), decoded on real HF since (15 frames, 3 receivers, RRL 7; `RESULTS.md`). Near the rung 3 / 10 crossover on `good` the
  selector's turn price over-picks rung 10 (0.81–0.95×, n.s.; BACKLOG C-burst).
* **Block size is the depth lever** (P9): the 64 s cap binds after one clock halving at 972 bits.
  A short-block deep rung is design work, not built.
* **Not built:** 32-QAM. Rung 15's receive half through a rig is unmeasured (BACKLOG T-qam-6; [landing](bench_results/top_rung_landing_2026-10-18.md)).
* **The selector prices every coherent rung on its station-chain row** (`DEFAULT_SELECTOR_SURFACE =
  "chain"`, programme B, 2026-10-11), measured on the bare symbol-spaced receiver. The station flies the
  T/2 receiver, whose crossings differ by −1.1…+0.9 dB ([record](bench_results/top_rows_t2_2026-10-15.md));
  repricing on it waits on the turn price (BACKLOG C-t2).
* **Unmeasured on real paths:** delay spread (the extractor expects coherent symbols), and the
  FTX-1F's emission.
* All nine coherent rung **names** are stale by 1.2× (`turbo-bpsk-803bps` carries 669 bps).
  Renaming is a gated refactor.

## 2. Link and frame (`arq/frame.py`, `arq/phy.py`, `arq/link.py`)

**Frame v9** ([PROTOCOL §5](PROTOCOL.md#5-frame-format), nibble 10; v8 a reported peer): version read first, session id,
callsign, capabilities, the receiver's command (rung, count, control tier) on every frame and an `snr_q` report on the
full one, `burst_len`, `stream_complete`, CRC-16. Session id isolates co-channel pairs (ARDOP).

**`RungLink`** is the single PHY entry: rung in, radio-ready link out, keying bracket included,
wrong-sample-rate audio refused. No waveform is built by hand anywhere else.

**`AdaptiveLink`**:
* **Receiver-commanded rate** (PACTOR CS4/CS5, VARA ACK2/ACK3, Mercury): the receiver sends the rung and count its map
  gives its report, and H-ctl's tier (frame v9, revision 3 step 1; one decider, 2026-11-27); v8's map split thrice. Kept against STANAG Ed4's
  sender-selects on `RF-bench` evidence (24 of 26 bursts disagreed when both ends selected).
* **Multi-rung receive**: commanded rung, previous command, anchor; robust candidates armed by
  the fade fallback.
* **Control routing** (owner gate 13): control rides the fade-fallback rung, capped at rung 7,
  so acknowledgements survive a fade below the anchor's floor.

**Cheap acknowledgement, shipped 2026-09-30.** Mercury's and VARA's answer, copied: a **short
control frame** on rung 7's split-baud geometry (96-bit lean block, L48 preamble, 4.16 s against
25.56 s), more robust than a data frame below its floor (13/24 vs 3/24 at −14 dB, `passband-sim`),
and a **detected ACK** (a chip sequence instead of a coded KEEPALIVE, 0.54 s against 1.99 s). Both
are default on. The coherent compact control frame was retired by deletion. At depth the detected ACK is
missed past its 3 s search; the reply-sized search (default-on 2026-10-21) hears 18/24 at −20 dB, missing each first deep ACK ([record](bench_results/deep_turn_defaults_2026-10-21.md)).

**Integrity** (owner gate 2026-09-28): a CRC-32 over the whole message, delivered whole or not
at all (B2F's checksum-and-abort, STANAG's width); the completion frame gets one in-session retry.

**Gaps.**
* **Chase combining delivers 0 bytes in a live session.** Acknowledgement state rides inside every
  data frame, so a retransmission is a different codeword. Mercury keeps it out of the data
  frame. Divergence item **A6**, a **wire change**, and the owner's decision before any code.
* **IR-HARQ falsified** at the station chain before wiring (0–13% rescue against a 45% kill
  line; losses on these paths are outages, not near-misses; `prd_ir_harq_extension_2026-09-30.md`).
  `IRScheme` stays parked.
* **Destination addressing is the v5 protocol** since 2026-10-22 (item 4, W-v5 B4; on the radios 2026-10-20):
  a responder answers only a CONNECT naming it or no one; `--target` names the called station.

## 3. Control — rate and rung selection (`arq/rate_control.py`)

**Built.**
* Expected-goodput selection over measured FER surfaces (coherent: `fer_surface`; robust: the crawl
  surface over five channels, rows for all six robust rungs since 2026-09-26,
  [`prd_wire_mid_ladder_curves.md`](reference/prd_wire_mid_ladder_curves.md)).
* OLLA outer loop closing on delivery (Mercury).
* A Doppler gate on rungs 0–1, unique among the systems surveyed.
* **C1 S2 fade fallback** (N = 3 silent windows or, since 2026-11-09, 5 unanswered DATA bursts; +4 extra): a
  downgrade-only jump through the robust family, with the peer's rung mirrored off `rate_idx`. The mirror releases on
  our own fresh rx SNR, toward a coherent rung or (2026-10-12 defect fix) a shallower robust one the controller would
  still pick with the measurement 1 dB worse (`mirror_release_refined_2026-10-13.md`: deep robust 3 kB 0/64 → 64/64
  delivered, `sim`). Where the peer's report would command a coherent rung,
  that release lands on the measured robust rung instead (2026-10-16 defect fix, S2-r8: the −6 dB fade
  32/32 against 31/32; [record](bench_results/s2r8_strand_2026-10-16.md)).
* A **time-bounded hold** (900 s without progress) while the fallback is armed — Mercury's
  two-level budget.
* **C3 U1c** ceiling upshift on clean delivery, default on (`--ceiling-upshift 5`; the station since
  2026-10-06, the link since 2026-10-14).

**Gaps.**
* **Fixed 2026-11-15 (`bfcea75`): the station never measured Doppler.** The T/2 receiver fed the `DopplerTracker`
  nothing, so rungs 0, 1, 11 and 15 needed a declared `--doppler` and +20 dB@4k topped out on rung 12 (`stack-sim`);
  since 2026-11-22 the tracker estimates from the channel power, which rig drift does not reach (2n, 2p, closed; [archived backlog](archive/backlog_2026-12-21.md)).
* **No model of time.** Every knob is per-frame, against paths that move 5–7 dB/hour.
* **The robust estimator ceilings on delay spread** (it reports signal-to-ISI). Per-family
  calibration is a design gate (C3).
* **No long-timescale memory** (no LQA, no sounding, no frequency choice), which MIL-STD-188-141
  ALE provides.

## 4. Session and turn protocol (`arq/turn.py`, `arq/streaming_rx.py`)

**`TurnSession`**, a pure state machine, copies the PACTOR/VARA/ARDOP turn structure. It has:
* one burst per key-down and an explicit `end_of_turn` handoff;
* ARDOP's IDLE/KEEPALIVE exchange and teardown-with-linger;
* SACK selective repeat with window 8 (STANAG's shape, proven on air: 8/8 and 12/16 frames per burst);
* `rechunk` across block sizes, at once and in flight (frame v7), and the H6 refit, which cuts a burst built for
  one rung again for the rung that keys it ([`prd_h6_burst_survives_a_rung_drop.md`](reference/prd_h6_burst_survives_a_rung_drop.md));
* a CONNECT-exchanged turnaround slot;
* listen-before-talk on CALL, its retries and the hold, never in-session data (ARDOP), default on
  since 2026-10-13 (`--no-lbt` disables).

**`StreamingReceiver`**, frame-driven since the 2026-11-25 merge ([PRD](reference/prd_frame_driven_receiver_2026-11-22.md),
[plan](reference/frame_driven_completion_plan_2026-11-23.md)): detection on every block, one decode per detected or expected
frame over its own span, the window only an ARQ timer; first CONNECT 10 of 10 on the strong bench path (main 0 of 2).
* **Continuous receive** (default on since 2026-10-06, `--continuous-rx`): an idle window after an
  empty idle window opens one longest robust preamble (18.1 s) in the past, and the crawl burst
  detector (gate 12) runs on every window (idle-only until the 2026-10-10 gate G12-r), so a deep
  CONNECT decodes 0.28 s after it ends wherever it falls; before, one straddling a window edge was
  lost. At −15 dB@4k on rung 3 (robust frames 6.6 dB above) no full-ladder session establishes without it
  ([evidence](bench_results/continuous_receive_2026-10-06.md), [true level](bench_results/gate12_revisit_2026-10-10.md)).
* A ceiling inside a partial coherent burst extends to its announced end (default on).
* **The window ends at start + announced length** (`--scheduled-end`, which ends a window
  whose last frame was lost), default on since 2026-10-06 (audit A3): the first decoded frame fixes the
  burst's end, with no reliance on the energy tracker a co-channel carrier blinds.
* **Reply at the announced end** (`TurnConfig.reply_at_announced_end`, audit A1, `85c8313`): when
  the burst's last frame is lost, the receiver still takes the turn and answers with its
  acknowledgement. Live by default together with A3.
* Opt-in receive-side extra: conditional whitening (`--whiten-fallback`, whitened-first). On by default: the crawl
  detector on session windows too (`--crawl-detector-scope all`, since 2026-10-10, +15.6% CPU), and the measured reply
  timing as A5's declared turnaround.
* **Version-5 additions, unconditional since W-v5 B4** (2026-10-22, `PROTOCOL.md` §5.7, §7, §8.2): tiered robust
  control (H-ctl, 1.4–1.8× on deep 3 kB sessions, [record](bench_results/hctl_build_2026-10-17.md); end to end
  0.76× / 0.82× at −15 / −20 dB, [record](bench_results/v5_b4_protocol_2026-10-22.md)), the compact deep DATA frame
  (item 3, [record](bench_results/v5_item3_compact_5b_2026-10-19.md)) and the addressed CONNECT (item 4,
  [record](bench_results/v5_item4_addressed_2026-10-19.md)).

**Gaps — the link-layer divergences** ([audit](reference/link_layer_divergence_audit_2026-10-06.md);
owner go for A1 → A5 in order, A6 back to the owner):

| | divergence | state |
|---|---|---|
| A1 | silent after a burst whose handoff frame is lost | **fixed** (`85c8313`), live with A3 |
| A2 | gives up after 7 silent **windows**, not seconds without progress (ARDOP 120 s, Mercury 180 s) | **fixed** 2026-10-06: needs 180 s without progress as well (`--no-progress-s`) |
| A3 | burst end from energy, not start + announced length | **fixed**: `--scheduled-end` default on (2026-10-06) |
| A4 | no upshift on delivery by default | **fixed** 2026-10-06: `--ceiling-upshift` default 5 |
| A5 | turnaround declared, not measured | **fixed** 2026-10-19: the *measured* reply latency declared in CONNECT (ARDOP), default on; the run-time widening was the reverted outlier, deleted 2026-10-21 |
| A6 | acknowledgement state inside the data codeword | **stopped** 2026-10-06 at Step 0: Chase helps 2 of 48 live sessions; the knee stalls at control, not data ([evidence](bench_results/chase_live_ab_2026-10-06.md)) |

**Other gaps.**
* The 24 h soak (T3) has never run.
* **No** reachability row is `known_dead` since 2026-12-07 (T2): deleted with their code, among it `arq/session.py` and
  its stateful selector, QRM excision, the fixed tap lead, the announced-count stop, the calling-channel tables, and
  their scripts (`run_tap_lead_ab`, `run_occupancy_real_listens`, `run_olla_error_floor`, `run_rate_control_demo`,
  `run_soundcard_loopback`, `run_smoothing_protosim`, `hackrf_arq_live`); NAK stays a reserved codepoint, never sent.
  Register: 86 rows (62 `required`, 8 `opt_in`, 16 `parked`), closure 69.
* Burst-size collapse under fast fading is per-frame FER, not burst structure (H5); the fix is regime-dependent.

## 5. Operations — the station, the radio, the operator (`scripts/stations/`, `radio/`, `scripts/gui/`)

**The deployable** is the app (owner 2026-12-07): the operator console (`scripts/gui/`) on one always-on station,
`fractor_tnc.py` running `scripts/stations/station_v0_03.py` with a local JSON-lines API (`station_api.py`), frozen per
platform by `packaging/` (PyInstaller: `Fractor.app` on macOS with Hamlib inside, a `.deb` for Debian 12 / Ubuntu /
Pi OS on arm64 and amd64 whose Hamlib and PortAudio come from the distribution; [macOS](bench_results/packaging_spike_2026-12-07.md),
[Linux](bench_results/packaging_linux_2026-12-07.md)). The station: one long-lived process (`--serve` and the TNC keep
one bring-up across sessions, 2026-11-26), 66 options, JSONL telemetry (`--log`, `LOG_SCHEMA_VERSION` 1), exit codes
2/3/4 (preflight refused / PTT release unverified / PTT watchdog tripped). Configuration (flag > env > file > default):
identity and hardware in `station.env` in the data directory (`radio.station_env.config_path`: `FRACTOR_ENV`, else a
clone's `.env`, else `<data dir>/station.env`; the data dir `~/Library/Application Support/Fractor` or
`~/.local/share/fractor`, `FRACTOR_DATA_DIR`), options in a commented `fractor.toml` (`radio/station_config.py`;
`FRACTOR_CONFIG`, else a clone's root, else the data dir).

**Interlocks**, all inside the station and all on what the rig **reads back**:
* the band plan, emission-mode aware (`radio.band_plan.check_transmit`): Japan's, the USA's, Canada's, Australia's
  or Germany's by `--jurisdiction` / `--licence-class`; undeclared, only where all five allow (`COMMON`, 2026-10-24);
* the antenna-band declaration (`FRACTOR_ANTENNA_BAND`, refuses if unset);
* the callsign (refuses `N0CALL`);
* the rig preflight (DATA mode, PTT state);
* PTT release verified by a fresh readback, with a watchdog;
* a **CW station ID** at least every 600 s and at session end (ARDOP's interval).

Legacy keying scripts are deleted, so there is one keying path.

**Operator surfaces.**
* The operator console (`scripts/gui/`, 2026-12-06, flown; a window on macOS, a browser on Linux): five pages on one
  always-on station; "Answer calls" on by default, the dial set over CAT within the plan, drive per band; it follows
  its station through the API, replayed from a log offset after a drop (2026-12-12); a console that dies leaves the
  station running, answering no call until one reattaches (2026-12-11). `--dev` adds the engineering cockpit.
* The command line (`station_v0_03.py`, `fractor_tnc.py` for Pat) stays for scripts and the bench.

**Bench practice** (`RF-bench`): IC-7300 and FTX-1F into dummy loads, two computers, a keyed two-way tone check before
every run (it under-reports the data leg: 10 W lifted in-burst SNR 3.5 dB, the tone check 0.9 dB, 2026-10-06).

**Gaps.**
* **File send** (`--message-file PATH` ≤ 200 kB, `--inbox DIR`, the console's Attach file) since 2026-11-06; a 120 kB
  file from the console on the bench 2026-12-06 (DECISIONS), no dated record of that flight.
* **Real time:** the desktop envelope is published (`RESULTS.md`, 2026-10-06, M2 Max). The Pi 5 (a CM5) decodes every
  rung inside real time (worst 0.55x) and holds a stack-sim session as the answering station; its replies run 0.4–0.9 s
  longer than a Mac's (the post-burst decode, Rust's territory). The Pi 4 is deferred (G4; [record](bench_results/2ad_first_outrun_2026-12-07.md)).

## 6. Test and evidence

* **Tests:** 6847 passed, 0 failed on `31c8ec11`, 2026-12-21 ([record](bench_results/release_qualification_2026-12-21.md));
  `main` moves on the blast-radius gate (`scripts/select_tests.py`), the full suite at release.
* **No hosted CI** (owner 2026-10-17). `scripts/check_fresh_install.py` installs `HEAD` the README's way into a fresh
  venv, on macOS and on Linux (Debian 12, Python 3.11, Docker; 2026-12-06).
* **Fuzzing** of every untrusted parser (`hypothesis`).
* **`arq/protosim.py`**, a seeded virtual-clock protocol simulator (Mercury's design), its stations calibrated as the station's are since 2026-12-24 (limp mode a scenario field); **lockstep stack-sim**
  (`--lockstep`, 2026-11-26) runs both stations deterministically, `scripts/stacksim/lockstep_diff.py` two trees; all three simulators model each family's keyed power behind `--drive keyed` (BACKLOG 2aa, 2026-12-08).
* **`scripts/run_acquire_vs_decode.py`**, the acquire-vs-decode instrument.
* **The reachability register** and a pinned import closure; counts in §4 "Other gaps".
* **The real-path corpus:** 63+ KiwiSDR sessions, every capture re-decodable against a changed
  receiver.

Evidence classes run `sim` → `passband-sim` → `stack-sim` → `sound-card` → `RF-bench` → `real-HF`. **Every
link-layer claim stops at `RF-bench`**: `real-HF` covers the waveform, one way.

## Release readiness — v0.1-alpha

The scope contract is [`reference/alpha_v0.1_spec.md`](reference/alpha_v0.1_spec.md) (2026-09-21):
two licensed operators, SSB rigs, sound-card interfaces, laptops, text over HF, research code, no
Pi build, no interoperability. Its blockers, re-checked 2026-12-13 (what still stands is BACKLOG's one list, "Part 1 — the alpha"):

| # | spec blocker | state (re-checked 2026-12-12) |
|---|---|---|
| 1 | every keying path through the band-plan interlock | **closed** — inside the station, on the read-back dial, plus antenna and callsign interlocks |
| 2 | one two-way ARQ session over a real ionospheric path | **open** — proven two-way on the bench only; needs a second station on air (A3). **Not an alpha gate** (owner 2026-10-17): the alpha ships on bench two-way and on-air decodes, stated plainly |
| 3 | a stated real-time envelope on named desktop hardware | **closed** 2026-10-06 — `RESULTS.md` "The real-time envelope" (M2 Max; the station Macs M1 Pro and M2 Pro there too, the M2 Pro's per-rung table [2026-12-14](bench_results/rung_cost_table_2026-12-14_mini.md): worst 0.113× real time) |
| 4 | antenna and link-budget guidance in the README | **closed** 2026-10-06 — README "What your station needs" |
| 5 | `known_dead` rows resolved or documented | **resolved** 2026-12-07: all seven deleted (T2), none left |
| 6 | the kill-9 PTT-latch bench test (`prd_hamlib_rig.md` §5) | **closed** 2026-10-18 — latched without a guard (2026-10-17); with the PTT guard, PTT reads 0 by +0.35 s on the IC-7300 and FTX-1F; in the packaged app the guard never ran until 2026-12-16 (`-m`), then 0.27 s on the FTX-1F under Linux ([record](bench_results/a6_linux_ftx1f_linux-box_2026-12-16.md)) |
| — | occupied-bandwidth margin for US operators | **closed on the bench rigs 2026-10-22** — drive calibration is default-on: the IC-7300 at its natural drive (2520–2550 Hz; uncapped at 0.8–35 W), the FTX-1F capped at 0.22 (2640 Hz at 10 W), listening before its ramp (`RF-bench`, [record](bench_results/ftx1f_10w_ramp_2026-10-22.md)); other rigs fly the same ramp, and one without a CAT ALC meter needs `--tx-peak` |

**Not in the spec, but found since — what a second operator would hit first:**

1. **The frame-driven receiver, frame v9 and one decider** flew on the bench 2026-11-28, 6 of 6 bit-exact (`RF-bench`,
   [record](bench_results/alpha_tree_refly_2026-11-28.md)); after a release a wire change costs every station in the field.
2. **Rate control and connection setup meet their alpha bars**, flown bit-exact ([rc](bench_results/rc_alpha_bench_2026-11-28.md), [4b](bench_results/connect_4b_short_2026-11-29.md)); the deep end (2s, 2u, 2v, 2w) flew bit-exact at −11 to −16 dB@4k on 2026-12-11 (`RF-bench`, [record](bench_results/main_bench_2026-12-11.md)).
3. **The quickstart** was rewritten for the app on 2026-12-08 (O-doc); an outside operator's run was dropped from the
   alpha (F2, owner 2026-12-06). The testers' return path is built (2026-12-11): the console's Session report zip and a
   "Session report" issue form, for sessions that worked too (`CONTRIBUTING.md`, live with the public repository); the public tree is built and audited by `scripts/make_public_snapshot.py` and passes its own suite, install, acceptance and protosim ([record](bench_results/public_snapshot_rehearsal_2026-12-13.md)), the release notes drafted ([draft](reference/release_notes_v0.1.0a1.md)); the public site (`site/`, for fractor.app: the project in brief and a simulator on the shipped selector, FER rows and waveform) built 2026-12-24, its publication the owner's.
4. **Packaging** (9a): `Fractor.app` flown from both bench Macs; the `.deb` on Debian 12 and Ubuntu 24.04, PipeWire carrying audio ([record](bench_results/packaging_linux_desktop_2026-12-11.md)); a downloaded zip held by Gatekeeper with its seal valid, the app running from a read-only bundle, and Ubuntu 26.04's Hamlib 4.6.5 driving the IC-7300's model on Hamlib's simulator, its 1051 another radio and refused ([record](bench_results/packaging_a6_hamlib465_gatekeeper_2026-12-14.md)); the package driving the FTX-1F on Ubuntu 24.04 with Hamlib 4.7.2 from source, 4 of 4 bit-exact once the codec's PipeWire volume was raised (`RF-bench`, [record](bench_results/a6_linux_ftx1f_linux-box_2026-12-16.md)); all three built from `main` `31c8ec11` on 2026-12-21 and checked (version, dry run, the guard's entry point; [record](bench_results/release_qualification_2026-12-21.md)); left: the Open Anyway click and the IC-7300 on Ubuntu 26.04's own Hamlib.
5. **The defect queue:** fixed since 2026-12-07: 2ad, the config collision, the window watchdog, five on the staged tree,
   2af (a dead sound card hung the station; exit 5), L0 (the safe peak counted as calibrated) and 2t (the capture ring
   for capture-only stations, merged 2026-12-12 after C4''), A14 (the Doppler feed's spacing), A6's unnamed Hamlib gap and 2ag (a limp station's coherent frames priced on its robust-frame report, a responder waiting ~49 min after an unheard teardown; merged 2026-12-13, `stack-sim`, [record](bench_results/fg_family_gap_campaign_2026-12-13.md); flown 8 of 8 bit-exact, `RF-bench`, [record](bench_results/bench_L_2026-12-13.md)); a `--serve` responder's 3–5 GB (every decoder kept its code's dense H, [record](bench_results/responder_memory_2026-12-13.md)) and its finished sessions held to a full collection, and a `rigctld` on every interface (2ai, [record](bench_results/session_gc_rigctld_loopback_2026-12-14.md), flown 7 of 7 bit-exact, [bench](bench_results/bench_M_2026-12-14.md)), and A6's two on Ubuntu's Hamlib (an unanswered level read dropped the rig transport; model 1051 is the Guohe Q900 there, `sim`, [record](bench_results/packaging_a6_hamlib465_gatekeeper_2026-12-14.md)); on a real rig 2026-12-16, three: the packaged app's PTT guard never ran, an old Hamlib's refusal a traceback, a ramp short of drive pointing at `--tx-peak` (`RF-bench`, [record](bench_results/a6_linux_ftx1f_linux-box_2026-12-16.md)), fixed and merged 2026-12-16 (owner); open: none known (2ah closed: not shown on air, [record](bench_results/family_gap_onair_2ah_2026-12-13.md)).
6. **Calibrated by default** (owner 2026-12-11, [PRD](reference/prd_calibrated_default_2026-12-11.md)): the top rung on in
   a calibrated station, rung 15 at its own drive, limp mode where uncalibrated: merged 2026-12-12, L1–L5 hold; Step 1 off.

**Explicitly not needed for the alpha:** the Pi (G4), G1's session-level parity (restated 2026-11-22), Chase
delivering bytes, the rung rename, 32-QAM. The alpha ships what is proven and says what is not; its job is on-air testing
by other operators, the on-air reference (owner 2026-11-22).
