"""AITP MCP 工具层（子包）：保持 ``services.mcp_service`` 的对外入口不变。"""

from __future__ import annotations

from .common import (
    MAX_OFFSET,
    MAX_ROWS,
    MAX_TEXT,
    PROTOCOL_LATEST,
    PROTOCOL_LABEL,
    PROTOCOL_VERSIONS,
    McpError,
)
from .defs import TOOLS, call_tool, is_execute_tool, is_write_tool, tool_definitions, tool_kind
from .resources import (
    PROMPTS,
    RESOURCE_TEMPLATES,
    get_prompt,
    prompt_definitions,
    read_resource,
    resource_list,
)
from .tools_write import create_bug_draft

__all__ = [
    "McpError", "PROTOCOL_LATEST", "PROTOCOL_LABEL", "PROTOCOL_VERSIONS",
    "MAX_ROWS", "MAX_TEXT", "MAX_OFFSET",
    "TOOLS", "call_tool", "create_bug_draft", "is_execute_tool", "is_write_tool",
    "tool_definitions", "tool_kind", "resource_list", "RESOURCE_TEMPLATES",
    "PROMPTS", "read_resource", "prompt_definitions", "get_prompt",
]
