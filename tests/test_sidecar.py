"""L1 acceptance: sidecar v1 build, validation and serialisation (`ue_agent_qa.core.sidecar`).

The format is the capture sidecar v1 of the u802 toolset (MIT), pinned here by behaviour;
nothing of it is copied or run.

Fixed contract:
  - `SIDECAR_VERSION = 1`, `MAX_SIDECAR_BYTES = 1_000_000`, `MAX_TEXT = 500`, `MAX_QUALITY = 64`,
    `MAX_PROVENANCE = 100`, `MAX_GIT_COMMIT = 64`; the `resolution` ceiling is
    `png.MAX_SIDE` (16384);
  - `SidecarError` subclasses `ValueError` and has `field` (the field name). The message names
    the field and the rule, never the value received;
  - `validate_sidecar(data) -> dict` returns the canonical form: exactly the 12 keys `version`,
    `image`, `label`, `map`, `camera`, `location`, `rotation`, `resolution`, `quality`,
    `git_commit`, `captured_at`, `provenance`; `location` and `rotation` are lists of 3 floats,
    `resolution` a list of 2 ints, `quality` has its keys ordered; a missing `quality` becomes
    `{}` and a missing `provenance` becomes `[]`; an unknown key is dropped;
  - rules: `data` is an object; `version` is the integer 1 (never a bool); `image`, `label`,
    `map`, `camera` and `captured_at` are required text of at most 500 characters; `image` is
    relative to the Saved folder (not empty, no leading `/` or `\\`, no drive letter such as
    `C:`; `..` is fine); `location` and `rotation` are lists or tuples of exactly 3 finite
    numbers (never bools); `resolution` is a list or tuple of 2 ints (never bools) in 1..16384;
    `quality` is an object of at most 64 entries, text key of at most 500, int value (never a
    bool); `provenance` is a list of at most 100 objects; `git_commit` is None or text of at
    most 64;
  - `build_sidecar(*, image, label, map, camera, location, rotation, resolution, captured_at,
    quality=None, git_commit=None, provenance=None)` is `validate_sidecar` of the object built
    with `version` 1;
  - `dumps_sidecar(sidecar) -> bytes` validates and returns
    `json.dumps(..., indent=2, sort_keys=True) + "\\n"` in UTF-8;
  - `loads_sidecar(data: bytes) -> dict` refuses more than `MAX_SIDECAR_BYTES` before decoding,
    refuses invalid UTF-8 and invalid JSON, then validates; every refusal is `SidecarError`.

`fixtures/visual/sidecar_valid.json` is written by hand in the canonical serialisation, so it
pins `dumps_sidecar` byte by byte. Positives and near-miss negatives in equal number.
"""
import json
import os
import unittest

from ue_agent_qa.core import png as png_module
from ue_agent_qa.core import sidecar as sidecar_module

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "visual")
KEYS = {"version", "image", "label", "map", "camera", "location", "rotation", "resolution",
        "quality", "git_commit", "captured_at", "provenance"}
TEXT_FIELDS = ("image", "label", "map", "camera", "captured_at")


def fixture_bytes(name):
    with open(os.path.join(FIXTURES, name), "rb") as handle:
        return handle.read()


def valid():
    """A fresh copy of the valid fixture as a dict."""
    return json.loads(fixture_bytes("sidecar_valid.json"))


class SidecarCase(unittest.TestCase):
    sidecar = sidecar_module

    def validate(self, data):
        return self.sidecar.validate_sidecar(data)

    def mutated(self, field, value):
        data = valid()
        data[field] = value
        return data

    def assertRefused(self, data, field, secret=None):
        with self.assertRaises(self.sidecar.SidecarError) as ctx:
            self.validate(data)
        self.assertEqual(ctx.exception.field, field)
        self.assertIn(field, str(ctx.exception))
        if secret is not None:
            self.assertNotIn(secret, str(ctx.exception))

    def assertFieldCases(self, field, accepted, refused):
        for value in accepted:
            with self.subTest(field=field, accepted=repr(value)[:60]):
                self.validate(self.mutated(field, value))
        for value in refused:
            with self.subTest(field=field, refused=repr(value)[:60]):
                self.assertRefused(self.mutated(field, value), field)


