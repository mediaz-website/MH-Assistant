"""Lightweight Windows Microphone Capture & Multi-Language STT (Hindi, Hinglish, English)."""

from __future__ import annotations

import base64
import ctypes
import json
import os
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

import httpx

from .ai_planner import _read_saved_gemini_key, _read_saved_groq_key


def record_mic_wav_winmm(out_path: Path, duration_sec: float = 5.0) -> bool:
    """Record 16kHz 16-bit mono WAV from Windows default microphone via winmm.dll (no extra deps)."""
    if os.name != "nt":
        return False
    winmm = ctypes.windll.winmm
    alias = f"mhrec_{int(time.time() * 1000)}"
    escaped = str(out_path).replace('"', "")

    def _mci(cmd: str) -> int:
        return int(winmm.mciSendStringW(cmd, None, 0, 0))

    try:
        if _mci(f"open new Type waveaudio Alias {alias}") != 0:
            return False
        _mci(f"set {alias} time format ms")
        _mci(f"set {alias} bitspersample 16 channels 1 samplespersec 16000 alignment 2 bytespersec 32000")
        if _mci(f"record {alias}") != 0:
            _mci(f"close {alias}")
            return False
        time.sleep(max(1.0, float(duration_sec)))
        _mci(f"stop {alias}")
        _mci(f'save {alias} "{escaped}"')
        _mci(f"close {alias}")
        return out_path.is_file() and out_path.stat().st_size > 1024
    except Exception:
        try:
            _mci(f"close {alias}")
        except Exception:
            pass
        return False


def transcribe_wav_groq(wav_path: Path, api_key: str) -> str:
    """Transcribe Hindi / Hinglish / English audio using Groq Whisper."""
    url = "https://api.groq.com/openai/v1/audio/transcriptions"
    headers = {"Authorization": f"Bearer {api_key}"}
    with wav_path.open("rb") as fh:
        files = {"file": (wav_path.name, fh, "audio/wav")}
        data = {
            "model": "whisper-large-v3-turbo",
            "prompt": "Transcribe accurately in Hindi, Hinglish, or English.",
        }
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(url, headers=headers, data=data, files=files)
            resp.raise_for_status()
            return str(resp.json().get("text") or "").strip()


def transcribe_wav_gemini(wav_path: Path, api_key: str) -> str:
    """Transcribe Hindi / Hinglish / English audio using Gemini Flash multimodal."""
    b64 = base64.b64encode(wav_path.read_bytes()).decode("ascii")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={api_key}"
    payload = {
        "contents": [
            {
                "parts": [
                    {
                        "text": (
                            "Transcribe this user voice command verbatim. "
                            "It may be in Hindi, Hinglish (Romanized Hindi+English), or English. "
                            "Return ONLY the transcribed text, nothing else. If silence/noise, return empty string."
                        )
                    },
                    {"inline_data": {"mime_type": "audio/wav", "data": b64}},
                ]
            }
        ]
    }
    with httpx.Client(timeout=15.0) as client:
        resp = client.post(url, json=payload)
        resp.raise_for_status()
        data = resp.json()
    cands = data.get("candidates") or []
    if not cands:
        return ""
    parts = ((cands[0].get("content") or {}).get("parts") or [])
    return "".join(str(p.get("text") or "") for p in parts).strip()


def transcribe_wav_windows_sapi_fallback() -> str:
    """Offline Windows System.Speech fallback (English/Indian English) if cloud STT is unavailable."""
    ps = (
        "Add-Type -AssemblyName System.Speech; "
        "$r = New-Object System.Speech.Recognition.SpeechRecognitionEngine; "
        "$r.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar)); "
        "$r.SetInputToDefaultAudioDevice(); "
        "$res = $r.Recognize([TimeSpan]::FromSeconds(6)); "
        "if ($res) { Write-Output $res.Text }"
    )
    try:
        return subprocess.check_output(
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
            text=True,
            timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).strip()
    except Exception:
        return ""


def transcribe_wav_file(wav_path: Path) -> str:
    """Transcribe WAV file using best available Hindi/Hinglish/English STT provider."""
    if not wav_path.is_file() or wav_path.stat().st_size <= 1024:
        return ""

    groq_key = _read_saved_groq_key()
    if groq_key:
        try:
            txt = transcribe_wav_groq(wav_path, groq_key)
            if txt:
                return txt
        except Exception:
            pass

    gemini_key = _read_saved_gemini_key()
    if gemini_key:
        try:
            txt = transcribe_wav_gemini(wav_path, gemini_key)
            if txt:
                return txt
        except Exception:
            pass

    return ""


def listen_and_transcribe(duration_sec: float = 5.0) -> str:
    """Record from default mic and transcribe Hindi, Hinglish, or English speech."""
    wav_path = Path(tempfile.gettempdir()) / f"mh_voice_{int(time.time() * 1000)}.wav"
    try:
        recorded = record_mic_wav_winmm(wav_path, duration_sec=duration_sec)
        if recorded:
            txt = transcribe_wav_file(wav_path)
            if txt:
                return txt
        return transcribe_wav_windows_sapi_fallback()
    finally:
        try:
            if wav_path.exists():
                wav_path.unlink()
        except Exception:
            pass
