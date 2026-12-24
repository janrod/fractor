"""The decode queue's transaction (`arq/decode_queue.py`, `prd_realtime_budget_2026-11-25.md` §8): a span decode is a
transaction on the link, snapshot, decode, restore by its rule, and the loop reads the result, not the link."""
from __future__ import annotations

import modem.decode_budget as decode_budget
from arq.decode_queue import DecodeQueue, SpanDecodeJob


class _Link:
    """The chase combiners as the queue sees them: a state a decode changes and a snapshot pair restores."""

    def __init__(self):
        self.state, self.log = 0, []

    def chase_snapshot(self):
        self.log.append("snapshot")
        return self.state

    def chase_restore(self, snap):
        self.log.append("restore")
        self.state = snap


def _decode(link, heard):
    def run():
        link.log.append("decode")
        link.state += 1                                  # a decode accumulates into the combiners
        return ([object()] if heard else [None], None, None, None, False, None)
    return run


def test_a_decode_that_hears_nothing_leaves_the_combiners_as_they_were():
    link, q = _Link(), DecodeQueue()
    r = q.run(SpanDecodeJob(decode=_decode(link, False), snapshot=link.chase_snapshot, restore=link.chase_restore,
                            restore_if=lambda res: not any(f is not None for f in res[0])))
    assert link.log == ["snapshot", "decode", "restore"] and link.state == 0 and r.restored


def test_a_decode_that_hears_keeps_what_it_combined():
    link, q = _Link(), DecodeQueue()
    r = q.run(SpanDecodeJob(decode=_decode(link, True), snapshot=link.chase_snapshot, restore=link.chase_restore,
                            restore_if=lambda res: not any(f is not None for f in res[0])))
    assert link.log == ["snapshot", "decode"] and link.state == 1 and not r.restored


def test_a_job_without_a_snapshot_never_restores():
    link, q = _Link(), DecodeQueue()
    r = q.run(SpanDecodeJob(decode=_decode(link, False), restore=link.chase_restore, restore_if=lambda res: True))
    assert link.log == ["decode"] and not r.restored


def test_only_a_budgeted_job_opens_the_budget_window():
    """`decode_budget.window(None)` masks an outer budget, so a job that asks for none must open no window."""
    seen, noted = [], []
    q = DecodeQueue()

    def decode():
        seen.append(decode_budget.current())
        return ([None], None, None, None, False, None)
    with decode_budget.window(100.0) as outer:
        q.run(SpanDecodeJob(decode=decode))
        q.run(SpanDecodeJob(decode=decode, budgeted=True, budget_units=None))
        q.run(SpanDecodeJob(decode=decode, budgeted=True, budget_units=7.0, on_budget=noted.append))
    assert seen[0] is outer and seen[1] is None and seen[2].units == 7.0
    assert len(noted) == 1 and noted[0] is seen[2]


def test_the_result_carries_a_copy_of_the_decodes_timing_and_when_it_began():
    timing = {"decode_s": 0.25}
    q = DecodeQueue()
    r = q.run(SpanDecodeJob(decode=lambda: ([None], None, None, None, False, None), timing=lambda: timing))
    timing["decode_s"] = 9.0                              # the receiver's next decode rewrites its own
    assert r.timing == {"decode_s": 0.25} and r.started_mono > 0 and q.jobs_run == 1


def test_the_queue_is_busy_exactly_while_a_job_runs():
    q, during = DecodeQueue(), []

    def decode():
        during.append(q.busy)
        return ([None], None, None, None, False, None)
    assert not q.busy
    q.run(SpanDecodeJob(decode=decode))
    assert during == [True] and not q.busy


def _res():
    return ([None], None, None, None, False, None)


def test_the_worker_runs_jobs_in_submission_order_off_the_callers_thread():
    import threading
    q, order, threads = DecodeQueue(worker=True), [], set()

    def job(i):
        def run():
            order.append(i)
            threads.add(threading.current_thread().name)
            return _res()
        return SpanDecodeJob(decode=run)
    tickets = [q.submit(job(i)) for i in range(20)]
    assert [t.result().res for t in tickets] and order == list(range(20))
    assert threads == {"decode-worker"}


def test_a_link_change_runs_in_order_with_the_decodes():
    """`arm_whiten_fallback` arms "the decodes that follow": through the worker it never lands inside one in flight."""
    q, log = DecodeQueue(worker=True), []

    def dec(tag):
        def run():
            log.append(tag)
            return _res()
        return SpanDecodeJob(decode=run)
    q.submit(dec("d1"))
    q.order(lambda: log.append("arm"))
    q.submit(dec("d2")).result()
    assert log == ["d1", "arm", "d2"]


def test_computing_counts_a_job_while_its_transaction_runs():
    import threading
    from arq.decode_queue import computing
    q, gate, seen = DecodeQueue(worker=True), threading.Event(), []

    def run():
        seen.append(computing())
        gate.wait(5.0)
        return _res()
    t = q.submit(SpanDecodeJob(decode=run))
    while not seen:
        pass
    assert seen == [1] and computing() == 1 and not t.done()
    gate.set()
    t.result()
    assert computing() == 0


def test_a_decode_error_on_the_worker_reaches_the_submitter():
    q = DecodeQueue(worker=True)

    def boom():
        raise ValueError("decode failed")
    t = q.submit(SpanDecodeJob(decode=boom))
    try:
        t.result()
    except ValueError as e:
        assert "decode failed" in str(e)
    else:
        raise AssertionError("the error was swallowed")
    assert q.submit(SpanDecodeJob(decode=_res)).result().res == _res()   # the worker lives on


def test_pending_decodes_counts_decode_jobs_until_they_finish():
    import threading
    q, gate = DecodeQueue(worker=True), threading.Event()

    def slow():
        gate.wait(5.0)
        return _res()
    t = q.submit(SpanDecodeJob(decode=slow))
    q.order(lambda: None)                                 # a control job is not a decode
    assert q.pending_decodes() == 1
    gate.set()
    t.result()
    assert q.pending_decodes() == 0
    q.run(SpanDecodeJob(decode=_res))
    assert q.pending_decodes() == 0
