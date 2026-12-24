# A mid-ladder rung on the crawl family's acquisition — PASSES its kill gate

**Evidence class:** `passband-sim` (real generated audio, `channel_sim` Watterson
`ccir_moderate`, **own acquisition — never genie**, deployed robust `fs = 4000`).
**Date:** 2026-09-22. **Gate:** taken by the owner 2026-09-22
(`docs/reference/prd_midladder_split_acq_2026-09-22.md` §5).
**Harness:** `scripts/run_midladder_split_acq.py` (legs `sanity` / `sweep` / `bandwidth` /
`keydown` / `burst` / `paste`); raw rows in `results/midladder_split_acq_*.json`.

## The verdict, first line

**Yes.** One configuration clears every clause of the kill gate:

| | winner |
|---|---|
| waveform | split-baud **L192 `m=2` preamble, unchanged** + `k9_r13` (rate-1/3, K=9) payload at **`payload_m` = 8** |
| payload baud / repeat / block | 57.143 Bd, R1, `message_len` 972 |
| **info rate** | **56.68 bps** (gate: ≥ 54) |
| **floor** | **−10.0 dB@4k** on `ccir_moderate` (gate: ≤ −10) |
| **FER at the floor** | **0.070** (gate: ≤ 0.10) |
| **seeds at the winning point** | **128** (gate: ≥ 100) |
| acquisition | **own**, detection **1.000** at every swept SNR |
| frame airtime | 25.51 s (cap `MAX_ROBUST_FRAME_AIRTIME_S` = 64.0) |
| occupied bandwidth | **1943 Hz at −26 dB** (FCC §97.307 limit 2800; coherent family 2648) |
| delivered bits per key-down | **38.10 bps**, **5.80×** rung 16's 6.57 |

Against rung 16 in the band this was built for: **3.69× the info rate** (56.68 vs 15.38)
and **5.80× the delivered bits per key-down**, at a floor one dB *shallower* than rung 16's
declared −11. This is a mid-ladder rung, not a replacement for the crawl — rung 16 still
owns −11…−12 and rungs 17/18 own −17/−20.

## Sanity first — the known-good input

`--leg sanity`, **114 candidates × 32 seeds at +10 dB@4k: FER 0.000 on every one**
(`results/midladder_split_acq_sanity.json`, `all_error_free: true`). No number below is
reported from a harness that has not decoded a known-good input.

## The winner's curve (128 seeds/point, `ccir_moderate`, own acquisition)

| SNR@4k | −6 | −7 | −8 | −9 | **−10** | −11 | −12 |
|---|---|---|---|---|---|---|---|
| FER | 0.000 | 0.000 | 0.000 | 0.016 | **0.070** | 0.312 | 0.750 |
| detection | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 |

**Detection is 1.000 three dB below the payload's floor.** The PRD's premise (§2.3) is
confirmed at this rate as it was at the crawl rates: the preamble is acquisition-rich and
the payload is the sole limiter. That is the opposite of the three families that died here
before, every one of which was acquisition-bound.

## The sweep (32 seeds/point, 114 candidates, 4 SNRs, 14 592 trials)

`--leg sweep`, paired seeds across arms — arm *i* and arm *j* see the same message and the
same fade at every point. Full table in `results/midladder_split_acq_sweep.json`; the
frontier at −10 dB@4k:

| candidate | info bps | airtime s | FER −9 | FER −10 | FER −11 | FER −12 |
|---|---|---|---|---|---|---|
| `k9_r13-b57.1429-m8-k384-R1` | 56.0 | 15.2 | 0.000 | **0.094** | 0.250 | 0.406 |
| `k9_r12-b80-m8-k972-R2` | 59.5 | 24.7 | 0.000 | 0.125 | 0.656 | 0.781 |
| `k11_r12-b40-m8-k972-R1` | 59.4 | 24.7 | 0.000 | 0.125 | 0.500 | 0.781 |
| `k11_r12-b80-m8-k972-R2` | 59.4 | 24.7 | 0.000 | 0.125 | 0.500 | 0.844 |
| `k9_r13-b57.1429-m8-k972-R1` | 56.7 | 25.5 | 0.031 | 0.125 | 0.250 | 0.719 |
| `k9_r13-b66.6667-m8-k384-R1` | 65.3 | 14.2 | 0.062 | 0.156 | 0.406 | 0.750 |

