"""Figma-aligned dark theme tokens and QSS stylesheet for MH Assistant Desktop."""

FIGMA_COLORS = {
    "canvas": "#0B0D11",
    "sidebar": "#10131A",
    "card": "#151922",
    "card_elevated": "#1C212D",
    "border": "rgba(255, 255, 255, 0.09)",
    "border_blue": "rgba(59, 130, 246, 0.42)",
    "primary": "#3B82F6",
    "primary_hover": "#2563EB",
    "cyan": "#38BDF8",
    "emerald": "#10B981",
    "amber": "#F59E0B",
    "red": "#EF4444",
    "text_primary": "#F3F4F6",
    "text_secondary": "#9CA3AF",
    "text_muted": "#6B7280",
}

FIGMA_DARK_QSS = """
QWidget {
    background-color: transparent;
    color: #F3F4F6;
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 13px;
}
QWidget#RootCanvas {
    background-color: #0B0D11;
}
QFrame#SidebarFrame {
    background-color: #10131A;
    border-right: 1px solid rgba(255, 255, 255, 0.08);
}
QFrame#TopBarFrame {
    background-color: #0E1117;
    border-bottom: 1px solid rgba(255, 255, 255, 0.08);
}
QFrame#MhCard {
    background-color: #151922;
    border: 1px solid rgba(255, 255, 255, 0.09);
    border-bottom: 2px solid rgba(0, 0, 0, 0.45);
    border-radius: 14px;
}
QFrame#HeroCard {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #141923, stop:0.65 #182030, stop:1 #1B2740);
    border: 1px solid rgba(59, 130, 246, 0.28);
    border-bottom: 2px solid rgba(0, 0, 0, 0.5);
    border-radius: 16px;
}
QFrame#SubTile {
    background-color: #11151E;
    border: 1px solid rgba(255, 255, 255, 0.07);
    border-radius: 11px;
}
QLabel#TitleLabel {
    font-size: 22px;
    font-weight: 700;
    color: #F3F4F6;
}
QLabel#SectionHeader {
    font-size: 11px;
    font-weight: 700;
    color: #6B7280;
    letter-spacing: 1px;
}
QLabel#ValueLabel {
    font-size: 14px;
    font-weight: 600;
    color: #F3F4F6;
}
QLabel#MutedLabel {
    font-size: 12px;
    color: #9CA3AF;
}
QPushButton#SidebarNavBtn {
    background-color: transparent;
    color: #9CA3AF;
    border: 1px solid transparent;
    border-radius: 10px;
    padding: 9px 13px;
    text-align: left;
    font-size: 13px;
    font-weight: 600;
}
QPushButton#SidebarNavBtn:hover {
    background-color: rgba(255, 255, 255, 0.05);
    color: #F3F4F6;
    border: 1px solid rgba(255, 255, 255, 0.08);
}
QPushButton#SidebarNavBtn:pressed {
    background-color: rgba(255, 255, 255, 0.08);
    padding-top: 10px;
}
QPushButton#SidebarNavBtn[active="true"] {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #1F2A40, stop:1 #172033);
    color: #F3F4F6;
    border: 1px solid rgba(59, 130, 246, 0.45);
    border-bottom: 2px solid #1D4ED8;
}
QPushButton#PrimaryBtn {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #3B82F6, stop:1 #2563EB);
    color: #FFFFFF;
    border: 1px solid rgba(147, 197, 253, 0.45);
    border-bottom: 3px solid #1E40AF;
    border-radius: 10px;
    padding: 8px 16px;
    font-weight: 700;
}
QPushButton#PrimaryBtn:hover {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #60A5FA, stop:1 #3B82F6);
    border-color: rgba(191, 219, 254, 0.65);
}
QPushButton#PrimaryBtn:pressed {
    background: #1D4ED8;
    border-bottom: 1px solid #1E3A8A;
    padding-top: 10px;
}
QPushButton#PrimaryBtn:disabled {
    background: #1E2430;
    color: #6B7280;
    border: 1px solid rgba(255, 255, 255, 0.06);
    border-bottom: 1px solid rgba(0, 0, 0, 0.3);
}
QPushButton#SecondaryBtn, QPushButton#Mh3DBtn {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #202634, stop:1 #161B26);
    color: #E5E7EB;
    border: 1px solid rgba(255, 255, 255, 0.13);
    border-bottom: 3px solid #0B0E14;
    border-radius: 10px;
    padding: 7px 14px;
    font-weight: 600;
}
QPushButton#SecondaryBtn:hover, QPushButton#Mh3DBtn:hover {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #283042, stop:1 #1C2230);
    border-color: rgba(96, 165, 250, 0.45);
    color: #FFFFFF;
}
QPushButton#SecondaryBtn:pressed, QPushButton#Mh3DBtn:pressed {
    background: #141923;
    border-bottom: 1px solid #0B0E14;
    padding-top: 9px;
}
QPushButton#SecondaryBtn:disabled, QPushButton#Mh3DBtn:disabled {
    background: #14171F;
    color: #6B7280;
    border-bottom: 1px solid #0B0E14;
}
QPushButton#DangerBtn {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(239, 68, 68, 0.24), stop:1 rgba(185, 28, 28, 0.22));
    color: #FCA5A5;
    border: 1px solid rgba(239, 68, 68, 0.45);
    border-bottom: 3px solid #7F1D1D;
    border-radius: 10px;
    padding: 7px 14px;
    font-weight: 700;
}
QPushButton#DangerBtn:hover {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(239, 68, 68, 0.36), stop:1 rgba(185, 28, 28, 0.34));
    color: #FFFFFF;
}
QPushButton#DangerBtn:pressed {
    border-bottom: 1px solid #7F1D1D;
    padding-top: 9px;
}
QPushButton:focus {
    outline: none;
    border-color: #60A5FA;
}
QLineEdit, QComboBox, QTextEdit, QListWidget {
    background-color: #0B101B;
    color: #F8FAFC;
    border: 1px solid rgba(255, 255, 255, 0.10);
    border-radius: 10px;
    padding: 8px 12px;
}
QLineEdit:focus, QComboBox:focus {
    border-color: #3B82F6;
}
QTextEdit#LogBox {
    background-color: #090D16;
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 12px;
    font-family: "Consolas", "Segoe UI", monospace;
    font-size: 12px;
}
QProgressBar {
    background-color: #0B101B;
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 4px;
    height: 6px;
    text-align: center;
}
QProgressBar::chunk {
    background-color: #3B82F6;
    border-radius: 3px;
}
QScrollBar:vertical {
    background: transparent;
    width: 8px;
}
QScrollBar::handle:vertical {
    background: rgba(148, 163, 184, 0.25);
    border-radius: 4px;
}
"""

