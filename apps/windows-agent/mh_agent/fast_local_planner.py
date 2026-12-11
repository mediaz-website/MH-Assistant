"""Zero-API fast local planner & Hinglish formatter for common Windows PC tasks."""

from __future__ import annotations

import re
from typing import Any

from mh_protocol import ActionResult, ActionStatus, VoiceCommandRequest
from mh_protocol.voice import IntentRouteType
from .ai_planner import ExecutionPlan, PlannedStep
from .voice_router import VoiceIntentRouter


_KNOWN_APPS: dict[str, str] = {
    "chrome": "chrome",
    "google chrome": "chrome",
    "edge": "msedge",
    "msedge": "msedge",
    "notepad": "notepad",
    "calculator": "calc",
    "calc": "calc",
    "paint": "mspaint",
    "mspaint": "mspaint",
    "explorer": "explorer",
    "file explorer": "explorer",
    "photoshop": "photoshop",
    "premiere": "premiere",
    "premiere pro": "premiere",
    "after effects": "afterfx",
    "excel": "excel",
    "word": "winword",
    "powerpoint": "powerpnt",
    "vscode": "code",
    "vs code": "code",
    "cmd": "cmd",
    "powershell": "powershell",
    "vlc": "vlc",
}

_COMPLEX_HINTS = (
    " and ", " aur ", " phir ", " then ", " uske baad ", " after that ",
    " resize ", " clean", " cleanup", " report", " backup", " debug",
    " fix ", " edit ", " code ", " script", " research", " summarize",
)


def try_fast_local_plan(goal: str, language_mode: str = "Auto") -> ExecutionPlan | None:
    """Return a zero-API ExecutionPlan for simple deterministic PC tasks, else None."""
    raw = (goal or "").strip()
    if not raw or len(raw) > 140:
        return None


_SHARED_VOICE_ROUTER = VoiceIntentRouter()


def resolve_local_plan(
    goal: str,
    language_mode: str = "Auto",
    request_id: str = "local",
) -> ExecutionPlan | None:
    """Centralized local command resolver combining VoiceIntentRouter and try_fast_local_plan.

    Returns an ExecutionPlan for deterministic local commands (0 LLM API calls),
    or None when AI Planner fallback is needed.
    """
    raw = (goal or "").strip()
    if not raw:
        return None
    low = re.sub(r"\s+", " ", raw.lower()).strip()
    if any(h in f" {low} " for h in _COMPLEX_HINTS):
        return None

    vreq = VoiceCommandRequest(
        request_id=request_id,
        transcript=raw,
        preferred_language=language_mode,
        push_to_talk_confirmed=True,
    )
    vintent = _SHARED_VOICE_ROUTER.parse(vreq)
    if vintent.route == IntentRouteType.CANCEL:
        return ExecutionPlan(
            plan_id="fast-cancel",
            goal=raw,
            spoken_reply=vintent.spoken_response,
            reply_lang=vintent.reply_lang,
            steps=[],
        )
    if vintent.route == IntentRouteType.LOCAL_ACTION and vintent.action:
        if vintent.action == "greeting":
            return ExecutionPlan(
                plan_id="fast-greeting",
                goal=raw,
                spoken_reply=vintent.spoken_response,
                reply_lang=vintent.reply_lang,
                steps=[],
            )
        return ExecutionPlan(
            plan_id=f"fast-{vintent.action}",
            goal=raw,
            spoken_reply=vintent.spoken_response,
            reply_lang=vintent.reply_lang,
            steps=[
                PlannedStep(
                    step_id="1",
                    action=vintent.action,
                    params=dict(vintent.params or {}),
                    rationale="Centralized local intent execution",
                )
            ],
        )

    return try_fast_local_plan(raw, language_mode=language_mode)
    low = re.sub(r"\s+", " ", raw.lower()).strip()

    # Multi-step or complex tasks should go to the full AI planner
    if any(h in f" {low} " for h in _COMPLEX_HINTS):
        return None


_SHARED_VOICE_ROUTER = VoiceIntentRouter()


