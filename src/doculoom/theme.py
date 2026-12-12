"""Application colours and the stylesheet built from them."""

TEAL = "#0F6E56"
TEAL_LIGHT = "#9FE1CB"
CORAL = "#D85A30"
WHITE = "#FFFFFF"

STYLESHEET = f"""
QPushButton#primary {{
    background: {TEAL}; color: {WHITE}; border: none; border-radius: 6px; padding: 7px 22px;
}}
QPushButton#primary:disabled {{ background: palette(mid); color: palette(midlight); }}
QProgressBar {{ border: none; border-radius: 4px; background: palette(midlight); text-align: center; }}
QProgressBar::chunk {{ background: {TEAL}; border-radius: 4px; }}
QListWidget#rail {{ border: none; border-right: 1px solid palette(mid); outline: 0; }}
QListWidget#rail::item {{ padding: 12px 6px; }}
QListWidget#rail::item:selected, QTreeWidget::item:selected {{ background: {TEAL}; color: {WHITE}; }}
"""