class ConstantsAndCanonicalFormTests(SidecarCase):
    def test_limits_and_version_are_fixed(self):
        s = self.sidecar
        self.assertEqual((s.SIDECAR_VERSION, s.MAX_SIDECAR_BYTES, s.MAX_TEXT, s.MAX_QUALITY,
                          s.MAX_PROVENANCE, s.MAX_GIT_COMMIT),
                         (1, 1_000_000, 500, 64, 100, 64))
        self.assertEqual(png_module.MAX_SIDE, 16384)
        self.assertTrue(issubclass(s.SidecarError, ValueError))

    def test_valid_fixture_comes_back_canonical(self):
        result = self.validate(valid())
        self.assertEqual(result, valid())
        self.assertEqual(set(result), KEYS)

    def test_defaults_types_and_unknown_keys(self):
        data = valid()
        del data["quality"], data["provenance"]
        data.update(location=(1, 2, 3), rotation=(0, 0, 0), resolution=(3, 4), extra="dropped")
        result = self.validate(data)
        self.assertEqual(set(result), KEYS)
        self.assertEqual((result["quality"], result["provenance"]), ({}, []))
        self.assertEqual((result["location"], result["rotation"], result["resolution"]),
                         ([1.0, 2.0, 3.0], [0.0, 0.0, 0.0], [3, 4]))
        self.assertTrue(all(type(v) is float for v in result["location"] + result["rotation"]))
        self.assertTrue(all(type(v) is int for v in result["resolution"]))

    def test_quality_keys_come_back_ordered(self):
        result = self.validate(self.mutated("quality", {"zeta": 1, "alpha": -2, "mid": 0}))
        self.assertEqual(list(result["quality"].items()), [("alpha", -2), ("mid", 0), ("zeta", 1)])

    def test_build_sidecar_matches_the_design_example(self):
        kwargs = valid()
        del kwargs["version"]
        built = self.sidecar.build_sidecar(**kwargs)
        self.assertEqual(built, valid())
        self.assertEqual((built["version"], built["image"], built["label"]),
                         (1, "../UEAgentQA/baselines/qa_demo.png", "qa_demo"))

    def test_build_sidecar_optional_fields_default(self):
        kwargs = valid()
        for key in ("version", "quality", "git_commit", "provenance"):
            del kwargs[key]
        built = self.sidecar.build_sidecar(**kwargs)
        self.assertEqual(set(built), KEYS)
        self.assertEqual((built["version"], built["quality"], built["git_commit"], built["provenance"]),
                         (1, {}, None, []))

    def test_build_sidecar_validates(self):
        kwargs = valid()
        del kwargs["version"]
        kwargs["resolution"] = [0, 5]
        with self.assertRaises(self.sidecar.SidecarError) as ctx:
            self.sidecar.build_sidecar(**kwargs)
        self.assertEqual(ctx.exception.field, "resolution")


