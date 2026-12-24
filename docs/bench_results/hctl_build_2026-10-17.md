# H-ctl built: tiered robust control against its falsifier (2026-10-17)

Dated record; not edited after the fact. Owner GO 2026-10-17 to build, the falsifier amended before any
build or run ([`prd_hctl_tiered_control_2026-10-17.md`](../reference/prd_hctl_tiered_control_2026-10-17.md)
§4). Built behind `--tiered-control` / `tiered_control` (`arq/link.py`), default off: a station without
it cannot answer a CONNECT on the shorter geometries, so it lands with the v5 version bump.

## What was built

* **The CONNECT ladder.** Each robust CONNECT this end keys steps one tier: the 232-bit block on rung
  19's geometry with the 48-symbol preamble (6.53 s), then on rung 17 (29.96 s), then rung 18's
  (84.11 s, the shipped CONNECT). The responder answers on the geometry it heard.
* **Each attempt waits for its own reply.** The first-window price is the reply to the CONNECT keyed
  last (`AdaptiveLink.cold_start_airtime_s`): the coherent anchor's frame after a coherent CONNECT, the
  tier's own geometry after a robust one, as ARDOP sizes its connect repeats. Before, every attempt
  waited for the longest frame on the ladder.
* **Lean control by depth.** The 96-bit short frame when the peer reports −11 dB@4k or better,
  rung 17 to −17, rung 18 below, as before.
* **Receive.** The tiers and the short lean frame join the robust control candidates, so the window
  sizing (`rung_worst_frame_airtime_s`) sees the 30 s rung-17 CONNECT too.

## The control geometries' own curves (`scripts/run_hctl_control_floors.py`, `sim`)

The crawl surface's method (own acquisition, `ccir_moderate`, 8 Hz dial, 256 blocks a point) on real
CONNECT and ACK frames, emitted as `arq/fer_surface_control.py`. Protosim prices each robust control
frame on its own curve when a scenario sets `control_fer` (both arms here); before, a 232-bit CONNECT
was priced on its rung's 96-bit data curve.

| geometry | key-down | FER ≤ 0.10 from (dB@4k) |
|---|---|---|
| rung 19, 232-bit, L48 (first attempt) | 6.53 s | −11.40 |
| rung 17, 232-bit (second) | 29.96 s | −18.26 |
| rung 18, 232-bit (the shipped CONNECT, last) | 84.11 s | −22.74 |
| rung 19, 96-bit, L48 (the shipped short frame: calibration, published −11.0) | 4.16 s | −10.82 |

**A harness defect, found and fixed before any verdict.** The first run of this harness and of the
passband leg below sent random bits. The robust receiver's re-timing and decision-directed retries
accept only a candidate that parses as a frame, so random bits switched them off. That run read the
four floors 0.4–0.9 dB shallower (−10.36 / −18.18 / −22.68 / −9.97), and its calibration missed the
published −11.0 by a dB. Every number in this record is from real frames.

## The falsifier

**Passband check** (`run_hctl_falsifier.py --passband`, `passband-sim`: RungLink → 48 kHz →
`ccir_moderate` + 8 Hz → a random offset in a 3× window → 4 kHz, the station's decoder): the first
attempt's geometry at −11 dB@4k, 256 blocks, **243 bit-exact, FER 0.051 against the 0.10 bar: holds.**
(On random bits it read 230 / 256, FER 0.102; superseded, see above.)

**Protosim** (`run_hctl_falsifier.py`, `sim`, 16 seeds, robust control, `moderate`, up to 3 h, both arms
priced on the control curves):

| cell | shipped / tiered median | speed-up | bar |
|---|---|---|---|
| 3 kB, −5 dB | 776 / 437 s | **1.77×** | ≥ 1.3× |
| 3 kB, −8 dB | 901 / 563 s | **1.60×** | ≥ 1.3× |
| 3 kB, −12 dB | 1177 / 829 s | **1.42×** | ≥ 1.05× |
| 3 kB, −15 dB | 1632 / 1346 s | 1.21× | ≥ 0.98× |
| 3 kB, −20 dB | 0 / 0 complete in 3 h | — | no fewer: holds |
| 60 B, −5 / −8 / −12 / −15 dB | 475 / 482 / 499 / 499 → 136 / 144 / 199 / 220 s | 3.48 / 3.35 / 2.50 / 2.27× | as above |
| 60 B, −20 dB | 4997 / 4653 s | 1.07× | ≥ 0.98× |
| standing matrix and deep fades (10 scenarios) | identical | 1.000× | ≥ 0.98× |

Zero invariant or integrity failures; no cell completes fewer sessions. **Every leg holds.** The −12 dB
cell beat the amendment's arithmetic (about 1.1×) because the shipped CONNECT is 84 s, not the 45.8 s
data frame the arithmetic used, and because each attempt now waits only for its own reply.

## What it means

Tiered control is ready to be the default at the v5 version bump (owner). Until then it stays opt-in,
since a station without it cannot answer the shorter CONNECTs. The bench check that follows is B1 with
both stations on `--tiered-control`.
