"""L1 acceptance: shape of the demo project.

Fixed contract:
  - `Demo/UEAgentQADemo.uproject`: JSON, `EngineAssociation` "5.8", no `Modules`,
    enables (`"Enabled": true`) exactly the 6 plugins of DEMO_PLUGINS;
  - the product `.uplugin`: `CanContainContent` true, `EnabledByDefault` false,
    no `Modules`, enables the 3 plugins of PRODUCT_PLUGINS;
  - no versioned `.ini` of the Demo turns the MCP server on (`bAutoStartServer`
    with a true value): whoever clones the repository does not get an open port;
  - `Demo/Config/DefaultEngine.ini`, `Demo/Scripts/build_demo_level.py` and
    `Demo/Scripts/probe_native.py` exist (the scripts also parse);
  - `.gitignore` carries the lines that keep `git status` clean after the editor runs.

A missing file fails (nothing passes on nothing): each test that reads an artifact
first asserts that it exists. The `.ini` files under the Demo's `Saved/`,
`Intermediate/`, `DerivedDataCache/` and `Binaries/` are ignored by git and stay
out of the scan (the editor writes them; reading them would tie the test to real state).
The `.ini` rule (`enables_autostart`) and the enabled-plugins rule
(`enabled_plugins`) decide to accept or refuse: they carry positives and near-miss
negatives in equal number, with literal expected values.
"""
import ast
import json
import os
import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEMO = REPO / "Demo"
UPROJECT = DEMO / "UEAgentQADemo.uproject"
UPLUGIN = DEMO / "Plugins" / "UEAgentQAToolsets" / "UEAgentQAToolsets.uplugin"
DEFAULT_ENGINE_INI = DEMO / "Config" / "DefaultEngine.ini"
GITIGNORE = REPO / ".gitignore"

DEMO_PLUGINS = frozenset({
    "ModelContextProtocol",
    "ToolsetRegistry",
    "EditorToolset",
    "AutomationTestToolset",
    "PythonScriptPlugin",
    "UEAgentQAToolsets",
})
PRODUCT_PLUGINS = frozenset({"ToolsetRegistry", "EditorToolset", "AutomationTestToolset"})

# Demo folders that git ignores (the editor writes them); out of the .ini scan.
IGNORED_DIRS = ("Saved", "Intermediate", "DerivedDataCache", "Binaries")
GITIGNORE_LINES = (
    "Demo/Saved/",
    "Demo/Intermediate/",
    "Demo/DerivedDataCache/",
    "Demo/Binaries/",
    "Demo/Content/Developers/",
    "Demo/Content/Collections/",
    "Demo/Config/DefaultInput.ini",
)


def rel(path):
    return path.relative_to(REPO)


def load_json(case, path):
    case.assertTrue(path.is_file(), "missing file: %s" % rel(path))
    try:
        with path.open(encoding="utf-8") as handle:
            return json.load(handle)
    except ValueError as exc:
        case.fail("%s is not JSON: %s" % (rel(path), exc))


def enabled_plugins(descriptor):
    """Names of the plugins the descriptor enables: `"Enabled"` is a real boolean true."""
    return {
        entry["Name"]
        for entry in descriptor.get("Plugins", [])
        if "Name" in entry and entry.get("Enabled") is True
    }


_AUTOSTART_ON = re.compile(r"^\s*[+.]?bAutoStartServer\s*=\s*(?:true|yes|on|1)\s*$", re.IGNORECASE)


def enables_autostart(ini_text):
    """True if some active line of the `.ini` turns `bAutoStartServer` on (True, Yes, On, 1; any case).

    An optional `+` or `.` prefix counts too; `-` (remove) does not.
    """
    return any(_AUTOSTART_ON.match(line) for line in ini_text.splitlines())


def versioned_ini_files():
    found = []
    for root, dirs, files in os.walk(str(DEMO)):
        if Path(root) == DEMO:
            dirs[:] = [d for d in dirs if d not in IGNORED_DIRS]
        found.extend(Path(root) / name for name in files if name.endswith(".ini"))
    return sorted(found)


# Texts that TURN the server on: the rule must fail them. Twelve.
AUTOSTART_ON = [
    "bAutoStartServer=True\n",
    "bAutoStartServer=true\n",
    "bAutoStartServer=1\n",
    "bAutoStartServer = True\n",
    "[/Script/Example.ExampleSettings]\nbAutoStartServer=True\n",
    "[/Script/Example.ExampleSettings]\r\nbOther=False\r\nbAutoStartServer=True\r\n",
    # The engine also turns it on with Yes (PropertyBool.cpp:389) and On (CString.cpp:131-133).
    "bAutoStartServer=Yes\n",
    "bAutoStartServer=yes\n",
    "bAutoStartServer=On\n",
    "bAutoStartServer=on\n",
    # The "+" and "." array-add prefixes count as turning it on: the rule does not
    # rely on how the engine reads a prefixed scalar key.
    "+bAutoStartServer=True\n",
    ".bAutoStartServer=yes\n",
]

