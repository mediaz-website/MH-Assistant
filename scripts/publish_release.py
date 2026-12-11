"""Publish MH Assistant APK, Windows Setup EXE, and latest.json to Cloudflare R2 via mh-relay."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RELAY_BASE = "https://relay.mediazhub.com"
CHUNK_SIZE = 6 * 1024 * 1024  # 6 MB (above R2 5 MB minimum)


def _read_version() -> str:
    cfg = ROOT / "apps" / "windows-agent" / "mh_agent" / "config.py"
    m = re.search(r'APP_VERSION\s*=\s*"([^"]+)"', cfg.read_text(encoding="utf-8"))
    if not m:
        raise RuntimeError("Could not find APP_VERSION in config.py")
    return m.group(1)


def _read_token() -> str:
    env_tok = os.environ.get("MH_RELEASE_TOKEN", "").strip()
    if env_tok:
        return env_tok
    tok_path = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "MH-Assistant" / "release_upload_token.txt"
    if tok_path.is_file():
        return tok_path.read_text(encoding="utf-8").strip()
    raise RuntimeError(f"Release upload token not found at {tok_path} or MH_RELEASE_TOKEN")


def _http_req(method: str, url: str, token: str, data: bytes | None = None, content_type: str = "application/octet-stream") -> dict:
    tmp_path: Path | None = None
    try:
        cmd = [
            "curl.exe",
            "-fsS",
            "-X",
            method,
            url,
            "-H",
            f"Authorization: Bearer {token}",
            "-H",
            f"Content-Type: {content_type}",
            "--max-time",
            "300",
        ]
        if data is not None and len(data) > 0:
            with tempfile.NamedTemporaryFile(delete=False) as tf:
                tf.write(data)
                tmp_path = Path(tf.name)
            cmd.extend(["--data-binary", f"@{tmp_path}"])
        proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
        return json.loads(proc.stdout.strip())
    finally:
        if tmp_path is not None and tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def upload_file(key: str, file_path: Path, token: str) -> int:
    size = file_path.stat().st_size
    if size <= CHUNK_SIZE:
        print(f"Uploading {key} ({size / (1024*1024):.2f} MB) in single PUT...")
        _http_req("PUT", f"{RELAY_BASE}/api/admin/release/{key}", token, data=file_path.read_bytes())
        return size

    print(f"Uploading {key} ({size / (1024*1024):.2f} MB) via multipart...")
    mp = _http_req("POST", f"{RELAY_BASE}/api/admin/release-multipart/create/{key}", token, data=b"")
    upload_id = mp["uploadId"]
    parts: list[dict] = []
    with file_path.open("rb") as fh:
        part_num = 1
        while True:
            chunk = fh.read(CHUNK_SIZE)
            if not chunk:
                break
            for attempt in range(1, 4):
                try:
                    res = _http_req(
                        "PUT",
                        f"{RELAY_BASE}/api/admin/release-multipart/part/{key}?uploadId={upload_id}&partNumber={part_num}",
                        token,
                        data=chunk,
                    )
                    break
                except Exception as exc:
                    if attempt == 3:
                        raise
                    print(f"  part {part_num} retry {attempt}/3 after: {exc}")
            parts.append({"partNumber": res["partNumber"], "etag": res["etag"]})
            print(f"  part {part_num} uploaded ({len(chunk) / (1024*1024):.1f} MB)", flush=True)
            part_num += 1
    _http_req(
        "POST",
        f"{RELAY_BASE}/api/admin/release-multipart/complete/{key}?uploadId={upload_id}",
        token,
        data=json.dumps({"parts": parts}).encode("utf-8"),
        content_type="application/json",
    )
    return size


def main() -> int:
    version = _read_version()
    token = _read_token()
    apk_path = ROOT / "apps" / "android" / "build" / "app" / "outputs" / "flutter-apk" / "app-release.apk"
    exe_path = ROOT / "dist" / f"v{version}" / "MH-Assistant-Setup.exe"
    if not exe_path.is_file():
        exe_path = ROOT / "dist" / "MH-Assistant-Setup.exe"

    if not apk_path.is_file():
        raise FileNotFoundError(f"APK not found: {apk_path}")
    if not exe_path.is_file():
        raise FileNotFoundError(f"Setup EXE not found: {exe_path}")

    apk_size = upload_file("app-release.apk", apk_path, token)
    exe_size = upload_file("MH-Assistant-Setup.exe", exe_path, token)

    meta = {
        "version": version,
        "apk_size": apk_size,
        "exe_size": exe_size,
        "notes": f"MH Assistant v{version} automated release",
    }
    _http_req(
        "PUT",
        f"{RELAY_BASE}/api/admin/release/latest.json",
        token,
        data=json.dumps(meta, indent=2).encode("utf-8"),
        content_type="application/json",
    )
    print(f"Published v{version} to {RELAY_BASE} (APK={apk_size}, EXE={exe_size})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
