# Flight plan — rung 19 to the KiwiSDR network

**One question:** does the new mid-ladder rung decode over a real ionospheric path, at the
SNR the bench predicts? Everything below serves that.

**Status: ready to fly, no blocker.** Rehearsed end to end through the KiwiSDR chain
(`python scripts/run_kiwi_flight_rehearsal.py --rungs 19,16`): rung 19 decodes 8/8 at
−9 dB@4k, 7/8 at −11, 5/8 at −13 — two dB below its declared floor — with the wrong-payload
control passing. Fly **rung 19 and rung 16 together**; §0 says why the CFO defect does not
gate this.

## 0. Is the split-baud CFO defect a blocker? **No — measured 2026-09-22, fly both rungs.**

This section used to say "check whether the fine-CFO fix landed, and if not fly rung 16 as
the primary". **That is withdrawn.** The fix has not landed, and it does not need to: the
premise was measured on the superseded `payload_m=8` rung, and the rung we now key does not
have the problem.

Re-measured on the SHIPPED m=32 rung 19, `ccir_moderate`, own acquisition, direct path,
16 paired seeds:

| SNR@4k | rung | 0 Hz | 1 Hz | 3 Hz | 7 Hz | 15 Hz |
|---|---|---|---|---|---|---|
| −9 dB | 19 | 16/16 | 16/16 | 16/16 | 16/16 | 16/16 |
| −9 dB | 16 | 16/16 | 16/16 | 16/16 | 16/16 | 16/16 |
| −11 dB | 19 | 15/16 | 15/16 | 15/16 | 15/16 | 15/16 |
| −11 dB | 16 | 16/16 | 16/16 | 16/16 | 16/16 | 16/16 |

**Read the control before the table.** A flat row is exactly what a harness that silently
fails to apply its offset would print, so the offset was verified two ways: the spectral
centroid moves by the applied amount to 0.5% at every step, and decoding collapses to **0/8
at 120 Hz** while holding **8/8 at 60**. That break point is the preamble's own geometry —
120 Hz tone spacing gives a ±60 Hz unambiguous range — so the receiver behaves exactly as
its design says it should. An IC-7300's TCXO is ±0.5 ppm after warm-up: **±7 Hz at 14 MHz**,
an order of magnitude inside the measured tolerance.

The acquirer's CFO estimate **was** poor and is now fixed (`28eb676`, 11–18× tighter), which
changed none of the numbers above: this table, and the rehearsal in the header, were re-run
on the merged receiver and came back **identical**. That is the fix's own finding too — it
costs and buys no decodes at any offset a radio presents. The flight is unaffected either way. Evidence class `passband-sim`; a real
path adds Doppler spread that no simulation settles, which is what the flight is for.

* **Fly rung 19 and rung 16 together.** Since the m=32 re-point they share a −11.0 dB floor,
  so keyed close in time they are a controlled comparison on one path — and a path moves
  5–7 dB in an hour, so rungs keyed an hour apart are not a comparison. `--rungs 19,16`
  already gives this: `active_sounding_plan.build_plan` interleaves by drive, keying
  16 then 19 at 1.00, then both at 0.35, then both at 0.10. Do not split them into
  separate sessions.

## 1. Pre-flight — all of these have cost a session before

- [ ] `pgrep -fl rigctld` — every `HamlibRig.start()` leaks one. Several at once and the
      radio keys with **no RF** while the logs look perfect, then CAT wedges until the cable
      is replugged.
- [ ] `pgrep -f kiwirecorder` — a hung recorder holds a user slot on someone else's receiver.
- [ ] **FTX-1F codec volume and mute** if it is in the chain. macOS has made it the default
      output at volume 0: keyed, no RF, stamps normal.
- [ ] Audio devices by **name**, never index — PortAudio indices shift between plug-ins.
- [ ] **ALC.** The drive scaling changed on 2026-09-22: `--tx-peak` now normalises to unit
      peak first, so **the coherent rungs transmit ~10 dB hotter at the same setting** than
      in any previous session. Re-set drive watching ALC before you trust the ladder.

## 2. Band and frequency — decide by where you are heard, not by the map

**Run WSJT-X FT8 first and look at PSKReporter.** On 2026-09-21 the whole planned fan-out
(Philippines 3244 km, Thailand 4590 km, Fairbanks 5665 km) sat *outside* the live footprint,
which ran north and west to ~3000 km. The two roster receivers inside it were the two that
hung. **Pick receivers from the footprint you actually have.**

Fractor channels, all of which clear `radio.band_plan.check_transmit` for rung 19's 1219 Hz
emission:

| band | MHz | band | MHz |
|---|---|---|---|
| 160 m | 1.8400 | 17 m | 18.0900 |
| 80 m | 3.5350 | 15 m | 21.0800 |
| 40 m | 7.0400 | 12 m | 24.9250 |
| 20 m | **14.1050** | 10 m | 28.0850 |

**Every keying path goes through the band-plan interlock, on the dial the rig READS BACK** —
`station_v0_03._preflight_block` does this and neither `--allow-voice-mode` nor
`--no-preflight` excuses it. Never key from a one-off script. The 2026-09-21 session cleared
14.118 while the rig sat on 14.074 because nothing had commanded the dial.