def resolve_local_plan(
    goal: str,
    language_mode: str = "Auto",
    request_id: str = "local",
) -> ExecutionPlan | None:
    """Centralized local command resolver combining VoiceIntentRouter and try_fast_local_plan.

    Returns an ExecutionPlan for deterministic local commands (0 LLM API calls),
    or None when AI Planner fallback is needed.
    """
    raw = (goal or "").strip()
    if not raw:
        return None
    low = re.sub(r"\s+", " ", raw.lower()).strip()
    if any(h in f" {low} " for h in _COMPLEX_HINTS):
        return None

    vreq = VoiceCommandRequest(
        request_id=request_id,
        transcript=raw,
        preferred_language=language_mode,
        push_to_talk_confirmed=True,
    )
    vintent = _SHARED_VOICE_ROUTER.parse(vreq)
    if vintent.route == IntentRouteType.CANCEL:
        return ExecutionPlan(
            plan_id="fast-cancel",
            goal=raw,
            spoken_reply=vintent.spoken_response,
            reply_lang=vintent.reply_lang,
            steps=[],
        )
    if vintent.route == IntentRouteType.LOCAL_ACTION and vintent.action:
        if vintent.action == "greeting":
            return ExecutionPlan(
                plan_id="fast-greeting",
                goal=raw,
                spoken_reply=vintent.spoken_response,
                reply_lang=vintent.reply_lang,
                steps=[],
            )
        return ExecutionPlan(
            plan_id=f"fast-{vintent.action}",
            goal=raw,
            spoken_reply=vintent.spoken_response,
            reply_lang=vintent.reply_lang,
            steps=[
                PlannedStep(
                    step_id="1",
                    action=vintent.action,
                    params=dict(vintent.params or {}),
                    rationale="Centralized local intent execution",
                )
            ],
        )

    return try_fast_local_plan(raw, language_mode=language_mode)

    lang = "en-IN" if language_mode.lower() != "english" else "en-IN"

    # 1. System status / battery / CPU / RAM
    if re.search(r"\b(system status|pc status|battery|cpu|ram|performance)\b", low) and len(low.split()) <= 6:
        return ExecutionPlan(
            plan_id="fast-status",
            goal=raw,
            spoken_reply="PC status check kar raha hoon.",
            reply_lang=lang,
            steps=[PlannedStep(step_id="1", action="system_status", params={}, rationale="Fast local system check")],
        )

    # 2. List open windows
    if any(k in low for k in ("list windows", "open windows", "active windows", "kya khula", "konsa app khula")):
        return ExecutionPlan(
            plan_id="fast-windows",
            goal=raw,
            spoken_reply="Khuli hui windows check kar raha hoon.",
            reply_lang=lang,
            steps=[PlannedStep(step_id="1", action="list_windows", params={}, rationale="Fast local window list")],
        )

    # 3. Open / Launch app
    m_open = re.match(r"^(?:please\s+)?(?:open|launch|start|kholo)\s+([a-z0-9 ._-]+?)(?:\s+app)?$", low)
    if not m_open:
        m_open = re.match(r"^([a-z0-9 ._-]+?)\s+(?:open|launch|start|kholo|chalao)(?:\s+karo|\s+krdo|\s+kar\s+do)?$", low)
    if m_open:
        candidate = m_open.group(1).strip()
        if candidate in _KNOWN_APPS:
            app_name = _KNOWN_APPS[candidate]
            return ExecutionPlan(
                plan_id=f"fast-open-{app_name}",
                goal=raw,
                spoken_reply=f"{candidate.title()} open kar raha hoon.",
                reply_lang=lang,
                steps=[PlannedStep(step_id="1", action="launch_app", params={"app": app_name}, rationale="Direct fast app launch")],
            )

    # 4. Close app
    m_close = re.match(r"^(?:close|quit|exit|band)\s+([a-z0-9 ._-]+?)(?:\s+app)?$", low)
    if not m_close:
        m_close = re.match(r"^([a-z0-9 ._-]+?)\s+(?:close|band)(?:\s+karo|\s+krdo|\s+kar\s+do)?$", low)
    if m_close:
        candidate = m_close.group(1).strip()
        if candidate in _KNOWN_APPS:
            app_name = _KNOWN_APPS[candidate]
            return ExecutionPlan(
                plan_id=f"fast-close-{app_name}",
                goal=raw,
                spoken_reply=f"{candidate.title()} band kar raha hoon.",
                reply_lang=lang,
                steps=[PlannedStep(step_id="1", action="close_app", params={"app": app_name}, rationale="Direct fast app close")],
            )

    # 5. Create folder
    m_dir = re.match(r"^(?:create|make)\s+folder\s+([a-z0-9 _.-]+)$", raw, flags=re.IGNORECASE)
    if not m_dir:
        m_dir = re.match(r"^([a-z0-9 _.-]+?)\s+folder\s+banao$", raw, flags=re.IGNORECASE)
    if m_dir:
        folder = m_dir.group(1).strip()
        if folder and "/" not in folder and "\\" not in folder:
            return ExecutionPlan(
                plan_id="fast-mkdir",
                goal=raw,
                spoken_reply=f"{folder} folder bana raha hoon.",
                reply_lang=lang,
                steps=[PlannedStep(step_id="1", action="create_folder", params={"path": f"Desktop/{folder}"}, rationale="Fast local folder creation")],
            )

    # 6. Direct PowerShell / CMD
    m_ps = re.match(r"^(?:run\s+)?(?:powershell|ps)\s*[:\-]?\s+(.+)$", raw, flags=re.IGNORECASE)
    if m_ps:
        return ExecutionPlan(
            plan_id="fast-ps",
            goal=raw,
            spoken_reply="Command chala raha hoon.",
            reply_lang=lang,
            steps=[PlannedStep(step_id="1", action="run_terminal", params={"shell": "powershell", "command": m_ps.group(1).strip()}, rationale="Direct PowerShell execution")],
        )

    return None


