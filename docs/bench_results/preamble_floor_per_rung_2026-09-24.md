# How short can each rung's preamble be? Rungs 16 and 19 yes, 17 and 18 no

**Evidence class:** `sim`, `ccir_moderate` (the channel every ladder floor is declared on),
own acquisition, 32 trials/point, acquire threshold calibrated per (rung, preamble) against a
noise-only control at 5% false-acquire. `scripts/run_preamble_floor_sweep.py`.
Raw: `results/preamble_floor_moderate.json`.

## The question

P6b names it and it has stayed open: *"its acquisition floor vs `preamble_len`/`pre_baud` is
unmeasured and is the next thing to measure."* P11 established the **rule** — a preamble only
has to acquire where its own payload still decodes, so size it to the rung's floor — and
measured it on **rung 19 alone**. It became urgent today because two independent ACK results
hit the same ceiling: IR-HARQ returns 35–67% of a retransmission rather than ~87–97% because
the preamble is unavoidable, and **56% of key-downs on the deep robust path are control**, each
paying a whole 8.00 s preamble for 96 bits.

## The answer, at each rung's own declared floor

| rung | floor | L48 | L96 | L192 | shortest usable | key-down |
|---|---|---|---|---|---|---|
| **16** | −11.0 | **0.97 / 1.00** | 1.00 / 0.94 | 1.00 / 1.00 | **L48** | 14.60 → **8.56 s (−41%)** |
| 17 | −17.0 | 0.84 / 0.59 | 0.97 / 0.81 | 1.00 / 0.91 | **L192** | no change |
| 18 | −20.0 | 0.44 / 0.34 | 0.81 / 0.59 | 1.00 / 1.00 | **L192** | no change |
| **19** | −11.0 | **1.00 / 0.94** | 1.00 / 0.94 | 1.00 / 0.94 | **L48** | 25.56 → **19.52 s (−24%)** |

*(P_acquire / P_decode. "Shortest usable" = shallowest preamble that is neither
acquisition-limited nor payload-limited at the rung's own floor.)*

**P11 is reproduced exactly.** Rung 19 at L48 measures **19.52 s** here; P11 independently
reports 25.56 → 19.52 s from a different harness. That is the strongest validation this sweep
has, and it is why the new rows are worth believing.

**The rule holds and the answer is genuinely per-rung**, which is P11's whole point: the same
L48 that is free on rungs 16 and 19 is acquisition-limited on 17 and fails outright on 18.
L192 is correct for the rung it was designed on and carried everywhere else.

## A claim from earlier today is RETRACTED

`ack_cost_robust_path_2026-09-24.md` argued that cutting L192 → L48 on the rung carrying ACKs
would take a 96-bit acknowledgement on rung 17 from **27.08 s to 21.08 s, 22% off every control
key-down**. That is **wrong on fading**. Rung 17 at L48 is acquisition-limited at its own floor
(0.84 / 0.59), and `arq/link.py` routes the robust control path to exactly rungs 17 and 18
(`_ROBUST_LEAN_BITS = 96` on rung 17, rung 18 below −17; `_ROBUST_CONNECT_BITS = 232` on rung
18) — **the two rungs that cannot shorten.**

The claim was made from an AWGN reading, where rung 17 at L48 shows 1.00 / 1.00. AWGN is the
easy channel and the ladder's floors are not declared on it.

## What IS available

**Rung 16 at L48: 14.60 → 8.56 s, 41% off every key-down.** New — P11 measured only rung 19.
Rung 16 is the workhorse: 67 blocks / 156 frames decoded on air (re-scored per frame 2026-09-27, `corpus_redecode_per_frame_2026-09-27.md`), the 9212 km record, and the rung the crawl family
falls back to. A 41% airtime cut on it is worth more than anything the control path offers,
though it is a **data**-path saving rather than an ACK one.

**Rung 19 at L48: 25.56 → 19.52 s, 24%** — confirming P11, and now on a second harness.

Both are one-value edits: `ROBUST_CRAWL_RUNGS` already carries `preamble_len` per rung and
`rung_config` honours it. Both remain **owner gates**, because they change the transmitted
waveform of shipped rungs.

## Limits

* One channel (`ccir_moderate`), 32 trials, four SNR points per rung. The deltas that decide
  16 and 19 are large (0.97/1.00 against an acquisition-limited 0.44/0.34 two rungs down), but
  the L96-vs-L192 distinctions on rung 17 rest on a few frames.
* **Not measured on `good`.** The same day's work found every robust floor is optimistic by
  0.5–3.0 dB on slow fading, and acquisition may behave differently there too. A preamble sized
  on `moderate` inherits that optimism.
* Rung 19's row is its **972-bit** block. The first version of this sweep measured every rung at
  96 bits and reported a rung-19 variant at 4.16 s; fixed, and the ladder's 25.56 s now
  reproduces.
