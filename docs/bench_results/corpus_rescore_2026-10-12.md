# The sky corpus re-scored with today's decoder (2026-10-12)

Dated record; not edited after the fact. Evidence class `real-HF` (every KiwiSDR capture in
`results/active_sounding/`, 154 sessions, 2026-09-19 … 2026-10-10). Owner gate 2026-10-12 ("go
re-decode"; `DECISIONS.md`). The decoder: today's receiver plus the rig receive passband and the
per-frame union over passband/wideband × blanked/unblanked windows
([`sounding_snr_passband_2026-10-11.md`](sounding_snr_passband_2026-10-11.md)). One receiver for the
corpus, as on 2026-10-10. Backups: `decodes.pre-2026-10-12.json` beside every session's `decodes.json`;
logs `results/rescore_2026-10-12/`.

**Result.** 152 sessions re-decoded; the 2 sessions of 2026-09-23 that keyed rung 9 keep their
decodes (the floor family was deleted on 2026-10-11, so no link can be built for it). Against the
stored decodes, at remote receivers: **394 frames gained, 0 lost** — 363 found in the passband +
blanked window, 30 in the passband + unblanked one, 1 in a wideband window.

**One trap checked, 9 frames not counted.** An unblanked window can decode a neighbouring block's
frame when the neighbour keyed the same rung and payload (the defect blanking was built against). Of
the 394, 9 (rung 22 ×6, rung 4 ×3) were found only in an unblanked window beside such a twin; they
are reverted to the old decode and marked `ambiguous_gain_reverted`. The corpus already held 2
frames of that kind from the 2026-10-10 re-score (rung 22); left as they were.

**What moved** (`ladder_scorecard.md`, regenerated): rung 4 (retired from selection, the waveform
rung 23 flies) **5 → 19 frames, 2 → 5 receivers, 3 → 10 sessions: RRL 7**; rung 22 33 → 88 frames;
rung 8 29 → 75; rung 7 79 → 114; rung 19 73 → 95 (now to 8350 km); rung 16 450 → 608; rungs 20/21
12/13 → 20/21. On 2026-10-09 rung 4 now decodes at 08:30–08:31 and 09:16–09:32 as well as before
07:40, so the "0/576 after 08:30" of `sky_tests_2026-10-09.md` was the decoder's as much as the path's.
