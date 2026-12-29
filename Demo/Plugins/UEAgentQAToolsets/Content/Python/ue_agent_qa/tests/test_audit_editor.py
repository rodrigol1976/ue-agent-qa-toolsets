"""L2 acceptance: the scene audit tool with the real editor and the QADemo level open.

Runs ONLY in the editor (group `UEAgentQA.Editor`): it imports `unreal`. The local `compileall` check compiles
this file without importing it. The tool module is imported inside each test, so a missing module fails that
test and not the whole file. Only the evidence goes to a temporary folder (`_paths.saved_dir` points at it); the
level, the editor and the project folders are the real ones, because the audit must read them and leave them as
they were. The open level must be the untouched QADemo, as the editor opens it at startup.

Contract (`toolsets/audit.py`, class `SceneAuditTools`):
  - `audit_current_level(rules="")` is READ in `TOOL_ACCESS`, its first docstring line ends with `[access: READ]`
    and the class is registered under its module path;
  - the answer is JSON with the keys `summary`, `level`, `run_id`, `evidence_dir`, `counts_by_rule`, `dirty_before`
    and `dirty_after`, in that order; `evidence_dir` is the run folder `<Saved>/UEAgentQA/audits/<run_id>`
    relative to the project folder, with `/` (here `<Saved>` is a temporary folder, so it may start with `..`);
  - the run folder holds `snapshot.json` and `findings.json`; nothing else is written anywhere: the dirty packages
    are the same before and after, in the answer and as the editor reports them, and no file of the project changes;
  - `snapshot.json` passes `validate_snapshot` of the core, has actors and materials by path with no path twice,
    and sorted, repeat-free inner lists; `findings.json` is `dumps_findings(audit(snapshot, rules))` of the core;
  - QADemo gives exactly five findings (two counts, `QA_Unfoldered` outside a folder, `QA_Giant` out of scale and
    `M_QA_Flat` without a texture), and the same level gives the same bytes in both files on every call;
  - `rules` names rules separated by commas, spaces trimmed; a name outside the five is a ValueError that lists
    them and a value that is not text is a TypeError, both before any folder is made;
  - `level` is the package of the map, in the answer and in both files; `counts_by_rule` is `{rule: number of
    findings}` for the rules that ran, in the order of the five, zero included; `snapshot.json` lists the textures
    of each material, with or without a renderer: none for `M_QA_Flat` and the engine default diffuse texture for
    `M_QA_Textured`.
The paths are matched as the editor gives them: the level by its package `/Game/UEAgentQADemo/Maps/QADemo`, an
actor by its label (through `snapshot.json`) and a material by the suffix `M_QA_Flat.M_QA_Flat`.
Deliberately not fixed: the words of `summary`, the form of the names in `dirty_before` and `dirty_after`, the key
order of `snapshot.json`, the words of the errors beyond the type and the five names.
"""
import importlib
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import toolset_registry
import unreal

from ue_agent_qa.core import access, audit as core, ids
from ue_agent_qa.toolsets import _paths

MODULE = "ue_agent_qa.toolsets.audit"
CLASS = "SceneAuditTools"
REGISTERED = MODULE + "." + CLASS
NAME = CLASS + ".audit_current_level"
KEYS = ["summary", "level", "run_id", "evidence_dir", "counts_by_rule", "dirty_before", "dirty_after"]
FILES = {"snapshot.json", "findings.json"}
LABELS = {"QA_Floor", "QA_Cube_A", "QA_Sphere_B", "QA_Unfoldered", "QA_Giant", "QA_Sun"}
EXPECTED = [("actor_count", "level"), ("actor_outside_folder", "QA_Unfoldered"), ("implausible_scale", "QA_Giant"),
            ("material_count", "level"), ("material_without_texture", "M_QA_Flat")]
FIVE = ("actor_count", "material_count", "material_without_texture", "actor_outside_folder", "implausible_scale")
NOT_NAMES = ["bogus", "actor_count,bogus", "Actor_Count", "actor_count,", "  "]
NOT_TEXT = [None, 0, [], ["actor_count"], True]


def subject(finding):
    """What a finding is about: `level`, the label of an actor or the name of a material."""
    if finding["rule"] in ("actor_count", "material_count"):
        return "level"
    if finding["rule"] == "material_without_texture":
        return finding["object_path"].rsplit("/", 1)[-1].split(".")[0]
    return finding["details"]["label"]


