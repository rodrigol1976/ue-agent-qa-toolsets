"""L2 acceptance: the visual regression tools with the real editor.

Runs ONLY in the editor (group `UEAgentQA.Editor`, with `-nullrhi`): it imports `unreal`. The local
`compileall` check compiles this file without importing it. Every path lives in a temporary folder:
the tools are called through `save_baseline_at` and `compare_at` with `baselines_dir` and `visual_dir`.

Contract (`toolsets/visual.py`):
  - an invalid name raises (`TypeError` for a non-str, `ValueError` for a bad str) and a missing
    reference raises `FileNotFoundError`, before anything is written; thresholds are checked before
    any read; an existing reference without `overwrite=True` raises `FileExistsError` and stays as it was;
  - `compare_at` against a reference taken from `tests/fixtures/engine_capture.png`, under `-nullrhi`,
    is `incomparable` with a reason of the closed list (`capture_failed` expected) and a valid
    `manifest.json`, never `pass`; the reason seen is printed (`REASON SEEN`);
  - `capture_in_game_view` turns the game mode on for the call and restores the state it read (`False`
    and `True`), also when the call raises;
  - a failing `record_run` propagates and the reference already saved stays; a failing capture saves nothing;
  - the class is registered under `ue_agent_qa.toolsets.visual.VisualRegressionTools`.
[NV] not run in the editor yet: the Python names `editor_get_game_view` and `editor_set_game_view`
(from `LevelEditorSubsystem.h:72, 75`, no stub in the clone) and the map name read below.
"""
import contextlib
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import unreal

from ue_agent_qa.core import manifest, png, sidecar, verdict
from ue_agent_qa.toolsets import _evidence, visual

NAME = "qa_demo"
REGISTERED = "ue_agent_qa.toolsets.visual.VisualRegressionTools"


def tests_dir():
    here = os.path.dirname(os.path.abspath(__file__))
    while not os.path.isfile(os.path.join(here, "tests", "fixtures", "engine_capture.png")):
        parent = os.path.dirname(here)
        assert parent != here, "tests/fixtures/engine_capture.png not found above " + __file__
        here = parent
    return os.path.join(here, "tests")


def editor_subsystem():
    return unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)


def must_not_capture(payload):
    raise AssertionError("the capture must not be reached")


