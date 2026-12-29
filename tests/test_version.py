"""The version is one number in three places: the package, the plugin descriptor and the newest CHANGELOG entry.

The package root never imports `unreal`, so `ue_agent_qa.__version__` is read as it is outside the editor. The plugin
descriptor is JSON and the CHANGELOG is Markdown, both read from the repository next to this file."""

import json
import pathlib
import re
import unittest

import ue_agent_qa

ROOT = pathlib.Path(__file__).resolve().parent.parent
UPLUGIN = ROOT / "Demo" / "Plugins" / "UEAgentQAToolsets" / "UEAgentQAToolsets.uplugin"
CHANGELOG = ROOT / "CHANGELOG.md"


def plugin_descriptor():
    return json.loads(UPLUGIN.read_text(encoding="utf-8"))


def newest_changelog_version():
    """The version of the first '## [X.Y.Z]' heading, which skips '## [Unreleased]'; None when there is none."""
    for line in CHANGELOG.read_text(encoding="utf-8").splitlines():
        match = re.match(r"## \[(\d+(?:\.\d+)*)\]", line)
        if match:
            return match[1]
    return None


class VersionTest(unittest.TestCase):
    def test_the_plugin_version_name_equals_the_package_version(self):
        self.assertEqual(plugin_descriptor().get("VersionName"), ue_agent_qa.__version__,
                         f"'VersionName' in {UPLUGIN.name} must equal ue_agent_qa.__version__")

    def test_the_newest_changelog_entry_equals_the_package_version(self):
        self.assertEqual(newest_changelog_version(), ue_agent_qa.__version__,
                         "the newest '## [X.Y.Z]' entry of CHANGELOG.md must equal ue_agent_qa.__version__")

    def test_the_plugin_version_is_a_positive_integer(self):
        version = plugin_descriptor().get("Version")
        self.assertTrue(isinstance(version, int) and not isinstance(version, bool) and version > 0,
                        f"'Version' in {UPLUGIN.name} must be a positive integer, found {version!r}")


if __name__ == "__main__":
    unittest.main()
