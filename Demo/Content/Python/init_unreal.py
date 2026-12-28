"""Editor start-up of the demonstration project: registers its fixture tests, outside the plugin.

``QADemoFixtures.Pass`` passes and ``QADemoFixtures.Fail`` fails with a fixed message. The runners are kept in a
module attribute so they are not garbage collected, as in the plugin's ``init_unreal.py``.
"""
import unreal

import qa_demo_fixtures


def _runner(name, module):
    options = unreal.PythonTestRunnerSearchOptions(root_module="qa_demo_fixtures", test_module_glob=module)
    return unreal.PythonTestRunner.create("QADemoFixtures." + name, options)


qa_demo_fixtures._test_runners = [_runner("Pass", "passing"), _runner("Fail", "failing")]
