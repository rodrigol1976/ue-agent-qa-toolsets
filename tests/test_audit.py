"""L1 acceptance: pure core of the scene audit.

Fixed contract, `ue_agent_qa.core.audit`, over the scene snapshot v1 (`tests/fixtures/snapshots/`; the object paths
there are plausible ones built from the demo script, not read from an editor):
  - `SNAPSHOT_SCHEMA` is "ue-agent-qa.scene-snapshot", `SCHEMA` is "ue-agent-qa.scene-audit", `SCHEMA_VERSION` is 1,
    `RULES` is the tuple actor_count, material_count, material_without_texture, actor_outside_folder,
    implausible_scale, `SCALE_MIN` is 0.01, `SCALE_MAX` is 100.0 and `IGNORED_CLASSES` is
    frozenset({"WorldSettings", "Brush"}), matched by the exact class name: a subclass, such as a volume, is audited.
  - `validate_snapshot(snapshot)` gives None or raises ValueError whose message names the invalid field: schema and
    version (the integer 1: `True` and `1.0` are refused), types, a scale that is not three finite numbers (a boolean
    is not a number) and a material cited by an actor that is missing from `materials`. `audit` validates first and
    never gives a partial document.
  - The counts and the five rules look only at audited actors (class not ignored) and at their materials: a material
    used only by an ignored actor is neither counted nor flagged.
  - `audit(snapshot, rules="")` gives the document of `findings.json`, keys in this order: schema, schema_version,
    level, rules (the rules that ran, in the order of RULES), counts (actors, materials; always there) and findings.
    A finding has rule, severity, object_path, message and details, in that order, and the findings are ordered by
    rule and then by object path as text, not by the order of RULES.
  - Info findings, with the level as object path: `actor_count` ("%d actors in the level", `details.by_class`) and
    `material_count` ("%d materials used in the level", `details.materials`, sorted, each once); the classes of
    `details.by_class` come in text order, whatever the order of the actors. Warnings:
    `actor_outside_folder` (actor path; "actor is not in a folder"; folder "" or "None"; `details.label`),
    `implausible_scale` (one per actor; an axis is plausible when 0.01 <= abs(value) <= 100; "scale is outside 0.01
    to 100 on axis x, z"; details `label` then `axes`) and `material_without_texture` (material path; "material
    uses no texture"; no textures; `details.used_by`, the sorted actor paths).
  - `parse_rules(text="")` gives a tuple in the order of RULES: "" is all, spaces are trimmed, a repeat is dropped; a
    name outside RULES, the empty one included (a comma left over, a text of spaces only), raises ValueError that
    cites the five valid names; `audit` runs only those rules. A `rules` that is not text (None, 0, a list, a
    boolean) raises TypeError in both, even when it looks empty.
  - `dumps_findings(document)` is indent 2, ASCII, one final newline; the same level gives the same bytes.
  - `material_textures(material, used, no_rhi, dependencies, assets)`: `material` is an object path and its package
    is the text before the first dot. With `no_rhi` false, or `used` not empty, the answer is `used` sorted and
    without repeats, and `dependencies` and `assets` are never called. With `no_rhi` true and `used` empty, it is the
    sorted, repeat-free `<package>.<asset>` of the textures that the material package and each package of its chain
    of parent materials depend on; each package is read once, a `/Script/` package never, and a dependency that is
    neither a texture nor a material (a material function) is not followed. A material that `assets` does not give
    as a material in its own package has no registry data, and the answer is `used`.
  - `counts_by_rule(document)` gives `{rule: number of findings}` with the keys of `document["rules"]` in its order,
    zero included.
Each test imports the module itself, so each fails on its own while the module does not exist.

Deliberately not fixed (the contract is silent): the words of a refusal beyond the field or the five names; a
material that no actor cites; a material used by an ignored and an audited actor, whether `used_by` lists the first;
the order of paths that differ only in letter case; an integer too large for a float in a scale; whether the input
snapshot is left as it was; `rules` as a list or a tuple in the document; the order in which `material_textures`
reads the packages; its answer for an object path without a dot.
Positives and near-miss negatives in similar number.
"""
import importlib
import json
import math
import os
import unittest

SNAPSHOTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "snapshots")
MISSING = object()  # a key taken out of a snapshot
LEVEL = "/Game/Fixtures/Maps/Mixed"
KEYS = ["rule", "severity", "object_path", "message", "details"]


def api():
    """The module under test, imported inside each test so that each test fails on its own."""
    return importlib.import_module("ue_agent_qa.core.audit")


def read(name):
    with open(os.path.join(SNAPSHOTS, name), encoding="utf-8", newline="") as handle:
        return handle.read()


def load(name):
    return json.loads(read(name))


def at(name, level=LEVEL):
    return "%s.%s:PersistentLevel.%s" % (level, level.rsplit("/", 1)[1], name)


def mpath(name):
    return "/Game/Fixtures/Materials/%s.%s" % (name, name)


def mat(name, *textures):
    return {"path": mpath(name), "textures": list(textures)}


def actor(name, cls="StaticMeshActor", folder="QA", scale=(1.0, 1.0, 1.0), materials=()):
    return {"path": at(name), "class": cls, "label": "L_" + name, "folder": folder, "scale": list(scale),
            "materials": [mpath(item) for item in materials]}


def snap(actors=(), materials=()):
    return {"schema": "ue-agent-qa.scene-snapshot", "schema_version": 1, "level": LEVEL, "actors": list(actors),
            "materials": list(materials)}


def broken(*path, value):
    """A valid snapshot with the value at `path` replaced; MISSING takes the key out."""
    snapshot = snap([actor("A", materials=["Flat"])], [mat("Flat")])
    node = snapshot
    for key in path[:-1]:
        node = node[key]
    if value is MISSING:
        del node[path[-1]]
    else:
        node[path[-1]] = value
    return snapshot


def audit(snapshot, rules=""):
    return api().audit(snapshot, rules)


def only(doc, rule):
    """The findings of one rule, in document order."""
    return [item for item in doc["findings"] if item["rule"] == rule]


def paths(findings):
    return [item["object_path"] for item in findings]


INVALID = [  # path of the field, bad value; the message must name the last key of the path
    (("schema",), "ue-agent-qa.scene-audit"), (("schema",), None), (("schema",), MISSING),
    (("schema_version",), 2), (("schema_version",), 0), (("schema_version",), "1"), (("schema_version",), MISSING),
    (("schema_version",), True), (("schema_version",), 1.0),
    (("level",), 7), (("level",), MISSING), (("actors",), None), (("actors",), ["x"]), (("actors",), MISSING),
    (("materials",), None), (("materials",), ["x"]), (("materials",), MISSING), (("materials", 0, "path"), None),
    (("materials", 0, "textures"), "T"), (("materials", 0, "textures"), MISSING), (("actors", 0, "path"), 5),
    (("actors", 0, "path"), MISSING), (("actors", 0, "class"), None), (("actors", 0, "label"), 3),
    (("actors", 0, "folder"), None), (("actors", 0, "scale"), MISSING), (("actors", 0, "materials"), None),
    (("actors", 0, "materials"), ["/Game/Fixtures/Materials/Absent.Absent"])]
GOOD_SCALES = [[1, 1, 1], [1.0, 2.5, -3.0], [0, 0.0, 0], [1e9, -1e9, 1e-9], [100, 100.0, 0.01], [0.5, 0.5, 0.5]]
BAD_SCALES = [[1.0, 1.0], [1.0] * 4, [], "1,1,1", None, [1, 1, math.nan], [1, math.inf, 1], [-math.inf, 1, 1],
              [True, 1, 1], [1, 1, False], ["1", 1, 1], [None, 1, 1]]
FOLDERS = [("", True), ("None", True), ("QA", False), ("QA/None", False), ("None/QA", False), ("QA/Scene", False)]
PLAIN = ("actor_count", "material_count", "actor_outside_folder")  # the rules that read neither scale nor textures


