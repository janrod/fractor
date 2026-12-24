# Product PRD — WS-O (proposed), the operator and the release: from a fresh machine to a legal contact

**Status: adopted 2026-10-17 as the seventh workstream; decisions of 2026-10-17 in §7.** Its items are
O1, O5, O6, O8–O10 and the `ws-ui` draft. One of seven product PRDs; siblings are linked
from [`../BACKLOG.md`](../BACKLOG.md).

## 1. The product, in one paragraph

The public alpha is a download a licensed amateur can install, configure and operate legally, without
reading the devlog. They need:
* an SSB rig, a sound-card interface and a laptop running macOS or Linux;
* a partner station;
* their own callsign and their own jurisdiction's band plan.

The station refuses to transmit where it must not, and it never leaves the rig keyed. The release is
public: an open repository under the PolyForm Noncommercial licence, a version number, release notes
and a place to report problems. The other six PRDs define what is inside the box. This one defines the
box, the label and the safety catch.

## 2. Who it serves, and the promise

| promise | how it is measured | today |
|---|---|---|
| it installs | a fresh clone installs with the documented commands, and a dry-run passes, on macOS and one Linux | macOS met 2026-10-17 (`scripts/check_fresh_install.py`, after the O-pkg fixes of 2026-10-16); Linux unchecked |
| it is legal where the user is | the band plan covers the user's jurisdiction, or the alpha states its jurisdictions on the first screen | since 2026-10-17 the interlock knows JA, US, CA, AU and DE (`--jurisdiction`, `radio/jurisdictions.py`); the UK is unread; emission ≤ 2.8 kHz measured through the PA ([record](../bench_results/a1_emission_through_pa_2026-09-27.md)) |
| it never latches the transmitter | a hard-killed station releases PTT | interlocks and a PTT watchdog are built; the kill-9 bench test has never run ([`prd_hamlib_rig.md`](prd_hamlib_rig.md) §5) |
| it identifies itself | CW ID at least every 600 s and at session end, meeting each covered jurisdiction's rule | built (ARDOP's interval); per-jurisdiction rules unchecked |
| a stranger can follow the docs | a quickstart a second operator completes without help; the README states what is unproven | the README is stale (rung counts, defaults, file transfer); the alpha spec predates the interlocks and the ladder's growth |
| it is a release | a version, a tag, release notes, a compatibility promise for the v5 wire, a licence notice | none; the repository is private |
| it has a face | an operator surface beyond 45 command-line flags | the NiceGUI cockpit is an engineering tool; the owner deferred the installer and operator UI on 2026-10-06 (O10) |

## 3. Baseline copied, and the improvement

* **Baseline:**
  * VARA and ARDOP ship a TNC that hosts drive; Pat serves its UI on localhost;
  * Mercury ships packages for three platforms;
  * WSJT-X makes TX state and Halt the most prominent controls.

  The UI and installer PRD ([`prd_alpha_operator_ui_and_installer.md`](prd_alpha_operator_ui_and_installer.md), revision 2 2026-11-21) surveys these.
* **Improvement, built and measured:** the station's safety verdicts come from the read-back dial
  (band plan, antenna declaration, callsign, DATA mode, verified PTT release). They were built after
  real incidents (14.300 MHz, a 15 m whip on 10 m), and no surveyed incumbent has an antenna or
  band-plan interlock.

## 4. Alpha scope

**In:**
* the packaging defect fixes and a `fractor` launcher whose doctor command proves the install;
* the jurisdiction scope: a region-parameterized band plan with the emission designator (owner
  2026-10-17, option C), from a survey of public regulatory sources;
* the kill-9 test;
* the README, quickstart and alpha spec refreshed;
* the repository made public with:
  * a licence notice;
  * contributing and security policies;
  * issue templates;
  * the owner's identity removed from defaults;
* a 0.1.0a1 release with notes;
* the bug-report bundle (shared with WS-T).

**Deferred (owner 2026-10-17):** the operator UI and installer (O10). Superseded 2026-11-21 (owner: "release it with the UI"): O10 is in the release, [revision 2 of its PRD](prd_alpha_operator_ui_and_installer.md).

**Out of the alpha:** Windows (owner 2026-10-17: no Windows), unattended stations, gateways, mailbox and Winlink
integration beyond Pat as a host, and a Pi image.

## 5. Exit criteria for the public alpha

1. A fresh clone installs with the documented commands, and the doctor passes on macOS and one
   Linux (`scripts/check_fresh_install.py`, run locally).
2. The kill-9 test passes on both bench rigs, `RF-bench`.
3. The README's first screen states the covered jurisdictions and what is unproven (A3, the Pi, the
   rungs never flown).
4. A second operator completes the quickstart to a dry-run without help.
4a. (added 2026-11-21, O10) `./install.sh` reaches a passing `fractor doctor` on macOS and Debian 12, and a
   bench contact both ways and a Pat exchange are driven from the operator UI (`RF-bench`); the UI PRD's
   falsifiers F1–F8 hold.
5. The repository is public, tagged `v0.1.0a1`, with release notes and the v5 compatibility promise.

## 6. Outstanding work (IDs in [`../BACKLOG.md`](../BACKLOG.md))

O1 · O-pkg · O-jur · O-doc · O-pub · O-rel · O-bug · O10 · O8 · O-win.

## 7. Owner decisions (2026-10-17, [`../DECISIONS.md`](../DECISIONS.md))

* WS-O is the seventh workstream row in `CLAUDE.md`.
* Jurisdictions: region-parameterized (option C), from a survey of public regulatory sources.
* The operator UI and installer (O10) stay deferred; the surfaces are the command line, the host
  interface and a doctor command. Superseded 2026-11-21: the UI and installer are in the release.
* No Windows.
* Making the repository public, when and under which licence notice: open (owner, TBD).

## 8. Risks

* **A public release is irreversible.** Anything in the history is published with it: identity
  defaults, recordings, credentials in old commits. The scrub happens before the visibility change.
* **Jurisdiction errors become someone else's violation.** A wrong segment in a public band plan is
  a licensee's problem, not just ours. One channel was already wrong once (17 m, P1.6 in
  [`roadmap_worldwide_standard.md`](roadmap_worldwide_standard.md)).
