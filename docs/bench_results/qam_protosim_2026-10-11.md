# Goal 2 in session terms: the turn caps the top; and rung 23 confirmed at the station's burst (2026-10-11)

Dated record; not edited after the fact. Evidence class `sim` (protosim: the deployable's session
code over a replayed PHY), 8 paired seeds per scenario, median goodput (bytes / time to delivery
complete; prose payloads, compressible). Harnesses `scripts/run_qam_rung_protosim.py`,
`scripts/run_g1_codeword_protosim.py`; rows in `results/qam_protosim_2026-10-10/`,
`results/g1_protosim_2026-10-10/` (git-ignored). Top goals 1 and 2.

## 1. A 64-QAM r2/3 top rung

Appended in-process on rung 0's frame and receiver, Doppler-gated like rung 0, priced on a chain
row built from the measured 128-block T/2 cells (`g1_chain_diversity_rungs23_2026-10-10.md`).
Scenarios `good`, Doppler 0.1 Hz, +16…+30 dB@4k. Falsifier (written first): ≥ 10% more median
goodput in at least one scenario at ≥ +24 dB, none ≥ 10% worse.

| arm | +26…+30 dB, 3 kB | +26…+30 dB, 20 kB | +24 dB, 20 kB | +20 dB |
|---|---|---|---|---|
| 64-QAM r2/3 (shipped code), burst 16 | 1.04× | 1.05–1.09× | 1.00× | 1.00× (never flown) |
| 64-QAM r2/3 × 4 code (k = 5184), burst 16 | 1.05× | **1.86×** | 1.30× | **0.13–0.15×** |

(Burst 8 reads the same to ±0.03.) **Both arms fire the falsifier**: the shipped-code rung tops
at +9%; the 4× arm reaches +86% at the top but collapses at +20 dB, where the selector buys it
and its sessions cannot deliver.

**The turn caps the top.** At +28 dB the controller prices 64-QAM r2/3 only 2.7% over rung 0
(3223 vs 3139 bps) though its raw rate is +26% and its FER 0.03: a burst is a handful of
0.2–0.3 s frames, so the turn's fixed overhead (turnaround, acknowledgement) dominates and a
faster constellation barely moves delivered throughput. More bits per turn (a longer codeword)
is what pays at the top (§1, +86% at 20 kB). Why the 4× arm collapses at +20 dB is open: it is
**not** the 16-frame burst price (§3: its 0.8 s frames fit 16 per key-down, and pricing the real
burst leaves the collapse identical to the decimal). A hypothesis to test: its block (5184) is
unique on the ladder, so every rate change forces a block-size retarget.

A harness defect caught and fixed before any number was read: the first run passed a `rungs`
override sorted by index, which made rung 0 the anchor and cold-start rung, so the 64-QAM arms
read +17…+31% at +16/+20 dB where their top rung never flew. Rerun without the override
(`session_rungs()` already carries the appended rung): identical at +16 dB, as it must be.

## 2. Rung 23 against rung 4, at both burst caps

`scripts/run_g1_codeword_protosim.py` rewritten as the ladder-level A/B (rung 4 selectable and 23
retired, against the shipped ladder): the first version swapped rung 4 in place and, once rung 4
was retired, measured nothing (every arm identical). Protosim's `Scenario.max_burst` defaults
to 8 with no recorded reason; the station's `--max-burst` defaults to 16.

| `good`, Doppler 0.1 Hz | burst 8 | burst 16 |
|---|---|---|
| +2 dB, 3 kB / 20 kB | 1.63× / 2.59× | 1.40× / 1.68× |
| +4…+6 dB | 1.77–2.12× | 1.73–2.29× |
| +8…+10 dB | 1.30–1.41× | 1.08–1.35× |
| +12 dB | 0.99–1.00× | 1.00–1.02× |

The inherited falsifier passes at both caps (≥ 10% better in most scenarios, none worse), and
sessions end the same or sooner. Rung 23 stands on the deployable's real burst size.

## 3. C-burst: price each coherent rung at the burst it can key — falsified

Candidate: `RateController.burst_fit_keydown`, pricing `min(burst_frames, 15 s // frame seconds)`
(rung 23 6, rung 22 5, rung 8 10; the short-frame rungs keep 16) instead of 16 for every rung.
Falsifiers written before the run: (a) any scenario ≥ 10% worse; (b) the 4× 64-QAM collapse at
+20 dB not recovered to ≥ 0.9×; (c) rung 23 no longer ≥ 10% over rung 4 anywhere on `good`.

* **(a) fired.** The 23-scenario C-disp matrix read 1.00× throughout; rung 23's regime got worse:
  +2 dB 0.63× (burst 8) / 0.66–0.88× (burst 16), +10 dB 0.76–0.80× (burst 8). The 16-frame price
  picks better there, so it is not simply flattering long frames: the turn model likely
  under-charges something long frames save (a hypothesis).
* **(b) untouched** (identical to the decimal), see §1. **(c) passed** (1.10–2.29×).

The candidate code (controller field, protosim field, harness) was deleted, as falsified code is.
