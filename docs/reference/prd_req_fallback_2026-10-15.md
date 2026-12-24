# PRD — the long-delay fit as a fallback, not the first pass (R-eq follow-up)

**Status: Step 0 done 2026-10-15 — parked on CPU (criterion 3); the shipped fit stays. Rung 22 alone
re-tested on fresh seeds from 2026-10-17 (owner, §5).** Owner
decision 2026-10-15 (`DECISIONS.md`): research the long-delay fit as a fallback on rungs 3, 6 and 22,
Step 0 first. Parent: [`prd_req_long_delay_2026-10-10.md`](prd_req_long_delay_2026-10-10.md).

## 1. The problem, measured

The long-delay decision-directed fit (R-eq, default since 2026-10-10; the 6 ms span since 2026-10-13)
equalizes a second path up to about 6 ms. On two equal paths 2.8 / 4.2 / 6 ms apart it took rungs 3, 6, 8
and 22 to FER ≤ 0.03 from +20 dB@4k, where they had read 0.14–0.62 (`req_long_delay_2026-10-10.md`,
`req_6ms_2026-10-12.md`; `passband-sim`). Its regression check measured `moderate` crossings only.
On a calm path it costs ([`top_rows_t2_2026-10-15.md`](../bench_results/top_rows_t2_2026-10-15.md),
paired on the same audio, bare receiver):
* rung 3 on `good`, its own regime: FER ≤ 0.10 from +10.05 dB with the fit, +9.29 without (2 won /
  28 lost); the span (4.2 or 6 ms) makes no difference;
* rungs 6 and 22 on `good`: +0.65 / +0.52 dB from their pre-fit rows (outside their own regime).

## 2. Research — the baseline and the improvement

* **Baseline copied: this repo's CRC-arbitrated fallback decode.** The tap-lead fallback (owner gate 11,
  2026-09-28) runs the shipped pass first and list-decodes the alternatives only when it fails. The
  robust DD retry (default 2026-10-13) does the same on the split-baud rungs. Both keep every frame the
  first pass decodes bit for bit and add frames, at receive CPU paid only on failures.
* **Improvement:** keep both of R-eq's halves. Decode with the plain fit first (the calm-path receiver);
  run the long-delay fit only when that decode fails. Receiver-only, no wire change, either end alone.
* **Cost:**
  * a second decode on every frame the plain fit loses, the full cost at the waterfall;
  * one more CRC acceptance per failed frame (a CRC-16 false accept is ~1.5e-5 a try);
  * on a long-delay path the plain pass is spent before the decode that works.

## 3. Step 0 and its falsifier, written 2026-10-15 before the run

`scripts/run_req_fallback.py`, `passband-sim`, the station's T/2 receiver. Rungs 3, 6 and 22; three
receivers on the same audio:
* **shipped**: the 6 ms fit, as today;
* **plain**: the fit off, R-eq's `DDOFF` receiver;
* **fallback**: plain first, then shipped on a failure.
The fallback succeeds if either does; its CPU is plain's, plus shipped's on the frames plain lost.

Channels:
* `good` and `moderate` through the chain generator's `chain_audio`, 256 blocks on the campaign seeds,
  across each rung's waterfall;
* two equal paths 2.8 / 4.2 / 6 ms apart (R-eq's delay set, `run_coherent_dispersion_sweep.profiles`
  with `SPLIT`), 64 blocks at +20 / +30 dB.

**The fallback goes to the owner as a receiver default** only if all three hold:
* on each rung's own regime and on `good`, the fallback's crossing is within 0.2 dB of the better
  single receiver;
* on every delay cell its FER is at most the shipped fit's + 0.02;
* its median receive CPU over the `good` / `moderate` cells within ±2 dB of each rung's floor is at
  most 1.5× the shipped receiver's.

If any fails, it is parked with its numbers, and the shipped fit stays.

