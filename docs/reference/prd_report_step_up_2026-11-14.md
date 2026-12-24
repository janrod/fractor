# PRD — a coherent report that falls at once and rises on evidence (step-up discipline)

**Status: Approved 2026-11-15 as drafted, with C-ref option B folded in (§3.1); built behind `FRACTOR_STEP_UP_REPORT=1` (`35060db`). §4 run on stack-sim 2026-11-21 ([record](../bench_results/stepup_campaign_2026-11-21.md)): F2 and F4 hold, F3 fires (5 of 10 fading cells; main is past an F3 bar on 4 of them), geometric-mean 0.963× of main; **retired by deletion 2026-11-22** (owner, [DECISIONS](../DECISIONS.md)): no measured gain, a falsifier fired twice; C-ref (BACKLOG 3) reopens on its own.**
BACKLOG 2n (D-dopp); pairs with branch `fix/t2-doppler-feed`.

## 1. The problem, measured

The fix for the unmeasured Doppler (F1, [review](../bench_results/release_review_2026-11-14.md)) unlocks rungs 0, 1,
11 and 15. It also puts every coherent rung on its chain-row price, a path no live session had run. On a slowly fading
path the selector then chases the per-burst SNR. MPG at +13.75 dB@4k, declared Doppler (`stack-sim`, one seed):
- the rung flapped between 12, 11 and 0 on 5 of 11 bursts;
- 15% of the frames on the Doppler-gated rungs were lost;
- the session ran 0.87× the shipped floor-rule arm.

With the tracker actually fed and the split map fixed (arm U, `fix/t2-doppler-feed` `da2b2a6`; the
[parity record](../bench_results/incumbent_parity_2026-11-14.md)):
- **MPG 5 dB@3k:** 9 of 30 frames on the gated rungs were lost, and the rung changed on 5 of 12 bursts. The session
  still ran 2.11× shipped.
- **MPG 10:** 6 of 72 were lost, with rung changes on 5 of 15 bursts (1.77× shipped).
- **MPM 15:** 0 of 6 were lost (1.01× shipped's span). MPP never flew a gated rung: the measured 1 Hz is above
  their gates.

U's falsifier fired on the MPG 5 loss, so the fix does not merge alone. Arm T, before the split-map fix, lost 93 of
258 frames on MPG 10, and is no evidence about this PRD.

**The size of the swing, measured** (the same cells, the report against the medium's scheduled SNR, DATA bursts):
- **On MPG (0.1 Hz):** the report moves a median 2.3–3.1 dB from one burst to the next, up to 7–10 dB.
- **On WGN:** it moves 0.05–0.14 dB.
- **Why chasing loses:** with a 16 s turn against a fade coherence time near 10 s, the next burst's SNR is only weakly
  tied to the last one.

**The mechanism.** Both ends select statelessly from the receiver's wire report, deliberately (the module docstring of
`arq/link.py`, "Determinism over hysteresis"). The report is one burst's measured SNR plus the receiver's OLLA offset,
with no memory on the coherent family. A 0.1–0.5 Hz fade moves that number several dB from burst to burst. The
docstring names the remedy itself: "If flap shows up in the sim sweep, fix it with a smoothed *report* (which both
ends see) rather than with private state."

## 2. Research — the incumbents and this repository

- **VARA** puts the speed command in the acknowledgement: `ACK2` go faster, `ACK3` go slower
  ([`prior_art_arq.md`](prior_art_arq.md)). The receiver decides the step, one level at a time.
- **PACTOR** spends CS4/CS5 on speed changes, again the receiver's command.
- **Mercury** steps up only after +5 dB of margin and two clean ACKs, and states the reason: closing the loop on
  delivery "stops the mode ladder oscillating on a fading path". Its step down is immediate.
- **This repository** already smooths the crawl family's report: an EMA at `CRAWL_REPORT_SMOOTHING` 0.5, applied by
  the receiver to what it reports, so both ends still map one wire value. The coherent family reports raw.
