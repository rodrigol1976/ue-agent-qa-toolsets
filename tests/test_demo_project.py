"""Aceite L1 do ticket 01 (parte 01b): forma do projeto de demonstracao.

Contrato fixado (design-v0.1.md:77-95 e :392-411; ticket 01, criterios 1 e 8):
  - `Demo/UEAgentQADemo.uproject`: JSON, `EngineAssociation` "5.8", sem `Modules`,
    habilita (`"Enabled": true`) exatamente os 6 plugins de DEMO_PLUGINS;
  - `.uplugin` do produto: `CanContainContent` true, `EnabledByDefault` false,
    sem `Modules`, habilita os 3 plugins de PRODUCT_PLUGINS;
  - nenhum `.ini` versionado do Demo liga o servidor MCP (`bAutoStartServer`
    com valor verdadeiro): quem clona o repositorio nao ganha porta aberta
    (design :91-92);
  - `Demo/Config/DefaultEngine.ini`, `Demo/Scripts/build_demo_level.py` e
    `Demo/Scripts/probe_native.py` existem (os scripts tambem compilam);
  - `.gitignore` traz as linhas que tornam o G3 limpo (design :93-95).

Arquivo ausente reprova (nada passa no vazio): cada teste que le um artefato
afirma antes que ele existe. Os `.ini` sob `Saved/`, `Intermediate/`,
`DerivedDataCache/` e `Binaries/` do Demo sao ignorados pelo git e nao entram
na varredura (o editor os escreve; lê-los prenderia o teste a estado real).
A regra do `.ini` (`enables_autostart`) e a de plugins habilitados
(`enabled_plugins`) decidem aceitar ou recusar: levam positivos e quase-acertos
negativos em numero igual (A-260), com esperados literais.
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

# Pastas do Demo que o git ignora (o editor as escreve); fora da varredura de .ini.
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
    case.assertTrue(path.is_file(), "arquivo ausente: %s" % rel(path))
    try:
        with path.open(encoding="utf-8") as handle:
            return json.load(handle)
    except ValueError as exc:
        case.fail("%s nao e JSON: %s" % (rel(path), exc))


def enabled_plugins(descriptor):
    """Nomes dos plugins que o descritor habilita: `"Enabled"` e booleano verdadeiro."""
    return {
        entry["Name"]
        for entry in descriptor.get("Plugins", [])
        if "Name" in entry and entry.get("Enabled") is True
    }


_AUTOSTART_ON = re.compile(r"^\s*bAutoStartServer\s*=\s*(?:true|yes|on|1)\s*$", re.IGNORECASE)


def enables_autostart(ini_text):
    """Verdadeiro se alguma linha ativa do `.ini` liga `bAutoStartServer` (True, Yes, On, 1; sem caixa)."""
    return any(_AUTOSTART_ON.match(line) for line in ini_text.splitlines())


def versioned_ini_files():
    found = []
    for root, dirs, files in os.walk(str(DEMO)):
        if Path(root) == DEMO:
            dirs[:] = [d for d in dirs if d not in IGNORED_DIRS]
        found.extend(Path(root) / name for name in files if name.endswith(".ini"))
    return sorted(found)


# Textos que LIGAM o servidor: a regra tem de reprovar. Dez.
AUTOSTART_ON = [
    "bAutoStartServer=True\n",
    "bAutoStartServer=true\n",
    "bAutoStartServer=1\n",
    "bAutoStartServer = True\n",
    "[/Script/Example.ExampleSettings]\nbAutoStartServer=True\n",
    "[/Script/Example.ExampleSettings]\r\nbOther=False\r\nbAutoStartServer=True\r\n",
    # O motor tambem liga com Yes (PropertyBool.cpp:389) e On (CString.cpp:131-133).
    "bAutoStartServer=Yes\n",
    "bAutoStartServer=yes\n",
    "bAutoStartServer=On\n",
    "bAutoStartServer=on\n",
]

# Quase-acertos que NAO ligam o servidor: a regra tem de deixar passar. Dez.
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
]

# (descritor, plugins habilitados esperados). Tres que habilitam, tres quase-acertos.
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

    def test_uplugin_enables_the_three_design_plugins(self):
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
        self.assertTrue(DEFAULT_ENGINE_INI.is_file(), "arquivo ausente: %s" % rel(DEFAULT_ENGINE_INI))

    def test_no_versioned_ini_turns_the_server_on(self):
        self.assertTrue(DEFAULT_ENGINE_INI.is_file(), "arquivo ausente: %s" % rel(DEFAULT_ENGINE_INI))
        inis = versioned_ini_files()
        self.assertIn(DEFAULT_ENGINE_INI, inis)
        for path in inis:
            with self.subTest(ini=str(rel(path))):
                text = path.read_text(encoding="utf-8", errors="replace")
                self.assertFalse(enables_autostart(text), "%s liga bAutoStartServer" % rel(path))


class DemoScriptsTest(unittest.TestCase):
    def check_script(self, name):
        path = DEMO / "Scripts" / name
        self.assertTrue(path.is_file(), "arquivo ausente: %s" % rel(path))
        try:
            ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except SyntaxError as exc:
            self.fail("%s nao compila: %s" % (rel(path), exc))

    def test_build_demo_level_script_exists_and_parses(self):
        self.check_script("build_demo_level.py")

    def test_probe_native_script_exists_and_parses(self):
        self.check_script("probe_native.py")


class GitignoreTest(unittest.TestCase):
    def test_gitignore_lists_the_dirs_the_editor_generates(self):
        self.assertTrue(GITIGNORE.is_file(), "arquivo ausente: .gitignore")
        lines = {line.strip() for line in GITIGNORE.read_text(encoding="utf-8").splitlines()}
        for expected in GITIGNORE_LINES:
            with self.subTest(line=expected):
                self.assertIn(expected, lines)


if __name__ == "__main__":
    unittest.main()
