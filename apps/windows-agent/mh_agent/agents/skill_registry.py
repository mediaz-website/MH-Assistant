"""Modular Skill Registry & Skill Evaluation System."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class AgentSkillSpec:
    skill_id: str
    name: str
    description: str
    applicable_agent: str
    required_capabilities: tuple[str, ...]
    input_schema: dict[str, str]
    execution_procedure: str
    expected_output: str
    verification_rules: tuple[str, ...]
    failure_recovery: str
    permissions: tuple[str, ...]
    version: str = "1.0.0"
    runs: int = 0
    successes: int = 0
    failures: int = 0
    avg_duration_ms: float = 0.0
    production_ready: bool = True
    last_failure_type: str = ""

    @property
    def success_rate(self) -> float:
        return round((self.successes / self.runs), 3) if self.runs > 0 else 1.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "skill_id": self.skill_id,
            "name": self.name,
            "description": self.description,
            "applicable_agent": self.applicable_agent,
            "required_capabilities": list(self.required_capabilities),
            "input_schema": dict(self.input_schema),
            "execution_procedure": self.execution_procedure,
            "expected_output": self.expected_output,
            "verification_rules": list(self.verification_rules),
            "failure_recovery": self.failure_recovery,
            "permissions": list(self.permissions),
            "version": self.version,
            "runs": self.runs,
            "successes": self.successes,
            "failures": self.failures,
            "success_rate": self.success_rate,
            "avg_duration_ms": self.avg_duration_ms,
            "production_ready": self.production_ready,
            "last_failure_type": self.last_failure_type,
        }


DEFAULT_SKILLS: tuple[AgentSkillSpec, ...] = (
    AgentSkillSpec(
        skill_id="web_business_research",
        name="Web Business Research",
        description="Collect real public business/topic records and source URLs via Overpass, Nominatim, DuckDuckGo, and Wikipedia.",
        applicable_agent="BrowserResearchAgent",
        required_capabilities=("web_search", "browser_automation"),
        input_schema={"query": "str", "city": "str", "amenity": "str", "limit": "int"},
        execution_procedure="Open search URL, query public APIs, deduplicate records, return structured rows + source_urls.",
        expected_output="dict with verified, count, records, xlsx_rows, table_rows, source_urls",
        verification_rules=("verified == True", "len(records) > 0", "len(source_urls) > 0"),
        failure_recovery="Fallback to Nominatim/DuckDuckGo/Wikipedia; report BLOCKED if offline.",
        permissions=("browser_open", "web_fetch", "run_skill"),
    ),
    AgentSkillSpec(
        skill_id="create_xlsx",
        name="Create Excel Workbook",
        description="Generate OOXML .xlsx workbook with real rows and Excel formulas.",
        applicable_agent="DataExcelAgent",
        required_capabilities=("xlsx_generation", "excel_formulas"),
        input_schema={"path": "str", "sheet_name": "str", "rows": "list[list]"},
        execution_procedure="Write workbook via openpyxl and verify readable cells.",
        expected_output="Valid .xlsx file on disk",
        verification_rules=("valid OOXML zip", "expected sheet exists", "formulas preserved"),
        failure_recovery="Create missing parent directory via RecoveryAgent and retry.",
        permissions=("run_skill",),
    ),
    AgentSkillSpec(
        skill_id="create_docx",
        name="Create Word Document",
        description="Generate real .docx report with title, paragraphs, and formatted tables.",
        applicable_agent="FilesDocumentsAgent",
        required_capabilities=("docx_generation",),
        input_schema={"path": "str", "title": "str", "paragraphs": "list[str]", "table_rows": "list[list[str]]"},
        execution_procedure="Build Word document via python-docx and read back table/paragraph counts.",
        expected_output="Valid .docx package on disk",
        verification_rules=("valid DOCX zip", "table_count >= 1 when require_table"),
        failure_recovery="Regenerate with explicit table_rows from StructuredReportData.",
        permissions=("run_skill",),
    ),
    AgentSkillSpec(
        skill_id="create_pdf",
        name="Create PDF Report",
        description="Generate searchable ReportLab PDF with tables and summary metrics.",
        applicable_agent="FilesDocumentsAgent",
        required_capabilities=("pdf_generation",),
        input_schema={"path": "str", "title": "str", "lines": "list[str]", "table_rows": "list[list[str]]"},
        execution_procedure="Render PDF via ReportLab and extract text via pypdf.",
        expected_output="Valid searchable .pdf on disk",
        verification_rules=("%PDF header", "pages >= 1", "extracted text non-empty"),
        failure_recovery="Ensure parent folder exists and re-render via ReportLab.",
        permissions=("run_skill",),
    ),
    AgentSkillSpec(
        skill_id="launch_app_with_file",
        name="Launch Application With Target File",
        description="Open an allowlisted Windows application (e.g. Notepad) with a verified target file path.",
        applicable_agent="ComputerOperatorAgent",
        required_capabilities=("app_launch", "window_management"),
        input_schema={"app": "str", "file_path": "str"},
        execution_procedure="Resolve path inside approved directories, verify file exists, Popen without shell, observe foreground.",
        expected_output="Running PID + verified file_path",
        verification_rules=("proc running or exit 0", "file_path matches target"),
        failure_recovery="Report BLOCKED/FAILED if file missing or app unavailable.",
        permissions=("launch_app",),
    ),
    AgentSkillSpec(
        skill_id="verify_office_pdf",
        name="Independent Office/PDF QA",
        description="Read back .xlsx, .docx, and .pdf files independently and verify content, formulas, and tables.",
        applicable_agent="QAAgent",
        required_capabilities=("independent_qa", "office_pdf_verification"),
        input_schema={"path": "str", "expected_terms": "list[str]", "expected_customers": "list[str]"},
        execution_procedure="Inspect workbook/document/PDF directly using openpyxl, python-docx, and pypdf.",
        expected_output="PASS/FAIL verification report with evidence",
        verification_rules=("no missing customers/metrics", "no missing tables/formulas"),
        failure_recovery="Return FAIL with exact missing items for RecoveryAgent.",
        permissions=("run_skill",),
    ),
)


class ModularSkillRegistry:
    """Stores, discovers, and evaluates reusable specialist skills."""

    def __init__(self, db: Any = None) -> None:
        self.db = db
        self._skills: dict[str, AgentSkillSpec] = {}
        for sk in DEFAULT_SKILLS:
            self.register(
                AgentSkillSpec(
                    skill_id=sk.skill_id,
                    name=sk.name,
                    description=sk.description,
                    applicable_agent=sk.applicable_agent,
                    required_capabilities=sk.required_capabilities,
                    input_schema=dict(sk.input_schema),
                    execution_procedure=sk.execution_procedure,
                    expected_output=sk.expected_output,
                    verification_rules=sk.verification_rules,
                    failure_recovery=sk.failure_recovery,
                    permissions=sk.permissions,
                    version=sk.version,
                )
            )

    def register(self, spec: AgentSkillSpec) -> None:
        self._skills[spec.skill_id] = spec

    def get(self, skill_id: str) -> AgentSkillSpec | None:
        return self._skills.get(skill_id)

    def list_skills(self, *, agent_id: str | None = None) -> list[dict[str, Any]]:
        items = list(self._skills.values())
        if agent_id:
            items = [s for s in items if s.applicable_agent == agent_id]
        return [s.to_dict() for s in items]

    def record_evaluation(
        self,
        skill_id: str,
        *,
        success: bool,
        duration_ms: float = 0.0,
        failure_type: str = "",
    ) -> None:
        spec = self._skills.get(skill_id)
        if spec is None:
            return
        prev_total = spec.avg_duration_ms * spec.runs
        spec.runs += 1
        if success:
            spec.successes += 1
            spec.production_ready = True
        else:
            spec.failures += 1
            spec.last_failure_type = failure_type or "execution_error"
            if spec.successes == 0:
                spec.production_ready = False
        spec.avg_duration_ms = round((prev_total + max(0.0, duration_ms)) / max(1, spec.runs), 2)
        if self.db is not None and hasattr(self.db, "record_skill_evaluation"):
            try:
                self.db.record_skill_evaluation(
                    skill_id=spec.skill_id,
                    agent_id=spec.applicable_agent,
                    runs=spec.runs,
                    successes=spec.successes,
                    failures=spec.failures,
                    avg_duration_ms=spec.avg_duration_ms,
                    production_ready=spec.production_ready,
                    last_failure_type=spec.last_failure_type,
                )
            except Exception:
                pass
