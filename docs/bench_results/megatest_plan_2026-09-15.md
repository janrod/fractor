# Megatest plan — FTX-1F ↔ IC-7300, morning of 2026-09-15

Evidence class for every result below: `SSB-pair` (28.580 MHz PKTUSB, dummy loads, AirSpy HF+ control), unless marked `sim`.
Prepared overnight 2026-09-14 while the radios were offline; values marked **PENDING** are filled in when the overnight
branch work lands. Run log for the evening that motivated it: [`ws2_on_air_2026-09-14.md`](ws2_on_air_2026-09-14.md).

## Hard limits (unchanged)

- Transmit into dummy loads only.
- IC-7300: never above 10 W on this bench; the harness asserts power (`assert_power_safe`), sessions run ~0.4 W.
- FTX-1F: 6 W maximum; sessions run 5 W.
- PTT is read back 0 on both rigs after every session; a transmitter is never left keyed. `megatest_run.sh` stops the
  block on any PTT, harness, RF-gain or squelch anomaly.

## Owner bench setup (before anything keys)

Every item below cost a keyed session on 2026-09-14.

1. **IC-7300 RF/SQL knob.** In SSB modes the knob is RF gain, and turning it down to open the squelch took RF gain to 0,
   which silenced all reception. Set the menu so the knob controls squelch only (RF gain fixed at maximum), or leave the
   knob at full RF gain; squelch open. Do not touch it during a block — it overrides a CAT-set RF gain.
