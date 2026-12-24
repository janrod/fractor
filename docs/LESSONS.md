# Lessons — what this project has learned the hard way

The permanent memory of the project: the traps (**Gotchas**), the approaches measured and lost
(**Dead ends** — check here before re-attempting anything), and the questions that are answered
(**Settled questions**). Each entry names the note that owns its measurement. Moved here from
`STATUS.md` on 2026-10-06; **append to these lists in place**. An open question belongs in
[`BACKLOG.md`](BACKLOG.md), not here.

## Gotchas

- **A lockstep A/B needs one station `.env`:** `main` read 464 or 634 bps at MPG 5 by `.env` alone (`g1_d2_2026-12-08.md`);
  and until 2026-12-10 the clock's base was the host's uptime, so past 2¹⁹ s one wait crossed a 10 ms block and WGN 15
  seed 1 read 2659.8 bps against 3211.6; the base is pinned now. [record](bench_results/lockstep_binade_2026-12-10.md)
- **A code gain that shows on AWGN and vanishes on fading: split the failures by cause first.** A 5G NR code bought
  1.8 dB on AWGN, 0.2 on `moderate`; 15 of 16 failures were a wrong CFO alias off a faded preamble, the receiver's wall
  on every coherent rung, not the code's. `p_mid_cfo_wrap_2026-10-08.md`
