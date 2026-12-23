"""L2 acceptance: the visual regression tools with the real editor.

Runs ONLY in the editor (group `UEAgentQA.Editor`, with `-nullrhi`): it imports `unreal`. The local
`compileall` check compiles this file without importing it. Every path lives in a temporary folder:
`save_baseline_at` and `compare_at` both take `baselines_dir`, `visual_dir` and `capture`, and most tests
inject a capture built from `tests/fixtures/engine_capture.png` instead of rendering the viewport.

Contract (`toolsets/visual.py`):
  - an invalid name raises (`TypeError` for a non-str, `ValueError` for a bad str) and a missing
    reference raises `FileNotFoundError`, before anything is written; thresholds are checked before
    any read; an existing reference without `overwrite=True` raises `FileExistsError` and stays as it was;
  - `compare_at` with the same pixels as the reference is `pass`; with changed pixels it is `fail` and the
    diff image marks them; with no usable capture it is `incomparable` with a reason of the closed list;
  - the run folder of a comparison holds fixed file names (`capture.png`, `capture.json`, `diff.png`,
    `verdict.json`, `manifest.json`); the reference name appears only in the contents, so a reference named
    `manifest` or `verdict` cannot overwrite the evidence and the manifest stays valid;
  - `save_baseline_at` writes the reference PNG and its sidecar, and records a run holding the manifest only;
  - when an exception that is not a native tool error propagates, no empty run folder is left in `visual_dir`;
  - `capture_in_game_view` turns the game mode on for the call and restores the state it read (`False`
    and `True`), also when the call raises;
  - a failing `record_run` propagates and the reference already saved stays; a failing capture saves nothing;
  - the class is registered under `ue_agent_qa.toolsets.visual.VisualRegressionTools`.
"""
import base64
import contextlib
import hashlib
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
RED = b"\xff\x00\x00\xff"
RUN_FILES = ["capture.json", "capture.png", "diff.png", "manifest.json", "verdict.json"]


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


def read_bytes(path):
    with open(path, "rb") as handle:
        return handle.read()


def sha256_of(path):
    return hashlib.sha256(read_bytes(path)).hexdigest()


def engine_capture_bytes():
    return read_bytes(os.path.join(tests_dir(), "fixtures", "engine_capture.png"))


def capture_value(png_bytes):
    """What `CaptureViewport` answers: a base64 PNG, the field of view and the camera pose."""
    return {"image": {"data": base64.b64encode(png_bytes).decode("ascii"), "mimeType": "image/png"},
            "cameraFOV": 90.0, "cameraLocation": {"x": 100.0, "y": -250.5, "z": 180.0},
            "cameraRotation": {"pitch": -15.0, "yaw": 90.0, "roll": 0.0}}


