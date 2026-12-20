"""Dedicated per-agent Cabin workspace (personal chat, knowledge/training, permissions, connected apps, work history)
plus the unified Agentic AI Manager Cabin that aggregates knowledge from every specialist agent and connects directly
to Gemini / OpenAI (ChatGPT) / Groq via the existing ModelRouter.
"""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

MANAGER_AGENT_ID = "AgenticAIManager"

DEFAULT_PERMISSIONS: dict[str, str] = {
    "web_access": "Internet / Web Research",
    "read_files": "Read Local Files & Folders",
    "write_files": "Create / Edit / Save Files",
    "control_apps": "Launch & Control Installed Apps",
    "run_commands": "Run Terminal / PowerShell Commands",
    "screen_capture": "Screen Observation & OCR",
    "auto_retry": "Auto-Retry on Recoverable Error",
    "require_approval": "Ask Approval for High-Risk Actions",
}

DEFAULT_PERMISSION_VALUES: dict[str, bool] = {
    "web_access": True,
    "read_files": True,
    "write_files": False,
    "control_apps": False,
    "run_commands": False,
    "screen_capture": False,
    "auto_retry": True,
    "require_approval": True,
}


def default_cabin_db_path() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "MH-Assistant"
    base.mkdir(parents=True, exist_ok=True)
    return base / "agent_cabins.db"


