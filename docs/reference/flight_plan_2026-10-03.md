# Flight plan 2026-10-03 — the 2026-10-01/02 bench results, taken to the sky

**Status: ready to fly. Needs the owner first.** The owner names the band (explicit
permission for that band), says which radio and computer key, and sets the power. Every arm
below already exists in the ladder or as a swept arm. Nothing is built for this flight.

**Questions.** Each one is a bench result that has never crossed the ionosphere:

| # | question | bench result it tests | arms |
|---|---|---|---|
| Q1 | Does the re-pointed rung 18 hold its new depth on a real path? | 6/6 at −22.8 dB vs `18-m2` 0/6 at −20.0 (`RF-bench`, `bench_robustness_2026-10-02.md`) | `18` vs `18-m2` |
| Q2 | Does rung 20 decode now that the timing retry is in? | 0/4 → 4/4 through real radios (`robust_payload_timing_2026-10-01.md`) | `20` |
| Q3 | Do the shorter preambles hold on air? | `19-L96` and `21-L48` tie L192 (`preamble_ab_bench_2026-10-01.md`) | `19` vs `19-L96`, `21` vs `21-L48` |

Rung 16 opens both flights as the **known-good control**. Only score a receiver that decoded
rung 16 or heard the CW ID.

## The two flights (dry-run priced 2026-10-03, `--repeats 3 --drive-steps 1.0`)

```
# Flight A — rung 18 depth (Q1): 10.5 min keyed of 20.9 min, longest key 162.6 s
python scripts/run_active_sounding.py --i-have-the-owner-gate --keep-order \
    --rungs 16,18,18-m2,18,18-m2 --repeats 3 --drive-steps 1.0 --freq-hz <OWNER> ...

# Flight B — rung 20 + preambles (Q2, Q3): 9.0 min keyed of 18.0 min, longest key 77.7 s
python scripts/run_active_sounding.py --i-have-the-owner-gate --keep-order \
    --rungs 16,20,19,19-L96,21,21-L48,19,19-L96,21,21-L48 --repeats 3 --drive-steps 1.0 \
    --freq-hz <OWNER> ...
```

* **The arms are interleaved and repeated** (A: 18/m2/18/m2), so a path that moves 5–7 dB an
  hour is shared by both arms of each pair.
* **The 3-drive-step version is refused** at 60.4 min against the 30 min budget. That is why
  the flight is split in two.
* **Flight A's 162.6 s longest key-down** is three rung-18 frames back to back, at 45.8 s
  each. Check the antenna and radio duty for that at the chosen power.

## Receivers — cast wide

Per `ft8_footprint_probe_2026-09-23.md` and A5:

* **Use 5–6 receivers across distance bins.** Roughly half of any roster fails.
* **Don't pick one well-argued target.** Every careful single-target choice on 2026-09-23
  returned nothing.
* **Probe first:** `ft8_probe.py` on the band, then `kiwi_directory.py --mirror --check --near`.
  Pass `--allow-nogps`.

## Pre-flight

* `pgrep -fl rigctld` and `pgrep -f kiwirecorder` must both be empty.
* **ALC just deflecting**, not absent (A4b).
* Audio devices by **name**, never index.
* **The CW ID is on.** It is the control for "was the station heard at all".
* **Never query CAT** while the harness holds the rig.
* **Every keying path goes through `check_transmit`** on the dial the rig reads back.

## Scoring

* Use `decode_sounding_session.py`, then `validation_table.py`, **per frame**.
* Pair within a receiver and within a flight, and use McNemar on discordant pairs.
* **Stated before the flight:**
  * **Q1** passes if rung 18 decodes at an in-burst SNR where `18-m2` does not, on at least one
    receiver, with no discordant pair the other way.
  * **Q2** passes on any bit-exact rung-20 frame below +0 dB@4k.
  * **Q3** passes if the short preamble is not worse at p < 0.1.

  n will be small, so a tie is the expected outcome for Q3.

**Owner 2026-10-04: postponed.** The plan stays on file; no band is authorised.
