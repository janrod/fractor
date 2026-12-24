"""The receive path's decode queue: one span decode at a time, as a transaction on the link (BACKLOG 4c).

`docs/reference/prd_realtime_budget_2026-11-25.md` §7-§8. A span decode is not a pure function: `AdaptiveLink.receive`
writes the link's decode instruments, feeds the Doppler tracker and keeps the chase combiners across decodes, and the
frame-driven poll restores the combiners when a decode hears nothing. So decodes run one at a time, in the order they
are submitted, and each one's restore happens before the next one starts: a job is the whole transaction (snapshot,
decode under the final-decode budget, restore if its rule says so), and the poll loop reads what the decode did from the
job's result, never from the link.

Two modes. Inline (step a, the library's default and every unit test's): a job runs when it is submitted, on the
caller's thread; nothing about the receiver's decisions changed (`lockstep_diff.py`, 33 of 33 identical). Worker
(step b, the deployable's, §9): one process-wide thread owns the link and runs every worker-mode queue's jobs one at a
time in submission order, so the poll loop keeps reading the capture and running its detectors while a decode runs. A
process has one link, so one thread; a long-lived station's sessions share it rather than leak one each. `computing()`
counts jobs mid-transaction: lockstep holds the medium while it is not zero (the seam, owner GO 2026-11-26).
"""
from __future__ import annotations

import queue
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable

import modem.decode_budget as decode_budget


@dataclass
class SpanDecodeJob:
    """One span decode as a transaction. ``decode`` returns the `_decode_span` tuple (frames first); ``snapshot`` /
    ``restore`` are the link's chase snapshot pair (``None``: the decode takes none, as the train re-decode); the rule
    ``restore_if(result)`` is fixed at submission from the loop's state then; with ``budgeted`` the decode runs inside
    the final-decode budget's window of ``budget_units`` (``None`` there masks an outer budget, as `decode_budget.window`
    does; a job that is not ``budgeted`` opens no window at all) and ``on_budget`` reads it after; ``timing`` returns the
    decode's timing."""

    decode: Callable[[], tuple]
    snapshot: Callable[[], Any] | None = None
    restore: Callable[[Any], None] | None = None
    restore_if: Callable[[tuple], bool] = lambda res: False
    budgeted: bool = False
    budget_units: float | None = None
    on_budget: Callable[[Any], None] | None = None
    timing: Callable[[], dict | None] = lambda: None
    kind: str = "decode"           # "control": a link change run in order (`DecodeQueue.order`), not a decode


@dataclass
class DecodeResult:
    """What a job did: the decode tuple, the monotonic instant it began, a copy of its timing, whether it restored."""

    res: tuple
    started_mono: float
    timing: dict | None
    restored: bool


_COMPUTING = [0]
_COMPUTING_LOCK = threading.Lock()


def computing() -> int:
    """Jobs mid-transaction, every queue counted (lockstep's hold: the medium waits while this is not zero)."""
    return _COMPUTING[0]


class Ticket:
    """A submitted job's result, when the job has run (at once inline, later on the worker)."""

    def __init__(self) -> None:
        self._on_done = None
        self._done = threading.Event()
        self._result: DecodeResult | None = None
        self._error: BaseException | None = None

    def _finish(self, result: DecodeResult | None = None, error: BaseException | None = None) -> None:
        self._result, self._error = result, error
        if self._on_done is not None:
            self._on_done()
        self._done.set()

    def done(self) -> bool:
        return self._done.is_set()

    def result(self) -> DecodeResult:
        self._done.wait()
        if self._error is not None:
            raise self._error
        assert self._result is not None
        return self._result


_WORK: "queue.Queue[tuple[DecodeQueue, SpanDecodeJob, Ticket]]" = queue.Queue()
_WORKER: list[threading.Thread] = []
_WORKER_LOCK = threading.Lock()


def _worker_loop() -> None:
    while True:
        q, job, ticket = _WORK.get()
        try:
            ticket._finish(result=q._execute(job))
        except BaseException as e:           # noqa: BLE001 -- the submitter re-raises it
            ticket._finish(error=e)


def _ensure_worker() -> None:
    with _WORKER_LOCK:
        if not _WORKER or not _WORKER[0].is_alive():
            t = threading.Thread(target=_worker_loop, name="decode-worker", daemon=True)
            t.start()
            _WORKER[:] = [t]


class DecodeQueue:
    """Runs span decodes one at a time, inline or on the process's decode worker (``worker=True``)."""

    def __init__(self, worker: bool = False) -> None:
        self.worker = bool(worker)
        self.busy = False          # a job is mid-transaction
        self.jobs_run = 0
        self._pending_decodes = 0  # submitted decode jobs not yet finished (control jobs not counted)
        if self.worker:
            _ensure_worker()

    def submit(self, job: SpanDecodeJob, *, inline: bool = False) -> Ticket:
        """Queue a job: inline (or with ``inline``) it runs now, on this thread; on the worker it runs after every job
        submitted before."""
        t = Ticket()
        if job.kind == "decode":
            self._pending_decodes += 1
            t._on_done = self._decode_done
        if not self.worker or inline:
            t._finish(result=self._execute(job))     # an error raises here, as a plain call would
            return t
        _WORK.put((self, job, t))
        return t

    def _decode_done(self) -> None:
        self._pending_decodes -= 1

    def pending_decodes(self) -> int:
        """Decode jobs submitted and not yet finished. The receiver keeps this at most one: it reads the link's
        last-decode fields (``last_decode_link``) after a result and before its next submission, which holds only
        while one decode is in flight."""
        return self._pending_decodes

    def order(self, fn: Callable[[], None]) -> Ticket:
        """Run ``fn`` on the link in order with the decodes (a link change that applies to "the decodes that follow",
        as `AdaptiveLink.arm_whiten_fallback`): inline now; on the worker after every job submitted before it."""
        def run() -> tuple:
            fn()
            return ((), None, None, None, False, None)
        return self.submit(SpanDecodeJob(decode=run, kind="control"))

    def run(self, job: SpanDecodeJob) -> DecodeResult:
        """Submit and wait: the caller gets the result before it does anything else."""
        return self.submit(job).result()

    def _execute(self, job: SpanDecodeJob) -> DecodeResult:
        """The transaction, on whichever thread runs it."""
        self.busy = True
        with _COMPUTING_LOCK:
            _COMPUTING[0] += 1
        try:
            snap = job.snapshot() if job.snapshot is not None else None
            t0 = time.monotonic()
            if job.budgeted:
                with decode_budget.window(job.budget_units) as bgt:
                    res = job.decode()
                if bgt is not None and job.on_budget is not None:
                    job.on_budget(bgt)
            else:
                res = job.decode()
            timing = job.timing()
            restored = job.snapshot is not None and job.restore is not None and bool(job.restore_if(res))
            if restored:
                job.restore(snap)
            self.jobs_run += 1
            return DecodeResult(res=res, started_mono=t0, timing=dict(timing) if timing is not None else None,
                                restored=restored)
        finally:
            with _COMPUTING_LOCK:
                _COMPUTING[0] -= 1
            self.busy = False
