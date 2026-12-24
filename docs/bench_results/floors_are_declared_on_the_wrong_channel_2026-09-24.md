# Every robust rung's floor is optimistic on slow fading — and slow fading is what we fly

**Evidence class:** `sim`. Rungs 16/17/18 read from the shipped `arq/fer_surface_crawl.py`;
rungs 19/20/21 measured 2026-09-24 on the same grid and harness
(`run_crawl_fer_surface.py`, 128 blocks/point, own acquisition, 8 Hz CFO).

## The finding

Threshold at which each rung reaches **FER ≤ 0.10**, minus its declared floor. Positive means
the channel is **harder** than the declaration — the floor is optimistic there.

| rung | `static` | **`good` 0.1 Hz** | `moderate` 0.5 Hz | `poor` 1 Hz | `flutter` 10 Hz |
|---|---|---|---|---|---|
| 16 | −4.0 | **+1.5** | −1.0 | −2.0 | −2.5 |
| 17 | −1.5 | **+2.0** | −0.5 | +0.0 | −0.5 |
| 18 | −1.5 | **+2.5** | +0.0 | −0.5 | −0.5 |
| 19 | — | **+0.5** | −1.0 | −1.0 | −1.5 |
| 20 | — | **+2.0** | +0.0 | +0.0 | −3.0 |
| 21 | — | **+3.0** | +0.0 | +0.0 | −1.0 |

**`good` is the only channel on which any robust rung's floor is optimistic, and it is
optimistic for every one of them** — +0.5 to +3.0 dB, mean **+1.9 dB**. Every other channel
meets or beats its declaration. Six rungs, five channels; this is not a mid-ladder artefact.

Every declared floor also matches its `moderate` column almost exactly (deltas −1.0…+0.0),
which is simply confirmation that `moderate` is where they were declared.

## Why it matters: the median real path is not `moderate`

The sounding campaign measured Doppler spread on real captures: **median 0.239 Hz**, p90 1.145,
max 2.428, with 35% above 0.5 Hz (`sounding_campaign_2026-09-18.md`). `good` is 0.1 Hz and
`moderate` is 0.5 Hz, so **the median measured path sits between them and nearer `good`** — while
every floor in the family is a `moderate` number.

So for the median path the declared floors are optimistic by somewhere between zero and the
1.5–3.0 dB above. That is a systematic bias in the direction of over-claiming, on the channel
class the station actually flies.

## It reconciles two results that looked contradictory

Rung 16 has decoded **5–6 dB below** its declared floor on air (≈−17 dB@4k, re-scored per frame 2026-09-27, `corpus_redecode_per_frame_2026-09-27.md`), which reads as the floors being
*conservative*. This says they are *optimistic* on slow fading. Both are true, and it is one
mechanism.

On slow fading the FER ramp is **broad**: rung 19 on `good` runs 0.27 → 0.02 across three dB
where `moderate` falls 0.29 → 0.00 across two, and `cliff_width_2026-09-23.md` measured the
transition width as monotone in fade rate (9.4 dB on `good`, 2.3 on `flutter`). A broad ramp
produces occasional successes far below the 90% point **and** pushes the 90% point itself
higher. The lucky deep decodes and the optimistic floor are the same phenomenon seen from two
ends.

This is the third independent measurement of the same slow-fading behaviour in 24 hours, with
`cliff_width_2026-09-23.md` (transition width) and `burst_position_2026-09-23.md` (positional
decay within a burst appears only on slow channels). The common cause: one frame under 0.1 Hz
spans roughly one fade state, so its outcome is a draw from the fade distribution rather than a
threshold crossing.

## What this does NOT establish

* **That the floors should be re-declared on `good`.** That is an owner gate touching every
  robust rung and the controller's selection, and it would make the ladder more conservative
  everywhere — costing rate on the 35% of observed channel-time above 0.5 Hz, where the current
  floors are already met or beaten by up to 3.0 dB.
* **That the coherent family shares the bias.** Rungs 0–8 are priced on `arq/fer_surface.py`,
  which has only `good` and `moderate` columns and was not examined here.
* **A number for the median path.** 0.239 Hz is between two measured columns; nobody has
  measured the ladder at 0.239 Hz. Interpolating a fading threshold between two profiles is a
  guess, and this project has retracted enough of those.

The cheap next step, if it is worth pursuing, is a column at the **measured median** rather than
an argument about which standard profile to prefer.