- **A window dump is not on `span_start_s`'s clock, and an SDR's "floor" band keys with the transmitter.** In the
  dumped audio a burst starts 0.36–0.49 s after the station's `span_start_s`, so frames placed from it read pre-burst
  noise; place them from the measured onset. Out-of-band bins rise 10–26 dB under a key-down (the rig's own emission),
  so in-band SNR is the signal band over the quiet hops. `agc_bench_2026-12-10.md`
- **An SNR label belongs to one waveform: compare two only in one power reference.** `RadioChannel` sets its floor
  from the first emission (the rung-3 CONNECT), so a session's label is rung 3's. Robust frames ran 16.6 dB above it
  (`bench_b1b_rerun_2026-10-07.md`), still 6.6 dB: `cap_natural_drive` caps at the rung's 4 kHz and the resample lifts
  the peak 0.45 → 0.57 (1.5 dB with `--tx-peak`). Protosim prices every rung at the label; the same slip sized the
  detected ACK from a robust floor while keying it 6.9 dB weaker ([trace](bench_results/dack_trace_2026-10-18.md)).
- **The 4 kHz reference band is load-bearing in any passband harness.** AWGN across 48 kHz without the `(fs/2)/4000` factor reads 7.78 dB easier than the label; use `radio.tnc.make_hf_channel`'s convention.
- **A harness must name what was actually on the path.** `run_e2_dummyload.py --dry-run` once printed `PASS — decoded through the real SSB chain` from a MockRig and synthetic noise, ignoring `--constellation`. Both fixed.
- **A green suite does not prove a script runs as a command**: B2 left helpers below `if __name__` in 23 scripts (T-rq).
- **A by-value golden cannot see a stand-in lose its reach.** When the stack's build moved into `arq/stack.py`, protosim's swap of `wallclock_sim.AdaptiveLink` and tests' class-attribute patches of a setting the builder now writes per instance both stopped reaching; the station's golden passed and 25 tests failed (2026-11-25). Pass a stand-in in (`link_cls`), set a setting through the settings (`settings_overrides`).
- **Read the medium's key-down log before the receiver's counters.** Slow `--serve` sessions on stack-sim looked like a trigger lock-in and a receiver change was built on it; the medium's log showed the next CONNECT keyed into the responder's closing CW ID (2026-11-26, the change reverted, `station_daemon_2026-11-25.md` §4).
- **Python's cyclic collector counts objects, not bytes**: a finished session's link, waiting in a cycle with 8.3 MB matrices
  in each decoder, swung a `--serve` responder 3.0–4.8 GB. Read live memory after `gc.collect()` ([record](bench_results/responder_memory_2026-12-13.md)).
- **Stream sessions break one-shot invariants** ("the queue never refills" hid a live-lock, 2026-10-24): fuzz the stream path.
- **A correlator must not score lags whose template runs past the audio.** Zero padding drives a per-segment energy normaliser to its floor, and the detected ACK fired on 60 of 60 short noise windows (2026-10-17).
- **Random bits switch off the robust receiver's retries**, which accept only a candidate that parses
  as a frame: the 232-bit CONNECT read FER 0.102 at −11 dB on random bits, 0.051 on real frames
  (2026-10-17, [record](bench_results/hctl_build_2026-10-17.md)). Send real frames to a robust decoder.
- **`rate_idx` is a wire field** (5 bits): inserting a rung renumbers the protocol. Append or bump the format.
- **`results/` is gitignored**; checkpoints go in with `git add -f`, and `RESULTS.md` is the source of truth.
- **A co-channel station captures the coherent acquisition, and the misses look like a fade.**
  On 2026-10-09 a station keying at 7.0586 MHz (2.6 kHz into the passband) took rung 10 from 11/32
  to 0/72 and rung 8 with it, while the robust control kept decoding. The signature is in
  `decodes.json`: acquisition metric ~1.0 at a CFO ~+100 Hz on failed coherent blocks (real locks
  read 0.14–0.45 at the dial offset). Check the gaps between blocks and move 2.5 kHz
  ([`sky_tests_2026-10-09.md`](bench_results/sky_tests_2026-10-09.md)).
- **Received power is not decodability, and the wall is delay spread, not Doppler.** From 08:30 on
  2026-10-09 the same 40 m path kept its power while rung v4-4 went 0/576 (1.4–2.1 ms rms measured).
  Through the station chain, Doppler to 5 Hz (spread or a 4.6 Hz shift between paths) costs
  nothing, while paths ≥ 2.8 ms apart put a floor under rung v4-4 that +30 dB does not remove; rung 10
  holds to 6 ms. An FT8 CQ ranks receivers but never clears a coherent rung
  ([`coherent_dispersion_sweep_2026-10-09.md`](bench_results/coherent_dispersion_sweep_2026-10-09.md)).
- **A local receiver is RF-bench, never `real-HF`.** The bench AirSpy hears the transmitter by leakage; `ladder_scorecard.py`
  would have counted its decodes as ionospheric frames until 2026-10-09. A fixed-length local capture must start after the
  harness's slow setup: probing the roster cost ~60 s and pushed 5 of 6 blocks past a 103 s capture (same note).
- **One receiver under two roster labels counts twice** (2026-10-08: rung 4's 21 receivers read 22 at RRL 7); aliases
  resolve old labels (`run_sounding_campaign.ROSTER_ALIASES`). Check the host, not the label, before adding one.
- **An `except: pass` around a delivery loses it in silence, and fakes never reach it.** The TNC daemon dropped a received
  message into an inbox folder not yet made; only the console's first end-to-end run (A8, 2026-12-11) saw it.
- **A results row can outlive the gate that reversed it.** `RESULTS.md` still said "Equalizer span is
  12 taps at the station since 2026-09-13" after the 2026-09-27 gate put it back to 6; a night's
  investigation (2026-10-09) was framed on the stale row until the station's own `--taps` help text
  contradicted it. Check a default in the code that sets it, not in the prose that describes it.
- **A carried-forward chain row outlives its receiver.** Rung 1's `good` row predated R-eq; the floor test passed against
  it while the bare receiver crosses 0.76 dB higher ([record](bench_results/top_rows_t2_2026-10-15.md); T/2 does not). Re-measure the own regime.
- **Clean by the lock check is not clean.** After sunrise on 2026-10-10 broadband bursts (SSB-like, 84–94% of our band,
  14–19% of the time) lost whole flights at ecoh while our CQ read +7 / +9 and LOCK said "clean": it sees only a carrier
  capturing acquisition. Read the gap occupancy too ([`sky_tests_2026-10-10.md`](bench_results/sky_tests_2026-10-10.md)).
- **A rung that never decodes on a weak path says nothing about delay spread.** 2026-10-10's daytime 0/576 on rungs
  v4-4/3 sat at controls of −6…−15 dB@4k, below both floors: check the control against each rung's floor first.
- **A deleted mechanism takes what it put on the air with it, not only its purpose.** v5's re-cut wait keyed anchor
  KEEPALIVEs; they carried the acks compact DATA cannot and refreshed a stale report, hiding two livelocks ([PRD §6.9](reference/prd_data_unit_2026-10-11.md)).
- **Protosim replays a chain-priced rung on a cliff at its DECLARED floor** unless
  `Scenario.fer_source = "chain"`: rungs 3, 10, 11 and every injected rung. Read `fer_sources` in the
  run record; an A/B touching them needs `"chain"` ([correction](bench_results/qam_protosim_chain_2026-10-11.md)).
- **A simulator's defaults can lag the deployable's, twice in one day (2026-11-12).** Protosim ran `robust_control=False` and no
  announced-end reply, both station defaults since 2026-10-06; tie each in `test_deployable_defaults.py` ([record](bench_results/deep_fade_design_d_2026-11-12.md)).

## Dead ends — tried, measured, rejected (do not repeat)

Practice borrowed 2026-09-23 from Mercury, which keeps a standing *"Dead-ends (do not repeat)"*
list at the foot of each investigation. This repo has re-attempted at least three of the entries
below, which is what the list is for. **One line each, with the note that owns the measurement.**
A row belongs here only when something was *measured* and lost — a hypothesis nobody tested is an
open question, not a dead end.

- **One fixed crossing offset for every calibrated peer** (2ag variant K, 2026-12-13, `stack-sim`): priced 5 dB down, a robust reading 6.6 dB high commanded rung 10 where `main`'s commanded rung 3, which delivers (its row ≥ 1.6 dB conservative), so IC-7300 WGN −2 dB read 0.797×; measure the peer's gap and re-price the row (2ah, [record](bench_results/fg_family_gap_campaign_2026-12-13.md)).
- **Merging a same-start detection of another preamble length into the first, at the first's start** (B5 rule 3 as gated, 2026-11-25, `stack-sim`): an early provisional start made the rung-8 decode run 0.45 s before the frame was whole; the window held to 138 s, 10 resends (wgnm2 s1); each detection keeps its own start ([record](bench_results/b5_trace_2026-11-25.md)).
- **Per-rung DATA blocks without a rung-independent data unit** (W-slot A and the derived geometry, 2026-11-09, `sim`): a chunk built at one k flies only a rung with that k: the first burst, cut at 972 before the cross-fs re-cut, retargets to the coherent anchor and is lost at −15 dB, and the re-cut then waits for a safe point that never comes (static −15: 0/16 complete, A's data slots and the derived table alike). Byte positions remove both, default since 2026-11-09 ([PRD §6](reference/prd_data_unit_2026-10-11.md)).
- **Mirroring DATA only, or routing control by this end's measurement, in a deep fade** (2026-09-29; C3 2026-11-12, `sim`): the first breaks S2 (a fading sender's traffic is control); the second keys rung 7, dead below −14 dB, so nothing changes ([record](bench_results/fade_control_route_2026-11-12.md)).
- **A fade fallback that defers to a deeper selector command** (C1, 2026-11-12, `sim`): alone 1.08× on the −13 dB fade; with honest reports it raises a k=96 burst on rung 14, because transmit moves the selector's inputs after the refit cut ([record](bench_results/fade_rung_lock_2026-11-12.md)).
- **Gating the anchor on the CFAR gate** (R-anchor, 2026-10-17, `passband-sim`): +70–117% deep-session CPU (its tone escalation costs a 40 s decode), 2.9% of rung-3 frames lost at +2 dB ([record](bench_results/r_anchor_gate_2026-10-17.md)).
- **Batching the DD channel fit's small `lstsq` calls as a stacked SVD** (2026-10-20, `sim`, the S-span window): equal to 8e-15 but slower, 1.69 against 1.53 s a receive; the SVD costs more than the calls it saves.
- **Re-anchoring on the first arrival, again** (R-eq 2026-10-10; CCIR since 2026-09-22): lost 19 of 22 frames at 6 ms where the later path was stronger; reach precursors in the DD fit ([R-eq PRD](reference/prd_req_long_delay_2026-10-10.md) §5).
- **Pricing each coherent rung at the burst it can key** (C-burst, 2026-10-11, `sim`): −20…−33% in three burst-8
  cells, 0.97–1.17× at burst 16; read the session's own cap next time ([record](bench_results/qam_protosim_chain_2026-10-11.md)).
- **A delivery-feedback latch in place of the Doppler gate** (C-disp B2, Mercury's fade cliff, 2026-10-10,
  `sim`): recovered none of the dispersive loss gate-off, cost disp4+20 25% gate-on; a 3000 B session
  is ~20 frames, so learning the path from losses costs most of it ([record](bench_results/cdisp_b2_2026-10-10.md)).
- **The coherent compact control frame** (deleted 2026-09-30, owner): ~10 dB more SNR than a data
  block (a short burst cannot resolve the Schmidl-Cox plateau); dominated by the short control frame
  and the detected ACK. `prd_short_payload_frame.md`, `prd_ack_ir_2026-09-29.md`
- **The non-coherent floor family, v4 rungs 9–15** (deleted 2026-10-11, owner): 162–5184 s frames no
  session could select, 0/11 on air, dominated on airtime by the crawl rungs; indices reserved ([review](reference/ladder_review_2026-10-11.md)).
- **A fixed 2-chip anchor lead to fix the fading timing defect.** +0.55 dB on the spread family,
  then **222 lost / 111 won** on the shipped ladder across 1152 paired frames, with zero wins on
  any AWGN row. First-arrival variants (α 0.5/0.7/0.85) buy nothing. The real lever is the tap
  alignment of the channel estimate, which is a design gate.
  [`timing_under_fading_2026-09-22.md`](bench_results/timing_under_fading_2026-09-22.md)
- **Differential DS-spread PSK as a mid-ladder family** (P1). Fails its Eb/N0 gate by ~9.67 dB
  even after the RAKE is re-tuned from 4 fingers to 2. The 2-finger finding is worth keeping; the
  family is not. `differential_rake_2026-09-23.md`
- **Pilot diet on the safe family** (P2). The one candidate that survived screening is worse on
  FER at all four SNRs, pooled p = 0.0077, and breaks the FER ≤ 0.10 gate where the shipped
  density holds it. `pilot_diet_2026-09-23.md`
- **The coherent spread family as shipped rungs** (P3). Its floors were declared at FER 0.45
  while the rest of the ladder uses FER ≤ 0.10; held to one standard it is dominated above by
  rung 3 and below by rung 7.
- **`wide-16qam-r45/r56/r78`** — won the FER surface, then went 0/6 through the station chain with
  72–84-frame retransmit storms. Reverted. `arq/rate_control.py` carries the note.
- **A shorter acquisition preamble applied uniformly** (P11). L48 is a wash at −2 and −11 dB and
  collapses at −17 and −20. The rule is per-rung, not per-depth: size the preamble to the rung's
  own declared floor. `preamble_is_sized_for_the_deepest_rung_2026-09-22.md`
- **Dividing by `frame_airtime_s` when the waveform geometry varies.** It is a ladder *price*, not
  an emitter measurement, and it pinned a whole sweep at 615 bps across variants whose real rates
  spanned 488–571. Divide by `audio.size / fs`.
  `arq/tests/test_frame_airtime_is_a_price_not_a_measurement.py`
- **Scoring a waveform change on `rate × (1 − FER)`.** It charges no retransmission airtime, so it
  flatters configurations at FER 0.39–0.44. Score on the gate the ladder selects under.
- **A longer codeword (3×, k = 2916) for the mid rung** (P-mid Step 2). Moved the `moderate`
  floor ~0.8 dB at r1/3 (1.0 asked) and went non-monotone at r1/4; it would also have cost a new
  block size. Most of the loss it was meant to fix was a receiver defect (the CFO-wrap alias). `p_mid_steps12_2026-10-08.md`
- **A full ±187.5 Hz frequency search in the coherent acquisition.** Decoded the same frames as
  ranking the three Schmidl–Cox aliases on every known symbol, at 1.5–2.4× receive CPU. The
  residual wrong-CFO frames sit in fades too deep to decode. `p_mid_cfo_wrap_2026-10-08.md`
- **`make_qc_ldpc` below rate 1/2** (P-mid Step 0). At k = 972 its r1/3 buys ~0.8 dB on AWGN over
  the 802.11n r1/2 and its r1/4 ~0.6 dB, against 1.76 / 2.92 dB from the rate alone; r1/4 loses to
  r1/3. Built for the high-rate end; use a code designed for low rates. `p_mid_step0_2026-10-08.md`
- **Narrowing the acknowledgement-state clear to rescue Chase** (H3b). 40 paired seeds × 2 SNR
  × 2 configurations: ~25 more combines and **zero** more delivered bytes; removing the clear
  entirely is significantly worse. The shipped `evict_all` wins at both SNRs in both
  configurations. This was the **fourth** consecutive Chase diagnosis to overturn its
  predecessor, and its own PRD predicted that. `chase_ack_clear_2026-09-23.md`
- **A non-zero `tap_lead` default.** On `moderate` a lead of 2 takes rung 3's floor from 0.219
  to 0.047 and `wide-16qam-r78` from 0.469 to 0.016 — and on `poor` the same lead is **worse
  than none** (0.516 against 0.281), while the delay-spread-matched lead of 4 buys nothing. A
  fixed default repeats the 2-chip anchor-lead failure above. An *adaptive* lead is a separate
  design gate, not a dead end. `tap_lead_column_2026-09-23.md`
- **Landing a 4× 64-QAM top rung on today's selector and control routing** (T-qam, 2026-10-14, `sim`): r2/3 crosses
  at +23.7 dB on `good` and runs 20 kB 1.60× from +24 dB but 0.78× / 0.90× at +20 / +22: one-frame control rides the
  5184-bit rung (FER ≈ 0.21) and a lost reply costs 15–50 s ([record](bench_results/top_rung_2026-10-14.md)). The
  2026-09-23 0/6 was gate 11's timing defect (`awgn_column_2026-09-23.md`, [`qam_top_2026-10-10.md`](bench_results/qam_top_2026-10-10.md)).
- **Two v5 wire items, each on its Step 0**: permuted information bits (P7-w, +0.38 dB against ≥ 1.5 dB) and a frame-type
  header after the robust preamble (P-hdr, ≤ 3.1–5.5% of session-window decode CPU against ≥ 30%; [record](bench_results/wire_v5_step0s_2026-10-16.md)).
- **Hurrying the block-size re-cut** — abandoning the in-flight set (2/8 seeds bought, a clean arm's stream broken;
  `c1_s2_control_is_pinned_to_the_anchor_2026-09-26.md`), or landing it on any fresh ack (2026-10-14, `sim`: best 1.136×,
  the −18 dB fade 0.942×, one fade seed gave up). The quiet-probe stall costs the deep fade 36.6% of its time but is partly
  protective: an early re-cut commits to 96-bit blocks inside the fade ([record](bench_results/data_unit_stall_2026-10-14.md)). Superseded 2026-11-09: byte offsets made every re-cut safe; the stall is deleted.
- **The long-delay fit as a CRC fallback on rungs 1 and 2** (2026-10-15, `passband-sim`, T/2): within 0.05 dB of the better
  receiver at 1.5–1.8× receive CPU; on T/2 the fit costs them nothing ([record](bench_results/req_fallback_2026-10-15.md)).
- **FST4's short LDPC as the robust rungs' code at k ≈ 100** (P9 F4, 2026-09-28; listed here
  2026-10-07). The (240,100) QC-LDPC matched k9_r13 at equal shape and airtime: FER 0.047 against
  0.047 at −22.5 dB@4k (5:5, p = 1.0). The base code is not what separates the crawl family from
  FST4. A long LDPC at k = 972 (rungs 7–9) is a different, untried question.
  [`p9_constant_airtime_2026-09-28.md`](bench_results/p9_constant_airtime_2026-09-28.md)
- **IR-HARQ on these paths** (2026-09-30). Falsified at the station chain before wiring: it rescues
  0–13% of failed frames against a pre-declared 45% kill line, because the losses here are outages,
  not near-misses. `IRScheme` stays parked. `prd_ir_harq_extension_2026-09-30.md`
- **`--whiten` (always-on QRM prewhitening) as a default** (2026-10-03). Through the chain it is
  significantly worse on rung 0 in 8 of 8 fading cells from +10 dB. What survives is the CRC-gated
  conditional fallback. `prd_conditional_whitening_2026-10-03.md`
- **A line-persistence rule to arm whitening** (conditional whitening v1, 2026-10-04). Fractor's
  own robust-rung tones trip any such rule. Replaced by a line test in the reply gap, before the
  peer can key. `prd_conditional_whitening_2026-10-03.md`
- **Gating gate 11's list decoding on frame presence** (2026-10-04/05). An LLR-magnitude gate is
  falsified (empty slots read up to 44.5 against 2.3–6.7 for rescued real frames); a CFAR ≥ 30 re-gate
  lost 284 rung-0 frames; a slot-0-only sweep lost 30. The lead-list reorder landed. `gate11_landing_2026-10-05.md`
- **A noise-floor guard on the crawl burst detector** (gate 12, 2026-10-05). Rung 6's real hits at
  its floor sit at about 1.0× the opening noise, overlapping the mis-timed detections it was meant to
  reject. `gate12_session_2026-10-05.md`
- **FST4's joint block detection on the wide-span M-FSK payloads** (B(ii), 2026-10-12, `sim`): worse than shipped on rungs 7–9 (each
  tone sees its own multipath phase); fit the channel across tones instead. `genie_phase_robust_2026-10-12.md`
- **Frame v5 to make every retransmission Chase-combinable (A6, 2026-10-06).** In live sessions
  combining improved progress on 2 of 48 paired seeds (AWGN −5/−4.75 dB, `moderate` +1/+3 dB,
  rung 3): sessions at the knee stall before data flows, at the control level, which data-frame
  identity cannot reach. Stopped at its own pre-set kill line, before any wire change. `chase_live_ab_2026-10-06.md`
- **Letting a later crawl detection supersede a scheduled one**: the payload re-crosses every few seconds, so
  the decode walked forward through the frame (−9 dB: 17 of 39 decoded 3–39 s late); suppress re-crossings. `continuous_receive_2026-10-06.md`
- **A coherent in-burst SNR from the equalizer's error or the decision-directed fit's residual** (S-agc, 2026-10-19):
  the first saturates at +13…+17 dB even on clean AWGN; the second agrees on AWGN (+0.4 dB) but reads 10–13 dB low on real rig audio, which the channel fit does not model. Both deleted. `s_agc_receiver_candidates_2026-10-19.md`
- **A lower code rate at rung 0's spectral efficiency** (64-QAM r1/2 for 16-QAM r3/4, 2026-10-22, `passband-sim`, T/2): 2.34 dB *worse* on `good` at the shipped length, level at 4×, worse on AWGN. Rung 0's fading excess is not its code rate. [record](bench_results/rung0_fading_excess_2026-10-22.md)
- **D4 (b) slot arithmetic as built** (a silent responder answers at a slot from its own key-up; the caller's window lengthened to hold it, 2026-12-02, `RF-bench`): a lost reply restarts the responder's slot from that reply's key-up, past the caller's window, so the caller keys into the answer (14.7 / 16.8 s on both merged-tree sessions; the pre-merge control clean); stack-sim erased only the caller's key-down, never a reply. [`d4b_refly_2026-12-02_evening.md`](bench_results/d4b_refly_2026-12-02_evening.md)
- **Pricing a path "static" on its AWGN row from a frame-power test** (S3/S4, 2026-12-09/10): holds on `stack-sim` (WGN 10 1.83×), but on real sky captures S4 certified 43% of windows whose frames then failed at FER 0.288, the `good` row's rate, not AWGN's 0.071, and the bench's static path certified only 38.7% of pairs.
  Let measured outcomes (the outer loop) earn an upshift instead (owner 2026-12-10). `fast_fading_sr_sky_2026-12-10.md`

**Borrowed, not yet earned here** — Mercury's own dead ends, recorded because they are cheap to re-attempt and they measured them first: tuning ARQ guard constants to fix a throughput problem
(their clean-SNR harness was already clean, so guards were never the cause); isolating a timing or protocol bug on a variable-SNR dummy load (confounded — the same build swung 287–415 s); and lengthening a preamble when the floor is FEC rather than sync.

## Settled questions

These were answered and then kept accruing in `CLAUDE.md`'s "Known open questions" until
that section reached 245 lines against a file the conventions cap at ~150. An answered
question is not an open question — "newest fact wins, retire don't accrete" applies to the
list itself. Nothing here is retracted; each entry keeps its evidence and its pointer, and
`CLAUDE.md` links this file from its map.

- *Answered, and it is not where the cost was expected:* **is AWGN a fair stand-in for real HF
  noise?** Every SNR figure in this repo is measured against white Gaussian noise. Decoded
  through *real captured* HF noise, paired against a band-matched AWGN twin on the same frames
  and seeds, the 50% waterfall barely moves (+0.05…+0.28 dB) — but a **residual error floor
  appears above it**: rung 3 fails 7.5% of frames against AWGN's 1.0% across the 9 dB where the
  AWGN arm is clean (Fisher p = 2.4e-07), and needs **+6.0 dB against −3.0 dB** for an
  error-free sweep point. Rung 0 (16-QAM r3/4) behaves the same way. So a link meets
  retransmissions at SNRs the FER surface calls clean. `RateController.observe` is the mechanism
  for that, but its known behaviour is to rest at zero once a rung's curve flattens, and here it
  flattens to ~5%. **That hypothesis is settled (2026-09-20) and the answer is no:** the loop
  stays within **0.97–1.01× of an oracle** on the same floored path across 5 SNRs and 6 floor
  levels, so the goodput lost is the channel's, not the controller's. Two rungs, two sources,
  additive only — no fading, no delay spread.
  `docs/bench_results/real_noise_2026-09-19.md`, `olla_error_floor_2026-09-20.md`.
- *Answered, and it cut both ways:* **is Watterson the right model, or shorthand?** Measured
  2026-09-18/19 by passive sounding — a time station's carrier on GPS-disciplined public
  KiwiSDRs — an overnight corpus (51 usable) and a full working day (100 usable, 02Z–12Z)
  (`docs/bench_results/sounding_campaign_2026-09-18.md`,
  `docs/bench_results/sounding_diurnal_2026-09-19.md`). Two things are now known:
  (a) **the Gaussian Doppler spectrum `channel_sim` assumes is wrong** — 4–8× a width-matched
  control on every path, and diffuse rather than a specular line — but it costs this modem
  **nothing measurable**, paired FER difference −0.0020 ± 0.0056 over 48 points, penalty
  bounded under ~0.15 dB (`measured_vs_gaussian_2026-09-19.md`). That *strengthens* the
  published `sim` curves. (b) **the stationarity assumption does not survive contact**: no path
  stayed inside one CCIR band over three hours (equatorial 88.8×, auroral 71.9×, mid-latitude
  26.6×), while *within* a capture the channel is steady. **Stationary over minutes, moving
  tens of times over the hour** — so a profile describes a moment, not a path, and that is
  where rate control lives. (c) **49% of daylight channel-time sits above 0.5 Hz**, where
  `fer_surface.py` stops and the controller falls back to a hard 2757 bps ceiling; whether that
  ceiling protects or costs up to 2× turns on delay spread, which a carrier cannot measure.
  Not yet chased: delay spread (a carrier is one tone) and whether the profiles' *parameters*
  are representative — both the active leg's job (`scripts/run_active_sounding.py`,
  `docs/reference/runbook_active_sounding.md`), gated at `prd_channel_sounding.md` §9.5.
  **Read every figure above post-guard:** nine apparent findings died to their own controls,
  most recently two captures reporting 27.9 and 34.7 Hz *from an empty channel* while clearing
  the presence gate. The guard is a resolution criterion (`fd ≤ gain_fs/10`) and it is
  **partial** — 38% of pure-noise records — so "passed the gate" never means "is a carrier".
- *Answered:* **rate selection on expected goodput** — measured at 512 blocks/point and
  shipped as `RateController(criterion="goodput")`; on the surface regenerated 2026-09-07 under
  the transmit-power convention, 1.67–2.06× the error-free pick on `moderate` (+14…+26 dB@4k)
  and 1.69–2.73× on `good` (+18…+26), and **below those SNRs the error-free rule picks nothing
  at all** — the pre-convention figures were 1.26–1.75× / 1.17–1.40×. The **wide equalizer
  (6/20) adopted** for the good-channel rungs (receiver-only). The gain comes from admitting
  rungs the error-free rule structurally cannot, not from re-ranking the existing ones. The **outer loop** that corrects the seed against
  observed delivery is built too (`RateController.observe`), and it converges on the surface's
  own prediction rather than a fixed target FER, because the goodput criterion has no single
  right error rate. Note what it cannot do: above a rung's waterfall the FER curve flattens, the
  SNR offset stops being identifiable, and the loop correctly rests at zero rather than
  inventing a correction.
- *Answered:* **rung flap at a goodput tie** — where a rung crossover lands on the operating
  point, two rungs tie on goodput and the bang-bang outer-loop offset random-walks across the
  tie, so a selector reading the instantaneous offset swapped rung ~half the frames. The stateful
  selector's smoothed offset fixed it, but the station selects statelessly and never ran it (2026-10-11); deleted
  2026-12-07 (T2). Stateless, the loop revisits an over-priced rung 8-17 of 100 steady turns (`sim`). The OLLA **leak leaves a small
  steady-state bias on a waterfall rung** (~0.06 FER). Slope-gating the leak to remove it was
  tried and reverted — the leak's pull toward zero also damps the offset walk, so gating it
  brings the flap back. The bias is the price of that stability; documented in
  `arq/rate_control.py`. `docs/devlog.md` (2026-08-27).
- *Answered:* **the field station's link-layer telemetry** — the hardcoded 10.0 dB /
  unknown-Doppler report belonged to v0.01/v0.02. Station v0.03 reports the measured SNR@4k
  (NaN windows carry no measurement) and the `DopplerTracker` estimate once it warms up
  (~15 frames), falling back to the CONNECT-negotiated operand before that. **Reopened 2026-11-14:** the T/2 default
  (since 2026-09-13) fed the tracker nothing, so no estimate ever came (`stack-sim`, ARCHITECTURE §3 "Gaps").

- *Answered:* **equalizer span at the station** — the `n_taps=2` pin belonged to the retired
  v0.01/v0.02 `TurboLink`. Station v0.03 flew 12 taps by default from the 2026-09-13 owner gate
  until the 2026-09-27 one reversed it: on the real coherent captures 12 taps at T/2 lost 12/0
  frames to 6 (`adaptive_alignment_2026-09-27.md` leg 2) and was the worst arm on every sky
  flight that day, so the station is back on the ladder's 6 with `--taps 12` as the opt-in for
  the FTX-1F receive case. Spacing and span are different levers: on real captures T/2 decodes
  rungs the symbol-spaced receiver misses at any span.

- *Answered:* **T/2 needs no QAM PHY port, and is the station default since 2026-09-13.** The
  equalizer core is signature-compatible with the symbol-spaced one, so `TurboLink.demodulate_fs`
  is receiver-only and interoperates. On the flying BPSK r1/2 waveform it does not pay — 1.44×
  better pre-FEC at a half-symbol echo, 0.61–0.91× worse elsewhere, post-FEC a wash — and it
  shipped default off on that basis. Real-radio evidence reversed the default: two of three bench
  radios need T/2 somewhere and a station cannot choose what the far end transmits, so the owner
  gate made `--t2` `default=True` (`--no-t2` disables) and `frac_spaced_rx` became a `required`
  reachability row. `AdaptiveLink`'s constructor default stays `False`, so sims, tests and the
  published corpus are unchanged. The known cost, and the reason `--no-t2` exists: −26 paired on
  `ccir_moderate` fading (p<0.0001, `sim`), never yet checked against a real ionospheric path.
  Its unpriced cost, found 2026-11-14: it fed the Doppler tracker nothing (above). `bench_results/frac_spaced_station.md`.
- *Answered:* **sample-clock offset is a non-problem to ≤50 ppm/pair** at the airtime cap — per-frame re-anchoring absorbs it (cliff ~100 ppm/pair); `OTALink.receive_burst` re-anchors each frame and reports `info.clock_ppm`, measured `docs/reference/adversarial_review_2026-08-29.md`.
- *Answered:* **rate-control bootstrap on the deepest rung** — `arq.phy.selectable_rungs` bounds
  session rungs by mode-scoped frame airtime (15 s coherent/floor, 64 s crawl) and
  `session_rungs` puts the coherent anchor first, so a session opens on rung 3.
  `docs/reference/prd_turn_protocol.md` §9.
- *Answered:* **ladder vs deployed BPSK framing (~16%)** — the 693.5 bps `TurboLink` was
  v0.01/v0.02; v0.03 builds rung 3 through `RungLink`. **Both figures are 2400 Bd and the
  ladder narrowed to 2000 on 2026-09-21**: the same pair now reads **577.9 against 669.4**,
  and rung 3's declared `info_bps` is **669.4**, not the 803 its *name* still says. The gap
  is a framing ratio and survives the narrowing; the absolute numbers do not. The rung names
  were not updated and are all stale by exactly 1.2× (WS-P P5).
- *Answered:* interleaver depth vs Doppler → size to span ≥ ~4 coherence times (`scripts/run_interleaver_depth.py`); LDPC = 802.11n rate-1/2 for the turbo loop, purpose-built QC-LDPC for the high-rate ceiling.
