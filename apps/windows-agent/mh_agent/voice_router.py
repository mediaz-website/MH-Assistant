"""Hinglish and English local voice intent router (Phase 5)."""

import re
from mh_protocol.voice import IntentRouteType, VoiceCommandRequest, VoiceIntentResult


_APP_ALIASES: dict[str, str] = {
    "notepad": "notepad",
    "calc": "calc",
    "calculator": "calc",
    "paint": "mspaint",
    "mspaint": "mspaint",
    "explorer": "explorer",
    "file explorer": "explorer",
    "cmd": "cmd",
    "terminal": "wt",
    "edge": "msedge",
    "chrome": "chrome",
}


class VoiceIntentRouter:
    """Routes simple Hinglish/English voice commands locally and complex ones to AI."""

    def parse(self, req: VoiceCommandRequest) -> VoiceIntentResult:
        if not req.push_to_talk_confirmed:
            return VoiceIntentResult(
                request_id=req.request_id,
                route=IntentRouteType.UNKNOWN,
                normalized_text="",
                spoken_response="Ignored: push-to-talk was not active.",
            )

        text = re.sub(r"\s+", " ", req.transcript.strip().lower())
        if len(text) < 2 or text in {"um", "uh", "hmm", "..."}:
            return VoiceIntentResult(
                request_id=req.request_id,
                route=IntentRouteType.UNKNOWN,
                normalized_text=text,
                spoken_response="Didn't catch a clear command. Please hold Push-to-Talk and try again.",
            )

        if any(tok in text for tok in ("cancel", "stop", "ruko", "band karo")):
            return VoiceIntentResult(
                request_id=req.request_id,
                route=IntentRouteType.CANCEL,
                normalized_text=text,
                spoken_response="Cancelled the active command.",
            )

        # Open / launch app (English + Hinglish: "open notepad", "notepad kholo", "calculator chalao")
        for alias, target in _APP_ALIASES.items():
            if alias in text and any(
                verb in text for verb in ("open", "launch", "start", "kholo", "khol", "chalao")
            ):
                return VoiceIntentResult(
                    request_id=req.request_id,
                    route=IntentRouteType.LOCAL_ACTION,
                    normalized_text=text,
                    action="launch_app",
                    params={"app": target},
                    spoken_response=f"Opening {alias}.",
                )

        # System status ("system status", "cpu ram batao", "battery status")
        if any(k in text for k in ("system status", "cpu", "ram", "battery", "status batao")):
            return VoiceIntentResult(
                request_id=req.request_id,
                route=IntentRouteType.LOCAL_ACTION,
                normalized_text=text,
                action="system_status",
                params={},
                spoken_response="Checking your computer status.",
            )

        # List windows
        if any(k in text for k in ("list windows", "open windows", "konsi window", "active windows")):
            return VoiceIntentResult(
                request_id=req.request_id,
                route=IntentRouteType.LOCAL_ACTION,
                normalized_text=text,
                action="list_windows",
                params={},
                spoken_response="Listing open windows.",
            )

        # Volume control ("volume 60", "volume set 40")
        vol_match = re.search(r"(?:volume|awaz)\s*(?:to|set|karo)?\s*(\d{1,3})", text)
        if vol_match:
            level = max(0, min(100, int(vol_match.group(1))))
            return VoiceIntentResult(
                request_id=req.request_id,
                route=IntentRouteType.LOCAL_ACTION,
                normalized_text=text,
                action="set_volume",
                params={"level": level},
                spoken_response=f"Setting volume to {level} percent.",
            )

        # Complex multi-step or natural language task -> AI Planner
        return VoiceIntentResult(
            request_id=req.request_id,
            route=IntentRouteType.AI_PLANNER,
            normalized_text=text,
            requires_ai_planner=True,
            spoken_response="Routing task to the safe AI planner.",
        )