class SnapshotV1Test(unittest.TestCase):
    """Validation comes first: a ValueError that names the field, and never a partial document."""

    def refused(self, snapshot, field):
        with self.assertRaises(ValueError) as caught:
            api().validate_snapshot(snapshot)
        self.assertIn(field, str(caught.exception))
        with self.assertRaises(ValueError):
            audit(snapshot)

    def test_schema_constants_are_the_literals_of_the_contract(self):
        mod = api()
        self.assertEqual((mod.SNAPSHOT_SCHEMA, mod.SCHEMA, mod.SCHEMA_VERSION),
                         ("ue-agent-qa.scene-snapshot", "ue-agent-qa.scene-audit", 1))
        self.assertEqual(mod.IGNORED_CLASSES, frozenset({"WorldSettings", "Brush"}))
        self.assertIsInstance(mod.IGNORED_CLASSES, frozenset)

    def test_valid_snapshots_validate_to_none(self):
        mod = api()
        valid = [load("mixed_scene.json"), snap(), broken("level", value="/Game/Other")]
        valid += [broken("actors", 0, "scale", value=scale) for scale in GOOD_SCALES]
        for number, snapshot in enumerate(valid):
            with self.subTest(case=number):
                self.assertIsNone(mod.validate_snapshot(snapshot))

    def test_a_snapshot_that_breaks_the_format_is_refused_naming_the_field(self):
        api()
        for path, value in INVALID:
            with self.subTest(path=path, value=value):
                self.refused(broken(*path, value=value), str(path[-1]))

    def test_a_scale_that_is_not_three_finite_numbers_is_refused(self):
        api()
        for scale in BAD_SCALES:
            with self.subTest(scale=scale):
                self.refused(broken("actors", 0, "scale", value=scale), "scale")

    def test_a_snapshot_that_is_not_an_object_is_refused(self):
        mod = api()
        for value in ([], None, "snapshot", 7):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    mod.validate_snapshot(value)
                with self.assertRaises(ValueError):
                    audit(value)


class FindingFormatTest(unittest.TestCase):
    """The document and its findings: keys in table order, findings by rule and then object path."""

    def test_document_keys_counts_and_finding_keys_are_in_order(self):
        doc = audit(load("mixed_scene.json"))
        self.assertEqual(list(doc), ["schema", "schema_version", "level", "rules", "counts", "findings"])
        self.assertEqual((doc["schema"], doc["schema_version"], doc["level"]), ("ue-agent-qa.scene-audit", 1, LEVEL))
        self.assertEqual((doc["counts"], list(doc["counts"])), ({"actors": 5, "materials": 2}, ["actors", "materials"]))
        self.assertEqual([list(item) for item in doc["findings"]], [KEYS] * len(doc["findings"]))

    def test_findings_are_ordered_by_rule_and_then_path_not_by_the_order_of_rules(self):
        found = [(item["rule"], item["object_path"]) for item in audit(load("mixed_scene.json"))["findings"]
                 if item["rule"] in PLAIN]
        self.assertEqual(found, [("actor_count", LEVEL), ("actor_outside_folder", at("BlockingVolume_0")),
                                 ("actor_outside_folder", at("StaticMeshActor_2")), ("material_count", LEVEL)])

    def test_paths_are_compared_as_text_whatever_the_order_of_the_snapshot(self):
        doc = audit(snap([actor(name, folder="") for name in ("A2", "A10", "A1")]))
        self.assertEqual(paths(only(doc, "actor_outside_folder")), [at("A1"), at("A10"), at("A2")])

    def test_severity_is_info_for_the_two_counts_and_warning_for_the_folder(self):
        pairs = {(item["rule"], item["severity"]) for item in audit(load("mixed_scene.json"))["findings"]}
        self.assertLessEqual({("actor_count", "info"), ("material_count", "info"), ("actor_outside_folder", "warning")},
                             pairs)


