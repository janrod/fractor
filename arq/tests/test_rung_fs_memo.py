"""A rung's sample rate is its family's, whatever the link's options (`AdaptiveLink.rung_fs`, memoised per process,
2026-11-25): the memo is decision-identical only if no option a link is built with changes it."""
from __future__ import annotations

import pytest

import arq.link as L
from arq.link import AdaptiveLink


@pytest.mark.parametrize("rung", [3, 4, 6, 12])
def test_a_rungs_rate_does_not_depend_on_the_links_options(rung):
    rates = {AdaptiveLink(**kw).link(rung).fs
             for kw in ({}, {"frac_spaced": True}, {"frac_spaced": False}, {"whiten": True}, {"n_taps": 8})}
    assert len(rates) == 1, (rung, rates)


def test_the_memo_answers_what_the_rung_answers(monkeypatch):
    monkeypatch.setattr(L, "_RUNG_FS", {})
    link = AdaptiveLink(rungs=[3, 4])
    assert link.capture_fs == max(link.link(3).fs, link.link(4).fs)
    assert L._RUNG_FS == {3: float(link.link(3).fs), 4: float(link.link(4).fs)}