**Read the 32-seed column as a screen, not a result, and this run is why.** Confirmed at
128 seeds the order inverts: the b57.1429/k384 arm rose 0.094 → **0.117** (misses the gate)
while the b57.1429/**k972** arm fell 0.125 → **0.070** (clears it). Four of 32 is one seed
from three of 32. The same lesson rung 17's boundary-fragile −17 taught in
`robust_crawl_floor_confirm.md`.

### The 128-seed confirmation, all six shortlisted arms

| candidate | info bps | FER −9 | **FER −10** | FER −11 | FER −12 | gate |
|---|---|---|---|---|---|---|
| **`k9_r13-b57.1429-m8-k972-R1`** | **56.7** | 0.016 | **0.070** | 0.312 | 0.750 | **PASS** |
| `k9_r13-b57.1429-m8-k384-R1` | 56.0 | 0.031 | 0.117 | 0.336 | 0.547 | miss |
| `k11_r12-b80-m8-k972-R2` | 59.4 | 0.023 | 0.141 | 0.555 | 0.852 | miss |
| `k11_r12-b40-m8-k972-R1` | 59.4 | 0.023 | 0.156 | 0.531 | 0.805 | miss |
| `k9_r12-b80-m8-k972-R2` | 59.5 | 0.023 | 0.188 | 0.656 | 0.859 | miss |
| `k9_r13-b66.6667-m8-k384-R1` | 65.3 | 0.102 | 0.219 | 0.422 | 0.711 | miss |

The frontier is real and it is steep: **+8.6 bps (56.7 → 65.3) costs the gate.** 54–57 bps
is what this band supports at FER ≤ 0.10, not 60+.

## What actually moved the floor — and it is not what the brief's knob list predicted

The four knobs the PRD names (`payload_baud`, `repeat`, `conv_code`, `message_len`) are
**bounded by the shipped tone geometry and cannot reach the gate on their own.** Two walls,
both geometry:

* Non-coherent M-FSK tones are orthogonal only for `tone_spacing ≥ baud`
  (`modem/fsk_floor.py`). The shipped spacing is 120 Hz, so a **binary** payload caps at
  ≈120 Bd — ≈60 bps with a rate-1/2 code, and nothing lower-rate reaches 54 bps at all.
* At `fs = 4000`, `m` tones from `f0 = 300` at 120 Hz spacing reach `300 + 120·(m−1)`, so
  the payload order caps at **m = 8** (top tone 1140 Hz; m = 16 would sit at 2100, past
  Nyquist).

Measured, all six binary-payload candidates in the 54–100 bps window on
`ccir_moderate` — the best of them:

| candidate (m=2) | info bps | FER −9 | FER −10 | FER −11 |
|---|---|---|---|---|
| `k7_r12-b114.286-m2-k384-R1` | 56.3 | 0.688 | 0.844 | 0.938 |
| `k9_r12-b114.286-m2-k384-R1` | 56.0 | 0.594 | 0.875 | 0.906 |

**A binary payload at 56 bps is nowhere near −10 dB.** So one source change was needed, and
it is deliberately the narrowest one available.

### `SplitBaudConfig.payload_m` — the payload's order, decoupled from the preamble's

`NoncoherentFSK` has always been M-ary ("M-ary is the natural throughput extension (BICM…)
and is a parameter hook", `modem/fsk_floor.py`) and floor rungs 9–15 fly `m=4`/`m=8`
today. What did not exist was a way to raise the **payload's** order without raising the
**preamble's**, because `SplitBaudConfig.m` fed both. `payload_m` (default `None` = `m`)
splits them.

**Saying it loudly, as the brief asked: this touches the payload's modulation order, and
nothing else. The acquisition is bit-identical.** Asserted, not claimed —
`modem/tests/test_split_baud.py` holds that (a) all three shipped rungs emit byte-for-byte
the same burst as before at both `fs` values, and (b) at `payload_m` ∈ {2, 4, 8} the
preamble's order, effective baud, sample count, pattern, tones and drift-free timing grid
are unchanged. No new acquisition, no new modulation, no new code: `NoncoherentFSK`,
`ConvFloorLink`, `FSKAcquirer` and `STANDARD_POLYS` are all consumed as they stand.

### The mechanism, measured in a controlled arm

`--leg sweep` on three candidates that are **identical in code, block, info rate and
airtime** and differ only in payload order — `k9_r12`, `message_len` 384, **55.98 bps in
all three, airtime 15.22–15.24 s**, the baud falling as the order rises (128 seeds/point):

| payload order | payload baud | FER −4 | FER −6 | FER −8 | FER −10 | floor (FER ≤ 0.10) |
|---|---|---|---|---|---|---|
| m = 2 | 114.286 | 0.055 | 0.211 | 0.578 | 0.922 | **−4 dB@4k** |
| m = 4 | 57.143 | 0.000 | 0.008 | 0.047 | 0.375 | **−8 dB@4k** |
| m = 8 | 38.095 | 0.000 | 0.000 | 0.016 | 0.125 | **−8 dB@4k** (0.016 at −8 vs m=4's 0.047) |

**m = 2 → m = 4 is worth 4 dB of floor at 56.0 bps on `ccir_moderate`**, and m = 4 → m = 8
roughly another 1 dB read off the FER at a fixed SNR (−10: 0.375 → 0.125). The mechanism is
per-symbol energy, not cleverness: at a fixed info rate, m = 8 at baud B/3 carries the same
bits as m = 2 at baud B while giving each non-coherent square-law decision **three times the
symbol energy**, and a square-law detector's loss grows as Es/N0 falls. It is the same lever
`prd_robust_mode.md` §2.1 found as "payload baud (processing gain)", spent on order instead
of on airtime — which is why it is free here and baud was not.

The winner's remaining ~2 dB over that control comes from rate-1/3 (`k9_r13` over `k9_r12`)
and the longer block: 972 bits at 57.1 Bd spans 17.2 s, ≈ 8.6 fade periods at
`ccir_moderate`'s 0.5 Hz, against 6.8 s (≈ 3.4 periods) for the 384-bit block. **The k972
arm beat the k384 arm by 0.047 FER at −10 dB (0.070 vs 0.117, 128 seeds each), at the cost
of 10.3 s more airtime.**

### For the record — the efficiency axis

| rung | rate | floor | implied Eb/N0 |
|---|---|---|---|
| shipped 16 | 15.38 bps | −11 dB@4k | 13.2 dB |
| shipped 17 | 5.13 | −17 | 11.9 dB |
| shipped 18 | 2.56 | −20 | 11.9 dB |
| **WS-P winner** | **56.68** | **−10** | **8.5 dB** |

The gate asked for 3.4–4.7 dB better Eb/N0 than any shipped crawl rung, and that is
precisely what the order change bought.

## Occupied bandwidth — clears the USA, with margin

`--leg bandwidth`, off the **real generated payload audio**, ≥ 40 000 symbols of continuous
modulation — never one keyed burst (the 2026-09-20 error). Jurisdiction stated, per
CLAUDE.md: the USA measures the **−26 dB** width (47 CFR §97.3(a)(8)) and §97.307 caps data
at **2800 Hz** on 160–10 m.

| waveform | −26 dB | 99% power | −3 dB | PAPR |
|---|---|---|---|---|
| **winner (m=8 payload, top tone 1140 Hz)** | **1943.4 Hz** | 1315.2 | 858.4 | 2.98 dB |
| shipped rung-16 payload (m=2) | 549.8 Hz | 876.0 | 0.0 | 3.02 dB |
| coherent family at 2000 Bd, β 0.35 (reference) | 2648 Hz | — | — | — |

**1943 Hz at −26 dB: legal in the USA with 857 Hz of margin, and 705 Hz narrower than the
coherent ladder it shares a channel with.** The m = 8 tone comb is what widens it (300 →
1140 Hz plus sidelobes), and the order cap at m = 8 is a Nyquist limit at `fs = 4000`, not a
bandwidth one. PAPR is unchanged at ≈3 dB — still effectively constant-envelope, so no extra
transmitter backoff and no IMD re-widening. Measured payload-only because the payload is
what changed; the preamble is the shipped `m=2` L192 at 23.81 Bd and is narrower than
either figure.

## Airtime and delivered bits per key-down

`--leg keydown`. Rung 16 reference: 96 bits in 14.604 s = **6.57 delivered bps/key-down**.

| candidate | info bps | preamble s | payload s | key-down s | delivered bps | ×rung 16 delivered | ≤ 64 s |
|---|---|---|---|---|---|---|---|
| **winner (k972)** | 56.68 | 8.06 | 17.15 | **25.51** | **38.10** | **5.80×** | yes |
| k384 variant | 56.0 | 8.06 | 6.86 | 15.22 | 25.22 | 3.84× | yes |
| `k9_r13-b66.6667-m8-k384-R1` | 65.3 | 8.06 | 5.88 | 14.24 | 26.96 | 4.10× | yes |

**Rate and delivered rate rank differently, which is the whole reason the brief asked for
both.** The 65.3 bps arm is the fastest on info rate and delivers 26.96 bps per key-down;
the 56.7 bps winner delivers 38.10 — **41% more delivered, on 13% less info rate** — because
the fixed 8.06 s preamble is 57% of the short frame's key-down and only 32% of the winner's.
This is the rung-9-vs-crawl-16 lesson reproduced inside one family.

## `max_burst_frames` — decided by measurement, and the answer is 2

`--leg burst`, 96 seeds/point. N payload blocks behind ONE preamble, all decoded from ONE
acquisition (frame *i* begins at `timing + preamble_samples + i·payload_samples`, no
per-frame re-anchor), with a sample-clock-offset arm because that is the only impairment
that **accumulates over a key-down**. FER is reported **per position**, so "does the last
frame decode as well as the first" is answerable rather than averaged away.

At −10 dB@4k, `ccir_moderate`:

| N | key-down s | delivered bps | ppm | FER by position | mean |
|---|---|---|---|---|---|
| 1 | 25.5 | 38.1 | 0 | 0.083 | 0.083 |
| 1 | 25.5 | 38.1 | 50 | 0.125 | 0.125 |
| **2** | **42.7** | **45.6** | **0** | **0.052, 0.083** | **0.068** |
| 2 | 42.7 | 45.6 | 50 | 0.146, 0.323 | 0.234 |
| 3 | 59.8 | 48.8 | 0 | 0.083, 0.073, **0.135** | 0.097 |
| 3 | 59.8 | 48.8 | 50 | 0.146, 0.354, **0.594** | 0.365 |

**Recommendation: `max_burst_frames = 2`.** With a clean clock it is free — mean FER 0.068
across both positions against 0.083 for the single frame on the same 96 seeds — and it buys
**+20% delivered bits per key-down (38.1 → 45.6)** for nothing but 17.2 s more key-down,
still 21 s inside the 64 s cap. N = 3 is where it stops paying: position 3 alone runs 0.135,
over the gate's 0.10, and the mean 0.097 is on the boundary while delivered rises only
45.6 → 48.8.

**The cost, and it is a real one: there is no per-frame re-anchor, so the sample-clock
offset is the binding constraint, and it bites the single frame too.** At 50 ppm — the
offset this repo measured as *clean* for a pair, with the cliff at ~100 —
even N = 1 degrades 0.083 → 0.125, and N = 2 position 2 runs 0.323. The drift at the end of
each block is 5.0 / 8.5 / 11.9 samples against `sps` = 70 (7% / 12% / 17% of a symbol), and
the FER tracks it monotonically. The coherent family already solves exactly this
(`OTALink.receive_burst` re-anchors each frame and reports `info.clock_ppm`); the split-baud
receiver does not, and giving it one — estimating the residual ppm off the decoded first
block and resampling — is the prerequisite for N > 2. **So: ship 2, and treat N ≥ 4 as
gated on per-frame re-anchoring, not on the waveform.**

This is the first robust-family rung for which a multi-frame burst is even arguable. Rungs
16/17/18 are pinned to 1, which is why the burst protocol has never been testable on air.

## Flyable to a KiwiSDR — yes

The measurement loop that would validate this on a real path is a **single key-down,
recorded by a receive-only SDR, decoded offline** — how rungs 16/17/18 got their `real-HF`
evidence on 2026-09-21. Checked:

* **Self-contained.** One key-down is `lead 0.2 s | L192 preamble | 972-bit payload |
  tail 0.1 s`; acquisition, CFO, noise variance and decode all come from that one recording.
  No return path, no handshake, no ARQ state.
* **Key-down length: 25.51 s** (42.66 s for the N = 2 burst), against the 14.6 / 27.1 /
  45.8 s of rungs 16/17/18 — squarely inside what the existing fan-out already records.
* **The preamble is the one that already crossed the ionosphere**, so a failed Kiwi decode
  would isolate to the payload rather than confounding acquisition with it.

The payload has **no `real-HF` evidence whatsoever**, and this note claims none.

## What bounded the result

* **Payload order caps at m = 8** — Nyquist at `fs = 4000`. m = 16 would be another ≈1 dB by
  the trend above, and needs `fs = 8000` (which the SSB chain already runs at). Not swept.
* **Orthogonality caps a binary payload at ≈120 Bd**, which is why m = 2 cannot reach the
  gate at all and `tone_spacing` was left alone (it is shared with the preamble).
* **The rate frontier is steep** — 56.7 bps passes, 65.3 bps runs FER 0.219 at −10.
* **One channel.** `ccir_moderate` only; `good`, `poor` and `flutter` are unswept, and the
  fast-fading regime matters for a `frozenset({"slow","fast"})` rung.
* **No FER surface.** `arq/fer_surface_crawl.py` has no row for this waveform, so the paste
  block below carries `fer_key=None` and the rung would be priced on `snr_floor_db` until
  `scripts/run_crawl_fer_surface.py` is re-run **with it included**.
* **DATA only.** Establishment and close on this rung are unmeasured (PRD §4 item 3), as is
  Chase-on-crawl (the payload carries no channel LLR).

## Ready-to-paste ladder row — NOT applied

Appending to `DEFAULT_LADDER` is a separate owner gate. Regenerate with
`--leg paste --cand k9_r13,57.142857,972,8,1 --floor-db -10`:

```python
    # --- WS-P mid-ladder rung (docs/bench_results/midladder_split_acq_2026-09-22.md).
    # The crawl family's OWN L192 binary preamble (unchanged -- the only component with
    # `real-HF` evidence) in front of an 8-FSK rate-1/3 payload. Appended at 19+:
    # ROBUST_CRAWL_RUNGS is keyed by absolute index and `rate_idx` is append-only.
    # `fer_key=None`: arq/fer_surface_crawl.py has no row for this waveform, so it is
    # priced on `snr_floor_db` until `run_crawl_fer_surface.py` is re-run WITH it.
    OperatingPoint("robust-mid-57bps", "robust", 56.68, -10.0,
                   frozenset({"slow", "fast"}), robust_config=_robust_mid(972),
                   block_bits=972, fer_key=None, frame_airtime_s=25.514,
                   note="split-baud L192 m=2 preamble + k9_r13 payload_m=8 b57.1429 R1; "
                        "-10.0 dB@4k floor at FER<=0.10 (128 seeds, ccir_moderate, own-acq, "
                        "passband-sim); 25.5 s key-down; 38.1 delivered bps/key-down"),
```

Two things integration must do that the paste cannot:

1. **Append at 19, never insert before 16.** `ROBUST_CRAWL_RUNGS` is keyed by **absolute
   rung index** and `rate_idx` is 5-bit append-never-reorder; an insertion renumbers the
   crawl family out from under its own table.
2. **Teach `modem.split_baud.rung_config` to read the payload spec.** It pins
   `conv_code="k9_r13"` and leaves `payload_m` at the preamble's `m`, so the `_robust_mid`
   helper above does not exist yet. That is a source change in `modem/`, which is why this
   is printed rather than applied.

Until then `payload_m` is registered **parked** in `scripts/tests/reachability.py`
(`split_baud_mary_payload`) with a `PARKED:` banner in `modem/split_baud.py`: built,
measured, and reached by nothing the station runs.

## Where this leaves the band

| SNR@4k | before | after (if gated in) | VARA (their curve) |
|---|---|---|---|
| −7.7 | 15.4 bps | **56.7** | 529 |
| −10.9 | 15.4 bps | 15.4 (rung 16) | 260 |

The hole is **narrowed, not closed**: −6…−10 dB gains 3.7× and −11 and below is still rung
16's. VARA's numbers in this band remain 4.6–17× ahead, on an SNR axis this project has
established is synthetic (`incumbent_curves.md`). The honest claim is that the first
credible step — 10% of Shannon in the band where every receiver on the 2026-09-21
ionospheric contact actually sat — is measured and clears its gate.