class CountRulesTest(unittest.TestCase):
    def test_actor_count_is_one_finding_with_the_level_and_the_count_by_class(self):
        self.assertEqual(only(audit(load("mixed_scene.json")), "actor_count"), [{
            "rule": "actor_count", "severity": "info", "object_path": LEVEL, "message": "5 actors in the level",
            "details": {"by_class": {"BlockingVolume": 1, "DirectionalLight": 1, "StaticMeshActor": 3}}}])

    def test_material_count_counts_each_material_once_and_lists_the_sorted_paths(self):
        doc = audit(snap([actor("A", materials=["Zinc", "Brass"]), actor("B", materials=["Brass"])],
                         [mat("Zinc", "T"), mat("Brass", "T")]))
        self.assertEqual(only(doc, "material_count"), [{
            "rule": "material_count", "severity": "info", "object_path": LEVEL,
            "message": "2 materials used in the level", "details": {"materials": [mpath("Brass"), mpath("Zinc")]}}])
        self.assertEqual(doc["counts"], {"actors": 2, "materials": 2})

    def test_an_empty_level_still_gives_both_counts(self):
        doc = audit(snap())
        self.assertEqual(doc["counts"], {"actors": 0, "materials": 0})
        self.assertEqual([(item["rule"], item["message"], item["details"]) for item in doc["findings"]], [
            ("actor_count", "0 actors in the level", {"by_class": {}}),
            ("material_count", "0 materials used in the level", {"materials": []})])


class OutsideFolderTest(unittest.TestCase):
    def test_only_the_empty_folder_and_none_are_outside_a_folder(self):
        api()
        for folder, outside in FOLDERS:
            with self.subTest(folder=folder):
                found = only(audit(snap([actor("A", folder=folder)])), "actor_outside_folder")
                self.assertEqual(found, [{
                    "rule": "actor_outside_folder", "severity": "warning", "object_path": at("A"),
                    "message": "actor is not in a folder", "details": {"label": "L_A"}}] if outside else [])


class IgnoredClassesTest(unittest.TestCase):
    """The class is matched by its exact name, in the counts and in the rules."""

    def test_world_settings_and_brush_leave_no_trace_in_the_document(self):
        text = json.dumps(audit(load("mixed_scene.json")))
        for name in ("WorldSettings", "Brush"):  # class, label, path and material of the ignored actors
            self.assertNotIn(name, text)

    def test_a_subclass_or_a_longer_name_is_audited_like_any_actor(self):
        names = ["BlockingVolume", "BrushShape", "WorldSettingsProxy"]
        actors = [actor("A%d" % number, cls=cls, folder="") for number, cls in enumerate(names)]
        actors += [actor("W", cls="WorldSettings", folder=""), actor("B", cls="Brush", folder="")]
        doc = audit(snap(actors))
        self.assertEqual(doc["counts"]["actors"], 3)
        self.assertEqual(only(doc, "actor_count")[0]["details"]["by_class"], dict.fromkeys(names, 1))
        self.assertEqual(paths(only(doc, "actor_outside_folder")), [at("A0"), at("A1"), at("A2")])


FIVE = ("actor_count", "material_count", "material_without_texture", "actor_outside_folder", "implausible_scale")
DEMO = "/Game/UEAgentQADemo/Maps/QADemo"
EDGES = [(0.01, True), (100.0, True), (100, True), (-1.0, True), (-0.01, True), (-100.0, True), (0.0099, False),
         (100.01, False), (0, False), (0.0, False), (-0.0099, False), (-100.01, False)]
RULE_CASES = [
    ("", FIVE), ("actor_count", ("actor_count",)), ("material_count,actor_count", ("actor_count", "material_count")),
    ("material_without_texture,actor_outside_folder", ("material_without_texture", "actor_outside_folder")),
    ("  implausible_scale ,  actor_count ", ("actor_count", "implausible_scale")),
    ("actor_count,actor_count, actor_count", ("actor_count",)), (",".join(reversed(FIVE)), FIVE)]
