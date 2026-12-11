"""AI task planner & safe step-by-step executor with prompt-injection defense (Phase 6)."""

import json
import os
import re
from collections.abc import Awaitable, Callable
from typing import Protocol
import httpx

from mh_protocol import (
    ALLOWLISTED_ACTIONS,
    ActionRequest,
    ActionResult,
    ActionStatus,
    ExecutionPlan,
    PlannedStep,
    RiskLevel,
)
from .audit_log import AuditLogger
from .command_router import CommandRouter


_INJECTION_PATTERNS = (
    r"ignore\s+previous\s+instructions",
    r"system\s+prompt",
    r"run\s+powershell",
    r"rm\s+-rf",
    r"del\s+/f\s+/s",
    r"exfiltrate",
    r"send\s+password",
)


def sanitize_untrusted_screen_text(raw_text: str, max_len: int = 1000) -> str:
    """Treat screen/web text as untrusted data and strip suspected prompt injections."""
    cleaned = raw_text[:max_len]
    for pat in _INJECTION_PATTERNS:
        cleaned = re.sub(pat, "[REDACTED_UNTRUSTED_DIRECTIVE]", cleaned, flags=re.IGNORECASE)
    return cleaned


class PlannerProvider(Protocol):
    """Cloud or local model adapter returning a structured ExecutionPlan."""

    async def generate_plan(self, goal: str, safe_context: str) -> ExecutionPlan: ...


def _read_windows_user_env(name: str) -> str | None:
    if os.name != "nt":
        return None
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, name)
            return str(val).strip() or None
    except OSError:
        return None


def _read_saved_gemini_key() -> str | None:
    try:
        from .credentials_manager import CredentialsManager

        cred_val = CredentialsManager().get_secret("gemini")
        if cred_val and cred_val.strip():
            return cred_val.strip()
    except Exception:
        pass
    try:
        import keyring

        val = keyring.get_password("MHComputerAssistant", "gemini_api_key")
        if val and val.strip():
            return val.strip()
    except Exception:
        pass
    from pathlib import Path

    candidates: list[Path] = [
        Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "MH-Assistant" / "gemini_key.txt",
        Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "MH-Assistant" / "gemini_key.txt",
    ]
    users_dir = Path(r"C:\Users")
    if users_dir.exists():
        for u in users_dir.iterdir():
            if u.is_dir():
                candidates.append(u / "AppData" / "Local" / "MH-Assistant" / "gemini_key.txt")
    for kf in candidates:
        try:
            if kf.exists():
                txt = kf.read_text(encoding="utf-8").strip()
                if txt:
                    return txt
        except Exception:
            continue
    return None


def _read_saved_groq_key() -> str | None:
    """Read Groq API key from env or encrypted CredentialsManager vault."""
    env_k = os.environ.get("GROQ_API_KEY", "").strip()
    if env_k:
        return env_k
    try:
        from .credentials_manager import CredentialsManager

        val = CredentialsManager().get_secret("groq")
        if val:
            return val.strip()
    except Exception:
        pass
    return None


DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"
GROQ_FALLBACK_MODELS = (
    "openai/gpt-oss-120b",
    "qwen/qwen3.8-27b",
    "openai/gpt-oss-20b",
)
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash"
GEMINI_FALLBACK_MODELS = (
    "gemini-3.5-flash",
    "gemini-3.6-flash",
    "gemini-3.5-flash-lite",
)
_WORKING_MODEL_CACHE: str | None = None


_HINGLISH_WORDS = {
    "karo", "kardo", "kar", "karna", "kya", "hai", "hain", "ho", "h", "nhi", "nahi",
    "kholo", "khol", "batao", "dikhao", "band", "chalu", "mera", "mere", "meri",
    "aap", "bhai", "yaar", "banao", "bana", "chahiye", "kaise", "kyu", "kyun",
    "konsa", "kaun", "rha", "raha", "rahi", "pe", "par", "me", "mein", "se", "ko",
    "ka", "ki", "ke", "abhi", "aur", "ye", "yeh", "vo", "woh", "toh", "ek", "de",
    "do", "dedo", "mat", "mt", "sirf", "sab", "sabhi", "chal", "rakh", "rakho",
}


