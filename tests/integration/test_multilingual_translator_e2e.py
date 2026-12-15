from __future__ import annotations

from pathlib import Path
import pytest

from mh_agent.audit_log import AuditLogger
from mh_agent.command_router import CommandRouter
from mh_agent.config import AgentConfig
from mh_agent.hybrid_engine import build_default_hybrid_engine
from mh_agent.language_translator import format_human_reply, translate_and_normalize
from mh_agent.multi_agent import MainAgentCoordinator
from mh_agent.task_manager import TaskManager
from mh_protocol import AccessMode


def _make_coord(desk: Path, audit_dir: Path, monkeypatch: pytest.MonkeyPatch) -> MainAgentCoordinator:
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: desk.parent))
    cfg = AgentConfig(approved_directories=[str(desk)])
    audit = AuditLogger(audit_dir / "audit.log")
    router = CommandRouter(cfg, audit)
    router.access_mode = AccessMode.FULL_OWNER
    hybrid = build_default_hybrid_engine(router, audit, task_manager=TaskManager())
    return MainAgentCoordinator(hybrid.local_engine, task_manager=hybrid.task_manager)


@pytest.mark.anyio
async def test_hindi_devanagari_auto_translate_execute_and_human_reply(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    desk = tmp_path / "home" / "Desktop"
    desk.mkdir(parents=True)
    coord = _make_coord(desk, tmp_path, monkeypatch)

    user_msg = 'डेस्कटॉप पर MH_Hindi_Test नाम का फ़ोल्डर बनाओ। इसके अंदर Notes.txt फ़ाइल बनाओ और उसमें "नमस्ते दुनिया" लिखो।'
    tr = translate_and_normalize(user_msg)
    assert tr.style == "hindi"
    assert tr.was_translated is True
    assert "MH_Hindi_Test" in tr.normalized_english
    assert '"नमस्ते दुनिया"' in tr.normalized_english

    subs = coord.decompose_goal(tr.normalized_english)
    assert any(s.action == "create_folder" and s.params["path"] == "Desktop/MH_Hindi_Test" for s in subs)
    deliv = await coord.execute_objective(tr.normalized_english, subtasks=subs)
    assert deliv.verified is True, deliv.summary

    out_f = desk / "MH_Hindi_Test" / "Notes.txt"
    assert out_f.is_file()
    assert out_f.read_text(encoding="utf-8") == "नमस्ते दुनिया"

    reply = format_human_reply(style=tr.style, status="verified", files_created=[str(out_f)])
    assert "हो गया" in reply and "Notes.txt" in reply
    assert "subtasks" not in reply.lower()


@pytest.mark.anyio
async def test_hinglish_with_typos_auto_fixes_and_preserves_entities(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    desk = tmp_path / "home" / "Desktop"
    desk.mkdir(parents=True)
    coord = _make_coord(desk, tmp_path, monkeypatch)

    user_msg = 'Deskop par MH_Typo_Test naam ka filder banoa. Iske andar Info.txt file cretae karo aur usmein "Hinglish typo test" likho.'
    tr = translate_and_normalize(user_msg)
    assert tr.style == "hinglish"
    assert any("filder->folder" in c for c in tr.corrections_applied)
    assert any("Deskop->Desktop" in c for c in tr.corrections_applied)
    assert "MH_Typo_Test" in tr.normalized_english
    assert '"Hinglish typo test"' in tr.normalized_english

    subs = coord.decompose_goal(tr.normalized_english)
    deliv = await coord.execute_objective(tr.normalized_english, subtasks=subs)
    assert deliv.verified is True, deliv.summary

    out_f = desk / "MH_Typo_Test" / "Info.txt"
    assert out_f.is_file()
    assert out_f.read_text(encoding="utf-8") == "Hinglish typo test"

    reply = format_human_reply(style=tr.style, status="verified", files_created=[str(out_f)])
    assert "Ho gaya" in reply and "Info.txt" in reply
    assert "subtasks" not in reply.lower()


@pytest.mark.anyio
async def test_english_prompt_human_reply_without_technical_jargon(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    desk = tmp_path / "home" / "Desktop"
    desk.mkdir(parents=True)
    coord = _make_coord(desk, tmp_path, monkeypatch)

    user_msg = 'Create MH_English_Test folder on Desktop and create Summary.txt inside it and write "English test ok".'
    tr = translate_and_normalize(user_msg)
    assert tr.style == "english"

    subs = coord.decompose_goal(tr.normalized_english)
    deliv = await coord.execute_objective(tr.normalized_english, subtasks=subs)
    assert deliv.verified is True, deliv.summary

    out_f = desk / "MH_English_Test" / "Summary.txt"
    assert out_f.is_file()
    assert out_f.read_text(encoding="utf-8") == "English test ok"

    reply = format_human_reply(style=tr.style, status="verified", files_created=[str(out_f)])
    assert "All done" in reply and "Summary.txt" in reply
    assert "FilesDocumentsAgent" not in reply


@pytest.mark.anyio
async def test_hinglish_nested_subfolder_inside_it_preserves_parent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    desk = tmp_path / "home" / "Desktop"
    desk.mkdir(parents=True)
    coord = _make_coord(desk, tmp_path, monkeypatch)

    user_msg = (
        'Desktop par `MH_Nested_Hinglish` naam ka folder banao. '
        'Iske andar `NestedDocs` naam ka subfolder banao. '
        'NestedDocs ke andar `Notes.txt` banao aur usmein "Nested ok" likho.'
    )
    tr = translate_and_normalize(user_msg)
    assert tr.style == "hinglish"

    subs = coord.decompose_goal(tr.normalized_english)
    deliv = await coord.execute_objective(tr.normalized_english, subtasks=subs)
    assert deliv.verified is True, deliv.summary

    nested_dir = desk / "MH_Nested_Hinglish" / "NestedDocs"
    out_f = nested_dir / "Notes.txt"
    assert nested_dir.is_dir()
    assert out_f.is_file()
    assert out_f.read_text(encoding="utf-8") == "Nested ok"
    assert not (desk / "NestedDocs").exists()