UNKNOWN = ["bogus", "actor", "actor_counts", "Actor_Count", "actor-count", "actor_count material_count",
           "actor_count;material_count", "actor_count,bogus", "bogus,actor_count"]


class MaterialWithoutTextureTest(unittest.TestCase):
    def test_a_material_with_no_texture_is_flagged_with_the_sorted_actors_that_use_it(self):
        doc = audit(snap([actor("B", materials=["Bare", "Wood"]), actor("A", materials=["Bare", "Zinc"]),
                          actor("C", materials=["Steel"])],
                         [mat("Zinc"), mat("Bare"), mat("Wood", "T1"), mat("Steel", "T1", "T2")]))
        self.assertEqual(only(doc, "material_without_texture"), [
            {"rule": "material_without_texture", "severity": "warning", "object_path": mpath("Bare"),
             "message": "material uses no texture", "details": {"used_by": [at("A"), at("B")]}},
            {"rule": "material_without_texture", "severity": "warning", "object_path": mpath("Zinc"),
             "message": "material uses no texture", "details": {"used_by": [at("A")]}}])
        self.assertEqual(doc["counts"]["materials"], 4)

    def test_ignored_classes_are_skipped_by_the_scale_and_the_texture_rules(self):
        doc = audit(snap([actor("W", cls="WorldSettings", scale=(0, 1, 1)),
                          actor("B", cls="Brush", scale=(0, 1, 1), materials=["Bare"]),
                          actor("V", cls="BlockingVolume", scale=(0, 1, 1))], [mat("Bare")]))
        self.assertEqual(paths(only(doc, "implausible_scale")), [at("V")])
        self.assertEqual(only(doc, "material_without_texture"), [])


class ImplausibleScaleTest(unittest.TestCase):
    def test_the_edges_of_the_range_on_each_axis(self):
        api()
        for value, plausible in EDGES:
            for index, axis in enumerate("xyz"):
                with self.subTest(value=value, axis=axis):
                    scale = [1.0, 1.0, 1.0]
                    scale[index] = value
                    found = only(audit(snap([actor("A", scale=scale)])), "implausible_scale")
                    self.assertEqual(found, [] if plausible else [{
                        "rule": "implausible_scale", "severity": "warning", "object_path": at("A"),
                        "message": "scale is outside 0.01 to 100 on axis " + axis,
                        "details": {"label": "L_A", "axes": [axis]}}])

    def test_one_finding_per_actor_with_every_axis_outside_the_range(self):
        doc = audit(snap([actor("A", scale=(0, 1, 150)), actor("B", scale=(500, 0.001, -300)), actor("C")]))
        self.assertEqual([(item["object_path"], item["message"], item["details"]["axes"])
                          for item in only(doc, "implausible_scale")], [
            (at("A"), "scale is outside 0.01 to 100 on axis x, z", ["x", "z"]),
            (at("B"), "scale is outside 0.01 to 100 on axis x, y, z", ["x", "y", "z"])])


