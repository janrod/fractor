# The alpha tester protocol and the return path for session logs (BACKLOG F-evid)

**Status:** built 2026-12-11: the "Session report" issue form (`.github/ISSUE_TEMPLATE/session_report.yml`), `bug_report.py --worked`, the console's History export named the same way for a contact that delivered or received (the button now "Session report"), and the tester's run in `CONTRIBUTING.md` (README is at its budget and already points there); it goes live with the public repository (A11). Before: GO as drafted (owner 2026-12-11, through questions); built with the public repository (A11). Before: draft for the owner's read, 2026-12-06 (owner ~05:05: "draft it now"; no earlier draft existed although
the BACKLOG row said so). Not gated.

The alpha exists so that other operators fly Fractor on air and give back the on-air reference (CLAUDE.md, "Scope
beyond the four"; owner 2026-11-22). F2, an outside operator's first install, was dropped from the alpha on 2026-12-06
(DECISIONS), so the testers' first installs are F2's test too, and this protocol is where their reports come from.

## 1. Research: what the incumbents and this repository already do

- **The incumbents.** VARA and PACTOR return nothing from users: no session log leaves the station unless a user
  posts one to a forum. ARDOP's debug log and Winlink Express's session log are what users attach when they ask the
  groups for help, as free text. FreeDV Reporter and PSKReporter show the copying side live, with no outcomes. WSJT-X
  writes an ADIF log the operator owns. None of them collects the sessions that worked.
- **This repository.** `scripts/bug_report.py` (BACKLOG O-bug) already bundles one zip: `about.json` (package
  version, commit, platform, Python and library versions), `station_env.json` (the `FRACTOR_*` settings only) and
  the session JSONL files, with nothing else from the machine and everything shown before it is sent. On
  `ws-ui/release` the UI's "Export bug report" (`scripts/gui/bugreport.py`, PRD §4.6) adds the frame and log-schema
  versions, the UI's readiness memory, the station's forensic files beside the log and an offline `doctor` report.
  The session log (`docs/reference/station_v0_03.md` "The session log") carries per-turn SNR, rungs, retransmits,
  delivered bytes and goodput, so the station's half of every number is already in the zip.
- **What the log cannot know:** the antenna, the power at the antenna, the band and time, the peer's location, the
  path (ground wave, NVIS, skip), anything else on the frequency, and what the operator saw.

## 2. Solution

**Baseline copied:** the forum-post-with-a-log pattern (ARDOP, Winlink Express) and GitHub's issue forms, the
standard open-source return path, on the public repository (O-pub).

**Improvements, each to be kept only if it beats the plain copy:**

1. **Every session comes back, not only failures.** The tester sends the zip for sessions that delivered as well as
   for those that did not, so delivered goodput on air (G1's on-air reference) accumulates without selection bias.
2. **One zip, scored by the repository's own tools.** The tester attaches the zip that `scripts/bug_report.py` (or the UI's
   export) writes. The owner scores it with the same scripts as a bench session, with no follow-up question needed.
3. **A short form for what the log cannot know.** It is an issue form, "Session report", with these fields: both
   callsigns, the band and dial, the UTC start, the power at the antenna, the antenna, the approximate distance and
   path, what else was heard on the frequency, and a one-line verdict ("delivered", "slow", "never connected",
   "crashed").

**The tester's run** (the README carries it; this document is its source):

1. Install, and run `fractor doctor` until it passes. Paste any failing row into the issue as an install report;
   this is F2's test.
2. With a partner station, run sessions on the bands either licence allows. Use any message size; at least one in
   each direction counts.
3. After each session, or a batch of them, write the zip (`python scripts/bug_report.py --log <session log>`, or
   "Export bug report" in the UI) and open one "Session report" issue per session, the zip attached.

**Privacy.** The zip holds callsigns and dial frequencies, which are public on the air. It holds no audio unless the
tester adds the forensic `.npy` files, which are opt-in and capped at 64 MB by the UI. It holds no network, user or
file-system details beyond the platform string. The tester sees it all before attaching.

**Cost.**
- One issue form and one README section.
- `bug_report.py` gains a `--worked` tag, so the zip's name says a delivered session is not a bug.
- Owner time to score each report.
- No wire, ladder or station change.
- It forecloses nothing.

## 3. Falsifiers (written before any tester is asked)

- **FE1, the zip is enough:** on the first 10 session reports, the owner scores delivery, goodput and the per-turn
  SNR from the zip and the form alone. A follow-up question on more than 1 of the 10 fires it.
- **FE2, the worked sessions come back:** of the first 20 reports, at least 8 are of sessions that delivered.
  Fewer fires it, and the report is then a bug tracker, not an on-air reference.
- **FE3, no leak:** no zip in the first 20 contains anything outside its allow-list (checked by listing each archive
  against `bug_report.py`'s documented contents).

## 4. Open for the owner

- Whether the issue form is the only channel, or whether a shared folder or an email address also takes zips.
- Whether testers are asked for a minimum number of sessions, or for the bands that their licence and antenna allow.
