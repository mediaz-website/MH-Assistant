"""Dynamic Capability & Tool Registry for MH Assistant Autonomous Intelligence."""

from __future__ import annotations

import importlib.util
import os
import shutil
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class CapabilityEntry:
    name: str
    category: str  # ai_provider | local_tool | browser | office | computer_control | integration | shell | network
    available: bool
    description: str
    required_inputs: list[str] = field(default_factory=list)
    permission_scope: str = "safe"
    cost_tier: str = "free"
    execution_method: str = "python_api"
    health_status: str = "healthy"
    limitations: str = ""


class CapabilityRegistry:
    """Discovers live runtime capabilities, installed dependencies, providers, and tools."""

    def __init__(self, credentials_manager: Any = None) -> None:
        self.credentials_manager = credentials_manager

    def _has_pkg(self, mod: str) -> bool:
        try:
            return importlib.util.find_spec(mod) is not None
        except Exception:
            return False

    def _has_key(self, env_names: tuple[str, ...], cred_names: tuple[str, ...] = ()) -> bool:
        for e in env_names:
            if str(os.environ.get(e) or "").strip():
                return True
        if self.credentials_manager is not None:
            for c in cred_names:
                try:
                    val = self.credentials_manager.get_secret(c)
                    if val and str(val).strip():
                        return True
                except Exception:
                    pass
        return False

    def discover(self) -> dict[str, Any]:
        """Return a structured, secret-free capability snapshot of this PC."""
        entries: list[CapabilityEntry] = [
            CapabilityEntry(
                name="openai",
                category="ai_provider",
                available=self._has_key(("OPENAI_API_KEY",), ("openai_api_key", "openai")),
                description="OpenAI GPT models for reasoning, coding, and tool calling",
                required_inputs=["prompt"],
                permission_scope="network_api",
                cost_tier="paid",
            ),
            CapabilityEntry(
                name="gemini",
                category="ai_provider",
                available=self._has_key(("GEMINI_API_KEY", "GOOGLE_API_KEY"), ("gemini_api_key", "gemini")),
                description="Google Gemini Flash/Pro models for multimodal and fast planning",
                required_inputs=["prompt"],
                permission_scope="network_api",
                cost_tier="metered",
            ),
            CapabilityEntry(
                name="anthropic",
                category="ai_provider",
                available=self._has_key(("ANTHROPIC_API_KEY",), ("anthropic_api_key", "anthropic")),
                description="Anthropic Claude models for complex analysis and coding",
                required_inputs=["prompt"],
                permission_scope="network_api",
                cost_tier="paid",
            ),
            CapabilityEntry(
                name="groq",
                category="ai_provider",
                available=self._has_key(("GROQ_API_KEY",), ("groq_api_key", "groq")),
                description="Groq ultra-fast Llama/GPT-OSS inference",
                required_inputs=["prompt"],
                permission_scope="network_api",
                cost_tier="free_tier",
            ),
            CapabilityEntry(
                name="ollama_local",
                category="ai_provider",
                available=shutil.which("ollama") is not None,
                description="Local offline Ollama LLM runner",
                required_inputs=["prompt"],
                permission_scope="local",
                cost_tier="free",
            ),
            CapabilityEntry(
                name="office_xlsx",
                category="office",
                available=self._has_pkg("openpyxl"),
                description="Create, edit, and verify Excel .xlsx workbooks with formulas",
                required_inputs=["path", "rows"],
                permission_scope="filesystem",
                cost_tier="free",
            ),
            CapabilityEntry(
                name="office_docx",
                category="office",
                available=self._has_pkg("docx"),
                description="Create, format, and verify Word .docx documents and tables",
                required_inputs=["path", "title", "paragraphs"],
                permission_scope="filesystem",
                cost_tier="free",
            ),
            CapabilityEntry(
                name="office_pdf",
                category="office",
                available=self._has_pkg("reportlab") and self._has_pkg("pypdf"),
                description="Generate PDFs via ReportLab and extract/verify text via pypdf",
                required_inputs=["path", "lines"],
                permission_scope="filesystem",
                cost_tier="free",
            ),
            CapabilityEntry(
                name="browser_playwright",
                category="browser",
                available=self._has_pkg("playwright"),
                description="DOM-level automated browser control and data extraction",
                required_inputs=["url"],
                permission_scope="network_browser",
                cost_tier="free",
            ),
            CapabilityEntry(
                name="web_business_research",
                category="browser",
                available=self._has_pkg("httpx"),
                description="Public business & documentation web research via OpenStreetMap/Nominatim/HTTP",
                required_inputs=["query", "city"],
                permission_scope="network_api",
                cost_tier="free",
            ),
            CapabilityEntry(
                name="ui_automation",
                category="computer_control",
                available=self._has_pkg("uiautomation") or os.name == "nt",
                description="Windows UI Automation tree inspection and element invocation",
                required_inputs=["target"],
                permission_scope="desktop_gui",
                cost_tier="free",
            ),
            CapabilityEntry(
                name="screen_capture_ocr",
                category="computer_control",
                available=self._has_pkg("mss") and self._has_pkg("PIL"),
                description="Live screen capture and OCR text inspection",
                required_inputs=[],
                permission_scope="desktop_screen",
                cost_tier="free",
            ),
            CapabilityEntry(
                name="windows_shell",
                category="shell",
                available=shutil.which("powershell") is not None or shutil.which("cmd") is not None,
                description="PowerShell, CMD, and Python deterministic execution",
                required_inputs=["command"],
                permission_scope="system_shell",
                cost_tier="free",
                execution_method="subprocess",
            ),
            CapabilityEntry(
                name="installed_apps",
                category="local_tool",
                available=self._check_installed_apps_count() > 0,
                description=f"Installed Windows applications discovery ({self._check_installed_apps_count()} detected)",
                required_inputs=["app_name"],
                permission_scope="desktop_app",
                cost_tier="free",
                execution_method="win_registry_startmenu",
            ),
            CapabilityEntry(
                name="network_connectivity",
                category="network",
                available=self._check_network_reachable(),
                description="Outbound internet/API connectivity",
                required_inputs=[],
                permission_scope="network",
                cost_tier="free",
                execution_method="tcp_socket",
            ),
        ]
        return {
            "capabilities": [
                {
                    "name": e.name,
                    "category": e.category,
                    "available": e.available,
                    "description": e.description,
                    "required_inputs": e.required_inputs,
                    "permission_scope": e.permission_scope,
                    "cost_tier": e.cost_tier,
                    "execution_method": e.execution_method,
                    "health_status": "healthy" if e.available else "unavailable",
                    "limitations": e.limitations,
                }
                for e in entries
            ],
            "available_providers": [e.name for e in entries if e.category == "ai_provider" and e.available],
            "available_count": sum(1 for e in entries if e.available),
            "total_count": len(entries),
        }

    @staticmethod
    def _check_installed_apps_count() -> int:
        try:
            from .apps_discovery import discover_installed_apps

            return len(discover_installed_apps())
        except Exception:
            return 0

    @staticmethod
    def _check_network_reachable() -> bool:
        import socket

        try:
            with socket.create_connection(("1.1.1.1", 443), timeout=1.5):
                return True
        except Exception:
            return False

    def select_tools_for_goal(self, goal: str) -> list[str]:
        low = (goal or "").lower()
        snap = self.discover()
        avail = {c["name"] for c in snap["capabilities"] if c["available"]}
        selected: list[str] = []
        if any(k in low for k in ("excel", ".xlsx", "spreadsheet")) and "office_xlsx" in avail:
            selected.append("office_xlsx")
        if any(k in low for k in ("word", ".docx", "report")) and "office_docx" in avail:
            selected.append("office_docx")
        if ".pdf" in low and "office_pdf" in avail:
            selected.append("office_pdf")
        if any(k in low for k in ("browser", "research", "website", "search", "cafe")):
            if "web_business_research" in avail:
                selected.append("web_business_research")
            if "browser_playwright" in avail:
                selected.append("browser_playwright")
        if any(k in low for k in ("click", "window", "screen", "dialog", "button")) and "ui_automation" in avail:
            selected.append("ui_automation")
        return selected
