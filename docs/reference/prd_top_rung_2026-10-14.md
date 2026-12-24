# PRD — the dense-QAM top rung (BACKLOG T-qam, top goal 2)

**Status: reopened 2026-10-14 — the path to land it (§7), step 1 done.** The first landing falsifier fired as written (`good` 20 kB 0.78× at +20 dB, 0.90× at +22; [record](../bench_results/top_rung_2026-10-14.md)); the owner chose the root-cause path over landing with a margin. Rung 27 is not on the ladder.
Owner go 2026-10-14 to build ("let's make that"; `DECISIONS.md` "Ladder first, then freeze"). The go covers building; the rung
lands only if §5's falsifier passes, as rung 26 did ([record](../bench_results/rung26_deep_data_2026-10-14.md)).

## 1. The problem, measured

The ladder tops out at rung 0: 16-QAM r3/4, 4628.6 bps `info_bps`, FER ≤ 0.10 from +17.9 dB@4k on
`good` (its station-chain row, `passband-sim`). The incumbents' top levels are faster: VARA HF L11
7536 bps, PACTOR-4 SL10 5512.5 bps net at about +17 dB AWGN, MIL-STD-188-110C WF10 9600 bps
([`prior_art_phy.md`](prior_art_phy.md) §1.2, §1.3, §15).

What this repo already measured (records not re-derived here):
* On today's T/2 receiver 64-QAM r5/6 on rung 0's frame is +48% over rung 0 on AWGN and +18…+27%
  on `good` from +24 dB, over a 0.14–0.20 FER fade-outage floor; r2/3 is cleaner
  ([`qam_top_2026-10-10.md`](../bench_results/qam_top_2026-10-10.md), `passband-sim`).
* A 4× codeword (n = 7776) takes 64-QAM r2/3's `moderate` crossing from +26.6 to +22.6 dB and
  leaves `good` at +24.3 ([`g1_chain_diversity_rungs23_2026-10-10.md`](../bench_results/g1_chain_diversity_rungs23_2026-10-10.md)).
* Priced as sessions on the faithful channel, that 4× arm delivered 20 kB 1.30–1.60× faster from
  +20 dB, and 3 kB 0.82× at +24 dB, the one losing cell (8 seeds, burst 16, `sim`;
  [`qam_protosim_chain_2026-10-11.md`](../bench_results/qam_protosim_chain_2026-10-11.md)). A 3 kB
  message is two 5184-bit frames there, so one loss at FER ≈ 0.12 costs a whole turn.
  Payload-aware selection fired its falsifier ([PRD](prd_payload_aware_selection_2026-10-11.md));
  the turn price (C-turn) waits on the bench and is not changed here.

## 2. Research — the baseline copied and the improvement

| incumbent | top level | rate | threshold | source class |
|---|---|---|---|---|
| MIL-STD-188-110C App D WF10 | 2400 Bd serial tone, 64-QAM, r3/4 | 9600 bps | +19.75 dB@4k, AWGN, BER 1e-5 | `their-spec` |
| PACTOR-4 SL10 | 1800 Bd single carrier, 32-QAM, turbo r5/6, blocks to 20 700 bits | 5512.5 bps | about +17 dB, AWGN | `their-spec` |
| VARA HF L11 | OFDM, turbo | 7536 bps | none published | `their-spec` |
| Mercury QAM16C2 | OFDM 16-QAM, LDPC (16200, 9720) | 3100 bps | +7.45 AWGN / +14.45 MPP dB@4k | `their-spec` |

**Baseline copied:** WF10's step. A single-carrier serial-tone ladder reaches its top level by
raising constellation density on the same symbol rate and frame, and the code rate trades the
SNR back. The codeword is the length the incumbents fly at the top (Mercury 16 200, PACTOR-4 up
to 20 700 bits), through the 4× QC lift rungs 23–25 already fly (n = 7776, `"<rate>@z324"`).
Concretely: rung 0's 2000 Bd frame, lean pilots (12 per 96), receiver and Doppler gate, with
64-QAM and a 4× code.

**Improvement over the baseline:** the iterative turbo equalizer on the dense frame (WF10 runs a
DFE), and selection by measured goodput on the rung's own station-chain row instead of an SNR
threshold. Nothing else is new.

**Why 64-QAM before 32-QAM.** 64-QAM r2/3 carries 4.0 information bits per symbol, the same as
32-QAM r4/5, and 64-QAM r3/4 carries 4.5. The code rate already spans 32-QAM's rates on
constellation code that exists and is tested. A 32-QAM cross constellation is new code with its
own numerical tests; it is optional Step 0b, run only if 64-QAM r2/3 at 4× fails Step 0.

