"""L1 acceptance: evidence manifest v1 constants, digests and git HEAD resolution (`core.manifest`).

Expected digests are computed here with `hashlib`, from the written rule or a literal, never by the
function under test. A refusal is checked by `code`, `field` and message shape; near-miss negatives
match the positives in number.
"""
import ast
import copy
import hashlib
import inspect
import json
import unittest

from ue_agent_qa.core import manifest as m

A, B, C = "a" * 64, "b" * 64, "c" * 64
H1, H2, H3, H4, H9 = "a1" * 20, "b2" * 20, "c3" * 20, "d4" * 20, "e9" * 20
OLD = "20261207T101200Z-r1"
sha = lambda text: hashlib.sha256(text.encode("utf-8")).hexdigest()
lines = lambda pairs: sha("".join("%s\0%s\n" % pair for pair in pairs))  # (path, sha) pairs, ordered by hand


def refused(case, code, field, call, *args):
    with case.assertRaises(m.ManifestError) as ctx:
        call(*args)
    case.assertEqual((ctx.exception.code, ctx.exception.field), (code, field))
    case.assertEqual(str(ctx.exception), code if field is None else "%s: %s" % (code, field))


class ConstantsTest(unittest.TestCase):
    def test_constants_are_pinned(self):
        self.assertEqual((m.SCHEMA, m.TOOL_NAME), ("ue-agent-qa.evidence-manifest", "ue_agent_qa"))
        self.assertEqual(m.TOOLSET, "ue_agent_qa.toolsets.visual.VisualRegressionTools")
        self.assertIs(type(m.SCHEMA_VERSION), int)
        self.assertEqual((m.SCHEMA_VERSION, m.MAX_MANIFEST_BYTES, m.MAX_FILES, m.MAX_FILE_BYTES),
                         (1, 65536, 16, 268435456))
        roles = {"baseline", "baseline_sidecar", "capture", "capture_sidecar", "diff", "verdict"}
        self.assertEqual((set(m.ROLES), len(m.ROLES)), (roles, 6))
        self.assertEqual((m.LOCATIONS, m.STATUSES), (("run", "baselines"), ("saved", "pass", "fail", "incomparable")))
        self.assertEqual((set(m.REASONS), len(m.REASONS)),
                         ({"map_mismatch", "capture_failed", "size_mismatch", "fov_mismatch"}, 4))
        self.assertEqual(m.ERROR_CODES,
                         ("unknown_key", "bad_type", "out_of_range", "bad_format", "missing", "inconsistent"))

    def test_error_carries_code_and_field_and_never_a_value(self):
        err = m.ManifestError("bad_type", "files.2.sha256")
        self.assertEqual((isinstance(err, ValueError), err.code, err.field, str(err)),
                         (True, "bad_type", "files.2.sha256", "bad_type: files.2.sha256"))
        self.assertEqual((m.ManifestError("unknown_key", None).field, str(m.ManifestError("unknown_key", None))),
                         (None, "unknown_key"))


