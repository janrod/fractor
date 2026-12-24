# PRD — the station and operations layer, designed as one layer (BACKLOG 4d)

**Status: Approved 2026-11-25** (owner, the gate's questions: one long-lived station process; one human-editable,
self-documenting config file with a settings UI that edits it, and the A/B switches cleaned up into good defaults and
settings that make sense; calibration once per rig and the station ID by the jurisdiction's rule; all three Fractor
improvements, each kept only if it beats the plain copy). Research:
[`prior_art_station_ops_2026-11-25.md`](prior_art_station_ops_2026-11-25.md). Nothing here is built.

## 1. The layer's job and today's failure

The station is what an operator runs: bring-up, the radio, the audio, the interlocks, identification, the host interface,
logging. Today it is one 3,200-line script with 67 flat options, 10 `.env` keys and 13 `FRACTOR_*` A/B switches in the
shipped code; the TNC re-runs the whole station for every session (rigctld, the PTT guard, the ladder, a 6 s listen, a
5.6 s CW ID, the drive ramp: 24–41 s before the first key-down, `RF-bench` s305/s306), deaf for most of it; the TNC
sends none of the `PTT`, `BUSY` or `PENDING` lines the VARA host interface carries; and the drive calibration its PRD
promised once per rig re-runs every session.

## 2. Baseline copied (the control arm)

1. **One long-lived process** (ARDOP, VARA, Mercury): bring-up once per process, or on a rig or power change; sessions
   back to back; the host dials a station that is already listening.