2. **Codec levels.** FTX-1F codec ("USB Audio Device") −18 dB, IC-7300 codec ("USB Audio CODEC") −12 dB, both unmuted.
   At −12 dB the FTX-1F overdrove (RF +7.5 dB, the IC-7300's SNR of it 19 → 12 dB).
3. **Mac default output = built-in speakers.** A USB reconnect made the FTX-1F codec the default output at volume 0,
   muted: the radio keyed and emitted no RF while every software stamp looked normal.
4. Both rigs PKTUSB on the same dial.
5. `zsh docs/bench_results/two_station_bench/bench_preflight.sh` must print `PREFLIGHT OK` (read-only; checks all of the
   above plus PTT and leftover processes). Build its helper once: `swiftc -O codec_level.swift -o codec_level`.

## Code under test

- Branch `review-hardening-and-olla`, code at `37efd15` (later commits are docs only; `git log --oneline -1` on the
  bench host must show `37efd15` or a docs-only descendant). Includes decision 2 (detect CPU budget, `7ff012f`), fix A
  (third anchor decode pass, `8933a8c`), bench tooling (`f31b744`), the block J recorder (`37efd15`) and the overnight
  fixes below.
- Receiver multi-frame slot-count fix, merged and pushed as `2ab068b` (`sim`). Decode slots are now sized on the burst
  structure (`RungLink.slots_in_span`: one preamble, then the in-burst frame period — rung 5: 0.3525 s, not the
  0.4592 s standalone frame). Before it, a 5–8-frame burst (rungs 0–7; 14 on rung 8) lost its last, `end_of_turn`
  frame and the window ran to its ceiling. Seeded-random payload at +17 dB@4k, M4, seeds 1–4: 3 kB went from 3
  timeouts and ~70 s to 0 timeouts and 44 s; 6 kB from 6–9 timeouts and 114–141 s to 0 timeouts and 60 s. Full suite
  1838 passed; wall-clock gate 9/9 (median cycle 3.72 → 3.60 s); Pi sweep 10/10 (key-downs 10 → 6, cycle 7.275 →
  6.675 s); pins moved on one traced mechanism (a 1-frame window now charges one slot fewer).
- SNR noise-gap estimator fix, merged and pushed as `6f86076`. Gates on the merged tree: full suite 1919 passed;
  wall-clock gate 9/9 and Pi sweep rows identical to the slot-fix baseline; station-sim gate 5/5 bit-exact with SNR
  error −0.1/−0.2 dB, identical to before. Every
  estimator took all audio before the preamble as noise, so a previous burst's tail pulled the reported SNR and the
  demodulator's noise variance down, by up to ~15 dB (5 of 214 on-air reports were > 2 dB low). One estimator now
  grows the noise window backwards from the guaranteed lead silence and stops at the first block whose power is
  statistically inconsistent. `sim`: a tail just before the lead at a true +17 dB now reads +16.7…+16.8 dB (was
  +2.1…+3.8); deep-SNR precision unchanged; delivery unchanged per family; full suite 1906 passed on its own base.
  Limit: at deep SNR a tail too weak to detect still biases the estimate (documented; owner-gate proposal to measure
  noise inside the burst from unused FSK tone bins).
- Per-pass decode-slot sizing, merged and pushed as `b137067` (`sim`). Every decode pass used the newest commanded
  rung's slot count, so a burst still flown at a faster previous rung — the crossing case after a rate change — was
  under-slotted: 34 of 72 coherent rung pairs lost frames. Rebuilt cases 7/5 × 11, 8/5 × 5 and 6/3 × 5 at +17 dB@4k sat
  at the 28 s ceiling; fixed they resolve at 2.8–5.1 s. The anchor pass had also been over-slotted (up to 5.4×), so
  virtual durations drop: +12 dB field session 26.84 → 25.51 s. Full suite 1932 passed; wall-clock gate 9/9 (only
  virtual duration moved); Pi sweep rows and station-sim table identical. This bears directly on block C, which forces
  a rate change mid-session.
- Wall-clock sim made faithful to the idle blind gap, merged and pushed as `120d437` (instrument; full suite 1950
  passed, 11 expected failures). The sim now decides window extension on the receiver's poll grid, charges onset
  localization after the stop (so the next idle window opens late, as on air), and lets a receive that runs past its
  close hear later peer bursts. Strict-xfail tests reproduce the gap. M4 gate 9/9 with key-downs unchanged; Pi sweep
  byte-identical; the +12 dB field pin moves to 26.199 s (median cycle 3.756 s) from the localization charge.
- Not included: decision 3 (anchor-first decode). It was built and passed its gates but failed its falsifier in sim,
  so it is parked on local branch `decision3-anchor-first-falsified` (see block B).
- **Not in the code, owner decision at the start:** the idle blind-gap fix (options below).

## Blocks

Run with `docs/bench_results/two_station_bench/megatest_run.sh BLOCK N` (each session = both directions, 3000 B
Winlink-sized text unless stated). After each block: `megatest_summary.py <root>` — bit-exact from each responder's
`received:` line, clean close, lateness verdict per station, CONNECT attempts, reply latency, decode passes,
anchor_first, drive-step records. Data under `~/fractor-bench-data/2026-09-15_megatest/`.

Ordered cheap to expensive; a failed block stops the sequence until it is understood.

| Block | What it proves | Sessions | Setup | Pass criteria |
|---|---|---|---|---|
| A | Baseline regression of the integrated head | 3 | defaults | bit-exact 6/6, clean close 6/6, reply-latency medians no worse than 2026-09-14 night (IC-7300 0.28–0.50 s, FTX-1F 0.38–0.55 s); lateness verdict PASS except the known idle-gap CONNECT misses |
| B | *Dropped:* decision 3 is not in the code under test | — | — | Built exactly as gated and every gate passed (full suite, wall-clock and Pi gates identical, field pin unchanged), but in sim it trips the owner's falsifier. The tracker reads a one-frame anchor burst as 1.4 s (model 1.317 s), which is within 0.1 s of data bursts on rungs 0/5/6/7, so it fires on 10/40 anchor windows, never in the gate sessions, and false-fires on 13/160 data bursts (one extra pass each, no loss). Parked on local branch `decision3-anchor-first-falsified` (`267ae20`) for an owner call on the estimator |
| C | Fix A's third pass on air | 3 | incompressible 3 kB (`random_ascii_3000.txt`), default max burst 16, `MT_DRIVE_STEP_DB` = −18 − 6 = −24 on the FTX-1F initiator | the IC-7300 sends ≥ 2 distinct rate reports and decodes the DISCONNECT on pass 3 (`decode_passes` 3), bit-exact, clean close; codec restored to −18 dB after every session |
| I | Long QAM bursts (slot-count fix) | 3 | incompressible 6–10 kB, default max burst | every ≥ 5-frame burst resolves on `end_of_turn` (no ceiling), bit-exact, no timeouts |
| E | SNR report accuracy | rides along A–I | none | per window, reported `snr4k_db` vs the AirSpy-decoded SNR of the same burst: no low outliers (> 2 dB below the direction's median) on coherent rungs |
| D | Idle blind gap, if an option is approved | 3 + 3 | option off vs on, same levels | CONNECT misses: on-air baseline 1–3 per session (sessions 141–143); with the option, 0 and lateness verdict PASS at all four stations |
| F | Low SNR and floor | 2 + 2 | reduced IC-7300 drive (`TX_PEAK_IC7300`), 29 B floor session | delivery, rate downshift, decision 3's no-estimate branch exercised |
| G | Soak | 10 | defaults | counts of CONNECT retries, late replies, ceiling stops; no PTT or harness anomaly |
| J | Burst-length evidence for decision 3 (no code change; recordings only) | 2 per case | `record_bursts.py` (not a session; see the block J procedure below) keying rung 7 × 2, rung 1 × 5, rung 0 × 5 and rung 2 × 5 bursts (the data lengths nearest the 1.3246 s anchor) plus rung-8 anchors, both directions; then an anchor sweep with the drive stepped down in 3 dB steps (software gain) until decode fails | captures saved with rung and frame count; offline L6 analysis: 0 false fires on near-anchor data, anchor bias within ±10 ms per radio, the SNR at which the low-SNR guard must engage |

### Payloads

The payload reaches the station as one command-line string (`--message`, UTF-8 encoded, then compressed by
`arq.compression`), so incompressible payloads are reproducible random printable ASCII (codes 33–126, no newline),
not binary. Generated 2026-09-14 night in `~/fractor-bench-data/megatest_payloads/`:

| File | Size | After `arq.compression` | Rung-5 frames (121 B each) |
|---|---|---|---|
| `winlink_sized_payload.txt` (blocks A, B, D, E, G) | 3000 B | 244 B | ~3 |
| `random_ascii_3000.txt` (block C) | 3000 B, sha256 `b7ce5c43…` | 2507 B | ~21 |
| `random_ascii_8000.txt` (block I) | 8000 B, sha256 `75a07f32…` | 6647 B | ~55 |

Frame counts ignore per-frame header overhead, so real counts are slightly higher. Set `MT_MSG_FILE` to the file and
pass the same file to `megatest_summary.py --payload`, or the bit-exact column compares against the wrong payload.

### Block C procedure (drive step)

The third pass only runs when the responder's last two distinct rate reports both exclude the anchor. A steady bench
path produces one report, so the FTX-1F's drive is stepped down after its first DATA burst. `drive_step.py` watches the
initiator's log, steps the codec down (it refuses a step up), and restores and verifies the level on session end,
timeout or signal. Sim evidence, re-run on the faithful sim after the slot-count and per-pass fixes (M4, +17 dB@4k,
incompressible 3 and 6 kB, burst caps 16 and 4, seeds 1–2): 0–4 dB gave no second report (still bit-exact); 5, 6
and 8 dB gave a second distinct report and a pass-3 DISCONNECT in 24/24 runs, bit-exact and closed at both caps;
10 dB delivered only at cap 4; 12 dB failed. Choose 6 dB at the default cap 16. The sim applies the step at the first
DATA burst's end; `drive_step.py` may land it inside that burst.

### Block D options (owner gate)

The IDLE responder listens in back-to-back windows; the ceiling-resolution decode between them is a blind gap
(0.23–0.73 s on air) in which audio is discarded, and a CONNECT whose preamble lands there is missed. The idle cycle
(~5.5 s) nearly equals the initiator's CONNECT retry cycle (~5.4 s), so misses repeat. Classified a design gap:
PRD §3.4 is implemented as written but never specifies continuity between idle windows, although §2 copies ARDOP and
VARA, which receive continuously.

1. Continuous idle capture with pre-roll — closes the gap (copies ARDOP/VARA); changes the capture contract and needs
   CONNECT de-duplication.
2. Reopen capture before the idle decode, or skip the idle whole-buffer decode — shrinks the gap to about one poll;
   trades against the decode-anyway fallback.
3. Jitter the CONNECT retry — decorrelates repeated misses; does not remove single misses.

Sim sweep by CONNECT phase (faithful sim `120d437`, 512-sample blocks, 0.05 s steps; `sim`). Extra-CONNECT rows
re-run 2026-09-17 after the sim causality fix (PRD §9.1 hazard bullet): a CONNECT keyed just before an idle window
opened had its CONNECT_ACK placed into audio the initiator had already read, a retry that does not happen on air. The
unheard and never-established rows do not move. Was: M4 0.17 / 0.15 / 0.13, Pi class 2.26 / 3.42 / 3.42.

| | +10 dB@4k | +17 dB@4k | +25 dB@4k |
|---|---|---|---|
| M4 host: first CONNECT unheard | 8.5 % | 7.5 % | 5.7 % |
| M4 host: extra CONNECTs (mean) | 0.13 | 0.11 | 0.08 |
| Pi class: first CONNECT unheard | 37.8 % | 37.2 % | 35.9 % |
| Pi class: extra CONNECTs (mean) | 2.21 | 3.37 | 3.36 |
| Pi class: session never established | 0/156 | 87/156 | 87/156 |

At the M4 host the gap is 0.314 s and costs at most 3 extra CONNECTs. At Pi class it is 2.8 s, and at +17/+25 dB most
phases never establish: the CONNECT_ACK keys just after the initiator's window closes and the retries go unheard. The
Pi-class rows scale Python decode costs by a ratio — not a Pi measurement — but they make this gap a deployment
blocker for a Pi TNC, not a nuisance.

Options prototyped in the faithful sim overnight (research only, nothing merged; scratch commits pinned under
`refs/bench/2026-09-15-idlegap-options-*`; `sim`, rung-8 CONNECT, CFO 8 Hz, AWGN, 0.1 s phase steps over one idle
cycle). Cells: first CONNECT unheard / mean extra CONNECTs / phases never established. The control and 2(b) rows were
re-run 2026-09-17 after the sim causality fix (tree `eb52fec` + fix, 2(b) as the pinned prototype applied in scratch);
was 7.5 % / 0.151 / 0 and 37.2 % / 3.45 / 44 of 78 (control), 3.8 % / 0.151 / 0 and 2.6 % / 1.39 / 16 of 78 (2(b)). Rows
1, 2(a) and 3 were not re-run: their prototypes change the scheduler the fix replaced, and their mean extra CONNECTs
may carry the same artefact (about 0.04 at M4).

| Option | M4 +17 dB@4k | Pi class +17 dB@4k | Pi class idle CPU share |
|---|---|---|---|
| Control (today) | 7.5 % / 0.113 / 0 | 37.2 % / 3.40 / 44 of 78 | 35.8 % |
| 1: continuous capture, 2 s overlap | 1.9 % / 0.075 / 0 | 1.3 % / 3.06 / 39 of 78 | 68 % |
| 2(a): reopen capture at stop | 3.8 % / 0.113 / 0 | 2.6 % / 1.31 / 16 of 78 | 53 % |
| **2(b): skip the idle whole-buffer decode with no carrier and no CFAR onset** | 3.8 % / 0.075 / 0 | 2.6 % / 1.26 / 16 of 78 | 4.8 % |
| 3: jitter the CONNECT retry, U(0, 2 s) | first CONNECT unchanged / 0.170 / 0 | 37.2 % / 3.04 / 24 of 78 | — |

- Recommendation: **2(b)**. One branch in `StreamingReceiver`; no wire, capture or `TurnSession` change; it passes all
  five blind-gap strict-xfail tests and leaves the M4 gate, Pi sweep and field pin identical. Cost: over 424 paired
  trials (−8…+10 dB@4k, AWGN and moderate fading, M4 and Pi) the skip lost 1 CONNECT the fallback would have decoded
  (Pi class, fading, −1 dB).
- The 16 of 78 Pi-class phases that still never establish are a **separate problem**: the CONNECT is heard, but the
  CONNECT_ACK decodes too late for the initiator's 2.817 s window on every retry. No idle-GAP option fixes it; option
  b-wide (built 2026-09-17, below) does.
- 2(b)'s falsifiers: replay the IC-7300's real idle windows — if band noise trips the carrier detector so the skip
  rarely fires, it does not close the gap on air; on air, extra CONNECTs per session must fall from 1–3 (sessions
  141–143) to about 0.2; a faded low-SNR idle set where the whole-buffer decode catches > ~1 % of CONNECTs the
  detectors miss.
- If the owner approves 2(b) and it lands with its gates, block D flies it A/B against today's code on the same radios.

### Block D addition: the idle carrier-edge span (b-wide, built 2026-09-17)

On by default in the station (`--idle-edge-span`; PRD §9.1). An idle window with no confident CFAR onset and a latched
carrier edge decodes from that edge minus 1.4 s. At the M4 host the onset is almost always confident, so the rule is
expected to fire rarely on this bench; its target is Pi-class decode cost, which the bench cannot show. The on-air
check is therefore a regression and logging check, not a proof:

- `megatest_summary.py` prints each station's `span_anchor` counts and the responder's first reply latency (its
  CONNECT_ACK key-down). Count `carrier_edge` spans per direction; every one must still decode the CONNECT it anchored.
- First reply latency must not rise against the same block's `--no-idle-edge-span` sessions (one A/B pair per
  direction is enough at M4; the latency effect only appears at Pi-class cost).
- Record any `carrier_edge` window's `span_start_s` against the AirSpy-decoded CONNECT start: a span starting after the
  preamble is falsifier 1 seen on air, and `--no-idle-edge-span` is the switch to throw.
- The Pi-hardware falsifier (a two-slot first reply keyed after 2.88 s) waits for a Pi on the bench.

### Block J procedure (burst-length recordings)

No station runs and no protocol code is involved. `run_direction.py` keys one frame per burst and the station's
`--pinned` does not select a rung, so `scripts/bench/two_station_bench/record_bursts.py` keys the bursts directly:
`RungLink(rung).transmit_burst` with n seeded random frames, peak-normalised like `--tx-peak`, through
`bench_rigs.keyed_capture`. Safety matches `run_direction.py`: readiness first, both rigs read unkeyed and the power cap
asserted before every key-down, both verified unkeyed after, PTT dropped on any exit. It refuses to overwrite captures.
Each capture saves `bj_r<rung>_n<n>_t<trial>[_d<dB>]_rx.npy`, `_bits.npy` and a JSON sidecar. The sidecar holds the
emitted and model burst length, the padding, levels, rigs, UTC times and the commit. Each capture also gets a live
decode (T/2, 12 taps).

Emitted lengths from DRY (`sim`, modulator output; gap = data burst minus the anchor): anchor r8 × 1 1.32460 s;
r7 × 2 1.39127 s (+66.67 ms); r1 × 5 1.23335 s (−91.25 ms); r0 × 5 and r2 × 5 1.42710 s (+102.50 ms). These agree with
the research table. Emitted minus model (preamble + n × period + 8.33 ms RRC tail) is −0.40 ms on every case. The
longest key-down is r0/r2 × 5 at 1.827 s including the link's 0.3/0.1 s silence, far inside the 15 s coherent cap.

From `docs/bench_results/two_station_bench/`, with `PY=../../../.venv/bin/python` (the repo venv):

1. DRY, no hardware (builds and validates every burst, prints lengths and gaps, clean-decodes each case):
   `TX=ftx1f RX=ic7300 $PY record_bursts.py` and `TX=ic7300 RX=ftx1f $PY record_bursts.py`
2. Near-anchor cases, 5 cases × 2 trials = 10 captures per direction, 17.6 s of key-down audio, ~1.3 min recording plus
   decode:
   `DRY=0 TX=ftx1f RX=ic7300 AIRSPY=1 $PY record_bursts.py`
   `DRY=0 TX=ic7300 RX=ftx1f AIRSPY=1 $PY record_bursts.py`
3. Anchor drive sweep, 3 trials per 3 dB step, stopping after the first step at which no capture decodes. Worst case is
   11 steps × 3 = 33 captures per direction (56.9 s of key-down audio, ~4.2 min recording):
   `DRY=0 TX=ftx1f RX=ic7300 AIRSPY=1 CASES=8x1 N_TRIALS=3 DRIVE_STEPS_DB=0,-3,-6,-9,-12,-15,-18,-21,-24,-27,-30 $PY record_bursts.py`
   and the same with `TX=ic7300 RX=ftx1f`.

Default levels are the session levels (`TX_PEAK_FTX1F` 0.16, `TX_PEAK_IC7300` 0.45); `PEAK=` overrides them. The
step is a software gain on the keyed audio, and the codec volume is not touched. Captures land in
`~/fractor-bench-data/2026-09-15_blockj_<tx>2<rx>/`; `OUTDIR=` overrides. With `AIRSPY=1` each capture also keeps the
AirSpy control audio (`_air.npy`, the no-AGC reference). The IQ is deleted after a successful conversion unless
`KEEP_IQ=1`.

Offline analysis: adapt the L6 real-capture scripts from the archived copy
`~/fractor-bench-data/2026-09-14_night_scratch_archive/d3research/` (`real_ladder.py`, `real_ladder_analyze.py`,
`est_sweep2.py` for `lean_estimates`). Take truth from each sidecar's `emitted_s`, not from `rf_len`, which assumes
one frame. The scratchpad copies are not durable. Report per radio: false fires on the near-anchor data bursts,
anchor bias and spread, and the in-band SNR at which anchors stop firing (the low-SNR guard threshold).

## Evidence per session

`CODE_REF.txt` (commit, snapshot ref, codec levels, post-session PTT/RF/SQL), harness console, both station JSONL and
consoles, AirSpy IQ, `lateness_report.txt`, drive-step record when used, and the block summary.

## Open owner decisions to take at the start

1. Idle blind gap: option 1, 2 or 3 (evidence above and the sim sweep).
2. SNR at deep SNR: the overnight fix removes prior-tail bias on the coherent rungs but cannot exclude an undetectable
   tail on the floor and crawl rungs; proposal — measure N₀ inside the burst from the unoccupied FSK tone bins
   (**PENDING**: proposal text location).
3. Decision 3: whether to rebuild it on the "L6" envelope burst-length estimator. In sim it fires on 20/20 anchor
   bursts (AWGN), false-fires ≤ 3/91 on fading data, and cuts the +12 dB DISCONNECT turn from 0.35 to 0.07 s with no
   decode lost. On real receive-chain captures (IC-7300 and FTX-1F RX, 18–28 dB in-band) anchors fire 18/18 on each
   radio, data false-fires 0/48 and 0/71, worst error 11 ms — but it needs a low-SNR guard (it degrades at 3–4 dB) and
   has never seen a real near-anchor-length data burst (PRD §8 item 3). Block J collects exactly that evidence
   without any code change; if the owner then approves and it lands with its gates, block B returns.
4. Anything else the overnight gates surfaced (**PENDING**).
