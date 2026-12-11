"""MCP-compatible JSON-RPC 2.0 server exposing authorized MH Assistant tools (Phase 3)."""

from __future__ import annotations

import json
import uuid
from typing import Any

from mh_protocol import ALLOWLISTED_ACTIONS, ActionRequest, ActionStatus
from .command_router import CommandRouter
from .config import APP_VERSION
from .task_manager import TaskManager


_MCP_EXPOSED_TOOLS: tuple[str, ...] = (
    "system_status",
    "list_windows",
    "read_screen",
    "launch_app",
    "focus_window",
    "browser_open",
    "file_list",
    "file_read",
    "search_files",
    "create_folder",
    "clipboard_op",
    "run_skill",
)


class MCPServer:
    """Exposes MH Assistant's authorized local capabilities via MCP JSON-RPC 2.0.

    Respects active AccessMode and never bypasses owner approvals or provides
    unauthorized external AI access.
    """

    def __init__(self, router: CommandRouter, task_manager: TaskManager | None = None) -> None:
        self.router = router
        self.task_manager = task_manager
        self.protocol_version = "2024-11-05"

    def list_tools(self) -> list[dict[str, Any]]:
        tools: list[dict[str, Any]] = []
        for name in _MCP_EXPOSED_TOOLS:
            defn = ALLOWLISTED_ACTIONS.get(name)
            if not defn:
                continue
            tools.append(
                {
                    "name": name,
                    "description": f"{defn.description} (Risk: {defn.risk_level.value})",
                    "inputSchema": {
                        "type": "object",
                        "properties": {
                            "params": {
                                "type": "object",
                                "description": f"Parameters for {name}",
                            }
                        },
                    },
                }
            )
        if self.task_manager is not None:
            tools.append(
                {
                    "name": "task_history",
                    "description": "Read recent MH Assistant automation task history.",
                    "inputSchema": {"type": "object", "properties": {"limit": {"type": "integer"}}},
                }
            )
        return tools

    async def handle_jsonrpc(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Handle a single MCP JSON-RPC 2.0 request dict."""
        req_id = payload.get("id")
        method = str(payload.get("method") or "")
        params = payload.get("params") or {}

        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": self.protocol_version,
                    "serverInfo": {"name": "mh-assistant-mcp", "version": APP_VERSION},
                    "capabilities": {"tools": {"listChanged": False}},
                },
            }

        if method == "ping":
            return {"jsonrpc": "2.0", "id": req_id, "result": {}}

        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": self.list_tools()}}

        if method == "tools/call":
            tool_name = str(params.get("name") or "")
            args = params.get("arguments") or {}
            if not isinstance(args, dict):
                args = {}
            tool_params = args.get("params") if isinstance(args.get("params"), dict) else args

            if tool_name == "task_history" and self.task_manager is not None:
                limit = int(tool_params.get("limit", 20))
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps(self.task_manager.list_tasks(limit), ensure_ascii=False)}],
                        "isError": False,
                    },
                }

            if tool_name not in _MCP_EXPOSED_TOOLS:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Tool '{tool_name}' is not exposed via MCP."},
                }

            action_req = ActionRequest(
                request_id=f"mcp-{uuid.uuid4().hex[:8]}",
                action=tool_name,
                params=tool_params,
                approved=False,
            )
            res = await self.router.execute(action_req)
            if res.status == ActionStatus.COMPLETED:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps(res.data, ensure_ascii=False)}],
                        "isError": False,
                    },
                }
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": res.error or f"Action status: {res.status.value}"}],
                    "isError": True,
                },
            }

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Unknown MCP method: {method}"},
        }
