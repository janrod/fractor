# The deployable's CW station ID — does the peer still decode? (A8, 2026-09-27)

> **Superseded in part 2026-09-28 — the detector changed, and the table below is re-measured.**
> The tone-only excision described in pieces 1–3 broke the station's own dry run: frames are
> not scrambled, so a padded block codes to runs of one BPSK symbol, a carrier at exactly
> 1500 Hz. At +25 dB@4k a rung-0 DATA frame marked ~40 ms of itself, was zeroed, and the GUI
> argv dry run (`scripts/gui/tests/test_argv.py`) delivered 0/26 bytes. An all-zero 16-frame
> burst marks 8–88 such stretches on every coherent rung, spaced like Morse. The receiver now
> finds the peer's ID by the ON/OFF keying pattern of `DE <peer call>` (the callsign frame v4
> delivered): `radio.station_id.find_id`, a ±1 correlation of 20 ms tone marks against the
> rendered keying, accepted at 0.70; the worst data case scores ≤ 0.26, a clean ID ~0.83–0.97,
> and a faded ID holds ≥ 0.7 to about −6 dB@4k. A match may rest on the first 2 s of the ID when
> the window ends mid-ID, which the streaming ceiling needs (it fires ~5.4 s into a rung-8
> window; a full-length requirement lost 10/24 at +3 dB). No callsign known, nothing removed.
>
> Re-measured on `main` at `b310b34` + the fix, same instrument, 24 paired seeds:
>
> | rung | SNR@4k | none | id | silent | ctrl | id vs none (b:c) | capture stop past burst end, median: id / none |
> |---|---|---|---|---|---|---|---|
> | 8 | +3 | 24/24 | 24/24 | 0/24 | 24/24 | 0:0 | +3.32 / +2.75 s |
> | 8 | +10 | 24/24 | 24/24 | 0/24 | 24/24 | 0:0 | +0.23 / +0.13 s |
> | 16 | −8 | 24/24 | 24/24 | 24/24 | 24/24 | 0:0 | +7.11 / +12.94 s |
> | 16 | 0 | 24/24 | 24/24 | 24/24 | 24/24 | 0:0 | +13.42 / +12.99 s |
>
> `none`/`ctrl` rose from the table further down because receiver fixes merged to `main` since
> (the rung-16 5/24 flagged there is gone). The excision is inert on every ID-free window
> (0 discordant). Pieces 1–3 below still describe what is done; only "how the ID is found"
> changed.

