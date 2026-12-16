"""Application font and stylesheet."""
from PySide6.QtGui import QFontDatabase

from doculoom import palette
from doculoom.ui.resources import ASSETS

HAIRLINE = "rgba(128, 128, 128, 0.35)"
HOVER = "rgba(128, 128, 128, 0.14)"
MUTED = "palette(placeholder-text)"

STYLESHEET = f"""
QScrollArea#panel, QScrollArea#panel > QWidget, QScrollArea#panel > QWidget > QWidget {{ background: transparent; border: none; }}
QFrame#card {{ background: palette(base); border: 1px solid {HAIRLINE}; border-radius: 12px; }}
QLabel#heading {{ font-weight: 500; }}
QLabel#muted {{ color: {MUTED}; }}

QPushButton {{
    background: palette(button); border: 1px solid {HAIRLINE}; border-radius: 8px; padding: 7px 16px;
}}
QPushButton:hover {{ background: {HOVER}; }}
QPushButton:focus {{ border: 1px solid {palette.TEAL}; }}
QPushButton#primary {{
    background: {palette.TEAL}; color: {palette.WHITE}; border: 1px solid {palette.TEAL};
    padding: 8px 28px; font-weight: 500;
}}
QPushButton#primary:hover {{ background: {palette.TEAL_DARK}; }}
QPushButton#primary:disabled {{ background: {HOVER}; color: {MUTED}; border: 1px solid {HAIRLINE}; }}

QTreeView {{ background: transparent; border: none; outline: 0; }}
QTreeView QLineEdit {{
    background: palette(base); border: 1px solid {palette.TEAL}; border-radius: 6px; padding: 2px 8px;
}}
QHeaderView::section {{
    background: transparent; border: none; border-bottom: 1px solid {HAIRLINE};
    padding: 10px 14px; color: {MUTED}; font-weight: 500;
}}

QListWidget#rail {{ background: transparent; border: none; border-right: 1px solid {HAIRLINE}; outline: 0; }}
QListWidget#rail::item {{ padding: 12px 8px; margin: 8px 8px 0 8px; border-radius: 8px; }}
QListWidget#rail::item:hover {{ background: {HOVER}; }}
QListWidget#rail::item:selected {{ background: {palette.TEAL}; color: {palette.WHITE}; }}

QProgressBar {{ border: none; border-radius: 5px; background: {HOVER}; min-height: 10px; max-height: 10px; }}
QProgressBar::chunk {{ background: {palette.TEAL}; border-radius: 5px; }}

QScrollBar:vertical {{ width: 12px; background: transparent; margin: 2px; }}
QScrollBar:horizontal {{ height: 12px; background: transparent; margin: 2px; }}
QScrollBar::handle {{ background: rgba(128, 128, 128, 0.45); border-radius: 4px; min-height: 30px; min-width: 30px; }}
QScrollBar::handle:hover {{ background: rgba(128, 128, 128, 0.7); }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
"""


def load_font():
    """Register the bundled Inter font and return its family name, or None."""
    font_id = QFontDatabase.addApplicationFont(str(ASSETS / "fonts" / "InterVariable.ttf"))
    families = QFontDatabase.applicationFontFamilies(font_id)
    return families[0] if families else None
