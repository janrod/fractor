# The CW-ID control can now say "not heard"

**Evidence class:** `real-HF` for every capture of the 2026-09-27 15 m flights (12 keyed
sessions with a station ID, 43 receiver-sessions with a capture). The sensitivity row injects a
synthetic ID into those real captures. Harness: `scripts/run_cw_id_validation.py`. Rule:
`scripts/decode_cw_id.py`, called by `decode_sounding_session.py`.

## The problem

Each session keys "DE JA1CALL" in CW before the first block and after the last. The first
detector correlated the tone envelope's covariance with the keying pattern. It judged that
against the same statistic elsewhere in the capture. It could be trusted only when it said
HEARD:

- Covariance scales with power, so a loud stretch anywhere in the capture widened the null.
  The Philippines ID at +10.6 dB/100 Hz read z 3.
- A capture keyed end to end had no unkeyed stretch to build the null from, so it read z nan.
- A receiver that decoded rung 16 on 4 of 4 frames read "not heard" on both IDs.

## The rule

- **Statistic.** The Pearson r of the ID bin's power envelope with the keying template, from
  a Hann STFT with 100 Hz bins at a 5 ms hop. It is scale-free.
- **Null.** The same statistic over the same lags, at the same minute, in every other 100 Hz
  bin with |f − 1500| ≥ 400 Hz and |f| ≤ 0.42·fs (93–99 bins). `z` is r against the null's
  median and MAD.
- **Timing.** The search is held to ±1.0 s of the manifest key-on. The capture start comes from
  the filename, to the second; heard IDs sit at −0.66…+0.58 s. An ID whose best peak within
  ±4 s is outside that window, beating it by ≥ 0.05 in r, is `mistimed`. Our own other
  key-downs are excluded from that search.
- **Receiver verdict.** The IDs' r averaged at one common offset, since they share one
  recording clock, and judged against the null averaged the same way.
- **Floors.** The null's MAD is floored at 0.010, and `heard` needs r ≥ 0.15.
- **Verdicts.** `heard` needs z ≥ 6, r ≥ 0.15 and a peak that is not mistimed. `not heard` is
  z < 3, `indeterminate` is anything between, and `not covered` means no ID fell inside the
  capture.

## Falsifiers

These were written into the harness before its first run.

- **F1, false alarm.** "Heard" must fire at most 1% of the time on two sets of trials. One:
  each off-tone bin in turn stands in for the ID bin, judged against the rest. Two: the ID bin
  at fake key-on times in stretches where the manifest keyed nothing.
- **F2, positives.** The new rule must not call "not heard" at more decoding receivers than
  the old rule did.
- **F3, timing.** Every heard ID lies within ±1 s, and a receiver's heard IDs agree to ≤ 0.3 s.
- **F4, sensitivity.** Report the tone SNR at which the ID is heard at least 90% of the time.
  "Not heard" rules out nothing below that SNR.

## Results

Receiver-session level. Ground truth is one-sided: a receiver that decoded at least one data
frame bit-exact heard us.

| rule | decoded (n = 18) | no decode (n = 25) |
|---|---|---|
| old | heard 16 · **not heard 2** | heard 4 · not heard 21 |
| new | heard 17 · indeterminate 1 · **not heard 0** | heard 5 · indeterminate 1 · not heard 16 · not covered 3 |

- **The old rule's two misses are both fixed.** Philippines `005105Z` decoded rung 16 on 4 of
  4 frames. Adelaide `021236Z` decoded 2 frames. Its open ID fell before its recording
  began, and the old rule read the close ID at z 1.6, where the new rule reads z 24.
- **One decoding receiver reads indeterminate** (z 6.1): Philippines `005105Z`. Its two weak IDs
  agree on the offset (+0.08/+0.07 s). The same capture holds a CW signal near 1500 Hz, which
  produced two of the three off-time false alarms below and trips the timing check here.
  Indeterminate is the correct verdict for that capture.
- **Five no-decode receivers heard us.** Adelaide `010518Z`, the Philippines `010518Z`,
  `022520Z` and `023235Z`, and New Zealand `022520Z`. For them, a failed block means the rung
  failed, not the path. The Philippines `022520Z` is the +10.6 dB ID that the old rule read as
  z 3.
- **The old rule's one heard verdict that is gone** is New Zealand `005105Z`. It peaked 2.04 s
  from the manifest time and is now indeterminate.

Per ID at the 18 decoding receivers: old heard 28/36; new heard 31, indeterminate 4, not heard
1. The one "not heard" is Taiwan `021236Z`'s open ID at z 1.5; its close ID is z 56. A single
6 s ID can fade, so the receiver verdict is the test.

**F1 passes.**

| test | new rule | old rule |
|---|---|---|
| leave one bin out, per ID | 2/7068 (0.03%) | — |
| leave one bin out, joint | 0/3348 | — |
| ID bin at fake times | **3/1512 (0.20%)** | **33/935 (3.5%)**, at its own ±6 s search |

Two of the three off-time hits come from the capture with a CW signal at the ID tone.

**F2 passes**: the new rule has 0 "not heard" at decoding receivers, against 2. **F3 passes**:
there are no timing violations among heard IDs.

**F4.** A steady injected ID in real noise, 129 trials per point. SNR is the tone's power over
the noise in the ID's ~100 Hz filter:

| tone SNR dB/100 Hz | −16 | −10 | −8 | −6 | −4 | −2 | 0 | +3 |
|---|---|---|---|---|---|---|---|---|
| heard | 0.00 | 0.00 | 0.00 | 0.02 | 0.04 | 0.36 | 0.84 | 0.95 |
| not heard | 0.98 | 0.97 | 0.96 | 0.91 | 0.65 | 0.21 | 0.05 | 0.02 |

So "not heard" rules out a steady ID at or above ~0 dB/100 Hz, where it is wrong at most 5% of
the time. It says nothing about an ID below about −4 dB. That limit is for a steady tone: a
fading real-path ID is harder to hear, so a real "not heard" is weaker evidence than this table
suggests.

## Tried and rejected

- **Per-frame whitening** (divide each STFT frame by its median across the band). It did not
  fix the broadband-burst false alarm (z 37 → 29) and lost one decoding receiver.
- **50 Hz bins.** They are ~2 dB more sensitive on the injected steady tone. They are worse on
  the real IDs: z fell at every strong receiver, and one decoding receiver went indeterminate.
  The real IDs are spread or offset beyond a 50 Hz bin, so injection alone would have chosen
  wrongly.

## What was added after the first run, and why

The falsifiers came first; three parts of the rule did not.

- **The MAD and r floors.** The first run found a z 37 hit at Taiwan 08:04 with nothing keyed:
  a +15 dB broadband event at 9–15 s drove every null bin to the same r.
- **The timing check.** A synthetic test found that a 6 dB ID moved 3 s still read heard
  inside the window.

All three were then re-validated against the full set above.