# Near misses that do NOT turn the server on: the rule must let them pass. Twelve.
AUTOSTART_NEAR_MISS = [
    "bAutoStartServer=False\n",
    "; bAutoStartServer=True\n",
    "bAutoStartServerX=True\n",
    "bAutoStartServer=0\n",
    "bDisableAutoStartServer=True\n",
    "[/Script/Example.ExampleSettings]\nbAutoStartServer=False\nbOther=True\n",
    "bAutoStartServer=No\n",
    "bAutoStartServer=Off\n",
    "bAutoStartServer=Yesterday\n",
    "bAutoStartServer=Online\n",
    "-bAutoStartServer=True\n",   # "-" removes the value
    "+bAutoStartServer=False\n",
]

# (descriptor, expected enabled plugins). Three that enable, three near misses.
ENABLED_CASES = [
    ({"Plugins": [{"Name": "A", "Enabled": True}]}, {"A"}),
    ({"Plugins": [{"Name": "A", "Enabled": True}, {"Name": "B", "Enabled": True}]}, {"A", "B"}),
    ({"Plugins": [{"Name": "A", "Enabled": True, "TargetAllowList": ["Editor"]}]}, {"A"}),
    ({"Plugins": [{"Name": "A", "Enabled": True}, {"Name": "B", "Enabled": False}]}, {"A"}),
    ({"Plugins": [{"Name": "A", "Enabled": "true"}]}, set()),
    ({"Plugins": [{"Name": "A"}]}, set()),
]


class DemoUprojectTest(unittest.TestCase):
    def test_uproject_exists_and_is_a_json_object(self):
        self.assertIsInstance(load_json(self, UPROJECT), dict)

    def test_uproject_targets_engine_5_8(self):
        self.assertEqual(load_json(self, UPROJECT).get("EngineAssociation"), "5.8")

    def test_uproject_has_no_modules(self):
        self.assertNotIn("Modules", load_json(self, UPROJECT))

    def test_uproject_enables_exactly_the_six_plugins(self):
        self.assertEqual(enabled_plugins(load_json(self, UPROJECT)), DEMO_PLUGINS)


class ProductUpluginTest(unittest.TestCase):
    def test_uplugin_can_contain_content(self):
        self.assertIs(load_json(self, UPLUGIN).get("CanContainContent"), True)

    def test_uplugin_is_not_enabled_by_default(self):
        self.assertIs(load_json(self, UPLUGIN).get("EnabledByDefault"), False)

    def test_uplugin_has_no_modules(self):
        self.assertNotIn("Modules", load_json(self, UPLUGIN))

    def test_uplugin_enables_the_three_product_plugins(self):
        self.assertEqual(enabled_plugins(load_json(self, UPLUGIN)), PRODUCT_PLUGINS)


class EnabledPluginsRuleTest(unittest.TestCase):
    def test_rule_counts_only_real_boolean_true(self):
        for descriptor, expected in ENABLED_CASES:
            with self.subTest(descriptor=descriptor):
                self.assertEqual(enabled_plugins(descriptor), expected)


class AutostartRuleTest(unittest.TestCase):
    def test_rule_flags_every_text_that_turns_the_server_on(self):
        for text in AUTOSTART_ON:
            with self.subTest(text=text):
                self.assertTrue(enables_autostart(text))

    def test_rule_spares_every_near_miss(self):
        for text in AUTOSTART_NEAR_MISS:
            with self.subTest(text=text):
                self.assertFalse(enables_autostart(text))

    def test_examples_keep_positives_and_near_misses_in_equal_number(self):
        self.assertEqual(len(AUTOSTART_ON), len(AUTOSTART_NEAR_MISS))


class DemoConfigTest(unittest.TestCase):
    def test_default_engine_ini_exists(self):
        self.assertTrue(DEFAULT_ENGINE_INI.is_file(), "missing file: %s" % rel(DEFAULT_ENGINE_INI))

    def test_no_versioned_ini_turns_the_server_on(self):
        self.assertTrue(DEFAULT_ENGINE_INI.is_file(), "missing file: %s" % rel(DEFAULT_ENGINE_INI))
        inis = versioned_ini_files()
        self.assertIn(DEFAULT_ENGINE_INI, inis)
        for path in inis:
            with self.subTest(ini=str(rel(path))):
                text = path.read_text(encoding="utf-8", errors="replace")
                self.assertFalse(enables_autostart(text), "%s turns bAutoStartServer on" % rel(path))


class DemoScriptsTest(unittest.TestCase):
    def check_script(self, name):
        path = DEMO / "Scripts" / name
        self.assertTrue(path.is_file(), "missing file: %s" % rel(path))
        try:
            ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except SyntaxError as exc:
            self.fail("%s does not parse: %s" % (rel(path), exc))

    def test_build_demo_level_script_exists_and_parses(self):
        self.check_script("build_demo_level.py")

    def test_probe_native_script_exists_and_parses(self):
        self.check_script("probe_native.py")


class GitignoreTest(unittest.TestCase):
    def test_gitignore_lists_the_dirs_the_editor_generates(self):
        self.assertTrue(GITIGNORE.is_file(), "missing file: .gitignore")
        lines = {line.strip() for line in GITIGNORE.read_text(encoding="utf-8").splitlines()}
        for expected in GITIGNORE_LINES:
            with self.subTest(line=expected):
                self.assertIn(expected, lines)


if __name__ == "__main__":
    unittest.main()