_SHARED_VOICE_ROUTER = VoiceIntentRouter()


def resolve_local_plan(
    goal: str,
    language_mode: str = "Auto",
    request_id: str = "local",
) -> ExecutionPlan | None:
    """Centralized local command resolver combining VoiceIntentRouter and try_fast_local_plan.

    Returns an ExecutionPlan for deterministic local commands (0 LLM API calls),
    or None when AI Planner fallback is needed.
    """
    raw = (goal or "").strip()
    if not raw:
        return None
    low = re.sub(r"\s+", " ", raw.lower()).strip()
    if any(h in f" {low} " for h in _COMPLEX_HINTS):
        return None

    vreq = VoiceCommandRequest(
        request_id=request_id,
        transcript=raw,
        preferred_language=language_mode,
        push_to_talk_confirmed=True,
    )
    vintent = _SHARED_VOICE_ROUTER.parse(vreq)
    if vintent.route == IntentRouteType.CANCEL:
        return ExecutionPlan(
            plan_id="fast-cancel",
            goal=raw,
            spoken_reply=vintent.spoken_response,
            reply_lang=vintent.reply_lang,
            steps=[],
        )
    if vintent.route == IntentRouteType.LOCAL_ACTION and vintent.action:
        if vintent.action == "greeting":
            return ExecutionPlan(
                plan_id="fast-greeting",
                goal=raw,
                spoken_reply=vintent.spoken_response,
                reply_lang=vintent.reply_lang,
                steps=[],
            )
        return ExecutionPlan(
            plan_id=f"fast-{vintent.action}",
            goal=raw,
            spoken_reply=vintent.spoken_response,
            reply_lang=vintent.reply_lang,
            steps=[
                PlannedStep(
                    step_id="1",
                    action=vintent.action,
                    params=dict(vintent.params or {}),
                    rationale="Centralized local intent execution",
                )
            ],
        )

    return try_fast_local_plan(raw, language_mode=language_mode)


def suggest_alternate_step(
    failed_action: str,
    failed_params: dict[str, Any],
    error_msg: str,
    tried_keys: set[str],
) -> PlannedStep | None:
    """Choose a different recovery method when an action fails; never repeat the same failing method."""
    if failed_action == "launch_app":
        app = str(failed_params.get("app") or "").strip()
        if app:
            alt_params = {"shell": "powershell", "command": f"Start-Process '{app}'"}
            key = f"run_terminal:{alt_params['command']}"
            if key not in tried_keys:
                return PlannedStep(
                    step_id="alt-1",
                    action="run_terminal",
                    params=alt_params,
                    rationale=f"Fallback PowerShell launch after launch_app failed: {error_msg[:80]}",
                )

    if failed_action == "browser_open":
        url = str(failed_params.get("url") or "").strip()
        if url:
            alt_params = {"shell": "powershell", "command": f"Start-Process '{url}'"}
            key = f"run_terminal:{alt_params['command']}"
            if key not in tried_keys:
                return PlannedStep(
                    step_id="alt-1",
                    action="run_terminal",
                    params=alt_params,
                    rationale="Fallback browser launch via Start-Process",
                )

    if failed_action == "focus_window":
        key = "list_windows:"
        if key not in tried_keys:
            return PlannedStep(
                step_id="alt-1",
                action="list_windows",
                params={},
                rationale="Inspect exact active window titles before focusing",
            )

    return None


_SHARED_VOICE_ROUTER = VoiceIntentRouter()


