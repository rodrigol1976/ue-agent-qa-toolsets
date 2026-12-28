"""`evidence_dir` names a folder only from a valid run id, and `_reserve_run` reserves a run folder.

`toolsets/_paths.py` imports `unreal`, which exists only inside the editor: the module is executed from its file with a
stand-in for `unreal` that is in `sys.modules` only while the module runs. The clock is a stand-in too: a `datetime`
module that says what the test says, whichever way `_paths` imports it."""
import datetime
import importlib.util
import os
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

import ue_agent_qa.core.ids  # loaded before the stand-in, so that restoring `sys.modules` keeps the real core

SAVED = os.path.join(os.sep, "project", "Saved")


def load_paths(modules=None):
    """The module under test, executed without running the `toolsets` package; `modules` are stand-ins too."""
    folder = os.path.dirname(importlib.util.find_spec("ue_agent_qa").origin)
    spec = importlib.util.spec_from_file_location("ue_agent_qa.toolsets._paths",
                                                  os.path.join(folder, "toolsets", "_paths.py"))
    module = importlib.util.module_from_spec(spec)
    unreal = types.ModuleType("unreal")
    unreal.SystemLibrary = types.SimpleNamespace(get_project_directory=lambda: os.path.dirname(SAVED),
                                                 get_project_saved_directory=lambda: SAVED)
    with mock.patch.dict(sys.modules, {"unreal": unreal, **(modules or {})}):
        spec.loader.exec_module(module)
    return module


def clock_module(clock):
    """A stand-in `datetime` module whose `datetime.now` says `clock["now"]`, in the zone it is asked for."""
    class Frozen(datetime.datetime):
        @classmethod
        def now(cls, tz=None):
            return clock["now"].astimezone(tz) if tz else clock["now"]

    module = types.ModuleType("datetime")
    module.__dict__.update({key: value for key, value in vars(datetime).items() if not key.startswith("__")})
    module.datetime = Frozen
    return module


class EvidenceDirTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.paths = load_paths()

    def test_a_valid_run_id_names_its_folder_under_the_saved_directory(self):
        for run_id in ("20261223T044547Z", "20261223T044547Z-smoke_1"):
            with self.subTest(run_id=run_id):
                self.assertEqual(self.paths.evidence_dir("visual", run_id),
                                 os.path.join(SAVED, "UEAgentQA", "visual", run_id))

    def test_a_text_that_is_not_a_run_id_is_refused_instead_of_becoming_a_folder(self):
        for run_id in ("../outside", "20261223T044547Z/..", "/elsewhere", "20261223T044547Z\n"):
            with self.subTest(run_id=run_id):
                with self.assertRaises(ValueError):
                    self.paths.evidence_dir("visual", run_id)


class ReserveRunTests(unittest.TestCase):
    """`_reserve_run` moved here from `toolsets/visual.py`: the same folder names and the same suffixes."""

    def setUp(self):
        self.clock = {"now": datetime.datetime(2026, 12, 28, 13, 15, tzinfo=datetime.timezone.utc)}
        self.paths = load_paths({"datetime": clock_module(self.clock)})
        self.root = tempfile.mkdtemp(prefix="reserve-run-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)

    def reserve(self, folder=None):
        self.assertTrue(hasattr(self.paths, "_reserve_run"), "toolsets/_paths.py has no _reserve_run yet")
        return self.paths._reserve_run(folder or self.root)

    def test_a_free_second_names_the_folder_by_its_utc_stamp_and_creates_it_with_its_parents(self):
        folder = os.path.join(self.root, "UEAgentQA", "reports")  # does not exist yet
        zone = datetime.timezone(datetime.timedelta(hours=-3))  # 10:15:03 there is 13:15:03 in UTC
        self.clock["now"] = datetime.datetime(2026, 12, 28, 10, 15, 3, tzinfo=zone)
        run_id, run_dir = self.reserve(folder)
        self.assertEqual((run_id, run_dir), ("20261228T131503Z", os.path.join(folder, "20261228T131503Z")))
        self.assertTrue(os.path.isdir(run_dir))
        self.assertEqual(ue_agent_qa.core.ids.validate_run_id(run_id), run_id)

    def test_a_taken_folder_gets_the_next_free_suffix_and_stays_as_it_was(self):
        first, first_dir = self.reserve()
        with open(os.path.join(first_dir, "kept.txt"), "w", encoding="utf-8") as handle:
            handle.write("x")
        os.mkdir(os.path.join(self.root, first + "-2"))  # a gap is skipped, never reused
        got = [self.reserve()[0] for _ in range(2)]
        self.assertEqual(got, [first + "-3", first + "-4"])
        self.assertEqual(os.listdir(first_dir), ["kept.txt"])
        for run_id in got:
            self.assertEqual(ue_agent_qa.core.ids.validate_run_id(run_id), run_id)

    def test_the_next_second_starts_again_without_a_suffix(self):
        first, _ = self.reserve()
        self.clock["now"] += datetime.timedelta(seconds=1)
        self.assertEqual((first, self.reserve()[0]), ("20261228T131500Z", "20261228T131501Z"))


if __name__ == "__main__":
    unittest.main()