class Case(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="scene-audit-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.audits = os.path.join(self.root, "UEAgentQA", "audits")
        self.real = [os.path.join(_paths.project_dir(), name) for name in ("Content", "Config", "UEAgentQA", "Plugins")]
        self.real.append(os.path.join(_paths.saved_dir(), "UEAgentQA"))  # read before the patch below
        self.enterContext(mock.patch.object(_paths, "saved_dir", lambda: self.root))

    def tool(self):
        try:
            module = importlib.import_module(MODULE)
        except ImportError as exc:
            self.fail("toolsets/audit.py not written yet: %s" % exc)
        self.assertTrue(hasattr(module, CLASS), "class %s absent from %s" % (CLASS, MODULE))
        self.assertTrue(hasattr(getattr(module, CLASS), "audit_current_level"), "audit_current_level absent")
        return getattr(module, CLASS).audit_current_level

    def run_tool(self, *args):
        tool = self.tool()
        with toolset_registry.tool_raising_exceptions():
            answer = json.loads(tool(*args))
        return answer, os.path.join(self.audits, answer["run_id"])

    def refused(self, rules, kind):
        tool = self.tool()  # resolved outside `assertRaises`, so a missing module is not "a refusal"
        with toolset_registry.tool_raising_exceptions(), self.assertRaises(Exception) as caught:
            tool(rules)
        text = "%s: %s" % (type(caught.exception).__name__, caught.exception)  # the wrapper may hide the type
        self.assertIn(kind, text)
        return text

    def raw(self, folder, name):
        with open(os.path.join(folder, name), "rb") as handle:
            return handle.read()

    def load(self, folder, name):
        return json.loads(self.raw(folder, name).decode("utf-8"))

    def tree(self):
        return sorted(os.path.relpath(os.path.join(top, name), self.root)
                      for top, dirs, files in os.walk(self.root) for name in dirs + files)

    def dirty(self):
        utils = unreal.EditorLoadingAndSavingUtils
        packages = list(utils.get_dirty_map_packages()) + list(utils.get_dirty_content_packages())
        return sorted(package.get_name() for package in packages)

    def watched(self):
        """Every folder and file of the project that the audit must not touch, with size and modification time."""
        seen = {}
        for top in self.real:
            seen[top] = os.path.isdir(top)
            for base, dirs, names in os.walk(top):
                dirs[:] = [name for name in dirs if name != "__pycache__"]
                seen.update({os.path.join(base, name): None for name in dirs})
                for name in names:
                    stat = os.stat(os.path.join(base, name))
                    seen[os.path.join(base, name)] = (stat.st_size, stat.st_mtime_ns)
        return seen


class AuditToolTests(Case):
    def test_answer_keys_and_run_folder(self):
        answer, folder = self.run_tool()  # the default `rules` is all of them
        self.assertEqual(list(answer), KEYS)
        self.assertTrue(isinstance(answer["summary"], str) and answer["summary"])
        self.assertEqual(ids.validate_run_id(answer["run_id"]), answer["run_id"])
        evidence_dir = answer["evidence_dir"]
        self.assertFalse(os.path.isabs(evidence_dir))
        self.assertNotIn("\\", evidence_dir)
        self.assertEqual(os.path.normpath(os.path.join(_paths.project_dir(), evidence_dir)), os.path.normpath(folder))
        self.assertEqual(set(os.listdir(folder)), FILES)

    def test_tool_is_read_and_docstring_agrees(self):
        tool = self.tool()
        self.assertEqual(access.TOOL_ACCESS.get(NAME), access.READ)
        self.assertEqual(access.check_docstring(NAME, tool.__doc__), access.READ)

    def test_untouched_qademo_gives_five_findings(self):
        answer, folder = self.run_tool("")
        snapshot, found = self.load(folder, "snapshot.json"), self.load(folder, "findings.json")
        self.assertEqual(answer["level"], "/Game/UEAgentQADemo/Maps/QADemo")
        self.assertEqual((snapshot["level"], found["level"]), (answer["level"], answer["level"]))
        self.assertEqual({actor["label"] for actor in snapshot["actors"]}, LABELS)
        self.assertEqual([(item["rule"], subject(item)) for item in found["findings"]], EXPECTED)
        self.assertEqual((found["counts"], found["rules"]), ({"actors": 6, "materials": 2}, list(FIVE)))
        self.assertEqual(list(answer["counts_by_rule"].items()), [(name, 1) for name in FIVE])
        actors, folderless, giant, materials, flat = found["findings"]
        path = {actor["label"]: actor["path"] for actor in snapshot["actors"]}
        self.assertEqual((actors["object_path"], actors["message"], actors["details"]),
                         (answer["level"], "6 actors in the level",
                          {"by_class": {"DirectionalLight": 1, "StaticMeshActor": 5}}))
        self.assertEqual((materials["object_path"], materials["message"]),
                         (answer["level"], "2 materials used in the level"))
        self.assertEqual([item.rsplit("/", 1)[-1] for item in materials["details"]["materials"]],
                         ["M_QA_Flat.M_QA_Flat", "M_QA_Textured.M_QA_Textured"])
        self.assertEqual((folderless["object_path"], folderless["details"]),
                         (path["QA_Unfoldered"], {"label": "QA_Unfoldered"}))
        self.assertEqual((giant["object_path"], giant["message"], giant["details"]),
                         (path["QA_Giant"], "scale is outside 0.01 to 100 on axis x, y, z",
                          {"label": "QA_Giant", "axes": ["x", "y", "z"]}))
        self.assertTrue(flat["object_path"].endswith("M_QA_Flat.M_QA_Flat"))
        self.assertEqual(flat["details"], {"used_by": [path["QA_Cube_A"]]})

    def test_read_only_dirty_and_files_unchanged(self):
        self.tool()  # imported before the look, so a new `.pyc` is not taken for a change made by the audit
        dirty, watched = self.dirty(), self.watched()
        answer, folder = self.run_tool("")
        self.assertIsInstance(answer["dirty_before"], list)
        self.assertEqual(answer["dirty_before"], answer["dirty_after"])
        self.assertEqual(self.dirty(), dirty)
        self.assertEqual(self.watched(), watched)
        run = os.path.relpath(folder, self.root)
        self.assertEqual(self.tree(), sorted([os.path.join("UEAgentQA"), os.path.join("UEAgentQA", "audits"), run,
                                              os.path.join(run, "snapshot.json"), os.path.join(run, "findings.json")]))

    def test_snapshot_is_sorted_and_valid(self):
        answer, folder = self.run_tool("")
        snapshot = self.load(folder, "snapshot.json")
        self.assertIsNone(core.validate_snapshot(snapshot))
        for key, inner in (("actors", "materials"), ("materials", "textures")):
            paths = [item["path"] for item in snapshot[key]]
            self.assertEqual(paths, sorted(set(paths)), key)
            for item in snapshot[key]:
                self.assertEqual(item[inner], sorted(set(item[inner])), item["path"])
        self.assertEqual(self.raw(folder, "findings.json").decode("utf-8"), core.dumps_findings(core.audit(snapshot)))
        textures = {item["path"].rsplit("/", 1)[-1]: item["textures"] for item in snapshot["materials"]}
        self.assertEqual(textures, {
            "M_QA_Flat.M_QA_Flat": [],
            "M_QA_Textured.M_QA_Textured": ["/Engine/EngineMaterials/DefaultDiffuse.DefaultDiffuse"]})

    def test_two_calls_give_the_same_bytes(self):
        first, second = (self.run_tool("")[1] for _ in range(2))
        self.assertNotEqual(first, second)
        for name in sorted(FILES):
            with self.subTest(name):
                self.assertTrue(self.raw(first, name))
                self.assertEqual(self.raw(first, name), self.raw(second, name))


class RulesTests(Case):
    def test_filter_keeps_only_the_chosen_rules(self):
        answer, folder = self.run_tool("implausible_scale, actor_count")
        found = self.load(folder, "findings.json")
        self.assertEqual(found["rules"], ["actor_count", "implausible_scale"])
        self.assertEqual([(item["rule"], subject(item)) for item in found["findings"]],
                         [("actor_count", "level"), ("implausible_scale", "QA_Giant")])
        self.assertEqual(found["counts"], {"actors": 6, "materials": 2})
        self.assertEqual(list(answer["counts_by_rule"].items()), [("actor_count", 1), ("implausible_scale", 1)])
        self.assertEqual(self.raw(folder, "findings.json").decode("utf-8"),
                         core.dumps_findings(core.audit(self.load(folder, "snapshot.json"),
                                                        "implausible_scale, actor_count")))

    def test_unknown_name_is_refused_without_a_folder(self):
        self.run_tool("")
        before = self.tree()
        for rules in NOT_NAMES:
            with self.subTest(rules=rules):
                text = self.refused(rules, "ValueError")
                self.assertTrue(all(name in text for name in FIVE), text)
        self.assertEqual(self.tree(), before)

    def test_non_text_is_a_type_error_without_a_folder(self):
        self.run_tool("")
        before = self.tree()
        for rules in NOT_TEXT:
            with self.subTest(rules=rules):
                self.refused(rules, "TypeError")
        self.assertEqual(self.tree(), before)


class RegistrationTests(unittest.TestCase):
    def test_audit_toolset_is_registered(self):
        self.assertTrue(unreal.ToolsetRegistry.is_toolset_registered(REGISTERED))
        self.assertFalse(unreal.ToolsetRegistry.is_toolset_registered(REGISTERED + "X"))


if __name__ == "__main__":
    unittest.main()
