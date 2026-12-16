"""Shared layout for side panels."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFormLayout, QFrame, QLabel, QScrollArea, QVBoxLayout, QWidget

PANEL_WIDTH = 286


def section(title):
    """Return a card with a heading and the form layout inside it."""
    card = QFrame()
    card.setObjectName("card")
    heading = QLabel(title)
    heading.setObjectName("heading")
    form = QFormLayout()
    form.setHorizontalSpacing(12)
    form.setVerticalSpacing(10)
    layout = QVBoxLayout(card)
    layout.setContentsMargins(16, 14, 16, 16)
    layout.setSpacing(12)
    layout.addWidget(heading)
    layout.addLayout(form)
    return card, form


def side_panel(cards):
    """Stack cards in a fixed-width column that scrolls when the window is short."""
    holder = QWidget()
    layout = QVBoxLayout(holder)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(12)
    for card in cards:
        layout.addWidget(card)
    layout.addStretch()
    area = QScrollArea()
    area.setObjectName("panel")
    area.setWidget(holder)
    area.setWidgetResizable(True)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    area.setFixedWidth(PANEL_WIDTH)
    return area
