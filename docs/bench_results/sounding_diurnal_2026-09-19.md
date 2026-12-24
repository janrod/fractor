# The diurnal channel: a full working day of one ionosphere, and a ninth artifact

**Evidence class:** `real-HF-channel`. Real paths, real ionosphere, GPS-disciplined receivers,
nothing transmitted and nothing decoded. Fractor's own `real-HF` rows stay empty — that is the
active leg's job (`docs/reference/prd_channel_sounding.md` §3).

**Why this campaign.** The overnight campaign
(`sounding_campaign_2026-09-18.md`) ran 14:35–18:00 UTC and found that no path stayed inside one
CCIR profile. It could not say whether that was a night-time property. This one runs 02Z–12Z —
**JST 11:00 to 21:00**, the working day at the station's own location — on the same roster, the
same harness and the same estimators.

## Headline

| | overnight (3 h) | this campaign (10 h) |
|---|---|---|
| usable captures | 51 | **100** |
| median spread | 0.239 Hz | **0.433 Hz** |
| p90 | 1.145 Hz | **1.221 Hz** |
| max | 2.428 Hz | **2.757 Hz** |
| **above 0.5 Hz** (off the shipped FER surface) | **35%** | **49%** |

**Half of daylight channel-time sits off `arq/fer_surface.py`.** Above 0.5 Hz
`arq.rate_control._channel_for` returns `None` and the controller abandons the goodput
criterion for the error-free rule, with a hard ceiling of r5 = 2757 bps at any SNR. The
overnight campaign put that at a third of channel-time; in daylight it is half.

Whether that ceiling is protecting the link or costing it is measured separately and the
answer is *both*, depending on delay spread — which a carrier structurally cannot measure
(`measured_surface_2026-09-19.md`). This campaign raises the stake on that question; it does
not settle it.

## Every path still moved, in daylight too

| path | km | n | range (Hz) | ratio | median |
|---|---|---|---|---|---|
| BPM5 → tokyo (mid-latitude) | 2707 | 12 | 0.008 – 0.749 | **97.9×** | 0.088 |
| BPM10 → fairbanks (auroral) | 7096 | 21 | 0.062 – 1.345 | 21.7× | 0.393 |
| BPM10 → philippines (equatorial) | 3018 | 19 | 0.146 – 2.757 | 18.9× | **0.800** |
| BPM10 → tokyo | 2707 | 18 | 0.093 – 1.488 | 16.0× | 0.323 |
| BPM5 → fairbanks | 7096 | 21 | 0.158 – 1.485 | 9.4× | 0.423 |
| BPM5 → philippines | 3018 | 7 | 0.551 – 1.520 | 2.8× | 1.089 |

The overnight finding replicates: **no path stayed inside a single CCIR profile band**, on a
second corpus twice the size over a different part of the day. The equatorial path is the
fastest by median, as it was overnight.

## The diurnal shape

| UTC | JST | n | median | p90 |
|---|---|---|---|---|
| 02Z | 11:00 | 9 | 0.427 | 0.676 |
| 03Z | 12:00 | 9 | 0.250 | 0.616 |
| 04Z | 13:00 | 10 | 0.321 | 0.920 |
| 05Z | 14:00 | 8 | 0.649 | 1.468 |
| **06Z** | **15:00** | 9 | **0.981** | 1.220 |
| 07Z | 16:00 | 9 | 0.578 | 0.923 |
| 08Z | 17:00 | 6 | 0.387 | 0.816 |
| 09Z | 18:00 | 11 | 0.254 | 1.215 |
| 10Z | 19:00 | 13 | 0.325 | 1.165 |
| 11Z | 20:00 | 12 | 0.586 | 1.088 |
| 12Z | 21:00 | 4 | 0.928 | 2.369 |

There is a mid-afternoon peak at 06Z (JST 15:00) where the **median alone reaches 0.981 Hz** —
the whole hour is off the surface, not just its tail — and a second rise after 11Z as the paths
go into darkness. The quiet window is late morning and early evening.

**Read this shape cautiously.** Each hour is 4–13 captures across an unbalanced mix of paths,
so an hour's median is partly which path happened to answer. The per-path ranges above are the
better-supported statement; this table is a sketch.

## What the controls killed: the ninth artifact

Two captures reported **27.9 Hz and 34.7 Hz**, both clearing the 20 dB presence gate at 20.8
and 21.4 dB. Read back from raw IQ, the Thailand record sits flat at **−76 dB across all ten
tenths** of its 300 s, with gain-process power spread evenly over the full ±100 Hz band. There
is no carrier in it.

The full diagnosis, the four guards that were built and rejected first, and the method limit it
exposes are recorded once, in `sounding_campaign_2026-09-18.md` §"The ninth, and why the
presence gate did not catch it". In short: the spread estimator is exact to −15 dB gain SNR and
then shatters; the guard that works is a **resolution** criterion (`fd ≤ gain_fs/10`), and it is
a partial defence that catches 38% of pure-noise records.

**The artifact did not drive any conclusion here, which is the point of recording it.** Against
the same corpus before and after the guard:

| | before | after |
|---|---|---|
| usable | 94 | 100 |
| median | 0.470 Hz | 0.433 Hz |
| p90 | 1.221 Hz | 1.221 Hz |
| max | **34.741 Hz** | **2.757 Hz** |
| above 0.5 Hz | 50% | **49%** |

The headline moves by one point. What changes is the maximum, from a physically absurd 34.7 Hz
— which would need roughly 500 m/s of reflector motion at 10 MHz — to an ordinary 2.757 Hz.

The overnight corpus was re-checked against the same guard: sessions B and C are clean, and
session A's single over-10 Hz record is the already-documented RWM pulse-train artifact, which
this guard would also have caught. **The published overnight figures stand unchanged.**

## Method and limits

- Harness `scripts/run_sounding_campaign.py`; recomputation from raw IQ
  `scripts/reanalyze_sounding_captures.py`. Every figure here is recomputed from the raw IQ
  (1.6 GB kept), not taken from the campaign's own log.
- Transmitter **BPM** (Pucheng, China) on 10.000 and 5.000 MHz. Receivers: tokyo, fairbanks,
  philippines, thailand. AGC off at fixed gain, IQ with GNSS timestamps.
- 123 captures recomputed, **100 usable (81%)**. Rejections: 9 `unresolvable`, 6 `no_carrier`,
  5 `gapped`, 2 `thin`, 1 `offset`.
- **The roster is not balanced across hours**, and thailand contributed only 2 usable captures.
  Path comparisons are sound; hour-to-hour comparisons are weaker.
- One transmitter, four receivers, one day, one point in the solar cycle. Nothing here
  generalises to other seasons or other geometry.
- **Still no delay spread.** A carrier is one tone. That is the active leg's job, and this
  campaign's 49% figure is the strongest argument yet for running it.