SHORT_AGENT_NAMES: dict[str, str] = {
    "BrowserResearchAgent": "Browser",
    "ComputerOperatorAgent": "Operator",
    "FilesDocumentsAgent": "Files & Docs",
    "DataExcelAgent": "Data & Excel",
    "MediaAgent": "Media",
    "CodingAgent": "Coding",
    "SystemAgent": "System",
    "KnowledgeManagementAgent": "Knowledge",
    "QAAgent": "QA Check",
    "RecoveryAgent": "Recovery",
    "APIIntegrationAgent": "API Tools",
    "ScreenObserverAgent": "Observer",
}

AGENT_ICONS: dict[str, str] = {
    "BrowserResearchAgent": "🌐",
    "ComputerOperatorAgent": "🖥️",
    "FilesDocumentsAgent": "📄",
    "DataExcelAgent": "📊",
    "MediaAgent": "🎬",
    "CodingAgent": "💻",
    "SystemAgent": "⚙️",
    "KnowledgeManagementAgent": "🧠",
    "QAAgent": "✅",
    "RecoveryAgent": "🔧",
    "APIIntegrationAgent": "🔌",
    "ScreenObserverAgent": "👁",
}


def get_agent_icon(agent_id: str) -> str:
    """Return a compact role icon for a specialist agent."""
    return AGENT_ICONS.get(str(agent_id or "").strip(), "🤖")