class SourceDigestTest(unittest.TestCase):
    # A raw sort, a case-insensitive sort and the given order each differ from ORDERED.
    RAW = [("pkg\\util.py", A), ("pkg0/mod.py", B), ("Pkg/Zeta.py", C)]
    ORDERED = [("Pkg/Zeta.py", C), ("pkg/util.py", A), ("pkg0/mod.py", B)]

    def test_normalises_orders_and_hashes_the_lines(self):
        self.assertEqual(m.source_digest(self.RAW), lines(self.ORDERED))
        self.assertEqual(m.source_digest(iter(reversed(self.RAW))), lines(self.ORDERED))
        self.assertEqual(m.source_digest([]), hashlib.sha256(b"").hexdigest())

    def test_discards_leave_the_digest_and_lookalikes_stay_in(self):
        noise = [("pkg/__pycache__/junk.py", C), ("ue_agent_qa/tests/test_x.py", C), ("ue_agent_qa\\tests\\y.py", B),
                 ("notes.txt", A), ("pkg/mod.py.txt", A)]
        self.assertEqual(m.source_digest(self.RAW + noise), lines(self.ORDERED))
        kept = [("tests/x.py", A), ("ue_agent_qa/tests_extra/a.py", B), ("pkg/__pycache__x/a.py", C),
                ("pkg/b..c.py", A), ("a/b.py", A), ("a/B.py", B)]
        expected = [("a/B.py", B), ("a/b.py", A), ("pkg/__pycache__x/a.py", C), ("pkg/b..c.py", A),
                    ("tests/x.py", A), ("ue_agent_qa/tests_extra/a.py", B)]
        self.assertEqual(m.source_digest(kept), lines(expected))

    def test_refusals_name_the_source_field(self):
        bad = [("a.py", "A" * 64), ("a.py", "a" * 63), ("a.py", "a" * 65), ("a.py", "g" * 64), ("/etc/a.py", A),
               ("\\a.py", A), ("C:/a.py", A), ("C:\\a.py", A), ("a/../b.py", A), ("..\\b.py", A)]
        for entry in bad:
            with self.subTest(entry=entry):
                refused(self, "bad_format", "source", m.source_digest, [entry])
        for entries in ([("a/b.py", A), ("a\\b.py", B)], [("a/b.py", A), ("a/b.py", A)]):
            with self.subTest(entries=entries):
                refused(self, "inconsistent", "source", m.source_digest, entries)

    def test_a_path_that_is_not_text_is_bad_type(self):
        for path in (None, b"a.py", 5, ["a.py"]):
            with self.subTest(path=path):
                refused(self, "bad_type", "source", m.source_digest, [(path, A)])

    def test_a_bad_sha_is_refused_even_on_a_discarded_path(self):
        for path in ("pkg/__pycache__/x.py", "ue_agent_qa/tests/x.py", "notes.txt"):
            with self.subTest(path=path):
                refused(self, "bad_format", "source", m.source_digest, [(path, "g" * 64)])