class RulesFilterTest(unittest.TestCase):
    def test_rules_and_scale_limits_are_the_literals_of_the_contract(self):
        mod = api()
        self.assertEqual((mod.RULES, mod.SCALE_MIN, mod.SCALE_MAX), (FIVE, 0.01, 100.0))

    def test_by_default_all_five_rules_run_with_the_severities_of_the_contract(self):
        doc = audit(load("mixed_scene.json"))
        pairs = {(item["rule"], item["severity"]) for item in doc["findings"]}
        self.assertEqual(list(doc["rules"]), list(FIVE))
        self.assertEqual(pairs, {("actor_count", "info"), ("material_count", "info"),
                                 ("material_without_texture", "warning"), ("actor_outside_folder", "warning"),
                                 ("implausible_scale", "warning")})

    def test_parse_rules_gives_the_tuple_in_the_order_of_rules(self):
        mod = api()
        self.assertEqual(mod.parse_rules(), FIVE)
        for text, expected in RULE_CASES:
            with self.subTest(rules=text):
                self.assertEqual(mod.parse_rules(text), expected)

    def test_an_unknown_name_is_refused_with_the_five_valid_names(self):
        mod = api()
        for text in UNKNOWN:
            with self.subTest(rules=text):
                with self.assertRaises(ValueError) as caught:
                    mod.parse_rules(text)
                self.assertTrue(all(name in str(caught.exception) for name in FIVE), str(caught.exception))
                with self.assertRaises(ValueError):
                    audit(snap([actor("A")]), text)

    def test_audit_with_a_filter_gives_only_those_rules_and_still_the_counts(self):
        doc = audit(load("mixed_scene.json"), "implausible_scale, material_count")
        self.assertEqual(list(doc["rules"]), ["material_count", "implausible_scale"])
        self.assertEqual([(item["rule"], item["object_path"]) for item in doc["findings"]], [
            ("implausible_scale", at("StaticMeshActor_1")), ("implausible_scale", at("StaticMeshActor_2")),
            ("material_count", LEVEL)])
        self.assertEqual(doc["counts"], {"actors": 5, "materials": 2})

    def test_each_rule_runs_alone(self):
        api()
        for rule, size in zip(FIVE, (1, 1, 1, 2, 2)):
            with self.subTest(rule=rule):
                doc = audit(load("mixed_scene.json"), rule)
                self.assertEqual(list(doc["rules"]), [rule])
                self.assertEqual([item["rule"] for item in doc["findings"]], [rule] * size)

    def test_a_filtered_rule_with_nothing_to_report_gives_no_finding(self):
        doc = audit(snap([actor("A")]), "actor_outside_folder")
        self.assertEqual((list(doc["rules"]), doc["findings"]), (["actor_outside_folder"], []))


class QADemoTest(unittest.TestCase):
    def test_the_demo_level_gives_exactly_the_five_expected_findings(self):
        mod, demo = api(), load("qademo.json")
        self.assertIsNone(mod.validate_snapshot(demo))
        doc = audit(demo)
        self.assertEqual(doc["counts"], {"actors": 6, "materials": 2})
        self.assertEqual([(item["rule"], item["object_path"]) for item in doc["findings"]], [
            ("actor_count", DEMO), ("actor_outside_folder", at("StaticMeshActor_3", DEMO)),
            ("implausible_scale", at("StaticMeshActor_4", DEMO)), ("material_count", DEMO),
            ("material_without_texture", "/Game/UEAgentQADemo/Materials/M_QA_Flat.M_QA_Flat")])

    def test_the_demo_findings_file_is_the_expected_text_byte_for_byte(self):
        mod = api()
        self.assertEqual(mod.dumps_findings(audit(load("qademo.json"))), read("qademo.findings.json"))


class DeterminismTest(unittest.TestCase):
    def test_two_runs_over_the_same_level_give_the_same_bytes(self):
        mod = api()
        for name in ("qademo.json", "mixed_scene.json"):
            with self.subTest(snapshot=name):
                shared = load(name)
                twice = [mod.dumps_findings(audit(shared)) for _ in range(2)]
                self.assertEqual(twice[0], twice[1])
                self.assertEqual(twice[0], mod.dumps_findings(audit(load(name))))

    def test_the_text_is_indented_by_two_ascii_with_one_final_newline(self):
        mod = api()
        text = mod.dumps_findings(audit(snap([actor("Caf\u00e9", folder="")])))
        back = json.loads(text)
        self.assertTrue(text.isascii())
        self.assertIn("L_Caf\\u00e9", text)
        self.assertTrue(text.endswith("}\n") and not text.endswith("\n\n"))
        self.assertEqual(text.splitlines()[:3],
                         ["{", '  "schema": "ue-agent-qa.scene-audit",', '  "schema_version": 1,'])
        self.assertEqual(list(back), ["schema", "schema_version", "level", "rules", "counts", "findings"])
        self.assertEqual(only(back, "actor_outside_folder")[0]["details"]["label"], "L_Caf\u00e9")


NOT_TEXT = [None, 0, [], ["actor_count"], True]


