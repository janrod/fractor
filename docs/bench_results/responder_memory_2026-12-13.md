# A `--serve` responder's memory: every decoder kept its code's dense H (2026-12-13 night)

Dated record; not edited after the fact. BACKLOG T3 (the soak). Run unattended under the owner's overnight mandate.
Evidence class `stack-sim` (the station's own process, the stack-sim medium at +18.75 dB@4k, 1000 B payloads), on the
laptop (Apple M2 Max, Python 3.13 in the dev venv), `scripts/stacksim/serve_run.py --sessions 6`. No radio.

## Why it was looked at

The daemon half of T3 (one `--serve` responder answering 300 initiators on the Mac mini, `main` `a1073da9`, running
tonight) sampled the responder's live footprint (`footprint`) at 1.0 GB at its first session, 3.0–4.8 GB from session
20 on, swinging sample to sample; `vmmap` read 2.4 GB allocated in the default malloc zone, peak footprint 4.9 GB. A
TNC that holds 3–5 GB beside a browser console on an 8 GB machine is a defect whether or not it grows.

## The instrument

A `sitecustomize.py` on `PYTHONPATH`, active only in the responder (`STACKSIM_NAME=B`), started `tracemalloc` (one
frame) and wrote the top allocation sites every 60 s; the second run also ran `gc.collect()` after each dump and
recorded the traced total after it. No station code changed for the measurement.

## What it read

| dump (≈ session) | `main` traced MB | `main`'s decoders (`bp_decoder.py:60`) | fix traced MB | fix after `gc.collect()` |
|---|---|---|---|---|
| 1 (1) | 695 | 34 blocks, 275 MB | 418 | 423 |
| 2 (2) | 797 | 54, 456 MB | 348 | 321 |
| 3 (3–4) | 1233 | 88, 731 MB | 476 | 450 |
| 4 (5) | 1313 | — | 420 | 367 |

Every `BPDecoder` copied its parity-check matrix dense (`(H & 1).astype(uint8)`) and kept it as `self.H`, 8.3 MB on
the coherent rungs' codes, though decoding reads only the edge list built from it and nothing read `self.H`.
Each session's stack builds its rungs' links afresh (`arq/stack.py`), each coherent `RungLink` keeps the decoder it
flies (`_qam_link.dec`; a comment said it was discarded), so the responder added about 25 decoders a session. On the
fix the first dump's `gc.collect()` freed nothing, so the remaining ~0.35–0.48 GB is live state, flat over five
sessions; the dense generator matrices (`fec/gf2.py`, 72 MB) and expanded codes (`fec/ldpc.py`, 51 MB) are its largest
fixed parts, per code, built once.

Both runs delivered 6 of 6 bit-exact, every PTT release `confirmed`, the session-boundary turnaround 1.04 / 0.99 s on
`main` and 1.03 / 1.02 s on the fix.

## The fix

`BPDecoder` no longer keeps the dense H (`fec/bp_decoder.py`); `test_a_decoder_holds_its_edge_list_not_the_dense_H`
holds a decoder for the 7776-bit code to under a tenth of the dense matrix's bytes and decodes through it. The
`arq/phy.py` comment is corrected. Decisions cannot move: nothing read the attribute.

## What it does not say

The laptop run is six sessions; the mini's 300-session soak on `main` reads the plateau of the old form. Why a
finished session's decoders stayed reachable until a collection (the mini's swings) was not traced: on the fix the
remaining live set is flat, so the referrer chain was not pursued. Each session still builds every rung's link (and
`arq/stack.py` builds one per rung only to read its sample rate): a setup cost, not measured here.

**Addendum 2026-12-13 23:15 JST.** The last paragraph's per-rung build in `arq/stack.py` runs only when
`allow_cross_fs` is off; the station's default is on (`StackSettings`), so a default station never pays it. Measured
on the laptop: 0.42 s CPU a session on that path, `build_stack` 0.017 s on the default; no change made.

**Addendum 2026-12-14 00:21 JST.** The reachability question, measured: on the fix, a 5-session serve run
(the laptop, 5 of 5 bit-exact) counted the live `AdaptiveLink` objects after a `gc.collect()` every 50 s: 2, 3, 2, 2.
A finished session's link is not kept; it waits in a reference cycle for the cyclic collector, which runs on object
counts, not bytes. With 8.3 MB matrices in every decoder that wait was the old form's 3.0–4.8 GB swing on the mini.
