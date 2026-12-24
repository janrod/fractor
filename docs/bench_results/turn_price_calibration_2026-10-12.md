# C-turn: the selector's price under-values a rung near its floor (2026-10-12)

Dated record; not edited after the fact. Evidence class `sim` (protosim: the station's own session
code, faithful channel `fer_source = "chain"`). Harness `scripts/run_turn_price_calibration.py`;
rows `results/turn_price_2026-10-12.json`. Each rung flown **alone** (`rungs=(r,)`) on `moderate` with
a known 0.5 Hz Doppler, burst 16, 20 kB (≈ 5.5 kB on the wire), 4 seeds, median **wire** goodput
(protosim's `goodput_bps` counts original bytes; the first known-good check caught the ~4× compression
in it), against `RateController.goodput_bps` at the same SNR (which prices a turn with a
`(1 − p)**3` survival charge: the slot, the end-of-turn handoff, the acknowledgement).

**Falsifier, written before the run:** if flying the price's argmax loses < 5% of the best measured
rung's goodput at every SNR, the price is good enough for selection and C-turn closes. **Fired.**

| dB@4k | price picks | best measured | loss | why |
|---|---|---|---|---|
| +1 | rung 8 | rung 23 | −24% | rung 23 at FER 0.43: measured 431 bps, priced 286 |
| +8 | rung 23 | rung 24 | −10% | rung 24 at FER 0.27: measured 1047, priced 906 |
| +9 | rung 23 | rung 24 | −20% | rung 24 at FER 0.18: measured 1183, priced 1302 vs rung 23's 1540 |
| other 11 | agree | | 0% | |

**Two biases.**

1. **Near a floor the price under-values a rung.** A session's goodput relative to the same rung's
   clean plateau falls like `(1 − p)**x` with x ≈ 0.5–1.2 on rung 24, ≈ 1.4 on rung 23, ≈ 1.7–3 on
   rungs 7 and 8 — against the price's fixed 3. Retries (and, for the 4× codeword rungs, their fewer,
   longer frames per turn) recover more than the cube charges, so the selector steps down to a safer
   rung too early. This is the direction the C-turn hypothesis predicted (the price ignores Chase,
   `CostModel.goodput_bps` calls itself a lower bound).
2. **At low FER the price over-states every rung**, the 4× codeword ones most (measured/price at the
   plateau 0.59–0.61 on rungs 23/24, 0.70–0.73 on 6/7/8). A 20 kB transfer's fixed session overhead
   (CONNECT, control turns, close) weighs more when it needs fewer turns. That is a transfer-size
   effect; it barely touches the ranking.

**Not done, and why.** Fitting the exponent to these rows would tune the selector to the simulator
(the "Design lens" failure, `archive/project_tracker.md`). The incumbents' answer is switch points
tabled from measured goodput crossovers (Mercury's SNR thresholds, PACTOR/VARA speed levels) with
delivery feedback correcting on air (here, OLLA). A proposal for the owner: take each rung's switch
SNR from pinned-rung session crossovers like these, validated on a channel class the table was not
fitted on. Limits: one channel class, static SNR, one transfer size, 4 seeds.
