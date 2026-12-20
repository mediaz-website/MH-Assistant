"""Regression tests ensuring MH Assistant NEVER falsely reports unverified work as complete."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "apps" / "windows-agent"))

from mh_agent.language_translator import format_human_reply


def test_completed_without_verification_never_claims_verified() -> None:
    # Hinglish with verified=False must NEVER say "Ho gaya! ... verify bhi kar diya hai."
    r_hing_false = format_human_reply(
        style="hinglish",
        status="completed",
        summary="Output file missing",
        verified=False,
    )
    assert "verify bhi kar diya" not in r_hing_false.lower()
    assert "ho gaya" not in r_hing_false.lower()
    assert "verify nahi ho paya" in r_hing_false.lower()

    # English with status=completed and no verified=True must state verification pending
    r_en_unverified = format_human_reply(
        style="english",
        status="completed",
        summary="Done",
    )
    assert "verified the outputs" not in r_en_unverified.lower()
    assert "verification is still pending" in r_en_unverified.lower()

    # Hindi with verified=False must never claim complete
    r_hi_false = format_human_reply(
        style="hindi",
        status="completed",
        summary="missing output",
        verified=False,
    )
    assert "हो गया" not in r_hi_false

    # Truly verified task reports success truthfully
    r_ok = format_human_reply(
        style="hinglish",
        status="verified",
        files_created=["Report.xlsx"],
        verified=True,
    )
    assert "ho gaya" in r_ok.lower()
    assert "Report.xlsx" in r_ok
