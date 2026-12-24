# PRD — SP-3: bound the failure path with a per-window turbo budget

**Status: built behind `--turbo-budget` (owner 2026-11-13: "go for SP-3"), amended by §6 before any code; F5 fires
(stack-sim, 2026-11-13: the speculative decodes stay unbounded, [record](../bench_results/sp3_turbo_budget_2026-11-13.md));
not proposed for default-on; §7 (owner "price speculative decodes") prices them in CPU seconds. Draft 2026-10-19;
owner 2026-10-21: build behind a flag.**
BACKLOG SP-3; follows SP-1 and SP-2 ([`sp1_first_burst_lead_2026-10-19.md`](../bench_results/sp1_first_burst_lead_2026-10-19.md)).

## 1. The problem, measured

A coherent decode that succeeds on its first look is fast: 26–172 ms a frame, a four-frame rung-27 burst in 375 ms
(`sim`, M2 Max, [`decode_cost_2026-10-19.md`](../bench_results/decode_cost_2026-10-19.md)). A slot that fails is
15–40× dearer. Gate 11's list decoding (`QAMTurboConfig.tap_lead_fallback_all`) tries up to 5 leads × 6–8 turbo
iterations × up to 25 LDPC iterations, 0.5–2.5 s a slot. In one mixed set 87% of the turbo iterations ran on leads that
never converged. On the bench the FTX-1F (M1 Pro, 1.29× the M2 Max) took 3.06–3.25 s on a rung-27 burst and replied
after the IC-7300's 3.08 s window had closed (BACKLOG Q-reply).

SP-1 removed the common case: the remembered lead is tried first, and every warm burst of sessions 163 and 170 decodes
in one pass. What is left is unbounded: a burst whose frames genuinely fail (a fade, a wrong-rung pass, a cold first
burst) still spends the whole list on every slot, and the reply time grows with the number of failed slots.

Measured and not adopted ([`decode_cost_2026-10-19.md`](../bench_results/decode_cost_2026-10-19.md),
[`lead_fallback_cost_2026-10-19.md`](../bench_results/lead_fallback_cost_2026-10-19.md)):
* abandoning a lead by its first-iteration unsatisfied-check fraction (no threshold separates live from dead leads);
* fewer inner LDPC iterations (rung 24 at its floor loses 3/48 to 36/48 frames);
* two leads instead of five (loses 28/1024 frames on rung 8 flutter, the case gate 11 bought the list for).

## 2. Research — what the incumbents do

* **PACTOR and VARA fix the cycle** (`prior_art_arq.md`, "Nobody guesses at turnaround timing"): PACTOR's 1.25 s
  cycle reserves its idle time explicitly, and a DSP receiver that must answer inside a fixed cycle runs a bounded
  decode by construction. The reply time is a design constant, not a property of the channel.
* **Mercury bounds each frame** with a fixed maximum LDPC iteration count and publishes its ACK timing as arithmetic
  (`ack_timeout = frame_duration + channel_guard + ACK_return_time`). It has no list decoder to bound.
* **ARDOP and VARA measure the turnaround and tell the peer** — Fractor does too since A5 (default on 2026-10-19). A
  declared turnaround is only honest if the decode behind it is bounded.

No incumbent runs a list decoder over channel-estimate leads, so none has this exact problem. Their common answer is a
**decode bounded in time, so the reply keys on schedule**, and that is the baseline copied.

## 3. The proposal

**A per-window turbo budget** set by the reply slot. A receive window gets `B` turbo iterations in total, across every
slot and lead. Slots decode in order, as today. When the budget runs out, the slots not yet decoded are **Chase-held**:
their soft values are kept, they go unacknowledged in the selective ACK, and the retransmission combines with them, as
a failed frame does today. The station replies on schedule.

