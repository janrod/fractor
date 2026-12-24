"""Repository-wide test fixtures.

The antenna interlock (`radio.antenna`, owner gate 2026-09-28) refuses to key when
FRACTOR_ANTENNA_BAND is unset. Every test that exercises a keying path does so against a
simulated rig, which is a dummy load in the interlock's terms, so the suite declares
``dummy`` by default. The interlock's own tests (`scripts/tests/test_antenna_interlock.py`)
override this per test, including unsetting it, so the refusal itself stays covered.
"""
import pytest


@pytest.fixture(autouse=True)
def _antenna_is_a_dummy_load_in_tests(monkeypatch):
    monkeypatch.setenv("FRACTOR_ANTENNA_BAND", "dummy")



def pytest_configure(config):
    """Under ``-n``, schedule ``xdist_group`` members together (``--dist loadgroup``).

    Several expensive simulations are run ONCE per module and shared by the tests that assert
    on them (a seeded session is deterministic, so re-running it per test bought nothing). That
    only stays one run under xdist if the consumers land on one worker, which is what
    ``loadgroup`` guarantees for tests marked ``xdist_group``. ``-n`` alone implies ``load``,
    which ignores the mark, so it is upgraded here; ungrouped tests schedule exactly as under
    ``load``, and an explicit ``--dist`` other than ``load`` is respected.

    Two halves, because xdist decides it in two processes: the controller picks the scheduler
    from ``option.dist``, and each worker re-parses the command line and tags group members only
    if IT saw ``--dist loadgroup`` -- so the decision is forwarded through ``workerinput``.
    """
    config.addinivalue_line(
        "markers", "xdist_group(name): run these tests on one xdist worker (shared fixture)")
    workerinput = getattr(config, "workerinput", None)
    if workerinput is not None:
        if workerinput.get("fractor_loadgroup"):
            config.option.loadgroup = True
    elif getattr(config.option, "dist", None) == "load":
        config.option.dist = "loadgroup"


@pytest.hookimpl(optionalhook=True)
def pytest_configure_node(node):
    """xdist controller hook: tell each worker the run was upgraded to ``loadgroup``."""
    node.workerinput["fractor_loadgroup"] = node.config.getvalue("dist") == "loadgroup"