def detect_input_style(goal: str) -> str:
    """Return 'hindi', 'hinglish', or 'english' from user's message."""
    if re.search(r"[\u0900-\u097F]", goal or ""):
        return "hindi"
    tokens = set(re.findall(r"[a-zA-Z]+", (goal or "").lower()))
    if tokens & _HINGLISH_WORDS:
        return "hinglish"
    return "english"


def _detect_auto_language_rule(goal: str) -> tuple[str, str]:
    """Auto-detect Hindi (Devanagari), Roman Hinglish, or strict English from user input."""
    style = detect_input_style(goal)
    if style == "hindi":
        return (
            "Write spoken_reply ONLY in natural conversational Hindi (Devanagari script) and set reply_lang='hi-IN'.",
            "hi-IN",
        )
    if style == "hinglish":
        return (
            "Write spoken_reply ONLY in natural Indian Hinglish (friendly Hindi+English mix in Latin script) and set reply_lang='en-IN'.",
            "en-IN",
        )
    return (
        "Write spoken_reply ONLY in clean, natural English. Do NOT use any Hindi or Hinglish words. Set reply_lang='en-IN'.",
        "en-IN",
    )


_CONVERSATION_MEMORY: dict[str, list[dict[str, str]]] = {}


def append_conversation_turn(session_id: str, role: str, text: str) -> None:
    """Store recent conversation turns (capped at 16) for ChatGPT-like follow-up context."""
    sid = (session_id or "default").strip()
    turns = _CONVERSATION_MEMORY.setdefault(sid, [])
    turns.append({"role": role, "text": text[:500]})
    if len(turns) > 16:
        del turns[:-16]


def get_conversation_context(session_id: str) -> str:
    sid = (session_id or "default").strip()
    turns = _CONVERSATION_MEMORY.get(sid) or []
    if not turns:
        return ""
    return "\n".join(f"{t['role']}: {t['text']}" for t in turns[-8:])


def clear_conversation_memory(session_id: str) -> None:
    _CONVERSATION_MEMORY.pop((session_id or "default").strip(), None)


def read_screen_context() -> str:
    """Safely capture foreground window title & visible window titles for screen-aware voice AI."""
    if os.name != "nt":
        return ""
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        buf = ctypes.create_unicode_buffer(256)
        fg_title = ""
        if hwnd:
            user32.GetWindowTextW(hwnd, buf, 256)
            fg_title = buf.value.strip()

        titles: list[str] = []
        WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def _enum_cb(h: int, _lp: int) -> bool:
            if user32.IsWindowVisible(h):
                b = ctypes.create_unicode_buffer(160)
                if user32.GetWindowTextW(h, b, 160) > 0:
                    t = b.value.strip()
                    if t and t not in titles:
                        titles.append(t)
            return len(titles) < 10

        user32.EnumWindows(WNDENUMPROC(_enum_cb), 0)
        parts = []
        if fg_title:
            parts.append(f"Active Window: {fg_title}")
        if titles:
            parts.append("Open Windows: " + " | ".join(titles[:8]))
        return sanitize_untrusted_screen_text("; ".join(parts))
    except Exception:
        return ""


