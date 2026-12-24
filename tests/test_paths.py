"""`evidence_dir` names a folder only from a valid run id.

`toolsets/_paths.py` imports `unreal`, which exists only inside the editor: the module is executed from its file with a
stand-in for `unreal` that is in `sys.modules` only while the module runs."""
import importlib.util
import os
import sys
import types
import unittest
from unittest import mock

import ue_agent_qa.core.ids  # loaded before the stand-in, so that restoring `sys.modules` keeps the real core

SAVED = os.path.join(os.sep, "project", "Saved")


def load_paths():
    """The module under test, executed without running the `toolsets` package."""
    folder = os.path.dirname(importlib.util.find_spec("ue_agent_qa").origin)
    spec = importlib.util.spec_from_file_location("ue_agent_qa.toolsets._paths",
                                                  os.path.join(folder, "toolsets", "_paths.py"))
    module = importlib.util.module_from_spec(spec)
    unreal = types.ModuleType("unreal")
    unreal.SystemLibrary = types.SimpleNamespace(get_project_directory=lambda: os.path.dirname(SAVED),
                                                 get_project_saved_directory=lambda: SAVED)
    with mock.patch.dict(sys.modules, {"unreal": unreal}):
        spec.loader.exec_module(module)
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


if __name__ == "__main__":
    unittest.main()