class AgentCabinStore:
    """SQLite persistence for every agent's personal chat, knowledge/training, permissions, connected apps, and history."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path else default_cabin_db_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS agent_chat_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    agent_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS agent_knowledge (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    agent_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    content TEXT NOT NULL,
                    kind TEXT NOT NULL DEFAULT 'knowledge',
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS agent_settings (
                    agent_id TEXT PRIMARY KEY,
                    permissions_json TEXT NOT NULL,
                    connected_apps_json TEXT NOT NULL,
                    preferred_provider TEXT NOT NULL DEFAULT 'auto',
                    system_notes TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS agent_work_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    agent_id TEXT NOT NULL,
                    task_text TEXT NOT NULL,
                    status TEXT NOT NULL,
                    output_text TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat(timespec="seconds")

    # --- Chat ---
    def add_message(self, agent_id: str, role: str, content: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO agent_chat_messages(agent_id, role, content, created_at) VALUES (?, ?, ?, ?)",
                (agent_id, role, content, self._now()),
            )

    def list_messages(self, agent_id: str, limit: int = 80) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, agent_id, role, content, created_at FROM agent_chat_messages "
                "WHERE agent_id = ? ORDER BY id DESC LIMIT ?",
                (agent_id, limit),
            ).fetchall()
        return [dict(r) for r in reversed(rows)]

    def clear_messages(self, agent_id: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM agent_chat_messages WHERE agent_id = ?", (agent_id,))

    # --- Knowledge & Training ---
    def add_knowledge(self, agent_id: str, title: str, content: str, kind: str = "knowledge") -> int:
        clean_kind = "training" if kind == "training" else "knowledge"
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO agent_knowledge(agent_id, title, content, kind, created_at) VALUES (?, ?, ?, ?, ?)",
                (agent_id, title.strip() or "Note", content.strip(), clean_kind, self._now()),
            )
            return int(cur.lastrowid or 0)

    def list_knowledge(self, agent_id: str, *, include_all_for_manager: bool = False) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if include_all_for_manager or agent_id == MANAGER_AGENT_ID:
                rows = conn.execute(
                    "SELECT id, agent_id, title, content, kind, created_at FROM agent_knowledge ORDER BY id DESC"
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, agent_id, title, content, kind, created_at FROM agent_knowledge "
                    "WHERE agent_id = ? ORDER BY id DESC",
                    (agent_id,),
                ).fetchall()
        return [dict(r) for r in rows]

    def delete_knowledge(self, item_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM agent_knowledge WHERE id = ?", (item_id,))

    # --- Permissions, Connected Apps & Settings ---
    def get_settings(self, agent_id: str) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT agent_id, permissions_json, connected_apps_json, preferred_provider, system_notes, updated_at "
                "FROM agent_settings WHERE agent_id = ?",
                (agent_id,),
            ).fetchone()
        if not row:
            return {
                "agent_id": agent_id,
                "permissions": dict(DEFAULT_PERMISSION_VALUES),
                "connected_apps": [],
                "preferred_provider": "auto",
                "system_notes": "",
                "updated_at": "",
            }
        try:
            perms = {**DEFAULT_PERMISSION_VALUES, **(json.loads(row["permissions_json"]) or {})}
        except Exception:
            perms = dict(DEFAULT_PERMISSION_VALUES)
        try:
            apps = list(json.loads(row["connected_apps_json"]) or [])
        except Exception:
            apps = []
        return {
            "agent_id": row["agent_id"],
            "permissions": perms,
            "connected_apps": apps,
            "preferred_provider": row["preferred_provider"] or "auto",
            "system_notes": row["system_notes"] or "",
            "updated_at": row["updated_at"] or "",
        }

    def save_settings(
        self,
        agent_id: str,
        *,
        permissions: dict[str, bool],
        connected_apps: list[str],
        preferred_provider: str = "auto",
        system_notes: str = "",
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_settings(agent_id, permissions_json, connected_apps_json, preferred_provider, system_notes, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(agent_id) DO UPDATE SET
                    permissions_json = excluded.permissions_json,
                    connected_apps_json = excluded.connected_apps_json,
                    preferred_provider = excluded.preferred_provider,
                    system_notes = excluded.system_notes,
                    updated_at = excluded.updated_at
                """,
                (
                    agent_id,
                    json.dumps(permissions),
                    json.dumps(sorted(set(connected_apps))),
                    preferred_provider,
                    system_notes.strip(),
                    self._now(),
                ),
            )

    # --- Work History ---
    def record_work(self, agent_id: str, task_text: str, status: str, output_text: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO agent_work_history(agent_id, task_text, status, output_text, created_at) VALUES (?, ?, ?, ?, ?)",
                (agent_id, task_text, status, output_text, self._now()),
            )

    def list_work_history(self, agent_id: str, limit: int = 60) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if agent_id == MANAGER_AGENT_ID:
                rows = conn.execute(
                    "SELECT id, agent_id, task_text, status, output_text, created_at FROM agent_work_history "
                    "ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, agent_id, task_text, status, output_text, created_at FROM agent_work_history "
                    "WHERE agent_id = ? ORDER BY id DESC LIMIT ?",
                    (agent_id, limit),
                ).fetchall()
        return [dict(r) for r in rows]

    # --- Prompt Context Builder ---
    def build_system_context(self, agent_id: str, agent_name: str, agent_desc: str) -> str:
        st = self.get_settings(agent_id)
        allowed = [DEFAULT_PERMISSIONS.get(k, k) for k, v in st["permissions"].items() if v]
        apps = st["connected_apps"]
        kb = self.list_knowledge(agent_id, include_all_for_manager=(agent_id == MANAGER_AGENT_ID))
        kb_lines = [f"- [{item['agent_id']} | {item['kind']}] {item['title']}: {item['content'][:300]}" for item in kb[:25]]

        if agent_id == MANAGER_AGENT_ID:
            header = (
                "You are **Agentic AI Manager** — the supreme central intelligence of MH Assistant.\n"
                "You have direct access to world knowledge via Gemini / OpenAI ChatGPT / Groq AND you inherit ALL "
                "knowledge & training notes saved inside every specialist agent cabin.\n"
                "Answer naturally in the user's language (Hindi/Hinglish/English). When a task requires PC, browser, "
                "file, Excel, coding, or media execution, explain clearly which specialist agent will handle it."
            )
        else:
            header = (
                f"You are **{agent_name}** (`{agent_id}`), a specialist AI agent inside MH Assistant.\n"
                f"Role: {agent_desc or 'Execute specialist tasks accurately.'}\n"
                "Respond concisely in the user's language (Hindi/Hinglish/English) and respect your enabled permissions."
            )

        parts = [header]
        if allowed:
            parts.append("Enabled Permissions: " + ", ".join(allowed))
        if apps:
            parts.append("Connected Installed Apps: " + ", ".join(apps))
        if st["system_notes"]:
            parts.append("Custom Instructions:\n" + st["system_notes"])
        if kb_lines:
            label = "Global Shared Knowledge & Training (All Agents):" if agent_id == MANAGER_AGENT_ID else "Agent Knowledge & Training:"
            parts.append(label + "\n" + "\n".join(kb_lines))
        return "\n\n".join(parts)