class Case(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="visual-l2-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.baselines, self.visual = (os.path.join(self.root, n) for n in ("baselines", "visual"))
        os.makedirs(self.baselines)
        os.makedirs(self.visual)

    def mount(self, png_file=True, json_file=True, sidecar_bytes=None, name=NAME):
        fixtures = os.path.join(tests_dir(), "fixtures")
        if png_file:
            shutil.copy(os.path.join(fixtures, "engine_capture.png"), os.path.join(self.baselines, name + ".png"))
        if json_file:
            with open(os.path.join(fixtures, "visual", "sidecar_valid.json"), encoding="utf-8") as handle:
                data = json.load(handle)
            data["label"] = name
            data["image"] = "../UEAgentQA/baselines/%s.png" % name
            data["map"] = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world().get_name()
            with open(os.path.join(self.baselines, name + ".json"), "wb") as handle:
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
                    visual.save_baseline_at(name, baselines_dir=self.baselines, visual_dir=self.visual,
                                            capture=must_not_capture)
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
                visual.save_baseline_at(NAME, baselines_dir=self.baselines, visual_dir=self.visual,
                                        capture=must_not_capture, **kwargs)
        self.assertEqual(self.snapshot(self.baselines), before)


class CompareTests(Case):
    def check_run(self, name, expected, png_bytes):
        """Compare the reference `name` with an injected capture; check the run folder and return it."""
        self.mount(name=name)
        result = json.loads(visual.compare_at(name, baselines_dir=self.baselines, visual_dir=self.visual,
                                              capture=lambda payload: capture_value(png_bytes)))
        self.assertEqual(result["verdict"], expected)
        run_dir = self.only_run()
        self.assertEqual(os.path.basename(run_dir), result["run_id"])
        self.assertEqual(sorted(os.listdir(run_dir)), RUN_FILES)
        data = manifest.loads_manifest(read_bytes(os.path.join(run_dir, "manifest.json")))
        self.assertEqual(data["result"]["status"], expected)
        self.assertEqual(data["command"]["arguments"]["name"], name)
        self.assertEqual({item["role"]: item["name"] for item in data["files"]},
                         {"baseline": name + ".png", "baseline_sidecar": name + ".json", "capture": "capture.png",
                          "capture_sidecar": "capture.json", "diff": "diff.png", "verdict": "verdict.json"})
        for item in data["files"]:
            folder = run_dir if item["location"] == "run" else self.baselines
            self.assertEqual(sha256_of(os.path.join(folder, item["name"])), item["sha256"], item["role"])
        written = json.loads(read_bytes(os.path.join(run_dir, "verdict.json")).decode("utf-8"))
        self.assertEqual((written["schema"], written["verdict"], written["name"]), (verdict.SCHEMA, expected, name))
        side = sidecar.loads_sidecar(read_bytes(os.path.join(run_dir, "capture.json")))
        self.assertEqual((side["label"], os.path.basename(side["image"])), (name, "capture.png"))
        return run_dir

    def test_a_reference_named_manifest_keeps_the_manifest_valid(self):
        self.check_run("manifest", "pass", engine_capture_bytes())

    def test_a_reference_named_verdict_keeps_the_verdict(self):
        self.check_run("verdict", "pass", engine_capture_bytes())

    def test_a_changed_capture_fails_and_the_diff_marks_the_changed_pixels(self):
        reference = png.decode_png(engine_capture_bytes())
        pixels = bytearray(reference.pixels)
        for start in range(0, 4 * 10000, 4):
            pixels[start] = (pixels[start] + 128) & 0xFF
        changed = png.encode_png(reference.width, reference.height, bytes(pixels))
        run_dir = self.check_run(NAME, "fail", changed)
        diff = png.decode_png(read_bytes(os.path.join(run_dir, "diff.png")))
        self.assertEqual((diff.width, diff.height), (reference.width, reference.height))
        self.assertEqual(bytes(diff.pixels[:4]), RED)
        self.assertNotEqual(bytes(diff.pixels[4 * 10000:4 * 10000 + 4]), RED)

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
        self.assertNotIn("diff.png", os.listdir(run_dir))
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

    def test_a_capture_that_raises_leaves_no_run_folder_and_restores_the_game_mode(self):
        self.mount()
        editor = editor_subsystem()
        self.addCleanup(editor.editor_set_game_view, editor.editor_get_game_view())

        def failing(toolset, tool, payload):
            raise RuntimeError("capture exploded")

        for initial in (False, True):
            with self.subTest(initial=initial):
                editor.editor_set_game_view(initial)
                with self.assertRaises(RuntimeError):
                    visual.compare_at(NAME, baselines_dir=self.baselines, visual_dir=self.visual,
                                      capture=lambda payload: visual.capture_in_game_view(payload, call=failing))
                self.assertEqual(editor.editor_get_game_view(), initial)
                self.assertEqual(os.listdir(self.visual), [])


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
    def test_saving_writes_the_reference_its_sidecar_and_a_run_with_a_valid_manifest(self):
        seen = []
        result = json.loads(visual.save_baseline_at(
            NAME, baselines_dir=self.baselines, visual_dir=self.visual,
            capture=lambda payload: seen.append(payload) or capture_value(engine_capture_bytes())))
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0]["annotations"], {"gridSpacing": 0, "maxLabelDistance": 0})
        self.assertEqual(sorted(os.listdir(self.baselines)), [NAME + ".json", NAME + ".png"])
        saved = png.decode_png(read_bytes(os.path.join(self.baselines, NAME + ".png")))
        self.assertEqual(saved, png.decode_png(engine_capture_bytes()))
        side = sidecar.loads_sidecar(read_bytes(os.path.join(self.baselines, NAME + ".json")))
        self.assertEqual(side["label"], NAME)
        self.assertEqual(side["location"], [100.0, -250.5, 180.0])
        self.assertEqual(side["resolution"], [saved.width, saved.height])
        self.assertEqual(side["provenance"][0]["native_transform"], seen[0]["captureTransform"])
        self.assertEqual((result["schema"], result["name"], result["resolution"]),
                         (verdict.BASELINE_SCHEMA, NAME, [saved.width, saved.height]))
        run_dir = self.only_run()
        self.assertEqual(os.path.basename(run_dir), result["run_id"])
        self.assertEqual(os.listdir(run_dir), ["manifest.json"])
        data = manifest.loads_manifest(read_bytes(os.path.join(run_dir, "manifest.json")))
        self.assertEqual((data["command"]["tool"], data["result"]["status"]), ("save_baseline", "saved"))
        self.assertEqual(data["command"]["arguments"], {"name": NAME, "overwrite": False})
        self.assertEqual({item["role"]: item["name"] for item in data["files"]},
                         {"baseline": NAME + ".png", "baseline_sidecar": NAME + ".json"})
        for item in data["files"]:
            self.assertEqual(sha256_of(os.path.join(self.baselines, item["name"])), item["sha256"], item["role"])

    def test_a_failing_record_run_propagates_and_the_saved_reference_stays(self):
        with contextlib.ExitStack() as stack:
            for owner in (_evidence, visual):
                if hasattr(owner, "record_run"):
                    stack.enter_context(mock.patch.object(owner, "record_run", side_effect=OSError("record_run boom")))
            with self.assertRaisesRegex(OSError, "record_run boom"):
                visual.save_baseline_at(NAME, baselines_dir=self.baselines, visual_dir=self.visual,
                                        capture=lambda payload: capture_value(engine_capture_bytes()))
        self.assertEqual(sorted(os.listdir(self.baselines)), [NAME + ".json", NAME + ".png"])
        png.decode_png(read_bytes(os.path.join(self.baselines, NAME + ".png")))
        sidecar.loads_sidecar(read_bytes(os.path.join(self.baselines, NAME + ".json")))

    def test_a_capture_that_raises_saves_nothing_and_leaves_no_run_folder(self):
        def failing(payload):
            raise RuntimeError("capture exploded")

        with self.assertRaises(RuntimeError):
            visual.save_baseline_at(NAME, baselines_dir=self.baselines, visual_dir=self.visual, capture=failing)
        self.assertEqual((os.listdir(self.baselines), os.listdir(self.visual)), ([], []))

    def test_a_capture_without_the_camera_pose_saves_nothing_and_leaves_no_run_folder(self):
        value = capture_value(engine_capture_bytes())
        del value["cameraLocation"]
        with self.assertRaises(Exception) as caught:
            visual.save_baseline_at(NAME, baselines_dir=self.baselines, visual_dir=self.visual,
                                    capture=lambda payload: value)
        self.assertNotIsInstance(caught.exception, TypeError, "the keyword arguments must be accepted")
        self.assertEqual((os.listdir(self.baselines), os.listdir(self.visual)), ([], []))

    def test_an_unusable_capture_saves_nothing_and_leaves_no_run_folder(self):
        with self.assertRaises(Exception) as caught:
            visual.save_baseline_at(NAME, baselines_dir=self.baselines, visual_dir=self.visual,
                                    capture=lambda payload: {})
        self.assertNotIsInstance(caught.exception, TypeError, "the keyword arguments must be accepted")
        self.assertEqual((os.listdir(self.baselines), os.listdir(self.visual)), ([], []))


class RegistrationTests(unittest.TestCase):
    def test_the_visual_toolset_is_registered_under_the_checked_name(self):
        self.assertTrue(unreal.ToolsetRegistry.is_toolset_registered(REGISTERED))
        self.assertFalse(unreal.ToolsetRegistry.is_toolset_registered(REGISTERED + "X"))


if __name__ == "__main__":
    unittest.main()