class ResultDigestTest(unittest.TestCase):
    VERDICT = {"verdict": "fail", "reason": "", "metrics": {"changed_pixels": 5, "total_pixels": 100}}
    TEXT = '{"metrics":{"changed_pixels":5,"total_pixels":100},"reason":"","verdict":"fail"}'
    # A verdict as the toolset writes it: fine metrics, thresholds and sizes next to the counts.
    FULL = {"summary": "fail: 5 of 100 pixels changed", "schema": "ue-agent-qa.visual-verdict", "schema_version": 1,
            "name": "demo_front", "verdict": "fail", "reason": "",
            "metrics": {"changed_pixels": 5, "total_pixels": 100, "changed_ratio": 0.05, "mean_abs_error": 1.25,
                        "max_channel_delta": 30},
            "threshold": {"max_changed_ratio": 0.001, "pixel_tolerance": 8},
            "baseline_size": [10, 10], "capture_size": [10, 10]}
    # Copied from the verdict.json files written by a real editor session (UE 5.8.3) on one scene: two runs of the
    # unchanged scene, whose fine metric differs from one run to the other, and one run with a cube moved.
    EDITOR_STATIC_A = {
        "summary": "pass: 0 of 2207457 pixels changed", "schema": "ue-agent-qa.visual-verdict", "schema_version": 1,
        "name": "demo_front", "verdict": "pass", "reason": "",
        "metrics": {"changed_pixels": 0, "total_pixels": 2207457, "changed_ratio": 0.0,
                    "mean_abs_error": 0.11353395936289283, "max_channel_delta": 2},
        "threshold": {"max_changed_ratio": 0.0010000000474974513, "pixel_tolerance": 8}}
    EDITOR_STATIC_B = {
        "summary": "pass: 0 of 2207457 pixels changed", "schema": "ue-agent-qa.visual-verdict", "schema_version": 1,
        "name": "demo_front", "verdict": "pass", "reason": "",
        "metrics": {"changed_pixels": 0, "total_pixels": 2207457, "changed_ratio": 0.0,
                    "mean_abs_error": 0.11427538565870139, "max_channel_delta": 2},
        "threshold": {"max_changed_ratio": 0.0010000000474974513, "pixel_tolerance": 8}}
    EDITOR_MOVED_CUBE = {
        "summary": "fail: 43329 of 2207457 pixels changed", "schema": "ue-agent-qa.visual-verdict",
        "schema_version": 1, "name": "demo_front", "verdict": "fail", "reason": "",
        "metrics": {"changed_pixels": 43329, "total_pixels": 2207457, "changed_ratio": 0.019628468414107272,
                    "mean_abs_error": 1.3249605013068582, "max_channel_delta": 226},
        "threshold": {"max_changed_ratio": 0.0010000000474974513, "pixel_tolerance": 8}}

    def test_sorted_compact_json_of_the_three_keys_and_nothing_else(self):
        self.assertEqual(m.result_digest(self.VERDICT), sha(self.TEXT))
        self.assertEqual(m.result_digest(self.VERDICT),
                         sha(json.dumps(self.VERDICT, sort_keys=True, separators=(",", ":"))))
        self.assertEqual(m.result_digest(dict(self.VERDICT, limit=0.001)), sha(self.TEXT))
        self.assertEqual(m.result_digest({"verdict": "pass", "reason": "caf\u00e9",
                                          "metrics": {"changed_pixels": 0, "total_pixels": 4}}),
                         sha('{"metrics":{"changed_pixels":0,"total_pixels":4},"reason":"caf\\u00e9","verdict":"pass"}'))
        refused(self, "missing", "verdict.metrics.changed_pixels", m.result_digest,
                {"verdict": "pass", "reason": "", "metrics": {}})
        for key, value in (("verdict", "pass"), ("reason", "size_mismatch"),
                           ("metrics", {"changed_pixels": 6, "total_pixels": 100}),
                           ("metrics", {"changed_pixels": 5, "total_pixels": 101})):
            self.assertNotEqual(m.result_digest(dict(self.VERDICT, **{key: value})), sha(self.TEXT))

    def test_refusals_name_the_verdict_field(self):
        for value in ([], None, "fail", 5):
            refused(self, "bad_type", "verdict", m.result_digest, value)
        for key in self.VERDICT:
            rest = {k: v for k, v in self.VERDICT.items() if k != key}
            refused(self, "missing", "verdict." + key, m.result_digest, rest)

    def test_digest_is_sha256_of_verdict_reason_and_counts(self):
        text = '{"metrics":{"changed_pixels":0,"total_pixels":2207457},"reason":"","verdict":"pass"}'
        self.assertEqual(sha(text), "4ef06910f01049e59255cc0057a04aec950b14d72df5593f908f8c48e90661ce")
        self.assertEqual(m.result_digest(self.EDITOR_STATIC_A), sha(text))

    def test_editor_static_pair_shares_digest_and_moved_cube_differs(self):
        static = "4ef06910f01049e59255cc0057a04aec950b14d72df5593f908f8c48e90661ce"
        moved = "1131dc241ed41d75fe848bb17c20a76d1b000d25b2c432042a825fcad8a819e0"
        first, second, cube = self.EDITOR_STATIC_A, self.EDITOR_STATIC_B, self.EDITOR_MOVED_CUBE
        self.assertNotEqual(first["metrics"]["mean_abs_error"], second["metrics"]["mean_abs_error"])
        self.assertEqual(m.result_digest(first), static)
        self.assertEqual(m.result_digest(second), static)
        self.assertIs(m.determinism_entry(OLD, m.result_digest(first), m.result_digest(second))["equal"], True)
        self.assertEqual(m.result_digest(cube), moved)
        self.assertIs(m.determinism_entry(OLD, m.result_digest(second), m.result_digest(cube))["equal"], False)

    def test_fine_metrics_and_other_keys_do_not_change_digest(self):
        want = sha(self.TEXT)
        self.assertEqual(m.result_digest(self.FULL), want)
        changes = [(("metrics", "changed_ratio"), 0.9), (("metrics", "mean_abs_error"), 77.5),
                   (("metrics", "max_channel_delta"), 255), (("metrics", "another_key"), 1),
                   (("threshold", "max_changed_ratio"), 0.5), (("threshold", "pixel_tolerance"), 0),
                   (("baseline_size",), [3, 3]), (("capture_size",), [3, 3]),
                   (("summary",), "pass: nothing"), (("name",), "other_name"), (("another_key",), "x")]
        for path, value in changes:
            with self.subTest(path=path):
                verdict = copy.deepcopy(self.FULL)
                holder = verdict
                for key in path[:-1]:
                    holder = holder[key]
                holder[path[-1]] = value
                self.assertEqual(m.result_digest(verdict), want)

    def test_each_count_verdict_and_reason_changes_digest(self):
        base = self.VERDICT
        variants = {"changed_pixels + 1": dict(base, metrics={"changed_pixels": 6, "total_pixels": 100}),
                    "changed_pixels - 1": dict(base, metrics={"changed_pixels": 4, "total_pixels": 100}),
                    "total_pixels + 1": dict(base, metrics={"changed_pixels": 5, "total_pixels": 101}),
                    "total_pixels - 1": dict(base, metrics={"changed_pixels": 5, "total_pixels": 99}),
                    "verdict": dict(base, verdict="pass"), "reason": dict(base, reason="size_mismatch")}
        digests = {label: m.result_digest(verdict) for label, verdict in variants.items()}
        for label, digest in digests.items():
            with self.subTest(changed=label):
                self.assertNotEqual(digest, sha(self.TEXT))
        self.assertEqual(len(set(digests.values())), len(digests))

    def test_incomparable_digest_uses_null_metrics(self):
        text = '{"metrics":null,"reason":"size_mismatch","verdict":"incomparable"}'
        incomparable = {"verdict": "incomparable", "reason": "size_mismatch", "metrics": None,
                        "threshold": {"max_changed_ratio": 0.001, "pixel_tolerance": 8},
                        "baseline_size": [4, 4], "capture_size": [5, 4]}
        self.assertEqual(sha(text), "205516f6993c8cc83c411b57215990da760c2ac8ae310625487fe26feefeef28")
        self.assertEqual(m.result_digest(incomparable), sha(text))
        zeroed = dict(incomparable, metrics={"changed_pixels": 0, "total_pixels": 0})
        self.assertNotEqual(m.result_digest(zeroed), sha(text))

    def test_refuses_bad_metrics(self):
        ok = {"changed_pixels": 0, "total_pixels": 4}
        for metrics in ([], [1, 2], "metrics", "", 5, 1.5, 0, False, True):
            with self.subTest(metrics=metrics):
                refused(self, "bad_type", "verdict.metrics", m.result_digest, dict(self.VERDICT, metrics=metrics))
        decoys = {"changed_ratio": 0.0, "mean_abs_error": 0.1}
        for metrics, key in (({"total_pixels": 4}, "changed_pixels"), ({"changed_pixels": 0}, "total_pixels"),
                             (dict(decoys, total_pixels=4), "changed_pixels"),
                             (dict(decoys, changed_pixels=0), "total_pixels")):
            with self.subTest(metrics=metrics):
                refused(self, "missing", "verdict.metrics." + key, m.result_digest, dict(self.VERDICT, metrics=metrics))
        for key in ok:
            for bad in (0.0, 2.0, True, False, "0", None, [0]):
                with self.subTest(key=key, value=bad):
                    refused(self, "bad_type", "verdict.metrics." + key, m.result_digest,
                            dict(self.VERDICT, metrics=dict(ok, **{key: bad})))
        self.assertEqual(len(m.result_digest(dict(self.VERDICT, metrics=ok))), 64)