class _CabinChatWorker(QThread):
    """Runs one agent/manager chat turn off the UI thread using ModelRouter."""

    replied = Signal(str, str)  # (reply_text, status)

    def __init__(
        self,
        *,
        agent_id: str,
        agent_name: str,
        agent_desc: str,
        user_text: str,
        store: AgentCabinStore,
        preferred_provider: str = "auto",
    ) -> None:
        super().__init__()
        self.agent_id = agent_id
        self.agent_name = agent_name
        self.agent_desc = agent_desc
        self.user_text = user_text
        self.store = store
        self.preferred_provider = preferred_provider

    def run(self) -> None:
        try:
            system_prompt = self.store.build_system_context(self.agent_id, self.agent_name, self.agent_desc)
            history = self.store.list_messages(self.agent_id, limit=10)
            convo_lines = [f"{m['role'].upper()}: {m['content']}" for m in history[-8:]]
            convo_lines.append(f"USER: {self.user_text}")
            prompt = "\n".join(convo_lines)

            reply = self._call_model_router(system_prompt, prompt)
            self.replied.emit(reply, "completed")
        except Exception as exc:
            self.replied.emit(f"⚠️ Error while contacting AI model: {exc}", "failed")

    def _call_model_router(self, system_prompt: str, prompt: str) -> str:
        from .model_router import ModelRouter

        router = ModelRouter()
        provider_pref = self.preferred_provider.lower().strip()
        if provider_pref in {"gemini", "openai", "groq"}:
            order = [provider_pref] + [p for p in ("gemini", "openai", "groq") if p != provider_pref]
        else:
            order = ["gemini", "openai", "groq"]

        # Try configured router helper first
        for fn_name in ("chat", "generate_text", "complete"):
            fn = getattr(router, fn_name, None)
            if callable(fn):
                try:
                    res = fn(prompt=prompt, system_prompt=system_prompt)
                    if isinstance(res, str) and res.strip():
                        return res.strip()
                except TypeError:
                    try:
                        res = fn(prompt)
                        if isinstance(res, str) and res.strip():
                            return res.strip()
                    except Exception:
                        pass
                except Exception:
                    pass

        # Fallback: direct OpenAI / Gemini / Groq client check using env keys (never prints secrets)
        import httpx

        for prov in order:
            if prov == "gemini" and os.environ.get("GEMINI_API_KEY"):
                key = os.environ["GEMINI_API_KEY"]
                model = os.environ.get("GEMINI_MODEL", "gemini-2.0-flash")
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
                body = {
                    "system_instruction": {"parts": [{"text": system_prompt}]},
                    "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                }
                r = httpx.post(url, json=body, timeout=25.0)
                if r.status_code == 200:
                    data = r.json()
                    txt = (
                        ((data.get("candidates") or [{}])[0].get("content") or {})
                        .get("parts", [{}])[0]
                        .get("text", "")
                    )
                    if txt.strip():
                        return txt.strip()
            if prov == "openai" and os.environ.get("OPENAI_API_KEY"):
                key = os.environ["OPENAI_API_KEY"]
                model = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
                r = httpx.post(
                    "https://api.openai.com/v1/chat/completions",
                    headers={"Authorization": f"Bearer {key}"},
                    json={
                        "model": model,
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": prompt},
                        ],
                    },
                    timeout=25.0,
                )
                if r.status_code == 200:
                    txt = ((r.json().get("choices") or [{}])[0].get("message") or {}).get("content", "")
                    if txt.strip():
                        return txt.strip()
            if prov == "groq" and os.environ.get("GROQ_API_KEY"):
                key = os.environ["GROQ_API_KEY"]
                model = os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile")
                r = httpx.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": f"Bearer {key}"},
                    json={
                        "model": model,
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": prompt},
                        ],
                    },
                    timeout=25.0,
                )
                if r.status_code == 200:
                    txt = ((r.json().get("choices") or [{}])[0].get("message") or {}).get("content", "")
                    if txt.strip():
                        return txt.strip()

        return (
            f"({self.agent_name} Cabin) No active Gemini/OpenAI/Groq API key responded right now. "
            "Your message, knowledge, permissions, and connected apps are saved locally in SQLite. "
            "Add GEMINI_API_KEY, OPENAI_API_KEY, or GROQ_API_KEY in Settings to enable live AI replies."
        )


