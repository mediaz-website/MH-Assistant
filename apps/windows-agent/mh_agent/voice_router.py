"""Hinglish, Hindi, and English local voice intent router (Phase 5)."""

import re
from mh_protocol.voice import IntentRouteType, VoiceCommandRequest, VoiceIntentResult


_APP_ALIASES: dict[str, str] = {
    "notepad": "notepad",
    "नोटपैड": "notepad",
    "calc": "calc",
    "calculator": "calc",
    "कैलकुलेटर": "calc",
    "paint": "mspaint",
    "mspaint": "mspaint",
    "explorer": "explorer",
    "file explorer": "explorer",
    "cmd": "cmd",
    "terminal": "wt",
    "edge": "msedge",
    "chrome": "chrome",
    "क्रोम": "chrome",
}


def detect_reply_language(raw_text: str) -> str:
    """Return 'hi-IN' when Devanagari Hindi is used, else 'en-IN' for Hinglish/English."""
    if re.search(r"[\u0900-\u097F]", raw_text):
        return "hi-IN"
    return "en-IN"


class VoiceIntentRouter:
    """Routes simple Hindi/Hinglish/English commands locally and complex ones to AI."""

    def parse(self, req: VoiceCommandRequest) -> VoiceIntentResult:
        if not req.push_to_talk_confirmed:
            return VoiceIntentResult(
                request_id=req.request_id,
                route=IntentRouteType.UNKNOWN,
                normalized_text="",
                spoken_response="Ignored: push-to-talk was not active.",
            )

        reply_lang = detect_reply_language(req.transcript)
        is_hi = reply_lang == "hi-IN"
        text = re.sub(r"\s+", " ", req.transcript.strip().lower())
        if len(text) < 2 or text in {"um", "uh", "hmm", "..."}:
            return VoiceIntentResult(
                request_id=req.request_id,
                route=IntentRouteType.UNKNOWN,
                normalized_text=text,
                reply_lang=reply_lang,
                spoken_response=(
                    "मुझे साफ सुनाई नहीं दिया, कृपया फिर से बोलें।"
                    if is_hi
                    else "Didn't catch that clearly. Hold the mic and try again."
                ),
            )

        if any(tok in text for tok in ("cancel", "stop", "ruko", "band karo", "रोको", "बंद करो")):
            return VoiceIntentResult(
                request_id=req.request_id,
                route=IntentRouteType.CANCEL,
                normalized_text=text,
                reply_lang=reply_lang,
                spoken_response=(
                    "जी, मैंने मौजूदा कमांड रोक दिया है।"
                    if is_hi
                    else "Alright, I've stopped the active command."
                ),
            )

        for alias, target in _APP_ALIASES.items():
            if alias in text and any(
                verb in text
                for verb in ("open", "launch", "start", "kholo", "khol", "chalao", "खोलो", "चलाओ")
            ):
                return VoiceIntentResult(
                    request_id=req.request_id,
                    route=IntentRouteType.LOCAL_ACTION,
                    normalized_text=text,
                    action="launch_app",
                    params={"app": target},
                    reply_lang=reply_lang,
                    spoken_response=(
                        f"जी बिल्कुल, मैं {target} खोल रहा हूँ।"
                        if is_hi
                        else f"Sure, opening {target} on your PC now."
                    ),
                )

        if any(k in text for k in ("system status", "cpu", "ram", "battery", "status batao", "स्टेटस", "बैटरी")):
            return VoiceIntentResult(
                request_id=req.request_id,
                route=IntentRouteType.LOCAL_ACTION,
                normalized_text=text,
                action="system_status",
                params={},
                reply_lang=reply_lang,
                spoken_response=(
                    "जी, मैं आपके कंप्यूटर का स्टेटस चेक कर रहा हूँ।"
                    if is_hi
                    else "Sure, checking your PC status right now."
                ),
            )

        if any(k in text for k in ("list windows", "open windows", "konsi window", "active windows", "विंडो")):
            return VoiceIntentResult(
                request_id=req.request_id,
                route=IntentRouteType.LOCAL_ACTION,
                normalized_text=text,
                action="list_windows",
                params={},
                reply_lang=reply_lang,
                spoken_response=(
                    "जी, मैं खुली हुई विंडोज़ देख रहा हूँ।"
                    if is_hi
                    else "Checking which windows are open on your PC."
                ),
            )

        m_search = re.search(
            r"(?:search|find|dhundo|khojo|ढूंढो)\s+(?:file|files|document)?\s*(.+)",
            text,
        )
        if m_search and m_search.group(1).strip():
            query = m_search.group(1).strip().strip('"').strip("'")
            return VoiceIntentResult(
                request_id=req.request_id,
                route=IntentRouteType.LOCAL_ACTION,
                normalized_text=text,
                action="search_files",
                params={"query": query},
                reply_lang=reply_lang,
                spoken_response=(
                    f"जी, मैं {query} फाइल ढूंढ रहा हूँ।"
                    if is_hi
                    else f"Searching your PC for {query} now."
                ),
            )

        vol_match = re.search(r"(?:volume|awaz|आवाज़)\s*(?:to|set|karo)?\s*(\d{1,3})", text)
        if vol_match:
            level = max(0, min(100, int(vol_match.group(1))))
            return VoiceIntentResult(
                request_id=req.request_id,
                route=IntentRouteType.LOCAL_ACTION,
                normalized_text=text,
                action="set_volume",
                params={"level": level},
                reply_lang=reply_lang,
                spoken_response=(
                    f"जी, वॉल्यूम {level} प्रतिशत पर सेट कर रहा हूँ।"
                    if is_hi
                    else f"Got it, setting volume to {level} percent."
                ),
            )

        return VoiceIntentResult(
            request_id=req.request_id,
            route=IntentRouteType.AI_PLANNER,
            normalized_text=text,
            reply_lang=reply_lang,
            requires_ai_planner=True,
            spoken_response=(
                "मैं समझ गया, अभी प्रोसेस कर रहा हूँ।"
                if is_hi
                else "On it, let me handle that for you."
            ),
        )