**Reported, not gated:** the fallback's CPU on the delay set against shipped's. There the plain
decode fails slowly before the fit runs; a harness check on rung 6 at 6 ms, +30 dB, 16 blocks, read
5.9×. That is the price a dispersive path would charge a Pi (G4), and it goes to the owner beside
the gain.

## 4. Evidence log

* 2026-10-15: Step 0 run ([record](../bench_results/req_fallback_2026-10-15.md), `passband-sim`, T/2,
  58 cells). The known-good check passed: the shipped cells reproduce step 5's T/2 arm block for block.
  * (1) The crossings hold: the fallback is never worse than the better single receiver.
  * (2) The delay cells hold: the fallback equals the shipped fit in every cell.
  * (3) **CPU fails.** Rungs 3 and 6 read 1.51–1.83× the shipped receiver near their floors; rung 22
    reads 1.23–1.33×.
  Parked, and the shipped fit stays. On the delay set (reported) the fallback costs 3.78× on rung 3
  and 7.16× on rung 6.
* The run also shows that §1's motivating cost belongs to the bare receiver. On the T/2 receiver the
  fit costs rung 3 nothing on `good` (+9.09 with it, +9.14 without).
* On rung 22 the fit costs 0.42 / 0.61 dB on `good` / `moderate` (paired 48 / 0 and 55 / 0). It buys
  5 of 384 delay blocks. A rung-22-only fallback passes all three criteria on these numbers, but it is
  a subset chosen after the data: an observation for the owner, not a proposal.

## 5. R-eq-22: rung 22 alone, on fresh seeds (owner GO 2026-10-17)

The Step 0 left one post-hoc observation: on rung 22 the fit costs 0.42 / 0.61 dB on `good` / `moderate`
(paired 48 / 0 and 55 / 0) and buys 5 of 384 delay blocks, and a rung-22-only fallback met all three
criteria on those numbers. A subset chosen after the data is not a result, so it is re-tested on fresh
seeds, with the fit off as a second candidate: on rung 22 plain alone cost 0.64–0.70× the shipped CPU.

**Run** (`scripts/run_req_fallback.py`, `RUNGS=22`, `BLOCK_OFFSET=50000`): the same three receivers on
the same audio; `good` and `moderate` at −6…+4 dB@4k in 1 dB steps, 256 blocks a cell; the delay set
(2.8 / 4.2 / 6 ms, +20 / +30 dB) at 128 blocks a cell. Block indices start at 50 000, so no block
repeats a 2026-10-15 seed. Known-good first: rung 22 on `moderate` at −2 dB with the original block
indices must reproduce the 2026-10-15 row block for block.

**Falsifier, written 2026-10-17 before the run.** In this order:
1. **The fit off** goes to the owner as rung 22's receiver if:
   * its crossing on `good` and on `moderate` is within 0.2 dB of the better of shipped and fallback;
   * over the whole delay set it decodes at most 2% fewer blocks than the shipped fit (at most 15 of
     768), and no delay cell's FER exceeds shipped's by more than 0.05.
2. Otherwise **the fallback** goes to the owner if it meets §3's three criteria on these seeds: crossings
   within 0.2 dB of the better single receiver on `good` and `moderate`; every delay cell's FER at most
   shipped's + 0.02; median CPU within ±2 dB of the floor at most 1.5× shipped's.
3. Otherwise the shipped fit stays on rung 22.

The fit off comes first because it is the cheaper receiver on a Pi (G4) and the simpler one; the fallback
is worth its CPU only if the fit's delay blocks are more than about 2% of a dispersive path's traffic.

**Evidence, 2026-10-17** ([record](../bench_results/req_eq22_2026-10-17.md), `passband-sim`, fresh seeds,
known-good reproduced). The fit off on rung 22: −1.26 / −2.58 dB on `good` / `moderate` against the
shipped −0.96 / −2.20 (paired 73 / 0, 99 / 0), 9 of 768 delay blocks fewer (1.2%), 0.64–0.79× CPU.
Rule 1 holds, so the fit off is rung 22's receiver; landed the same day (owner: "follow your recs").

