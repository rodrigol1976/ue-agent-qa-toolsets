"""L1 acceptance: evidence manifest v1 validation, build and serialisation (`core.manifest`).

A refusal is a `ManifestError`: `code` from `ERROR_CODES`, `field` the dotted path (`files.2.sha256`),
`None` for an unknown key and for a reader failure; the message is `"<code>"` or `"<code>: <field>"`
and never carries a value or an unknown key name. The `*_valid.json` fixtures are in the canonical
serialisation, so they pin `dumps_manifest` byte by byte. Near-miss negatives match the positives.
"""
import copy
import json
import os
import unittest

from ue_agent_qa.core import manifest as m

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "manifest")
SAVE, PASS, DELETE, ARGS = "save_baseline_valid.json", "compare_pass_valid.json", object(), "command.arguments."
ROLES = ("baseline", "baseline_sidecar", "capture", "capture_sidecar", "diff", "verdict")
A, B = "a" * 64, "b" * 64
EDGE = "a" + "b" * 122  # with ".json" the longest name the pattern takes (128), with ".png" 127 at most


def fixture_bytes(name):
    with open(os.path.join(FIXTURES, name), "rb") as handle:
        return handle.read()


def valid(name):
    return json.loads(fixture_bytes(name))


def mutated(base, path, value=DELETE):
    """Copy of `base` with the dotted `path` set to `value`, or removed (key or list item) by DELETE."""
    data = node = copy.deepcopy(base)
    *parents, last = path.split(".")
    for part in parents:
        node = node[int(part)] if isinstance(node, list) else node[part]
    key = int(last) if isinstance(node, list) else last
    if value is DELETE:
        del node[key]
    else:
        node[key] = value
    return data


def compare(status, reason="", drop=()):
    """The compare fixture with that result, minus the files of the `drop` roles."""
    data = mutated(mutated(valid(PASS), "result.status", status), "result.reason", reason)
    data["files"] = [f for f in data["files"] if f["role"] not in drop]
    return data


def extra(count):
    return [{"role": "capture", "location": "run", "name": "extra-%d.png" % i, "sha256": A, "bytes": 1}
            for i in range(count)]


def build(base, **override):
    args = dict(run_id=base["run_id"], created_at=base["created_at"], tool_version=base["tool"]["version"],
                tool_commit=base["tool"]["commit"], source_sha256=base["tool"]["source_sha256"],
                engine_version=base["engine"]["version"], host_os=base["host"]["os"], tool=base["command"]["tool"],
                arguments=base["command"]["arguments"], files=base["files"], status=base["result"]["status"],
                reason=base["result"]["reason"], determinism=base["determinism"])
    return m.build_manifest(**dict(args, **override))


