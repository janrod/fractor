# Handoff — T/2 on the flying waveform; Chase was dead and is now fed (2026-08-27)

Point-in-time handoff for the next session. Overwrite it at the next handoff rather than
appending; the narrative lives in [`devlog.md`](../devlog.md) and the numbers in
[`RESULTS.md`](../RESULTS.md).

## Where things stand

Station v0.02 is **field-ready and pre-flight green** — `--dry-run` passes both roles and the
`--t2` path, bit-exact, clean close, PTT down. **586 tests pass.** The outstanding gates are
unchanged and both need hardware: the v0.02 **sound-card loopback** (PRD M5) has still never
been run, and **M6** is the on-air repeat of the 400 m run.

This session did the T/2 work and, on the way, found that a v0.02 headline feature had never
been executing.

## What changed

**T/2 is on the deployed BPSK waveform, receiver-only, and switched off.** The previous
handoff's claim that T/2 needed a QAM PHY port was wrong: `equalize_time_varying_fs` is
signature-compatible with the symbol-spaced equalizer, so `TurboLink.demodulate_fs` is the same
frame/code/pilots/decoder with the front end swapped, and the existing estimators run per
polyphase branch. `OTALink.receive_fs` now dispatches to whichever link it wraps, and
`receive_burst_fs` exists because the *burst* receiver is the one the station runs.

Measured on the flying waveform, it does **not** earn adoption: 1.44× better pre-FEC coded BER
at a half-symbol echo, but **0.61–0.91× worse at every other delay**, and post-FEC the rate-1/2
code absorbs the whole difference (both receivers identical across 0–4.8 T, echo amplitudes to
1.0). Shipped as `--t2`, default off, for an on-air A/B and for the high-rate rungs.
[`bench_results/frac_spaced_station.md`](../bench_results/frac_spaced_station.md).

**Chase combining was dead code on the deployed link.** `ChaseRx` reads the channel observation
with `getattr(res, "channel_llr", None)`; `QAMTurboResult` had that field, `TurboLinkResult` did
not. So the station returned `None` before touching the combiner on every failed reception,
`--no-chase` was a no-op, and the pre-flight's `Chase combines: 0` was indistinguishable from a
clean channel. Fixed on both receive paths and re-proven end to end **against a
no-combining control**: at SNR@4k −5 and −6 dB, **0 of 24 independent single looks decoded**,
while combining two delivered bit-exact in 5/6 trials. At −4 dB the control is not clean
(5/24 solo successes).

Also: `TurboLink.channel_snapshots` (unblocks Doppler measurement on the deployed link),
`--dry-run-snr` (the pre-flight at +8 dB never fails, so no failure path was ever exercised),
and `--no-chase` now honoured in the dry run.

## The thing to decide next — Chase is fed but not effective

Turning Chase on revealed the real problem: **a retransmitted frame is not the same codeword.**
Every frame carries live `snr_q`/`doppler_q` telemetry and a current `ack_seq`/SACK, so a
repeat differs from the original and the accumulator sums different codewords. Measured in a
full session at −5 dB: **15 genuine combines, 0 bytes delivered.** CRC-guarded, so ineffective
rather than unsafe.

Left flagged, not fixed, deliberately: a Memory-ARQ repeat must be bit-identical while a
piggybacked acknowledgement must be current, and reconciling those is a protocol decision
(PACTOR separates data from control), not a patch to land the week of a field trip. **Do not
claim Chase as a delivered v0.02 benefit until it is settled.**

## What is next, ranked

1. **Settle the Chase/codeword-identity question** above. It gates a headline v0.02 claim.
2. **Wire the station's real telemetry.** `station_v0_02_initiator.py` calls
   `on_burst(heard, 10.0, None)` — SNR reported on the wire as exactly 10.0 dB always, Doppler
   always unknown, so `_max_frames()` falls back and **adaptive burst sizing is inert on air**.
   `arq/two_station_sim.py` feeds real measured values, so the simulator measures what the
   station fabricates. SNR is nearly free (`receive_burst` already computes `info.snr4k_db`;
   needs a NaN guard). Doppler is now unblocked by `channel_snapshots`, but check
   `DopplerTracker`'s ≥300-snapshot warm-up against a short session first.
3. **`n_taps=2` for an HF test.** The station pins ~1 symbol of span against 2 ms ≈ 4.8 symbols
   and 8.8 ms ≈ 21. Widening 2 → 8 took pre-FEC BER 0.152 → 0.069 at a 1.5-symbol echo — 2.2×,
   far larger than anything T/2 does. Right for the flat 6 m bench, wrong for NVIS.
4. **Make the pre-flight exercise what v0.02 is for.** At the default it sends 1–2 frame bursts
   and never fails, so neither burst amortisation nor Chase is tested. ~1110 bytes gives a
   10-frame burst; `--dry-run-snr -5` makes frames drop.
5. **The sound-card loopback (M5), then the field test (M6).**

## The strategic question: move the station to the QAM PHY?

Probably yes, and the QAM PHY is **far better proven on hardware than the station's BPSK link
is** — a point this session initially understated:

- **`sound-card`** (2026-08-27): the whole ladder QPSK → 64-QAM r2/3 bit-exact through a real
  DAC→cable→ADC on **two independently-clocked USB sound cards**, on both the symbol-spaced and
  T/2 receivers. [`bench_results/soundcard_frac_spaced.md`](../bench_results/soundcard_frac_spaced.md)
