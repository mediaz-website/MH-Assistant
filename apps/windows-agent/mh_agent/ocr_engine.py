"""Local OCR helper using Windows built-in WinRT OcrEngine with optional pytesseract fallback."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any


def extract_text_from_image(image_bytes: bytes) -> dict[str, Any]:
    """Extract readable text and line count from PNG/JPEG bytes using local Windows OCR."""
    if not image_bytes:
        return {"ok": False, "engine": "none", "text": "", "lines": []}

    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
            tmp.write(image_bytes)
            tmp_path = Path(tmp.name)

        if os.name == "nt":
            win_res = _run_windows_ocr(tmp_path)
            if win_res.get("ok"):
                return win_res

        try:
            import pytesseract  # type: ignore
            from PIL import Image

            img = Image.open(tmp_path)
            text = (pytesseract.image_to_string(img) or "").strip()
            lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
            return {"ok": True, "engine": "pytesseract", "text": text, "lines": lines}
        except Exception:
            pass

        return {"ok": False, "engine": "unavailable", "text": "", "lines": []}
    finally:
        if tmp_path is not None and tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def _run_windows_ocr(image_path: Path) -> dict[str, Any]:
    """Invoke Windows.Media.Ocr.OcrEngine via PowerShell without external binaries."""
    safe_path = str(image_path).replace("'", "''")
    ps = f"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{ $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' }})[0]
function Await($op, $type) {{
  $netTask = $asTaskGeneric.MakeGenericMethod($type).Invoke($null, @($op))
  $netTask.Wait(-1) | Out-Null
  return $netTask.Result
}}
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync('{safe_path}')) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if (-not $engine) {{
  [PSCustomObject]@{{ ok = $false; text = ''; lines = @() }} | ConvertTo-Json -Compress
  exit 0
}}
$res = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
$lines = @($res.Lines | ForEach-Object {{ $_.Text }})
[PSCustomObject]@{{
  ok = $true
  engine = 'windows_ocr'
  text = $res.Text
  lines = $lines
}} | ConvertTo-Json -Compress -Depth 3
"""
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        raw = (proc.stdout or "").strip()
        if raw:
            data = json.loads(raw)
            if isinstance(data, dict) and data.get("ok"):
                return {
                    "ok": True,
                    "engine": str(data.get("engine") or "windows_ocr"),
                    "text": str(data.get("text") or "").strip(),
                    "lines": list(data.get("lines") or []),
                }
    except Exception:
        pass
    return {"ok": False, "engine": "windows_ocr", "text": "", "lines": []}