## 3. The solution and its cost

One appended rung, `rate_idx` 27; nothing renumbers (the v5 freeze renumbers later, `BACKLOG.md`
L-freeze). Doppler-gated at 0.15 Hz like rung 0, chain-priced (`fer_key = None`) on its own
256-block row, `goodput_only` like rung 0 (no error-free floor is expected), declared floor = the
measured `good` crossing of that row (ladder programme B).

Costs, named:
* **A new block size** (5184 bits at r2/3). Leaving the rung re-cuts the unsent payload
  (`TurnSession.rechunk`), as rungs 23–25 (3888) already do.
* **Short transfers.** The 2026-10-11 0.82× at 3 kB / +24 dB is the case to beat (§5).
* **Delay spread.** It keeps rung 0's receiver, which has no long-delay fit (rung 0's r3/4 code
  fails a 3–4 ms two-path even with a genie channel; dense constellations measured worse with the
  fit, `qam_top_2026-10-10.md`). On two paths 2.8 ms apart at +30 dB rung 0 lost 0.83 of frames and
  64-QAM r2/3 0.91. The selector cannot see delay spread; OLLA is the guard, as for rung 0.
* **Sound-card EVM.** On the 2026-08-20 two-Pi bench, 64-QAM r2/3 failed at BER 0.11–0.14 on $3 USB
  codecs, a phase-noise limit (`audio_bench_2026-08-20.md`, `sound-card`). The station's rigs have
  never carried 64-QAM. The parked `hardware_class` gate stays parked (marking the rung `"clean"`
  would make it unreachable); an RF-bench loopback on the IC-7300 and FTX-1F comes before any
  on-air claim.
* **Receive CPU** per frame rises with the 4× code (G4, the Pi). Step 0 records CPU per cell.

## 4. Step 0 — the arms through the chain, falsifier written 2026-10-14 before the run

`scripts/run_top_rung_step0.py`, `passband-sim`. Arms: rung 0 (control) and 64-QAM r2/3, r3/4, r5/6
at the 4× lift on rung 0's frame, injected in-process exactly as the rung would land. Channels
`good` and `moderate`, +16…+30 dB@4k in 2 dB steps, 128 blocks per cell on the chain generator's
own block builder and seeds (`run_surface_through_chain.chain_audio`). Each block is decoded twice
on the same audio: the station's T/2 receiver (the falsifier's arm) and the bare `RungLink`, the
receiver every row in `arq/fer_surface_chain.py` was measured with (a diagnostic for §5).

Known-good checks, before any cell is read: every arm decodes 8/8 at +30 dB AWGN on both receivers;
rung 0's bare decode reproduces the stored chain records (`surface_through_chain_opt3.jsonl`)
block for block, or the difference is explained first.

Delivered rate = k / one frame's own measured airtime (a 2-frame burst's audio less a 1-frame
burst's) × (1 − FER). The 16-frame-burst airtime is recorded beside it.

**Falsifier.** An arm proceeds only if both hold on `good`, T/2 receiver:
* its sustained FER ≤ 0.10 crossing (`arq.rate_control.fer_crossing_db` over +16…+30) is at or
  below +26.0 dB, and
* its delivered rate is ≥ 1.15× rung 0's in the same cell at some SNR at or below +28 dB.

The best surviving arm is the survivor with the highest delivered rate summed over the `good`
cells +20…+30 dB. If none survives and r2/3 is among the failures, Step 0b (32-QAM) may run with its
own falsifier written first; otherwise T-qam is falsified.

## 5. Pricing in sessions — the landing falsifier, written 2026-10-14 before the run

The best arm's chain rows, measured in the module's convention: the generator's arm C (bare
`RungLink`), 256 blocks, its grid −2…+26 dB, `good` / `moderate` / `awgn`, written in the
generator's record format so the landing commit emits them unchanged. Its declared floor is that
row's `good` crossing.