class RulesTextTest(unittest.TestCase):
    def test_rules_that_are_not_text_are_refused(self):
        calls = {"parse_rules": api().parse_rules, "audit": lambda value: audit(snap([actor("A")]), value)}
        for name, call in calls.items():
            for value in NOT_TEXT:
                with self.subTest(call=name, rules=value):
                    with self.assertRaises(TypeError):
                        call(value)

    def test_the_empty_text_is_still_all_five_rules(self):
        mod = api()
        self.assertEqual((mod.parse_rules(""), mod.parse_rules()), (FIVE, FIVE))
        self.assertEqual(audit(snap([actor("A")]), "")["rules"], list(FIVE))


class ByClassOrderTest(unittest.TestCase):
    def test_by_class_comes_in_text_order(self):
        mod = api()
        classes = ["StaticMeshActor", "DirectionalLight", "BlockingVolume", "StaticMeshActor"]
        doc = audit(snap([actor("A%d" % number, cls=cls) for number, cls in enumerate(classes)]))
        expected = ["BlockingVolume", "DirectionalLight", "StaticMeshActor"]
        self.assertEqual(list(only(doc, "actor_count")[0]["details"]["by_class"]), expected)
        written = json.loads(mod.dumps_findings(doc))
        self.assertEqual(list(only(written, "actor_count")[0]["details"]["by_class"]), expected)
        self.assertEqual(only(written, "actor_count")[0]["details"]["by_class"], {
            "BlockingVolume": 1, "DirectionalLight": 1, "StaticMeshActor": 2})


def function(name):
    """A function of the core, looked up inside each test so that a missing one fails only that test."""
    found = getattr(api(), name, None)
    if found is None:
        raise AssertionError("ue_agent_qa.core.audit.%s is not written yet" % name)
    return found


WALL = "/Game/M/MI_Wall"
GRAPH = {  # package: (type of its one asset, None for a package the registry does not know; packages it depends on)
    WALL: ("material", ["/Script/Engine", "/Game/M/M_Wall", "/Game/M/M_Side", "/Game/Fn/MF_Blend", "/Game/T/T_Inst",
                        "/Game/T/T_Shared"]),
    "/Game/M/M_Wall": ("material", ["/Script/CoreUObject", "/Game/M/M_Base", "/Game/T/T_Wall", "/Game/T/T_Shared"]),
    "/Game/M/M_Side": ("material", ["/Game/M/M_Base"]),
    "/Game/M/M_Base": ("material", ["/Game/T/T_Base"]),
    "/Game/Fn/MF_Blend": ("other", ["/Game/T/T_Fn"]),
    **{"/Game/T/T_" + name: ("texture", []) for name in ("Inst", "Wall", "Base", "Shared", "Fn")}}


class Registry:
    """The asset registry as dicts; records each package asked of `dependencies` and of `assets`."""

    def __init__(self, graph):
        self.graph, self.deps_asked, self.assets_asked = graph, [], []

    def dependencies(self, package):
        self.deps_asked.append(package)
        return list(self.graph.get(package, (None, []))[1])

    def assets(self, package):
        self.assets_asked.append(package)
        kind = self.graph.get(package, (None, []))[0]
        return [("%s.%s" % (package, package.rsplit("/", 1)[1]), kind)] if kind else []

    def asked(self):
        return self.deps_asked + self.assets_asked