class Case(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="visual-l2-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.baselines, self.visual = (os.path.join(self.root, n) for n in ("baselines", "visual"))
        os.makedirs(self.baselines)
        os.makedirs(self.visual)

    def mount(self, png_file=True, json_file=True, sidecar_bytes=None):
        fixtures = os.path.join(tests_dir(), "fixtures")
        if png_file:
            shutil.copy(os.path.join(fixtures, "engine_capture.png"), os.path.join(self.baselines, NAME + ".png"))
        if json_file:
            with open(os.path.join(fixtures, "visual", "sidecar_valid.json"), encoding="utf-8") as handle:
                data = json.load(handle)
            data["map"] = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world().get_name()
            with open(os.path.join(self.baselines, NAME + ".json"), "wb") as handle:
                handle.write(sidecar_bytes if sidecar_bytes is not None else sidecar.dumps_sidecar(data))

    def snapshot(self, folder):
        return {n: open(os.path.join(folder, n), "rb").read() for n in sorted(os.listdir(folder))}

    def only_run(self):
        runs = os.listdir(self.visual)
        self.assertEqual(len(runs), 1, runs)
        return os.path.join(self.visual, runs[0])


class BoundaryTests(Case):
    def test_invalid_names_raise_before_anything_is_written_or_captured(self):
        for name, error in [("Upper", ValueError), ("a/b", ValueError), ("x" * 65, ValueError), ("", ValueError),
                            ("-start", ValueError), (None, TypeError), (5, TypeError)]:
            with self.subTest(name=name):
                with self.assertRaises(error):
                    visual.save_baseline_at(name, baselines_dir=self.baselines)
                with self.assertRaises(error):
                    visual.compare_at(name, baselines_dir=self.baselines, visual_dir=self.visual, capture=must_not_capture)
        self.assertEqual((os.listdir(self.baselines), os.listdir(self.visual)), ([], []))

    def test_a_valid_name_without_reference_is_a_missing_file_not_a_bad_name(self):
        with self.assertRaises(FileNotFoundError):
            visual.compare_at("x" * 64, baselines_dir=self.baselines, visual_dir=self.visual, capture=must_not_capture)

    def test_a_missing_half_of_the_reference_raises_without_manifest(self):
        for png_file, json_file in [(False, False), (True, False), (False, True)]:
            with self.subTest(png=png_file, json=json_file):
                self.setUp()
                self.mount(png_file, json_file)
                with self.assertRaises(FileNotFoundError):
                    visual.compare_at(NAME, baselines_dir=self.baselines, visual_dir=self.visual, capture=must_not_capture)
                self.assertEqual(os.listdir(self.visual), [])

    def test_an_invalid_sidecar_raises_without_manifest(self):
        self.mount(sidecar_bytes=b"{}")
        with self.assertRaises(sidecar.SidecarError):
            visual.compare_at(NAME, baselines_dir=self.baselines, visual_dir=self.visual, capture=must_not_capture)
        self.assertEqual(os.listdir(self.visual), [])

    def test_thresholds_are_checked_before_any_read(self):
        for ratio, tolerance in [(2, 8), (True, 8), (0.001, 256), (0.001, 8.0)]:
            with self.subTest(ratio=ratio, tolerance=tolerance), self.assertRaises(ValueError):
                visual.compare_at(NAME, ratio, tolerance, baselines_dir=self.baselines, visual_dir=self.visual,
                                  capture=must_not_capture)

    def test_overwrite_is_refused_and_the_reference_stays_as_it_was(self):
        self.mount()
        before = self.snapshot(self.baselines)
        for kwargs, error in [({}, FileExistsError), ({"overwrite": False}, FileExistsError), ({"overwrite": 1}, TypeError)]:
            with self.subTest(kwargs=kwargs), self.assertRaises(error):
                visual.save_baseline_at(NAME, baselines_dir=self.baselines, **kwargs)
        self.assertEqual(self.snapshot(self.baselines), before)


class CompareTests(Case):
    def test_without_a_usable_capture_the_verdict_is_incomparable_with_a_valid_manifest(self):
        self.mount()
        before = self.snapshot(self.baselines)
        result = json.loads(visual.compare_at(NAME, baselines_dir=self.baselines, visual_dir=self.visual))
        print("REASON SEEN:", result["reason"])
        self.assertEqual(result["verdict"], "incomparable")
        self.assertIn(result["reason"], verdict.REASONS)
        run_dir = self.only_run()
        self.assertEqual(os.path.basename(run_dir), result["run_id"])
        with open(os.path.join(run_dir, "manifest.json"), "rb") as handle:
            data = manifest.loads_manifest(handle.read())
        self.assertEqual(data["result"]["status"], "incomparable")
        self.assertEqual(data["result"]["reason"], result["reason"])
        self.assertNotIn(NAME + ".diff.png", os.listdir(run_dir))
        self.assertEqual(self.snapshot(self.baselines), before)

    def test_an_empty_capture_is_capture_failed_with_a_valid_manifest(self):
        self.mount()
        result = json.loads(visual.compare_at(NAME, baselines_dir=self.baselines, visual_dir=self.visual,
                                              capture=lambda payload: {}))
        self.assertEqual((result["verdict"], result["reason"]), ("incomparable", "capture_failed"))
        run_dir = self.only_run()
        with open(os.path.join(run_dir, "manifest.json"), "rb") as handle:
            manifest.loads_manifest(handle.read())
        self.assertEqual(sorted(os.listdir(run_dir)), ["manifest.json", "verdict.json"])

    def test_the_capture_receives_the_pose_saved_in_the_sidecar(self):
        self.mount()
        seen = []
        visual.compare_at(NAME, baselines_dir=self.baselines, visual_dir=self.visual,
                          capture=lambda payload: seen.append(payload) or {})
        self.assertEqual(seen, [{"captureTransform": {"w": 1.0, "x": 0.0, "y": 0.0, "z": 0.0},
                                 "annotations": {"gridSpacing": 0, "maxLabelDistance": 0}}])


class GameModeTests(Case):
    def test_the_game_mode_is_on_during_the_call_and_restored_after_it(self):
        editor = editor_subsystem()
        self.addCleanup(editor.editor_set_game_view, editor.editor_get_game_view())
        for initial in (False, True):
            with self.subTest(initial=initial):
                editor.editor_set_game_view(initial)
                during = []
                answer = {"ok": True}

                def call(toolset, tool, payload):
                    during.append((editor.editor_get_game_view(), toolset, tool, payload))
                    return answer

                self.assertIs(visual.capture_in_game_view({"p": 1}, call=call), answer)
                self.assertEqual(during, [(True, "EditorToolset.EditorAppToolset", "CaptureViewport", {"p": 1})])
                self.assertEqual(editor.editor_get_game_view(), initial)

    def test_the_game_mode_is_restored_when_the_call_raises(self):
        editor = editor_subsystem()
        self.addCleanup(editor.editor_set_game_view, editor.editor_get_game_view())

        def failing(toolset, tool, payload):
            raise RuntimeError("capture exploded")

        for initial in (False, True):
            with self.subTest(initial=initial):
                editor.editor_set_game_view(initial)
                with self.assertRaises(RuntimeError):
                    visual.capture_in_game_view({}, call=failing)
                self.assertEqual(editor.editor_get_game_view(), initial)


class SaveTests(Case):
    def test_a_failing_record_run_propagates_and_a_failing_capture_saves_nothing(self):
        with contextlib.ExitStack() as stack:
            for owner in (_evidence, visual):
                if hasattr(owner, "record_run"):
                    stack.enter_context(mock.patch.object(owner, "record_run", side_effect=OSError("record_run boom")))
            try:
                visual.save_baseline_at(NAME, baselines_dir=self.baselines)
            except Exception as error:
                reached = "record_run boom" in str(error)
            else:
                self.fail("save_baseline_at returned although record_run was made to fail")
        print("SAVE BRANCH:", "record_run reached" if reached else "capture failed")
        if reached:
            self.assertEqual(sorted(os.listdir(self.baselines)), [NAME + ".json", NAME + ".png"])
            with open(os.path.join(self.baselines, NAME + ".png"), "rb") as handle:
                png.decode_png(handle.read())
            with open(os.path.join(self.baselines, NAME + ".json"), "rb") as handle:
                sidecar.loads_sidecar(handle.read())
        else:
            self.assertEqual(os.listdir(self.baselines), [])


class RegistrationTests(unittest.TestCase):
    def test_the_visual_toolset_is_registered_under_the_checked_name(self):
        self.assertTrue(unreal.ToolsetRegistry.is_toolset_registered(REGISTERED))
        self.assertFalse(unreal.ToolsetRegistry.is_toolset_registered(REGISTERED + "X"))


if __name__ == "__main__":
    unittest.main()