def is_light_theme(theme_id: str) -> bool:
    """Return True when the active theme has a light background."""
    return str(theme_id or "dark").strip().lower() == "light"


def get_short_agent_name(agent_id: str, fallback: str = "") -> str:
    """Return a concise human-friendly agent label without altering agent_id."""
    aid = str(agent_id or "").strip()
    if aid in SHORT_AGENT_NAMES:
        return SHORT_AGENT_NAMES[aid]
    raw = str(fallback or aid or "Agent").strip()
    if raw.endswith("Agent") and len(raw) > 5:
        raw = raw[:-5]
    return raw


THEME_ORDER: list[str] = ["dark", "black", "light", "midnight", "emerald"]

THEME_LABELS: dict[str, str] = {
    "dark": "Dark Obsidian",
    "black": "AMOLED Black",
    "light": "Light Studio",
    "midnight": "Midnight Blue",
    "emerald": "Emerald Dark",
}


def _build_theme_qss(
    *,
    canvas: str,
    sidebar: str,
    topbar: str,
    card: str,
    subtile: str,
    hero_start: str,
    hero_mid: str,
    hero_end: str,
    accent: str,
    accent_hover: str,
    accent_dark: str,
    text_primary: str,
    text_secondary: str,
    text_muted: str,
    border: str,
    input_bg: str,
    btn_top: str,
    btn_bot: str,
) -> str:
    return f"""
QWidget {{
    background-color: transparent;
    color: {text_primary};
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 13px;
}}
QWidget#RootCanvas {{
    background-color: {canvas};
}}
QFrame#SidebarFrame {{
    background-color: {sidebar};
    border-right: 1px solid {border};
}}
QFrame#TopBarFrame {{
    background-color: {topbar};
    border-bottom: 1px solid {border};
}}
QFrame#MhCard {{
    background-color: {card};
    border: 1px solid {border};
    border-bottom: 2px solid rgba(0, 0, 0, 0.35);
    border-radius: 14px;
}}
QFrame#HeroCard {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {hero_start}, stop:0.65 {hero_mid}, stop:1 {hero_end});
    border: 1px solid {accent};
    border-bottom: 2px solid rgba(0, 0, 0, 0.45);
    border-radius: 16px;
}}
QFrame#SubTile {{
    background-color: {subtile};
    border: 1px solid {border};
    border-radius: 11px;
}}
QLabel#TitleLabel {{
    font-size: 22px;
    font-weight: 700;
    color: {text_primary};
}}
QLabel#SectionHeader {{
    font-size: 11px;
    font-weight: 700;
    color: {text_muted};
    letter-spacing: 1px;
}}
QLabel#ValueLabel {{
    font-size: 14px;
    font-weight: 600;
    color: {text_primary};
}}
QLabel#MutedLabel {{
    font-size: 12px;
    color: {text_secondary};
}}
QPushButton#SidebarNavBtn {{
    background-color: transparent;
    color: {text_secondary};
    border: 1px solid transparent;
    border-radius: 10px;
    padding: 9px 13px;
    text-align: left;
    font-size: 13px;
    font-weight: 600;
}}
QPushButton#SidebarNavBtn:hover {{
    background-color: rgba(128, 128, 128, 0.10);
    color: {text_primary};
    border: 1px solid {border};
}}
QPushButton#SidebarNavBtn:pressed {{
    background-color: rgba(128, 128, 128, 0.16);
    padding-top: 10px;
}}
QPushButton#SidebarNavBtn[active="true"] {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {hero_mid}, stop:1 {hero_start});
    color: {text_primary};
    border: 1px solid {accent};
    border-bottom: 2px solid {accent_dark};
}}
QPushButton#PrimaryBtn {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {accent}, stop:1 {accent_hover});
    color: #FFFFFF;
    border: 1px solid rgba(255, 255, 255, 0.3);
    border-bottom: 3px solid {accent_dark};
    border-radius: 10px;
    padding: 8px 16px;
    font-weight: 700;
}}
QPushButton#PrimaryBtn:hover {{
    background: {accent_hover};
}}
QPushButton#PrimaryBtn:pressed {{
    background: {accent_dark};
    border-bottom: 1px solid {accent_dark};
    padding-top: 10px;
}}
QPushButton#SecondaryBtn, QPushButton#Mh3DBtn {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {btn_top}, stop:1 {btn_bot});
    color: {text_primary};
    border: 1px solid {border};
    border-bottom: 3px solid rgba(0, 0, 0, 0.4);
    border-radius: 10px;
    padding: 7px 14px;
    font-weight: 600;
}}
QPushButton#SecondaryBtn:hover, QPushButton#Mh3DBtn:hover {{
    border-color: {accent};
}}
QPushButton#DangerBtn {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(239, 68, 68, 0.24), stop:1 rgba(185, 28, 28, 0.22));
    color: #FCA5A5;
    border: 1px solid rgba(239, 68, 68, 0.45);
    border-bottom: 3px solid #7F1D1D;
    border-radius: 10px;
    padding: 7px 14px;
    font-weight: 700;
}}
QLineEdit, QComboBox, QTextEdit, QListWidget {{
    background-color: {input_bg};
    color: {text_primary};
    border: 1px solid {border};
    border-radius: 10px;
    padding: 8px 12px;
}}
QLineEdit:focus, QComboBox:focus {{
    border-color: {accent};
}}
QTextEdit#LogBox {{
    background-color: {input_bg};
    border: 1px solid {border};
    border-radius: 12px;
    font-family: "Consolas", "Segoe UI", monospace;
    font-size: 12px;
}}
QProgressBar {{
    background-color: {input_bg};
    border: 1px solid {border};
    border-radius: 4px;
    height: 6px;
    text-align: center;
}}
QProgressBar::chunk {{
    background-color: {accent};
    border-radius: 3px;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 8px;
}}
QScrollBar::handle:vertical {{
    background: rgba(148, 163, 184, 0.28);
    border-radius: 4px;
}}
"""


