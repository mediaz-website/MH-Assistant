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
