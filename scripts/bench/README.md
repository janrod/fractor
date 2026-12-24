# `scripts/bench/` — reproduction harnesses for the bench and field write-ups

89 scripts that reproduce the measurements written up in `docs/bench_results/*.md`, plus
15 uncited ones under `archive/`. They lived under `docs/bench_results/` until 2026-09-26,
which put ~12 000 lines of Python outside the import path, the test path and CI. The write-ups
stayed where they are; only the code moved.

Executing the move was item 4.4 of `docs/archive/todo_from_review_2026-09-05.md`.

## What is and is not live here

One module is load-bearing for the test suite and now lives in the normal tree:
**`scripts/sdr_capture_decode.py`**, imported by `radio/tests/test_kiwi_capture.py`. It was
promoted out of this directory because a module the suite depends on should not sit in a tree
labelled frozen.

One is load-bearing and stays, because it is coupled to its siblings:
`two_station_bench/record_bursts.py` imports `bench_rigs` and `run_direction` from its own
directory, and `scripts/tests/test_record_bursts.py` loads it by path — this repo's own
convention for testing a script (five other tests do the same).

One is a live instrument, added 2026-12-13: `tone_snr4k.py` reads a keyed tone's SNR (dB@4k) from
a bench capture by the tone's rise over each bin's own median, so a steady spur is never read as
the tone; `scripts/tests/test_tone_snr4k.py` holds it to synthesised captures.

Everything else is a frozen artefact of one investigation. **Age these scripts before trusting
them.** Most predate the 2400 → 2000 Bd narrowing, and CLAUDE.md P5 records the specific trap:
a script that pairs a 2400-defaulted `TurboLink` with a bare `PassbandModem()` now silently
mismatches, because the modem's default moved and the script's literal did not.

A result reproduced here is `RF-bench` or `sound-card` evidence at best, and only if the
hardware named in the write-up is actually attached; 27 of these scripts key a radio.

## Finding the repo root

No script here hardcodes a home directory. Thirty-eight `sys.path.insert` sites did — 14 naming
`/Users/jan.rod/dev/fractor`, a laptop that no longer exists, so those had been broken for a
long time without anyone noticing. They all now locate the root by walking up for
`pyproject.toml`:

```python
sys.path.insert(0, str(next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())))
```

That is deliberately marker-based rather than a count of parent directories. Depth counting is
what broke three call sites when this tree moved, and it fails silently — a path assembled from
segments is invisible to a grep for the assembled path. Keep new scripts on the marker form.

Seven files in `two_station_bench/` still insert the relative `"."`, so they must be run from
the repo root. That predates the move and is unchanged.

## Why nothing here is collected by pytest

`scripts` is in `testpaths`, so pytest walks this tree. Nothing in it is a test, and several
files run work at import — `archive/audio_full_bench.py` reads `sys.argv[1]` at module level and
would raise during collection. `conftest.py` sets `collect_ignore_glob = ["*"]`.

Three files were named `*_test.py` and so matched pytest's default `python_files` patterns; they
were renamed on the move: `shift_test.py` → `archive/shift_bench.py`, `audio_full_test.py` →
`archive/audio_full_bench.py`, `qrm_whiten/fade_test.py` → `qrm_whiten/fade_bench.py`. Keep the
`*_bench.py` suffix for anything added here.