- **A step-up margin was approved once and never built.** C-loss B, "a static step-up margin (the stateless form of
  the incumbents' hysteresis)", was approved on 2026-10-19. Its premise check traced that cell's loss to burst count
  instead, and C-loss was re-pointed at payload-aware pricing on 2026-10-21. The flapping was invisible then for a
  reason found tonight: no live session priced coherent rungs on their chain rows.
- **The prior-art table was wrong** about Fractor's position: it credited a 1 dB hysteresis the live path never had
  (corrected 2026-11-14).

## 3. Solution — copy Mercury's asymmetry, in VARA's place (the receiver's report)

The receiver reports `r_t` for a coherent window:
- `r_t = m_t` when `m_t <= r_{t-1}`: a fall is reported at once, so a fade is acted on immediately.
- `r_t = min(m_t, r_{t-1} + U)` when `m_t > r_{t-1}` and the window decoded every frame it was offered: a rise is
  rate-limited and needs a clean burst.
- `r_t = r_{t-1}` when the window lost a frame and `m_t > r_{t-1}`: no rise on a dirty burst.

`m_t` is today's report (measured SNR plus OLLA). `U` is about 1.5 dB per clean burst: roughly one rung step, and
Mercury's +5 dB over its two ACKs scaled to Fractor's finer ladder. The state is dropped on a robust decode, as the
crawl EMA's is.
- **Baseline copied:** Mercury's asymmetric step (immediate down, evidence-gated up), and VARA's placement of the step
  in the receiver's command.
- **Improvement:** none claimed over the incumbents. The improvement over today is that the chain pricing F1 unlocks
  can run without the flap.
- **Cost side:**
  - **No wire change:** the report is the same field, with a different value.
  - **A slower climb after a fade clears:** about one rung per clean turn, about 16 s a turn at the top.
  - **A new failure mode:** a report that never rises if every burst loses one frame. Bounded by OLLA's own
    correction; the falsifier watches for it.

**As built (2026-11-15):** the rule applies to the measurement, and the OLLA and silence offsets are added after it,
as they are after the crawl EMA. So a FER-driven step down and the silence walk stay at full speed. Switch:
`FRACTOR_STEP_UP_REPORT=1` (`arq/link.py`, `STEP_UP_REPORT_DB` 1.5); tests `arq/tests/test_step_up_report.py`.

### 3.1 C-ref option B, folded in (owner, 2026-11-15)

[C-ref](prd_report_reference_2026-10-20.md) option B (approved 2026-10-21, never built) is the same asymmetry at
establishment. After a robust decode the receiver drops the state (above), so its first coherent report would be
the robust measurement, which read 4.2 dB high on the bench (session 176). With the fold, the first coherent report
after a robust decode is capped at the anchor's (rung 3's) declared floor plus its step-up margin, and rises from
there only by the rule above. Mercury flies its anchor after a robust establishment the same way.

## 4. Review — falsifiers, written before any build

stack-sim, one seed a cell at first, then two. Arms U (the Doppler fix at `da2b2a6`) and U+R (the fix plus this
report), against S (shipped). Cells: WGN 20 and 10 dB@3k, MPG 15, 10 and 5 (where U's falsifier fired), MPM 15 and
10, MPP 15 and 10. For §3.1, one more cell: an asymmetric path whose robust CONNECT reads 4 dB above the coherent
SNR (session 176's case), where F1–F4 apply and the first coherent burst must not be lost.

**The report is wrong if any of:**
- **F1:** on any cell, U+R delivers less than 0.95× of S.
- **F2:** on WGN 20 or MPG 15, U+R delivers less than 0.95× of U: the climb cost more than the flap.
- **F3:** on MPG or MPM, more than 10% of the frames on Doppler-gated rungs are lost, or the rung changes on more than
  a third of the bursts.
- **F4:** any cell does not deliver bit-exact.

## 5. Gate

Taken 2026-11-15 (owner): the Doppler fix merges first, as a defect fix. The report (with §3.1) is built behind a
switch on main, §4 runs, then the incumbent parity grid re-runs on the winning arm. Default-on is the next gate.
