# Bench plan, 2026-09-14 — does the WS2 fix hold on real radios?

**What changed overnight (sim-verified, not yet on air).** The station now receives by streaming
(`6dc1973`) and both ends agree on the rung by receiver-commanded rate (`331bab6`, flap closed in
`605ab2e`). The question for the bench is whether that fixes, **on real radios**, the two faults
measured on 2026-09-13: replies landing +0.77..+1.83 s after the initiator's window closed (most
under its next key-down), and a responder discarding a clean burst because it listened at the
wrong rung. Diagnosis: [`timed_turn_protocol_2026-09-13.md`](timed_turn_protocol_2026-09-13.md).

**What sim says to expect.** At AWGN +16/+22 dB@4k: initiator timeouts and collisions 7/3 → 0/0,
key-downs 15 → 6, cycle 5.2 → 4.1 s. **At +10 dB streaming did not help** in sim (still 6/3) —
under investigation; see the note at the end. On fading channels delivery is poor in both modes
(retry budget exhausted); that is the PHY floor problem, not turn timing, and not what this run
tests. So run this bench at a level where the link has margin, and treat a low-SNR failure as
expected until the +10 dB cause is known.

## Configuration (unchanged from 2026-09-13 unless stated)

FTX-1F ↔ IC-7300, 28.580 MHz PKTUSB, dummy loads, AirSpy HF+ between them. IC-7300 ~0.4 W
(10 W hard cap), FTX-1F 5 W. Drive `TX_PEAK_IC7300=0.45`, `TX_PEAK_FTX1F=0.16`. `--taps` is the
station default (12). T/2 is the station default. **Re-resolve audio devices every run** — the
indices moved four times on 2026-09-13; the harness does this from `bench_rigs.Rig.codec()`.

## Sequence

**0. Readiness.** CAT reachable, PTT verified down on both, IC-7300 within cap, AirSpy present.
Abort before keying if any fails (the harness gate does this; don't bypass it).

**1. Dress rehearsal.** `DRY=1` — confirms the command lines carry streaming (no `--legacy-rx`),
`--taps 12`, the right devices, and that logs land in `~/fractor-bench-data/`.

**2. Streaming, 3 kB, both directions — 3 sessions.**
```bash
cd docs/bench_results/two_station_bench
INIT=ftx1f RESP=ic7300 BOTH_WAYS=1 \
  TX_PEAK_IC7300=0.45 TX_PEAK_FTX1F=0.16 AIRSPY=1 \
  MSG_FILE=~/fractor-bench-data/winlink_sized_payload.txt \
  SESSION_ID=101 OUTDIR=~/fractor-bench-data/2026-09-14_ws2_stream_s1 DRY=0 \
  ../../../.venv/bin/python two_station_exchange.py
```
Repeat with `SESSION_ID=102/103` and `..._s2/_s3`.

**3. Legacy A/B, same radios, same drive — 1 session.** Same command plus `LEGACY_RX=1`,
`OUTDIR=..._legacy_s1`. This is the control: it should reproduce the 2026-09-13 failure. If legacy
*also* passes, the A/B has no power and the streaming pass means little — find out why before
concluding anything.

**4. Regression floor — 1 session at 29 bytes, streaming.** Omit `MSG_FILE`. Must pass; it is the
floor, not evidence (a 29-byte transfer passed on 2026-09-13 while the fault was fully present).

**5. Verdict per run** — the validated gate, not eyeballing the console:
```bash
../../../.venv/bin/python lateness_report.py ~/fractor-bench-data/2026-09-14_ws2_stream_s1
```
Exit 0 = PASS. It fails on any reply after window close (and flags ones that began while the
station was keyed again), any fully-contained burst left undecoded (and whether it was listened
for at the wrong rung), rung disagreement on a decoded window, or an unclean/missing session.

## Pass criteria

- **All three streaming 3 kB runs PASS `lateness_report.py`**, both legs, every station.
- Every session closes clean and delivers bit-exact.
- Every rx record shows `rx_mode: "streaming"` and a `burst_end_reason` of `end_of_turn` or
  `announced` on decoded windows; `ceiling` only where the AirSpy shows no peer transmission.
- The legacy A/B run **fails** in the documented way. A streaming pass without a failing control is
  not a result.

If streaming fails, the report names which criterion. Keep every artefact: `OUTDIR` is durable by
default, and the AirSpy IQ is the ground truth for any dispute about who transmitted when.

## Known open items going in

- **+10 dB@4k streaming residual — found and FIXED overnight (sim).** The carrier tracker compared
  each poll against a floor average it had already absorbed, so carrier-up needed ~1.7× the floor
  instead of the documented 1.35×; at +10 dB no burst end was ever confirmed and every window ran
  to its ceiling (T1 through a different door). Fixed without changing any threshold; the +10 dB
  cell is now 0 timeouts / 0 collisions, bit-exact on all seeds. Carrier detection now works down
  to about +8 dB@4k; below ~+7 dB streaming still falls back to ceiling timing (band-limiting the
  detector would add ~7.8 dB — an open owner decision).
- **WATCH FOR PREMATURE STOPS.** That fix lowered the effective carrier-up threshold from ~1.7×
  back to 1.35×, and its false-alarm test used the sim's white noise. Real sound-card noise has
  structure and spurs. On every run check for windows where a burst end was confirmed early:
  `burst_end_reason` = `end_of_turn`/`announced` with a short `elapsed_at_stop_s` and `heard` = 0,
  especially on idle or listening windows. A false carrier-up would stop capture before the peer's
  burst and look like a missed reply — the report will flag it as a late reply or an undecoded
  overlap, so read `burst_end_reason` alongside it.
- **Seize grid** is built but off. Safe under streaming in sim (0 lost sessions in 35), no gain, and
  it still locks the legacy path — so it must stay off while `--legacy-rx` is the A/B control.
- **FTX-1F silent start** (one run, 2026-09-13) did not reproduce under direct keying. If a session
  shows no RF on the first FTX key-downs, note it; the AirSpy will show it.
- **Phase continuity of the streaming capture on a real signal** has not been checked — the IC-7300
  codec does not loop audio back unkeyed. This run supplies the first real signal through it.
