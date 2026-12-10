"""Extensible AI Tools integration (ChatGPT, Gemini, Claude) with no-API-required browser mode (Phase 3)."""

from __future__ import annotations

import json
import urllib.request
import webbrowser
from dataclasses import dataclass
from typing import Any

from .credentials_manager import CredentialsManager


@dataclass(frozen=True)
class AIToolDefinition:
    """Descriptor for an external AI tool supported by MH Assistant."""

    tool_id: str
    name: str
    web_url: str
    provider_id: str
    description: str


AI_TOOL_REGISTRY: dict[str, AIToolDefinition] = {
    "gemini": AIToolDefinition(
        tool_id="gemini",
        name="Google Gemini",
        web_url="https://gemini.google.com/app",
        provider_id="gemini",
        description="Google Gemini AI assistant (API if configured, else official browser UI).",
    ),
    "chatgpt": AIToolDefinition(
        tool_id="chatgpt",
        name="ChatGPT (OpenAI)",
        web_url="https://chatgpt.com/",
        provider_id="openai",
        description="ChatGPT assistant (API if configured, else official browser UI).",
    ),
    "claude": AIToolDefinition(
        tool_id="claude",
        name="Claude (Anthropic)",
        web_url="https://claude.ai/",
        provider_id="anthropic",
        description="Claude assistant (API if configured, else official browser UI).",
    ),
}


class AIToolsManager:
    """Consults external AI tools legitimately via configured APIs or official browser UI."""

    def __init__(self, credentials: CredentialsManager | None = None) -> None:
        self.credentials = credentials or CredentialsManager()

    def list_tools(self) -> list[dict[str, Any]]:
        """Return status of all supported AI tools without exposing secrets."""
        out: list[dict[str, Any]] = []
        for tid, spec in AI_TOOL_REGISTRY.items():
            cred_status = self.credentials.get_provider_status(spec.provider_id)
            out.append(
                {
                    "tool_id": tid,
                    "name": spec.name,
                    "web_url": spec.web_url,
                    "api_configured": bool(cred_status.get("configured")),
                    "mode": "API Active" if cred_status.get("configured") else "Browser / No-API Mode",
                    "masked_key": cred_status.get("masked", ""),
                    "description": spec.description,
                }
            )
        return out

    def open_in_browser(self, tool_id: str) -> dict[str, Any]:
        """Open the official web interface for the requested AI tool."""
        spec = AI_TOOL_REGISTRY.get(tool_id.strip().lower())
        if not spec:
            raise ValueError(f"Unknown AI tool: {tool_id}")
        opened = webbrowser.open(spec.web_url)
        return {
            "tool_id": spec.tool_id,
            "name": spec.name,
            "url": spec.web_url,
            "opened": bool(opened),
            "mode": "browser",
            "message": f"{spec.name} browser mein open ho gaya hai.",
        }

    def consult(self, tool_id: str, prompt: str, open_browser_fallback: bool = True) -> dict[str, Any]:
        """Consult an AI tool via API when credentials exist, else open official browser UI."""
        tid = tool_id.strip().lower()
        spec = AI_TOOL_REGISTRY.get(tid)
        if not spec:
            raise ValueError(f"Unknown AI tool: {tool_id}")
        secret = self.credentials.get_secret(spec.provider_id)
        if not secret:
            if open_browser_fallback:
                webbrowser.open(spec.web_url)
            return {
                "tool_id": tid,
                "name": spec.name,
                "mode": "browser_fallback",
                "api_used": False,
                "reply": (
                    f"{spec.name} ke liye API key set nahi hai, isliye official browser interface "
                    f"({spec.web_url}) open kar diya hai. Aap bina API ke bhi use kar sakte hain."
                ),
            }

        try:
            if tid == "gemini":
                text = self._call_gemini(secret, prompt)
            elif tid == "chatgpt":
                text = self._call_openai(secret, prompt)
            elif tid == "claude":
                text = self._call_anthropic(secret, prompt)
            else:
                text = ""
            return {
                "tool_id": tid,
                "name": spec.name,
                "mode": "api",
                "api_used": True,
                "reply": text,
            }
        except Exception as exc:
            return {
                "tool_id": tid,
                "name": spec.name,
                "mode": "api_error",
                "api_used": True,
                "error": str(exc),
                "reply": f"{spec.name} API se connect karne mein dikkat aayi: {exc}",
            }

    def _call_gemini(self, api_key: str, prompt: str) -> str:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent?key={api_key}"
        body = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data["candidates"][0]["content"]["parts"][0]["text"].strip()

    def _call_openai(self, api_key: str, prompt: str) -> str:
        body = json.dumps({
            "model": "gpt-4o-mini",
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.4,
        }).encode("utf-8")
        req = urllib.request.Request(
            "https://api.openai.com/v1/chat/completions",
            data=body,
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data["choices"][0]["message"]["content"].strip()

    def _call_anthropic(self, api_key: str, prompt: str) -> str:
        body = json.dumps({
            "model": "claude-3-5-haiku-latest",
            "max_tokens": 512,
            "messages": [{"role": "user", "content": prompt}],
        }).encode("utf-8")
        req = urllib.request.Request(
            "https://api.anthropic.com/v1/messages",
            data=body,
            headers={
                "Content-Type": "application/json",
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data["content"][0]["text"].strip()
