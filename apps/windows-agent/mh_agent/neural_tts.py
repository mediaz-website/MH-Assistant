"""Natural Indian Human Neural TTS (Microsoft Edge Neural Voices, free, no API key)."""

from __future__ import annotations

import asyncio
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path


def pick_indian_neural_voice(text: str, gender: str = "female") -> str:
    """Select Indian Neural voice matching Hindi Devanagari vs Indian English/Hinglish."""
    is_hi = bool(re.search(r"[\u0900-\u097F]", text or ""))
    male = (gender or "female").strip().lower() == "male"
    if is_hi:
        return "hi-IN-MadhurNeural" if male else "hi-IN-SwaraNeural"
    return "en-IN-PrabhatNeural" if male else "en-IN-NeerjaNeural"


async def synthesize_neural_mp3(text: str, gender: str = "female", rate: str = "+4%") -> Path:
    import edge_tts

    voice = pick_indian_neural_voice(text, gender=gender)
    out_path = Path(tempfile.gettempdir()) / f"mh_tts_{int(time.time() * 1000)}.mp3"
    comm = edge_tts.Communicate(text.strip()[:600], voice=voice, rate=rate)
    await comm.save(str(out_path))
    return out_path


def spawn_neural_playback(text: str, gender: str = "female") -> subprocess.Popen[bytes] | None:
    """Synthesize neural Indian voice MP3 and play it in a stoppable hidden PowerShell process."""
    cleaned = (text or "").replace("\n", " ").strip()[:600]
    if not cleaned:
        return None
    try:
        mp3_path = asyncio.run(synthesize_neural_mp3(cleaned, gender=gender))
        if mp3_path.is_file() and mp3_path.stat().st_size > 500:
            esc = str(mp3_path).replace("'", "''")
            ps = (
                "Add-Type -AssemblyName presentationCore; "
                "$p = New-Object System.Windows.Media.MediaPlayer; "
                f"$p.Open([Uri]'{esc}'); "
                "$p.Play(); "
                "$t = 0; while (-not $p.NaturalDuration.HasTimeSpan -and $t -lt 30) { Start-Sleep -Milliseconds 100; $t++ }; "
                "if ($p.NaturalDuration.HasTimeSpan) { "
                "  $ms = [int]$p.NaturalDuration.TimeSpan.TotalMilliseconds + 250; "
                "  Start-Sleep -Milliseconds $ms "
                "} else { Start-Sleep -Seconds 3 }; "
                "$p.Close(); "
                f"Remove-Item '{esc}' -Force -ErrorAction SilentlyContinue"
            )
            return subprocess.Popen(
                ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                close_fds=True,
            )
    except Exception:
        pass
    return None