def get_theme_qss(theme_id: str) -> str:
    """Return full QSS stylesheet for one of the supported desktop themes."""
    tid = str(theme_id or "dark").strip().lower()
    if tid == "dark":
        return FIGMA_DARK_QSS + """
QScrollBar:vertical {
    background: transparent;
    width: 6px;
    margin: 2px;
}
QScrollBar::handle:vertical {
    background: rgba(148, 163, 184, 0.30);
    border-radius: 3px;
    min-height: 24px;
}
QScrollBar::handle:vertical:hover {
    background: rgba(56, 189, 248, 0.50);
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QScrollBar:horizontal {
    background: transparent;
    height: 6px;
    margin: 2px;
}
QScrollBar::handle:horizontal {
    background: rgba(148, 163, 184, 0.30);
    border-radius: 3px;
    min-width: 24px;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0px;
}
"""
    if tid == "black":
        return _build_theme_qss(
            canvas="#000000",
            sidebar="#050608",
            topbar="#040507",
            card="#0A0C10",
            subtile="#0F1218",
            hero_start="#05070B",
            hero_mid="#0A101B",
            hero_end="#0F192B",
            accent="#38BDF8",
            accent_hover="#0284C7",
            accent_dark="#0369A1",
            text_primary="#F8FAFC",
            text_secondary="#94A3B8",
            text_muted="#64748B",
            border="rgba(255, 255, 255, 0.10)",
            input_bg="#05070B",
            btn_top="#11151E",
            btn_bot="#0A0D14",
        )
    if tid == "light":
        return _build_theme_qss(
            canvas="#F1F5F9",
            sidebar="#E2E8F0",
            topbar="#FFFFFF",
            card="#FFFFFF",
            subtile="#F8FAFC",
            hero_start="#EFF6FF",
            hero_mid="#DBEAFE",
            hero_end="#E0F2FE",
            accent="#2563EB",
            accent_hover="#1D4ED8",
            accent_dark="#1E40AF",
            text_primary="#0F172A",
            text_secondary="#475569",
            text_muted="#64748B",
            border="rgba(15, 23, 42, 0.14)",
            input_bg="#FFFFFF",
            btn_top="#FFFFFF",
            btn_bot="#E2E8F0",
        )
    if tid == "midnight":
        return _build_theme_qss(
            canvas="#090D1F",
            sidebar="#0D1229",
            topbar="#0B1024",
            card="#121936",
            subtile="#172044",
            hero_start="#111836",
            hero_mid="#1A2452",
            hero_end="#24306B",
            accent="#818CF8",
            accent_hover="#6366F1",
            accent_dark="#4338CA",
            text_primary="#EEF2FF",
            text_secondary="#A5B4FC",
            text_muted="#818CF8",
            border="rgba(165, 180, 252, 0.16)",
            input_bg="#0C1128",
            btn_top="#1D264D",
            btn_bot="#131A38",
        )
    if tid == "warm_3d":
        return _build_theme_qss(
            canvas="#FAF7F3",
            sidebar="#FAF8F5",
            topbar="#FBF8F4",
            card="#FFFFFF",
            subtile="#F7F2EC",
            hero_start="#FFF9F4",
            hero_mid="#FCE9D9",
            hero_end="#F6E5D7",
            accent="#18181B",
            accent_hover="#27272A",
            accent_dark="#09090B",
            text_primary="#18181B",
            text_secondary="#52525B",
            text_muted="#71717A",
            border="rgba(24, 24, 27, 0.10)",
            input_bg="#FFFFFF",
            btn_top="#FFFFFF",
            btn_bot="#F5F0EA",
        ) + """
QScrollBar:vertical {
    background: transparent;
    width: 6px;
    margin: 2px;
}
QScrollBar::handle:vertical {
    background: rgba(24, 24, 27, 0.18);
    border-radius: 3px;
    min-height: 24px;
}
QScrollBar::handle:vertical:hover {
    background: rgba(217, 119, 69, 0.45);
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QScrollBar:horizontal {
    background: transparent;
    height: 6px;
    margin: 2px;
}
QScrollBar::handle:horizontal {
    background: rgba(24, 24, 27, 0.18);
    border-radius: 3px;
    min-width: 24px;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0px;
}
"""
    if tid == "emerald":
        return _build_theme_qss(
            canvas="#06110E",
            sidebar="#091713",
            topbar="#071410",
            card="#0D1F1A",
            subtile="#122922",
            hero_start="#0A1A15",
            hero_mid="#102B23",
            hero_end="#153B30",
            accent="#10B981",
            accent_hover="#059669",
            accent_dark="#047857",
            text_primary="#ECFDF5",
            text_secondary="#A7F3D0",
            text_muted="#6EE7B7",
            border="rgba(52, 211, 153, 0.18)",
            input_bg="#081612",
            btn_top="#143028",
            btn_bot="#0D211B",
        )
    return FIGMA_DARK_QSS + """
QScrollBar:vertical {
    background: transparent;
    width: 6px;
    margin: 2px;
}
QScrollBar::handle:vertical {
    background: rgba(148, 163, 184, 0.30);
    border-radius: 3px;
    min-height: 24px;
}
QScrollBar::handle:vertical:hover {
    background: rgba(56, 189, 248, 0.50);
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QScrollBar:horizontal {
    background: transparent;
    height: 6px;
    margin: 2px;
}
QScrollBar::handle:horizontal {
    background: rgba(148, 163, 184, 0.30);
    border-radius: 3px;
    min-width: 24px;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0px;
}
"""