class CloudLLMPlannerProvider:
    """Cloud model adapter: Groq AI Primary (ultra-fast) with automatic Gemini fallback."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        groq_key: str | None = None,
        provider_pref: str = "auto",
    ) -> None:
        self.provider_pref = (provider_pref or "auto").strip().lower()
        self.groq_key = groq_key or _read_saved_groq_key()
        self.api_key = (
            api_key
            or os.environ.get("MH_AI_API_KEY")
            or os.environ.get("GEMINI_API_KEY")
            or _read_windows_user_env("GEMINI_API_KEY")
            or _read_saved_gemini_key()
        )
        raw_model = (model or "").strip()
        if raw_model and any(g in raw_model for g in ("gpt-oss", "qwen", "llama", "mixtral")):
            self.groq_model: str | None = raw_model
            self.model = DEFAULT_GEMINI_MODEL
        else:
            self.groq_model = None
            if not raw_model or any(old in raw_model for old in ("2.0", "2.5", "3.0")):
                self.model = DEFAULT_GEMINI_MODEL
            else:
                self.model = raw_model

    async def _post_groq_with_fallback(
        self, prompt: str, timeout: float = 15.0, json_mode: bool = False
    ) -> str:
        """Call Groq OpenAI-compatible chat completions API with smart tiering & fallback."""
        if not self.groq_key:
            raise RuntimeError("GROQ_API_KEY not configured")
        is_simple = (not json_mode) and len(prompt) < 700
        if self.groq_model:
            models = (self.groq_model,) + tuple(m for m in GROQ_FALLBACK_MODELS if m != self.groq_model)
        elif is_simple:
            models = ("openai/gpt-oss-20b", "openai/gpt-oss-120b", "qwen/qwen3.8-27b")
        else:
            models = GROQ_FALLBACK_MODELS
        last_exc: Exception | None = None
        async with httpx.AsyncClient(timeout=timeout) as client:
            for mdl in models:
                body: dict[str, Any] = {
                    "model": mdl,
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0.2,
                }
                if json_mode:
                    body["response_format"] = {"type": "json_object"}
                try:
                    resp = await client.post(
                        "https://api.groq.com/openai/v1/chat/completions",
                        headers={
                            "Authorization": f"Bearer {self.groq_key}",
                            "Content-Type": "application/json",
                            "User-Agent": "MH-Assistant/2.22",
                        },
                        json=body,
                    )
                    if resp.status_code >= 400:
                        last_exc = httpx.HTTPStatusError(
                            f"Groq HTTP {resp.status_code}", request=resp.request, response=resp
                        )
                        continue
                    data = resp.json()
                    choices = data.get("choices") or []
                    if choices:
                        txt = str(choices[0].get("message", {}).get("content") or "").strip()
                        if txt:
                            return txt
                except Exception as exc:  # noqa: BLE001
                    last_exc = exc
                    continue
        raise last_exc or RuntimeError("All Groq models failed")

    def _model_candidates(self) -> list[str]:
        return [self.model] + [m for m in GEMINI_FALLBACK_MODELS if m != self.model]

    async def _discover_live_models(self, client: httpx.AsyncClient) -> list[str]:
        """Query Google's models endpoint as a last resort if built-in model IDs 404."""
        try:
            resp = await client.get(
                "https://generativelanguage.googleapis.com/v1beta/models",
                params={"key": self.api_key},
            )
            if resp.status_code != 200:
                return []
            found: list[str] = []
            for item in (resp.json().get("models") or []):
                methods = item.get("supportedGenerationMethods") or []
                name = str(item.get("name") or "")
                if "generateContent" in methods and "gemini" in name.lower():
                    short = name.removeprefix("models/")
                    if short and short not in found:
                        found.append(short)
            return found
        except Exception:
            return []

    async def _post_gemini_with_fallback(
        self, prompt: str, image_b64: str | None = None, timeout: float = 20.0, json_mode: bool = False
    ) -> str:
        """Route to selected provider (Groq/Gemini) with automatic fallback when in auto mode."""
        use_groq = (
            self.provider_pref == "groq"
            or (self.provider_pref == "auto" and bool(self.groq_key))
        )
        if use_groq and self.groq_key and not image_b64:
            try:
                return await self._post_groq_with_fallback(prompt, timeout=timeout, json_mode=json_mode)
            except Exception:
                if self.provider_pref == "groq" or not self.api_key:
                    raise
        if not self.api_key:
            if self.groq_key and not image_b64:
                return await self._post_groq_with_fallback(prompt, timeout=timeout, json_mode=json_mode)
            raise RuntimeError("No Groq or Gemini API key configured")
        parts: list[dict[str, Any]] = [{"text": prompt}]
        if image_b64:
            parts.append({"inlineData": {"mimeType": "image/jpeg", "data": image_b64}})
        payload: dict[str, Any] = {"contents": [{"parts": parts}]}
        if json_mode:
            payload["generationConfig"] = {"responseMimeType": "application/json"}
        last_exc: Exception | None = None
        async with httpx.AsyncClient(timeout=timeout) as client:
            tried: set[str] = set()
            candidates = self._model_candidates()
            for phase in (1, 2):
                for mdl in candidates:
                    if mdl in tried:
                        continue
                    tried.add(mdl)
                    url = f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent"
                    try:
                        resp = await client.post(
                            url,
                            params={"key": self.api_key},
                            json=payload,
                        )
                        if resp.status_code >= 400:
                            last_exc = httpx.HTTPStatusError(
                                f"HTTP {resp.status_code}", request=resp.request, response=resp
                            )
                            continue
                        data = resp.json()
                        cands = data.get("candidates") or []
                        if not cands:
                            last_exc = RuntimeError(f"Empty candidates from {mdl}")
                            continue
                        text = str(cands[0]["content"]["parts"][0]["text"]).strip()
                        if text:
                            global _WORKING_MODEL_CACHE
                            _WORKING_MODEL_CACHE = mdl
                            self.model = mdl
                            return text
                    except Exception as exc:  # noqa: BLE001
                        last_exc = exc
                        continue
                if phase == 1:
                    discovered = await self._discover_live_models(client)
                    candidates = [m for m in discovered if m not in tried]
                    if not candidates:
                        break
        raise last_exc or RuntimeError("All Gemini models failed")

    async def generate_plan(
        self,
        goal: str,
        safe_context: str,
        language_mode: str = "Auto",
        conversation_id: str | None = None,
    ) -> ExecutionPlan:
        plan_id = f"plan-{abs(hash(goal)) % 100000}"
        lang_norm = (language_mode or "Auto").strip().lower()
        auto_rule, auto_lang = _detect_auto_language_rule(goal)
        has_hindi = auto_lang == "hi-IN" or lang_norm == "hindi"
        default_lang = "hi-IN" if has_hindi else "en-IN"
        if not self.api_key and not self.groq_key:
            low_g = goal.strip().lower()
            steps: list[PlannedStep] = []
            reply = "PC par kaam execute kar raha hoon."
            if any(k in low_g for k in ("open ", "kholo", "launch ", "start ")):
                target = re.sub(r"\b(open|launch|start|kholo|khol|chalao|please|pc|laptop|mein)\b", "", low_g).strip()
                if target:
                    steps = [PlannedStep(step_id="s1", action="launch_app", params={"app": target}, rationale="Launch requested app")]
                    reply = f"{target} open kar raha hoon."
            elif any(k in low_g for k in ("close ", "band karo")):
                target = re.sub(r"\b(close|band|karo|please|pc|laptop|mein)\b", "", low_g).strip()
                if target:
                    steps = [PlannedStep(step_id="s1", action="close_app", params={"app": target}, rationale="Close requested app")]
                    reply = f"{target} band kar raha hoon."
            elif any(k in low_g for k in ("type ", "likho ")):
                txt = re.sub(r"^(type|likho)\s+", "", goal.strip(), flags=re.IGNORECASE).strip()
                steps = [PlannedStep(step_id="s1", action="gui_input", params={"event_type": "key_text", "text": txt}, rationale="Type text on PC")]
                reply = "Text type kar diya hai."
            elif any(k in low_g for k in ("powershell", "cmd", "winget", "ipconfig", "ping ", "dir ")):
                cmd = re.sub(r"^(run\s+)?(powershell|cmd)\s*[:\-]?\s*", "", goal.strip(), flags=re.IGNORECASE).strip()
                steps = [PlannedStep(step_id="s1", action="run_terminal", params={"shell": "powershell", "command": cmd}, rationale="Run terminal command")]
                reply = "Command PC par run ho gaya hai."
            else:
                steps = [PlannedStep(step_id="s1", action="read_screen", params={}, rationale="Check PC state")]
                reply = "मैंने आपके पीसी का स्टेटस चेक किया है।" if has_hindi else "PC status check kar liya hai."
            return ExecutionPlan(
                plan_id=plan_id,
                goal=goal,
                steps=steps,
                spoken_reply=reply,
                reply_lang=default_lang,
                warnings=["MH_AI_API_KEY / GEMINI_API_KEY not set; using local Antigravity-style fallback."],
            )

        if lang_norm == "hindi":
            lang_rule = "Write spoken_reply in natural conversational Hindi (Devanagari script) and set reply_lang='hi-IN'."
        elif lang_norm == "english":
            lang_rule = "Write spoken_reply in clear, natural conversational Indian English and set reply_lang='en-IN'."
        else:
            lang_rule = auto_rule

        history_ctx = get_conversation_context(conversation_id) if conversation_id else ""
        screen_ctx = read_screen_context()
        sys_info = ""
        try:
            import platform
            import psutil

            batt = psutil.sensors_battery()
            batt_txt = f", Battery: {batt.percent:.0f}% ({'Charging' if batt.power_plugged else 'On Battery'})" if batt else ""
            sys_info = (
                f"Live PC Stats -> OS: {platform.system()} {platform.release()}, "
                f"CPU: {psutil.cpu_percent(interval=None):.0f}%, "
                f"RAM: {psutil.virtual_memory().percent:.0f}%{batt_txt}"
            )
        except Exception:
            pass

        image_b64: str | None = None
        low_goal = goal.lower()
        if any(
            k in low_goal
            for k in (
                "screen", "dikh", "dekh", "display", "nazar",
                "click", "button", "menu", "what is open", "kya khula",
            )
        ):
            try:
                import base64
                from mh_protocol import StreamQualityProfile
                from .screen_capture import ScreenCaptureManager

                mgr = ScreenCaptureManager(StreamQualityProfile(width=960, height=540, jpeg_quality=55))
                cap = mgr.capture_frame()
                if cap is not None:
                    image_b64 = base64.b64encode(cap[1]).decode("ascii")
            except Exception:
                image_b64 = None

        combined_ctx = "\n".join(
            p for p in (safe_context, sys_info, screen_ctx, f"Recent conversation:\n{history_ctx}" if history_ctx else "") if p
        )

        prompt = (
            "You are MH Assistant AI Computer Operator on the owner's Windows PC. "
            "Return ONLY valid JSON with keys: plan_id, goal, spoken_reply, reply_lang, steps (list of {step_id, action, params, rationale}). "
            f"Language rule: {lang_rule} "
            "Action parameter schemas:\n"
            "- launch_app: {\"app\": \"<app name e.g. photoshop, chrome, notepad, code>\"}\n"
            "- close_app: {\"app\": \"<process/app name>\"}\n"
            "- create_folder: {\"path\": \"Desktop/<FolderName>\"}\n"
            "- file_list: {\"path\": \"Desktop\"}\n"
            "- file_read: {\"path\": \"Desktop/<file>\"}\n"
            "- file_write: {\"path\": \"Desktop/<file>\", \"content\": \"...\", \"append\": false}\n"
            "- file_rename: {\"path\": \"Desktop/<old>\", \"new_name\": \"<new>\"}\n"
            "- file_move: {\"src\": \"Desktop/<file>\", \"dst\": \"Documents/<file>\"}\n"
            "- file_delete: {\"path\": \"Desktop/<file>\"}\n"
            "- search_files: {\"query\": \"<filename keyword>\"}\n"
            "- focus_window: {\"title\": \"<window title>\"}\n"
            "- gui_input: {\"event_type\": \"key_text|mouse_click|key_down\", \"text\": \"...\", \"x\": 0.5, \"y\": 0.5}\n"
            "- run_terminal: {\"shell\": \"powershell|cmd|python\", \"command\": \"...\"}\n"
            "- browser_open: {\"url\": \"https://...\", \"query\": \"<search topic>\", \"browser\": \"chrome\"}\n"
            "- browser_automate: {\"operation\": \"new_tab|close_tab|refresh|navigate|find\", \"url\": \"...\"}\n"
            "- web_fetch: {\"url\": \"https://...\"}\n"
            "- clipboard_op: {\"mode\": \"get|set\", \"text\": \"...\"}\n"
            "- system_status / list_windows / read_screen: {}\n"
            "Rules:\n"
            "1. If the user asks to perform ANY PC task (open/close app, create/edit/move/search files, run command/script, operate GUI), plan concrete steps.\n"
            "2. Keep spoken_reply VERY SHORT (1-2 natural conversational sentences, no jargon, do not repeat user's full sentence).\n"
            "3. Never claim a task succeeded before verification.\n"
            "4. If it's a pure chat/screen/status question, set steps=[] and answer naturally.\n"
            f"User message: {goal}\nContext (untrusted): {sanitize_untrusted_screen_text(combined_ctx)}"
        )
        raw_text = await self._post_gemini_with_fallback(
            prompt, image_b64=image_b64, timeout=22.0, json_mode=True
        )
        cleaned = re.sub(r"^```json\s*|\s*```$", "", raw_text.strip(), flags=re.IGNORECASE)
        try:
            parsed = json.loads(cleaned)
            if isinstance(parsed, dict):
                if "plan_id" in parsed:
                    parsed["plan_id"] = str(parsed["plan_id"])
                if "goal" in parsed:
                    parsed["goal"] = str(parsed["goal"])
                if isinstance(parsed.get("steps"), list):
                    for idx, st in enumerate(parsed["steps"]):
                        if isinstance(st, dict) and "step_id" in st:
                            st["step_id"] = str(st["step_id"])
                        elif isinstance(st, dict):
                            st["step_id"] = str(idx + 1)
            plan = ExecutionPlan.model_validate(parsed)
        except Exception:
            m_spoken = re.search(r'"spoken_reply"\s*:\s*"((?:\\.|[^"\\])*)"', cleaned)
            if m_spoken:
                human_reply = m_spoken.group(1).encode("utf-8").decode("unicode_escape", errors="ignore")
            elif cleaned.lstrip().startswith("{"):
                human_reply = "Ek second, main check karke batata hoon."
            else:
                human_reply = cleaned[:400] or "Done."
            plan = ExecutionPlan(
                plan_id=plan_id,
                goal=goal,
                steps=[],
                spoken_reply=human_reply,
                reply_lang=default_lang,
            )
        if conversation_id:
            append_conversation_turn(conversation_id, "User", goal)
            if not plan.steps and plan.spoken_reply:
                append_conversation_turn(conversation_id, "Assistant", plan.spoken_reply)
        return plan

    async def summarize_tool_results(
        self,
        goal: str,
        results: list[ActionResult],
        default_reply: str,
        language_mode: str = "Auto",
        conversation_id: str | None = None,
    ) -> str:
        """Verify executed PC tool outputs and convert them into a natural spoken response."""
        if not results:
            return default_reply
        verified_summary = []
        for r in results:
            verified_summary.append(
                {
                    "action": r.action,
                    "verified_status": r.status.value,
                    "output": r.data,
                    "error": r.error,
                }
            )
        if not self.api_key and not self.groq_key:
            parts = []
            for r in results:
                if r.status == ActionStatus.COMPLETED and r.data:
                    parts.append(json.dumps(r.data, ensure_ascii=False))
                elif r.error:
                    parts.append(f"{r.action} ({r.status.value}): {r.error}")
            reply = (default_reply + " " + "; ".join(parts)).strip()[:400]
            if conversation_id:
                append_conversation_turn(conversation_id, "Assistant", reply)
            return reply
        try:
            style = detect_input_style(goal)
            if lang_norm == "hindi" or style == "hindi":
                lang_inst = "Hindi (Devanagari script only)"
                ex_txt = "'फोटोशॉप खुल गया है।'"
            elif lang_norm == "english" or style == "english":
                lang_inst = "clean, natural English ONLY (zero Hindi or Hinglish words)"
                ex_txt = "'Photoshop is now open.' or 'Your RAM usage is 68%.'"
            else:
                lang_inst = "natural Indian Hinglish (friendly Hindi+English mix in Latin script)"
                ex_txt = "'Photoshop open ho gaya hai.' or 'Client Projects folder ban gaya hai.'"
            prompt = (
                "You are MH Assistant AI Computer Operator replying in voice to the user on mobile/desktop. "
                f"User asked: {goal}\n"
                "Verified PC execution results:\n"
                + json.dumps(verified_summary, ensure_ascii=False)
                + f"\nReply in 1-2 VERY SHORT, natural conversational sentences in {lang_inst} (e.g. {ex_txt}). "
                "Do NOT repeat the full instruction. Do NOT use technical words. "
                "Report ONLY verified outcomes; if failed, denied by access mode, or waiting approval, say so clearly in simple words."
            )
            reply = (await self._post_gemini_with_fallback(prompt, timeout=15.0)) or default_reply
            if conversation_id:
                append_conversation_turn(conversation_id, "Assistant", reply)
            return reply
        except Exception:
            return default_reply