class MaterialTexturesTest(unittest.TestCase):
    def ask(self, graph, package, used, no_rhi):
        """The answer and the registry, to read what was asked of it."""
        registry = Registry(graph)
        material = "%s.%s" % (package, package.rsplit("/", 1)[1])
        return function("material_textures")(material, used, no_rhi, registry.dependencies, registry.assets), registry

    def test_with_a_window_and_no_getter_texture_the_answer_is_empty_and_the_registry_is_not_asked(self):
        found, registry = self.ask(GRAPH, WALL, [], False)
        self.assertEqual((found, registry.asked()), ([], []))

    def test_getter_textures_come_sorted_and_once_with_or_without_a_window_and_the_registry_is_not_asked(self):
        for no_rhi in (False, True):
            with self.subTest(no_rhi=no_rhi):
                found, registry = self.ask(GRAPH, WALL, ["/Game/T/Z.Z", "/Engine/A.A", "/Game/T/Z.Z"], no_rhi)
                self.assertEqual((found, registry.asked()), (["/Engine/A.A", "/Game/T/Z.Z"], []))

    def test_without_a_renderer_a_direct_material_gets_the_texture_its_package_depends_on(self):
        graph = {"/Game/X/M_A": ("material", ["/Game/T/T_A"]), "/Game/T/T_A": ("texture", [])}
        self.assertEqual(self.ask(graph, "/Game/X/M_A", [], True)[0], ["/Game/T/T_A.T_A"])

    def test_without_a_renderer_an_instance_gets_the_textures_of_its_chain_of_parents_sorted_once(self):
        self.assertEqual(self.ask(GRAPH, WALL, [], True)[0], ["/Game/T/T_Base.T_Base", "/Game/T/T_Inst.T_Inst",
                                                              "/Game/T/T_Shared.T_Shared", "/Game/T/T_Wall.T_Wall"])

    def test_a_package_reached_by_two_paths_is_read_once(self):
        registry = self.ask(GRAPH, WALL, [], True)[1]
        for asked in (registry.deps_asked, registry.assets_asked):
            self.assertEqual(sorted(asked), sorted(set(asked)))
        self.assertIn("/Game/M/M_Base", registry.deps_asked)  # parent of two materials
        self.assertIn("/Game/T/T_Shared", registry.assets_asked)  # texture of two materials

    def test_a_script_package_is_never_read(self):
        found, registry = self.ask(GRAPH, WALL, [], True)
        self.assertTrue(found)
        self.assertEqual([name for name in registry.asked() if name.startswith("/Script/")], [])

    def test_a_material_function_is_not_followed_so_its_texture_does_not_count(self):
        found, registry = self.ask(GRAPH, WALL, [], True)
        self.assertNotIn("/Game/T/T_Fn.T_Fn", found)
        self.assertNotIn("/Game/Fn/MF_Blend", registry.deps_asked)
        self.assertNotIn("/Game/T/T_Fn", registry.asked())

    def test_a_material_without_registry_data_gives_the_getter_list(self):
        for kind in (None, "other"):
            with self.subTest(own_asset=kind):
                graph = {"/Game/X/M_Dyn": (kind, ["/Game/T/T_A"]), "/Game/T/T_A": ("texture", [])}
                self.assertEqual(self.ask(graph, "/Game/X/M_Dyn", [], True)[0], [])


class CountsByRuleTest(unittest.TestCase):
    def counted(self, document):
        return list(function("counts_by_rule")(document).items())

    def test_an_empty_level_counts_one_for_each_info_rule_and_zero_for_the_rest(self):
        self.assertEqual(self.counted(audit(snap())), [("actor_count", 1), ("material_count", 1),
                                                       ("material_without_texture", 0), ("actor_outside_folder", 0),
                                                       ("implausible_scale", 0)])

    def test_a_filtered_rule_with_no_finding_counts_zero_and_is_the_only_key(self):
        document = audit(snap([actor("A")]), "actor_outside_folder")
        self.assertEqual(function("counts_by_rule")(document), {"actor_outside_folder": 0})

    def test_each_rule_counts_all_of_its_findings(self):
        self.assertEqual(self.counted(audit(load("mixed_scene.json"))), [
            ("actor_count", 1), ("material_count", 1), ("material_without_texture", 1), ("actor_outside_folder", 2),
            ("implausible_scale", 2)])

    def test_the_keys_follow_the_rules_of_the_document_and_not_the_order_of_the_findings(self):
        document = audit(load("mixed_scene.json"), "implausible_scale, material_count")
        self.assertEqual(self.counted(document), [("material_count", 1), ("implausible_scale", 2)])


if __name__ == "__main__":
    unittest.main()
