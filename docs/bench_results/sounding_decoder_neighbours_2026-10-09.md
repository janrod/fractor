# The sounding decoder read its neighbours: rung 22 15 → 27 frames on re-decode (2026-10-09)

Dated record; not edited after the fact. **Update 2026-10-10:** the owner adopted the re-score of the
older corpus (`DECISIONS.md`); with the pre-re-point `18-L<pre>` variants mapped to the payload they
keyed (they had read 11 → 0) it stands at +27 / −3 frames, and the scorecard reads one receiver. Instrument fix (BACKLOG T-sd, ungated), evidence from
`RF-bench` (the bench AirSpy) and `real-HF` (the 2026-10-07/09 KiwiSDR captures, re-decoded).

## The defect

`decode_sounding_session.py` decodes a block from its keyed span ± `GUARD_S` (6 s). In a
single-frame flight blocks are ~5 s apart, so the window held the tail of the previous block and
the preamble of the next — the same waveform and the same payload — and the coherent receiver
locked onto a neighbour's truncated frame. On the bench (`bench22c`: rung 22 ×4 and rung 8 ×2 at
5 W, AirSpy at +57 dB) only 1 of 6 blocks decoded at the manifest's timing; sliding the window
0.5 s off the next block made the rest decode. The "first AirSpy block always fails" artefact of
2026-10-07/08 is the same thing: the first block's window held the opening CW ID.

## The fix

* Every other keying (data blocks and CW IDs, from the manifest) is replaced in the window by
  noise at the power of the block's own gaps, cut at the midpoint of each gap so a timestamp off
  by up to half a gap keeps the block whole. Noise, not zeros: the coherent receiver takes its
  noise variance from the gap ahead of the burst.
* Then the unblanked window as well where the blanked one is incomplete, merged **per frame**:
  a bit-exact payload match cannot happen by chance (the robust repeats' existing rule), so the
  fix can never lose a frame today's receiver finds without it.
* Bench: **6/6** at the manifest's timing, the first block included.
* Tests: `scripts/tests/test_decode_sounding_blanking.py`.

## Re-decode of the 40 sky sessions (2026-10-07/09; same receiver as wrote them)

* **0 frames lost, 13 gained**: rung 22 **15 → 27** (ecoh, tokyo, gnss, jp1odj; sessions am1, am5,
  am6, am8), rung 16 +1. Rung 22 stays RRL 7, on more evidence.
* Some recovered rung-22 frames report +15…+30 dB: the coherent receiver's gap-SNR fallback is
  unreliable on these captures (still open in T-sd). No frame's acceptance depends on it.

## Not adopted: the older corpus (88 sessions, 2026-09-19 … 2026-10-01)

Re-decoding it with today's receiver plus the fix gained 27 frames and lost 10 against the
`decodes.json` the older receivers wrote — e.g. rung 4 0 → 3 and rung 7 0 → 8 at the Philippines and
Taiwan, rung 18-L192 2 → 0 on repeat blocks. The scorecard's policy is to score each session with
the receiver that wrote its `decodes.json`, and this run changed the receiver as well as the
window, so it was **restored from the backups** (`decodes.prev.json`). Whether to re-score the old
corpus with today's receiver is an owner decision (BACKLOG T-sd).