class ManifestTest(unittest.TestCase):
    MISSING = ["command", "created_at", "determinism", "engine", "files", "host", "result", "run_id", "schema",
               "schema_version", "tool", "tool.name", "tool.version", "tool.commit", "tool.source_sha256",
               "engine.version", "host.os", "command.toolset", "command.tool", "command.arguments", ARGS + "name",
               ARGS + "max_changed_ratio", ARGS + "pixel_tolerance", "files.0.role", "files.0.location", "files.0.name",
               "files.0.sha256", "files.0.bytes", "result.status", "result.reason", "determinism.previous_run_id",
               "determinism.previous_result_sha256", "determinism.result_sha256", "determinism.equal"]
    ROWS = [
        ("schema", "ue-agent-qa.evidence-manifest-2", "bad_format"), ("schema", 7, "bad_type"),
        ("schema_version", True, "bad_type"), ("schema_version", 1.0, "bad_type"), ("schema_version", "1", "bad_type"),
        ("schema_version", 2, "out_of_range"), ("schema_version", 0, "out_of_range"),
        ("run_id", "20261207T101530Z-UP", "bad_format"), ("run_id", "20261207T101530Z\n", "bad_format"),
        ("run_id", 20261207, "bad_type"), ("created_at", "2026-12-07T10:15:30", "bad_format"),
        ("created_at", "2026-12-07 10:15:30Z", "bad_format"), ("created_at", "2026-12-07T10:15:30Z\n", "bad_format"),
        ("created_at", 1796638530, "bad_type"), ("tool", "x", "bad_type"), ("tool.name", "other_tool", "bad_format"),
        ("tool.version", "0.1", "bad_format"), ("tool.version", "v0.1.0", "bad_format"), ("tool.version", 10, "bad_type"),
        ("tool.version", "0.1.0" + "x" * 28, "out_of_range"), ("tool.commit", "A1" * 20, "bad_format"),
        ("tool.commit", "a" * 39, "bad_format"), ("tool.commit", "a" * 41, "bad_format"), ("tool.commit", 5, "bad_type"),
        ("tool.source_sha256", "A" * 64, "bad_format"), ("tool.source_sha256", "a" * 63, "bad_format"),
        ("tool.source_sha256", None, "bad_type"), ("engine", [], "bad_type"), ("host", None, "bad_type"),
        ("engine.version", "", "out_of_range"), ("engine.version", "x" * 129, "out_of_range"),
        ("engine.version", 5, "bad_type"), ("host.os", "", "out_of_range"), ("host.os", "x" * 65, "out_of_range"),
        ("engine.version", "5.8\n0", "bad_format"), ("engine.version", "5.8\x00", "bad_format"),
        ("host.os", "Dar\twin", "bad_format"), ("host.os", "Darwin\u200b", "bad_format"),
        ("tool.version", "0.1.0\n", "bad_format"), ("command", "x", "bad_type"),
        ("command.toolset", "other.Toolset", "bad_format"), ("command.tool", "delete_all", "bad_format"),
        ("command.arguments", [], "bad_type"), (ARGS + "name", "Bad Name", "bad_format"),
        (ARGS + "name", "a" * 65, "bad_format"), (ARGS + "name", 7, "bad_type"),
        (ARGS + "max_changed_ratio", True, "bad_type"), (ARGS + "max_changed_ratio", "0.1", "bad_type"),
        (ARGS + "max_changed_ratio", 1.5, "out_of_range"), (ARGS + "max_changed_ratio", -0.01, "out_of_range"),
        (ARGS + "max_changed_ratio", float("nan"), "out_of_range"), (ARGS + "max_changed_ratio", float("inf"), "out_of_range"),
        (ARGS + "pixel_tolerance", True, "bad_type"), (ARGS + "pixel_tolerance", 8.0, "bad_type"),
        (ARGS + "pixel_tolerance", 256, "out_of_range"), (ARGS + "pixel_tolerance", -1, "out_of_range"),
        ("files", [], "out_of_range"), ("files", "x", "bad_type"), ("files.0", "x", "bad_type"),
        ("files.0.role", "thumbnail", "bad_format"), ("files.0.role", 5, "bad_type"),
        ("files.0.location", "elsewhere", "bad_format"), ("files.0.name", "Upper.png", "bad_format"),
        ("files.0.name", "dir/x.png", "bad_format"), ("files.0.name", "x.txt", "bad_format"),
        ("files.0.name", "x.png\n", "bad_format"), ("files.0.name", ".png", "bad_format"), ("files.0.name", 5, "bad_type"),
        ("files.0.name", EDGE + "b.png", "bad_format"), ("files.1.name", EDGE + "b.json", "bad_format"),
        ("files.0.sha256", "A" * 64, "bad_format"), ("files.0.sha256", "a" * 63, "bad_format"),
        ("files.0.sha256", 5, "bad_type"), ("files.0.bytes", True, "bad_type"), ("files.0.bytes", 10.0, "bad_type"),
        ("files.0.bytes", "10", "bad_type"), ("files.0.bytes", 0, "out_of_range"), ("files.0.bytes", -1, "out_of_range"),
        ("files.0.bytes", 268435457, "out_of_range"), ("result", "pass", "bad_type"),
        ("result.status", "okay", "bad_format"), ("result.status", 1, "bad_type"),
        ("result.reason", "other_reason", "bad_format"), ("result.reason", None, "bad_type"),
        ("determinism", "x", "bad_type"), ("determinism", [], "bad_type"),
        ("determinism.previous_run_id", "bad id", "bad_format"), ("determinism.previous_run_id", 5, "bad_type"),
        ("determinism.previous_result_sha256", "A" * 64, "bad_format"), ("determinism.result_sha256", "a" * 63, "bad_format"),
        ("determinism.equal", 1, "bad_type"), ("determinism.equal", "true", "bad_type"), ("determinism.equal", None, "bad_type"),
    ]

    def refusal(self, call, *args):
        with self.assertRaises(m.ManifestError) as ctx:
            call(*args)
        err = ctx.exception
        self.assertIn(err.code, m.ERROR_CODES)
        self.assertEqual(str(err), err.code if err.field is None else "%s: %s" % (err.code, err.field))
        return err

    def assertRefused(self, data, code, field=None, roots=None, value=DELETE, call=m.validate_manifest):
        """`field` exactly, or, for a cross rule, a field under one of the `roots`; the value never echoes."""
        err = self.refusal(call, data)
        self.assertEqual(err.code, code)
        if roots is None:
            self.assertEqual(err.field, field)
        else:
            self.assertTrue(any(err.field == r or str(err.field).startswith(r + ".") for r in roots), err.field)
        if value is not DELETE and len(str(value)) > 3:
            self.assertNotIn(str(value), str(err))
        return err

    def refuse_each(self, base, rows):
        for path, value, code in rows:
            with self.subTest(path=path, code=code, value=repr(value)[:40]):
                self.assertRefused(mutated(base, path, value), code, path, value=value)

    def test_valid_fixtures_validate_and_round_trip_byte_for_byte(self):
        for name in (SAVE, PASS):
            raw, obj = fixture_bytes(name), valid(name)
            with self.subTest(name):
                self.assertEqual(m.validate_manifest(obj), obj)
                self.assertEqual((m.dumps_manifest(obj), m.loads_manifest(raw)), (raw, obj))

    def test_invalid_fixtures_are_refused_with_the_right_code(self):
        rows = (("invalid_unknown_key.json", "unknown_key", None, None),
                ("invalid_schema_version_bool.json", "bad_type", "schema_version", None),
                ("invalid_baseline_in_run.json", "inconsistent", None, ("files",)))
        for name, code, field, roots in rows:
            with self.subTest(name):
                err = self.assertRefused(fixture_bytes(name), code, field, roots, call=m.loads_manifest)
                self.assertNotIn("note_from_the_pr", str(err))

    def test_build_fills_the_constants_for_both_tools_and_every_status(self):
        expected = [valid(SAVE), valid(PASS), compare("fail"), compare("incomparable", "size_mismatch", ("diff",)),
                    compare("incomparable", "capture_failed", ("capture", "capture_sidecar", "diff"))]
        for data in expected:
            with self.subTest(status=data["result"]["status"], reason=data["result"]["reason"]):
                self.assertEqual(build(data), data)

    def test_build_refuses_through_the_validation(self):
        rows = [("run_id", "bad", "bad_format", "run_id"), ("tool", "nope", "bad_format", "command.tool"),
                ("tool_version", "1.0", "bad_format", "tool.version"), ("host_os", "", "out_of_range", "host.os"),
                ("status", "pass", "inconsistent", "result")]
        for key, value, code, field in rows:
            with self.subTest(key=key):
                self.assertRefused({key: value}, code, roots=(field,), call=lambda kw: build(valid(SAVE), **kw))

    def test_dumps_is_deterministic_and_loads_inverts_it(self):
        for name in (SAVE, PASS):
            data = valid(name)
            self.assertEqual(m.dumps_manifest(data), m.dumps_manifest(data))
            self.assertEqual(m.dumps_manifest(dict(reversed(list(data.items())))), m.dumps_manifest(data))
            self.assertEqual(m.loads_manifest(m.dumps_manifest(data)), data)
        self.assertRefused(mutated(valid(SAVE), "tool.version", "0.1"), "bad_format", "tool.version", call=m.dumps_manifest)

    def test_loads_checks_the_size_before_decoding(self):
        raw = m.dumps_manifest(valid(SAVE))
        edge = raw + b" " * (65536 - len(raw))
        self.assertEqual((len(edge), m.loads_manifest(edge)), (65536, valid(SAVE)))
        for data in (edge + b" ", b"\xff" * 65537, b"x" * 65537):
            self.assertRefused(data, "out_of_range", call=m.loads_manifest)
        self.assertRefused(b"x" * 65536, "bad_format", call=m.loads_manifest)

    def test_loads_refuses_what_is_not_a_json_document(self):
        for data in (b"\xff\xfe{}", b"{", b"", b"nope", b"[" * 50000):
            with self.subTest(size=len(data)):
                self.assertRefused(data, "bad_format", call=m.loads_manifest)
        self.assertEqual(self.refusal(m.loads_manifest, b"[]").code, "bad_type")

    def test_loads_refuses_a_str_with_bad_type_and_no_field(self):
        text = m.dumps_manifest(valid(SAVE)).decode("utf-8")
        self.assertRefused(text, "bad_type", call=m.loads_manifest)

    def test_files_as_a_tuple_is_accepted_and_returned_as_a_list(self):
        for name in (SAVE, PASS):
            data = valid(name)
            with self.subTest(name):
                result = m.validate_manifest(dict(data, files=tuple(data["files"])))
                self.assertEqual((type(result["files"]), result), (list, data))

    def test_not_an_object_is_bad_type(self):
        for value in ([], None, "x", 5):
            self.assertEqual(self.refusal(m.validate_manifest, value).code, "bad_type")

    def test_every_required_key_is_reported_missing(self):
        self.refuse_each(valid(PASS), [(path, DELETE, "missing") for path in self.MISSING])
        self.refuse_each(valid(SAVE), [(ARGS + "overwrite", DELETE, "missing"), (ARGS + "name", DELETE, "missing")])

    def test_each_invalid_field_gets_its_code_and_field(self):
        self.refuse_each(valid(PASS), self.ROWS)
        self.refuse_each(valid(SAVE), [(ARGS + "overwrite", 0, "bad_type"), (ARGS + "overwrite", "false", "bad_type")])
        comp = valid(PASS)
        self.assertRefused(mutated(comp, "files", comp["files"] + extra(11)), "out_of_range", "files")

    def test_unknown_key_is_refused_without_its_name(self):
        for box in ("", "tool", "engine", "host", "command", ARGS[:-1], "files.0", "result", "determinism"):
            with self.subTest(box=box):
                err = self.assertRefused(mutated(valid(PASS), (box + "." if box else "") + "zz_leak_key", 1), "unknown_key")
                self.assertNotIn("zz_leak_key", str(err))
        for base, key in ((SAVE, "max_changed_ratio"), (SAVE, "pixel_tolerance"), (PASS, "overwrite")):
            with self.subTest(key=key):
                self.assertRefused(mutated(valid(base), ARGS + key, 1), "unknown_key")

    def test_cross_rules_are_inconsistent(self):
        save, comp = valid(SAVE), valid(PASS)
        cases = [(mutated(save, "files.0.location", "run"), "files"), (mutated(save, "files.1.location", "run"), "files"),
                 (mutated(save, "files.0"), "files"), (mutated(save, "files.1"), "files"),
                 (dict(save, files=save["files"] + extra(1)), "files"),
                 (mutated(save, "files.1.name", save["files"][0]["name"]), "files"),
                 (mutated(save, "result.status", "pass"), ("result", "files")),
                 (mutated(save, "result.status", "fail"), ("result", "files")),
                 (mutated(save, "result.reason", "size_mismatch"), "result"),
                 (mutated(save, "determinism", comp["determinism"]), "determinism"),
                 (mutated(comp, "files.5.location", "baselines"), "files"), (mutated(comp, "files.0.location", "run"), "files"),
                 (mutated(comp, "files.2.name", comp["files"][5]["name"]), "files"),
                 (compare("saved"), ("result", "files")), (compare("pass", "size_mismatch"), "result"),
                 (compare("fail", "map_mismatch"), "result"), (compare("incomparable", "", ("diff",)), "result"),
                 (compare("incomparable", "size_mismatch"), ("files", "result")), (compare("fail", "", ("diff",)), "files"),
                 (compare("incomparable", "size_mismatch", ("diff", "capture")), "files"),
                 (compare("incomparable", "size_mismatch", ("diff", "capture_sidecar")), "files"),
                 (compare("incomparable", "capture_failed", ("capture", "capture_sidecar")), ("files", "result"))]
        cases += [(compare("pass", "", (role,)), "files") for role in ROLES]
        for i, (data, root) in enumerate(cases):
            with self.subTest(case=i):
                self.assertRefused(data, "inconsistent", roots=(root,) if isinstance(root, str) else root)
        self.assertRefused(mutated(comp, "determinism.equal", False), "inconsistent", "determinism.equal")
        self.assertRefused(mutated(comp, "determinism.result_sha256", B), "inconsistent", "determinism.equal")

    def test_boundaries_and_every_status_are_accepted(self):
        save, comp = valid(SAVE), valid(PASS)
        accepted = [mutated(comp, "files", comp["files"] + extra(10)), mutated(comp, "files.0.bytes", 1),
                    mutated(comp, "files.0.bytes", 268435456), mutated(comp, "files.0.name", EDGE + ".png"),
                    mutated(comp, "files.1.name", EDGE + ".json"), mutated(comp, "files.2.name", comp["files"][0]["name"]),
                    mutated(comp, "engine.version", "x" * 128), mutated(comp, "host.os", "x" * 64),
                    mutated(comp, "host.os", "macOS 15 é"), mutated(comp, "tool.commit", None),
                    mutated(comp, "tool.version", "0.1.0" + "x" * 27), mutated(comp, "tool.version", "12.345.6789-rc1"),
                    mutated(comp, "determinism", None),
                    mutated(mutated(comp, "determinism.equal", False), "determinism.result_sha256", B),
                    mutated(save, ARGS + "overwrite", True), mutated(save, ARGS + "name", "a" + "b" * 63),
                    compare("fail"), compare("incomparable", "size_mismatch", ("diff",)),
                    compare("incomparable", "map_mismatch", ("diff",)), compare("incomparable", "fov_mismatch", ("diff",)),
                    compare("incomparable", "capture_failed", ("capture", "capture_sidecar", "diff"))]
        accepted += [mutated(comp, ARGS + "max_changed_ratio", v) for v in (0, 1, 0.0, 1.0, 0.5)]
        accepted += [mutated(comp, ARGS + "pixel_tolerance", v) for v in (0, 255)]
        for i, data in enumerate(accepted):
            with self.subTest(case=i):
                self.assertEqual(m.validate_manifest(data), data)
