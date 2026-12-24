# C-turn validated: both price biases hold on a second channel class, a short transfer and the detected ACK (2026-10-12)

Dated record; not edited after the fact. Follows [`turn_price_calibration_2026-10-12.md`](turn_price_calibration_2026-10-12.md)
(same harness, `scripts/run_turn_price_calibration.py`, `sim`, each rung flown alone, 4 seeds,
median wire goodput against `RateController.goodput_bps`). **Hypothesis, written before these runs:**
the near-floor bias is structural if the price's argmax again loses ≥ 5% near a floor on `good`.
**Held.**

| leg | price's argmax loses ≥ 5% at |
|---|---|
| `good`, 0.1 Hz known, 20 kB, rungs 8/23/3/0 | +1 dB (rung 8 over 23, −28%); +12 and +14 dB (rung 3 over 23, −14%) |
| `moderate`, 3 kB | +1 dB (rung 8 over 23, −31%); +10 dB (rung 24 over 6, −5%) |
| `moderate`, 20 kB, `ack_model = "protocol"` (the station's detected ACK) | +1 dB (−22%), +8 dB (−10%), +9 dB (−20%): the same picks as the frame ACK |

**A correction to the first record's bias 2.** It read the low-FER over-statement as a transfer-size
effect. On `good` the measured/price ratio at low FER falls with the rung's speed — rung 0 0.42,
rung 3 0.47, rung 23 0.60, rung 8 0.73 (rung 7 0.73–0.75, rung 24 0.59 on `moderate`) — which is the
signature of the turn's fixed cost being under-priced: the price charges a 0.5 s turnaround each way,
and a session's reply latency is several seconds (5.8 s in the +12 dB field session,
`rung24_lift4x_2026-10-11.md`). Short-burst, high-rate rungs pay it most. It is what makes the price
prefer rung 3 to rung 23 at +12/+14 dB on `good`.

**So the price is wrong both ways:** too cheap per turn, too harsh per lost frame. Both biases hold
on two channel classes, two transfer sizes and both ACK models. The proposal stands (BACKLOG C-turn):
switch points from pinned-rung session crossovers, or a price whose turn cost and loss charge are
measured from the session rather than assumed, validated on a channel class it was not fitted on.