class DeterminismEntryTest(unittest.TestCase):
    def test_equal_is_computed_from_the_two_digests(self):
        for previous, current, equal in ((A, A, True), (A, B, False)):
            entry = m.determinism_entry(OLD, previous, current)
            self.assertEqual(entry, {"previous_run_id": OLD, "previous_result_sha256": previous,
                                     "result_sha256": current, "equal": equal})
            self.assertIs(entry["equal"], equal)
        self.assertEqual(m.determinism_entry("20261207T101200Z", A, A)["previous_run_id"], "20261207T101200Z")

    def test_refusals_name_the_determinism_field(self):
        rows = [(("bad id", A, A), "previous_run_id"), ((OLD.upper(), A, A), "previous_run_id"),
                ((OLD, "A" * 64, A), "previous_result_sha256"), ((OLD, "a" * 63, A), "previous_result_sha256"),
                ((OLD, A, "a" * 65), "result_sha256"), ((OLD, A, "g" * 64), "result_sha256")]
        for args, name in rows:
            with self.subTest(args=args):
                refused(self, "bad_format", "determinism." + name, m.determinism_entry, *args)


class ResolveGitHeadTest(unittest.TestCase):
    def resolve(self, head, files):
        calls = []

        def read_ref(name):
            calls.append(name)
            return files.get(name)
        return m.resolve_git_head(head, read_ref), calls

    def test_resolution_and_the_names_it_asks_for(self):
        packed = "\n".join(["# pack-refs with: peeled fully-peeled sorted", "#" + H9 + " refs/heads/main", "",
                            H2 + " refs/tags/v1", "^" + H3 + " refs/heads/main", H4 + " refs/heads/main-old",
                            H1 + " refs/heads/main", ""])
        head, main, both = "ref: refs/heads/main\n", ["refs/heads/main"], ["refs/heads/main", "packed-refs"]
        cases = [(head, {"refs/heads/main": H1 + "\n"}, H1, main), (head, {"packed-refs": packed}, H1, both),
                 ("ref: refs/heads/a..b/c", {"refs/heads/a..b/c": H2}, H2, ["refs/heads/a..b/c"]),
                 (H1 + "\n", {}, H1, []), (H1, {}, H1, []), (H1 + " \n", {}, H1, []), (None, {}, None, []),
                 (H1.upper(), {}, None, []), (H1[:39], {}, None, []), (H1 + "a", {}, None, []), ("garbage", {}, None, [])]
        cases += [(head, {"refs/heads/main": loose, "packed-refs": H2 + " refs/heads/main\n"}, H2, both)
                  for loose in ("garbage\n", H1.upper(), H1[:39], "")]
        cases += [(head, {"packed-refs": text}, None, both) for text in
                  ("", H2 + " refs/heads/other\n", H2.upper() + " refs/heads/main\n", "zz" * 20 + " refs/heads/main\n")]
        for text, files, expected, asked in cases:
            with self.subTest(head=text, files=files):
                self.assertEqual(self.resolve(text, files), (expected, asked))

    def test_unsafe_ref_names_are_never_read(self):
        for name in ("refs/heads/../x", "refs/..", "heads/main", "/refs/heads/main", "refs/heads\\main", "../refs/heads/main"):
            with self.subTest(name=name):
                result, asked = self.resolve("ref: " + name + "\n", {name: H1, "packed-refs": H1 + " " + name + "\n"})
                self.assertIsNone(result)
                self.assertNotIn(name, asked)


class NoProcessTest(unittest.TestCase):
    def test_module_never_starts_a_process(self):
        nodes = list(ast.walk(ast.parse(inspect.getsource(m))))
        used = {a.name.split(".")[0] for n in nodes if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
        used |= {n.module.split(".")[0] for n in nodes if isinstance(n, ast.ImportFrom) and n.module}
        used |= {n.attr for n in nodes if isinstance(n, ast.Attribute)}
        self.assertEqual(used & {"subprocess", "system", "popen", "Popen", "check_output", "check_call"}, set())