class AgentCabinDialog(QDialog):
    """Dedicated Cabin UI for any specialist agent or the Agentic AI Manager."""

    def __init__(
        self,
        *,
        agent_id: str,
        agent_name: str,
        agent_icon: str = "🤖",
        agent_desc: str = "",
        store: AgentCabinStore | None = None,
        on_delegate_to_main_chat: Any = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.agent_id = agent_id
        self.agent_name = agent_name
        self.agent_icon = agent_icon
        self.agent_desc = agent_desc
        self.is_manager = agent_id == MANAGER_AGENT_ID
        self.store = store or AgentCabinStore()
        self._on_delegate = on_delegate_to_main_chat
        self._worker: _CabinChatWorker | None = None

        self.setWindowTitle(f"{agent_icon} {agent_name} — {'Central AI Manager' if self.is_manager else 'Agent Cabin'}")
        self.resize(860, 620)
        self.setStyleSheet(
            """
            QDialog { background: #0B0F19; color: #F1F5F9; }
            QLabel { color: #E2E8F0; background: transparent; }
            QTabWidget::pane { border: 1px solid rgba(148,163,184,0.22); border-radius: 10px; background: #0F172A; }
            QTabBar::tab { background: #1E293B; color: #CBD5E1; padding: 8px 14px; margin-right: 4px; border-top-left-radius: 8px; border-top-right-radius: 8px; font-weight: 600; }
            QTabBar::tab:selected { background: #2563EB; color: #FFFFFF; }
            QTextEdit, QLineEdit, QListWidget, QComboBox {
                background: #0B1220; color: #F8FAFC; border: 1px solid rgba(148,163,184,0.28);
                border-radius: 8px; padding: 6px;
            }
            QPushButton { background: #2563EB; color: #FFFFFF; border: none; border-radius: 8px; padding: 8px 14px; font-weight: 700; }
            QPushButton:hover { background: #3B82F6; }
            QPushButton#DangerBtn { background: #DC2626; }
            QPushButton#SecondaryBtn { background: #1E293B; border: 1px solid rgba(148,163,184,0.3); }
            QCheckBox { color: #E2E8F0; spacing: 8px; font-size: 12px; }
            """
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        # Header
        hdr = QFrame()
        hdr.setStyleSheet("background: #111827; border: 1px solid rgba(56,189,248,0.28); border-radius: 12px;")
        hl = QHBoxLayout(hdr)
        hl.setContentsMargins(14, 10, 14, 10)
        ico = QLabel(agent_icon)
        ico.setStyleSheet("font-size: 28px;")
        title_col = QVBoxLayout()
        t_lbl = QLabel(f"{agent_name}" + ("  •  Master Orchestrator" if self.is_manager else ""))
        t_lbl.setStyleSheet("font-size: 17px; font-weight: 800; color: #F8FAFC;")
        sub_txt = (
            "Direct Gemini / OpenAI ChatGPT / Groq • Inherits ALL Agents' Knowledge • Delegates to Specialist Agents"
            if self.is_manager
            else (agent_desc or f"Personal Cabin for {agent_name}")
        )
        s_lbl = QLabel(sub_txt)
        s_lbl.setStyleSheet("font-size: 11px; color: #94A3B8;")
        s_lbl.setWordWrap(True)
        title_col.addWidget(t_lbl)
        title_col.addWidget(s_lbl)
        pill = QLabel("● Ready")
        pill.setStyleSheet(
            "background: rgba(16,185,129,0.16); color: #34D399; border-radius: 10px; padding: 4px 10px; font-size: 11px; font-weight: 700;"
        )
        hl.addWidget(ico)
        hl.addLayout(title_col, 1)
        hl.addWidget(pill)
        root.addWidget(hdr)

        # Tabs
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_chat_tab(), "💬 Chat Assistant")
        self.tabs.addTab(self._build_knowledge_tab(), "📚 Knowledge & Training")
        self.tabs.addTab(self._build_permissions_tab(), "🔐 Permissions & Settings")
        self.tabs.addTab(self._build_apps_tab(), "🧩 Connected Apps")
        self.tabs.addTab(self._build_history_tab(), "📋 Work History")
        root.addWidget(self.tabs, 1)

    # --- Tab 1: Personal Chat ---
    def _build_chat_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)

        self.chat_view = QTextEdit()
        self.chat_view.setReadOnly(True)
        lay.addWidget(self.chat_view, 1)

        row = QHBoxLayout()
        self.chat_input = QLineEdit()
        self.chat_input.setPlaceholderText(
            "Ask AI Manager anything (world info, strategy, or delegate a task to agents)..."
            if self.is_manager
            else f"Message {self.agent_name} or assign a task..."
        )
        self.chat_input.returnPressed.connect(self._send_chat)
        send_btn = QPushButton("Send")
        send_btn.clicked.connect(self._send_chat)
        clear_btn = QPushButton("Clear")
        clear_btn.setObjectName("SecondaryBtn")
        clear_btn.clicked.connect(self._clear_chat)
        row.addWidget(self.chat_input, 1)
        row.addWidget(send_btn)
        if self._on_delegate is not None:
            run_btn = QPushButton("Run as PC Task")
            run_btn.setObjectName("SecondaryBtn")
            run_btn.setToolTip("Execute this prompt through the main Agentic PC Operator pipeline")
            run_btn.clicked.connect(self._delegate_to_operator)
            row.addWidget(run_btn)
        row.addWidget(clear_btn)
        lay.addLayout(row)

        self._reload_chat()
        return w

    def _reload_chat(self) -> None:
        self.chat_view.clear()
        msgs = self.store.list_messages(self.agent_id)
        if not msgs:
            self.chat_view.append(
                f"<i>Welcome to {self.agent_name} Cabin. Add knowledge/training notes, configure permissions & "
                "connected apps, or chat directly here.</i>"
            )
            return
        for m in msgs:
            who = "You" if m["role"] == "user" else self.agent_name
            color = "#38BDF8" if m["role"] == "user" else "#34D399"
            self.chat_view.append(f"<b style='color:{color};'>{who}:</b> {m['content']}<br>")

    def _send_chat(self) -> None:
        text = self.chat_input.text().strip()
        if not text:
            return
        self.chat_input.clear()
        self.store.add_message(self.agent_id, "user", text)
        self._reload_chat()
        self.chat_view.append(f"<i style='color:#94A3B8;'>{self.agent_name} is thinking...</i>")
        pref = self.store.get_settings(self.agent_id).get("preferred_provider", "auto")
        self._worker = _CabinChatWorker(
            agent_id=self.agent_id,
            agent_name=self.agent_name,
            agent_desc=self.agent_desc,
            user_text=text,
            store=self.store,
            preferred_provider=pref,
        )
        self._worker.replied.connect(lambda reply, st, t=text: self._on_chat_reply(t, reply, st))
        self._worker.start()

    def _on_chat_reply(self, task_text: str, reply: str, status: str) -> None:
        self.store.add_message(self.agent_id, "assistant", reply)
        self.store.record_work(self.agent_id, task_text, status, reply[:600])
        self._reload_chat()
        self._reload_history()

    def _delegate_to_operator(self) -> None:
        text = self.chat_input.text().strip()
        if not text or self._on_delegate is None:
            return
        self.store.record_work(self.agent_id, text, "delegated", "Sent to Main Agentic PC Operator pipeline.")
        self._reload_history()
        self._on_delegate(self.agent_id, text)
        self.accept()

    def _clear_chat(self) -> None:
        self.store.clear_messages(self.agent_id)
        self._reload_chat()

    # --- Tab 2: Knowledge & Training ---
    def _build_knowledge_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)

        note = QLabel(
            "All knowledge & training saved across every agent is automatically visible to the AI Manager."
            if self.is_manager
            else f"Knowledge & training saved for {self.agent_name} is also auto-shared with Agentic AI Manager."
        )
        note.setStyleSheet("color: #38BDF8; font-size: 11px; font-weight: 600;")
        lay.addWidget(note)

        form_row = QHBoxLayout()
        self.kb_title = QLineEdit()
        self.kb_title.setPlaceholderText("Title (e.g., Company ICP / Browser Workflow)")
        self.kb_kind = QComboBox()
        self.kb_kind.addItems(["knowledge", "training"])
        form_row.addWidget(self.kb_title, 1)
        form_row.addWidget(self.kb_kind)
        lay.addLayout(form_row)

        self.kb_body = QTextEdit()
        self.kb_body.setPlaceholderText("Enter knowledge, SOP, rules, or training examples for this agent...")
        self.kb_body.setMaximumHeight(110)
        lay.addWidget(self.kb_body)

        btn_row = QHBoxLayout()
        add_kb_btn = QPushButton("Save Knowledge / Training")
        add_kb_btn.clicked.connect(self._add_kb)
        del_kb_btn = QPushButton("Delete Selected")
        del_kb_btn.setObjectName("DangerBtn")
        del_kb_btn.clicked.connect(self._del_kb)
        btn_row.addWidget(add_kb_btn)
        btn_row.addWidget(del_kb_btn)
        btn_row.addStretch(1)
        lay.addLayout(btn_row)

        self.kb_list = QListWidget()
        lay.addWidget(self.kb_list, 1)
        self._reload_kb()
        return w

    def _reload_kb(self) -> None:
        self.kb_list.clear()
        items = self.store.list_knowledge(self.agent_id, include_all_for_manager=self.is_manager)
        for it in items:
            li = QListWidgetItem(
                f"[{it['agent_id']} • {it['kind'].upper()}] {it['title']}\n{it['content']}"
            )
            li.setData(Qt.ItemDataRole.UserRole, it["id"])
            self.kb_list.addItem(li)
        if not items:
            self.kb_list.addItem("No knowledge or training entries saved yet.")

    def _add_kb(self) -> None:
        title = self.kb_title.text().strip()
        body = self.kb_body.toPlainText().strip()
        if not body:
            return
        self.store.add_knowledge(self.agent_id, title or "Note", body, kind=self.kb_kind.currentText())
        self.kb_title.clear()
        self.kb_body.clear()
        self._reload_kb()

    def _del_kb(self) -> None:
        cur = self.kb_list.currentItem()
        if not cur:
            return
        item_id = cur.data(Qt.ItemDataRole.UserRole)
        if isinstance(item_id, int):
            self.store.delete_knowledge(item_id)
            self._reload_kb()

    # --- Tab 3: Permissions & Settings ---
    def _build_permissions_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)

        st = self.store.get_settings(self.agent_id)
        self.perm_checks: dict[str, QCheckBox] = {}
        hdr = QLabel("Allowed Permissions for this Agent:")
        hdr.setStyleSheet("font-weight: 700; font-size: 13px;")
        lay.addWidget(hdr)

        for key, label in DEFAULT_PERMISSIONS.items():
            cb = QCheckBox(label)
            cb.setChecked(bool(st["permissions"].get(key, False)))
            self.perm_checks[key] = cb
            lay.addWidget(cb)

        prov_row = QHBoxLayout()
        prov_row.addWidget(QLabel("Preferred AI Provider:"))
        self.provider_combo = QComboBox()
        self.provider_combo.addItems(["auto", "gemini", "openai", "groq"])
        cur_p = str(st.get("preferred_provider") or "auto")
        idx = self.provider_combo.findText(cur_p)
        if idx >= 0:
            self.provider_combo.setCurrentIndex(idx)
        prov_row.addWidget(self.provider_combo)
        prov_row.addStretch(1)
        lay.addLayout(prov_row)

        lay.addWidget(QLabel("Custom Agent Instructions:"))
        self.sys_notes = QTextEdit()
        self.sys_notes.setPlainText(str(st.get("system_notes") or ""))
        self.sys_notes.setMaximumHeight(110)
        lay.addWidget(self.sys_notes)

        save_btn = QPushButton("Save Permissions & Settings")
        save_btn.clicked.connect(self._save_settings)
        lay.addWidget(save_btn, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addStretch(1)
        return w

    def _save_settings(self) -> None:
        perms = {k: cb.isChecked() for k, cb in self.perm_checks.items()}
        apps = self._checked_apps() if hasattr(self, "app_checks") else self.store.get_settings(self.agent_id)["connected_apps"]
        self.store.save_settings(
            self.agent_id,
            permissions=perms,
            connected_apps=apps,
            preferred_provider=self.provider_combo.currentText(),
            system_notes=self.sys_notes.toPlainText(),
        )
        QMessageBox.information(self, self.agent_name, "Permissions, provider & settings saved successfully!")

    # --- Tab 4: Connected Installed Apps ---
    def _build_apps_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)

        lay.addWidget(QLabel("Connect Windows installed apps to this agent:"))
        self.app_search = QLineEdit()
        self.app_search.setPlaceholderText("Search installed apps...")
        self.app_search.textChanged.connect(self._filter_apps)
        lay.addWidget(self.app_search)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        self.apps_layout = QVBoxLayout(inner)
        self.apps_layout.setSpacing(4)
        self.app_checks: list[QCheckBox] = []

        selected = set(self.store.get_settings(self.agent_id)["connected_apps"])
        app_names: list[str] = []
        try:
            from .apps_discovery import discover_installed_apps

            for a in discover_installed_apps():
                nm = str(getattr(a, "name", "") or (a.get("name") if isinstance(a, dict) else "")).strip()
                if nm and nm not in app_names:
                    app_names.append(nm)
        except Exception:
            pass
        if not app_names:
            app_names = ["Google Chrome", "Microsoft Edge", "Notepad", "Microsoft Excel", "Microsoft Word", "VS Code"]

        for nm in sorted(app_names):
            cb = QCheckBox(nm)
            cb.setChecked(nm in selected)
            self.app_checks.append(cb)
            self.apps_layout.addWidget(cb)
        self.apps_layout.addStretch(1)
        scroll.setWidget(inner)
        lay.addWidget(scroll, 1)

        save_apps_btn = QPushButton("Save Connected Apps")
        save_apps_btn.clicked.connect(self._save_settings)
        lay.addWidget(save_apps_btn, 0, Qt.AlignmentFlag.AlignLeft)
        return w

    def _filter_apps(self, query: str) -> None:
        q = query.strip().lower()
        for cb in self.app_checks:
            cb.setVisible(not q or q in cb.text().lower())

    def _checked_apps(self) -> list[str]:
        return [cb.text() for cb in self.app_checks if cb.isChecked()]

    # --- Tab 5: Work History ---
    def _build_history_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)
        self.history_list = QListWidget()
        lay.addWidget(self.history_list, 1)
        ref_btn = QPushButton("Refresh History")
        ref_btn.setObjectName("SecondaryBtn")
        ref_btn.clicked.connect(self._reload_history)
        lay.addWidget(ref_btn, 0, Qt.AlignmentFlag.AlignLeft)
        self._reload_history()
        return w

    def _reload_history(self) -> None:
        if not hasattr(self, "history_list"):
            return
        self.history_list.clear()
        rows = self.store.list_work_history(self.agent_id)
        for r in rows:
            ts = str(r.get("created_at") or "")[:19]
            self.history_list.addItem(
                f"[{str(r['status']).upper()}] {r['agent_id']} • {ts}\nTask: {r['task_text']}\nResult: {r['output_text']}"
            )
        if not rows:
            self.history_list.addItem("No work history recorded for this agent yet.")
