# Retired harnesses

`scripts/` holds **one runnable validation harness per documented result** (CLAUDE.md, "The
stack"). A harness whose result has been superseded by a later, tighter measurement stops
satisfying that rule: it still runs, it still prints numbers, and those numbers are no longer
the ones any live document cites. Left in `scripts/` it reads as a current instrument.

So it moves here rather than being deleted, for the same reason
[`../stations/archive/`](../stations/archive/README.md) keeps the retired station generations:
each of these produced a figure that some document still reports, and a result is worthless if
you cannot run the code that made it. Nothing here is a fallback, and nothing here should be
cited by a live document — a live citation means the file belongs back in `scripts/`.

**Know what archiving costs before you move the next one.** `scripts/tests/` guards the live
harnesses by globbing `scripts/run_*.py` at the top level only — `test_noise_lines_are_the_shared_helper.py:152`
is the current example — so a file moved into this directory silently leaves that guard. That
is correct for a retired harness and wrong for anything still cited, which is the same rule
stated twice: if a live document cites it, it belongs in `scripts/`.

Moved by the 2026-09-21 dead-code audit.

| file | what it was | why it is here |
|---|---|---|
| `run_conv_floor_experiment.py` | the first conv(K=13) vs LDPC-1/2 deep-floor A/B — serial, modest frame count, no pairing and no confidence intervals | Superseded by `../run_conv_floor_sharpen.py`, which its own docstring calls "the statistically-tightened companion": paired seeds, parallel Monte-Carlo and Wilson 95% CIs, which is what made the ~1 dB convolutional edge defensible rather than suggestive. `docs/RESULTS.md` cites `_sharpen` for the −28/−29/−30 dB deep-floor ladder; `_experiment` is cited only by `docs/archive/floor_mode_rethink.md`, itself an archived document. |
