"""Lead memory (2026-10-19, `docs/bench_results/lead_memory_2026-10-19.md`): a lead that converged is tried first next time.

On a real rig path the shipped lead failed 7 of 9 frames of a burst before lead 1 converged, each failure a full turbo
decode. The full-list fallback now tries the remembered lead first; the candidate set is unchanged, only the order.
"""
from types import SimpleNamespace

import numpy as np

import modem.turbo_qam_fs as tqf


def _link(memory=True):
    cfg = SimpleNamespace(tap_lead_max=4, tap_lead_fallback_all=True, tap_lead=0)
    return SimpleNamespace(cfg=cfg, lead_list="all", lead_memory=memory)


def _run(link, monkeypatch, good_lead=1):
    tried = []

    def fake(lk, y0, y1, meta, nv, tm, lead):
        tried.append(int(lead))
        return SimpleNamespace(converged=(int(lead) == good_lead))
    monkeypatch.setattr(tqf, "_demodulate_fs_at", fake)
    res = tqf.demodulate_fs(link, np.zeros(8), np.zeros(8), {}, 1.0)
    return tried, res


def test_the_converged_lead_is_tried_first_on_the_next_frame(monkeypatch):
    link = _link()
    first, r1 = _run(link, monkeypatch)
    second, r2 = _run(link, monkeypatch)
    assert first == [0, 1] and r1.converged
    assert second == [1] and r2.converged          # one decode instead of two


def test_without_memory_every_frame_pays_the_shipped_lead(monkeypatch):
    link = _link(memory=False)
    _run(link, monkeypatch)
    second, _ = _run(link, monkeypatch)
    assert second == [0, 1]


def test_a_changed_channel_costs_one_pass_and_the_full_list_still_runs(monkeypatch):
    """The remembered lead fails: the shipped order resumes, nothing is skipped but the lead already tried."""
    link = _link()
    _run(link, monkeypatch, good_lead=1)
    tried, res = _run(link, monkeypatch, good_lead=3)
    assert tried == [1, 0, 2, 3] and res.converged
    assert sorted(set(tried)) == [0, 1, 2, 3]


def test_the_deferred_first_list_tries_the_remembered_lead_then_the_shipped_one(monkeypatch):
    """SP-1: an unproven rung's `first` list uses the memory too, and still runs the shipped lead after it."""
    link = _link()
    _run(link, monkeypatch, good_lead=1)              # learns lead 1
    link.lead_list = "first"
    tried, res = _run(link, monkeypatch, good_lead=1)
    assert tried == [1] and res.converged
    tried, res = _run(link, monkeypatch, good_lead=0)  # the path moved back to the shipped lead
    assert tried == [1, 0] and res.converged


def test_the_station_shares_one_lead_across_its_coherent_rungs():
    """SP-1: a lead learned on one coherent rung seeds the others and any rung built later."""
    from arq.link import AdaptiveLink
    lk = AdaptiveLink()
    lk.link(3); lk.link(0)
    lk.link(3)._qam_link._lead_memory = 1
    lk._share_lead_memory(3)
    assert lk.link(0)._qam_link._lead_memory == 1
    assert lk.link(15)._qam_link._lead_memory == 1     # built after the share
