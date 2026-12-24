# The detected ACK sized for the SNR it arrives at (BACKLOG 2aa)

Status: built and merged 2026-12-05 (option A, owner; DS1 and DS3''' held). Was: draft, research (2026-12-03 evening); the falsifiers below are written before any build, the gate is the
owner's. Owner 2026-12-03: model drive in the simulators first (done on `research/drive-model`, unmerged), then this
through the gate; keying the ACK at the robust peak not taken. DS3 ran 2026-12-04 and fired by its letter, traced to
BACKLOG 2ac's path-dependent offset rather than the drive model
([record](../bench_results/drive_model_2026-12-03.md)); its re-registration is the owner's. 2026-12-04: option A built
(`build/2aa-option-a`), DS2 read as held on its trace and DS3 re-registered per ACK (owner, "approved", below); the
host band below is the open design question before DS1. 2026-12-05: DS3''' re-registered at one 7.6 dB gap, A-h GO (owner, below).

## The problem, measured

The detected ACK keys like the coherent anchor: mean power 0.0221 at the card with no drive set, where every robust
rung keys 0.1017, 6.63 dB more (`arq.phy.KEYED_POWER_*`, pinned by a test). `AdaptiveLink.transmit` sizes it with
`chips_for_floor(route rung's floor)`, as if it arrived at the robust frame's SNR. On air (s366, 2026-12-03) 0 of 7
were heard at -17 to -19 dB while 9 of 9 robust answers were
([record](../bench_results/dack_drive_gap_2026-12-03.md)). A second cause, the rig offset never removed on a robust
route, is a defect fixed apart (BACKLOG 2ac, `fix/dack-robust-cfo`).

The station's own gate (`scripts/run_dack_station_curve.py`, `arq.dack_curve`, `sim`, offset removed): the design
points hold (ccir_moderate: 4096 chips 40/40 at -10 dB, 8192 39/40 at -15, 24576 39/40 at -20). What each robust
route's ACK meets at that route's floor:

| route rung | floor | ACK arrives | keyed today | P(detect) moderate / AWGN | sized by arrival |
|---|---|---|---|---|---|
| 4 | -12.2 | -18.8 | 8192 | 0.81 / 1.00 | 24576 |
| 5 | -18.1 | -24.7 | 24576 | 0.09 / 0.69 | none: the robust frame |
| 6 | -22.7 | -29.3 | 24576 | 0.03 / 0.20 | none: the robust frame |
| 7 | -11.2 | -17.8 | 8192 | 0.87 / 1.00 | 24576 |
| 8 | -3.3 | -9.9 | 1024 | not measured | 4096 |
| 9 | -7.2 | -13.8 | 4096 | 0.95 / 1.00 | 8192 |
| 14 | -14.4 | -21.0 | 8192 | 0.35 / 0.95 | none (24576: ~0.87 / 1.00) |

## Research: what the incumbents do

- **VARA keys its ACK harder than its data.** Its acknowledgements are two parallel FSK modulations chosen partly for
  crest factor, 6 dB PAPR against 9 dB on data, "so the transmitter can run the short burst harder"
  ([`prior_art_arq.md`](prior_art_arq.md), the cheap ACK). Fractor's detected ACK does the opposite on a robust route:
  6.9 dB PAPR against the robust frames' 3 dB, at a lower peak.
- **Mercury puts control on the most robust mode** "so signalling survives when payload cannot" (same section).
- PACTOR's control signals: geometry published, keying level not.

So the baseline to copy is that an acknowledgement arrives at least as strong as the frames it answers for. The
detected ACK is Fractor's improvement in airtime (12.3 s against a 46-52 s robust KEEPALIVE at the deepest length);
the improvement only holds where it is heard.

## Options

| | option | wire | cost |
|---|---|---|---|
| A | size by the arrival SNR: `chips_for_floor(floor - keyed gap)`; where no length reaches, answer with the coded robust control frame | none | rungs 5, 6, 14 answer in 46-52 s instead of 4-12 s; heard as the robust frames are (s366: 9 of 9) |
| A' | as A, but by the measured gate curve (P(detect) >= 0.95 on the route's channel class) instead of the design points | none | rung 14 keeps a 24576-chip ACK where AWGN-like, the robust frame where it fades; needs a channel-class estimate the station does not have |
| B | a longer design length (e.g. 49152 chips, 24.6 s) the listener also searches | a new code length: the v10 freeze | covers rungs 5 and 14 at about -23 dB; detector CPU and the search's false-alarm split grow |
| C | a constant-envelope code (MSK chips) keyed at the robust peak | the ACK waveform: a wire change | closes the gap at source (as VARA does); its emission through the PA unmeasured (G2) |
| D | key the ACK at the robust peak | none | not taken (owner 2026-12-03) |

Recommendation for the gate: **A**, the smallest change that removes the outside-design keying, copying Mercury's rule
at the routes no length covers. A' and B are improvements to measure after A on the drive-modelled simulators; C is
the right long-term shape but is a wire change past the freeze.

## Falsifiers, written before any build

On `research/drive-model` (stack-sim `--drive keyed --snr-ref robust`, lockstep, the deep real-time cells of 2u at
-12.5 and -13 dB on AWGN and `moderate`, seeds 1-6; protosim `drive="keyed"` on the deep fade cells), A against
`main` on the same harness:

- **DS1** A delivers less than 0.95x `main`'s summed bytes over summed time on the deep cells.
- **DS2** any coherent-route cell decides differently (A changes only robust routes; phase C lockstep must be 33/33
  identical).
