"""Side panel with the image, text, and output settings."""
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFontComboBox, QFormLayout, QFrame, QLabel, QSpinBox, QVBoxLayout, QWidget,
)

from doculoom import engine

MARGIN_RANGE = (0, 50)
FONT_SIZE_RANGE = (6, 72)


def _section(title):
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


def _margin(value):
    box = QSpinBox()
    box.setRange(*MARGIN_RANGE)
    box.setSuffix(" mm")
    box.setValue(value)
    return box


class OptionsPanel(QWidget):
    def __init__(self):
        super().__init__()
        images, form = _section("Images")
        self.image_size = QComboBox()
        for label, value in (("Original", "original"), ("A4", "A4"), ("Letter", "Letter")):
            self.image_size.addItem(label, value)
        self.image_size.setCurrentIndex(1)
        self.image_margin = _margin(10)
        self.image_size.currentIndexChanged.connect(
            lambda: self.image_margin.setEnabled(self.image_size.currentData() != "original")
        )
        form.addRow("Page size", self.image_size)
        form.addRow("Margin", self.image_margin)

        text, form = _section("Text files")
        self.text_size = QComboBox()
        self.text_size.addItems(["A4", "Letter"])
        self.text_margin = _margin(15)
        self.text_font = QFontComboBox()
        self.text_font.setCurrentFont(QGuiApplication.font())
        self.text_pt = QSpinBox()
        self.text_pt.setRange(*FONT_SIZE_RANGE)
        self.text_pt.setSuffix(" pt")
        self.text_pt.setValue(10)
        form.addRow("Page size", self.text_size)
        form.addRow("Margin", self.text_margin)
        form.addRow("Font", self.text_font)
        form.addRow("Size", self.text_pt)

        output, form = _section("Output")
        self.bookmarks = QCheckBox("Bookmark per file")
        self.bookmarks.setChecked(True)
        form.addRow(self.bookmarks)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        for card in (images, text, output):
            layout.addWidget(card)
        layout.addStretch()
        self.setFixedWidth(260)

    def options(self):
        return engine.Options(
            image_size=self.image_size.currentData(),
            margin_mm=self.image_margin.value(),
            text_size=self.text_size.currentText(),
            text_margin_mm=self.text_margin.value(),
            text_font=self.text_font.currentFont().family(),
            text_pt=self.text_pt.value(),
            bookmarks=self.bookmarks.isChecked(),
        )
