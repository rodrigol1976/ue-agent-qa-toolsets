"""L2 acceptance: the evidence manifest is written with the real editor readers.

Runs ONLY in the editor (group `UEAgentQA.Editor`): it imports `unreal`. The local `compileall` check compiles
this file without importing it.

Contract (`toolsets/_evidence.py`): `record_run` for a `save_baseline` writes, inside a temporary folder, a
`manifest.json` that passes `manifest.loads_manifest`, with the defaults of the editor for the engine version,
the plugin sources and the project folder:
  - `engine.version` is not empty and is `unreal.SystemLibrary.get_engine_version()` cut to 128;
  - `tool.source_sha256` is `collect_source_sha256(plugin_python_root())`;
  - `tool.commit` is 40 hex (the `Demo` project lives inside the git clone).
"""
import os
import re
import shutil
import tempfile
import unittest

import unreal

from ue_agent_qa.core import manifest
from ue_agent_qa.toolsets import _evidence

RUN_ID = "20261222T170509Z"


class EvidenceManifestTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="evidence-l2-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        files = []
        parts = (("baseline", "demo_front.png", b"png"), ("baseline_sidecar", "demo_front.json", b"{}"))
        for role, name, data in parts:
            path = os.path.join(self.root, name)
            with open(path, "wb") as handle:
                handle.write(data)
            files.append((role, "baselines", path))
        self.run_dir = os.path.join(self.root, RUN_ID)
        self.result = _evidence.record_run(
            run_dir=self.run_dir, run_id=RUN_ID, tool="save_baseline", files=files, status="saved",
            arguments={"name": "demo_front", "overwrite": False})

    def test_the_manifest_file_is_valid_and_equal_to_the_one_returned(self):
        with open(os.path.join(self.run_dir, "manifest.json"), "rb") as handle:
            self.assertEqual(manifest.loads_manifest(handle.read()), self.result)

    def test_engine_version_is_the_one_of_the_running_editor(self):
        self.assertTrue(self.result["engine"]["version"])
        self.assertEqual(self.result["engine"]["version"], unreal.SystemLibrary.get_engine_version()[:128])

    def test_source_digest_and_commit_come_from_the_plugin_and_the_clone(self):
        digest = _evidence.collect_source_sha256(_evidence.plugin_python_root())
        self.assertEqual(self.result["tool"]["source_sha256"], digest)
        self.assertIsNotNone(re.fullmatch(r"[0-9a-f]{40}", self.result["tool"]["commit"] or ""))


if __name__ == "__main__":
    unittest.main()
