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

        if text in {"hi", "hello", "hey", "hii", "namaste", "hello siya", "hey siya", "siya", "hi siya"} or any(
            g in text for g in ("kaise ho", "how are you", "kya haal")
        ):
            pref = (getattr(req, "preferred_language", "") or "").strip().lower()
            if pref == "hindi" or is_hi:
                greet_resp = "जी बोलिए, मैं सुन रही हूँ। बताइए क्या करना है?"
            elif pref == "english":
                greet_resp = "Hello! I'm listening. How can I help you?"
            else:
                greet_resp = "Hello! Boliye, main sun rahi hoon. Kya kaam karna hai?"
            return VoiceIntentResult(
                request_id=req.request_id,
                route=IntentRouteType.LOCAL_ACTION,
                normalized_text=text,
                action="greeting",
                params={},
                reply_lang="hi-IN" if (pref == "hindi" or is_hi) else "en-IN",
                spoken_response=greet_resp,
            )

        site_presets = ("whatsapp", "youtube", "gmail", "google", "chatgpt", "gemini", "claude")
        for site in site_presets:
            if site in text and any(
                v in text for v in ("open", "launch", "start", "kholo", "khol", "chalao", "खोलो", "चलाओ")
            ):
                return VoiceIntentResult(
                    request_id=req.request_id,
                    route=IntentRouteType.LOCAL_ACTION,
                    normalized_text=text,
                    action="browser_open",
                    params={"site": site},
                    reply_lang=reply_lang,
                    spoken_response=f"{site.title()} browser mein open kar diya hai.",
                )

        if any(k in text for k in ("screen par kya", "screen dekho", "what is on screen", "on my screen", "स्क्रीन")):
            return VoiceIntentResult(
                request_id=req.request_id,
                route=IntentRouteType.LOCAL_ACTION,
                normalized_text=text,
                action="read_screen",
                params={},
                reply_lang=reply_lang,
                spoken_response="Screen check kar rahi hoon.",
            )

        m_folder = re.search(r"(?:create|make|banao)\s+(?:a\s+)?folder\s+(?:named\s+)?(.+)", text)
        if not m_folder:
            m_folder = re.search(r"(.+?)\s+(?:naam\s+se\s+)?folder\s+banao", text)
        if m_folder and m_folder.group(1).strip():
            fname = m_folder.group(1).strip().strip('"').strip("'")
            return VoiceIntentResult(
                request_id=req.request_id,
                route=IntentRouteType.LOCAL_ACTION,
                normalized_text=text,
                action="create_folder",
                params={"path": f"Desktop/{fname}"},
                reply_lang=reply_lang,
                spoken_response=f"{fname} folder ban gaya hai.",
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

        m_open = re.search(
            r"^(?:please\s+|bhai\s+|pc\s+mein\s+|laptop\s+mein\s+)?(?:open|launch|start)\s+(.+)$",
            text,
        ) or re.search(
            r"^(?:please\s+|bhai\s+|pc\s+mein\s+|laptop\s+mein\s+)?(.+?)\s+(?:open\s+karo|kholo|khol|chalao|start\s+karo|खोलो|चलाओ)$",
            text,
        )
        if m_open:
            app_name = m_open.group(1).strip().strip('"').strip("'")
            if app_name and len(app_name) <= 45:
                return VoiceIntentResult(
                    request_id=req.request_id,
                    route=IntentRouteType.LOCAL_ACTION,
                    normalized_text=text,
                    action="launch_app",
                    params={"app": app_name},
                    reply_lang=reply_lang,
                    spoken_response=(
                        f"जी, {app_name} खोल रहा हूँ।"
                        if is_hi
                        else f"{app_name} open kar raha hoon, remote screen par dekh lo."
                    ),
                )

        m_close = re.search(
            r"^(?:close|kill|exit|quit)\s+(.+)$",
            text,
        ) or re.search(
            r"^(.+?)\s+(?:band\s+karo|close\s+karo|बंद\s+करो)$",
            text,
        )
        if m_close:
            app_name = m_close.group(1).strip().strip('"').strip("'")
            if app_name and len(app_name) <= 45:
                return VoiceIntentResult(
                    request_id=req.request_id,
                    route=IntentRouteType.LOCAL_ACTION,
                    normalized_text=text,
                    action="close_app",
                    params={"app": app_name},
                    reply_lang=reply_lang,
                    spoken_response=f"{app_name} band kar diya hai.",
                )

        m_term = re.search(
            r"^(?:run\s+(?:powershell|cmd|command)|powershell|cmd)\s*[:\-]?\s*(.+)$",
            req.transcript.strip(),
            flags=re.IGNORECASE,
        )
        if m_term and m_term.group(1).strip():
            shell_type = "cmd" if "cmd" in text.split()[:2] else "powershell"
            cmd_str = m_term.group(1).strip()
            return VoiceIntentResult(
                request_id=req.request_id,
                route=IntentRouteType.LOCAL_ACTION,
                normalized_text=text,
                action="run_terminal",
                params={"shell": shell_type, "command": cmd_str},
                reply_lang=reply_lang,
                spoken_response="Command PC par execute kar diya hai.",
            )

        if any(k in text for k in ("lock pc", "lock laptop", "pc lock", "laptop lock", "lock screen")):
            return VoiceIntentResult(
                request_id=req.request_id,
                route=IntentRouteType.LOCAL_ACTION,
                normalized_text=text,
                action="run_terminal",
                params={"shell": "cmd", "command": "rundll32.exe user32.dll,LockWorkStation"},
                reply_lang=reply_lang,
                spoken_response="PC lock kar diya hai.",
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
