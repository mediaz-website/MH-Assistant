"""Dynamic multi-language (Hindi / Hinglish / English) auto-translator, typo fixer, and human reply formatter."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .voice_router import detect_reply_style


@dataclass
class TranslatedInput:
    """Normalized English execution text alongside original user style metadata."""

    original_text: str
    normalized_english: str
    style: str  # hindi | hinglish | english
    was_translated: bool = False
    corrections_applied: list[str] = field(default_factory=list)


_TYPO_MAP: dict[str, str] = {
    "filder": "folder",
    "floder": "folder",
    "foldr": "folder",
    "foldar": "folder",
    "subfilder": "subfolder",
    "subfloder": "subfolder",
    "subfoldr": "subfolder",
    "cretae": "create",
    "crate": "create",
    "creat": "create",
    "banoa": "banao",
    "banaoo": "banao",
    "bnado": "banao",
    "bna": "banao",
    "exel": "excel",
    "excell": "excel",
    "wrod": "word",
    "pdff": "pdf",
    "opne": "open",
    "opn": "open",
    "chek": "check",
    "varify": "verify",
    "verfy": "verify",
    "verifiy": "verify",
    "desktp": "Desktop",
    "deskop": "Desktop",
    "dekstop": "Desktop",
    "documnts": "Documents",
    "documets": "Documents",
    "reprots": "Reports",
    "reprot": "Reports",
    "notpad": "notepad",
    "caluclator": "calculator",
    "calculater": "calculator",
    "chorme": "chrome",
    "chrom": "chrome",
    "mesage": "message",
    "mssg": "message",
}

_DEVANAGARI_PHRASES: tuple[tuple[str, str], ...] = (
    ("डेस्कटॉप", "Desktop"),
    ("डॉक्यूमेंट्स", "Documents"),
    ("डाउनलोड्स", "Downloads"),
    ("सबफ़ोल्डर", "subfolder"),
    ("सबफोल्डर", "subfolder"),
    ("फ़ोल्डर", "folder"),
    ("फोल्डर", "folder"),
    ("फ़ाइल", "file"),
    ("फाइल", "file"),
    ("इसके अंदर", "inside"),
    ("उसके अंदर", "inside"),
    ("के अंदर", "inside"),
    ("नाम का", "named"),
    ("नाम की", "named"),
    ("बनाओ", "create"),
    ("बनाएं", "create"),
    ("बनाइये", "create"),
    ("लिखो", "write"),
    ("लिखें", "write"),
    ("पढ़ो", "read"),
    ("पढो", "read"),
    ("खोलो", "open"),
    ("खोलें", "open"),
    ("बंद करो", "close"),
    ("सत्यापित करो", "verify"),
    ("जांचो", "verify"),
    ("चेक करो", "verify"),
    ("दिखाओ", "show"),
    ("बताओ", "show"),
    ("उसमें", "in it"),
    ("और", "and"),
    ("तथा", "and"),
    ("नहीं", "not"),
    ("पर", "on"),
    ("में", "in"),
)

_HINGLISH_PHRASES: tuple[tuple[str, str], ...] = (
    (r"\b([A-Za-z0-9_.-]+)\s+(?:naam\s+ka|named)\s+(sub)?folder\s+(?:banao|banaye|create)\b", r"create \2folder named \1"),
    (r"\b([A-Za-z0-9_.-]+)\s+naam\s+ka\s+(sub)?folder\b", r"\2folder named \1"),
    (r"\bnaam\s+ka\b", "named"),
    (r"\biske\s+andar\b", "inside it"),
    (r"\buske\s+andar\b", "inside it"),
    (r"\busmein\b", "in it"),
    (r"\bke\s+andar\b", "inside"),
    (r"\bpar\b", "on"),
    (r"\bmein\b", "in"),
    (r"\bme\b", "in"),
    (r"\bbanao\b", "create"),
    (r"\bbanaye\b", "create"),
    (r"\bkrdo\b", "do"),
    (r"\bkardo\b", "do"),
    (r"\bkaro\b", ""),
    (r"\blikho\b", "write"),
    (r"\bpadho\b", "read"),
    (r"\bkholo\b", "open"),
    (r"\bbatao\b", "show"),
    (r"\bdikhao\b", "show"),
    (r"\bdekho\b", "check"),
    (r"\baur\b", "and"),
    (r"\bkoi\s+extra\b", "no extra"),
    (r"\bnahi\s+banana\b", "do not create"),
    (r"\bmat\s+banana\b", "do not create"),
    (r"\bsirf\b", "only"),
)


def _mask_protected_spans(text: str) -> tuple[str, dict[str, str]]:
    """Protect quoted text, backticks, URLs, and file paths from typo/translation rewrites."""
    masked = text
    tokens: dict[str, str] = {}
    counter = 0

    def _store(m: re.Match[str]) -> str:
        nonlocal counter
        key = f"__MH_SPAN_{counter}__"
        counter += 1
        tokens[key] = m.group(0)
        return key

    # Protect quoted strings, backtick spans, URLs, Windows paths, and filenames with extensions
    pattern = re.compile(
        r'"[^"]*"|\'[^\']*\'|`[^`]*`|https?://\S+|[A-Za-z]:\\[^\s,;]+|(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_-]+\.(?:txt|md|json|csv|py|log|docx|xlsx|pptx|pdf)\b'
    )
    masked = pattern.sub(_store, masked)
    return masked, tokens


def _unmask_spans(text: str, tokens: dict[str, str]) -> str:
    out = text
    for k, v in tokens.items():
        out = out.replace(k, v)
    return out


def fix_typos_preserving_entities(text: str) -> tuple[str, list[str]]:
    """Fix common spelling mistakes in user input without touching filenames, paths, or quoted text."""
    masked, tokens = _mask_protected_spans(text or "")
    applied: list[str] = []

    def _rep_word(m: re.Match[str]) -> str:
        w = m.group(0)
        fixed = _TYPO_MAP.get(w.lower())
        if fixed and fixed != w:
            applied.append(f"{w}->{fixed}")
            return fixed
        return w

    fixed_masked = re.sub(r"\b[A-Za-z]+\b", _rep_word, masked)
    return _unmask_spans(fixed_masked, tokens), applied


def translate_and_normalize(text: str, preferred_language: str = "") -> TranslatedInput:
    """Auto-detect Hindi/Hinglish/English, fix typos, and normalize intent to clean English for backend execution."""
    raw = (text or "").strip()
    style = detect_reply_style(raw, preferred_language)
    if not raw:
        return TranslatedInput(original_text=raw, normalized_english="", style=style)

    typo_fixed, corrections = fix_typos_preserving_entities(raw)
    masked, tokens = _mask_protected_spans(typo_fixed)
    norm = masked

    # Translate Devanagari Hindi phrases first
    if style == "hindi" or re.search(r"[\u0900-\u097F]", norm):
        for hi_src, en_dst in _DEVANAGARI_PHRASES:
            norm = norm.replace(hi_src, f" {en_dst} ")

    # Normalize Hindi/Hinglish word-order patterns into clean English
    for pat, rep in _HINGLISH_PHRASES:
        norm = re.sub(pat, (f" {rep} " if rep else " ") if not rep.startswith("create ") else rep, norm, flags=re.IGNORECASE)

    norm = re.sub(r"[ \t]{2,}", " ", norm).strip()
    norm = _unmask_spans(norm, tokens)
    return TranslatedInput(
        original_text=raw,
        normalized_english=norm,
        style=style,
        was_translated=(norm.lower() != raw.lower()),
        corrections_applied=corrections,
    )


def format_human_reply(
    *,
    style: str,
    status: str,
    summary: str = "",
    files_created: list[str] | None = None,
    error: str = "",
    clarification_question: str = "",
    verified: bool | None = None,
) -> str:
    """Produce a warm, non-technical human-style response matching the user's language and tone."""
    st = (status or "").strip().lower()
    files = [f for f in (files_created or []) if f]
    short_names = ", ".join(Path(f).name for f in files[:5])

    if st in {"waiting_clarification", "waiting_for_user"} and clarification_question:
        if style == "hindi":
            return f"कृपया थोड़ा स्पष्ट बताएं: {clarification_question}"
        if style == "hinglish":
            return f"Ek chhoti si baat confirm karni thi: {clarification_question}"
        return clarification_question

    if verified is False and st in {"verified", "completed", "complete"}:
        reason = (error or summary or "Output verification did not pass.").strip()
        if len(reason) > 220:
            reason = reason[:220].rstrip() + "..."
        if style == "hindi":
            return f"काम पूरा verify नहीं हो पाया — कृपया जाँच करें: {reason}"
        if style == "hinglish":
            return f"Kaam poora verify nahi ho paya — kripya check karein: {reason}"
        return f"I could not verify that this task completed cleanly: {reason}"

    if st in {"verified", "completed", "complete"}:
        # Preserve real substantive answers (never overwrite Q&A / strategy replies with a generic sentence)
        clean_sum = (summary or "").strip()
        if not files and clean_sum and clean_sum.lower() not in {"done", "completed", "verified", "ok"} and len(clean_sum) > 16:
            return clean_sum
        is_truly_verified = (st == "verified" and verified is not False) or (verified is True)
        if style == "hindi":
            base = (
                "हो गया! मैंने आपका काम पूरा कर दिया है और सभी फ़ाइलें जाँच ली हैं।"
                if is_truly_verified
                else "काम पूरा करने की कोशिश हो गई है, लेकिन अंतिम जाँच अभी बाकी है — कृपया परिणाम देख लें।"
            )
            return f"{base}\nतैयार फ़ाइलें: {short_names}" if short_names else base
        if style == "hinglish":
            base = (
                "Ho gaya! Maine aapka kaam complete karke verify bhi kar diya hai."
                if is_truly_verified
                else "Kaam run ho gaya hai, lekin abhi final verify nahi hua — please result check kar lein."
            )
            return f"{base}\nReady files: {short_names}" if short_names else base
        base = (
            "All done! I've completed your request and verified the outputs."
            if is_truly_verified
            else "The task finished running, but final output verification is still pending — please check the result."
        )
        return f"{base}\nCreated files: {short_names}" if short_names else base

    # Partial / Failed — explain honestly in plain human language without raw stack/jargon
    reason = (error or summary or "").strip()
    if len(reason) > 220:
        reason = reason[:220].rstrip() + "..."
    if style == "hindi":
        return f"पूरा काम अभी ठीक से पूरा नहीं हो पाया। समस्या: {reason}" if reason else "काम पूरा करने में कुछ दिक्कत आई, कृपया विवरण देखें।"
    if style == "hinglish":
        return f"Kaam poora nahi ho paya — ek issue aaya: {reason}" if reason else "Kaam complete karne me thodi dikkat aayi, details niche card me hain."
    return f"I couldn't finish everything cleanly: {reason}" if reason else "Something went wrong while completing this task."
