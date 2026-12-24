# On the deep robust path, 56% of key-downs carry no data — and the preamble caps every fix

**Evidence class:** `sim`. `python -m arq.protosim run --seeds 24` (T6), scenario
`static−15-robust` — 60 B at −15 dB@4k with `robust_control=True`, 24 seeds, all 24 complete.
Airtime from `arq.rate_control.DEFAULT_LADDER` and `modem.split_baud`.

## The number the ACK workstream never had

| | |
|---|---|
| key-downs per session | **108.2** |
| of which carry data | 47.6 |
| **control key-downs** | **60.6 — 56%** |
| payload | 60 B in 55 minutes |

The robust rungs are `max_burst_frames = 1`, so one key-down is one frame and the comparison is
exact — unlike the coherent scenarios, where a burst carries up to 64 frames per key-down and
this arithmetic does not apply. **More than half of everything this station keys on the deep
robust path is acknowledgement.**

That is the regime `bench_plan_ack_2026-09-24.md` identifies as the one worth two radios, and it
had never been quantified. It also matches `protocol_comparison.md` §7's expectation that
Fractor's ACK cost is *"100% only on the burst-1 split-baud rungs"* — measured, it is 56% of
key-downs on a path that uses rungs 16/17/18.

## Why a smaller control frame does not fix it

The robust control path **already** sends small blocks — `_ROBUST_LEAN_BITS = 96` for
ACK/NAK/DISCONNECT/KEEPALIVE. The cost is not the bits, it is the **fixed acquisition
preamble** every key-down pays whole:

| rung | key-down | preamble (L192 @ 24 Bd) | preamble share | payload |
|---|---|---|---|---|
| 16 | 14.60 s | 8.00 s | **55%** | 96 bits |
| 17 | 27.08 s | 8.00 s | 30% | 96 bits |
| 18 | 45.80 s | 8.00 s | 17% | 96 bits |

A 96-bit ACK on rung 17 costs **27.08 s, of which 8.00 s is preamble**. Shrinking the control
*payload* further attacks only the remaining 19.08 s, and the payload is already 96 bits.

**This is the same ceiling that bounds IR-HARQ.** `ir_harq_blocker_repriced_2026-09-24.md`
found the identical thing from the other direction: IR returns 35–67% of a retransmission rather
than the ~87–97% its shortfall implies, because the preamble is unavoidable. Two independent
ACK-workstream levers, one shared floor.

> **RETRACTED THE SAME DAY — read `preamble_floor_per_rung_2026-09-24.md` instead.** The
> section below argues that shortening the ACK-carrying rung's preamble saves 22% of every
> control key-down. Measured on `ccir_moderate`, **rung 17 at L48 is acquisition-limited at its
> own floor** (P_acquire 0.84, P_decode 0.59) and rung 18 fails outright (0.44 / 0.34) — and
> `arq/link.py` routes the robust control path to exactly those two rungs. The claim rested on
> an AWGN reading, where rung 17 at L48 shows 1.00 / 1.00; AWGN is the easy channel and the
> floors are not declared on it. **The 56% control-share measurement above is unaffected**; only
> the proposed remedy is withdrawn. What survives is a data-path saving: rung 16 at L48, 41%.

## Which makes P11 the highest-leverage row in WS-H, not a WS-P housekeeping item

P11 is already measured and already implementable in one value: rung 19 runs **L48 (2.0 s)** at
no FER cost, because below ~−12 dB it is the payload failing rather than acquisition, and
`ROBUST_CRAWL_RUNGS` already carries `preamble_len` per rung. Its own finding is that a preamble
only has to acquire where its rung's payload still decodes.

Applied to the control path, cutting L192 → L48 on the rung that carries ACKs would take a
96-bit acknowledgement on rung 17 from **27.08 s to 21.08 s — 22% off every one of the 60.6
control key-downs in this scenario**, before any cheap-ACK waveform is written, and with no wire
change.

**T7 supports doing it.** The acquire-vs-decode split measured six of seven robust rungs
acquiring with P = 1.00 some **4–6 dB below** the SNR at which their payload dies — the surplus
a shorter preamble spends. Rung 18 is the one exception (acquisition-limited at −24), so it
would need its own value, which is exactly what per-rung `preamble_len` is for.

## What this does not establish

* **That 56% generalises.** One scenario, one payload size (60 B), one SNR. A longer message
  amortises the connect/disconnect control over more data frames and the share would fall.
* **That P11's L48 is safe on rungs 16/17/18.** P11 measured it on rung **19**'s geometry and
  found L48 collapses at rung 17's −17 dB (0.062 → 0.231) and rung 18's −20 dB (0.044 → 0.575).
  **A shorter preamble is not free on the deep rungs** — the per-rung value is the whole point,
  and the control path's rung choice would have to be part of the decision.
* **Any claim about the coherent path.** Bursting amortises the ACK up to 64:1 there, which is
  why `bench_plan_ack_2026-09-24.md` recommends *against* spending radio time on the coherent
  cheap-ACK.