class FieldTests(SidecarCase):
    def test_data_must_be_an_object(self):
        for data in ([], [valid()], None, "text", 3, True):
            with self.subTest(data=repr(data)[:40]):
                with self.assertRaises(self.sidecar.SidecarError):
                    self.validate(data)

    def test_each_required_field_must_be_present(self):
        for field in ("version",) + TEXT_FIELDS + ("location", "rotation", "resolution"):
            with self.subTest(field=field):
                data = valid()
                del data[field]
                self.assertRefused(data, field)

    def test_version_is_the_integer_one(self):
        self.assertFieldCases("version", [1], [2, 0, True, "1"])

    def test_text_fields_are_text_up_to_500_characters(self):
        for field in TEXT_FIELDS:  # 500 characters, not bytes: the accented text is 1000 bytes
            self.assertFieldCases(field, ["x" * 500, "\u00e9" * 500],
                                  ["x" * 501, "\u00e9" * 501, None, 7391, True, ["x"]])

    def test_image_is_relative_to_the_saved_folder(self):
        self.assertFieldCases(
            "image",
            ["../UEAgentQA/baselines/qa_demo.png", "../../x.png", "baselines/qa_demo.png", "./x.png", "a"],
            ["", "/etc/x.png", "\\share\\x.png", "C:\\x.png", "d:/x.png"])

    def test_location_and_rotation_are_three_finite_numbers(self):
        accepted = [[0, 0, 0], (1.5, -2.5, 3), [1e30, -1e30, 0.0], [1, 2, 3], [-0.0, 0.0, 0.0],
                    [100.0, -250.5, 180.0]]
        refused = [[1, 2], [1, 2, 3, 4], [True, 0, 0], [0, 0, False], ["1", 0, 0],
                   [0, 0, float("nan")], [float("inf"), 0, 0], [0, float("-inf"), 0], "abc",
                   {"x": 1, "y": 2, "z": 3}]
        for field in ("location", "rotation"):
            self.assertFieldCases(field, accepted, refused)

    def test_resolution_is_two_integers_from_1_to_16384(self):
        self.assertFieldCases(
            "resolution",
            [[1, 1], [16384, 16384], [2331, 947], (3, 4), [16384, 1], [1, 16384]],
            [[0, 1], [1, 0], [16385, 1], [1, 16385], [1.0, 2.0], [True, 2], [2, False], ["1", 2],
             [1], [1, 2, 3]])

    def test_quality_is_a_small_object_of_integers(self):
        many = {"k%d" % i: i for i in range(65)}
        self.assertFieldCases(
            "quality",
            [{}, {"a": 1}, {"a": -5, "b": 0}, dict(list(many.items())[:64]), {"k" * 500: 1}],
            [many, {"k" * 501: 1}, {"a": 1.5}, {"a": 1.0}, {"a": True}, {1: 2}, [("a", 1)]])

    def test_provenance_is_a_short_list_of_objects(self):
        entry = {"tool": "x"}
        self.assertFieldCases(
            "provenance",
            [[], [entry], [entry] * 99, [entry] * 100, [{}, {"n": {"deep": [1, 2]}}]],
            [[entry] * 101, [1], [entry, "x"], [None], {"tool": "x"}, "x"])
        content = [{"a": [1, {"b": None}]}]
        self.assertEqual(self.validate(self.mutated("provenance", content))["provenance"], content)

    def test_git_commit_is_none_or_short_text(self):
        self.assertFieldCases("git_commit", [None, "a" * 64, "0123456789abcdef"],
                              ["a" * 65, 123, True])

    def test_error_names_the_field_and_never_the_value(self):
        cases = [("version", 7391, "7391"), ("label", 7391, "7391"), ("map", ["secret-text"], "secret-text"),
                 ("label", "secret-text-" + "x" * 500, "secret-text-"),
                 ("image", "/secret_dir/x.png", "secret_dir"),
                 ("location", [1, 2, 7391.5, 4], "7391"), ("rotation", [1, 2, "secret-text"], "secret-text"),
                 ("resolution", [73910, 1], "7391"), ("quality", {"secret_key": 1.5}, "secret_key"),
                 ("quality", {"k": "secret-text"}, "secret-text"),
                 ("provenance", ["secret-text"], "secret-text"),
                 ("git_commit", "secret-text-" + "g" * 60, "secret-text")]
        for field, value, secret in cases:
            with self.subTest(field=field, secret=secret):
                self.assertRefused(self.mutated(field, value), field, secret)


