# Sky tests 2026-11-07, 20 m: the 21:56 re-probe, the last session, and the night's totals

Dated record; not edited after the fact. It follows [`sky_tests_2026-11-07_20m.md`](sky_tests_2026-11-07_20m.md)
(sessions S1–S8, committed before S9 flew). Same station, antenna, drive and method (`real-HF`).

## The re-probe, 21:50 JST (4 FT8 CQs at 100 W, `results/ft8_probe/20261107T125644Z.json`)

65 receivers. New Zealand had faded: ZL4KYH −16 dB at 100 W, against −11 at 50 W at 19:53, about 8 dB down. The
strongest far spot was Adelaide (VK5ARG-2 +2 dB), then Tasmania (VK7ZBX −4) and Melbourne (VK3OA −6). Europe had
opened at −15…−24 (Italy, Switzerland, Slovenia, Austria, Sweden), too weak for the coherent rungs still open. Two
Adelaide Kiwis beside the +2 dB spotter were added to the roster (`c6f0484`).

## S9, 22:00 JST, 100 W, rungs 4, 12, 1, 12, 1, 4 (five frames per block)

| rung | frames decoded / attempted |
|---|---|
| 4 (control) | 45/50 |
| 12 | 0/50 |
| 1 | 0/50 |

Of the three Adelaide receivers only Ironstone Range recorded; the AREG and Barossa Kiwis returned no capture. One
rung-1 block printed +33.7 dB@4k with no decode: the SNR fallback's known nonsense value (`sky_tests_2026-10-09.md`,
"Open"), not a measurement. No readiness level moved.

## The night's totals (S1–S9)

* **Receivers:** 16 KiwiSDRs used, 12 recorded audio, **10 decoded at least one bit-exact frame** (New Zealand ×4,
  Sydney, Tasmania, Wellington, Adelaide Ironstone, Tokyo, Tokyo GNSS). Brisbane and Chiba recorded and decoded
  nothing, not even the CW ID; both Melbourne Kiwis, AREG Adelaide and Barossa never recorded.
* **Blocks:** 151 of 338 decoded bit-exact. **Frames:** 515 of 1275.
* **Readiness, unchanged by S9:** rungs 14, 5, 13, 11 and 2 at RRL 7; 12 and 1 at RRL 6; 14 of 16 rungs decoded on
  real HF. Rung 12 needs two more sessions with decodes; rung 1 more frames at a second receiver.
* **Not done:** the DD-retry replay of every capture (BACKLOG A-sky).