- **DS3** the drive-modelled harness does not first reproduce the bench: on `main`, keyed, at a robust label of -18
  dB the detected ACK must be heard in under half of its key-downs (s366: 0 of 7, with the offset unremoved), and at
  -13 dB in most (s365: 5 of 5). A harness that fails this is not used for DS1.
- **DS4** on the bench, at -15 to -19 dB, any robust-route answer under A unheard where the same session's robust
  frames are heard (counted against s366's 0 of 7).

## 2026-12-04: DS2 read, DS3 re-registered, the host band

Owner 2026-12-04 ("approved", after [`dack_offradio_2026-12-04.md`](../bench_results/dack_offradio_2026-12-04.md)).

- **DS2 held on its trace.** 29 of 33 identical; the four differ only because the listener no longer probes for a
  code no peer keys under A (20 ms, no rung, frame or key-down count moved). The bar reads "no rung, frame or count
  change" from here on.
- **DS3'' (registered 10:39 JST, before any flight; s382-s384 are not re-scored).** Each detected ACK keyed in a
  flown session gets its own arrival SNR: the receiving end's SNR reading of the keyer's nearest heard robust frame
  on the same path (the window before or after), less the keyer's family gap at its logged drive (6.63 dB uncapped;
  under a peak cap the PAPR difference, 3.9 dB at the FTX-1F's 0.15). Its P(heard) is read off the 200-trial
  station-gate curve (AWGN rows on dummy loads, `moderate` on the sky; linear in dB between rows, clamped at the
  ends). DS3'' fires if the heard count falls outside the 90% interval of the Poisson-binomial over those P. An ACK
  whose keyer has no heard robust frame in either adjacent window is outside the count, reported with its window
  (the path's loss, DS4's rule). The one-median-a-session rule (DS3') is retired: the bench path swings 5 dB frame to
  frame, so a session median cannot see one dip.
- **The host band (open, before DS1).** Under a host only rungs 4, 5, 7, 8 and 9 carry data (rungs 6 and 14 already
  carry 0 blocks in a 45 s turn on `main`), and A changes no rung's block count. Below -17 dB lean control routes to
  rung 6 (`_DEEP_LEAN_BELOW_DB`), whose 96-bit frame keys 45.8 s. Between rung 5's floor (-18.1) and -17 dB a host
  turn under A is 17.7 s data + 2 s turnaround + 45.8 s reply = 65.5 s, past the 45 s cap and Pat's 60 s timeout,
  where `main` keys a 12.7 s code (32.4 s). Elsewhere A fits (rung 4 44.4 s, rung 5 above -17 dB 37.4 s, rung 7
  40.3 s). Two answers:
  - **A-h**: on a host session, where the reply would be the rung-6 lean frame, key the 24576-chip code as `main`
    does. A missed code costs a retransmit; a frame that overruns the host's timeout costs the session.
  - stop data under a host below -17 dB (rung 5 priced with the 45.8 s reply carries 0 blocks).
  Recommendation: A-h, since it is today's behaviour in a band the host cannot otherwise use. Its falsifier, before
  the build: on the drive-modelled stack-sim's host cells at -17.5 dB@4k, A-h delivers less than `main`, or any turn
  exceeds 45 s.

## 2026-12-05: DS3''' and A-h

Owner 2026-12-05 06:00 (the recommendations, after
[`dack_k2_coreaudiod_2026-12-04_evening.md`](../bench_results/dack_k2_coreaudiod_2026-12-04_evening.md), where DS3''
fired on its drive model: the FTX-1F's capped codes arrived 5.6-8.2 dB under its robust frames, not 3.9; the
IC-7300's 7.4-7.9, not 6.63).

- **DS3''' (registered 06:06 JST, before any flight; K2's s386-s389 are not re-scored).** DS3'' word for word, with
  one family gap for every keyer and drive: 7.6 dB (6.63 + 1, the K2 replay's mean over both rigs). The capped and
  uncapped split is dropped.
- **A-h GO.** Built on `build/2aa-option-a`, then DS1 on the drive-modelled stack-sim before any merge. Its falsifier,
  as written above and unchanged: on the host cells at -17.5 dB@4k, A-h delivers less than `main`, or any turn exceeds
  45 s.

**Correction (2026-12-05 06:10, before any A-h build).** The host band above repeats the error corrected in
[`prd_deep_rungs_2026-11-29.md`](prd_deep_rungs_2026-11-29.md) ("Correction", 2026-11-29 19:20): the deployable never
applies the 45 s whole-turn cap. Every caller of `turn_layer.n_max` and `full_turn_s` (`arq/link.py`,
`arq/rate_control.py`, `arq/streaming_rx.py`) uses `host=False`; only `arq/tests/test_turn_layer.py` asks for
`host=True`, so option A's `_reply_s` change prices nothing a station keys. Behind a host the TNC's 15 s `BUFFER`
refresh (`scripts/stations/fractor_tnc.py`, `_buffer_refresh`) keeps Pat's 60 s timeouts satisfied through a long
key-down, as it does through rung 14's one block. Under option A a host turn between -18.1 and -17 dB therefore costs
the 45.8 s rung-6 reply's airtime against `main`'s 12.7 s code, not the session. A-h is not built until the owner
re-reads it on this premise; DS1 measures that airtime cost either way.

**DS1 (2026-12-05, `stack-sim`, [record](../bench_results/ds1_option_a_2026-12-05.md)) holds by its letter: A at 1.023x
`main`** over the 24 cells, 48 of 48 sessions bit-exact (AWGN 0.970x, `moderate` 1.077x, the latter carried by one
seed's fades on `main`: without it 0.974x over 23). Provisional on DS3 (unmet by its letter; the harness's 6.63 dB gap
favours `main`'s codes by ~1 dB against the bench). Option A's merge is the owner's.
