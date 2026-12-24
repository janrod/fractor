# The selector does not price the turn layer's trains (2026-11-13 night)

Dated record; not edited after the fact. Found on the fading stack-sim campaign
([record](stacksim_fading_2026-11-13.md)). The turn layer's PRD
([`prd_turn_layer_2026-11-09.md`](../reference/prd_turn_layer_2026-11-09.md) §3.9, GO 2026-11-09) says the selector
prices "expected delivered payload per turn-second at the slot and N the session's own queue would take", with a test
asserting the selector's turn price equals the table's. That price was not built, and neither was the test.

## The finding (`sim`, `stack-sim`)

**Robust rungs are still priced as one frame per key-down** (`CostModel.keydown_goodput_bps`). The acknowledgement is
taken as long as the frame, plus two turnarounds. Under the layer (v8, the default since 2026-11-12), rung 8 keys a
train of up to 10 blocks behind one preamble, and rung 7 one of 3.

| rung | blocks a turn (`n_max`) | full turn (key-down) | selector price, error-free | the train's raw rate |
|---|---|---|---|---|
| 7 | 3 | 60.0 s | 18.6 bps | 48.6 bps |
| 8 | 10 | 57.4 s | 35.3 bps | 169.4 bps |
| 9 | 1 | 18.2 s | 26.0 bps | 53.5 bps |
| 14 | 1 | 42.8 s | 11.2 bps | 22.7 bps |

The stack-sim symptom: on `moderate` at −6 dB@4k, seed 1, A sent 5 kB as 29 one-block rung-9 turns averaging 34 s
each, 40.1 bps. Every block decoded.

## Built, off: `FRACTOR_TRAIN_PRICE=1`

Branch `selector/train-price`.
- **`CostModel.train_goodput_bps`:** N blocks × k × (1 − FER) × (1 − FER) over the train's key-down plus the
  acknowledgement plus two turnarounds.
  - Each block is delivered with 1 − FER (selective repeat).
  - A lost acknowledgement resends the whole train, priced as for a coherent turn.
  - N is `n_max`, the full turn a session with a queue keys (the C-burst lesson: read the session's own cap).
- **`RateController.goodput_bps`** uses it for a robust rung with `n_max` > 1 (today rungs 7 and 8). Single-block and
  coherent rungs keep their price, pinned by a test.

The station's selector (criterion `goodput`) then picks:

| SNR@4k | off | on |
|---|---|---|
| −1 … −3 | 8 | 8 |
| −4, −5 | 9 | **8** |
| −6, −7 | 9 | **7** |
| −8 … −12 | 7 | 7 |

## Falsifiers, written before any run

- **TP1, protosim** (`sim`). 16 seeds an arm, on against off: static −2, −3, −4, −5, −6, −7 and −8 dB@4k on
  `moderate` with 3000 B, plus `fade+6-to--6@10s`, `fade+6-to--13@10s` and `fade+6-to--18@10s`. The switch fails
  if, in any cell:
  - the mean goodput falls below 0.98× off;
  - fewer sessions complete;
  - any invariant breaks.
- **TP2, stack-sim** (`stack-sim`, the fading medium). `moderate` at −4 and −6 dB@4k with 5 kB, seeds 1 and 2, on
  against off. The off arm is the fading campaign's `m-6` cells plus two new `m-4` runs. The switch fails if any cell
  is undelivered or not bit-exact, or its span exceeds 1.05× off.
- **The cost side.** Trains are long: a rung-8 turn keys 57 s, so a lost acknowledgement costs a minute, not 13 s.
  The FER per block of a train is taken as a lone frame's. The turn layer measured a train's first block decoding
  better than a lone frame (rung 7, 0.027 against 0.045, BACKLOG 2g); later blocks of a long train were not
  measured on fading.

Default-on is the owner's call after TP1 and TP2.

## TP1, protosim: fires on one cell (`sim`)

The first run is void. The scratch driver imported the main checkout: the venv's `fractor_repo.pth` puts it first on
the path. Both arms ran main's selector, which has no switch, and every cell read identical in both. The driver now
puts the worktree first and asserts the switch exists in each worker. Branch `7ff280e`, 16 seeds an arm, mean goodput.

| cell | off | on | on / off | median seed ratio | seeds worse |
|---|---|---|---|---|---|
| static −2 dB | 340.81 | 340.81 | 1.000 | — | — |
| static −3 dB | 224.18 | 263.06 | 1.173 | — | — |
| static −4 dB | 146.08 | 190.37 | 1.303 | 1.170 | 2 / 16 |
| static −5 dB | 98.17 | 95.08 | **0.969** | 1.002 | 8 / 16 (min 0.46) |
| static −6 dB | 94.45 | 95.22 | 1.008 | 0.991 | 12 / 16 (min 0.94) |
| static −7 dB | 84.64 | 96.94 | 1.145 | — | — |
| static −8 dB | 89.18 | 96.94 | 1.087 | — | — |
| fade to −6 dB | 233.48 | 232.97 | 0.998 | — | — |
| fade to −13 dB | 199.92 | 199.01 | 0.995 | — | — |
| fade to −18 dB | 164.76 | 164.90 | 1.001 | — | — |

All 320 sessions completed bit-exact, and every invariant held in both arms.

- **TP1 fires as written on static −5 dB (0.969×, bar 0.98×).** The path stops here; TP2 did not run.
- **The mechanism is the cost side named above.** At −5 dB the switch flies rung 8's 10-block, 57 s trains 1.7 dB
  below its floor (−3.3). A turn that loses its acknowledgement, or most of its blocks, costs a minute, and one
  seed fell to 0.46×.
- **The price charges a lost acknowledgement once.** It takes block losses as independent; a train at its floor
  loses them together, and a minute-long turn is lost whole.
- **Elsewhere it gains** 9–30% at −3, −4, −7 and −8 dB, where off flew rung 9's single-block turns.

**For the owner, a recommendation, not built:**
1. Keep the train price. It is the PRD's own §3.9.
2. Price a train's loss at its turn, the shape of `KEYDOWN_LOSS_COST`: charge `(1 + (c − 1)·p_turn)` turns, with
   `p_turn` the chance the turn delivers nothing.
3. Re-run TP1 written before it.

The alternative is a margin on train rungs near their floor. Either is a design change to the selector, the owner's
call.
