# The OLLA pin fix and B1 at seeds 1–8, 2026-12-10 night (`stack-sim`, lockstep)

Falsifiers registered in [the PRD](../reference/prd_olla_pin_2026-12-10.md) at 20:55 (OP1–OP3 and B1's T1–T3, §5),
before any run. Mac mini, one campaign, both arms in it (`lockstep-pairs-same-machine`), 21:56:54–23:07:04, 210 runs
(105 a arm), tree `578a1e3c6`: `fix/olla-pin` `9e84a0e34` on arm G9's research tree `3139c9729`, plus the lockstep
clock fix (`fix/lockstep-binade`, [record](lockstep_binade_2026-12-10.md)) cherry-picked. Arms M′ (`main` with the
fix, switches off) and G′ (B1 in slot 9 with the fix). Cells, payloads, caps and driver are Step 2b's.

## A first campaign was stopped

The first campaign (step2c, 20:58) was stopped at 21:40, before it was scored. A diagnostic pair showed the same
tree deciding differently on the bench-b and the mini. The cause was the lockstep clock, whose base was the host's
uptime, so results depended on the binade it sat in (the [binade record](lockstep_binade_2026-12-10.md)). The re-run
(step2d) pins the clock's origin. OP1's "old `main`" is the afternoon's `main` runs, which ran on the mini in the
same binade as the pinned origin's grid. The pinned clock reproduced them bit for bit on the WGN cells (every WGN
seed 1.000).

## OLLA: OP1–OP3 hold

| | reading | bar | verdict |
|---|---|---|---|
| OP1 | lowest cell MPG 10 0.987×, geometric mean 1.012× over 15 cells (M′ against old `main`, seeds summed) | any cell < 0.97×, mean < 0.99× | holds |
| OP2 | every M′ and G′ run valid, delivered bit-exact, uncapped | any run not | holds |
| OP3 | G′ / M′ on MPP 15 seed 8: 0.854× | < 0.80× (0.473× before the fix) | holds |

Every WGN cell reads 1.000× on every seed: the fix changes nothing where the offset was never pinned. The per-seed
spread on the fading cells runs both ways (MPP 10 0.904–1.805×, MPP 5 0.896–1.897×, MPG 10 0.886–1.046×). Summed
over the seeds, every cell sits at 0.987× or above. MPP 5 gains 1.117× and MPP 10 1.067×, the cells where one faded
window had pinned `main`'s offset at its −10 dB cap.

The rx log's new `olla_db` is the offset before the window bills its own frames, so a trace reads the offset each
window decided with.

## B1: T1 fires by its letter on MPP 15, T2 and T3 hold

G′ against M′, seeds summed (WGN seeds 1 and 5–8, the rest 1–8); in brackets, Step 2b's G9″ against `main`.

| cell | G′/M′ | before | per seed |
|---|---|---|---|
| MPP 20 | **1.181×** | 1.182× | 0.944–1.381× |
| MPP 15 | **1.138×** | 1.102× | 0.854× (s8), 0.939× (s6), the other six 1.173–1.486× |
| MPP 10 | 0.974× | 0.975× | 0.833–1.216× |
| MPP 15 at 3 kB | 1.067× | 1.067× | 1.060–1.075× |
| MPP 20 at 3 kB | 0.982× | 0.982× | 0.462× (s7), the other seven 1.052–1.075× |
| MPG 20 / 15 / 10 | 1.063× / 1.111× / 0.995× | 1.049× / 1.122× / 0.996× | |
| WGN 30 / 20 / 15 | 1.007× / 0.986× / 1.140× | the same | |
| WGN 10 / 5, MPG 5, MPP 5 | 1.000× | | |

- T1 (MPP 15 or MPP 20 below 1.15×) fires on MPP 15 at 1.138×; MPP 20 holds at 1.181×.
- T2 (any cell below 0.95×) holds, lowest MPP 10 0.974×.
- T3 is OP2 and holds.

The fix moved MPP 15 from 1.102× to 1.138×. It did not bring it to the bar.

### What the MPP 15 deficit is

Seeds 6 and 8 each lost one whole B1 burst early in the session. On seed 8, B heard nothing of A's fifth key-down
(11 DATA frames, 13.8 s from 47.6 s). Its window closed silent. A's turn timed out about 17 s later and keyed the
burst again at 78.9 s, and B answered that one at 93.2 s. One lost burst cost the burst and the silence, about 31 s.
This is the lost-answer class the [airtime breakdown](airtime_breakdown_2026-12-09.md) priced at about 6.6% on
fading cells.

A first hypothesis was that B1 is late to its first Doppler reading. Its 11 channel snapshots a frame (0.116 s
apart) take three bursts to fill the tracker's 300-snapshot minimum, where rung 12's 42 a frame fill it after one.
Three measurements weaken it:

- **The tracker reads B1 without bias.** With ideal taps at B1's snapshot spacing (Gaussian Doppler, 6 taps, the
  shipped `DopplerTracker`, 0.15–1.0 Hz at 10 and 20 dB) B1 reads 1.004–1.013 Hz at 1.0 Hz, rung 12 0.998–1.001 Hz.
  Both are within 0.03 Hz of the truth at 0.15–0.5 Hz.
- **On the chain B1 reads about 10% low.** Through `ccir_poor` at +15 dB@4k (`passband-sim`, 8 seeds, 4 bursts) B1's
  final reading has a median of 0.896 Hz (0.785–1.04), its first after burst 3. Rung 12 reads 1.000 Hz
  (0.865–1.172), its first after burst 1. The cause is untraced.
- **The decoder never sees the reading.** The T/2 receiver's Wiener smoother uses the rung's configured Doppler
  (`TurboLinkConfig.doppler_hz`, `modem/turbo_link.py`), not the measured one. The measured value feeds rate
  selection only.

The miss rates split by whether B had a reading:

| G′ bursts (MPP) | B1 before its first reading | B1 after it | `main`'s rung 12 before | after |
|---|---|---|---|---|
| bursts, misses | 67, 5 (7.5%) | 83, 1 (1.2%) | 33, 1 (3.0%) | 137, 3 (2.2%) |

The split for B1 alone is not significant (Fisher p = 0.09). Against rung 12's early bursts it is p = 0.66. On MPG
B1 missed none of its 43 early bursts. So the two lost bursts read as fading draws on a 13.8 s key-down. The longer a
key-down, the more a single deep fade costs. That is a hypothesis; no measurement here isolates it.

## Consequences

- **OLLA:** OP1–OP3 hold as registered, so the fix is a merge candidate (the owner's call).
- **B1:** T1 fired by its letter. As the PRD registered, B1's landing call gets the reading as it is and the bars do
  not move.
- **Doppler tracker:** B1's three-burst wait for its first reading is a property of its pilot geometry, whatever it
  costs, and the ~10% under-read on the chain is untraced. Both belong to any later form of B1.