def resolve_local_plan(
    goal: str,
    language_mode: str = "Auto",
    request_id: str = "local",
) -> ExecutionPlan | None:
    """Centralized local command resolver combining VoiceIntentRouter and try_fast_local_plan.

    Returns an ExecutionPlan for deterministic local commands (0 LLM API calls),
    or None when AI Planner fallback is needed.
    """
    raw = (goal or "").strip()
    if not raw:
        return None
    low = re.sub(r"\s+", " ", raw.lower()).strip()
    if any(h in f" {low} " for h in _COMPLEX_HINTS):
        return None

    vreq = VoiceCommandRequest(
        request_id=request_id,
        transcript=raw,
        preferred_language=language_mode,
        push_to_talk_confirmed=True,
    )
    vintent = _SHARED_VOICE_ROUTER.parse(vreq)
    if vintent.route == IntentRouteType.CANCEL:
        return ExecutionPlan(
            plan_id="fast-cancel",
            goal=raw,
            spoken_reply=vintent.spoken_response,
            reply_lang=vintent.reply_lang,
            steps=[],
        )
    if vintent.route == IntentRouteType.LOCAL_ACTION and vintent.action:
        if vintent.action == "greeting":
            return ExecutionPlan(
                plan_id="fast-greeting",
                goal=raw,
                spoken_reply=vintent.spoken_response,
                reply_lang=vintent.reply_lang,
                steps=[],
            )
        return ExecutionPlan(
            plan_id=f"fast-{vintent.action}",
            goal=raw,
            spoken_reply=vintent.spoken_response,
            reply_lang=vintent.reply_lang,
            steps=[
                PlannedStep(
                    step_id="1",
                    action=vintent.action,
                    params=dict(vintent.params or {}),
                    rationale="Centralized local intent execution",
                )
            ],
        )

    return try_fast_local_plan(raw, language_mode=language_mode)


def format_fast_hinglish_reply(results: list[ActionResult], fallback: str = "Kaam complete ho gaya hai.") -> str:
    """Format a short, natural Hinglish reply locally without an extra LLM API call."""
    if not results:
        return fallback
    last = results[-1]
    data = last.data or {}
    if last.status != ActionStatus.COMPLETED:
        err = last.error or "unknown error"
        return f"Ye step fail ho gaya: {err[:120]}"

    act = last.action
    if act == "launch_app":
        app = data.get("app") or "App"
        return f"{app} open ho gaya hai."
    if act == "close_app":
        app = data.get("app") or "App"
        return f"{app} band kar diya gaya hai."
    if act == "create_folder":
        path = data.get("path") or "Folder"
        return f"Folder ban gaya hai: {path}"
    if act == "system_status":
        cpu = data.get("cpu_percent")
        ram = data.get("memory_percent")
        batt = data.get("battery_percent")
        parts = []
        if cpu is not None:
            parts.append(f"CPU {cpu}%")
        if ram is not None:
            parts.append(f"RAM {ram}%")
        if batt is not None:
            parts.append(f"Battery {batt}%")
        return "PC status: " + (", ".join(parts) if parts else "sab normal chal raha hai.")
    if act == "list_windows":
        wins = data.get("windows") or []
        titles = [str(w.get("title") or "") for w in wins[:5] if w.get("title")]
        return "Abhi khule hain: " + (", ".join(titles) if titles else "koi visible window nahi mili.")
    if act == "run_terminal":
        out = str(data.get("stdout") or "").strip()
        return f"Command chal gayi. Output: {out[:160]}" if out else "Command successfully run ho gayi."
    if act == "run_skill":
        skill = data.get("skill") or "Skill"
        return f"{skill} successfully complete aur verify ho gaya hai."
    if act == "search_files":
        matches = data.get("matches") or []
        if matches:
            names = ", ".join(str(m).split("\\")[-1] for m in matches[:3])
            return f"Mujhe {len(matches)} matching files mili hain: {names}"
        return "Is naam ki koi file nahi mili."
    if act == "browser_open":
        site = data.get("url") or "Website"
        return f"{site} browser mein open ho gaya hai."
    if act == "read_screen":
        wins = data.get("windows") or []
        ctx = str(data.get("screen_context") or "").strip()
        if wins:
            return f"Screen par abhi {', '.join(str(w) for w in wins[:4])} khula hai."
        if ctx:
            return f"Screen par abhi {ctx[:180]} dikh raha hai."
        return "Screen par abhi koi active window nahi dikh rahi."
    return fallback
