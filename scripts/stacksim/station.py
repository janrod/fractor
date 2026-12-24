#!/usr/bin/env python3
"""Run the deployable station, unmodified, on the stack-sim medium. `stack-sim`.

`docs/reference/prd_stack_sim_2026-11-08.md` §2. Two substitutions at the operating-system boundary, nothing
inside the station:

* `sounddevice` is :mod:`stacksim.netsd`, so the station's audio path (``SoundDeviceAudio``,
  ``SoundCardStreamingCapture``) runs as shipped against the medium's blocks;
* the rig is Hamlib's Dummy (``--rig-model 1``) through the station's own ``HamlibRig``, rigctld and PTT guard.
  Once rigctld is up the launcher tunes it to ``STACKSIM_DIAL`` (default 14.118 MHz) in PKTUSB, as an operator
  tunes a real rig, so preflight and ``check_transmit`` read a real dial back; and the stand-in reports that
  rigctld's PTT to the medium.

Every other argument is the station's own:

    STACKSIM_MEDIUM=127.0.0.1:8765 STACKSIM_NAME=A python scripts/stacksim/station.py --role responder \\
        --callsign JA1CALL --audio-device 0,1 --rig-model 1 --rig-port none --set-mode PKTUSB --tx-peak 0.066
"""
from __future__ import annotations

import os
import socket
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(_REPO), str(_REPO / "scripts" / "stations")]

from stacksim import netsd  # noqa: E402

sys.modules["sounddevice"] = netsd
if os.environ.get("STACKSIM_LOCKSTEP") == "1":
    # Lockstep (`prd_harnesses_2026-11-25.md` §8): the process's clock becomes the medium's once the capture opens;
    # installed before anything else imports, so a default argument bound to `time.monotonic` binds this one.
    from stacksim import vclock  # noqa: E402
    netsd.VCLOCK = vclock.install(lambda: netsd._client)
    if os.environ.get("STACKSIM_DEBUG_WAIT"):
        import faulthandler  # noqa: E402
        faulthandler.dump_traceback_later(15, repeat=True)

import radio.hardware as hardware  # noqa: E402

DIAL_HZ = int(os.environ.get("STACKSIM_DIAL", "14118000"))
_start = hardware.HamlibRig.start


def _start_on_the_medium(self) -> None:
    _start(self)
    port = self.daemon_port
    with socket.create_connection(("127.0.0.1", port), timeout=2.0) as s:
        f = s.makefile("rwb")
        for cmd in (f"F {DIAL_HZ}", "M PKTUSB 3000"):
            f.write(cmd.encode() + b"\n")
            f.flush()
            reply = f.readline().strip()
            if reply != b"RPRT 0":
                raise hardware.RigError(f"stack-sim: Dummy rig refused {cmd!r}: {reply!r}")
    netsd.set_rigctld(port)


hardware.HamlibRig.start = _start_on_the_medium
_ptt = hardware.HamlibRig.ptt


def _ptt_on_the_medium(self, on: bool):
    """The station's own PTT call, then the medium told at once: the 10 ms rigctld poll alone let a CW ID's first
    block (it has no lead silence) reach the medium before its PTT did (2026-11-08). The poll stays as the
    backstop for an un-key from elsewhere, such as the PTT guard."""
    result = _ptt(self, on)
    netsd.client().ptt(bool(on))
    return result


hardware.HamlibRig.ptt = _ptt_on_the_medium

if os.environ.get("STACKSIM_LOCKSTEP") == "1":
    # The verified release un-keys through `ptt_off_bounded` / `ptt_off_oob`, not `ptt(False)`; in real time the
    # medium learns of it from the rigctld poll, which lockstep does not run (`netsd.set_rigctld`), so the un-key
    # paths report too. Without them both stations stayed keyed and each heard only zeros (2026-11-26).
    def _off_reporting(name):
        real = getattr(hardware.HamlibRig, name)

        def _off(self, *a, **k):
            result = real(self, *a, **k)
            netsd.client().ptt(False)
            return result
        setattr(hardware.HamlibRig, name, _off)
    for _name in ("ptt_off_bounded", "ptt_off_oob"):
        _off_reporting(_name)