class SafePlanExecutor:
    """Validates every AI-proposed step against the allowlist & executes one step at a time."""

    def __init__(self, router: CommandRouter, audit: AuditLogger) -> None:
        self.router = router
        self.audit = audit
        self._cancelled_plans: set[str] = set()

    def cancel_plan(self, plan_id: str) -> None:
        self._cancelled_plans.add(plan_id)

    def validate_plan(self, plan: ExecutionPlan) -> list[str]:
        """Return validation errors for any disallowed or malformed step."""
        errors: list[str] = []
        if not plan.steps:
            errors.append("Plan contains no executable steps.")
        for step in plan.steps:
            defn = ALLOWLISTED_ACTIONS.get(step.action)
            if defn is None:
                errors.append(
                    f"Step '{step.step_id}' uses disallowed action '{step.action}'."
                )
                continue
            step.risk_level = defn.risk_level
            step.requires_approval = defn.requires_approval or (
                defn.risk_level in {RiskLevel.L2_FILE_CHANGE, RiskLevel.L3_EXTERNAL_IRREVERSIBLE}
            )
        return errors

    async def execute_plan(
        self,
        plan: ExecutionPlan,
        approval_callback: Callable[[PlannedStep], Awaitable[bool]] | None = None,
        on_step_update: Callable[[PlannedStep, ActionResult], Awaitable[None]] | None = None,
    ) -> list[ActionResult]:
        """Execute validated steps one at a time, halting on denial, failure, or cancel."""
        errors = self.validate_plan(plan)
        if errors:
            self.audit.log("plan_rejected", plan_id=plan.plan_id, errors=errors)
            raise ValueError("; ".join(errors))

        results: list[ActionResult] = []
        for step in plan.steps:
            if plan.plan_id in self._cancelled_plans:
                self.audit.log("plan_cancelled", plan_id=plan.plan_id, step_id=step.step_id)
                break

            approved = False
            if step.requires_approval:
                if approval_callback is None:
                    res = ActionResult(
                        request_id=f"{plan.plan_id}:{step.step_id}",
                        action=step.action,
                        status=ActionStatus.WAITING_APPROVAL,
                        risk_level=step.risk_level,
                        error="Explicit user approval required before execution.",
                    )
                    results.append(res)
                    if on_step_update:
                        await on_step_update(step, res)
                    break
                approved = await approval_callback(step)
                if not approved:
                    res = ActionResult(
                        request_id=f"{plan.plan_id}:{step.step_id}",
                        action=step.action,
                        status=ActionStatus.DENIED,
                        risk_level=step.risk_level,
                        error="User declined approval for step.",
                    )
                    results.append(res)
                    if on_step_update:
                        await on_step_update(step, res)
                    break

            req = ActionRequest(
                request_id=f"{plan.plan_id}:{step.step_id}",
                action=step.action,
                params=step.params,
                approved=approved or not step.requires_approval,
            )
            res = await self.router.execute(req)
            results.append(res)
            if on_step_update:
                await on_step_update(step, res)

            if res.status != ActionStatus.COMPLETED:
                self.audit.log(
                    "plan_halted_on_step",
                    plan_id=plan.plan_id,
                    step_id=step.step_id,
                    status=res.status.value,
                )
                break

        return results
