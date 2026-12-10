"""Figma-aligned dark theme tokens and QSS stylesheet for MH Assistant Desktop."""

FIGMA_COLORS = {
    "canvas": "#080B12",
    "sidebar": "#0C111C",
    "card": "#0F1624",
    "card_elevated": "#131C2E",
    "border": "rgba(255, 255, 255, 0.08)",
    "border_blue": "rgba(59, 130, 246, 0.35)",
    "primary": "#3B82F6",
    "primary_hover": "#2563EB",
    "cyan": "#38BDF8",
    "emerald": "#10B981",
    "amber": "#F59E0B",
    "red": "#EF4444",
    "text_primary": "#F8FAFC",
    "text_secondary": "#94A3B8",
    "text_muted": "#64748B",
}

FIGMA_DARK_QSS = """
QWidget {
    background-color: transparent;
    color: #F8FAFC;
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 13px;
}
QWidget#RootCanvas {
    background-color: #080B12;
}
QFrame#SidebarFrame {
    background-color: #0C111C;
    border-right: 1px solid rgba(255, 255, 255, 0.06);
}
QFrame#TopBarFrame {
    background-color: #0A0E17;
    border-bottom: 1px solid rgba(255, 255, 255, 0.06);
}
QFrame#MhCard {
    background-color: #0F1624;
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 16px;
}
QFrame#HeroCard {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #0E1525, stop:0.65 #0C152B, stop:1 #0F1D3A);
    border: 1px solid rgba(59, 130, 246, 0.28);
    border-radius: 18px;
}
QFrame#SubTile {
    background-color: #0B101B;
    border: 1px solid rgba(255, 255, 255, 0.07);
    border-radius: 12px;
}
QLabel#TitleLabel {
    font-size: 24px;
    font-weight: 700;
    color: #F8FAFC;
}
QLabel#SectionHeader {
    font-size: 11px;
    font-weight: 700;
    color: #64748B;
    letter-spacing: 1px;
}
QLabel#ValueLabel {
    font-size: 14px;
    font-weight: 600;
    color: #F8FAFC;
}
QLabel#MutedLabel {
    font-size: 12px;
    color: #94A3B8;
}
QPushButton#SidebarNavBtn {
    background-color: transparent;
    color: #94A3B8;
    border: 1px solid transparent;
    border-radius: 12px;
    padding: 10px 14px;
    text-align: left;
    font-size: 13px;
    font-weight: 600;
}
QPushButton#SidebarNavBtn:hover {
    background-color: rgba(255, 255, 255, 0.04);
    color: #F8FAFC;
}
QPushButton#SidebarNavBtn[active="true"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(37,99,235,0.28), stop:1 rgba(56,189,248,0.10));
    color: #F8FAFC;
    border: 1px solid rgba(59, 130, 246, 0.42);
}
QPushButton#PrimaryBtn {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #3B82F6, stop:1 #2563EB);
    color: #FFFFFF;
    border: 1px solid rgba(96, 165, 250, 0.5);
    border-radius: 10px;
    padding: 9px 16px;
    font-weight: 700;
}
QPushButton#PrimaryBtn:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #60A5FA, stop:1 #3B82F6);
}
QPushButton#SecondaryBtn {
    background-color: #131C2E;
    color: #E2E8F0;
    border: 1px solid rgba(255, 255, 255, 0.12);
    border-radius: 10px;
    padding: 8px 14px;
    font-weight: 600;
}
QPushButton#SecondaryBtn:hover {
    background-color: #1A253B;
    border-color: rgba(59, 130, 246, 0.45);
    color: #FFFFFF;
}
QPushButton#DangerBtn {
    background-color: rgba(239, 68, 68, 0.14);
    color: #FCA5A5;
    border: 1px solid rgba(239, 68, 68, 0.4);
    border-radius: 10px;
    padding: 8px 14px;
    font-weight: 700;
}
QPushButton#DangerBtn:hover {
    background-color: rgba(239, 68, 68, 0.28);
    color: #FFFFFF;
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