2. **Status to the host** (VARA's command set, which Pat drives): `PTT`, `BUSY`, `PENDING`, `CONNECTED`/`DISCONNECTED`.
3. **Drive calibrated once per rig and power setting, stored**, re-run on a change (the P-drive PRD's own promise; the
   incumbents leave drive to the operator with a tune aid, and Fractor keeps calibration because G2's legality rests on
   it).
4. **Station ID by the declared jurisdiction's rule**: the CW ID where the rule asks for it, the callsign the CONNECT and
   the frames already carry where a digital ID suffices (ARDOP's ID frame; Mercury sends none); each rule read from the
   jurisdiction survey, and an unsurveyed jurisdiction refuses to key (owner 2026-11-25).
5. **Every keying path through `check_transmit` on the read-back dial**, unchanged and tested (`--no-preflight` deleted
   2026-11-25).

## 2a. Settings (the owner's answer, 2026-11-25)

- **One human-editable config file that is its own documentation**: every setting carries a comment saying what it does,
  its default and its legal range, and the file is the single home for callsign, rig, audio, jurisdiction, antenna and
  the operator's choices. The CLI overrides it for a run and never writes it.
- **A settings UI that edits the same file** (the operator UI, BACKLOG 6a), so the file and the UI never disagree.
- **The A/B switches cleaned up**: each `FRACTOR_*` switch either becomes a good default (its arm deleted) or a setting
  that makes sense to an operator, documented in the file; research switches leave the shipped station.

## 2b. Where Fractor improves on the baseline

Each is its own switch against the control arm, kept only if it beats the plain copy on the bench (§5 item 4).

1. **Never deaf.** The capture opens before anything keys, so the station listens through its own bring-up
   (calibration ramp and ID included).
2. **Self-measured at bring-up.** The station measures its turnaround and its per-rung decode cost once (the real-time
   design's cost table, [PRD](prd_realtime_budget_2026-11-25.md)) and reports them to the host and to connection setup's
   measured answer ([PRD](prd_connection_setup_2026-11-25.md)).
3. **A health line.** One status line to the host and the UI: ALC, SWR, supply voltage, the real-time margin, so a
   station problem is seen before it costs a session.

## 3. What it deletes

The per-session re-run of the station inside the TNC; the 67 flat options as the operator surface (an operator set and an
expert set remain, both in the config file); the `.env` as a second settings home; the `FRACTOR_*` research switches in
the shipped code; the per-session calibration.

## 4. Cost

A restructuring of `scripts/stations/station_v0_03.py` and `scripts/stations/fractor_tnc.py` into a daemon with a
session loop; the operator UI (6a) gains a settings page; the config file format becomes a compatibility promise of the
alpha. New failure modes: state that leaks between sessions in a long-lived process (a soak covers it, BACKLOG T3), a
stored calibration gone stale (re-run on a rig, power or band change, and a health-line ALC alarm).

## 5. Falsifiers (gated 2026-11-25; written in full before any build)

1. **Dial to first key-down**: on both bench rigs, a dial into a running station keys its first CONNECT within 5 s
   (today 24–41 s from process start), and ten back-to-back Pat sessions run without a restart.
2. **Every keying path**: a test enumerates every key-down site and proves each passes `check_transmit` on the read-back
   dial; an unsurveyed jurisdiction refuses.
3. **Settings**: every setting the station reads appears, commented, in the config file; the UI and the file round-trip
   without loss; no `FRACTOR_*` research switch is read by the shipped station.
4. **Each improvement against the control arm**: never-deaf on frames heard during bring-up; self-measurement on
   reply-slot misses; the health line on sessions lost to a station fault.

## 6. Build step 1, the config file: falsifiers in full (written 2026-11-25 night, before the code)

`radio/station_config.py` holds one schema, the station's identity keys (today's `.env` keys: callsign, antenna,
jurisdiction, licence class, grid, rig model, port, baud, PTT port, audio device, inbox) and every
`arq.stack.StackSettings` field, each with its comment, type and default; it renders the commented TOML file and loads it
(the standard library's `tomllib`). `fractor.example.toml` is the committed, generated template. Precedence is the
station's existing one, extended: a command-line flag beats the environment, the environment (and `.env`, which stays
until the bench machines move to the file) beats the config file, the file beats the built-in default.

1. **The file is its own documentation**: every schema entry appears in `fractor.example.toml` with its comment and its
   default, every `StackSettings` field is in the schema, and the committed template equals the generator's output.
2. **Round trip and refusal**: loading the rendered file returns the values rendered, for the defaults and for a set of
   non-default values of every type; an unknown key or a wrong type refuses with the key named (a hand-edited file must
   not be half-read in silence).
3. **Precedence**: a value set in the file reaches the station's build; the environment beats the file; a flag beats both.
4. **No file, no change**: with no config file the station builds exactly as before (step 1's golden, falsifier 2 of
   the harness PRD §6, still holds).

## 7. Build step 2, the A/B switches: classification and falsifiers (written 2026-11-25 night, before the code)

The shipped code reads 13 `FRACTOR_*` switches besides the identity keys. Each is classified by what it switches; none
of the changes moves a default.

| switch | what it is | step 2 |
|---|---|---|
| `DACK_BEFORE_SWEEP`, `MIRROR_CEILING`, `SCHEDULED_END` | a default-on behaviour's legacy off arm; no harness drives it | the arm is deleted, the behaviour unconditional (`SCHEDULED_END` keeps its `--no-scheduled-end` flag for the settings clean-up) |
| `NO_BURST_STOP`, `EQ_LOOP`, `EQ_DENSE`, `TRACK_LOOP`, `DIRECT_CONV`, `BP_LEGACY` | a decision-identical speed path's reference | the environment read is deleted; the reference stays a module constant the equivalence tests set |
| `WIRE_STRICT` | a developer check of the wire-constant tables | stays, named |
| `DUMP_ALL_RX`, `RAMP_LBT_DUMP` | diagnostics dumps | stay, named; become `[diagnostics]` settings with the remaining station options |
| `FINAL_DECODE_BUDGET` | B4, built off | stays until the real-time budget ([PRD](prd_realtime_budget_2026-11-25.md)) replaces it |

1. **No A/B switch is read by shipped code**: a test enumerates every `FRACTOR_*` environment read outside tests and
   allows only the identity keys, `FRACTOR_CONFIG` and the named instruments above, each with its reason.
2. **The defaults are unchanged**: the station build's golden (harness PRD §6, falsifier 2) holds, and the deleted arms'
   pins (`test_deployable_defaults`) become pins on the code itself.
3. **The references still check the fast paths**: every equivalence test that set a reference arm still runs against it.

## 8. Build step 3, one long-lived station: falsifiers in full (written 2026-11-25 night, before the code)

`live()` is split into a bring-up, run once per process (the audio device, the rig and its rigctld, the PTT guard and
watchdog, the signal handlers, the antenna interlock, the preflight, the drive calibration, the streaming capture), and a
session, run on what the bring-up holds (its link and turn session from the one wiring, its log, its receive state, its
key-down loop). Step 3a is the split alone, `live()` calling the two in order. Step 3b makes `serve()` keep the bring-up
across sessions: each session ends with the PTT release verified and leaves the rig and the capture open; a fault the
bring-up owns (an audio device gone, a preflight block) closes it and runs it again; an unverified release or a latched
watchdog still stops the service.

1. **One session is unchanged (3a)**: the station build's golden holds; on stack-sim a default initiator-responder pair
   delivers bit-exact on wgn20, mpg10 and wgn0 (two seeds each) with goodput within the cell's seed spread of the
   pre-split station.
2. **Bring-up once (3b)**: a `--serve` responder answers ten back-to-back sessions on stack-sim without a restart, all
   delivered bit-exact, with one rigctld start, one drive calibration and one capture open in its log.
3. **Listening again at once (3b)**: from a session's end to the next session's first listen window, under 1 s on
   stack-sim (today the whole bring-up runs again; measured before and after).
4. **Every session ends safe (3b)**: each session's end records a verified PTT release (`ptt_release`) before the next
   session starts; an unverified release stops the service with exit 3, as today (a test drives both).

Step 3's runs, and the receiver defect the long-lived station exposed: [record](../bench_results/station_daemon_2026-11-25.md).