`scripts/run_top_rung_protosim.py`, `sim`: arms *without* (today's `session_rungs()`) and *with*
(the rung appended at 27 and its rows injected), 16 paired seeds, `fer_source = "chain"` on every
scenario. Scenarios: the standing matrix, the deep fades, and the QAM cells: `good` (Doppler known,
0.1 Hz) and `moderate` (0.5 Hz) at +16…+30 dB in 2 dB steps, 3 kB and 20 kB, burst cap 16 (the
station's `max_burst_frames`).

**Landing falsifier.** The rung lands only if all three hold:
* median goodput ≥ 1.2× in at least two `good` 20 kB cells at +20…+30 dB;
* no scenario below 0.95× median goodput (the bar the 2026-10-11 3 kB / +24 dB cell failed);
* zero invariant violations.

If only short-transfer cells fire, the result is reported with its options (for example a
stricter selection point for the top rung, or a 2× lift) as a proposal with numbers. The selector
is not tuned to protosim to make it pass.

If it lands: the rung appended (`arq/rate_control.py`), its rows emitted (`arq/fer_surface_chain.py`),
a reachability row, its −26 dB bandwidth through `run_ladder_profile.py` (G2: ≤ 2.8 kHz), the
scorecard regenerated, and the owning documents in the same commit. If it fails: a dated record, a
LESSONS dead-end line, and the ladder unchanged.

## 6. Evidence log

* 2026-10-14: PRD and both falsifiers written and committed before any sweep.
* 2026-10-14: Step 0 run (`passband-sim`, rows `results/top_rung_2026-10-14/step0.jsonl`). Known-good:
  8/8 at +30 dB AWGN on every arm and receiver; rung 0's bare decode matches the stored chain
  records on all 1536 blocks. On `good`, T/2: r2/3 crosses at +23.20 dB and delivers up to 1.44×
  rung 0, so it proceeds. r3/4 crosses at +26.05 (falsified by 0.05 dB, up to 1.55×). r5/6 crosses at +29.38
  (falsified). T/2 gains about 1 dB on both rung 0 and r2/3 (bare +17.68 / +24.12), so pricing both
  on the bare-receiver rows is like for like. Step 0b (32-QAM) does not run.
* 2026-10-14: §5 run (`sim`, `results/top_rung_2026-10-14/protosim.json`). The landing falsifier
  fires: `good` 20 kB at +20 dB 0.78× and +22 dB 0.90× (< 0.95×). It passes the rest: four `good`
  20 kB cells at 1.60× (+24…+30), zero violations, every other scenario ≥ 1.00×. Rung 27 does not
  land. Traced (seeds 2 and 7): the responder's one-frame control reply rides the commanded top
  rung (a 1.3 s, 5184-bit frame at FER ≈ 0.21 on its row there). A lost reply costs 15–50 s:
  the responder does not answer a repeated burst it already holds, and lost 5184-bit frames
  wait for an acknowledgement before they can be re-cut onto rung 0.
* 2026-10-14, two diagnostics, reading rules written before they ran. Neither can land the rung:
  each only tells the owner what an option is worth.
  * D1 `VARIANT=dack`: the same matrix with `ack_model = "protocol"` (the detected ACK the station
    ships, default since 2026-09-30; protosim's default prices every ACK as a coded frame). If both
    fired cells clear 0.95× and nothing else falls below it, the failure is partly the
    instrument's ACK model, and the option is to re-price on the station's ACK model.
  * D2 `VARIANT=atfloor`: rung 27 selectable only where its own row reads FER ≤ 0.10 (at or above
    its +23.7 dB floor). If every scenario is ≥ 0.95× and the four `good` 20 kB cells keep
    ≥ 1.2×, a top-rung-only selection point is a costed option for a separate owner gate.
* 2026-10-14: D1 reads the same as the default (0.78× / 0.89×), so the loss is not the
  instrument's ACK model. D2 removes it: every scenario ≥ 0.993×, `good` 20 kB 1.60× at +26…+30
  and 1.17× at +24, which misses D2's own "all four ≥ 1.2×" rule. Recorded in
  [`top_rung_2026-10-14.md`](../bench_results/top_rung_2026-10-14.md) with five options for the owner.

## 7. The path to landing (owner 2026-10-14: "do the path properly, in order")

Root causes first, then a fresh landing falsifier. Each step that changes the protocol, a default
or a station behaviour returns to the owner with its PRD and falsifier; steps 3 and 6 need the
radios and are asked for before any keying.

1. **Close the open trace** (ungated). Done 2026-10-14: a defect, not the protocol. The
   full-window receive sized every decode pass at the newest commanded rung, so a crossing
   burst at a faster previous rung never decoded its handoff. That path is the station's
   `--legacy-rx` and the simulator every protosim window runs through. The station's default
   streaming receiver has sized each pass on its own rung since 2026-09-15. Fixed in all three
   through one rule (`AdaptiveLink.slots_for_span`). Seed 7 at `good` +22 dB, 20 kB, with rung 27
   on the ladder: 76.8 s → 26.4 s; today's ladder alone is unchanged (20.3 s).
2. **Keep one-frame control off long-block rungs**: research, PRD and falsifier, then the gate.
   Re-measured on the fixed instrument, control loss is the smallest of three mechanisms; the
   block-size re-cut stall is the largest. Step 2 is now [`prd_block_boundary_2026-10-14.md`](prd_block_boundary_2026-10-14.md).
   Its Step 0: the stall is ladder-wide (36.6% of the −18 dB fade) but not rung 27's +20 dB blocker
   (0.865× with it removed). Owner: C2 Step 0, C1 skipped. C2 parked again: removing the wait buys at
   most 1.136× and costs the −18 dB fade 0.942× ([record](../bench_results/data_unit_stall_2026-10-14.md)).
   Step 2 closes with no protocol change; A1 waits for step 3.
3. **Settle the turn price** (C-turn): bench, radios.
4. **A measured step-up margin for the top level** (Mercury's +5 dB and two clean ACKs).
5. **True rows at the top**: extend the chain grid to +30 dB and measure on the station's T/2.
   Owner 2026-10-14: run it while step 3 waits for the bench. It measures only; adopting new rows
   for pricing is a separate gate (the reading rules below). Done 2026-10-15
   ([record](../bench_results/top_rows_t2_2026-10-15.md)): the own-regime T/2 shifts spread 1.23 dB, so
   the T/2 surface goes to the owner; rung 3's `good` row is 0.76 dB stale (carried from before the
   long-delay fit reached it); rung 27 reads 0.012–0.016 at +28 / +30 dB on T/2. Owner 2026-10-15: the
   pricing PRD, falsifier first ([`prd_t2_pricing_2026-10-15.md`](prd_t2_pricing_2026-10-15.md)).
6. **The analogue path**: an RF-bench loopback of 64-QAM on the IC-7300 and FTX-1F (radios).
7. **A fresh landing falsifier**, written first, 32 seeds, both ACK models.

**Re-price on the fixed instrument (diagnostic, reading rule written 2026-10-14 before it ran).**
The §5 matrix again, same 16 seeds, default ACK model, on the fixed simulator. Two readings:
* Today's ladder alone (the `without` arm) against the pre-fix run: any scenario that moves by
  more than 2% means the defect also shaped earlier protosim verdicts, and those are listed.
* If the +20 / +22 dB 20 kB cells clear 0.95× with nothing else below it, the 15–50 s stall was
  mostly the defect. Step 2's premise must then be re-traced on fixed-instrument seeds before
  it is proposed. If they stay below 0.95×, step 2 proceeds on traces from the fixed
  instrument. Either way this run cannot land the rung (step 7 does).

**Step 5, reading rules (written 2026-10-14 before the run).** `scripts/run_top_rows_t2.py`, `passband-sim`:
the selectable coherent rungs 0, 3, 6, 8, 22, 23, 24, 25 and the rung-27 candidate, on `good`,
`moderate` and AWGN, −2…+30 dB@4k, 256 blocks on the campaign seeds. Each block is decoded on the same
audio by the bare receiver (arm C, the convention of every emitted row) and by the station's T/2
receiver (arm Z), so the two pair block for block.
* **Ranking.** If T/2 moves the own-regime crossings unevenly, by a spread of 0.5 dB or more across the
  rungs (largest shift less smallest), pricing on bare rows mis-ranks rungs against the receiver the
  station runs. The T/2 surface then goes to the owner as a pricing change, with a protosim falsifier
  of its own. If the shifts agree within 0.5 dB, the ranking stands and only the top-of-grid
  extension (+28 / +30) is proposed.
* **Staleness.** A rung whose bare re-measure crosses more than 0.5 dB from its emitted row on its own
  regime has a stale row (a receiver default moved since it was measured). It is reported, and
  re-emitting it is the same gate.
* **The top.** The FER each rung reads at +28 / +30 dB on both receivers is recorded; the selector
  today holds every row flat above +26 dB.

**Step 6, the transmit half: falsifier written 2026-10-18 before any keying.** The bench as wired
couples the two rigs at only +3…+8 dB@4k, so a rig-to-rig 64-QAM loop cannot be run. A clean
receiver at the bench, the AirSpy HF+ beside the bench-b (+29 dB in 4 kHz on the IC-7300's tone,
2026-10-18), can judge each rig's TRANSMIT path: codec, rig audio chain and PA. The receive half
waits for a coupling of ≥ +28 dB@4k at a rig receiver.
* Signal: the rung-27 candidate (64-QAM r2/3 at 4×, `2/3@z324` on rung 0's frame, injected
  in-process, never on the wire) and rung 0 as the control. 3 key-downs of 4 frames per arm, per
  transmitter (IC-7300 about 10 W; FTX-1F 3.6 W), at two drive peaks (0.30 and 0.15). 28.580 MHz PKTUSB
  into dummy loads.
* Receiver: the AirSpy IQ, USB-demodulated to 48 kHz audio and decoded offline by the station's T/2
  receiver (`RungLink(..., frac_spaced=True).receive_burst`), bit-exact against the sent frames. The
  capture's SNR is read from the decode.
* **Reading.** A transmitter's analogue path is the 64-QAM wall if rung 0 decodes ≥ 11 of 12 frames
  at a drive and rung 27 decodes ≤ 9 of 12 at the same drive with the capture's SNR ≥ +28 dB@4k. If
  both decode ≥ 11 of 12 at some drive, that transmitter's path carries 64-QAM. If rung 0 also fails,
  or the SNR is below +28 dB, the run is not read for that transmitter.
* It cannot land the rung (step 7 does), and it says nothing about the receive codecs.

* 2026-10-18, step 6 transmit half measured ([record](../bench_results/qam_tx_analogue_2026-10-18.md)): rung 27
  decodes 24/24 bit-exact from each rig on the AirSpy. **Owner 2026-10-18: the IC-7300's half counts as passing.**
  Why the +28 dB condition does not bind a pass: it was written to stop a FAILURE being blamed on the
  transmitter when the capture was too noisy to tell. Its job was to protect the 'wall' verdict. A transmit
  path that distorts 64-QAM cannot be rescued by a lower SNR: noise adds to the EVM the path already has, so
  decoding every frame at +13…+17 dB@4k (below rung 27's +23.2 dB floor on `good`, a fading figure; the
  bench path does not fade) bounds the IC-7300's transmit EVM more tightly than a pass at +28 would. The rule should have read 'the wall verdict needs
  ≥ +28 dB'; it is recorded here, not re-written into the dated record. Both rigs' transmit paths carry
  64-QAM; the receive half is still open.

**Step 4, the measured step-up margin: reading rule written 2026-10-18 before the run** (laptop only; owner
2026-10-18: "do all the laptop-only steps towards the top rung"). `scripts/run_top_rung_protosim.py
VARIANT=margin MARGIN_DB=M`: the candidate is eligible only where its own row reads FER ≤ 0.10 at the measured
SNR minus `M` dB (M = 0 is the 2026-10-14 `atfloor` arm, D2). Arms M = 0, 1, 2, 3 and 5 (Mercury steps up only
after +5 dB and two clean ACKs), 8 paired seeds each on the same matrix, the `without` arm shared.
* A margin qualifies if no scenario falls below 0.95× and there are zero invariant violations.
* Step 4's margin is the qualifying M with the largest minimum ratio over the six `good` 20 kB cells at
  +20…+30 dB. If no M qualifies, step 4 fails: no margin rescues the rung on this instrument.
* It measures only. Landing is step 7, a fresh falsifier at 32 seeds, after the bench's receive half.

**Step 7, the fresh landing falsifier: written 2026-10-18 before any step 7 run.** `run_top_rung_protosim.py`
on the full matrix with the candidate selected under step 4's margin (`VARIANT=margin MARGIN_DB=<step 4's M>`),
32 paired seeds, run once with the default ACK model and once with `ack_model = "protocol"` (the detected ACK).
The rung lands only if, in BOTH runs:
* median goodput is ≥ 1.2× in at least two `good` 20 kB cells at +20…+30 dB@4k;
* no scenario falls below 0.95×;
* there are zero invariant violations.

Step 4's result (2026-10-18, [record](../bench_results/top_rung_margin_2026-10-18.md)): **M = 1 dB**. A pass makes it a landing proposal for the owner, with the bench's receive half (step 6) still to show the
rig codecs carry 64-QAM; a fail leaves the ladder as it is and closes T-qam on this design.

* 2026-10-18, step 7 run ([record](../bench_results/top_rung_landing_2026-10-18.md)): **passes under both ACK models** (`good` 20 kB +26/+28/+30 dB 1.33–1.89×, `moderate` 20 kB 2.08–2.14× from +24 dB, worst scenario 1.000×, 0 violations). A landing proposal for the owner; the bench receive half of step 6 and the calibrated drive stand outside it.
