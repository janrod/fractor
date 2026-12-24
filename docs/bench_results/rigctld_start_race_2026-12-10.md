# The `rigctld` start fault traced and fixed on a branch: another app takes the port between the probe and the bind (2026-12-10, `sim`)

Dated record; not edited after the fact. A defect fix, not gated; the merge is the owner's (BACKLOG 2ae). During the
fast-fading runs of 2026-12-09, 2 of about 330 lockstep `stack-sim` runs never started. In each, the Hamlib Dummy
`rigctld` exited on start (rc=1, no message), and the runs were voided and re-run
([Step 1c](fast_fading_step1c_2026-12-09.md), which also records that the fault reproduced 1 in 480 off the harness and
was left untraced). Every station starts its rig through the same `HamlibRig.start` (`radio/hardware.py`), so the fault
is the deployable's.

## The trace

All on the Mac mini, Hamlib 4.7.2, starts 16 at a time (scripts in `~/fractor-bench-data/2026-12-09_fft/tools/`,
`rigrace2.py` to `rigrace5.py`):

1. **What `rigctld` says.** Launched as `HamlibRig.start` launches it, with `-vvvvv`, 960 starts: 4 exited rc=1 after
   0.21–0.22 s, each ending `main: Using IPV6` / `main: bind: Address already in use` / `binding failed: Network
   error 48`. The rig opened; the listening socket did not.
2. **Not two of our starts.** With every start's port logged, all 3 failures of the next 960 starts had a port drawn by
   only that start in its batch.
3. **Whose port.** With `netstat` read at each failure (960 starts, 5 failures), every failing port was the local end
   of another app's established connection: four on the LAN address (remote ports 5228 and 443), one on an IPv6
   link-local address.
4. **What blocks the bind.** `rigctld` started beside an established connection on the LAN address and beside IPv4
   sockets bound or listening on the port. It exited rc=1 beside an IPv6 socket bound or listening on it. `start()`
   probed the port by binding 127.0.0.1, which sees none of the IPv6 holders.

The probe closes its socket before `rigctld` binds. In that window (about 0.2 s) the kernel can hand the same
ephemeral port to another app's outgoing connection. Every failing port was such a connection by the time `netstat`
ran, so this is the likely mechanism; how the connection held the port at the moment of the bind is not traced.

## The fix (`fix/rigctld-port` `98ad1155`)

* `HamlibRig._free_tcp_port` probes the way `rigctld` binds: the IPv6 wildcard, dual-stack, falling back to the IPv4
  wildcard. A port held at probe time is no longer handed out.
* `start()` gives `rigctld` up to three launches, each on a fresh port, when the daemon exits before accepting a
  connection. A misconfigured rig exits on every launch and still raises after the third, about 0.6 s later.
* Tests in `radio/tests/test_hamlib_rig.py`: a launch onto a port an IPv6 socket holds comes up on its second
  launch, and the probe's port takes a wildcard dual-stack bind (19 of 19 pass).
* Blast radius on the exact branch tree, on the mini: 146 test files, 2807 passed, 3 skipped, 2 xfailed, rc 0.

## Before and after, through `HamlibRig.start`

| tree | starts | failed | started on the second launch |
|---|---|---|---|
| before (`research/fast-fading-top` `d7155153`, `main`'s `radio/hardware.py`) | 960 | 5 (0.52%) | — |
| after (`fix/rigctld-port` `98ad1155`) | 960 | 0 | 4 |

The wildcard probe alone does not remove the fault: four starts still lost their first port. The retry is what
closes it. On a station `start()` runs before anything keys, so a failed start costs a restart, not a transmission.

## What this does not show

The rate on a Raspberry Pi, or on a machine with less network traffic, is unmeasured. The mini's own background
connections (HTTPS, Google's push service on 5228) were the competing apps here.
