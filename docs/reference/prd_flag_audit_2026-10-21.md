# PRD — the station flag audit before the alpha (2026-10-21)

**Status: decided 2026-10-21; the 12 deletions and B2 built the same day ([record](../bench_results/v5_b1_and_flag_audit_2026-10-21.md)); A1 waits on P-drive's bench steps; C1 held and the cap is default-on ([record](../bench_results/r_anchor_c1_default_2026-10-21.md)).** The owner approved the 12 deletions and chose A1 (calibration default-on after P-drive's open steps), B2 (rung 27 behind `--top-rung`, R3 the one rule, `--drive-rule` deleted) and C1 (the anchor cap's protosim leg, then default-on before B1); DECISIONS 2026-10-21. Written as a proposal the same day. Every deletion and every default change below is an
owner call, recorded in [`DECISIONS.md`](../DECISIONS.md) before code. Asked for by the owner's engineering review
of 2026-10-21 ("agree with all recommendations"): the alpha's default set has never flown as one set, and the station
carries 79 options.

**Method.** The parser of `scripts/stations/station_v0_03.py` captured at `8b3eea7`, every option with its default
and help text; each flag classed by what the alpha needs from it. Reachability rows are in
`scripts/tests/reachability.py`. Nothing here is a measurement; the classes are a reading of the code and the docs.

## 1. The classes

| class | meaning | count |
|---|---|---|
| **O** operator | identity, rig, audio, jurisdiction, payload, logging: documented in the quickstart | 32 |
| **D** default on, off switch kept | shipped behaviour; the `--no-` form is a bench escape hatch | 13 |
| **V** v5 candidate | becomes the default at the bump, then the flag is deleted | 3 |
| **A** alpha decision | the default must be decided before the alpha | 3 |
| **T** tuning, expert | a real knob whose default is right; hidden from the quickstart | 16 |
| **X** delete candidate | superseded, "NOT shipped", or a bench A/B whose question is answered | 12 |

## 2. The table

| flag | default | class | recommendation |
|---|---|---|---|
| `--role`, `--callsign`, `--message`, `--session-id`, `--target` | — | O | keep |
| `--audio-device`, `--auto-audio`, `--rig-model`, `--rig-port`, `--rig-baud`, `--rig-conf`, `--civaddr`, `--set-mode` | — | O | keep; the quickstart names `--auto-audio` and `--set-mode PKTUSB` |
| `--vox`, `--ptt-type`, `--ptt-port`, `--ptt-rts`, `--ptt-dtr` | CAT PTT | O | keep: the interface variants a second operator owns |
| `--jurisdiction`, `--licence-class` | JA | O | keep; whether an undeclared jurisdiction refuses at release is O-jur's open question |
| `--serve`, `--max-keydowns`, `--dry-run`, `--dry-run-snr` | — | O | keep |
| `--log`, `--no-log`, `--tag`, `--watts`, `--distance-m` | log on | O | keep |
| `--tx-peak` | natural | O | keep: the manual drive for a rig calibration cannot read |
| `--allow-voice-mode`, `--no-preflight` | off | O | keep as logged safety overrides |
| `--t2`, `--detected-ack`, `--lbt`, `--robust-dd-retry`, `--robust-establish`, `--allow-cross-fs` | on | D | keep the `--no-` forms |
| `--expected-end-decode`, `--reply-sized-search`, `--declare-turnaround` | on | D | keep the `--no-` forms |
| `--idle-edge-span`, `--continuous-rx`, `--crawl-detector`, `--scheduled-end` | on | D | keep the `--no-` forms |
| `--tiered-control`, `--compact-deep-data`, `--addressed-connect` | off | V | default at v5, then delete the flag (W-v5 §4) |
| `--calibrate-drive` | off | A | **default on** (P-drive's landing): the first alpha blocker |
| `--drive-rule` | `r1` | A | **`r3`** with SP-4's linear cap: the rule that tells the rigs apart (owner 2026-10-18/19); then delete the option, one rule ships |
| `--anchor-slot-cap` | unset | A | default 2 after its protosim leg (owner 2026-10-21), or stay opt-in for the alpha |
| `--known-bits`, `--ceiling-upshift`, `--no-progress-s`, `--fade-hold-s`, `--max-burst` | shipped values | T | keep, expert |
| `--turnaround`, `--listen-guard`, `--turnaround-state` | shipped values | T | keep, expert |
| `--taps` | 6 | T | keep: the FTX-1F receive case (`--taps 12`) |
| `--crawl-detector-scope` | `all` | T | keep, expert |
| `--doppler` | measured | T | keep: a seed only |
| `--acq-gate`, `--acq-gate-audit` | off | T | keep while R-anchor's sync-gated question is open; otherwise X |
| `--whiten`, `--whiten-fallback`, `--whiten-fallback-trigger` | off | T | keep until W1's bench A/B answers; then default or delete |
| `--legacy-cat` | off | X | delete: its help names it "the proven fallback until the kill-9 bench gate passes", which passed 2026-10-18 (PTT guard) |
| `--legacy-rx` | off | X | delete: the blocking full-window record, a bench A/B against the streaming receiver, default since 2026-09-14 |
| `--pinned` | off | X | delete: "v0.02 behaviour", no rate adaptation |
| `--no-chase` | off | X | keep or delete with A6 (Chase delivers 0 bytes live); low stakes |
| `--announced-end` | off | X | delete: `--scheduled-end` (default on) implies it |
| `--s2-night`, `--listen-bracket`, `--adaptive-reply` | off | X | delete: each help text says "NOT shipped"; A5 names `--adaptive-reply` the reverted outlier |
| `--tap-lead`, `--tap-lead-max`, `--tap-lead-fallback` | off | X | delete: opt3's lead list and lead memory (2026-10-19) choose the lead per frame on the default path |
| `--excise` | off | X | delete or park: "measured in sim only", never flown |

The counts in §1 count each option once; `--no-chase`, `--acq-gate*` and the whitening trio are the judgement cases.

## 3. What the audit proposes

1. **Delete the X rows** in one commit, with a LESSONS line each where a flag carried a result. The rule is the
   repo's own ("retire legacy by deletion"). Each deletion needs its reachability row removed or re-pointed.
2. **Decide the three A rows** with P-drive's default-on and the R-anchor protosim leg.
3. **Delete the three V rows at the v5 bump**, after they become the default.
4. **Split the help into operator and expert**: the O rows in `--help`, the D/T rows under an "expert" argument
   group. This is a presentation change, no behaviour change.
5. **B1 flies the result**: the alpha's default set, as one set, on the bench, after v5.

After 1–3 the station has 79 − 12 − 3 − 1 (`--drive-rule`) = 63 options, 32 of them for operators.

**What would prove this wrong.** A deleted X flag that a bench runbook, a harness script or a test still passes. The
deletion commit greps `scripts/`, `docs/reference/*runbook*` and the tests for every name first, and the blast-radius
gate runs on the tree.