class SerialisationTests(SidecarCase):
    def test_dumps_is_deterministic_and_canonical(self):
        first = self.sidecar.dumps_sidecar(valid())
        self.assertIsInstance(first, bytes)
        self.assertEqual(first, self.sidecar.dumps_sidecar(valid()))
        self.assertEqual(first, fixture_bytes("sidecar_valid.json").rstrip(b"\n") + b"\n")
        self.assertEqual(first, json.dumps(valid(), indent=2, sort_keys=True).encode("utf-8") + b"\n")

    def test_dumps_then_loads_gives_back_the_sidecar(self):
        for data in (valid(), self.mutated("label", "caf\u00e9"), self.mutated("quality", {"b": 2, "a": 1})):
            with self.subTest(label=data["label"]):
                self.assertEqual(self.sidecar.loads_sidecar(self.sidecar.dumps_sidecar(data)),
                                 self.validate(data))

    def test_dumps_refuses_an_invalid_sidecar(self):
        with self.assertRaises(self.sidecar.SidecarError) as ctx:
            self.sidecar.dumps_sidecar(self.mutated("version", 2))
        self.assertEqual(ctx.exception.field, "version")


class LoadsTests(SidecarCase):
    def loads(self, data):
        return self.sidecar.loads_sidecar(data)

    def padded(self, size):
        """The valid fixture padded with trailing spaces (still valid JSON) up to `size` bytes."""
        body = fixture_bytes("sidecar_valid.json").rstrip(b"\n")
        return body + b" " * (size - len(body))

    def test_size_ceiling_is_exact(self):
        limit = self.sidecar.MAX_SIDECAR_BYTES
        for size, accepted in ((limit - 1, True), (limit, True), (limit + 1, False), (limit + 2, False)):
            with self.subTest(size=size):
                if accepted:
                    self.assertEqual(self.loads(self.padded(size)), valid())
                else:  # a valid sidecar: only its size can refuse it
                    with self.assertRaises(self.sidecar.SidecarError):
                        self.loads(self.padded(size))

    def test_oversize_is_refused_before_decoding(self):
        size = self.sidecar.MAX_SIDECAR_BYTES + 1
        with self.assertRaises(self.sidecar.SidecarError) as by_size:
            self.loads(self.padded(size))
        with self.assertRaises(self.sidecar.SidecarError) as junk:  # neither UTF-8 nor JSON
            self.loads(b"\xff" * size)
        self.assertEqual(str(junk.exception), str(by_size.exception))
        self.assertEqual(junk.exception.field, by_size.exception.field)

    def test_invalid_utf8_and_json_are_refused(self):
        text = json.dumps(self.mutated("label", "caf\u00e9"), ensure_ascii=False)
        accepted = [fixture_bytes("sidecar_valid.json"), fixture_bytes("sidecar_valid.json").rstrip(b"\n"),
                    self.sidecar.dumps_sidecar(valid()), text.encode("utf-8"),
                    fixture_bytes("sidecar_valid.json") + b"  \n"]
        refused = [text.encode("latin-1"), b"\xff\xfe\x00", b"{not json", b"", b"[]"]
        for data in accepted:
            with self.subTest(accepted=data[:30]):
                self.loads(data)
        for data in refused:
            with self.subTest(refused=data[:30]):
                with self.assertRaises(self.sidecar.SidecarError):
                    self.loads(data)

    def test_load_errors_never_echo_the_payload(self):
        for payload, secret in ((b'{"secretmarker9137": ', "secretmarker9137"), (b"\xff", "0xff")):
            with self.subTest(secret=secret):
                with self.assertRaises(self.sidecar.SidecarError) as ctx:
                    self.loads(payload)
                self.assertNotIn(secret, str(ctx.exception))

    def test_invalid_fixtures_are_refused(self):
        for name, field in (("sidecar_invalid_version_2.json", "version"),
                            ("sidecar_invalid_absolute_image.json", "image")):
            with self.subTest(name=name):
                with self.assertRaises(self.sidecar.SidecarError) as ctx:
                    self.loads(fixture_bytes(name))
                self.assertEqual(ctx.exception.field, field)
        with self.assertRaises(self.sidecar.SidecarError):  # NaN in `location`
            self.loads(fixture_bytes("sidecar_invalid_nan_location.json"))


if __name__ == "__main__":
    unittest.main()