if os.environ.get("STACKSIM_LOCKSTEP") == "1":
    # The compute model (harness PRD §9): in lockstep a station's computation takes medium time, a modelled cost on a
    # named machine. After each span decode the main thread waits on the medium for the decode's cost (the decode
    # queue's seam), and before each key-down for the rest of the bench's reply latency. STACKSIM_COMPUTE_TABLE names the
    # machine's cost table (default: the Mac mini's, the real-time reference); STACKSIM_COMPUTE_KEYDOWN_S the constant.
    import atexit  # noqa: E402
    import json as _json  # noqa: E402
    import threading as _th  # noqa: E402

    import arq.decode_queue as _dq  # noqa: E402
    from stacksim.compute_model import KEYDOWN_S, ComputeModel  # noqa: E402

    _table = os.environ.get("STACKSIM_COMPUTE_TABLE") or str(
        _REPO / "docs" / "bench_results" / "rung_cost_table_2026-11-25_m2pro.json")
    COMPUTE = ComputeModel.from_table(_table, float(os.environ.get("STACKSIM_COMPUTE_KEYDOWN_S", KEYDOWN_S)))

    def _charge(seconds: float) -> None:
        vc = netsd.VCLOCK
        if seconds > 0 and vc is not None and vc.live and _th.current_thread() is _th.main_thread():
            vc.sleep(seconds)

    _queue_execute = _dq.DecodeQueue._execute
    _queue_submit = _dq.DecodeQueue.submit

    def _submit_queued(self, job, *, inline: bool = False):
        # A job handed to the worker is counted from here, not from when the worker starts it: `computing()` reads
        # zero between the queue's put and the worker's `_execute`, and the medium stepped in that gap by however far
        # the scheduler let the main thread run (2026-11-27: `main` against itself in lockstep parted by 0.03 s at
        # its first DATA key-down on 2 of 6 cell-seeds, three runs at once on the laptop).
        if self.worker and not inline:
            with _PENDING_LOCK:
                _QUEUED[0] += 1
                _QUEUED_IDS.add(id(job))
        return _queue_submit(self, job, inline=inline)
    _dq.DecodeQueue.submit = _submit_queued

    def _unqueue(job) -> None:
        with _PENDING_LOCK:
            if id(job) in _QUEUED_IDS:
                _QUEUED_IDS.discard(id(job))
                _QUEUED[0] -= 1

    def _execute_charged(self, job):
        # On whichever thread runs the job: inline, the main thread waits on the medium for the decode's modelled
        # time; on the decode worker, the worker waits for the medium to reach it while the main thread keeps
        # polling the capture, the change the worker exists for. The medium stands still from the job's submission
        # until its finish sample is recorded (the hold below), so only the model's time passes on it.
        try:
            result = _queue_execute(self, job)
        except BaseException:
            _unqueue(job)
            raise
        if job.kind == "decode":
            passes = (result.timing or {}).get("pass_costs") or []
            s = COMPUTE.decode_s(passes, any(f is not None for f in result.res[0]))
            vc = netsd.VCLOCK
            if s > 0 and vc is not None and vc.live:
                if _th.current_thread() is _th.main_thread():
                    vc.sleep(s)
                else:
                    # The worker finishes at this sample; the main thread waits no further than it and holds there
                    # until the result is posted (`Ticket._finish` below), so it sees the result at exactly that
                    # sample. The finish is read while the job still counts as queued: the medium cannot have
                    # stepped since the job was submitted. Deterministic.
                    c = vc.get()
                    finish = int(c.vindex) + max(1, int(round(s * c.fs)))
                    with _PENDING_LOCK:
                        _PENDING.append(finish)
                    _unqueue(job)
                    _LOCAL.finish = finish
                    vc._wait_index(finish)
        _unqueue(job)
        return result
    _dq.DecodeQueue._execute = _execute_charged

    _PENDING: list[int] = []
    _PENDING_LOCK = _th.Lock()
    _QUEUED = [0]                    # jobs submitted to the worker whose finish is not yet recorded
    _QUEUED_IDS: set[int] = set()
    _LOCAL = _th.local()
    _ticket_finish = _dq.Ticket._finish

    def _finish_and_release(self, *a, **k):
        _ticket_finish(self, *a, **k)
        f = getattr(_LOCAL, "finish", None)
        if f is not None:
            _LOCAL.finish = None
            with _PENDING_LOCK:
                if f in _PENDING:
                    _PENDING.remove(f)
    _dq.Ticket._finish = _finish_and_release

    _ticket_done = _dq.Ticket.done

    def _done_when_due(self) -> bool:
        # Whether a worker's result is in, asked on the main thread at or past the sample its decode finishes at, is
        # yes: wait for the post. A main thread whose wait ended at the finish asked before the worker posted and was
        # told no, so it saw the result one wait later, or at the finish if the worker posted first, by the scheduler's
        # order (2026-11-27: `main` against itself parted on 2 of 33). Before the finish the answer is no, and the
        # medium cannot pass the finish (the cap). Capping the clock until the result was read instead livelocked
        # every run: the capture's `advance` loops on the clock inside one call and never reads the ticket.
        if _ticket_done(self) or _th.current_thread() is not _th.main_thread():
            return _ticket_done(self)
        vc = netsd.VCLOCK
        while not _ticket_done(self):
            with _PENDING_LOCK:
                due = vc is not None and any(f <= int(vc.get().vindex) for f in _PENDING)
            if not due:
                return False
            vclock._sleep(0.0005)       # wall time: the worker is posting
        return True
    _dq.Ticket.done = _done_when_due

    def _hold() -> bool:
        if _dq.computing() > 0:
            return True                  # the worker is computing: the medium stands still
        vc = netsd.VCLOCK
        with _PENDING_LOCK:
            due = min(_PENDING) if _PENDING else None
            queued = _QUEUED[0]
        if due is None:
            return queued > 0            # submitted, not yet started or not yet charged: the medium waits for it
        # A finish is pending: the worker waits for the medium to reach it, and any job queued behind starts after.
        return vc is not None and int(vc.get().vindex) >= due     # finished, not yet posted

    def _cap():
        with _PENDING_LOCK:
            return min(_PENDING) if _PENDING else None

    if netsd.VCLOCK is not None:
        netsd.VCLOCK.hold, netsd.VCLOCK.cap = _hold, _cap

    _ptt_plain = hardware.HamlibRig.ptt

    def _ptt_charged(self, on: bool, *a, **k):
        if on:
            _charge(COMPUTE.keydown())
        return _ptt_plain(self, on, *a, **k)
    hardware.HamlibRig.ptt = _ptt_charged

    def _write_compute_summary() -> None:
        log = next((sys.argv[i + 1] for i, x in enumerate(sys.argv[:-1]) if x == "--log"), None)
        if log:
            Path(log).with_suffix(".compute.json").write_text(_json.dumps(COMPUTE.summary()))
    atexit.register(_write_compute_summary)

import station_v0_03  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(station_v0_03.main(sys.argv[1:]))
