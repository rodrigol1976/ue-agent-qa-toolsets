"""Editor half of the native-tool port: the only place this package calls a native tool.

Only synchronous native tools go through here (CaptureViewport, GetCameraTransform,
GetTestResults); the asynchronous ones are called by the agent, never by this package.
"""
import json

import unreal

from ..core.native import NativeToolError, NativeToolPending, parse_result

__all__ = ["call_native", "NativeToolError", "NativeToolPending"]


def call_native(toolset, tool, payload):
    """Run ``toolset``/``tool`` with ``payload`` and return its decoded JSON.

    ``ToolsetRegistry.execute_tool(toolset_name, tool_name, json_input)`` returns an
    object with ``is_complete``, ``error`` and ``value`` (ToolsetRegistry
    ``toolset_registry/_registry_interface.py:13-26, 56-59``). It never waits: an
    incomplete result raises ``NativeToolPending`` instead of blocking the game thread.
    """
    result = unreal.ToolsetRegistry.execute_tool(toolset, tool, json.dumps(payload))
    return parse_result(result, toolset, tool)
