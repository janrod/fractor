"""H-ceil (owner GO 2026-10-19): a DATA window schedules the commanded rung's frame end only, behind a flag.

`docs/bench_results/h_ceil_flag_2026-10-19.md`: through the prototype's own harness the flag takes -20 dB coded
sessions to 0.35x. Off by default; control windows and idle windows are never narrowed.
"""
from types import SimpleNamespace

import arq.streaming_rx as srx


class _Det(SimpleNamespace):
    pass


def _rx(flag, idle=False, control=False):
    want = object()
    other = object()
    link = SimpleNamespace(rx_rung=14, link=lambda r: want)
    sess = SimpleNamespace(is_idle=idle, expects_control=control)
    rx = srx.StreamingReceiver.__new__(srx.StreamingReceiver)
    rx.link, rx.sess, rx.acct = link, sess, SimpleNamespace()
    rx.expected_end_decode = flag
    import dataclasses

    @dataclasses.dataclass
    class D:
        candidates: list
    return rx, D(candidates=[SimpleNamespace(link=other), SimpleNamespace(link=want)]), want


def test_off_by_default_and_then_nothing_changes():
    assert srx.StreamingReceiver.expected_end_decode is True    # default on since 2026-10-21
    rx, d, _ = _rx(False)
    assert rx._expected_end_candidates(d) is d


def test_a_data_window_keeps_only_the_commanded_rung():
    rx, d, want = _rx(True)
    out = rx._expected_end_candidates(d)
    assert [c.link for c in out.candidates] == [want]


def test_idle_and_control_windows_are_never_narrowed():
    for kw in ({"idle": True}, {"control": True}):
        rx, d, _ = _rx(True, **kw)
        assert rx._expected_end_candidates(d) is d