## 3. What to key

```
OMP_NUM_THREADS=1 python scripts/run_active_sounding.py \
    --rungs 19,16 --freq 14105000 --tx-peak 0.45 --repeats 3
```

`--rungs` is required: the default sounding set caps frames at 5 s and both of these are
longer (rung 19 is 25.56 s, rung 16 is 14.60 s).

Dry-run it first — it keys nothing and touches no receiver:

```
python scripts/run_active_sounding.py --rungs 19,16 --freq 14105000 --tx-peak 0.45 \
    --repeats 3 --dry-run
```

which should print **6 blocks, 18 frames, 6.1 min keyed of 12.3 min wall (50% duty),
longest key 77.7 s** against a watchdog at 121.5 s. If those numbers differ, the ladder
moved under the plan and the rest of this document is stale.

**Rung 19** — 56.51 bps, **−11.0 dB@4k** floor at FER 0.076 (512 seeds, `ccir_moderate`,
own acquisition), **1219 Hz** at −26 dB, 25.56 s key-down, self-contained, no return path.
**Rung 16** — 15.4 bps at −11 dB, the control, and the rung that carried 12 frames
bit-exact to 8294 km on 2026-09-21.

**Re-pointed 2026-09-22 (read this before comparing to an earlier draft).** Rung 19 flew as
`payload_m=8` at a −10.0 dB floor and 1943 Hz until the M-ary order sweep landed: m=32 buys
**+1.01 dB at the same rate** (paired, p=4.9e-35), and the comb is narrower, not wider. So
rung 19 now sits at **rung 16's own floor** — the two share −11.0 dB and rung 19 is 3.7× the
rate there. That is what makes this flight worth the airtime: the two rungs are a paired
comparison at one SNR, on one path, in one session. Verified before flying —
24/24 at −10 dB, 23/24 at −11, 19/24 at −12 on `ccir_moderate` with own acquisition.

Because they share a floor, **fly them back to back at each drive level**, not in separate
blocks: the ionosphere moves ~5–7 dB per hour per path (2026-09-21), so rungs keyed an hour
apart are not a comparison.

The drive ladder (1.0 / 0.35 / 0.1 = 0, −9, −20 dB) is now **comparable across rungs** for
the first time; before 2026-09-22 the FSK family went out 13 dB hotter than the coherent one
at the same nominal setting, so any cross-family comparison from an earlier session is
confounded.

**Also worth the airtime while the rig is hot:** a 25 s continuous key-down at three drive
levels gives A1 — the −26 dB emission measured **through the PA**, which is the only thing
between us and a compliance claim that is currently made on generated audio. IMD3 at
−25…−35 dBc lands exactly on the −26 dB threshold, and our margin is 152 Hz. Sweep drive;
the output is one line in the station docs saying the maximum average power that stays legal.

## 4. Reading the result

```
python scripts/extract_sounding_channel.py results/active_sounding/<stamp>
```

It decodes each burst through `RungLink.receive_burst` — the ladder's own receiver, not a
correlator — and also reports `out_of_band_excess`, which is the A1 measurement.

**Read `frames_bit_exact` and `snr4k_inburst_db`, not correlation.** A burst correlating
0.005 decoded bit-exact on 2026-09-21: `align_known_signal` integrates coherently across a
45 s burst on a path whose coherence time is of order a second and throws away ~16 dB.
**The receiver is the gate, not the correlator.**

**Two success statuses, both real** (changed 2026-09-22 — the extractor used to refuse to
decode below correlation 0.25 and report `no_signal`):

* `status: ok` — the correlator aligned, so there is a decode **and** a channel estimate
  (delay spread, per-tap Doppler). This needs a strong capture.
* `status: decoded` — the correlator did not align, and the rung's own acquisition read the
  frames anyway. **This is the expected case for rung 19**, whose 25.56 s burst correlates
  0.106 at +30 dB with no frequency offset at all in simulation. The note on the row says
  so. No channel parameters are measurable, but the decode is conclusive: the payload is
  seeded per `(rung, index)` and CRC-checked, so it cannot come from noise or another rung.

So a row reading `correlation: 0.02` and `frames_bit_exact: 3` is a **complete success**,
not a marginal one. Delay spread is the thing you lose, not the decode.

**Success** is a bit-exact decode at a receiver, with the wrong-payload control failing.
The payloads are seeded per `(rung, index)` so a decode at the wrong rung cannot score.

**A clean null is also a result** — it bounds rung 19 against a real path, which no amount
of `ccir_moderate` can do. Record the measured `snr4k_inburst_db` at each receiver either
way; that is what says whether the path was ever in reach.

## 5. Packing up

- [ ] `pgrep -fl rigctld` and `pgrep -f kiwirecorder` — kill **by PID**, never by pattern.
      A pattern kill took out a live sweep on 2026-09-22.
- [ ] Recordings off the scratchpad. 25 GB of scratchpad-only recordings were nearly lost once.
- [ ] **Keep the raw IQ.** The three surviving two-radio captures predate the 2026-09-21
      narrowing and the shipped receiver decodes **0 of 3** of them; every future real-path
      arm depends on captures taken at the geometry we actually transmit.
