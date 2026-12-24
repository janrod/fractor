# `scripts/bench/archive/` — bench scripts nothing references

Fifteen harnesses that no `.md` in the repo cites and no other script imports. They are kept
because they are the record of how a result was reached, not because anything runs them; the
write-ups that survive them are in `docs/bench_results/`.

Retained, not deleted, deliberately: a harness is the only account of how a number was
produced, and this project has twice had to re-derive one. `git log --follow` traces each file
back through `docs/bench_results/` to where it was written.

## What is here

| | why it is here |
|---|---|
| `two_station_bench/timing_tracker_defect/` (8 files) | the whole directory is uncited; moved as a unit so its internal imports still resolve |
| `audio_full_bench.py`, `shift_bench.py`, `margin_sweep.py`, `notch_diag.py`, `hackrf_coherent_depth.py` | the five the 2026-09-05 review's item 4.4 listed for deletion; they had been moved under `docs/bench_results/` rather than removed |
| `two_station_bench/compare_slice.py`, `two_station_bench/eq_either_real_captures.py` | uncited and imported by nothing |

`otalink_patched.py` is the one to be careful with: a 1097-line fork of `modem/otalink.py`,
which has since grown to 1446 lines and diverged by ~620. Its own banner says so. Do not
measure against it.

## What is deliberately NOT here

Three uncited files stay in the live tree because moving them would break an import:
`two_station_bench/cfo_drift.py`, `keyed_noise_floor.py` and `wired_bench_calibration.py` all
import the cited sibling `bench_rigs`, which resolves through the script's own directory.
`e3_field/e3_common.py` is uncited only because it is a shared helper — three files import it.

Uncited is not the same as uncoupled, and the check that matters before archiving anything else
is whether a sibling imports it.