* **The improvement over the baseline:** the incumbents bound a single decode; this bounds the window while keeping
  gate 11's full lead list. A frame the budget cut is not lost. It is held and combined, at the cost of one
  retransmitted frame against a missed reply window (a lost turn, 15–50 s at the top rung,
  [`prd_lost_reply_pricing_2026-10-18.md`](prd_lost_reply_pricing_2026-10-18.md)).
* **The budget's unit is turbo iterations, not seconds.** An iteration count keeps every simulator deterministic and
  every sweep reproducible. It is set as `B = floor(slot_s × margin / t_iter)`, where `t_iter` is the per-iteration CPU
  the station measures for its rung at start-up (`time.process_time`, one thread). That turns a Pi-class platform into
  a smaller `B` rather than a late reply (G4).
* **The order inside the budget** is the shipped one: the remembered lead first (SP-1), then gate 11's list. The
  budget only stops the list early when the window is out of time.

**Cost side.** No wire change: a held frame is a failed frame on the wire. New failure modes: (1) a `t_iter`
calibration that runs on a loaded machine sets `B` too low, so too many frames are held; (2) on a path where the
list's third or later lead is the one that converges, a tight `B` holds frames the shipped decoder would have
delivered in the same window. It forecloses nothing; `B = ∞` is today's decoder.

## 4. Review — falsifiers, written before any build