- **`RF-bench`** (2026-08-23): the whole ladder up to **64-QAM r3/4 bit-exact over real,
  radiated RF** — HackRF↔HackRF, 915 MHz, **whip-to-whip through air at ≥4 m** (no cable
  between antenna ports), free-running crystals. QAM needed *no new OTA code*.
  [`bench_results/speed_ceiling_ota.md`](../bench_results/speed_ceiling_ota.md),
  [`bench_results/ota_915_hackrf2hackrf_2026-08-22.md`](../bench_results/ota_915_hackrf2hackrf_2026-08-22.md)
- **`RF-bench`**: the adaptive-rate ARQ capstone — `RateController` descending and climbing the
  ladder over real RF, message bit-exact across all four PHY families.
  [`bench_results/adaptive_arq_ota.md`](../bench_results/adaptive_arq_ota.md)

Staying on `TurboLink` BPSK r1/2 means the field test exercises **none** of the last month's
work: not the 17-rung ladder, not goodput rate selection, not the wide 6/20 equalizer, not T/2
(which does pay at the high rungs). Rate adaptation cannot run on air at all, because the ladder
is QAM. It also leaves the ladder-vs-deployed ~16% framing gap unreconciled.

**The one real gap is narrow and testable on a bench today — and it is not "the air".** QAM has
been radiated: the 64-QAM ladder flew whip-to-whip over a real air gap. What it has never been
through is a **real SSB transceiver**. A HackRF has no ALC, no compander, no AGC and no crystal
filters; an IC-7300 or TX-500 has all four, and they are *amplitude* distortions, which is
exactly what threatens a constellation carrying information in amplitude. BPSK does not care;
16-/64-QAM might. The only test on real ham radios — the 6 m / 400 m field run — flew BPSK r1/2
(`station_v0_01` builds `TurboLink`), so the question is genuinely open. `docs/reference/field_testing.md`
already names it "the biggest unknown a real radio adds over the HackRF".

So the sequencing is not "port blind" or "don't port" — it is **run E2 with the ladder first**.
`scripts/bench/run_e2_dummyload.py` already takes `--constellation qpsk|8psk|16qam|64qam
--code-rate`, and E2 is one radio into a dummy load with a whip a foot away: no partner, no
ionosphere, nothing to buy. Sweep the constellations, find where ALC breaks it, and the port
decision answers itself.

## Running it locally

Pure Python; no hardware needed for the simulation path (sound-card, Hamlib and HackRF imports
are guarded).

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
python -m pytest -q -o addopts=          # note: -o addopts= (see gotchas)
python scripts/stations/station_v0_02_initiator.py --dry-run    # pre-flight
```

## Gotchas, all of them earned

- **The 4 kHz reference band is load-bearing in any passband harness.** The first version of
  this session's sweep added AWGN over the full 48 kHz band without the `(fs/2)/4000` factor and
  so measured **7.78 dB easier than its label** — it reported a clean, confident, meaningless
  null result. Use `radio.tnc.make_hf_channel`'s convention, or `awgn_sigma()` in
  `scripts/run_frac_spaced_station.py`.
- **`pytest` needs `-o addopts=`.** `pyproject.toml` sets `addopts = "-q"`; a second `-q`
  suppresses the `N passed` line that jobs grep for. Never pipe pytest through `tail` either.
  The same buffering bites long sweeps — pipe to a file, don't `| tail`.
- **BLAS thread pinning is load-bearing** in the sweeps (`multiprocessing` × NumPy's own pool).
  Already inlined at the top of the sweep scripts; must run before `import numpy`.
- **Timing is a ratio, never a real-time budget.** Pin threads, use `process_time`, repeat,
  quote the spread with its platform. Real-time feasibility is a Pi/C-port question.
- **`rate_idx` is a wire field** (5-bit index into `DEFAULT_LADDER`), so inserting a rung
  renumbers the protocol. Append, or bump the frame format — never reorder.
- **`results/` is gitignored** but checkpoints and summaries are committed with `git add -f`.
  They are reproducible conveniences; `RESULTS.md` is the source of truth.
- **Watch for verdict strings that outrun the evidence.** `run_e2_dummyload.py --dry-run`
  printed `PASS — decoded through the real SSB chain` from a MockRig and a synthetic channel:
  no radio, no ALC, no compander. Surviving a real SSB chain is the entire question E2 exists
  to answer, so a mock run claiming to have answered it is worse than no run. The same call
  also ignored `--constellation`, silently testing BPSK when asked for 16-QAM. Both fixed
  2026-08-27; the lesson generalises — a harness must name what was actually on the path.
- **The station reports a fabricated SNR on the wire.** `on_burst(heard, 10.0, None)` — that
  10.0 dB goes into the peer's `_peer_snr` and into any field log, and it is not a measurement.
  Still unfixed; see item 2 above. Do not read SNR off a v0.02 capture until it is.
- **The stations hardcode `/opt/homebrew/bin/rigctl`** (macOS Homebrew) in their own `CatRig`,
  bypassing `radio/hardware.py`'s configurable `RigctlRig`. On a Pi that raises at first key-up
  and the responder's catch-all then spins once a second. Unfixed.
