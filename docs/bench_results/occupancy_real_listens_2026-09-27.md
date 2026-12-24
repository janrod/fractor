# The channel scanner on the real band: AGC recovery was the false busy

**Evidence class:** `real-HF` replay (receive only) of the 21 listens saved by the three
`--channel-plan` walks of 2026-09-27: 01:18, 07:56 and 08:00 UTC, on 15 m, IC-7300. Plus `sim`
for the synthetic controls. Harness: `scripts/run_occupancy_real_listens.py`. Rule:
`modem/channel_occupancy.py`, `agc_recovery_mask`.

## The problem

The walk refused the 08:00 session because every channel read busy. Three channels the owner
had cleared by ear read busy on the modulation check (p80 − p20 of in-band power in 100 ms
frames, 2.0 dB threshold), and none of them had a narrowband peak:

| channel | time (UTC) | modulation spread |
|---|---|---|
| 21.130 | 01:20 | 2.9 dB |
| 21.160 | 08:01 | 2.3 dB |
| 21.180 | 08:02 | 22.9 dB |

21.180 also tripped A8's onset detector. The CW detector agreed with the owner's ears every
time.

**The replay reproduces the manifests**: the worst modulation-spread difference across all 21
listens is 0.007 dB. The saved WAVs are peak-normalised int16, and the statistic does not
depend on scale.

## Mechanism

The level track of each false-busy listen shows the same shape:

1. One 5 ms sub-frame rises +7 dB. This is the audio side of an impulse that the RF side saw far
   louder.
2. The whole audio level then falls 15–41 dB within 10–20 ms.
3. It climbs back at ~5–6 dB/s over several seconds.

That is the rig's AGC, attacking on the impulse and decaying slowly. The noise blanker cannot
see it: the audio spike is under its 10 dB bar. The hole it leaves is the largest "modulation"
in the listen. An occupant can only add power, so a level below the channel's own floor that
then climbs back is the receiver, not the channel.

## The change

`agc_recovery_mask` is excision, not a threshold change. It finds a 20 ms sub-frame at least
10 dB under the median of the previous 1 s. The event counts only if two more things follow:

- the level stays at least 5 dB down for 0.3 s, which rules out syllable troughs and CW element
  gaps;
- it then climbs at ≥ 2 dB/s over the next 1 s.

The excised span runs until the level is back within 2 dB of the reference. The modulation
statistic skips those samples. The energy detector gets the audio with them cut out rather
than zeroed, because a zeroed hole would read as a new floor followed by an onset. An occupant
that stops mid-listen leaves a flat floor, fails the climb, and is not excised; the tests
assert that. `agc_drop_db = 0` restores the shipped rule.

## Results on the real listens

Ground truth is the owner's ears on 2026-09-27, per dial rather than per minute. 21.090, 21.110
and 21.120 were busy (CW); 21.130, 21.160 and 21.180 were free.

| listens | shipped rule reads busy | new rule reads busy |
|---|---|---|
| owner-busy dials (9 listens) | 9/9 | **9/9**, every one via a narrowband peak |
| the three owner-free listens above | 3/3 | **1/3** (21.130 at 01:20) |
| 21.130 at 07:58 and 08:01 | 2/2 | 2/2, both with a narrowband peak (38–55% of frames) |
| unlabelled dials (21.080 ×3, 21.100 ×3, 21.170) | 7/7 | 7/7 |

- **21.160 and 21.180 are cleared.** Each listen had one AGC event, covering 13% and 44% of the
  listen, and modulation falls to 1.6 and 1.1 dB.
- **21.130 at 07:58 and 08:01 is ambiguous, not a false busy.** Both listens have persistent
  narrowband peaks, which the owner's check hours earlier would not have seen.
- **21.170 (unlabelled) still reads busy.** Its modulation falls 10.7 → 3.2 dB, and the onset
  detector still fires.

On the synthetic controls, 15 s listens with seeds 10000+i:

| case | shipped | new |
|---|---|---|
| white / rig-filtered / QRN 5/s +30 dB | 0/200 each | 0/200 each |
| AGC dip 35 dB at 5.5 s, 6 dB/s | **200/200** | **0/200** |
| AGC dip 20 dB at 3 s, 5 dB/s | **200/200** | **0/200** |
| CW −12 / −13 / −14 dB@4k | 40/40, 20/40, 1/40 | unchanged |
| SSB-like −3 / −4 / −5 dB@4k talk power | 37/40, 13/40, 0/40 | unchanged |
| SSB-like +20 dB@4k | 40/40 | 40/40 |
| wideband onset at 7.5 s, 0 dB@4k | 20/20 | 20/20 |
| wideband that stops at 7.5 s, 0/+10/+20 dB@4k (test) | 10/10 each | 10/10 each, 0 AGC events |

No reach figure moved.

## What this does not settle

One owner-free listen still reads busy: 21.130 at 01:20. It has 2.9 dB of modulation, no peak
and no AGC event.

**The level track cannot separate it from a weak speech-like occupant.** Detrending by a 2 s
running median leaves 2.8 dB; the synthetic SSB-like signal at −2 dB@4k gives 2.4 (2.2–3.0),
and the noise-only control 0.6. Upward-only statistics do not separate them either.

Moving `mod_db` from 2.0 to 3.0 would clear the listen with a 0.1 dB margin. It would also move
the SSB-like 50% point from −3.8 to about −0.7 dB@4k, a ~3 dB loss of speech reach (0/40 at
−3, 2/40 at −2, 17/40 at −1, 31/40 at 0 dB, measured). And it would be fitted to a single point. **So no threshold was
moved.** Two explanations fit this listen, and nothing in the saved data tells them apart:

- the channel was free and this is the noise's own slow variation on this rig;
- there was weak speech the owner did not hear at 01:20.

**What would settle it:**

- **Labelled free listens.** Twenty or more 15 s listens on channels the owner confirms empty at
  the moment of listening, logged with the minute, on at least two bands. That gives the real
  rig's noise-only distribution of the statistic, and `mod_db` then goes at its 99th percentile
  rather than at a synthetic noise's.
- **A dummy-load control through the same receive chain**, which bounds what the receiver and
  AGC contribute with no band at all.
- **One labelled SSB over at a measured level** (an S-meter reading converted to dB@4k), so the
  speech side of the threshold is anchored on a real signal and not only on `ssb_like`.