Evidence class: **`passband-sim`**. Instrument: `scripts/run_station_id_tolerance.py`
(24 paired seeds per point, `ccir_moderate` + 8 Hz dial offset, 48 kHz card rate, noise
referenced to the burst's own power). Owner gate: `docs/devlog.md` "Owner gates taken
2026-09-27" item 4; design record `docs/reference/prd_station_identification.md`.

## What was built

`station_v0_03` keys `DE <CALL>` in CW (20 WPM, 1500 Hz, `radio/station_id.py`'s renderer).
The first key-down anchors a 600 s interval (its CONNECT/CONNECT_ACK carries the callsign on
the wire); a later key-down that would end past the interval carries the ID **in front of its
burst, in the same PTT key-down**; a session that keyed ends with a closing ID of its own. The
station refuses to start with no callsign or `N0CALL`, and no flag disables the ID.

## The falsifier, written before the sweep, fired on the first trial

*"If the `id` arm loses significantly against `none` (McNemar p < 0.05), the in-turn placement
is wrong."* The very first rung-8 trial at +10 dB@4k lost the burst behind the ID, and a direct
`AdaptiveLink.receive` check found why: **a full-level CW tone anywhere in the decode span —
before the burst or after it — made rung 8 decode 0 times**, while the same burst alone
decoded. A keyed tone is a constant envelope, a perfect Schmidl-Cox plateau, and the coherent
acquisition locks onto it. A tone 20 dB below the burst left the decode intact. So the receiver
had to learn to ignore its peer's ID; three pieces, each forced by a measurement:

1. **Excision** (`radio.station_id.excise_cw_tone`, installed by `build` as
   `AdaptiveLink.pre_receive`): 20 ms blocks where the three FFT bins at 1500 Hz own more than
   half the 200–2800 Hz power are zeroed. On a window with no ID it returns the same object, so
   the decode is byte-identical (`none` vs `ctrl` below: 0 discordant of 24 at every point).
2. **Leading-ID trim** (`trim_leading_id=True`): zeroing alone left the burst ~6 s into the
   span, and at rung 8 +10 dB the decode lost 4/24 and resolved ~3 s late on 6 more. When the
   window opens on a Morse cluster (≥ 4 elements, each ≤ 0.8 s, gaps ≤ 1 s, first within 3 s
   of the start, ≥ 1.5 s long) the span starts after it. A steady carrier or Morse that starts
   later in the window is never trimmed.
3. **Ceiling hook** (`StreamingReceiver.ceiling_extension`, set by `live()` to
   `peer_id_ceiling_extension`): the peer's ID pushes its burst ~5.8 s past a ceiling priced
   for the burst alone, and under fading the carrier tracker lets go during the ID — the
   delayed burst was lost to the ceiling at +3 dB. Asked **once**, when the ceiling is about to
   fire: if the window opened on a Morse cluster (`leading_id_end_s`), wait one peer ID
   longer (ID + 0.25 s gap + 0.5 s slack; 6.3 s for `JA1CALL`). An unconditional widening was
   measured first and rejected: it delayed every ceiling-resolved reply by ~6.4 s, which at
   rung 8 +3 dB and on every crawl-rung turn is most turns, not only lost ones.

## Result (shipped receiver)

Frames decoded bit-exact (one DATA frame per trial, CRC-checked and compared with what was
sent). `none` = today's burst at the turnaround; `id` = `[ID][0.25 s][burst]`; `silent` = the
same delay with the ID replaced by silence; `ctrl` = the `none` window through the pre-A8
receiver (no excision, no hook).

| rung | SNR@4k | none | id | silent | ctrl | id vs none (b:c) | McNemar p | capture stop past burst end, median: id / none |
|---|---|---|---|---|---|---|---|---|
| 8 | +3 | 20/24 | 21/24 | 0/24 | 20/24 | 0:1 | 1.000 | +3.32 / +2.75 s |
| 8 | +10 | 22/24 | 21/24 | 0/24 | 22/24 | 1:0 | 1.000 | +0.23 / +0.15 s |
| 16 | −8 | 5/24 | 24/24 | 14/24 | 5/24 | 0:19 | < 0.001 | +13.45 / +12.94 s |
| 16 | 0 | 13/24 | 24/24 | 21/24 | 13/24 | 0:11 | 0.001 | +13.55 / +12.99 s |

* **The falsifier does not fire on the shipped receiver.** Rung 8: 21 against 20 and 21
  against 22, one discordant pair each way. Rung 16: the ID arm is significantly **better**.
* **`silent` 0/24 on rung 8 is the control for piece 3, not a defect**: a burst late by 5.8 s
  with nothing at the head of the window is lost to the ceiling, exactly as it should be when
  the hook has no ID to see. Every real late burst behind an ID is preceded by one.
* **Rung 16's `none`/`ctrl` 5/24 at −8 dB is PRE-EXISTING and not caused by A8** (`ctrl` is
  the pre-A8 receiver and matches `none` seed for seed). A crawl burst arriving at the
  turnaround in an in-session streaming window, 3 dB above rung 16's −11.0 floor, decodes 5/24
  through the station chain; every such window resolves at its ceiling (19–20 of 24), because
  the full-band carrier tracker cannot see a crawl carrier at these SNRs. The ID arm decodes
  24/24 because the tone gives the tracker and the decode span an edge. Flagged, not fixed:
  it is a streaming-receive question for crawl rungs, outside A8.
* **Turn timing.** The sender's key-down is longer by the ID + gap (5.84 s for `JA1CALL`), at
  most once per 600 s (~1% airtime). The peer's reply after an ID window resolves 0.08 s
  (+10 dB) to 0.57 s (+3 dB) later than after a plain window at rung 8, and ~0.5 s later on
  rung 16; a window with no ID is untouched. The peer spends more receive CPU on an ID window
  (rung 8: 1.8 s against 0.3–0.7 s median, `process_time` on this Mac, a ratio not a budget)
  — 2.4–4.2 speculative decodes on Morse gaps, where a plain window runs 0–0.3. On a Pi that
  CPU is 4× larger; it is paid once per 600 s.
* **`--legacy-rx` is different**: a blocking record cannot be lengthened once started, so
  there every in-session window is widened unconditionally by one peer ID, and since that
  path keys at window end, every legacy turn is ~6.3 s longer.

## Limits

* `sim` channel, single seed-set, two rungs. Rungs 19/20/21 were not swept (rung 20's payload
  comb has tones at 1400/1600 Hz, 100 Hz from the ID — the excision's 20 ms blocks put them on
  nulls, and a synthetic FSK check stays untouched, but no rung-20 burst went through the chain).
* The excision would also zero a strong co-channel carrier within ~±50 Hz of 1500 Hz that
  dominates the band; such a carrier already defeats the coherent acquisition unless
  `--whiten` is on, and with `--whiten` the excision now runs first.
* The dry run (`--dry-run`) does not key the ID; `live()` does, and is tested with mocks.
* Nothing here is a ruling on any jurisdiction's identification rule.
