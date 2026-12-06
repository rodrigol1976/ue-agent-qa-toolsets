"""Editor start-up of the UEAgentQAToolsets plugin: registers its toolsets and editor tests.

The test runner is kept in a module attribute so it is not garbage collected
(``PythonTestRunner.h:201-230``, as ``EditorToolset/Content/Python/init_unreal.py:11-13``).
"""
import unreal

from ue_agent_qa import tests, toolsets

toolsets._registration.register()

tests._test_runner = unreal.PythonTestRunner.create(
    'UEAgentQA.Editor',
    unreal.PythonTestRunnerSearchOptions(root_module='ue_agent_qa.tests'))
