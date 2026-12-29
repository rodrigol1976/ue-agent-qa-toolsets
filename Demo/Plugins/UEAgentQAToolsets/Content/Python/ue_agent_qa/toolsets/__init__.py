"""Editor layer: collects, calls the native tools and writes evidence.

``_registration`` holds the toolsets this plugin registers (ToolsetRegistry
``toolset_registry/registration.py:11-34``); the visual, test report and audit
toolsets join the list as they land.
"""
from toolset_registry.registration import Registration

from .audit import SceneAuditTools
from .test_report import TestReportTools
from .visual import VisualRegressionTools

_registration = Registration([VisualRegressionTools, TestReportTools, SceneAuditTools])
