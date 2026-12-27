from __future__ import annotations

import shutil

import pytest

from meridian import paths
from meridian.core import scenario
from meridian.stages import s23_pipeline as pipeline


@pytest.fixture(scope="session")
def base():
    return scenario.load_baseline(paths.CONFIG / "baseline.json")


@pytest.fixture
def assumptions(base):
    return dict(base["assumptions"])


@pytest.fixture(scope="session")
def demo_run(tmp_path_factory):
    """One full demo in a temporary folder: (summary, output folder, database path)."""
    root = tmp_path_factory.mktemp("demo")
    mp = pytest.MonkeyPatch()
    mp.setenv("MERIDIAN_OUT", str(root))
    try:
        out = pipeline.demo(root / "demo.db")
    finally:
        mp.undo()
    return out, root, root / "demo.db"


@pytest.fixture(scope="session")
def demo24_run(demo_run, tmp_path_factory):
    """Stage 24's demo on a copy of Stage 23's, as `python -m meridian demo` runs them one after the other."""
    from meridian.stages import s24_pipeline
    root = tmp_path_factory.mktemp("demo24")
    shutil.copytree(demo_run[1], root, dirs_exist_ok=True)
    mp = pytest.MonkeyPatch()
    mp.setenv("MERIDIAN_OUT", str(root))
    try:
        out = s24_pipeline.demo(root / "demo.db")
    finally:
        mp.undo()
    return out, root, root / "demo.db"


@pytest.fixture(scope="session")
def demo28_run(demo24_run, tmp_path_factory):
    """Stage 28's demo on a copy of Stage 24's: (results, output folder, database path)."""
    from helpers import copy_db

    from meridian.stages import s28_pipeline
    root = tmp_path_factory.mktemp("demo28")
    shutil.copytree(demo24_run[1], root, dirs_exist_ok=True)
    copy_db(demo24_run[2], root / "demo.db")
    mp = pytest.MonkeyPatch()
    mp.setenv("MERIDIAN_OUT", str(root))
    try:
        out = s28_pipeline.demo(root / "demo.db")
    finally:
        mp.undo()
    return out, root, root / "demo.db"


@pytest.fixture(scope="session")
def demo22_run(demo28_run, tmp_path_factory):
    """Stage 22's demo on a copy of Stage 28's: (results, output folder, database path)."""
    from helpers import copy_db

    from meridian.stages import s22_pipeline
    root = tmp_path_factory.mktemp("demo22")
    shutil.copytree(demo28_run[1], root, dirs_exist_ok=True)
    copy_db(demo28_run[2], root / "demo.db")
    # The published verdicts, as in the repository. Stage 29 judges what Stage 22 submits, so its file is one run older.
    shutil.copytree(paths.ROOT / "exports" / "stage-29", root / "exports" / "stage-29")
    mp = pytest.MonkeyPatch()
    mp.setenv("MERIDIAN_OUT", str(root))
    try:
        out = s22_pipeline.demo(root / "demo.db")
    finally:
        mp.undo()
    return out, root, root / "demo.db"


@pytest.fixture(scope="session")
def demo29_run(demo22_run, tmp_path_factory):
    """Stage 29's demo on a copy of Stage 22's: (results, output folder, database path)."""
    from helpers import copy_db

    from meridian.stages import s29_pipeline
    root = tmp_path_factory.mktemp("demo29")
    shutil.copytree(demo22_run[1], root, dirs_exist_ok=True)
    copy_db(demo22_run[2], root / "demo.db")
    mp = pytest.MonkeyPatch()
    mp.setenv("MERIDIAN_OUT", str(root))
    try:
        out = s29_pipeline.demo(root / "demo.db")
    finally:
        mp.undo()
    return out, root, root / "demo.db"


@pytest.fixture(scope="session")
def demo27_run(demo29_run, tmp_path_factory):
    """Stage 27's demo on a copy of Stage 29's: (results, output folder, database path)."""
    from helpers import copy_db

    from meridian.stages import s27_pipeline
    root = tmp_path_factory.mktemp("demo27")
    shutil.copytree(demo29_run[1], root, dirs_exist_ok=True)
    copy_db(demo29_run[2], root / "demo.db")
    mp = pytest.MonkeyPatch()
    mp.setenv("MERIDIAN_OUT", str(root))
    try:
        out = s27_pipeline.demo(root / "demo.db")
    finally:
        mp.undo()
    return out, root, root / "demo.db"


@pytest.fixture(scope="session")
def demo21_run(demo27_run, tmp_path_factory):
    """Stage 21's demo on a copy of Stage 27's: (results, output folder, database path)."""
    from helpers import copy_db

    from meridian.stages import s21_pipeline
    root = tmp_path_factory.mktemp("demo21")
    shutil.copytree(demo27_run[1], root, dirs_exist_ok=True)
    copy_db(demo27_run[2], root / "demo.db")
    mp = pytest.MonkeyPatch()
    mp.setenv("MERIDIAN_OUT", str(root))
    try:
        out = s21_pipeline.demo(root / "demo.db")
    finally:
        mp.undo()
    return out, root, root / "demo.db"


@pytest.fixture(scope="session")
def demo30_ready(demo21_run, tmp_path_factory):
    """Stages 21 to 29 have run, and Stage 30 has not: (output folder, database path)."""
    from helpers import copy_db

    from meridian.stages import s25_pipeline, s26_pipeline
    root = tmp_path_factory.mktemp("ready30")
    shutil.copytree(demo21_run[1], root, dirs_exist_ok=True)
    copy_db(demo21_run[2], root / "demo.db")
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("MERIDIAN_OUT", str(root))
        s25_pipeline.demo(root / "demo.db")
        s26_pipeline.demo(root / "demo.db")
    return root, root / "demo.db"


@pytest.fixture(scope="session")
def demo30_run(demo30_ready, tmp_path_factory):
    """Stage 30's demo on a copy of all the others: (results, output folder, database path)."""
    from helpers import copy_db

    from meridian.stages import s30_pipeline
    root = tmp_path_factory.mktemp("demo30")
    shutil.copytree(demo30_ready[0], root, dirs_exist_ok=True)
    copy_db(demo30_ready[1], root / "demo.db")
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("MERIDIAN_OUT", str(root))
        out = s30_pipeline.demo(root / "demo.db")
    return out, root, root / "demo.db"


@pytest.fixture(scope="session")
def demo30_inputs(demo30_ready):
    """What Stage 30 reads. Copy it before you change it."""
    from meridian.stages.s30_inputs import read_all
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("MERIDIAN_OUT", str(demo30_ready[0]))
        return read_all()


@pytest.fixture
def db(tmp_path):
    d = pipeline.open_store(tmp_path / "t.db")
    yield d
    d.close()
