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


_HINGLISH_MARKERS = (
    "kholo", "khol", "banao", "band", "karo", "krdo", "batao", "dekho", "chalao",
    "ruko", "kya", "hai", "hain", "hoon", "mera", "meri", "mere", "bhai", "chalu",
    "kaise", "haal", "samjhao", "likho", "bhejo", "nikalo", "karein", "karna",
)


def detect_reply_language(raw_text: str) -> str:
    """Return 'hi-IN' when Devanagari Hindi is used, else 'en-IN' for Hinglish/English."""
    if re.search(r"[\u0900-\u097F]", raw_text or ""):
        return "hi-IN"
    return "en-IN"


def detect_reply_style(raw_text: str, preferred_language: str = "") -> str:
    """Dynamically detect 'hindi', 'hinglish', or 'english' from user speech or preference."""
    pref = (preferred_language or "").strip().lower()
    if pref in {"hindi", "hinglish", "english"}:
        return pref
    if re.search(r"[\u0900-\u097F]", raw_text or ""):
        return "hindi"
    tokens = set(re.findall(r"[a-z]+", (raw_text or "").lower()))
    if any(tok in tokens for tok in _HINGLISH_MARKERS):
        return "hinglish"
    return "english"


def _pick_reply(style: str, *, hi: str, hinglish: str, en: str) -> str:
    if style == "hindi":
        return hi
    if style == "hinglish":
        return hinglish
    return en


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

        pref = (getattr(req, "preferred_language", "") or "").strip()
        style = detect_reply_style(req.transcript, pref)
        reply_lang = "hi-IN" if style == "hindi" else "en-IN"
        is_hi = style == "hindi"
        text = re.sub(r"\s+", " ", req.transcript.strip().lower())
        if len(text) < 2 or text in {"um", "uh", "hmm", "..."}:
            return VoiceIntentResult(
                request_id=req.request_id,
                route=IntentRouteType.UNKNOWN,
                normalized_text=text,
                reply_lang=reply_lang,
                spoken_response=_pick_reply(
                    style,
                    hi="मुझे साफ सुनाई नहीं दिया, कृपया फिर से बोलें।",
                    hinglish="Mujhe saaf sunai nahi diya, please dobara boliye.",
                    en="Didn't catch that clearly. Hold the mic and try again.",
                ),
            )

        if any(tok in text for tok in ("cancel", "stop", "ruko", "band karo", "रोको", "बंद करो")):
            return VoiceIntentResult(
                request_id=req.request_id,
                route=IntentRouteType.CANCEL,
                normalized_text=text,
                reply_lang=reply_lang,
                spoken_response=_pick_reply(
                    style,
                    hi="जी, मैंने मौजूदा कमांड रोक दिया है।",
                    hinglish="Theek hai, active command rok diya hai.",
                    en="Alright, I've stopped the active command.",
                ),
            )

        if text in {"hi", "hello", "hey", "hii", "namaste", "hello siya", "hey siya", "siya", "hi siya"} or any(
            g in text for g in ("kaise ho", "how are you", "kya haal")
        ):
            return VoiceIntentResult(
                request_id=req.request_id,
                route=IntentRouteType.LOCAL_ACTION,
                normalized_text=text,
                action="greeting",
                params={},
                reply_lang=reply_lang,
                spoken_response=_pick_reply(
                    style,
                    hi="जी बोलिए, मैं सुन रही हूँ। बताइए क्या करना है?",
                    hinglish="Hello! Boliye, main sun rahi hoon. Kya kaam karna hai?",
                    en="Hello! I'm listening. How can I help you?",
                ),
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
                    spoken_response=_pick_reply(
                        style,
                        hi=f"जी, {site.title()} ब्राउज़र में खोल दिया है।",
                        hinglish=f"{site.title()} browser mein open kar diya hai.",
                        en=f"Opened {site.title()} in your browser.",
                    ),
                )

        if any(k in text for k in ("screen par kya", "screen dekho", "what is on screen", "on my screen", "स्क्रीन")):
            return VoiceIntentResult(
                request_id=req.request_id,
                route=IntentRouteType.LOCAL_ACTION,
                normalized_text=text,
                action="read_screen",
                params={},
                reply_lang=reply_lang,
                spoken_response=_pick_reply(
                    style,
                    hi="जी, स्क्रीन देख रही हूँ।",
                    hinglish="Screen check kar rahi hoon.",
                    en="Checking what's on your screen now.",
                ),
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
                spoken_response=_pick_reply(
                    style,
                    hi=f"{fname} फ़ोल्डर बना दिया गया है।",
                    hinglish=f"{fname} folder ban gaya hai.",
                    en=f"Created the {fname} folder.",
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
                    spoken_response=_pick_reply(
                        style,
                        hi=f"जी बिल्कुल, मैं {target} खोल रही हूँ।",
                        hinglish=f"Theek hai, {target} open kar rahi hoon.",
                        en=f"Sure, opening {target} on your PC now.",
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
                    spoken_response=_pick_reply(
                        style,
                        hi=f"जी, {app_name} खोल रही हूँ।",
                        hinglish=f"{app_name} open kar rahi hoon, screen par dekh lo.",
                        en=f"Opening {app_name} on your PC now.",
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
                    spoken_response=_pick_reply(
                        style,
                        hi=f"{app_name} बंद कर दिया है।",
                        hinglish=f"{app_name} band kar diya hai.",
                        en=f"Closed {app_name}.",
                    ),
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