Arms: shipped (`B = ∞`) and budget (`B` from the 3.08 s slot on the M1 Pro's measured `t_iter`).

* **F1, reply time:** on the slow-decode captures kept by the station (`SLOW_DECODE_DUMP_S`), sessions 163 and 170, and
  synthetic bursts with 1–4 failed slots on rungs 0 / 8 / 24 / 27, the budget arm's window CPU is ≤ the slot on every
  window, scaled to the M1 Pro by the measured 1.29×. The shipped arm's count of over-slot windows is reported alongside.
* **F2, gate 11's case:** on gate 11's own instrument (`scripts/run_rung8_flutter_floor.py`, rung 8 near its floor on
  flutter), frames decoded **after** the next burst's Chase combine are ≥ the shipped arm's, minus 0. A frame the
  budget held counts only if the combine recovers it.
* **F3, sessions:** on the T-qam matrix in `passband-sim` with the station's CPU model, the median session time is
  ≤ 1.00× shipped, with no fewer completions. Late replies (a reply keyed after the peer's window closed) are zero
  wherever shipped has them.
* **F4, calibration:** `B` measured on the laptop under the suite's matched load is within 20% of `B` measured quiet.
  Otherwise the calibration must be repeated per session.

## 5. Gate

Owner: build behind a flag (`--turbo-budget`) and run F1–F4, or keep SP-3 at the paper stage until the Rust receiver
(R1) is measured, since a 4× faster decode may make the bound moot on the laptop (it would not on the Pi).

## 6. Amendment, 2026-11-13: the window, not only its final decode (written before any code)

**New evidence** (`stack-sim`, the 2j night, [record](../bench_results/deep_fade_design_d_2026-11-12.md)): in deep fades
the stations' silent windows overran their own ceilings by a median 15 s, p90 47 s, max 64 s (357 windows, both arms).
Over 242 silent ceiling windows:
- **Speculative decodes during capture** cost 6674 s of CPU. Each one re-decodes the buffer so far on a carrier-drop
  hint, and while one runs the loop cannot stop at its ceiling.
- **The final decodes** cost 2938 s.
- **Of the final decode, 84% is coherent rungs 13 and 3 on noise:** gate 11's lead-list sweep 50%, ordinary
  coherent passes 33%.

So the failure path this PRD bounds is the dominant cost at depth, and most of it sits outside the final decode.

**The design, amended:**
- **One budget object per receive window** (`modem.decode_budget`), open across every decode of that window.
- **The unit is the symbol-iteration**, charged deterministically: one turbo iteration of a frame costs its data
  symbols. Every turbo loop (`turbo_qam`, `turbo_qam_fs`, `turbo_link`) charges each iteration and stops when the
  budget is spent; that frame fails and is Chase-held as in §3. The slot loops (`OTALink.receive_burst` and its `_fs`
  twin) skip a slot outright when the budget is spent, so a spent window pays no further equalizer set-up.
- **Speculative decodes spend from a capture share:** at most `spec_frac` (0.5) of the capture time elapsed so far,
  converted through `t_symiter`. Once that share is spent, a speculative decode stops at its first charge, and the
  window resolves at its ceiling or announced end as it does when a handoff is lost.
- **The final decode spends the reply slot:** the declared turnaround times `margin` (0.8), converted through
  `t_symiter`, with a floor of one full frame of the window's first plan rung, so a single frame always decodes in
  full.
- **`t_symiter` is measured at station start-up** (`time.process_time`, one thread, a fixed noise decode on the
  anchor), logged, and used for the session. In simulation it is a constant, so every sweep stays reproducible.
- **Robust (FSK and convolutional) passes are not charged.** They are 16% of the cost and sub-second each; bounding them
  is a later step if F5 says so.
- **Off (`--turbo-budget` unset) is byte-identical** to the shipped decoder, pinned by a test.

**Falsifiers.** F1–F4 as written in §4, with F1's inputs extended to the stack-sim slow-decode dumps of 2026-11-12
(`A_slow_*.npy`, `A_rxfail_*.npy`, `B_*`). Plus:
- **F5, stack-sim depth:** the 2j cells, both seeds where run (f13, f18x300, f18x600, f6, ackfade13, datafade13, nz,
  ou8), budget arm against shipped. The budget arm fails if:
  - the silent-window overrun median exceeds 3 s, or its p90 exceeds 10 s (shipped: 14.8 s and 46.4 s);
  - any cell is undelivered or not bit-exact;
  - any cell's mean span exceeds 1.05× shipped's;
  - any cell's longest overlap exceeds shipped's by more than 0.5 s.

## 7. Amendment 2, 2026-11-13: speculative decodes priced in CPU seconds (owner "price speculative decodes"; written before any code)

**Evidence** (F5, `stack-sim`, [record](../bench_results/sp3_turbo_budget_2026-11-13.md)): §6 bounds the final decode
(median 11.0 → 2.8 s CPU) but not the speculative decodes, so the overrun only falls from 20.7 to 15.2 s median. Two
causes. First, §6 charges a speculative decode only for its turbo iterations, which are half its CPU. Second, its
share is a fraction of the capture time elapsed, and that time includes the overrun the decodes cause.

**The baseline copied:** the streaming detect's own CPU budget (`detect_budget_frac`, owner gate 2026-09-14). A detect
pass runs only while the window's measured detect time, plus one more pass, fits a fraction of the capture elapsed.

**The design:**
- **Priced in measured CPU seconds.** Each speculative decode (a scheduled probe, a carrier-drop decode) is priced at
  the thread CPU of the whole call: onset search, acquisition, equalizer, turbo, robust passes and the second look.
  The window's speculative CPU accumulates from those prices.
- **A start gate, as `_can_afford_detect`.** A speculative decode starts only if both conditions hold:
  - the window's speculative CPU plus one more decode fits `spec_frac` (0.5) of the capture elapsed. "One more
    decode" is the running mean of measured speculative decodes, starting at 0.
  - before the ceiling, the decode's expected end, elapsed plus that mean, falls before the ceiling. Past the ceiling
    (a window held by a carrier) only the share applies.
- **What a refused decode means.** A refused speculative decode does not run, and its hint stays for the next poll.
  A carrier drop stays dropped; it is not taken for a dead burst (H-ramp) and is not re-armed. The window resolves at
  its ceiling, or its announced end, with the final decode, as when a handoff is lost.
- **Turbo units inside a decode that starts.** The remaining share, capped before the ceiling at the time left to it,
  converted through `t_symiter`, so a decode costlier than the mean still stops at the ceiling.
- **Rule 5's coherent look is exempt from the gate**, because it runs past the ceiling by design and decides a
  collision. Its CPU counts toward the share, and its units have a floor of one frame.
- **The second look inherits its caller's kind.** A second look inside a speculative decode is speculative. As
  built, it drew the final decode's units, which was a defect.
- **The final decode is unchanged from §6.** Robust passes are still not charged in it; F5 re-measures their share.
- **Off is byte-identical** to the shipped decoder, as before. With the switch on, a simulation is no longer
  deterministic, because thread CPU is measured. F5 runs on stack-sim, which is real time anyway.

**Falsifier:** F5 exactly as written in §6, on all of its cells, including the five lost on 2026-11-13. It fails if:
- the silent-window overrun median exceeds 3 s or its p90 exceeds 10 s;
- any cell is undelivered or not bit-exact;
- any cell's mean span exceeds 1.05× shipped's;
- any cell's longest overlap exceeds shipped's by more than 0.5 s.

**The cost side.** A burst whose carrier drops in the last seconds before the ceiling is decoded by the ceiling's
final decode instead of a speculative one, so the window ends up to one mean speculative decode later than it would
have. That is the overrun this trades away.

### 7.1 Amendment, 2026-11-13 night: the start gate prices the window's own decodes (written before any code)

**Evidence** (`stack-sim`, the −18 dB 600 s cell, seed 2, [record](../bench_results/sp3_turbo_budget_2026-11-13.md)):
§7's start gate prices "one more decode" at a **process-wide** mean.
- **The mean is inflated by the deep phase.** On the station whose deep decodes were dear (A), it stays there after
  the path recovers.
- **So the gate refuses the cheap carrier-drop decode that ends a high-SNR window at the reply's end.** Its hint waits
  for a later poll, which never passes the gate either.
- **The cost:** A's median from a reply's end to its window's resolution was 6.83 s (p90 8.17 s), against shipped's
  0.16 s and §6's 0.14 s. B, whose mean stayed small, read 0.12 s. Every post-fade turn on rung 3 took about 27 s
  against shipped's 16.8 s, and the cell ran 1.19× shipped.
- **§7's cost side was wrong.** It priced the loss at one mean decode on bursts that end just before the ceiling. It is
  one mean decode on every window, early in the window, where the share is still small.

**The design, amended:**
- **A window's first speculative decode always starts** (before the ceiling, and past it while a carrier holds the
  window). That is the decode a burst's end normally triggers, and the one shipped resolves a window on. Its turbo
  units keep §7's bound: the remaining share, capped before the ceiling at the time left to it.
- **Each later speculative decode in the window is priced at the window's own last one,** its measured thread CPU,
  not a process mean. The same two conditions as §7 apply: the share, and before the ceiling the expected end. So a
  silent window at depth keeps paying for its own decodes, and a cheap window is never priced at another's.
- **Calibration is a defect fix restoring §6 as written, not a design change.** `t_symiter` is measured once per
  process on a fixed decode at receiver start: four seeded anchor frames at −9 dB@4k, unbounded, the faster of two
  runs. As built, it was measured on whichever unbounded decode ran first, and the same station read 1.6e-5 s and
  ~5.8e-6 s in two runs, so the final budget moved 2.4–2.8×. The fixed decode charges 62,208 units at −6, −9 and
  −12 dB@4k and reads 1.40–1.59e-5 s across three seeds (M2 Max). It is logged per window (`t_symiter_s`).
- **Everything else in §7 stands.**

**Falsifier, written before the run:** F5 exactly as written in §6, on all of its cells. Plus two clauses:
- **F5b:** on every cell and every station, the median reply-end-to-resolution (`burst_end_to_resolve_s`, heard
  windows) is at most shipped's plus 0.5 s.
- **F4 on stack-sim:** the logged `t_symiter` on each machine stays within 20% across all of that machine's runs.

**Scope:** rides under the 2026-11-13 go ("price speculative decodes"); off by default, on its branch. Default-on stays
the owner's call.
