"""Regression tests for false task completion, missing outputs, wrong paths & read-only audit safety."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "apps" / "windows-agent"))
sys.path.insert(0, str(REPO_ROOT / "packages" / "action-protocol"))

from mh_agent.multi_agent import MainAgentCoordinator
from mh_agent.office_pdf import create_xlsx, read_xlsx, verify_office_pdf
from mh_agent.task_lifecycle import verify_task_completion


def test_missing_and_empty_file_never_verified(tmp_path: Path) -> None:
    missing_xlsx = tmp_path / "Desktop" / "Research_Data.xlsx"
    qa_missing = verify_office_pdf(missing_xlsx)
    assert qa_missing["verified"] is False
    assert "not found" in qa_missing["error"].lower()

    res_missing = verify_task_completion(expected_files=[str(missing_xlsx)])
    assert res_missing["verified"] is False
    assert str(missing_xlsx) in res_missing["missing_files"]

    # Zero-byte stub file must also fail verification
    empty_xlsx = tmp_path / "empty.xlsx"
    empty_xlsx.write_bytes(b"")
    res_empty = verify_task_completion(expected_files=[str(empty_xlsx)])
    assert res_empty["verified"] is False
    assert str(empty_xlsx) in res_empty["missing_files"]


def test_wrong_parent_path_fails_verification(tmp_path: Path) -> None:
    expected = tmp_path / "Desktop" / "Research_Data.xlsx"
    wrong = tmp_path / "Desktop" / "MH_Research_Report" / "Research_Data.xlsx"
    created = create_xlsx(
        wrong,
        sheet_name="Research Summary",
        rows=[["Company", "City"], ["Acme Mfg", "Indore"]],
    )
    assert created["verified"] is True
    assert Path(created["path"]).resolve() == wrong.resolve()

    res = verify_task_completion(expected_files=[str(expected)])
    assert res["verified"] is False
    assert str(expected) in res["missing_files"]


def test_read_only_audit_prompt_never_triggers_research_write_plan() -> None:
    coord = MainAgentCoordinator(local_engine=None)
    goal = (
        "Task ag-1797663697951 ka independent forensic verification karo. "
        "Koi naya research task start mat karo aur existing files modify mat karo. "
        "1. Research_Data.xlsx ko open karke actual 20 company records count karo. "
        "Final report mein batao: Overall result PASS or FAIL. Strict read-only verification karo."
    )
    subtasks = coord.decompose_goal(goal)
    actions = {(s.specialist, s.action, s.params.get("skill", "")) for s in subtasks}
    assert ("BrowserAgent", "run_skill", "web_business_research") not in actions
    assert ("DataExcelAgent", "run_skill", "create_xlsx") not in actions
    assert ("FilesDocumentsAgent", "run_skill", "create_docx") not in actions


def test_small_two_record_real_excel_create_and_readback(tmp_path: Path) -> None:
    target = tmp_path / "Sample_Two_Records.xlsx"
    rows = [
        ["Company Name", "Industry", "City", "Website"],
        ["Alpha Packaging Pvt Ltd", "Manufacturing", "Indore", "https://alphapackaging.example"],
        ["Beta Precision Tools", "Engineering", "Indore", "https://betatools.example"],
    ]
    created = create_xlsx(target, sheet_name="Research Summary", rows=rows)
    assert created["verified"] is True
    assert created["path"] == str(target)
    assert created["size_bytes"] > 0
    assert created["row_count"] == 3

    info = read_xlsx(target)
    assert info["valid_zip"] is True
    assert info["sheets"] == ["Research Summary"]
    assert len(info["rows"]) == 3
    assert info["rows"][1][0] == "Alpha Packaging Pvt Ltd"
    assert info["rows"][2][0] == "Beta Precision Tools"

    qa = verify_office_pdf(target)
    assert qa["verified"] is True
    assert qa["checks"][0]["expected"] == "any_valid_sheet"
    assert qa["checks"][0]["observed"] == ["Research Summary"]
    assert qa["checks"][0]["passed"] is True
