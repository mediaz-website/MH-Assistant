"""Dynamic Tool Discovery for SIYA AI Brain (built-in, MCP, Playwright, UIA, installed apps)."""

from __future__ import annotations

import importlib.util
from typing import Any

from mh_protocol import ALLOWLISTED_ACTIONS


def discover_available_tools(
    mcp_server: Any | None = None,
    ai_tools: Any | None = None,
) -> dict[str, Any]:
    """Discover live available tools, MCP endpoints, browser/UIA capabilities."""
    builtin = sorted(ALLOWLISTED_ACTIONS.keys())
    mcp_tools: list[str] = []
    if mcp_server is not None:
        try:
            mcp_tools = [str(t.get("name")) for t in mcp_server.list_tools() if t.get("name")]
        except Exception:
            mcp_tools = []
    ext_ai: list[str] = []
    if ai_tools is not None:
        try:
            ext_ai = [
                f"{t['tool_id']} ({t['mode']})"
                for t in ai_tools.list_tools()
            ]
        except Exception:
            ext_ai = []
    has_pw = importlib.util.find_spec("playwright") is not None
    has_edge_tts = importlib.util.find_spec("edge_tts") is not None
    has_pillow = importlib.util.find_spec("PIL") is not None
    return {
        "builtin_actions": builtin,
        "mcp_tools": mcp_tools,
        "external_ai": ext_ai,
        "playwright_browser": has_pw,
        "neural_tts": has_edge_tts,
        "windows_uia": True,
        "windows_ocr": True,
        "specialist_skills": [
            "image_resize_and_organize",
            "spreadsheet_cleanup_report",
            "creative_project_workflow",
            "browser_research_save",
        ],
        "pillow_imaging": has_pillow,
    }
