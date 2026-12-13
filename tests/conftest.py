"""How pytest runs the tests: in parallel, and at two levels.

    python -m pytest            every test (before a commit)
    python -m pytest --quick    while editing: a score per backend and the tests that convert little

After a change to how scores are read, `scripts/regress.py` compares the output of every test PDF with an earlier one.
(`python -m unittest discover tests` runs every test too, one after the other, without this file.)
"""
import inspect
import unittest

import pytest

# the reference scores of the quick level: one per backend that has a reference, and the generated score of symbols
QUICK_SCORES = {
    "Schütz die mit Tränen",  # MuseScore
    "Victoria",  # Finale
    "Brahms-Neue_Liebeslieder-15",  # Sibelius
    "Zum_schluss,_op.65_no.15_Brahms",  # Capella
    "IMSLP19716-PMLP46230-O_Magnum_Mysterium",  # LilyPond
    "gaps-ms4-Leland",
}
# (tests of the glyph tool reading whole scores; GUI tests running conversions)
SLOW_CLASSES = {"TestDiagnose", "TestInk", "TestSurvey", "TestWindow", "TestWorker"}
LEFT_OUT = pytest.StashKey[int]()


def pytest_addoption(parser):
    parser.addoption("--quick", action="store_true", help="one score per backend and the tests that convert little")


def is_quick(item):
    cls = item.cls
    pdf = getattr(cls, "PDF", None)
    if pdf is not None:
        return pdf.stem in QUICK_SCORES
    # (a rule checked on a private score: a whole conversion each)
    return cls is None or (cls.__name__ not in SLOW_CLASSES and "private_rule(" not in inspect.getsource(item.function))


@pytest.hookimpl(tryfirst=True)  # (before pytest-xdist reads the groups)
def pytest_collection_modifyitems(config, items):
    if config.getoption("--quick"):
        out = [i for i in items if not is_quick(i)]
        items[:] = [i for i in items if is_quick(i)]
        config.hook.pytest_deselected(items=out)
        config.stash[LEFT_OUT] = len(out)
        if hasattr(config, "workeroutput"):  # (a parallel process: the main one collects nothing)
            config.workeroutput["left_out"] = len(out)
    for i in items:
        # a class that prepares something for all its tests (a conversion) stays in one process
        if i.cls is not None and i.cls.setUpClass.__func__ is not unittest.TestCase.setUpClass.__func__:
            i.add_marker(pytest.mark.xdist_group(i.cls.__name__))


@pytest.hookimpl(optionalhook=True)
def pytest_testnodedown(node, error):
    n = getattr(node, "workeroutput", {}).get("left_out")
    if n is not None:
        node.config.stash[LEFT_OUT] = n


def pytest_terminal_summary(terminalreporter, config):
    n = config.stash.get(LEFT_OUT, 0)
    if n:
        terminalreporter.write_line(f"--quick: {n} tests left out; run them all before a commit (without --quick)")
