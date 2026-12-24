# Should the station outlive its console? (UI review A1 and A6)

Status: built on `build/station-detach`; D1–D3 hold on `stack-sim` (6 of 6) and D4 on the bench ([record](../bench_results/station_detach_c_2026-12-11.md)); the merge the owner's. Before: GO on option C (owner 2026-12-11, "proceed with the recs"). Before: proposed 2026-12-11, for the owner's gate; nothing built. The measurement it rests on:
[A6 on stack-sim](../bench_results/ui_crash_a6_2026-12-11.md).

## 1. What is measured

The console starts its station as a child process, reads the station's events by tailing its log, and sends commands
through the station's API ([UI review](ui_review_2026-12-06.md) A1: two paths for one station). On `stack-sim`, a
console killed during a contact takes its station with it in 3–5 s. The station never cuts a key-down: the PTT release
reads back "confirmed", and its rigctld and PTT guard go too. The message in flight is lost. Its Sent record is now
closed "not completed" at the next start (fixed 2026-12-11). Two defects of the same family were fixed the same night:
the daemon dropped a received message into an inbox folder not yet made, and it kept a departed host's data socket and
stopped filing mail. Both lost mail in silence.

## 2. What the incumbents do (the research step)

The prior-art files did not cover this; the search of 2026-12-11 found the following, and no more.

* ARDOP and VARA run as their own long-lived processes, and a host attaches over TCP command and data ports
  ([ARDOP host interface](https://www.winlink.org/sites/default/files/downloads/ardop_tnc_host_mode_interface_spec.pdf);
  ardopc listens on 8515 when started alone, [notes](https://www.cantab.net/users/john.wiseman/Documents/ARDOPC.html)).
  Winlink Express may start the TNC itself, but the TNC is not the host's child.
* What either does with an on-air link when its host's socket drops is not documented in anything found. A user report
  has a closed VARA's ports in TIME_WAIT for about 60 s, blocking a quick restart
  ([wine-bugs](https://list.winehq.org/mailman3/hyperkitty/list/wine-bugs@winehq.org/message/AYTJEZLLIQGQ6OBHNIRMXST7RWCQMIDV)).
* Fractor's own TNC already follows that model for Pat: a host that leaves does not stop the daemon, and the next host
  attaches.

## 3. Options

* **A. Keep the teardown** (today). The station goes with the console, never mid-key-down. Cost: a console crash ends
  the contact and the listening; a restarted console starts a new station (seconds of bring-up, no ramp).
* **B. Detach and reattach** (the incumbents' shape). The console starts the station in its own session with its output
  to a file. On start, the console first asks the API port for a running station, and reattaches through the API's
  snapshot and event stream (`station_api.py` already pushes every log record to watchers). That also closes A1: the
  log tail goes, the API is the one path. Costs: a station runs with no console showing it. It still IDs, its PTT
  guard and watchdog stand, and "Answer calls" keeps answering. The console must find and stop an orphan (the station
  lock and API port name it). A bound is needed for a station left alone, for example stop answering after N minutes
  with no client. Unattended answering is automatic control in some jurisdictions (the US limits automatically
  controlled data stations to set sub-bands, 47 CFR 97.221), so the bound is also a compliance question.
* **C. B, without answering while detached.** The station finishes the contact in progress, then stops answering until
  a console reattaches. This keeps the message, and keeps the station attended in the sense the band plans assume.

## 4. Recommendation

C. It copies the incumbents' process shape (a TNC outlives its host) and makes the API the console's only path (A1). It
does not decide unattended operation by accident: that stays the stretch goal the owner named on 2026-11-22.

## 5. Falsifiers, before any build

* D1 (`stack-sim`, `scripts/stacksim/ui_crash.py` adapted): with the console killed at 0.2–2.8 s into a DATA key-down,
  the message reaches the peer bit-exact on at least 5 of 6 runs, and no run leaves a key-down unclosed on the medium.
* D2: after the contact, a detached station keys nothing until a console reattaches (the medium logs no `tx` from it).
* D3: a console started beside a detached station reattaches (it shows the station's state from the API's snapshot)
  and starts no second station; the station lock and the rigctld check hold.
* D4 (`RF-bench`, dummy load): one console kill mid-contact on a real rig, PTT read back 0 after the station's release.
